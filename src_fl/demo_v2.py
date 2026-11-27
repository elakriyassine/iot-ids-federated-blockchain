r"""Couche commune des demos de la v2 (demo_lab, demo_soc, dashboard) : tout est lu, rien n'est ecrit.

- modele_demo() : config/modele_demo.json (fichier, SHA-256 verifie maintenant, provenance, F1 VAL / TEST), nom et
  nombre de parametres de l'architecture (src_fl.modele) ;
- rapport_demo() : results/metrics/fix4c_resume.json, champ rapport_demo (regle fixee avant le calcul de 08e) ;
- llm_v2() : config/llm_v2_provenance.json (base retenue sur VAL, epoque, GGUF) ;
- explication et entree de l'instance affichee : xai.expliquer_instance (SHAP de NB08a v2 sur CETTE fenetre) puis
  rapports.construire_entree (faits du rapport) ;
- rapport_incident() : rapport hybride du LLM v2 (DETECT ecrit par le code, ANALYSIS / RESPOND / RECOVER par le LLM)
  si rapport_demo = llm_v2 et si le serveur LLM v2 repond, sinon rapport a gabarits, affiche comme tel ;
- origine_sections() : badge de provenance de chaque section (code ou LLM) ;
- runs multi-agents (src_fl.runs_v2) : run de la demo, vue d'un round, verification hors ligne, references locales
  pour la lecture du contrat (Verify on Blockchain).

Serveur LLM v2 : demarre A LA MAIN dans C:\PFE_IOT\env_llm (demo_lab\llm_server\start_llm.ps1 --modele v2_rev3),
127.0.0.1:18504, generation par src_fl.llm_rapports.generer_v2 (meme code que 08e). Les demos ne le demarrent jamais.
"""
import hashlib
import http.client
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_MODELE = ROOT / "config" / "modele_demo.json"
RESUME_FIX4C = ROOT / "results" / "metrics" / "fix4c_resume.json"
PROVENANCE_LLM_V2 = ROOT / "config" / "llm_v2_provenance.json"
LLM_HOTE, LLM_PORT = "127.0.0.1", 18504
SCENARIO_DEMO = "2att_collusion_r1"          # run affiche par defaut (2 attaquants exclus au round 7)
ORIGINE = {"DETECT": "code", "ANALYSIS": "LLM", "RESPOND": "LLM", "RECOVER": "LLM"}
LIBELLE_ORIGINE = {"code": "écrit par le code (faits vérifiés)", "LLM": "rédigé par le LLM v2",
                   "gabarit": "gabarit (texte fixe, pas un LLM)"}


