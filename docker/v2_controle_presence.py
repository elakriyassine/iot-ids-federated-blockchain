"""Controle de la presence XMPP d'un run Docker v2, appele par v2_run_scenario.ps1 avant la verification on-chain.

  python -B docker/v2_controle_presence.py --run docker/output/run_<scenario>[_fumee]

OK (code 0) si chaque round de aggregateur/historique.json a les 5 agents presents a son ouverture :
  - historique.json : presence.presents = les 5 agents, presence.absents vide ;
  - aggregateur/journal.log, rejoue ligne a ligne (l'agregateur journalise chaque changement d'etat de presence) :
    a la ligne 'Rxx etat COLLECTE' (fin de l'ouverture du round), chacun des 5 agents a ete vu
    'presence XMPP : <agent>@<domaine> disponible' sans 'indisponible' posterieur ; aucune ligne
    'Rxx presence XMPP : absents'. Les 'indisponible' apres la derniere ouverture (deconnexion en fin de run) sont
    sans effet.
Sinon code 1 et un motif par ecart. Lecture seule. Remplace le controle PowerShell, qui lisait mal historique.json
sous PowerShell 5.1 (ConvertFrom-Json passe le tableau entier comme un seul objet dans le pipeline).
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fl_v2.identites import NOM_PAR_SERVICE, NOMS  # noqa: E402

PRESENCE = re.compile(r"\| presence XMPP : ([^@\s]+)@\S+ (disponible|indisponible) \(")
OUVERTURE = re.compile(r"\| R(\d+) etat COLLECTE\s*$")
ABSENTS = re.compile(r"\| R(\d+) presence XMPP : absents (.*)$")


def presence_journal(lignes):
    """Rejoue le journal : {round: agents non disponibles a la fin de l'ouverture}, [lignes 'absents']."""
    disponibles, manquants, absents = {}, {}, []
    for ligne in lignes:
        m = PRESENCE.search(ligne)
        if m and m.group(1) in NOM_PAR_SERVICE:
            disponibles[NOM_PAR_SERVICE[m.group(1)]] = m.group(2) == "disponible"
        elif (m := OUVERTURE.search(ligne)):
            manquants[int(m.group(1))] = [n for n in NOMS if not disponibles.get(n)]
        elif (m := ABSENTS.search(ligne)):
            absents.append(f"R{int(m.group(1))} absents {m.group(2)}")
    return manquants, absents


def controler(dossier_agregateur):
    """Liste des ecarts (vide = presence des 5 agents detectee a chaque round)."""
    d = Path(dossier_agregateur)
    if not (d / "historique.json").exists() or not (d / "journal.log").exists():
        return [f"{d} : historique.json ou journal.log absent"]
    historique = json.loads((d / "historique.json").read_text(encoding="utf-8"))
    manquants, ecarts = presence_journal((d / "journal.log").read_text(encoding="utf-8").splitlines())
    if not historique:
        ecarts.append("historique.json : aucun round")
    for h in historique:
        r, p = h["round"], h.get("presence") or {}
        if p.get("presents") != list(NOMS) or p.get("absents") != []:
            ecarts.append(f"R{r} historique : presents {p.get('presents')}, absents {p.get('absents')}")
        if r not in manquants:
            ecarts.append(f"R{r} journal : ouverture du round (etat COLLECTE) absente")
        elif manquants[r]:
            ecarts.append(f"R{r} journal : jamais vus disponibles a l'ouverture : {manquants[r]}")
    return ecarts


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True, help="dossier docker/output/run_<scenario>[_fumee]")
    run = Path(ap.parse_args().run)
    historique = run / "aggregateur" / "historique.json"
    ecarts = controler(run / "aggregateur")
    if ecarts:
        print("NON - presence XMPP : " + " ; ".join(ecarts))
        sys.exit(1)
    n = len(json.loads(historique.read_text(encoding="utf-8")))
    print(f"OK - presence XMPP : 5 agents detectes disponibles a l'ouverture de chacun des {n} round(s)")


if __name__ == "__main__":
    main()
