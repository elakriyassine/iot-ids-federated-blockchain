"""Autorite de certification locale de la v2 et certificat TLS du serveur XMPP (Prosody en Docker, pyjabber en test).

Les agents SPADE verifient le certificat du serveur (verify_security=True) contre cette autorite : aucune
desactivation de la verification. Les cles privees ne sont jamais affichees.
"""
import datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


def _nom(cn):
    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PFE IoT v2"),
                      x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _ecrire_cle(chemin, cle):
    Path(chemin).write_bytes(cle.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))


def generer(dossier, hote, jours=365):
    """Ecrit ca.pem (public), ca_key.pem, <hote>_cert.pem et <hote>_key.pem (SAN DNS:hote) dans dossier."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    maintenant = datetime.datetime.now(datetime.timezone.utc)
    debut, fin = maintenant - datetime.timedelta(minutes=5), maintenant + datetime.timedelta(days=jours)

    cle_ca = ec.generate_private_key(ec.SECP256R1())
    ca = (x509.CertificateBuilder().subject_name(_nom("AC locale PFE IoT v2")).issuer_name(_nom("AC locale PFE IoT v2"))
          .public_key(cle_ca.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(debut).not_valid_after(fin)
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                       content_commitment=False, key_encipherment=False, data_encipherment=False,
                                       key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
          .sign(cle_ca, hashes.SHA256()))

    cle_srv = ec.generate_private_key(ec.SECP256R1())
    srv = (x509.CertificateBuilder().subject_name(_nom(hote)).issuer_name(ca.subject)
           .public_key(cle_srv.public_key()).serial_number(x509.random_serial_number())
           .not_valid_before(debut).not_valid_after(fin)
           .add_extension(x509.SubjectAlternativeName([x509.DNSName(hote)]), critical=False)
           .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
           .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
           .sign(cle_ca, hashes.SHA256()))

    (dossier / "ca.pem").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    _ecrire_cle(dossier / "ca_key.pem", cle_ca)
    (dossier / f"{hote}_cert.pem").write_bytes(srv.public_bytes(serialization.Encoding.PEM))
    _ecrire_cle(dossier / f"{hote}_key.pem", cle_srv)
    return dossier / "ca.pem"
