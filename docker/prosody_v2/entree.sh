#!/bin/sh
# Demarre Prosody puis cree les 6 comptes XMPP (un mot de passe par agent, docker/.env, jamais affiche).
# /tmp/comptes_ok signale au healthcheck que le serveur accepte les connexions et que les comptes existent.
set -e
for v in XMPP_PASSWORD_ESP32 XMPP_PASSWORD_RPIZERO XMPP_PASSWORD_RPI3 XMPP_PASSWORD_JETSON XMPP_PASSWORD_GATEWAY \
         XMPP_PASSWORD_AGGREGATOR; do
    eval "valeur=\${$v:-}"
    if [ -z "$valeur" ]; then
        echo "ERREUR : $v absent (docker/.env, v2_keys.py)" >&2
        exit 1
    fi
done
rm -f /tmp/comptes_ok
prosody &
PID=$!
i=0
until nc -z localhost 5222; do
    i=$((i + 1)); [ "$i" -gt 60 ] && { echo "ERREUR : Prosody ne demarre pas" >&2; exit 1; }
    sleep 1
done
prosodyctl register esp32 prosody "$XMPP_PASSWORD_ESP32"
prosodyctl register rpizero prosody "$XMPP_PASSWORD_RPIZERO"
prosodyctl register rpi3 prosody "$XMPP_PASSWORD_RPI3"
prosodyctl register jetson prosody "$XMPP_PASSWORD_JETSON"
prosodyctl register gateway prosody "$XMPP_PASSWORD_GATEWAY"
prosodyctl register aggregator prosody "$XMPP_PASSWORD_AGGREGATOR"
touch /tmp/comptes_ok
echo "6 comptes XMPP crees (inscription en bande fermee, TLS obligatoire)"
wait $PID
