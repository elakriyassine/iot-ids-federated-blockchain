r"""Generation des rapports LLM ancres (NB08b v2). S'execute dans C:\PFE_IOT\env_llm (llama_cpp) :

  C:\PFE_IOT\env_llm\Scripts\python.exe -B -m src_fl.llm_rapports --entrees results/llm_v2/entrees
      --sortie results/llm_v2/rapports [--limite N]

LLM inchange (aucun reentrainement) : TinyLlama-1.1B-Chat + adaptateur LoRA NB08b fusionne, GGUF Q8_0 (llama.cpp),
lu en LECTURE SEULE dans le cache partage config.paths.LLM_CACHE. Avant toute generation : SHA-256 du GGUF = celui
de son fichier de provenance, et SHA-256 de l'adaptateur de la v2 (docker/shared/llm_adapter) = celui de la
provenance. Decodage glouton (rapports.PARAMS_LLM, NB08b v2). Un rapport par fichier <alerte>__llm.json ; un
rapport deja ecrit pour la meme entree (empreinte) est saute (reprise apres interruption). Controle de sortie
enregistre avec le texte, jamais de correction du texte.

--modele v2_rev3 (docs/PROTOCOLE_FIX4C.md) : LLM v2 affine sur le format v2 (meme base TinyLlama), GGUF
dans config.paths.LLM_CACHE / v2_rev3 (l'ancien n'est jamais ecrase), SHA-256 verifie contre
config/llm_v2_provenance.json. Generation en trois etapes : prompt termine par l'en-tete ANALYSIS, puis RESPOND et
RECOVER ajoutes par le code (arret a tout autre en-tete) ; rapport final = DETECT (code) + sections du LLM
(rapports_v2.assembler), fichier <alerte>__llm_v2.json. --verifier {nb08b, v2_rev3} : verification seule.
  C:\PFE_IOT\env_llm\Scripts\python.exe -B -m src_fl.llm_rapports --modele v2_rev3 --entrees ... --sortie ...
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from config import paths  # noqa: E402
from src_fl import rapports, rapports_v2  # noqa: E402

GGUF = paths.LLM_CACHE / "merged" / "tinyllama_nb08b_q8_0.gguf"
ADAPTATEUR = ROOT / "docker" / "shared" / "llm_adapter" / "adapter_model.safetensors"
DOSSIER_V2 = paths.LLM_CACHE / "v2_rev3"
PROVENANCE_V2 = ROOT / "config" / "llm_v2_provenance.json"
N_CTX, THREADS = 2048, 4
SPM_ESPACE = 29871        # piece '▁' ajoutee par llama.cpp apres </s> (demo_lab/llm_server/nb08b_prompt.py)


def sha256(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def verifier_llm(gguf=GGUF, adaptateur=ADAPTATEUR):
    prov = json.loads(gguf.with_name(gguf.stem + ".provenance.json").read_text(encoding="utf-8"))
    sha_gguf = sha256(gguf)
    if sha_gguf != prov["gguf_sha256"]:
        raise RuntimeError(f"GGUF {gguf.name} : SHA-256 different de sa provenance")
    sha_adapt = sha256(adaptateur) if adaptateur.exists() else None
    if sha_adapt is not None and sha_adapt != prov["adapter_sha256"]:
        raise RuntimeError("adaptateur LoRA de la v2 different de celui fusionne dans le GGUF")
    return {"gguf": gguf.name, "gguf_sha256": sha_gguf, "base_model": prov["base_model"],
            "base_revision": prov["base_revision"], "adapter_sha256": prov["adapter_sha256"],
            "adaptateur_v2_verifie": sha_adapt is not None, "format": prov.get("gguf_format"),
            "llama_cpp_commit": prov.get("llama_cpp_commit")}


def verifier_llm_v2(provenance=PROVENANCE_V2, dossier=DOSSIER_V2):
    """GGUF du LLM v2 et provenance (config/llm_v2_provenance.json) : SHA-256 identiques, sinon erreur."""
    if not Path(provenance).exists():
        raise FileNotFoundError(f"{provenance} absent : etape Colab de docs/PROTOCOLE_FIX4C.md non faite")
    prov = json.loads(Path(provenance).read_text(encoding="utf-8"))
    gguf = Path(dossier) / prov["gguf"]
    sha_gguf = sha256(gguf)
    if sha_gguf != prov["gguf_sha256"]:
        raise RuntimeError(f"GGUF {gguf.name} : SHA-256 different de config/llm_v2_provenance.json")
    return gguf, {"gguf": gguf.name, "gguf_sha256": sha_gguf, "base_model": prov["base_model"],
                  "base_revision": prov["base_revision"], "adapter_sha256": prov["adapter_sha256"],
                  "chat_format": prov["chat_format"], "base_retenue": prov.get("base_retenue"),
                  "epoque": prov.get("epoque_retenue"), "format": prov.get("gguf_format"),
                  "llama_cpp_commit": prov.get("llama_cpp_commit")}


def corriger_ids(ids, bos, eos):
    """BOS + jetons llama.cpp du prompt, sans l'espace insere apres chaque </s> (= ids du tokenizer HF)."""
    out = [int(bos)]
    for i, t in enumerate(ids):
        if int(t) == SPM_ESPACE and i > 0 and int(ids[i - 1]) == eos:
            continue
        out.append(int(t))
    return out


