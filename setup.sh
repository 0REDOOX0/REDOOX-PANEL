#!/bin/bash
set -e
export DEBIAN_FRONTEND=noninteractive

if [ "$(id -u)" != "0" ]; then
  echo "Run as root"
  exit 1
fi

DOMAIN="${DOMAIN:-}"
PANEL_USER="${PANEL_USER:-admin}"
PANEL_PASS="${PANEL_PASS:-}"
REPO_RAW="https://raw.githubusercontent.com/0REDOOX0/REDOOX-PANEL/main"
SRC_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd || echo /root)"

if [ -z "$DOMAIN" ] && [ -t 0 ]; then
  read -p "Domain (empty = use server IP): " DOMAIN
fi
if [ -z "$PANEL_PASS" ] && [ -t 0 ]; then
  read -s -p "Web panel password: " PANEL_PASS
  echo ""
fi
if [ -z "$PANEL_PASS" ]; then
  PANEL_PASS="$(head -c 18 /dev/urandom | base64 | tr -d '/+=' | head -c 16)"
fi

SERVER_IP="$(curl -s -4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')"
case "$DOMAIN" in
  none|None|NONE|no|NO) DOMAIN="" ;;
esac
if [ -z "$DOMAIN" ]; then
  DOMAIN="$SERVER_IP"
  USE_LE=0
else
  USE_LE=1
fi

echo "REDOOX PANEL INSTALL"
echo "Domain: $DOMAIN"
echo "IP: $SERVER_IP"

mkdir -p /root/redoox-backups /etc/redoox /opt/redoox-panel /opt/orxtunnel_bot /opt/web-panel /etc/ssh_banners
echo "$DOMAIN" > /etc/redoox/domain
if [ -f /usr/local/etc/xray/config.json ]; then
  cp /usr/local/etc/xray/config.json "/root/redoox-backups/xray-config-pre-install-$(date +%Y%m%d%H%M%S).json"
fi

apt-get update -y
apt-get install -y python3 curl wget unzip socat iptables haproxy nginx dropbear openvpn easy-rsa certbot cmake gcc g++ git make ufw openssl ca-certificates
apt-get install -y golang-go || apt-get install -y golang || true

for p in 22/tcp 80/tcp 443/tcp 143/tcp 992/udp 1194/tcp 1194/udp 2100/udp 2087/tcp 7300/tcp 8080/tcp 8081/tcp 2052/tcp 3001/tcp 3002/tcp 8880/tcp 10015/tcp; do
  ufw allow "$p" >/dev/null 2>&1 || true
done
ufw --force enable >/dev/null 2>&1 || true

cat > /etc/sysctl.d/99-redoox.conf <<'EOF'
net.ipv4.ip_forward=1
net.core.default_qdisc=fq
net.ipv4.tcp_congestion_control=bbr
EOF
sysctl --system >/dev/null 2>&1 || true

if [ ! -x /usr/local/bin/xray ]; then
  bash -c "$(curl -L https://github.com/XTLS/Xray-install/raw/main/install-release.sh)" @ install
fi

systemctl stop nginx haproxy 2>/dev/null || true
CERT_CRT=""
CERT_KEY=""
if [ "$USE_LE" = "1" ]; then
  DNS_IP="$(curl -s --max-time 10 -H 'accept: application/dns-json' "https://cloudflare-dns.com/dns-query?name=$DOMAIN&type=A" | grep -o '"data":"[0-9.]*"' | head -n1 | cut -d'"' -f4)"
  if [ -z "$DNS_IP" ]; then
    DNS_IP="$(getent hosts "$DOMAIN" | awk '{print $1}' | head -n1)"
  fi
  if [ "$DNS_IP" != "$SERVER_IP" ]; then
    echo "WARNING: $DOMAIN resolves to ${DNS_IP:-nothing}, not this server ($SERVER_IP). Skipping Let's Encrypt; migration 003 will retry after DNS is fixed."
    USE_LE=0
  fi
fi
if [ "$USE_LE" = "1" ]; then
  certbot certonly --standalone -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email || USE_LE=0
fi
if [ "$USE_LE" = "1" ] && [ -f "/etc/letsencrypt/live/$DOMAIN/fullchain.pem" ]; then
  CERT_CRT="/etc/letsencrypt/live/$DOMAIN/fullchain.pem"
  CERT_KEY="/etc/letsencrypt/live/$DOMAIN/privkey.pem"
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
  RENEW_CONF="/etc/letsencrypt/renewal/$DOMAIN.conf"
  if [ -f "$RENEW_CONF" ]; then
    sed -i 's/^authenticator = standalone/authenticator = webroot/' "$RENEW_CONF"
    grep -q '^webroot_path' "$RENEW_CONF" || sed -i "/^authenticator = webroot/a webroot_path = /var/www/acme," "$RENEW_CONF"
  fi
