#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Run as root"
  exit 1
fi
python3 - <<'PYEOF'
import json
import os
import re
import shutil
import subprocess
import sys
import time

XRAY_CFG = "/usr/local/etc/xray/config.json"
XRAY_BIN = "/usr/local/bin/xray"
HAPROXY_CFG = "/etc/haproxy/haproxy.cfg"
TS = time.strftime("%Y%m%d%H%M%S")
BACKUP_DIR = f"/root/redoox-backups/migration-001-{TS}"

UPGRADE_INBOUNDS = [
    {"tag": "vless-upgrade", "listen": "127.0.0.1", "port": 10021, "protocol": "vless",
     "settings": {"clients": [], "decryption": "none"},
     "streamSettings": {"network": "httpupgrade", "security": "none",
                        "httpupgradeSettings": {"path": "/vless-upgrade", "acceptProxyProtocol": True}}},
    {"tag": "vmess-upgrade", "listen": "127.0.0.1", "port": 10022, "protocol": "vmess",
     "settings": {"clients": []},
     "streamSettings": {"network": "httpupgrade", "security": "none",
                        "httpupgradeSettings": {"path": "/vmess-upgrade", "acceptProxyProtocol": True}}},
    {"tag": "trojan-upgrade", "listen": "127.0.0.1", "port": 10023, "protocol": "trojan",
     "settings": {"clients": []},
     "streamSettings": {"network": "httpupgrade", "security": "none",
                        "httpupgradeSettings": {"path": "/trojan-upgrade", "acceptProxyProtocol": True}}},
    {"tag": "ss-upgrade", "listen": "127.0.0.1", "port": 10024, "protocol": "shadowsocks",
     "settings": {"clients": [], "network": "tcp,udp"},
     "streamSettings": {"network": "httpupgrade", "security": "none",
                        "httpupgradeSettings": {"path": "/ss-upgrade", "acceptProxyProtocol": True}}},
]
MIRROR = [(10012, [10005, 10021]), (10002, [10006, 10022]), (10013, [10007, 10023]), (10004, [10008, 10024])]
GRPC_BLOCK = """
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
"""
UPGRADE_ACLS = """    acl acl_path_vlessup path -i -m beg /vless-upgrade
    use_backend vlessup_backend if acl_path_vlessup
    acl acl_path_vmessup path -i -m beg /vmess-upgrade
    use_backend vmessup_backend if acl_path_vmessup
    acl acl_path_trojanup path -i -m beg /trojan-upgrade
    use_backend trojanup_backend if acl_path_trojanup
    acl acl_path_ssup path -i -m beg /ss-upgrade
    use_backend ssup_backend if acl_path_ssup
"""

def run(cmd, timeout=60):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

def counts(cfg):
    return {ib.get("port"): len(ib.get("settings", {}).get("clients", []) or []) for ib in cfg.get("inbounds", [])}

def rollback(reason):
    print("ROLLBACK", reason)
    shutil.copy2(os.path.join(BACKUP_DIR, "config.json"), XRAY_CFG)
    shutil.copy2(os.path.join(BACKUP_DIR, "haproxy.cfg"), HAPROXY_CFG)
    run(["systemctl", "restart", "xray"])
    run(["systemctl", "restart", "haproxy"])
    sys.exit(1)

os.makedirs(BACKUP_DIR, exist_ok=True)
shutil.copy2(XRAY_CFG, os.path.join(BACKUP_DIR, "config.json"))
shutil.copy2(HAPROXY_CFG, os.path.join(BACKUP_DIR, "haproxy.cfg"))
cfg = json.load(open(XRAY_CFG))
before = counts(cfg)
ports = {ib.get("port") for ib in cfg.get("inbounds", [])}
for ib in UPGRADE_INBOUNDS:
    if ib["port"] not in ports:
        cfg["inbounds"].append(json.loads(json.dumps(ib)))
by_port = {ib.get("port"): ib for ib in cfg["inbounds"]}
for ws_port, targets in MIRROR:
    src = by_port.get(ws_port)
    if not src:
        continue
    for tp in targets:
        dst = by_port.get(tp)
        if not dst:
            continue
        dst_clients = dst.setdefault("settings", {}).setdefault("clients", [])
        for c in src.get("settings", {}).get("clients", []) or []:
            key = c.get("id") or c.get("password")
            if not any((x.get("id") or x.get("password")) == key for x in dst_clients):
                dst_clients.append(json.loads(json.dumps(c)))
tmp_cfg = XRAY_CFG + ".mig001.json"
json.dump(cfg, open(tmp_cfg, "w"), indent=2)
t = run([XRAY_BIN, "run", "-test", "-config", tmp_cfg])
if t.returncode != 0:
    print("XRAY_TEST_FAIL")
    os.remove(tmp_cfg)
    sys.exit(1)
hap = open(HAPROXY_CFG).read()
if "grpc_plain_frontend" not in hap:
    if "use_backend grpc_backend if acl_http2" not in hap:
        print("HAPROXY_GRPC_LINE_NOT_FOUND")
        sys.exit(1)
    hap = hap.replace("use_backend grpc_backend if acl_http2", "use_backend recir_grpc if acl_http2")
    m = re.search(r"(    acl acl_path_visionws[^\n]*\n    use_backend visionws_backend[^\n]*\n)", hap)
    if m:
        hap = hap.replace(m.group(1), UPGRADE_ACLS + m.group(1))
    else:
        m2 = re.search(r"(    acl acl_path_vless[^\n]*\n)", hap)
        if not m2:
            print("HAPROXY_VLESS_ACL_NOT_FOUND")
            sys.exit(1)
        hap = hap.replace(m2.group(1), UPGRADE_ACLS + m2.group(1))
    hap = hap.rstrip() + "\n" + GRPC_BLOCK
tmp_hap = HAPROXY_CFG + ".mig001"
open(tmp_hap, "w").write(hap)
t = run(["haproxy", "-c", "-f", tmp_hap])
if t.returncode != 0:
    print("HAPROXY_TEST_FAIL")
    os.remove(tmp_hap)
    sys.exit(1)
os.replace(tmp_cfg, XRAY_CFG)
os.replace(tmp_hap, HAPROXY_CFG)
run(["ufw", "allow", "2052/tcp"], 30)
if run(["systemctl", "restart", "xray"]).returncode != 0:
    rollback("xray restart")
if run(["systemctl", "restart", "haproxy"]).returncode != 0:
    rollback("haproxy restart")
after = counts(json.load(open(XRAY_CFG)))
for p in [10012, 10013, 10002, 10004, 10017, 10019]:
    if before.get(p, 0) != after.get(p, 0):
        rollback(f"count changed {p}")
print("MIGRATION_001_OK")
PYEOF