def ids_prompt(llm, texte, fmt):
    """Jetons du prompt identiques a ceux du tokenizer HF : zephyr (TinyLlama, SentencePiece) = BOS + correction de
    l'espace apres </s> ; chatml (Qwen2.5, BPE) = jetons tels quels, sans BOS (le tokenizer HF n'en ajoute pas)."""
    ids = llm.tokenize(texte.encode("utf-8"), add_bos=False, special=True)
    if fmt == "zephyr":
        return corriger_ids(ids, llm.token_bos(), llm.token_eos())
    if fmt == "chatml":
        return [int(t) for t in ids]
    raise ValueError(f"format de conversation inconnu : {fmt}")


def generer_v2(llm, entree, params, fmt="zephyr"):
    """Trois etapes : ANALYSIS (fin du prompt), puis RESPOND et RECOVER imposes par le code. Retourne le rapport
    final (DETECT du code + sections), les sections et le detail des etapes. fmt : gabarit de la base
    (config/llm_v2_provenance.json, chat_format)."""
    texte, sections, etapes = rapports_v2.chat_prefixe(entree, fmt), {}, []
    llm.reset()
    for k, s in enumerate(rapports_v2.SECTIONS_LLM):
        if k:
            texte += f"\n\n{s}\n"
        ids = ids_prompt(llm, texte, fmt)
        t0 = time.perf_counter()
        r = llm.create_completion(ids, **dict(params, max_tokens=rapports_v2.MAX_TOKENS[s],
                                               stop=rapports_v2.STOP))
        sections[s] = rapports_v2.nettoyer(r["choices"][0]["text"])
        texte += sections[s]
        etapes.append({"section": s, "jetons_prompt": len(ids), "jetons_generes": r["usage"]["completion_tokens"],
                       "fin": r["choices"][0]["finish_reason"], "duree_s": round(time.perf_counter() - t0, 2)})
    return rapports_v2.assembler(entree, sections), sections, etapes


