"""
Tableau des resultats VAL de 08d pour docs/PROTOCOLE_FIX4C.md, section 8, produit a partir de
config/llm_v2_provenance.json (champ selection_val), sans recopie a la main.

Lecture seule : config/llm_v2_provenance.json, results/llm_v2/affinage/fix4c_entrainement.json,
docs/PROTOCOLE_FIX4C.md. Aucune ecriture : le tableau est affiche ; --verifier controle qu'il figure a l'identique dans
le protocole.

Lancement (Python systeme, sans .pyc), depuis la racine :
    python -B analysis/fix4c_tableau_val.py [--verifier]
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
NOMS = {"tinyllama": "TinyLlama-1.1B-Chat-v1.0", "qwen2.5": "Qwen2.5-1.5B-Instruct"}


def pct(x, d=1):
    return f"{100 * x:.{d}f} %".replace(".", ",")


def num(x, d):
    return f"{x:.{d}f}".replace(".", ",")


def tableau():
    p = json.loads((ROOT / "config" / "llm_v2_provenance.json").read_text(encoding="utf-8"))
    e = json.loads((ROOT / "results" / "llm_v2" / "affinage" / "fix4c_entrainement.json").read_text(encoding="utf-8"))
    assert p["selection_val"] == e["choix"]["resultats_val"] and p["base_retenue"] == e["choix"]["base_retenue"]
    lignes = ["| Base | Époque retenue | n VAL | Critère 5 | Faits non vérifiables (taux moyen) | Conformité | "
              "MITRE conforme | Perte VAL | Paramètres |",
              "|---|---|---|---|---|---|---|---|---|"]
    for b, r in p["selection_val"].items():
        nom = f"**{NOMS[b]}** (retenue)" if b == p["base_retenue"] else NOMS[b]
        lignes.append(f"| {nom} | {r['epoque']} | {r['n']} | {pct(r['part_critere5'])} | "
                      f"{pct(r['taux_non_verifiables_moyen'], 2)} | {pct(r['conformite'])} | "
                      f"{pct(r['mitre_conforme'])} | {num(r['perte_val'], 4)} | {num(r['n_parametres'] / 1e9, 2)} G |")
    return "\n".join(lignes)


if __name__ == "__main__":
    t = tableau()
    print(t)
    if "--verifier" in sys.argv:
        doc = (ROOT / "docs" / "PROTOCOLE_FIX4C.md").read_text(encoding="utf-8")
        assert t in doc, "tableau VAL du protocole (section 8) different de config/llm_v2_provenance.json"
        print("OK — tableau VAL du protocole identique a config/llm_v2_provenance.json")
