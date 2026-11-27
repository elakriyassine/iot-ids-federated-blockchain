"""Fonctions du notebook Colab 08d : bases candidates, format d'entrainement, generation en trois etapes
avec transformers, evaluation sur VAL (jamais TEST), regles de choix de l'epoque et du modele. torch / transformers
ne sont importes qu'a l'appel (module inclus dans fix4c_colab.zip ; teste localement dans env_llm).

La generation reproduit src_fl/llm_rapports.generer_v2 (llama.cpp) : meme prompt (rapports_v2.chat_prefixe dans le
gabarit de la base), memes etapes, memes sequences d'arret, decodage glouton, repetition_penalty 1,15. Ecarts
connus, sans effet sur les regles de choix (memes conditions pour toutes les epoques et les deux bases) : sur VAL,
generation par lots (remplissage a gauche, fp16) ; transformers applique la penalite de repetition aux jetons du
prompt et generes, llama.cpp aux seuls jetons generes.
"""
import json
from pathlib import Path

from . import mitre, rapports, rapports_v2

# Bases candidates (modification declaree du 10/10/2026, docs/PROTOCOLE_FIX4C.md) : revisions fixees.
BASES = {
    "tinyllama": {"nom": "TinyLlama/TinyLlama-1.1B-Chat-v1.0", "revision": "fe8a4ea1ffedaf415f4da2f062534de366a451e6",
                  "format": "zephyr", "licence": "apache-2.0"},
    "qwen2.5": {"nom": "Qwen/Qwen2.5-1.5B-Instruct", "revision": "989aa7980e4cf806f80c7fef2b1adb7bc71aa306",
                "format": "chatml", "licence": "apache-2.0"},
}


def lire_jsonl(chemin):
    return [json.loads(l) for l in Path(chemin).read_text(encoding="utf-8").splitlines() if l.strip()]


def messages(ex, avec_reponse=True):
    m = [{"role": "system", "content": ex["system"]}, {"role": "user", "content": ex["user"]}]
    return m + ([{"role": "assistant", "content": ex["assistant"]}] if avec_reponse else [])


def texte_entrainement(tokenizer, ex):
    return tokenizer.apply_chat_template(messages(ex), tokenize=False)


def verifier_format(tokenizer, ex, fmt="zephyr"):
    """Le gabarit HF du tokenizer et le prompt local (rapports_v2.chat_prefixe, utilise par llama.cpp) sont
    identiques ; le texte d'entrainement commence par ce prompt suivi de la reponse cible."""
    gen = tokenizer.apply_chat_template(messages(ex, False), tokenize=False, add_generation_prompt=True)
    assert gen + "ANALYSIS\n" == rapports_v2.chat_prefixe(ex["entree"], fmt), "gabarit HF different du prompt local"
    assert ex["assistant"].startswith("ANALYSIS\n")
    assert texte_entrainement(tokenizer, ex).startswith(gen + ex["assistant"])
    return True


def generer_lot_hf(model, tokenizer, entrees, fmt="zephyr", repetition_penalty=1.15, taille=8):
    """[(rapport final, sections)] : DETECT du code + 3 sections generees, en-tetes imposes par le code ;
    lots de `taille` entrees (remplissage a gauche)."""
    import torch
    from transformers import StoppingCriteria, StoppingCriteriaList

    class Arret(StoppingCriteria):
        def __init__(self, n0):
            self.n0 = n0

        def __call__(self, input_ids, scores, **kwargs):
            suites = tokenizer.batch_decode(input_ids[:, self.n0:], skip_special_tokens=False)
            return all(any(s in x for s in rapports_v2.STOP) for x in suites)

    cote, tokenizer.padding_side = tokenizer.padding_side, "left"
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    sorties = []
    try:
        for d in range(0, len(entrees), taille):
            lot = entrees[d:d + taille]
            textes = [rapports_v2.chat_prefixe(e, fmt) for e in lot]
            sections = [{} for _ in lot]
            for k, s in enumerate(rapports_v2.SECTIONS_LLM):
                if k:
                    textes = [t + f"\n\n{s}\n" for t in textes]
                enc = tokenizer(textes, return_tensors="pt", padding=True).to(model.device)
                n0 = enc["input_ids"].shape[1]
                with torch.no_grad():
                    out = model.generate(**enc, max_new_tokens=rapports_v2.MAX_TOKENS[s], do_sample=False,
                                         repetition_penalty=repetition_penalty, pad_token_id=tokenizer.pad_token_id,
                                         stopping_criteria=StoppingCriteriaList([Arret(n0)]))
                for j in range(len(lot)):
                    sections[j][s] = rapports_v2.nettoyer(tokenizer.decode(out[j, n0:], skip_special_tokens=True))
                    textes[j] += sections[j][s]
            sorties += [(rapports_v2.assembler(e, sec), sec) for e, sec in zip(lot, sections)]
    finally:
        tokenizer.padding_side = cote
    return sorties