else
  USE_LE=0
  mkdir -p /etc/redoox/selfsigned
  openssl req -x509 -newkey rsa:2048 -keyout /etc/redoox/selfsigned/privkey.pem -out /etc/redoox/selfsigned/fullchain.pem -days 3650 -nodes -subj "/CN=$DOMAIN" -addext "subjectAltName=DNS:$DOMAIN" 2>/dev/null
  CERT_CRT="/etc/redoox/selfsigned/fullchain.pem"
  CERT_KEY="/etc/redoox/selfsigned/privkey.pem"
  echo "WARNING: using self-signed certificate for $DOMAIN (Let's Encrypt pending DNS)."
fi
mkdir -p /etc/haproxy /var/www/acme
cat "$CERT_CRT" "$CERT_KEY" > /etc/haproxy/cert.pem
chmod 600 /etc/haproxy/cert.pem

X25519_OUT="$(xray x25519)"
REALITY_PRIVATE="$(echo "$X25519_OUT" | awk -F': ' '/Private/{print $2}')"
REALITY_PUBLIC="$(echo "$X25519_OUT" | awk -F': ' '/Public/{print $2}')"
SHORT_ID="$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')"
VLESSENC_OUT="$(xray vlessenc)"
VISION_DECRYPTION="$(echo "$VLESSENC_OUT" | grep -oP '"decryption": "\K[^"]+' | head -1)"
VISION_ENCRYPTION="$(echo "$VLESSENC_OUT" | grep -oP '"encryption": "\K[^"]+' | head -1)"
REALITY_UUID="$(cat /proc/sys/kernel/random/uuid)"
VISION_UUID="$(cat /proc/sys/kernel/random/uuid)"

python3 - <<PYEOF
import json
def ws_inbound(tag, port, proto, path, clients):
    return {"tag": tag, "listen": "127.0.0.1", "port": port, "protocol": proto, "settings": {"clients": clients}, "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": path, "acceptProxyProtocol": True}}}
def grpc_inbound(tag, port, proto, service, clients):
    return {"tag": tag, "listen": "127.0.0.1", "port": port, "protocol": proto, "settings": {"clients": clients}, "streamSettings": {"network": "grpc", "security": "none", "grpcSettings": {"serviceName": service}}}
