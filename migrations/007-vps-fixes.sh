#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Run as root"
  exit 1
fi
DOMAIN="$(cat /etc/redoox/domain 2>/dev/null)"
SERVER_IP="$(curl -s -4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')"

for p in 22/tcp 80/tcp 443/tcp 143/tcp 992/udp 1194/tcp 1194/udp 2100/udp 2087/tcp 7300/tcp 8080/tcp 8081/tcp 2052/tcp 3001/tcp 3002/tcp 8880/tcp 10015/tcp; do
  ufw allow "$p" >/dev/null 2>&1 || true
done
ufw --force enable >/dev/null 2>&1 || true

if [ -f /etc/systemd/system/web-panel.service ]; then
  systemctl enable --now web-panel >/dev/null 2>&1 || systemctl restart web-panel || true
fi

if [ -f /usr/local/etc/xray/config.json ]; then
  if id xray >/dev/null 2>&1; then
    chown root:xray /usr/local/etc/xray/config.json || true
  fi
  chmod 640 /usr/local/etc/xray/config.json || true
fi

NGINX_SITE=/etc/nginx/sites-available/redoox
if [ -f "$NGINX_SITE" ]; then
  cp "$NGINX_SITE" "$NGINX_SITE.pre-mig007"
  sed -i 's|proxy_pass http://127.0.0.1:3001/;|proxy_pass http://127.0.0.1:3001;|' "$NGINX_SITE"
  if ! grep -q "acme-challenge" "$NGINX_SITE"; then
    python3 - "$NGINX_SITE" << 'PYEOF'
import sys
p = sys.argv[1]
s = open(p).read()
s = s.replace("    location / {\n        return 200 \"REDOOX\";",
              "    location /.well-known/acme-challenge/ {\n        root /var/www/acme;\n    }\n    location / {\n        return 200 \"REDOOX\";", 1)
open(p, "w").write(s)
PYEOF
  fi
fi

HAPROXY_CFG=/etc/haproxy/haproxy.cfg
if [ -f "$HAPROXY_CFG" ]; then
  cp "$HAPROXY_CFG" "$HAPROXY_CFG.pre-mig007"
  python3 - "$HAPROXY_CFG" << 'PYEOF'
import re, sys
p = sys.argv[1]
s = open(p).read()
lines = [l for l in s.splitlines() if "acl acl_acme " not in l and "use_backend acme_backend if acl_acme" not in l]
s = "\n".join(lines) + "\n"
if "acl_path_acme" not in s:
    s = s.replace("    acl acl_path_panel path -i -m beg /panel-x",
                  "    acl acl_path_acme path -i -m beg /.well-known/acme-challenge/\n    use_backend acme_backend if acl_path_acme\n    acl acl_path_panel path -i -m beg /panel-x", 1)
if "backend acme_backend" not in s:
    s = s.rstrip() + "\n\nbackend acme_backend\n    server acme1 127.0.0.1:8082\n"
else:
    s = re.sub(r"(backend acme_backend\n(?:.*\n)*?)\s*server \S+ \S+.*", r"\1    server acme1 127.0.0.1:8082", s, count=1)
open(p, "w").write(s)
PYEOF
  if ! haproxy -c -f "$HAPROXY_CFG" >/dev/null 2>&1; then
    echo "HAProxy config invalid after ACME route insert, restoring backup"
    cp "$HAPROXY_CFG.pre-mig007" "$HAPROXY_CFG"
    exit 1
  fi
fi

