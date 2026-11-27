"""Cles d'execution et docker/.env de la v2, a partir des cles v2 generees par besu/generate_network.py.

  python -B docker/v2_keys.py      (appele par v2_besu_init.ps1 ; n'affiche aucun secret)

Ecrit besu/runtime_keys/<agent|aggregator>.key (une cle par conteneur, montee en lecture seule) et cree
docker/.env depuis .env.example avec de nouveaux mots de passe Redis et XMPP (valeurs existantes conservees).
Verifie que chaque cle correspond a l'adresse publique de network_config.json.
"""
import json
import secrets
import sys
from pathlib import Path

from eth_account import Account

DOCKER = Path(__file__).resolve().parent
sys.path.insert(0, str(DOCKER.parent))
from config.paths import assert_inside_v2  # noqa: E402

SECRETS = DOCKER / "besu" / "secrets" / "test_accounts.json"
RESEAU = DOCKER / "besu" / "network_config.json"
CLES = DOCKER / "besu" / "runtime_keys"
ENV, ENV_MODELE = DOCKER / ".env", DOCKER / ".env.example"
NOUVEAUX = ("REDIS_PASSWORD", "XMPP_PASSWORD", "XMPP_PASSWORD_ESP32", "XMPP_PASSWORD_RPIZERO", "XMPP_PASSWORD_RPI3",
            "XMPP_PASSWORD_JETSON", "XMPP_PASSWORD_GATEWAY", "XMPP_PASSWORD_AGGREGATOR")   # un mot de passe XMPP par agent


def main():
    comptes = json.loads(SECRETS.read_text(encoding="utf-8"))
    public = json.loads(RESEAU.read_text(encoding="utf-8"))
    attendues = {a["name"]: a["address"] for a in public["fl_agents"]}
    attendues["aggregator"] = public["aggregator"]["address"]
    cles = {a["name"]: a["private_key"] for a in comptes["fl_agents"]}
    cles["aggregator"] = comptes["aggregator"]["private_key"]
    assert_inside_v2(CLES).mkdir(exist_ok=True)
    for nom, cle in cles.items():
        if Account.from_key(cle).address != attendues[nom]:
            raise SystemExit(f"cle de {nom} differente de network_config.json : arret")
        (assert_inside_v2(CLES / f"{nom}.key")).write_text(cle.removeprefix("0x"), encoding="ascii")

    lignes = (ENV if ENV.exists() else ENV_MODELE).read_text(encoding="utf-8").splitlines()
    sortie, vus = [], set()
    for ligne in lignes:
        cle = ligne.split("=", 1)[0].strip()
        if cle in NOUVEAUX and ligne.strip().endswith("=CHANGE_ME"):
            ligne = f"{cle}={secrets.token_urlsafe(24)}"
        vus.add(cle)
        sortie.append(ligne)
    sortie += [f"{c}={secrets.token_urlsafe(24)}" for c in NOUVEAUX if c not in vus]
    assert_inside_v2(ENV).write_text("\n".join(sortie) + "\n", encoding="utf-8")
    print(f"OK - {len(cles)} cles d'execution ecrites dans {CLES.name}/ ; {ENV.name} : "
          f"{', '.join(NOUVEAUX)} definis (valeurs non affichees)")


if __name__ == "__main__":
    main()
