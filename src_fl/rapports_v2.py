"""Rapport v2 hybride ancre (docs/PROTOCOLE_FIX4C.md) : DETECT ecrit par le code, ANALYSIS / RESPOND /
RECOVER par le LLM v2.

- DETECT : section DETECT du rapport a gabarits (rapports.rapport_gabarit), faits verifies ; jamais
  reecrite par le LLM.
- Prompt : faits de l'entree (rapports.prompt_utilisateur, sans sa consigne finale), niveau de confiance (seuil de
  config/playbooks.json), glossaire des 5 features (config/glossaire_features.json) et actions de la famille
  (config/playbooks.json). Le prompt se termine par l'en-tete ANALYSIS ; RESPOND et RECOVER sont imposes par le code
  (generation en trois etapes, src_fl/llm_rapports.py).
- Cible d'affinage : construite UNIQUEMENT a partir de l'entree, du glossaire et des playbooks (cible()).
- Rapport final = DETECT (code) + ANALYSIS + RESPOND + RECOVER ; controle de sortie et fidelite des rapports ancres
  (rapports.controle_sortie, rapports.verifier_faits) appliques au rapport final complet, sans modification.
Python pur (env_v2, env_llm, Colab).
"""
import json
from functools import lru_cache
from pathlib import Path

from . import mitre, rapports

ROOT = Path(__file__).resolve().parents[1]
GLOSSAIRE = ROOT / "config" / "glossaire_features.json"
PLAYBOOKS = ROOT / "config" / "playbooks.json"
SECTIONS_LLM = ("ANALYSIS", "RESPOND", "RECOVER")
STOP = ["\nDETECT", "\nANALYSIS", "\nRESPOND", "\nRECOVER", "</s>", "<|im_end|>", "<|endoftext|>"]
MAX_TOKENS = {"ANALYSIS": 300, "RESPOND": 160, "RECOVER": 160}
SYSTEME_V2 = ("You are a SOC analyst specializing in IoT security. The DETECT section of the report is written by "
              "the system from verified facts: do not rewrite it. Write only the sections ANALYSIS, RESPOND and "
              "RECOVER. Use only the supplied facts, the feature glossary and the playbook actions; copy numbers "
              "exactly as supplied; never invent hosts, indicators, tools or metrics. The MITRE ATT&CK technique, if "
              "supplied, is context for the analyst, never an attribution.")


@lru_cache(maxsize=2)
def glossaire(chemin=None):
    g = json.loads(Path(chemin or GLOSSAIRE).read_text(encoding="utf-8"))
    for f, e in g["features"].items():
        if not e.get("sens") or ("definition_neto2023" not in e):
            raise ValueError(f"glossaire : entree incomplete pour {f}")
    return g


@lru_cache(maxsize=2)
def playbooks(chemin=None):
    p = json.loads(Path(chemin or PLAYBOOKS).read_text(encoding="utf-8"))
    actions = [p["a_confirmer"]] + [x for f in p["familles"].values() for x in f["respond"] + f["recover"]]
    for x in actions:
        if x["source"] not in p["sources"] or x["csf"] not in p["categories_csf"] or not x["action"]:
            raise ValueError(f"playbooks : action sans source ou categorie valide : {x}")
    for c, fam in p["classes"].items():
        if fam not in p["familles"]:
            raise ValueError(f"playbooks : famille inconnue {fam} pour {c}")
    return p


def famille(classe):
    e = mitre.entree(classe)
    if e is None:
        raise KeyError(f"classe inconnue : {classe}")
    return playbooks()["classes"][e["classe"]]


def confiance_basse(entree):
    return float(entree["score"]) < float(playbooks()["seuil_a_confirmer"])


def actions(entree):
    """(respond, recover) : textes des actions de la famille de la classe, avec l'action « a confirmer » en tete
    de RESPOND si la confiance est basse. Seules actions admises dans la cible."""
    p = playbooks()
    fam = p["familles"][famille(entree["classe_predite"])]
    respond = ([p["a_confirmer"]["action"]] if confiance_basse(entree) else []) + [x["action"] for x in fam["respond"]]
    return respond, [x["action"] for x in fam["recover"]]


def bloc_detect(entree):
    """Section DETECT du rapport a gabarits (faits verifies), reprise a l'identique."""
    detect, sep, _ = rapports.rapport_gabarit(entree).partition("\n\nRESPOND\n")
    assert sep and detect.startswith("DETECT\n"), "gabarit FIX 4a inattendu"
    return detect


def prompt_utilisateur_v2(entree):
    base, _, consigne = rapports.prompt_utilisateur(entree).rpartition("\n")
    assert consigne.startswith("Please provide"), consigne
    fam_nom = famille(entree["classe_predite"])
    fam = playbooks()["familles"][fam_nom]
    respond, recover = actions(entree)
    g = glossaire()["features"]
    niveau = ("low: the alert is to be confirmed before any blocking action" if confiance_basse(entree)
              else "high")
    return "\n".join([
        base.rstrip(), "", f"CONFIDENCE LEVEL: {niveau}", "",
        "FEATURE GLOSSARY (CICIoT2023; values are standardized window means, above or below the training mean):",
        *[f"  - {f['feature']}: {g[f['feature']]['sens']}" for f in entree["top_features"]], "",
        f"ATTACK FAMILY: {fam_nom} ({fam['description']})", "",
        "PLAYBOOK RESPOND ACTIONS:", *[f"  - {x}" for x in respond], "",
        "PLAYBOOK RECOVER ACTIONS:", *[f"  - {x}" for x in recover], "",
        "The DETECT section is already written. Write the sections ANALYSIS, RESPOND and RECOVER."])