cfg = {
  "log": {"loglevel": "warning"},
  "api": {"tag": "api", "services": ["HandlerService", "LoggerService", "StatsService"]},
  "stats": {},
  "policy": {"levels": {"0": {"statsUserUplink": True, "statsUserDownlink": True}}, "system": {"statsInboundUplink": True, "statsInboundDownlink": True, "statsOutboundUplink": True, "statsOutboundDownlink": True}},
  "inbounds": [
    {"tag": "api", "listen": "127.0.0.1", "port": 10085, "protocol": "dokodemo-door", "settings": {"address": "127.0.0.1"}},
    ws_inbound("vmess-ws", 10002, "vmess", "/vmess", []),
    ws_inbound("vless-ws", 10012, "vless", "/vless", []),
    ws_inbound("trojan-ws", 10013, "trojan", "/trojan-ws", []),
    ws_inbound("ss-ws", 10004, "shadowsocks", "/ss-ws", []),
    {"tag": "socks-ws", "listen": "127.0.0.1", "port": 10014, "protocol": "socks", "settings": {"auth": "noauth", "udp": True}, "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": "/socks-ws", "acceptProxyProtocol": True}}},
    {"tag": "http-ws", "listen": "127.0.0.1", "port": 10016, "protocol": "http", "settings": {}, "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": "/http-ws", "acceptProxyProtocol": True}}},
    grpc_inbound("vless-grpc", 10005, "vless", "vless-grpc", []),
    grpc_inbound("vmess-grpc", 10006, "vmess", "vmess-grpc", []),
    grpc_inbound("trojan-grpc", 10007, "trojan", "trojan-grpc", []),
    grpc_inbound("ss-grpc", 10008, "shadowsocks", "ss-grpc", []),
    {"tag": "vless-upgrade", "listen": "127.0.0.1", "port": 10021, "protocol": "vless", "settings": {"clients": [], "decryption": "none"}, "streamSettings": {"network": "httpupgrade", "security": "none", "httpupgradeSettings": {"path": "/vless-upgrade", "acceptProxyProtocol": True}}},
    {"tag": "vmess-upgrade", "listen": "127.0.0.1", "port": 10022, "protocol": "vmess", "settings": {"clients": []}, "streamSettings": {"network": "httpupgrade", "security": "none", "httpupgradeSettings": {"path": "/vmess-upgrade", "acceptProxyProtocol": True}}},
    {"tag": "trojan-upgrade", "listen": "127.0.0.1", "port": 10023, "protocol": "trojan", "settings": {"clients": []}, "streamSettings": {"network": "httpupgrade", "security": "none", "httpupgradeSettings": {"path": "/trojan-upgrade", "acceptProxyProtocol": True}}},
    {"tag": "ss-upgrade", "listen": "127.0.0.1", "port": 10024, "protocol": "shadowsocks", "settings": {"clients": [], "network": "tcp,udp"}, "streamSettings": {"network": "httpupgrade", "security": "none", "httpupgradeSettings": {"path": "/ss-upgrade", "acceptProxyProtocol": True}}},
    {"tag": "vless-reality", "listen": "127.0.0.1", "port": 10017, "protocol": "vless", "settings": {"clients": [{"id": "$REALITY_UUID", "flow": "xtls-rprx-vision", "email": "redoox@redoox"}], "decryption": "none"}, "streamSettings": {"network": "tcp", "security": "reality", "realitySettings": {"show": False, "dest": "www.microsoft.com:443", "xver": 0, "serverNames": ["www.microsoft.com"], "privateKey": "$REALITY_PRIVATE", "shortIds": ["$SHORT_ID"]}}},
    {"tag": "vless-vision-ws", "listen": "127.0.0.1", "port": 10019, "protocol": "vless", "settings": {"clients": [{"id": "$VISION_UUID", "flow": "xtls-rprx-vision", "email": "vision-ws@redoox"}], "decryption": "$VISION_DECRYPTION"}, "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": "/vision-ws", "acceptProxyProtocol": True}}}
  ],
  "outbounds": [
    {"tag": "direct", "protocol": "freedom"},
    {"tag": "blocked", "protocol": "blackhole"}
  ],
  "routing": {"domainStrategy": "AsIs", "rules": [
    {"type": "field", "inboundTag": ["api"], "outboundTag": "api"},
    {"type": "field", "ip": ["geoip:private"], "outboundTag": "blocked"}
  ]}
}
for ib in cfg["inbounds"]:
    if ib["protocol"] in ("vless", "vmess"):
        ib["settings"]["decryption"] = ib["settings"].get("decryption", "none")
    if ib["protocol"] == "shadowsocks":
        ib["settings"] = {"clients": [], "network": "tcp,udp"}
with open("/usr/local/etc/xray/config.json", "w") as f:
    json.dump(cfg, f, indent=2)
PYEOF
if id xray >/dev/null 2>&1; then
  chown root:xray /usr/local/etc/xray/config.json || true
fi
chmod 640 /usr/local/etc/xray/config.json || true
xray run -test -config /usr/local/etc/xray/config.json

cat > /etc/redoox/reality.txt <<EOF
vless://$REALITY_UUID@$DOMAIN:443?encryption=none&flow=xtls-rprx-vision&security=reality&sni=www.microsoft.com&fp=chrome&pbk=$REALITY_PUBLIC&sid=$SHORT_ID&type=tcp#REDOOX-Reality443
EOF
cat > /etc/redoox/vision-ws.txt <<EOF
vless://$VISION_UUID@$DOMAIN:443?encryption=$VISION_ENCRYPTION&flow=xtls-rprx-vision&security=tls&sni=$DOMAIN&fp=chrome&type=ws&host=$DOMAIN&path=%2Fvision-ws#REDOOX-VisionWS
EOF
chmod 600 /etc/redoox/reality.txt /etc/redoox/vision-ws.txt

cat > /etc/haproxy/haproxy.cfg <<'EOF'
global
    log /dev/log local0
    log /dev/log local1 notice
    chroot /var/lib/haproxy
    stats socket /run/haproxy/admin.sock mode 660 level admin expose-fd listeners
    stats timeout 30s
    user haproxy
    group haproxy
    daemon
    maxconn 2000
    tune.ssl.default-dh-param 2048

defaults
    log global
    mode tcp
    option dontlognull
    timeout connect 10s
    timeout client 1h
    timeout server 1h

frontend multiport_frontend
    bind *:443
    tcp-request inspect-delay 5s
    tcp-request content accept if { req_ssl_hello_type 1 }
    tcp-request content accept if HTTP
    acl sni_reality req_ssl_sni -i www.microsoft.com
    use_backend reality_backend if sni_reality
    use_backend recir_http if { req.payload(0,7) -m sub "GET /" }
    default_backend recir_https

backend reality_backend
    server reality1 127.0.0.1:10017 check

backend recir_http
    server http1 abns@haproxy-http send-proxy-v2

backend recir_https
    server https1 abns@haproxy-https send-proxy-v2

