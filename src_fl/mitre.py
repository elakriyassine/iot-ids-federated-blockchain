"""Table MITRE ATT&CK unique de la v2 : lecture de config/mitre_mapping.json.

Seule source de verite pour la correspondance classe CICIoT2023 -> technique ATT&CK (NB08b v2, rapports, dashboard,
demos, llm-reporter). Une classe sans correspondance fiable a une technique nulle, affichee « non associé » : jamais
de technique par defaut. La correspondance est un CONTEXTE pour l'analyste, jamais une attribution.
Python pur (aucune dependance) : utilisable dans env_v2, env_llm et les conteneurs.
"""
import json
import os
import re
from functools import lru_cache
from pathlib import Path

CHEMIN = Path(os.environ.get("PFE_MITRE_MAPPING") or Path(__file__).resolve().parents[1] / "config" / "mitre_mapping.json")
ID_RE = re.compile(r"^T\d{4}(?:\.\d{3})?$")
ID_DANS_TEXTE = re.compile(r"\bT\d{4}(?:\.\d{3})?\b")
TACTIQUES = ("Reconnaissance", "Resource Development", "Initial Access", "Execution", "Persistence",
             "Privilege Escalation", "Defense Evasion", "Credential Access", "Discovery", "Lateral Movement",
             "Collection", "Command and Control", "Exfiltration", "Impact")
NIVEAUX = ("explicite", "generale", "parent")


@lru_cache(maxsize=4)
def charger(chemin=None):
    """Table complete, validee (format des ID, tactiques, URL, niveau) ; leve ValueError si incoherente."""
    table = json.loads(Path(chemin or CHEMIN).read_text(encoding="utf-8"))
    for cle in ("version_attack", "consulte_le", "source_classes", "libelle_non_associe", "usage", "classes"):
        if cle not in table:
            raise ValueError(f"mitre_mapping.json : champ {cle} absent")
    for classe, e in table["classes"].items():
        tid = e.get("technique_id")
        if tid is None:
            if e.get("technique_nom") or e.get("tactiques") or e.get("url"):
                raise ValueError(f"{classe} : technique nulle mais nom, tactique ou URL renseignes")
            continue
        if not ID_RE.match(tid):
            raise ValueError(f"{classe} : ID ATT&CK invalide {tid!r}")
        if not e.get("technique_nom") or not e.get("tactiques") or not set(e["tactiques"]) <= set(TACTIQUES):
            raise ValueError(f"{classe} : nom ou tactiques invalides")
        if e.get("url") != "https://attack.mitre.org/techniques/" + tid.replace(".", "/") + "/":
            raise ValueError(f"{classe} : URL incoherente avec {tid}")
        if e.get("niveau") not in NIVEAUX:
            raise ValueError(f"{classe} : niveau {e.get('niveau')!r} hors {NIVEAUX}")
    return table


def normaliser(classe):
    return str(classe).upper().replace("_", "").replace("-", "")


def entree(classe):
    """Entree de la classe (copie), ou None si la classe est inconnue de la table. Accepte les variantes de casse
    et de separateurs (DDoS-ICMP_FLOOD = DDOS-ICMP_FLOOD)."""
    classes = charger()["classes"]
    if classe in classes:
        return dict(classes[classe], classe=classe)
    for c, e in classes.items():
        if normaliser(c) == normaliser(classe):
            return dict(e, classe=c)
    return None


def technique(classe):
    """(id, nom) de la classe ; (None, 'non associé') si aucune technique ; KeyError si classe inconnue."""
    e = entree(classe)
    if e is None:
        raise KeyError(f"classe inconnue de config/mitre_mapping.json : {classe}")
    if e["technique_id"] is None:
        return None, charger()["libelle_non_associe"]
    return e["technique_id"], e["technique_nom"]


def tactiques_de(technique_id):
    """Tactiques d'une technique presente dans la table (meme parent accepte), sinon None : jamais devinees."""
    if not technique_id:
        return None
    for e in charger()["classes"].values():
        if e["technique_id"] == technique_id:
            return list(e["tactiques"])
    parent = str(technique_id).split(".")[0]
    for e in charger()["classes"].values():
        if e["technique_id"] and e["technique_id"].split(".")[0] == parent:
            return list(e["tactiques"])
    return None


def ids_table():
    return sorted({e["technique_id"] for e in charger()["classes"].values() if e["technique_id"]})


def controler_ids(texte, classe):
    """Controle de sortie d'un rapport : chaque ID ATT&CK cite doit etre dans la table ET etre celui de la classe ;
    une classe sans technique ne doit citer aucun ID. Retourne {conforme, ids_cites, attendu, motifs}."""
    attendu = technique(classe)[0]
    cites = sorted(set(ID_DANS_TEXTE.findall(texte or "")))
    motifs = [f"{i} absent de la table" for i in cites if i not in ids_table()]
    motifs += [f"{i} different de la technique de {classe} ({attendu or 'non associé'})"
               for i in cites if i in ids_table() and i != attendu]
    if attendu and attendu not in cites:
        motifs.append(f"technique attendue {attendu} non citee")
    return {"conforme": not motifs, "ids_cites": cites, "attendu": attendu, "motifs": motifs}


# Ce que designent, dans ATT&CK, des ID enregistres par des artefacts historiques (rapports NB08b) et absents de la
# table : description d'un ID, pas une correspondance de classe.
IDS_HISTORIQUES = {
    "T0883": "Internet Accessible Device (matrice ATT&CK for ICS, accès initial), pas une inondation réseau",
    "T1557.004": "Evil Twin ; le libellé « DNS Spoofing » de ce rapport n'est pas un nom ATT&CK officiel",
}


def note_id_enregistre(classe, id_enregistre):
    """Note pour un ID enregistre par un artefact historique (rapport NB08b) qui differe de la technique de la
    table ; None s'il est identique, sous-technique de celui de la table, ou absent pour une classe non associee."""
    saved = None if id_enregistre in (None, "", "NONE") else str(id_enregistre)
    if entree(classe) is None:
        return f"Classe {classe} absente de la table unique (config/mitre_mapping.json) : ID enregistré {saved} non comparé."
    canon, nom = technique(classe)
    if saved == canon or (saved and canon and saved.startswith(canon + ".")):
        return None
    desc = f" = {IDS_HISTORIQUES[saved]}" if saved in IDS_HISTORIQUES else ""
    table = f"{canon} ({nom})" if canon else charger()["libelle_non_associe"]
    return (f"ID enregistré {saved or 'absent'}{desc}. Technique de la table unique (config/mitre_mapping.json, "
            f"{charger()['version_attack'].split(' (')[0]}) : {table}.")


def provenance_dashboard():
    """Vue des entrees associees au format MITRE_PROVENANCE du dashboard (cles en majuscules)."""
    t = charger()
    vue = {}
    for c, e in t["classes"].items():
        if e["technique_id"] is None:
            continue
        vue[c.upper()] = {"mitre_map_key": c, "technique_id": e["technique_id"], "technique_name": e["technique_nom"],
                          "tactics": list(e["tactiques"]), "attack_url": e["url"], "attack_consulted": t["consulte_le"],
                          "attack_version": t["version_attack"],
                          "confidence": "CONFIRMÉ" if e["niveau"] == "explicite" else "PLAUSIBLE",
                          "level": e["niveau"], "ciciot2023": e["description_ciciot2023"],
                          "ciciot2023_source": t["source_classes"], "rationale": e["justification"],
                          "attack_quote": e["citation_attack"]}
    return vue