def _json(chemin):
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def sha256_fichier(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


# ------------------------------------------------------------------------------------------ configuration
@lru_cache(maxsize=1)
def modele_demo():
    """Modele de la demo : config/modele_demo.json (jamais ecrit) et SHA-256 du fichier recalcule maintenant."""
    from src_fl.modele import MSCNN_BiLSTM_Attention, N_PARAMETRES
    c = _json(CONFIG_MODELE)
    sha = sha256_fichier(ROOT / c["fichier"])
    return {"nom": MSCNN_BiLSTM_Attention.__name__.replace("_", "-"), "n_parametres": N_PARAMETRES,
            "fichier": c["fichier"], "sha256": c["sha256"], "sha256_ok": sha == c["sha256"],
            "provenance": c["provenance"], "f1_macro_val": c["f1_macro_val"], "f1_macro_test": c["f1_macro_test"],
            "date": c["date"], "regle": c["regle"], "protocole": c["protocole"], "source": "config/modele_demo.json"}


def rapport_demo():
    """Rapport affiche par la demo, lu dans fix4c_resume.json (rapport_demo) : 'llm_v2' ou 'gabarit'."""
    r = _json(RESUME_FIX4C)
    assert r["rapport_demo"] in ("llm_v2", "gabarit"), r["rapport_demo"]
    return {"rapport": r["rapport_demo"], "llm_actuel_experimental": bool(r["llm_actuel_experimental"]),
            "criteres": dict(r["criteres_llm_v2"]), "source": "results/metrics/fix4c_resume.json"}


def llm_v2():
    p = _json(PROVENANCE_LLM_V2)
    return {"base_model": p["base_model"], "base_retenue": p["base_retenue"], "epoque": p["epoque_retenue"],
            "chat_format": p["chat_format"], "gguf": p["gguf"], "gguf_sha256": p["gguf_sha256"],
            "regle": p["regle"], "source": "config/llm_v2_provenance.json"}


# ------------------------------------------------------------------------------------ instance et rapport
def entree_instance(fenetre, alerte="DEMO", classe_reelle=None, contexte=None):
    """Explication de l'instance affichee (xai.expliquer_instance) et faits du rapport (rapports.construire_entree)."""
    from src_fl import modele_demo as md, rapports, xai
    explication = xai.expliquer_instance(fenetre, contexte)
    return explication, rapports.construire_entree(alerte, explication, md.lire_config(CONFIG_MODELE),
                                                   classe_reelle=classe_reelle)


def sante_llm(delai_s=1.0):
    """/health du serveur LLM (127.0.0.1:18504) ou None s'il ne repond pas."""
    try:
        c = http.client.HTTPConnection(LLM_HOTE, LLM_PORT, timeout=delai_s)
        c.request("GET", "/health")
        r = c.getresponse()
        corps = r.read()
        c.close()
        return json.loads(corps.decode("utf-8")) if r.status == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None


def llm_v2_disponible(sante=None):
    """Vrai si le serveur repond avec le LLM v2 (GGUF conforme a config/llm_v2_provenance.json)."""
    s = sante_llm() if sante is None else sante
    return bool(s and s.get("modele") == "v2_rev3" and s.get("provenance_ok")
                and s.get("gguf_sha256") == llm_v2()["gguf_sha256"])


def generer_llm_v2(entree, delai_s=600.0):
    """POST /rapport_v2 : rapport hybride genere par le serveur (llm_rapports.generer_v2)."""
    corps = json.dumps({"entree": entree}).encode("utf-8")
    c = http.client.HTTPConnection(LLM_HOTE, LLM_PORT, timeout=delai_s)
    c.request("POST", "/rapport_v2", body=corps, headers={"Content-Type": "application/json"})
    r = c.getresponse()
    reponse = json.loads(r.read().decode("utf-8"))
    c.close()
    if r.status != 200:
        raise RuntimeError(reponse.get("error", f"HTTP {r.status}"))
    return reponse


def rapport_incident(entree, generer=generer_llm_v2, sante=None):
    """Rapport d'incident de la demo. rapport_demo = llm_v2 et serveur v2 present : rapport hybride du LLM v2 ;
    sinon rapport a gabarits, avec la raison. Le texte n'est jamais corrige ; le controle de sortie est joint."""
    from src_fl import rapports, rapports_v2
    choix = rapport_demo()
    raison = None
    if choix["rapport"] == "llm_v2":
        if llm_v2_disponible(sante):
            r = generer(entree)
            sections = r["sections"]
            return {"type": "llm_v2", "texte": r["texte"], "sections": sections,
                    "origine": {s: ORIGINE[s] for s in ("DETECT", *rapports_v2.SECTIONS_LLM)},
                    "controle": rapports.controle_sortie(r["texte"], entree),
                    "contenu_llm": rapports_v2.contenu_llm(sections, entree), "duree_s": r.get("duree_s"),
                    "llm": r.get("llm"), "choix": choix, "raison": None}
        raison = "LLM v2 non chargé (serveur 127.0.0.1:18504 absent ou autre modèle)"
    else:
        raison = "rapport_demo = gabarit (fix4c_resume.json)"
    texte = rapports.rapport_gabarit(entree)
    return {"type": "gabarit", "texte": texte, "sections": rapports_v2.decouper(texte),
            "origine": {s: ("code" if s == "DETECT" else "gabarit") for s in rapports_v2.decouper(texte)},
            "controle": rapports.controle_sortie(texte, entree), "contenu_llm": None, "duree_s": None, "llm": None,
            "choix": choix, "raison": raison}


def origine_sections(rapport):
    """[(section, origine, libelle)] dans l'ordre du rapport."""
    return [(s, o, LIBELLE_ORIGINE[o]) for s, o in rapport["origine"].items()]


# ---------------------------------------------------------------------------------- runs multi-agents
@lru_cache(maxsize=4)
def run(scenario=SCENARIO_DEMO):
    from src_fl import runs_v2
    return runs_v2.charger_run(scenario)


def vue_sma(r, scenario=SCENARIO_DEMO):
    from src_fl import runs_v2
    return runs_v2.vue_round(run(scenario), int(r))


@lru_cache(maxsize=4)
def verification_hors_ligne(scenario=SCENARIO_DEMO):
    from src_fl import runs_v2
    return runs_v2.comparer_hors_ligne(run(scenario))


def references_onchain(scenario=SCENARIO_DEMO):
    """References locales du run pour la lecture du contrat (Verify on Blockchain) : par round, racine de Merkle
    RECALCULEE, hash du global du registre, actifs, nombre de votes et nombre attendu (contrat : n x (n - 1)) ;
    confiance et exclus du dernier round ; adresses des agents ; re-hash du modele final."""
    from src_fl import runs_v2
    rn = run(scenario)
    chaine = {x["round"]: x["racine_recalculee"] for x in runs_v2.verifier_chaine(rn["registres"][runs_v2.AGREGATEUR])}
    rounds, exclus = {}, []
    for b in rn["registres"][runs_v2.AGREGATEUR]:
        c, r = b["contenu"], b["index"]
        exclus = runs_v2.ordre(set(exclus) | set(c["nouveaux_exclus"]))
        n = len(c["actifs"])
        rounds[r] = {"root": chaine[r], "model_hash": c["global_hash"], "active": list(c["actifs"]), "n_active": n,
                     "n_votes": sum(len(v) for v in c["votes"].values()), "n_expected": n * (n - 1) if n > 1 else 0,
                     "trust": dict(c["confiance"]), "excluded": list(exclus)}
    adr = runs_v2.adresses()
    return {"scenario": scenario, "contrat": rn["contrat"]["adresse"], "rounds": rounds,
            "adresses": {a: adr[a] for a in runs_v2.NOMS}, "rehash_final": runs_v2.hash_modele_final(rn)}
