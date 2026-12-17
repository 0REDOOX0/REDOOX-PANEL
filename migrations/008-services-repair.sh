#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Run as root"
  exit 1
fi
DOMAIN="$(cat /etc/redoox/domain 2>/dev/null)"
SERVER_IP="$(curl -s -4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')"
FAILED=""

mkdir -p /etc/dropbear
if command -v dropbearkey >/dev/null 2>&1; then
  [ -f /etc/dropbear/dropbear_rsa_host_key ] || dropbearkey -t rsa -f /etc/dropbear/dropbear_rsa_host_key >/dev/null 2>&1 || true
  [ -f /etc/dropbear/dropbear_ecdsa_host_key ] || dropbearkey -t ecdsa -f /etc/dropbear/dropbear_ecdsa_host_key >/dev/null 2>&1 || true
  [ -f /etc/dropbear/dropbear_ed25519_host_key ] || dropbearkey -t ed25519 -f /etc/dropbear/dropbear_ed25519_host_key >/dev/null 2>&1 || true
fi

if [ ! -x /usr/local/bin/badvpn-udpgw ]; then
  rm -rf /tmp/badvpn-build
  if git clone -q https://github.com/ambrop72/badvpn /tmp/badvpn-build; then
    mkdir -p /tmp/badvpn-build/build
    cd /tmp/badvpn-build/build
    if cmake .. -DBUILD_NOTHING_BY_DEFAULT=1 -DBUILD_UDPGW=1 -DCMAKE_POLICY_VERSION_MINIMUM=3.5 >/dev/null 2>&1 && make -j"$(nproc)" >/dev/null 2>&1; then
      cp udpgw/badvpn-udpgw /usr/local/bin/badvpn-udpgw
      echo "BadVPN udpgw built"
    else
      echo "BadVPN build failed"
      FAILED="$FAILED badvpn-build"
    fi
    cd /root
  else
    echo "BadVPN clone failed"
    FAILED="$FAILED badvpn-build"
  fi
fi

PAM_PLUGIN="$(find /usr -name "openvpn-plugin-auth-pam.so" 2>/dev/null | head -1)"
if [ -z "$PAM_PLUGIN" ]; then
  apt-get install -y openvpn >/dev/null 2>&1 || true
  PAM_PLUGIN="$(find /usr -name "openvpn-plugin-auth-pam.so" 2>/dev/null | head -1)"
fi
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

mkdir -p /opt/psiphon
if [ ! -x /opt/psiphon/psiphond ]; then
  curl -fsSL -o /opt/psiphon/psiphond "https://raw.githubusercontent.com/Psiphon-Labs/psiphon-tunnel-core-binaries/master/psiphond/psiphond" || echo "Psiphon download failed"
  chmod +x /opt/psiphon/psiphond 2>/dev/null || true
fi
if [ -x /opt/psiphon/psiphond ] && [ ! -f /opt/psiphon/psiphond.config ]; then
  (cd /opt/psiphon && ./psiphond -ipaddress "$SERVER_IP" -web 3000 -protocol SSH:3001 -protocol OSSH:3002 -protocol FRONTED-MEEK-OSSH:8880 generate) || echo "Psiphon config generation failed"
fi
if [ -f /opt/psiphon/server-entry.dat ] && [ ! -f /etc/redoox/psiphon-entry.txt ]; then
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
fi
if [ -f /opt/psiphon/psiphond.config ]; then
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
for svc in dropbear_custom ssh-ws proxydt-8081 web-panel badvpn psiphon openvpn@server-tcp openvpn@server-udp openvpn@server-udp992; do
  systemctl enable --now "$svc" >/dev/null 2>&1 || systemctl restart "$svc" || true
done
sleep 3
for svc in dropbear_custom ssh-ws proxydt-8081 web-panel badvpn psiphon openvpn@server-tcp openvpn@server-udp openvpn@server-udp992; do
  if systemctl is-active --quiet "$svc"; then
    echo "Service $svc: active"
  else
    echo "Service $svc: NOT active"
    journalctl -u "$svc" --no-pager -n 5 2>/dev/null
    FAILED="$FAILED $svc"
  fi
done
if [ ! -x /usr/local/bin/udp-custom ]; then
  echo "udp-custom binary absent, left inactive (not downloaded)"
fi
if [ -n "$FAILED" ]; then
  echo "MIGRATION_008 incomplete, failed:$FAILED"
  exit 1
fi
echo "MIGRATION_008_OK all panel services repaired and active"
exit 0
