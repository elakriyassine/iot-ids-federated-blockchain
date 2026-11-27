-- Prosody de la v2 : serveur XMPP des 6 agents SPADE du run Docker.
-- TLS obligatoire (certificat signe par l'autorite locale de la v2, verifie par les agents), inscription fermee
-- (comptes crees par entree.sh a partir des variables d'environnement), mots de passe haches, pas de federation.

admins = {}

modules_enabled = {
    "roster";        -- abonnements de presence (agregateur -> agents)
    "saslauth";
    "tls";
    "disco";
    "ping";
    "offline";       -- message conserve si son destinataire se reconnecte
    "posix";
}
modules_disabled = { "s2s" }

allow_registration = false
c2s_require_encryption = true
allow_unencrypted_plain_auth = false
authentication = "internal_hashed"
storage = "internal"

log = { info = "*console" }
pidfile = "/var/run/prosody/prosody.pid"

VirtualHost "prosody"
    ssl = {
        certificate = "/etc/prosody/certs/prosody_cert.pem";
        key = "/etc/prosody/certs/prosody_key.pem";
    }
