-- FL-Chain-MAS XMPP Server for SPADE Multi-Agent
-- Self-signed TLS for Docker internal use

admins = {}

modules_enabled = {
    "roster";
    "saslauth";
    "tls";
    "disco";
    "register";
    "posix";
    "ping";
    "pep";
    "version";
    "uptime";
    "admin_adhoc";
}

allow_registration = true
c2s_require_encryption = false
s2s_require_encryption = false
allow_unencrypted_plain_auth = true

authentication = "internal_plain"
storage = "internal"

log = {
    info = "*console";
}

pidfile = "/var/run/prosody/prosody.pid"

certificates = "internal"

VirtualHost "prosody"
    ssl = {
        certificate = "/etc/prosody/certs/prosody.crt";
        key = "/etc/prosody/certs/prosody.key";
    }

Component "conference.prosody" "muc"
    ssl = {
        certificate = "/etc/prosody/certs/prosody.crt";
        key = "/etc/prosody/certs/prosody.key";
    }
