#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Run as root"
  exit 1
fi
if [ ! -x /opt/psiphon/psiphond ]; then
  echo "Psiphon not installed yet, skipping"
  exit 2
fi
if grep -q "FRONTED-MEEK-OSSH" /opt/psiphon/psiphond.config 2>/dev/null; then
  echo "Psiphon meek already configured"
  exit 0
fi
SERVER_IP="$(curl -s -4 --max-time 10 https://api.ipify.org || hostname -I | awk '{print $1}')"
DOMAIN="$(cat /etc/redoox/domain 2>/dev/null)"
if [ -z "$DOMAIN" ]; then
  DOMAIN="$SERVER_IP"
fi
systemctl stop psiphon 2>/dev/null || true
cp /opt/psiphon/psiphond.config /opt/psiphon/psiphond.config.pre-meek 2>/dev/null || true
rm -f /opt/psiphon/psiphond.config /opt/psiphon/server-entry.dat
(cd /opt/psiphon && ./psiphond -ipaddress "$SERVER_IP" -web 3000 -protocol SSH:3001 -protocol OSSH:3002 -protocol FRONTED-MEEK-OSSH:8880 generate) || { echo "Psiphon meek config generation failed"; exit 1; }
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
ufw allow 8880/tcp >/dev/null 2>&1 || true
systemctl restart psiphon
sleep 3
if systemctl is-active --quiet psiphon; then
  echo "MIGRATION_005_OK psiphon meek active on 8880 (fronting: $DOMAIN)"
  exit 0
fi
echo "Psiphon failed after meek upgrade"
journalctl -u psiphon --no-pager -n 10
exit 1