def ecrire_json(chemin, objet):
    tmp = chemin.with_suffix(chemin.suffix + ".tmp")
    tmp.write_text(json.dumps(objet, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, chemin)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--entrees")
    ap.add_argument("--sortie")
    ap.add_argument("--modele", choices=("nb08b", "v2_rev3"), default="nb08b")
    ap.add_argument("--verifier", choices=("nb08b", "v2_rev3"), default=None, help="verification seule du LLM")
    ap.add_argument("--limite", type=int, default=None, help="essai : n premieres entrees")
    ap.add_argument("--max-tokens", type=int, default=rapports.PARAMS_LLM["max_tokens"])
    a = ap.parse_args(argv)
    if a.verifier:
        info = verifier_llm() if a.verifier == "nb08b" else verifier_llm_v2()[1]
        print(f"OK — LLM {a.verifier} : GGUF {info['gguf']} (SHA-256 {info['gguf_sha256'][:16]}…) conforme a sa "
              f"provenance ; base {info['base_model']} (gabarit {info.get('chat_format', 'zephyr')}) ; adaptateur "
              f"{info['adapter_sha256'][:16]}…", flush=True)
        return
    if not (a.entrees and a.sortie):
        ap.error("--entrees et --sortie requis")
    v2 = a.modele == "v2_rev3"
    suffixe = "__llm_v2.json" if v2 else "__llm.json"
    entrees = sorted(Path(a.entrees).glob("*.json"))[:a.limite]
    sortie = paths.assert_inside_v2(Path(a.sortie).resolve())
    sortie.mkdir(parents=True, exist_ok=True)
    gguf, llm_info = verifier_llm_v2() if v2 else (GGUF, None)
    a_faire = []
    for f in entrees:
        entree = json.loads(f.read_text(encoding="utf-8"))
        cible = sortie / f"{entree['alerte']}{suffixe}"
        if cible.exists():
            ancien = json.loads(cible.read_text(encoding="utf-8"))
            if ancien.get("empreinte_entree") == rapports.empreinte(entree) and \
                    (not v2 or ancien["llm"]["gguf_sha256"] == llm_info["gguf_sha256"]):
                continue
        a_faire.append((entree, cible))
    print(f"{len(entrees)} entree(s), {len(entrees) - len(a_faire)} rapport(s) deja faits, {len(a_faire)} a generer",
          flush=True)
    if not a_faire:
        return
    if not v2:
        llm_info = verifier_llm()
    from llama_cpp import Llama
    t0 = time.perf_counter()
    llm = Llama(model_path=str(gguf), n_ctx=N_CTX, n_threads=THREADS, n_batch=512, seed=rapports.PARAMS_LLM["seed"],
                last_n_tokens_size=N_CTX, verbose=False)
    print(f"OK — LLM {a.modele} charge en {time.perf_counter() - t0:.1f} s ({llm_info['base_model']}, "
          f"{llm_info['format']}, GGUF {llm_info['gguf_sha256'][:12]}…)", flush=True)
    params = dict(rapports.PARAMS_LLM, max_tokens=a.max_tokens)
    for n, (entree, cible) in enumerate(a_faire, 1):
        if v2:
            t1 = time.perf_counter()
            texte, sections, etapes = generer_v2(llm, entree, params, llm_info["chat_format"])
            duree = time.perf_counter() - t1
            controle = rapports.controle_sortie(texte, entree)
            ecrire_json(cible, {"alerte": entree["alerte"], "type": "llm_v2", "texte": texte, "sections": sections,
                                "controle": controle, "empreinte_entree": rapports.empreinte(entree),
                                "prompt": rapports_v2.chat_prefixe(entree, llm_info["chat_format"]), "params": params,
                                "etapes": etapes,
                                "jetons_generes": sum(e["jetons_generes"] for e in etapes),
                                "duree_s": round(duree, 2), "llm": llm_info})
        else:
            prompt = rapports.chat_prompt(entree)
            ids = corriger_ids(llm.tokenize(prompt.encode("utf-8"), add_bos=False, special=True),
                               llm.token_bos(), llm.token_eos())
            llm.reset()
            t1 = time.perf_counter()
            r = llm.create_completion(ids, **params)
            texte = r["choices"][0]["text"].strip()
            duree = time.perf_counter() - t1
            controle = rapports.controle_sortie(texte, entree)
            ecrire_json(cible, {"alerte": entree["alerte"], "type": "llm", "texte": texte, "controle": controle,
                                "empreinte_entree": rapports.empreinte(entree), "prompt": prompt, "params": params,
                                "jetons_prompt": len(ids), "jetons_generes": r["usage"]["completion_tokens"],
                                "fin": r["choices"][0]["finish_reason"], "duree_s": round(duree, 2),
                                "llm": llm_info})
        print(f"[{n}/{len(a_faire)}] {entree['alerte']} {entree['classe_predite']} : {duree:.0f} s, "
              f"{'conforme' if controle['conforme'] else 'NON conforme : ' + '; '.join(controle['motifs'])}",
              flush=True)


if __name__ == "__main__":
    main()
