"""Identites des agents : identifiant Docker, nom de la simulation (src_fl.partitions.CLIENTS), index, adresse Besu."""
import json
from pathlib import Path

# (identifiant Docker / Besu, nom de la simulation) dans l'ordre canonique de la simulation (index = position)
AGENTS = (("esp32", "ESP32"), ("rpizero", "RPi_Zero"), ("rpi3", "RPi_3"), ("jetson", "Jetson_Nano"),
          ("gateway", "Gateway"))
NOMS = tuple(nom for _, nom in AGENTS)
NOM_PAR_SERVICE = dict(AGENTS)
SERVICE_PAR_NOM = {nom: service for service, nom in AGENTS}
INDEX = {nom: i for i, nom in enumerate(NOMS)}
AGREGATEUR = "aggregateur"


def ordre_canonique(noms):
    """Ordre de la simulation (CLIENTS), independant de l'ordre d'arrivee des messages."""
    return sorted(noms, key=INDEX.__getitem__)


def adresses(chemin_reseau):
    """{nom de simulation: adresse, 'aggregateur': adresse} lus dans network_config.json (donnees publiques)."""
    config = json.loads(Path(chemin_reseau).read_text(encoding="utf-8"))
    par_service = {a["name"]: a["address"] for a in config["fl_agents"]}
    resultat = {NOM_PAR_SERVICE[s]: par_service[s] for s in NOM_PAR_SERVICE}
    resultat[AGREGATEUR] = config["aggregator"]["address"]
    return resultat
