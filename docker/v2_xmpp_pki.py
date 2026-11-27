"""Autorite de certification locale et certificat TLS du serveur XMPP de la v2.

  python -B docker/v2_xmpp_pki.py      (appele par v2_besu_init.ps1 ; n'affiche aucune cle)

Ecrit docker/xmpp_pki/ (ignore par git) : ca.pem (public, monte dans chaque agent pour verifier le serveur),
ca_key.pem, prosody_cert.pem et prosody_key.pem (SAN DNS:prosody, montes dans le conteneur v2-prosody).
Ne regenere rien si le dossier existe deja (les agents et le serveur doivent partager la meme autorite).
"""
import sys
from pathlib import Path

DOCKER = Path(__file__).resolve().parent
sys.path.insert(0, str(DOCKER.parent))
sys.path.insert(0, str(DOCKER))
from config.paths import assert_inside_v2  # noqa: E402
from fl_v2 import pki  # noqa: E402

DOSSIER = DOCKER / "xmpp_pki"
DOMAINE = "prosody"


def main():
    if (DOSSIER / "ca.pem").exists() and (DOSSIER / f"{DOMAINE}_cert.pem").exists():
        print(f"OK - autorite XMPP existante conservee ({DOSSIER.name}/)")
        return
    pki.generer(assert_inside_v2(DOSSIER), DOMAINE)
    print(f"OK - autorite XMPP v2 et certificat '{DOMAINE}' ecrits dans {DOSSIER.name}/ (cles non affichees)")


if __name__ == "__main__":
    main()
