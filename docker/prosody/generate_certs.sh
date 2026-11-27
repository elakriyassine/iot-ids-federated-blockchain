#!/bin/bash
mkdir -p /etc/prosody/certs
openssl req -new -x509 -days 365 -nodes \
    -out /etc/prosody/certs/prosody.crt \
    -keyout /etc/prosody/certs/prosody.key \
    -subj "/CN=prosody"
chmod 644 /etc/prosody/certs/prosody.crt
chmod 600 /etc/prosody/certs/prosody.key
chown prosody:prosody /etc/prosody/certs/*
