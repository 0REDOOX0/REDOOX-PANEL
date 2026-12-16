#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Run as root"
  exit 1
fi
CFG=/etc/haproxy/haproxy.cfg
if [ ! -f "$CFG" ]; then
  echo "No HAProxy config, skipping"
  exit 0
fi
if ss -tlnp 2>/dev/null | grep -q ":8080 "; then
  if ! ss -tlnp 2>/dev/null | grep ":8080 " | grep -q haproxy; then
    echo "Port 8080 held by another process, removing HAProxy 8080 bind"
    cp "$CFG" "$CFG.pre-mig002"
    sed -i '/bind \*:8080/d' "$CFG"
  fi
fi
if ! haproxy -c -f "$CFG" >/dev/null 2>&1; then
  echo "HAProxy config invalid after 8080 fix"
  exit 1
fi
systemctl reset-failed haproxy 2>/dev/null || true
systemctl restart haproxy
sleep 2
if systemctl is-active --quiet haproxy; then
  echo "MIGRATION_002_OK haproxy active"
  exit 0
fi
echo "HAProxy still not active"
journalctl -u haproxy --no-pager -n 10
exit 1
