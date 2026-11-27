# Prosody de la v2. Certificat TLS monte en lecture seule depuis docker/xmpp_pki/ (v2_xmpp_pki.py) :
# aucun certificat ni cle dans l'image.
FROM alpine:3.19
RUN apk add --no-cache prosody netcat-openbsd \
 && mkdir -p /etc/prosody/certs /var/run/prosody /var/lib/prosody \
 && chown -R prosody:prosody /var/run/prosody /var/lib/prosody
COPY prosody.cfg.lua /etc/prosody/prosody.cfg.lua
COPY entree.sh /entree.sh
RUN chmod 755 /entree.sh && chown prosody:prosody /etc/prosody/prosody.cfg.lua
USER prosody
EXPOSE 5222
CMD ["/entree.sh"]