def generer_hf(model, tokenizer, entree, fmt="zephyr", repetition_penalty=1.15):
    """Rapport final v2 et sections d'une seule entree (sans remplissage)."""
    return generer_lot_hf(model, tokenizer, [entree], fmt, repetition_penalty, taille=1)[0]


def evaluer(model, tokenizer, exemples, fmt="zephyr", taille=8, journal=print):
    """Controle de sortie, fidelite (code des rapports ancres, inchange) et critere 5 (rapports_v2.contenu_llm) de chaque
    rapport final, sur des exemples VAL seulement."""
    assert all(ex["split"] == "val" for ex in exemples), "evaluation sur VAL seulement"
    classes = list(mitre.charger()["classes"])
    features = list(rapports_v2.glossaire()["features"])
    lignes = []
    for d in range(0, len(exemples), taille * 4):
        lot = exemples[d:d + taille * 4]
        for ex, (texte, sections) in zip(lot, generer_lot_hf(model, tokenizer, [e["entree"] for e in lot], fmt,
                                                             taille=taille)):
            c = rapports.controle_sortie(texte, ex["entree"])
            v = rapports.verifier_faits(texte, ex["entree"], classes, features)
            lignes.append({"id": ex["id"], "conforme": c["conforme"], "conforme_mitre": c["conforme_mitre"],
                           "taux_non_verifiables": v["taux_non_verifiables"],
                           "n_non_verifiables": v["n_non_verifiables"],
                           "critere5": rapports_v2.contenu_llm(sections, ex["entree"])["ok"]})
        journal(f"  {len(lignes)}/{len(exemples)}")
    k = len(lignes)
    return lignes, {"n": k, "conformite": sum(l["conforme"] for l in lignes) / k,
                    "mitre_conforme": sum(l["conforme_mitre"] for l in lignes) / k,
                    "taux_non_verifiables_moyen": sum(l["taux_non_verifiables"] for l in lignes) / k,
                    "part_critere5": sum(l["critere5"] for l in lignes) / k}


def candidates(pertes, n=2):
    """Les n epoques de plus faible perte VAL (egalite : plus petite epoque)."""
    return sorted(pertes, key=lambda e: (pertes[e], e))[:n]


def choisir_epoque(pertes, evaluations):
    """Epoque d'une base (docs/PROTOCOLE_FIX4C.md, modification du 10/10/2026) : parmi les epoques evaluees, plus
    haute part de rapports VAL qui passent le critere 5, puis plus faible taux de faits non verifiables, puis plus
    faible perte VAL, puis plus petite epoque. evaluations : {epoque: resume de evaluer()}."""
    return min(evaluations, key=lambda e: (-evaluations[e]["part_critere5"],
                                            evaluations[e]["taux_non_verifiables_moyen"], pertes[e], e))


def choisir_modele(resultats):
    """Base retenue : plus haute part VAL du critere 5, puis plus faible taux de faits non verifiables, puis plus
    petit modele (nombre de parametres). resultats : {base: {'part_critere5', 'taux_non_verifiables_moyen',
    'n_parametres'}}. Jamais de TEST."""
    return min(resultats, key=lambda b: (-resultats[b]["part_critere5"], resultats[b]["taux_non_verifiables_moyen"],
                                          resultats[b]["n_parametres"]))