frontend ssl_frontend
    bind *:80
    bind *:8080
    bind abns@haproxy-http accept-proxy
    bind abns@haproxy-https accept-proxy ssl crt /etc/haproxy/cert.pem alpn h2,http/1.1
    tcp-request inspect-delay 5s
    tcp-request content accept if HTTP
    acl acl_http2 ssl_fc_alpn -i h2
    use_backend recir_grpc if acl_http2
    acl acl_path_vlessup path -i -m beg /vless-upgrade
    use_backend vlessup_backend if acl_path_vlessup
    acl acl_path_vmessup path -i -m beg /vmess-upgrade
    use_backend vmessup_backend if acl_path_vmessup
    acl acl_path_trojanup path -i -m beg /trojan-upgrade
    use_backend trojanup_backend if acl_path_trojanup
    acl acl_path_ssup path -i -m beg /ss-upgrade
    use_backend ssup_backend if acl_path_ssup
    acl acl_path_visionws path -i -m beg /vision-ws
    use_backend visionws_backend if acl_path_visionws
    acl acl_path_vless path -i -m beg /vless
    use_backend vless_backend if acl_path_vless
    acl acl_path_trojan path -i -m beg /trojan-ws
    use_backend trojan_backend if acl_path_trojan
    acl acl_path_vmess path -i -m beg /vmess
    use_backend vmess_backend if acl_path_vmess
    acl acl_path_ss path -i -m beg /ss-ws
    use_backend ss_backend if acl_path_ss
    acl acl_path_socks path -i -m beg /socks-ws
    use_backend socks_backend if acl_path_socks
    acl acl_path_http path -i -m beg /http-ws
    use_backend http_backend if acl_path_http
    acl acl_path_ssh path -i -m beg /fightertunnelssh
    use_backend ssh_backend if acl_path_ssh
    acl acl_path_acme path -i -m beg /.well-known/acme-challenge/
    use_backend acme_backend if acl_path_acme
    acl acl_path_panel path -i -m beg /panel-x
    use_backend panel_backend if acl_path_panel
    default_backend nginx_backend

backend recir_grpc
    server grpc1 abns@haproxy-grpc send-proxy-v2

backend vlessup_backend
    server vlessup1 127.0.0.1:10021 send-proxy-v2

backend vmessup_backend
    server vmessup1 127.0.0.1:10022 send-proxy-v2

backend trojanup_backend
    server trojanup1 127.0.0.1:10023 send-proxy-v2

backend ssup_backend
    server ssup1 127.0.0.1:10024 send-proxy-v2

frontend grpc_frontend
    mode http
    bind abns@haproxy-grpc accept-proxy
    timeout client 1h
    acl acl_grpc_vless path_beg /vless-grpc
    use_backend vless_grpc_backend if acl_grpc_vless
    acl acl_grpc_vmess path_beg /vmess-grpc
    use_backend vmess_grpc_backend if acl_grpc_vmess
    acl acl_grpc_trojan path_beg /trojan-grpc
    use_backend trojan_grpc_backend if acl_grpc_trojan
    acl acl_grpc_ss path_beg /ss-grpc
    use_backend ss_grpc_backend if acl_grpc_ss
    default_backend vless_grpc_backend

frontend grpc_plain_frontend
    mode http
    bind *:2052 alpn h2,http/1.1
    timeout client 1h
    acl acl_grpc_vless path_beg /vless-grpc
    use_backend vless_grpc_backend if acl_grpc_vless
    acl acl_grpc_vmess path_beg /vmess-grpc
    use_backend vmess_grpc_backend if acl_grpc_vmess
    acl acl_grpc_trojan path_beg /trojan-grpc
    use_backend trojan_grpc_backend if acl_grpc_trojan
    acl acl_grpc_ss path_beg /ss-grpc
    use_backend ss_grpc_backend if acl_grpc_ss
    default_backend vless_grpc_backend

backend vless_grpc_backend
    mode http
    server g1 127.0.0.1:10005 proto h2

backend vmess_grpc_backend
    mode http
    server g1 127.0.0.1:10006 proto h2

backend trojan_grpc_backend
    mode http
    server g1 127.0.0.1:10007 proto h2

backend ss_grpc_backend
    mode http
    server g1 127.0.0.1:10008 proto h2

backend visionws_backend
    server visionws1 127.0.0.1:10019 send-proxy-v2

backend vless_backend
    server vless1 127.0.0.1:10012 send-proxy-v2

backend trojan_backend
    server trojan1 127.0.0.1:10013 send-proxy-v2

backend vmess_backend
    server vmess1 127.0.0.1:10002 send-proxy-v2

