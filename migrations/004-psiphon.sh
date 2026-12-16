#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Run as root"
  exit 1
fi
if [ -f /opt/psiphon/psiphond.config ] && systemctl is-active --quiet psiphon; then
  echo "Psiphon already installed and active"
  exit 0
fi
SERVER_IP="$(curl -s -4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')"
mkdir -p /opt/psiphon /etc/redoox
if [ ! -x /opt/psiphon/psiphond ]; then
  curl -fsSL -o /opt/psiphon/psiphond "https://raw.githubusercontent.com/Psiphon-Labs/psiphon-tunnel-core-binaries/master/psiphond/psiphond" || { echo "Psiphon download failed"; exit 1; }
  chmod +x /opt/psiphon/psiphond
fi
if [ ! -f /opt/psiphon/psiphond.config ]; then
  (cd /opt/psiphon && ./psiphond -ipaddress "$SERVER_IP" -web 3000 -protocol SSH:3001 -protocol OSSH:3002 generate) || { echo "Psiphon config generation failed"; exit 1; }
fi
cp /opt/psiphon/server-entry.dat /etc/redoox/psiphon-entry.txt
python3 -c "entry=open('/opt/psiphon/server-entry.dat').read().strip(); open('/etc/redoox/psiphon-httpcustom.txt','w').write('[splitPsiphon]'+entry+'OSSH')"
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
ufw allow 3001/tcp >/dev/null 2>&1 || true
ufw allow 3002/tcp >/dev/null 2>&1 || true
systemctl daemon-reload
systemctl enable psiphon >/dev/null 2>&1 || true
systemctl restart psiphon
sleep 3
if systemctl is-active --quiet psiphon; then
  echo "MIGRATION_004_OK psiphon active on 3001/3002"
  exit 0
fi
echo "Psiphon failed to start"
journalctl -u psiphon --no-pager -n 10
exit 1