# Gabarits de conversation des modeles de base candidats (modification declaree du 10/10/2026) :
#  zephyr : TinyLlama-1.1B-Chat-v1.0 ; chatml : Qwen2.5-1.5B-Instruct. Verifies contre apply_chat_template du
#  tokenizer de chaque base (llm_v2_colab.verifier_format, sur Colab ; tests locaux).
FORMATS = {
    "zephyr": {"message": "<|{role}|>\n{contenu}</s>\n", "assistant": "<|assistant|>\n", "fin": "</s>"},
    "chatml": {"message": "<|im_start|>{role}\n{contenu}<|im_end|>\n", "assistant": "<|im_start|>assistant\n",
               "fin": "<|im_end|>"},
}


def chat(messages, fmt="zephyr"):
    """Texte du gabarit pour [(role, contenu)], termine par l'ouverture du tour assistant."""
    f = FORMATS[fmt]
    return "".join(f["message"].format(role=r, contenu=c) for r, c in messages) + f["assistant"]


def chat_prefixe(entree, fmt="zephyr"):
    """Prompt complet (gabarit du modele de base) termine par l'en-tete ANALYSIS."""
    return chat([("system", SYSTEME_V2), ("user", prompt_utilisateur_v2(entree))], fmt) + "ANALYSIS\n"


def cible(entree):
    """Sections cibles de l'affinage, construites seulement depuis l'entree, le glossaire et les playbooks."""
    g = glossaire()["features"]
    classe = entree["classe_predite"]
    analysis = []
    for f in entree["top_features"]:
        cote = "above" if f["valeur"] > 0 else "below" if f["valeur"] < 0 else "at"
        analysis.append(f"- {f['feature']} ({g[f['feature']]['sens']}): SHAP {f['shap']:+.4f}, "
                        f"{'raises' if f['shap'] > 0 else 'lowers'} the score of {classe}; window value "
                        f"{f['valeur']:.4g}, {cote} the training mean.")
    analysis.append(f"- The attention of the model peaks at T{entree['pas_attention_max']} of 15.")
    if confiance_basse(entree):
        analysis.append(f"- Model confidence {entree['score'] * 100:.1f}% is low: the alert is to be confirmed "
                        f"before any blocking action.")
    else:
        analysis.append(f"- Model confidence {entree['score'] * 100:.1f}%: the evidence above supports the "
                        f"{classe} classification.")
    m = entree["mitre"]
    fam = playbooks()["familles"][famille(classe)]
    if m["technique_id"]:
        analysis.append(f"- ATT&CK context (not an attribution): {m['technique_id']} - {m['technique_nom']}, "
                        f"consistent with a {fam['description']}.")
    else:
        analysis.append("- ATT&CK context: not associated (no reliable mapping in the project table).")
    respond, recover = actions(entree)
    return {"ANALYSIS": "\n".join(analysis), "RESPOND": "\n".join(f"- {x}" for x in respond),
            "RECOVER": "\n".join(f"- {x}" for x in recover)}


def texte_assistant(sections):
    """Texte d'entrainement de l'assistant (commence par l'en-tete ANALYSIS, comme le prefixe du prompt)."""
    return "\n\n".join(f"{s}\n{sections[s].strip()}" for s in SECTIONS_LLM)


def assembler(entree, sections):
    """Rapport final : DETECT (code) puis les trois sections du LLM, en-tetes imposes par le code."""
    return bloc_detect(entree) + "\n\n" + texte_assistant(sections)


def nettoyer(texte):
    """Texte d'une etape : coupe a la premiere sequence d'arret (en-tete d'une autre section ou fin)."""
    fin = min([i for i in (texte.find(s) for s in STOP) if i >= 0], default=len(texte))
    return texte[:fin].strip()


MOTS_MIN = 15


def mots(texte):
    """Mots d'un texte : sequences separees par des blancs contenant au moins une lettre ou un chiffre."""
    return [m for m in (texte or "").split() if any(c.isalnum() for c in m)]


def normaliser_action(ligne):
    return ligne.strip().lstrip("-*•0123456789.) ").strip().rstrip(".").strip().lower()


def contenu_llm(sections, entree, mots_min=MOTS_MIN):
    """Critere 5 de docs/PROTOCOLE_FIX4C.md, sur les sections generees par le LLM (jamais le DETECT du code) :
    ANALYSIS, RESPOND et RECOVER ont chacune au moins mots_min mots, et au moins une ligne RESPOND reprend une
    action RESPOND de la famille predite (playbooks ; l'action generique « a confirmer » ne compte pas)."""
    fam = playbooks()["familles"][famille(entree["classe_predite"])]
    admises = {normaliser_action(x["action"]) for x in fam["respond"]}
    n_mots = {s: len(mots((sections or {}).get(s, ""))) for s in SECTIONS_LLM}
    lignes = [normaliser_action(l) for l in (sections or {}).get("RESPOND", "").splitlines() if l.strip()]
    sections_ok = all(n >= mots_min for n in n_mots.values())
    action_ok = any(l in admises for l in lignes)
    return {"mots": n_mots, "sections_non_vides": sections_ok, "action_respond_playbook": action_ok,
            "ok": sections_ok and action_ok}


def decouper(texte):
    """{section: contenu} d'un rapport final (en-tetes seuls sur leur ligne)."""
    out, courant = {}, None
    for ligne in texte.splitlines():
        if ligne.strip() in ("DETECT", *SECTIONS_LLM):
            courant = ligne.strip()
            out[courant] = []
        elif courant:
            out[courant].append(ligne)
    return {k: "\n".join(v).strip() for k, v in out.items()}