backend ss_backend
    server ss1 127.0.0.1:10004 send-proxy-v2

backend socks_backend
    server socks1 127.0.0.1:10014 send-proxy-v2

backend http_backend
    server http1 127.0.0.1:10016 send-proxy-v2

backend ssh_backend
    server ssh1 127.0.0.1:18083 send-proxy-v2

backend panel_backend
    server panel1 127.0.0.1:3001

backend nginx_backend
    server nginx1 127.0.0.1:8082

backend acme_backend
    server acme1 127.0.0.1:8082
EOF
haproxy -c -f /etc/haproxy/haproxy.cfg

cat > /etc/nginx/sites-available/redoox <<EOF
server {
    listen 127.0.0.1:8082 default_server;
    server_name _;
    root /var/www/html;
    location /.well-known/acme-challenge/ {
        root /var/www/acme;
    }
    location / {
        return 200 "REDOOX";
    }
}
server {
    listen 2087 ssl;
    server_name $DOMAIN;
    ssl_certificate $CERT_CRT;
    ssl_certificate_key $CERT_KEY;
    location /panel-x/ {
        proxy_pass http://127.0.0.1:3001;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
    }
    location / {
        return 404;
    }
}
EOF
ln -sf /etc/nginx/sites-available/redoox /etc/nginx/sites-enabled/redoox
rm -f /etc/nginx/sites-enabled/default
mkdir -p /var/www/html
nginx -t

fetch_file() {
  if [ -f "$SRC_DIR/$1" ]; then
    cp "$SRC_DIR/$1" "$2"
  else
    curl -fsSL "$REPO_RAW/$1" -o "$2"
  fi
}

for cmd in update.sh menu.sh add-ssh.sh del-ssh.sh renew-ssh.sh list-ssh.sh ssh-usage.sh add-vless.sh del-vless.sh add-vmess.sh del-vmess.sh add-trojan.sh del-trojan.sh add-ss.sh del-ss.sh renew-xray.sh list-xray.sh xray-link.sh backup.sh restore.sh restart.sh running.sh xp.sh; do
  fetch_file "$cmd" "/usr/bin/$cmd"
  chmod +x "/usr/bin/$cmd"
done
ln -sf /usr/bin/menu.sh /usr/bin/menu
fetch_file ws-bridge.py /usr/local/bin/ws-bridge.py
fetch_file panel.py /opt/web-panel/panel.py
fetch_file redoox-menu.py /usr/bin/redoox-menu.py
chmod +x /usr/bin/redoox-menu.py
fetch_file proxydt.py /usr/local/bin/proxydt.py
chmod +x /usr/local/bin/ws-bridge.py /usr/local/bin/proxydt.py

python3 - <<PYEOF
import hashlib, json
auth = {"username": "$PANEL_USER", "password_sha256": hashlib.sha256("$PANEL_PASS".encode()).hexdigest()}
with open("/opt/web-panel/auth.json", "w") as f:
    json.dump(auth, f)
bot = {"cloudflare_domain": "$DOMAIN", "ssh_owners": {}, "ssh_time_users": {}, "ssh_banner_titles": {}, "xray_users": {}}
try:
    with open("/opt/orxtunnel_bot/bot_data.json") as f:
        old = json.load(f)
    for k, v in bot.items():
        old.setdefault(k, v)
    old["cloudflare_domain"] = "$DOMAIN"
    bot = old
except Exception:
    pass
with open("/opt/orxtunnel_bot/bot_data.json", "w") as f:
    json.dump(bot, f, indent=2)
PYEOF
chmod 600 /opt/web-panel/auth.json

grep -q "^/bin/false$" /etc/shells || echo "/bin/false" >> /etc/shells
grep -q "^/usr/sbin/nologin$" /etc/shells || echo "/usr/sbin/nologin" >> /etc/shells
cat > /etc/ssh_banners/banner.txt <<'EOF'
REDOOX
EOF
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication yes/' /etc/ssh/sshd_config
sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin yes/' /etc/ssh/sshd_config
grep -q "^Banner" /etc/ssh/sshd_config || echo "Banner /etc/ssh_banners/banner.txt" >> /etc/ssh/sshd_config
systemctl restart ssh.socket 2>/dev/null || true
systemctl restart ssh 2>/dev/null || systemctl restart sshd 2>/dev/null || true

DROPBEAR_BIN="$(command -v dropbear || echo /usr/sbin/dropbear)"
cat > /etc/systemd/system/dropbear_custom.service <<EOF
[Unit]
Description=REDOOX Dropbear
After=network.target

[Service]
ExecStart=$DROPBEAR_BIN -F -p 143 -W 65536 -K 300 -b /etc/ssh_banners/banner.txt
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/ssh-ws.service <<'EOF'
[Unit]
Description=REDOOX SSH WebSocket bridge
After=network.target ssh.service

