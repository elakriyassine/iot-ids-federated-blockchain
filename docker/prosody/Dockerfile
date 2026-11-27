FROM alpine:3.19

RUN apk add --no-cache prosody openssl netcat-openbsd

RUN mkdir -p /etc/prosody/certs \
             /var/run/prosody \
             /var/lib/prosody \
             /var/log/prosody && \
    openssl req -new -x509 -days 365 -nodes \
    -out /etc/prosody/certs/prosody.crt \
    -keyout /etc/prosody/certs/prosody.key \
    -subj "/CN=prosody" && \
    chown -R prosody:prosody /etc/prosody \
                            /var/run/prosody \
                            /var/lib/prosody \
                            /var/log/prosody

COPY prosody.cfg.lua /etc/prosody/prosody.cfg.lua
COPY register_agents.sh /register_agents.sh
RUN chmod +x /register_agents.sh && \
    chown prosody:prosody /etc/prosody/prosody.cfg.lua /register_agents.sh

USER prosody

EXPOSE 5222

CMD ["/bin/sh", "-c", "/register_agents.sh & exec prosody"]