mkdir -p /var/www/acme /etc/letsencrypt/renewal-hooks/deploy
cat > /etc/letsencrypt/renewal-hooks/deploy/redoox.sh <<'HOOK'
#!/bin/bash
DOMAIN="$(cat /etc/redoox/domain 2>/dev/null)"
if [ -n "$DOMAIN" ] && [ -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
  cat "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" "/etc/letsencrypt/live/$DOMAIN/privkey.pem" > /etc/haproxy/cert.pem
  chmod 600 /etc/haproxy/cert.pem
fi
systemctl reload haproxy 2>/dev/null || systemctl restart haproxy 2>/dev/null || true
systemctl reload nginx 2>/dev/null || systemctl restart nginx 2>/dev/null || true
HOOK
chmod +x /etc/letsencrypt/renewal-hooks/deploy/redoox.sh

systemctl restart haproxy || true
if nginx -t >/dev/null 2>&1; then
  systemctl reload nginx || systemctl restart nginx || true
else
  echo "nginx config invalid after migration 007 edits"
  exit 1
fi

CERT_PENDING=0
case "$DOMAIN" in
  ""|*.*.*.*) ;;
  *)
    ISSUER="$(openssl x509 -noout -issuer -in /etc/haproxy/cert.pem 2>/dev/null | sed 's/^issuer=//')"
    SUBJECT="$(openssl x509 -noout -subject -in /etc/haproxy/cert.pem 2>/dev/null | sed 's/^subject=//')"
    if [ -n "$ISSUER" ] && [ "$ISSUER" != "$SUBJECT" ]; then
      RENEW_CONF="/etc/letsencrypt/renewal/$DOMAIN.conf"
      if [ -f "$RENEW_CONF" ]; then
        sed -i 's/^authenticator = standalone/authenticator = webroot/; /^http01_port/d' "$RENEW_CONF"
        grep -q '^webroot_path' "$RENEW_CONF" || sed -i "/^authenticator = webroot/a webroot_path = /var/www/acme," "$RENEW_CONF"
      fi
      echo "Real certificate already installed ($ISSUER), renewal set to webroot"
    else
      DNS_IP="$(curl -s --max-time 10 -H 'accept: application/dns-json' "https://cloudflare-dns.com/dns-query?name=$DOMAIN&type=A" | grep -o '"data":"[0-9.]*"' | head -n1 | cut -d'"' -f4)"
      if [ -z "$DNS_IP" ]; then
        DNS_IP="$(getent hosts "$DOMAIN" | awk '{print $1}' | head -n1)"
      fi
      if [ "$DNS_IP" != "$SERVER_IP" ]; then
        echo "Domain $DOMAIN resolves to ${DNS_IP:-nothing}, server IP is $SERVER_IP. Set the A record to $SERVER_IP (DNS only), then run update.sh again for the real certificate."
        CERT_PENDING=1
      elif certbot certonly --webroot -w /var/www/acme --non-interactive --agree-tos --register-unsafely-without-email -d "$DOMAIN"; then
        cat "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" "/etc/letsencrypt/live/$DOMAIN/privkey.pem" > /etc/haproxy/cert.pem
        chmod 600 /etc/haproxy/cert.pem
        if [ -f "$NGINX_SITE" ]; then
          sed -i "s|ssl_certificate .*;|ssl_certificate /etc/letsencrypt/live/$DOMAIN/fullchain.pem;|; s|ssl_certificate_key .*;|ssl_certificate_key /etc/letsencrypt/live/$DOMAIN/privkey.pem;|" "$NGINX_SITE"
        fi
        systemctl restart haproxy || true
        nginx -t >/dev/null 2>&1 && systemctl reload nginx || systemctl restart nginx || true
        echo "Real certificate installed for $DOMAIN via webroot"
      else
        echo "Certbot webroot failed for $DOMAIN"
        exit 1
      fi
    fi
    ;;
esac

FAILED=""
for svc in xray haproxy nginx web-panel; do
  if [ -f "/etc/systemd/system/$svc.service" ] || systemctl list-unit-files "$svc.service" >/dev/null 2>&1; then
    systemctl is-active --quiet "$svc" || FAILED="$FAILED $svc"
  fi
done
if [ -n "$FAILED" ]; then
  echo "Services not active after migration 007:$FAILED"
  exit 1
fi
if [ "$CERT_PENDING" = "1" ]; then
  echo "MIGRATION_007 fixes applied, certificate pending DNS"
  exit 2
fi
echo "MIGRATION_007_OK ufw, web-panel, nginx proxy, xray perms, ACME route and certificate handling fixed"
exit 0