[Service]
ExecStart=/usr/bin/python3 /usr/local/bin/ws-bridge.py 10015 18083
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/proxydt-8081.service <<'EOF'
[Unit]
Description=REDOOX ProxyDT
After=network.target

[Service]
ExecStart=/usr/bin/python3 /usr/local/bin/proxydt.py 8081
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/web-panel.service <<'EOF'
[Unit]
Description=REDOOX Web Panel
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/web-panel/panel.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/redoox-ssh-usage.service <<'EOF'
[Unit]
Description=REDOOX SSH usage accounting update
After=network.target

[Service]
Type=oneshot
ExecStart=/usr/bin/ssh-usage.sh --update
Nice=10
EOF

cat > /etc/systemd/system/redoox-ssh-usage.timer <<'EOF'
[Unit]
Description=Update REDOOX SSH usage every 30 seconds

[Timer]
OnBootSec=45s
OnUnitActiveSec=30s
AccuracySec=5s
Unit=redoox-ssh-usage.service

[Install]
WantedBy=timers.target
EOF

cat > /etc/systemd/system/redoox-update.service <<'EOF'
[Unit]
Description=REDOOX auto update from GitHub
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/bin/update.sh
EOF

cat > /etc/systemd/system/redoox-update.timer <<'EOF'
[Unit]
Description=REDOOX auto update every 6 hours

[Timer]
OnBootSec=5min
OnUnitActiveSec=6h
AccuracySec=1min
Unit=redoox-update.service

[Install]
WantedBy=timers.target
EOF

mkdir -p /etc/redoox
echo "001-v2-transports.sh" > /etc/redoox/applied-migrations
curl -fsSL --max-time 30 https://api.github.com/repos/0REDOOX0/REDOOX-PANEL/commits/main | python3 -c "import json,sys; print(json.load(sys.stdin).get('sha',''))" > /etc/redoox/commit 2>/dev/null || true

if [ ! -x /usr/local/bin/badvpn-udpgw ]; then
  rm -rf /tmp/badvpn-build
  if git clone -q https://github.com/ambrop72/badvpn /tmp/badvpn-build; then
    mkdir -p /tmp/badvpn-build/build
    cd /tmp/badvpn-build/build
    if cmake .. -DBUILD_NOTHING_BY_DEFAULT=1 -DBUILD_UDPGW=1 -DCMAKE_POLICY_VERSION_MINIMUM=3.5 >/dev/null 2>&1 && make -j"$(nproc)" >/dev/null 2>&1; then
      cp udpgw/badvpn-udpgw /usr/local/bin/badvpn-udpgw
      echo "BadVPN udpgw built"
    else
      echo "WARNING: BadVPN build failed, continuing without it"
    fi
    cd /root
  else
    echo "WARNING: BadVPN clone failed, continuing without it"
  fi
fi
cat > /etc/systemd/system/badvpn.service <<'EOF'
[Unit]
Description=REDOOX BadVPN UDPGW
After=network.target

[Service]
ExecStart=/usr/local/bin/badvpn-udpgw --listen-addr 127.0.0.1:7300 --max-clients 1000 --max-connections-for-client 10
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

if [ ! -x /usr/local/bin/udp-custom ]; then
  UDP_URL="$(curl -s https://api.github.com/repos/epro/udp-custom/releases/latest | grep browser_download_url | grep -i linux | head -1 | cut -d '"' -f 4)"
  if [ -n "$UDP_URL" ]; then
    curl -fsSL "$UDP_URL" -o /usr/local/bin/udp-custom || true
    chmod +x /usr/local/bin/udp-custom 2>/dev/null || true
  fi
  if [ ! -x /usr/local/bin/udp-custom ]; then
    rm -rf /tmp/udp-custom-src
    git clone -q https://github.com/epro/udp-custom /tmp/udp-custom-src || true
    if [ -d /tmp/udp-custom-src ]; then
      cd /tmp/udp-custom-src
      go build -o /usr/local/bin/udp-custom . 2>/dev/null || true
      cd /root
    fi
  fi
fi
cat > /etc/systemd/system/udp-custom.service <<'EOF'
[Unit]
Description=REDOOX UDP Custom
After=network.target

[Service]
ExecStart=/usr/local/bin/udp-custom server -l :2100
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

PAM_PLUGIN="$(find /usr -name "openvpn-plugin-auth-pam.so" 2>/dev/null | head -1)"
mkdir -p /etc/openvpn
if [ ! -f /etc/openvpn/easy-rsa/pki/ca.crt ]; then
  rm -rf /etc/openvpn/easy-rsa
  make-cadir /etc/openvpn/easy-rsa
  cd /etc/openvpn/easy-rsa
  ./easyrsa init-pki
  ./easyrsa --batch build-ca nopass
  cd /root
