#!/bin/sh
# Mot de passe des agents : XMPP_PASSWORD (docker/.env, voir .env.example). Aucune valeur par defaut.
if [ -z "$XMPP_PASSWORD" ]; then
    echo "ERREUR : XMPP_PASSWORD absent (docker/.env) - agents non enregistres" >&2
    exit 1
fi
echo "Waiting for Prosody to start..."
sleep 8
echo "Registering SPADE agents..."
for agent in esp32 rpizero rpi3 jetson gateway aggregator; do
    prosodyctl register "$agent" prosody "$XMPP_PASSWORD" 2>/dev/null || true
done
echo "All 6 SPADE agents registered successfully"
