#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Run as root"
  exit 1
fi
DOMAIN="$(cat /etc/redoox/domain 2>/dev/null)"
if [ -z "$DOMAIN" ]; then
  echo "No domain configured, skipping"
  exit 0
fi
case "$DOMAIN" in
  *.*.*.*)
    echo "Domain is an IP, skipping certbot"
    exit 0
    ;;
esac
ISSUER="$(openssl x509 -noout -issuer -in /etc/haproxy/cert.pem 2>/dev/null | sed 's/^issuer=//')"
SUBJECT="$(openssl x509 -noout -subject -in /etc/haproxy/cert.pem 2>/dev/null | sed 's/^subject=//')"
if [ -n "$ISSUER" ] && [ "$ISSUER" != "$SUBJECT" ]; then
  echo "Real certificate already installed ($ISSUER)"
  exit 0
fi
RESOLVED="$(python3 -c "import socket; print(socket.gethostbyname('$DOMAIN'))" 2>/dev/null)"
SERVER_IP="$(curl -s -4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')"
if [ "$RESOLVED" != "$SERVER_IP" ]; then
  echo "Domain $DOMAIN resolves to ${RESOLVED:-nothing}, server IP is $SERVER_IP. Add DNS A record $DOMAIN -> $SERVER_IP (DNS only), then run update.sh again."
  exit 2
fi
systemctl stop haproxy
if certbot certonly --standalone --non-interactive --agree-tos --register-unsafely-without-email -d "$DOMAIN"; then
  cat "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" "/etc/letsencrypt/live/$DOMAIN/privkey.pem" > /etc/haproxy/cert.pem
  chmod 600 /etc/haproxy/cert.pem
  if [ -f /etc/nginx/sites-available/redoox ]; then
    sed -i "s|ssl_certificate .*;|ssl_certificate /etc/letsencrypt/live/$DOMAIN/fullchain.pem;|; s|ssl_certificate_key .*;|ssl_certificate_key /etc/letsencrypt/live/$DOMAIN/privkey.pem;|" /etc/nginx/sites-available/redoox
  fi
  systemctl start haproxy
  nginx -t >/dev/null 2>&1 && systemctl reload nginx || systemctl restart nginx || true
  sleep 2
  if systemctl is-active --quiet haproxy; then
    echo "MIGRATION_003_OK real certificate installed for $DOMAIN"
    exit 0
  fi
  echo "HAProxy failed after cert install"
  exit 1
fi
systemctl start haproxy
echo "Certbot failed for $DOMAIN"
exit 1