fi
cd /etc/openvpn/easy-rsa
[ -f pki/dh.pem ] || ./easyrsa gen-dh
[ -f pki/issued/server.crt ] || ./easyrsa --batch build-server-full server nopass
[ -f ta.key ] || openvpn --genkey secret ta.key
cd /root
for spec in "server-tcp tcp 1194 10.10.0.0" "server-udp udp 1194 10.10.1.0" "server-udp992 udp 992 10.10.2.0"; do
  set -- $spec
  case "$2" in
    udp) EEN="explicit-exit-notify 1" ;;
    *) EEN="" ;;
  esac
  cat > "/etc/openvpn/$1.conf" <<EOF
port $3
proto $2
dev tun-$1
ca /etc/openvpn/easy-rsa/pki/ca.crt
cert /etc/openvpn/easy-rsa/pki/issued/server.crt
key /etc/openvpn/easy-rsa/pki/private/server.key
dh /etc/openvpn/easy-rsa/pki/dh.pem
tls-auth /etc/openvpn/easy-rsa/ta.key 0
server $4 255.255.255.0
push "redirect-gateway def1 bypass-dhcp"
push "dhcp-option DNS 1.1.1.1"
push "dhcp-option DNS 8.8.8.8"
keepalive 10 120
cipher AES-256-GCM
data-ciphers AES-256-GCM:AES-128-GCM
auth SHA256
persist-key
persist-tun
status /var/log/openvpn-$1.log
verb 3
$EEN
verify-client-cert none
username-as-common-name
plugin $PAM_PLUGIN login
EOF
done

IFACE="$(ip route get 8.8.8.8 | awk '{print $5; exit}')"
for net in 10.10.0.0/24 10.10.1.0/24 10.10.2.0/24; do
  iptables -t nat -C POSTROUTING -s "$net" -o "$IFACE" -j MASQUERADE 2>/dev/null || iptables -t nat -A POSTROUTING -s "$net" -o "$IFACE" -j MASQUERADE
done
netfilter-persistent save 2>/dev/null || iptables-save > /etc/iptables.rules 2>/dev/null || true
if [ -f /etc/default/ufw ]; then
  sed -i 's/^DEFAULT_FORWARD_POLICY=.*/DEFAULT_FORWARD_POLICY="ACCEPT"/' /etc/default/ufw
  ufw reload >/dev/null 2>&1 || true
fi

echo "Installing Psiphon server..."
mkdir -p /opt/psiphon
if [ ! -x /opt/psiphon/psiphond ]; then
  curl -fsSL -o /opt/psiphon/psiphond "https://raw.githubusercontent.com/Psiphon-Labs/psiphon-tunnel-core-binaries/master/psiphond/psiphond" || echo "WARNING: Psiphon download failed"
  chmod +x /opt/psiphon/psiphond 2>/dev/null || true
fi
if [ -x /opt/psiphon/psiphond ] && [ ! -f /opt/psiphon/psiphond.config ]; then
  (cd /opt/psiphon && ./psiphond -ipaddress "$SERVER_IP" -web 3000 -protocol SSH:3001 -protocol OSSH:3002 -protocol FRONTED-MEEK-OSSH:8880 generate) || echo "WARNING: Psiphon config generation failed"
fi
if [ -f /opt/psiphon/server-entry.dat ]; then
  python3 - "$DOMAIN" << 'PYEOF'
import json,sys
domain=sys.argv[1]
entry=open('/opt/psiphon/server-entry.dat').read().strip()
raw=bytes.fromhex(entry).decode()
i=raw.index('{')
obj=json.loads(raw[i:raw.rindex('}')+1])
obj['meekFrontingHosts']=[domain]
obj['meekFrontingAddresses']=[domain]
new_entry=(raw[:i]+json.dumps(obj,separators=(',',':'))).encode().hex()
open('/etc/redoox/psiphon-entry.txt','w').write(new_entry)
open('/etc/redoox/psiphon-httpcustom.txt','w').write('[splitPsiphon]'+new_entry+'FRONTED-MEEK-OSSH')
PYEOF
  chmod 600 /opt/psiphon/psiphond.config
  cat > /etc/systemd/system/psiphon.service << 'EOF2'
[Unit]
Description=Psiphon Server
After=network.target

[Service]
WorkingDirectory=/opt/psiphon
ExecStart=/opt/psiphon/psiphond run
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF2
fi

systemctl daemon-reload
systemctl enable dropbear_custom ssh-ws proxydt-8081 web-panel badvpn psiphon redoox-ssh-usage.timer redoox-update.timer >/dev/null 2>&1 || true
systemctl enable openvpn@server-tcp openvpn@server-udp openvpn@server-udp992 >/dev/null 2>&1 || true

ufw allow 22/tcp >/dev/null 2>&1 || true
ufw allow 80/tcp >/dev/null 2>&1 || true
ufw allow 443/tcp >/dev/null 2>&1 || true
ufw allow 143/tcp >/dev/null 2>&1 || true
ufw allow 992/udp >/dev/null 2>&1 || true
ufw allow 1194/tcp >/dev/null 2>&1 || true
ufw allow 1194/udp >/dev/null 2>&1 || true
ufw allow 2100/udp >/dev/null 2>&1 || true
ufw allow 2087/tcp >/dev/null 2>&1 || true
ufw allow 7300/tcp >/dev/null 2>&1 || true
ufw allow 8080/tcp >/dev/null 2>&1 || true
ufw allow 8081/tcp >/dev/null 2>&1 || true
ufw allow 2052/tcp >/dev/null 2>&1 || true
ufw allow 3001/tcp >/dev/null 2>&1 || true
ufw allow 3002/tcp >/dev/null 2>&1 || true
ufw allow 8880/tcp >/dev/null 2>&1 || true
ufw allow 10015/tcp >/dev/null 2>&1 || true
ufw --force enable >/dev/null 2>&1 || true

if ss -tlnp 2>/dev/null | grep -q ":8080 "; then
  if ! ss -tlnp 2>/dev/null | grep ":8080 " | grep -q haproxy; then
    echo "WARNING: port 8080 is used by another process, HAProxy will skip it (WS non-TLS stays on port 80)"
    sed -i '/bind \*:8080/d' /etc/haproxy/haproxy.cfg
  fi
fi

systemctl daemon-reload
systemctl enable xray haproxy nginx dropbear_custom ssh-ws proxydt-8081 web-panel badvpn psiphon redoox-ssh-usage.timer redoox-update.timer >/dev/null 2>&1 || true
systemctl enable openvpn@server-tcp openvpn@server-udp openvpn@server-udp992 >/dev/null 2>&1 || true
if [ -x /usr/local/bin/udp-custom ]; then
  systemctl enable udp-custom >/dev/null 2>&1 || true
fi
systemctl restart xray haproxy nginx dropbear_custom ssh-ws proxydt-8081 web-panel badvpn psiphon || true
sleep 2
if ! systemctl is-active --quiet haproxy; then
  echo "WARNING: HAProxy failed to start, retrying without port 8080"
  sed -i '/bind \*:8080/d' /etc/haproxy/haproxy.cfg
  systemctl reset-failed haproxy 2>/dev/null || true
  systemctl restart haproxy || true
  sleep 2
  if systemctl is-active --quiet haproxy; then
    echo "HAProxy recovered without port 8080"
  else
    echo "WARNING: HAProxy still not active, check: journalctl -u haproxy"
  fi
fi
systemctl restart openvpn@server-tcp openvpn@server-udp openvpn@server-udp992 || true
systemctl start redoox-ssh-usage.timer redoox-update.timer || true
for svc in xray haproxy nginx web-panel dropbear_custom ssh-ws proxydt-8081 badvpn psiphon openvpn@server-tcp openvpn@server-udp openvpn@server-udp992; do
  if systemctl is-active --quiet "$svc"; then
    echo "Service $svc: active"
  else
    echo "WARNING: service $svc is NOT active, retrying"
    systemctl reset-failed "$svc" 2>/dev/null || true
    systemctl restart "$svc" || true
    systemctl is-active --quiet "$svc" && echo "Service $svc: active after retry" || echo "WARNING: service $svc still not active, check: journalctl -u $svc"
  fi
done
if [ -x /usr/local/bin/udp-custom ]; then
  systemctl restart udp-custom || true
fi

echo ""
echo "REDOOX PANEL INSTALLED"
echo "Domain: $DOMAIN"
echo "Menu: menu"
echo "Auto update: every 6 hours from GitHub (update.sh)"
echo "Web panel: https://$DOMAIN:2087/panel-x/"
echo "Panel user: $PANEL_USER"
echo "Panel password: $PANEL_PASS"
echo "REALITY link: /etc/redoox/reality.txt"
echo "Vision WS link: /etc/redoox/vision-ws.txt"
echo "Psiphon entry: /etc/redoox/psiphon-entry.txt (HTTP Custom: /etc/redoox/psiphon-httpcustom.txt)"
echo "Ports: SSH 22 · Dropbear 143 · WS 80/8080/443 · OpenVPN 1194/992 · UDP 2100 · BadVPN 7300"
