#!/bin/bash
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
CYAN='\033[0;36m'
PURPLE='\033[0;35m'
WHITE='\033[0;37m'
NC='\e[0m'
export EROR="[${RED} EROR ${NC}]"
export OKEY="[${GREEN} OKEY ${NC}]"
export INFO="[${YELLOW} INFO ${NC}]"
if [ "${EUID}" -ne 0 ]; then
  echo -e "${EROR} Please Run This Script As Root User !"
  exit 1
fi
python3 - "$@" <<'PYEOF'
#!/usr/bin/env python3
import base64
import fcntl
import json
import os
import pwd
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, timedelta
from urllib.parse import quote

BOT_DATA = os.environ.get("REDOOX_BOT_DATA", "/opt/orxtunnel_bot/bot_data.json")
XRAY_CFG = os.environ.get("REDOOX_XRAY_CFG", "/usr/local/etc/xray/config.json")
XRAY_BIN = "/usr/local/bin/xray"
STATE_DIR = os.environ.get("REDOOX_STATE_DIR", "/opt/redoox-panel")
SSH_USAGE_FILE = os.path.join(STATE_DIR, "ssh_usage.json")
SSH_USAGE_LOCK = os.path.join(STATE_DIR, "ssh_usage.lock")
OLD_MENU = "/usr/local/bin/eclipse-menu"
def _server_ip():
    v = os.environ.get("REDOOX_SERVER_IP")
    if v:
        return v
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"

SERVER_IP = _server_ip()
LOCATION = os.environ.get("REDOOX_LOCATION", "VPS")

def _default_domain():
    v = os.environ.get("REDOOX_DOMAIN")
    if v:
        return v
    try:
        with open("/etc/redoox/domain") as f:
            d = f.read().strip()
            if d:
                return d
    except Exception:
        pass
    return SERVER_IP

DEFAULT_DOMAIN = _default_domain()
WIDTH = 76

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

def fg(r, g, b):
    return f"\033[38;2;{r};{g};{b}m"

def bg(r, g, b):
    return f"\033[48;2;{r};{g};{b}m"

PINK = fg(255, 128, 196)
PURPLE = fg(178, 132, 255)
CYAN = fg(64, 224, 255)
TEAL = fg(45, 212, 191)
GREEN = fg(74, 222, 128)
YELLOW = fg(250, 204, 21)
ORANGE = fg(251, 146, 60)
RED = fg(248, 113, 113)
GREY = fg(148, 163, 184)
WHITE = fg(241, 245, 249)
DARK = fg(15, 23, 42)

SERVICES = [
    ("xray", "XRAY"),
    ("haproxy", "HAPROXY"),
    ("ssh", "SSH"),
    ("dropbear_custom", "DROPBEAR"),
    ("ssh-ws", "SSH-WS"),
    ("udp-custom", "UDP"),
    ("nginx", "NGINX"),
    ("openvpn@server-tcp", "OPENVPN TCP"),
    ("openvpn@server-udp", "OPENVPN UDP"),
    ("openvpn@server-udp992", "OPENVPN UDP992"),
    ("badvpn", "BADVPN"),
    ("proxydt-8081", "PROXYDT"),
    ("web-panel", "WEB PANEL"),
]

XRAY_PROTOS = {
    "vless": (10012, "/vless", "VLESS"),
    "vmess": (10002, "/vmess", "VMESS"),
    "trojan": (10013, "/trojan-ws", "TROJAN"),
    "shadowsocks": (10004, "/ss-ws", "SHADOWSOCKS"),
}

USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{2,15}$")
ALIAS_RE = re.compile(r"^[A-Za-z0-9_.-]{1,24}$")


TRANSPORTS = {
    "vless": {"ws": (10012, "/vless"), "grpc": (10005, "vless-grpc"), "upgrade": (10021, "/vless-upgrade")},
    "vmess": {"ws": (10002, "/vmess"), "grpc": (10006, "vmess-grpc"), "upgrade": (10022, "/vmess-upgrade")},
    "trojan": {"ws": (10013, "/trojan-ws"), "grpc": (10007, "trojan-grpc"), "upgrade": (10023, "/trojan-upgrade")},
    "shadowsocks": {"ws": (10004, "/ss-ws"), "grpc": (10008, "ss-grpc"), "upgrade": (10024, "/ss-upgrade")},
}
GRPC_NTLS_PORT = 2052

def run(cmd, inp=None, timeout=30):
    try:
        return subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        class R:
            returncode = 1
            stdout = ""
            stderr = str(e)
        return R()

def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {} if default is None else default

def save_json_atomic(path, data):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    try:
        shutil.copy2(path, f"{path}.redooxbak-{stamp}")
    except Exception:
        pass
    tmp = path + ".redooxtmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)

def domain():
    return load_json(BOT_DATA).get("cloudflare_domain") or DEFAULT_DOMAIN

def days_to_date(days):
    return (date.today() + timedelta(days=int(days))).isoformat()

def is_expired(exp):
    try:
        return date.fromisoformat(str(exp)) < date.today()
    except Exception:
        return False

def days_left(exp):
    try:
        return (date.fromisoformat(str(exp)) - date.today()).days
    except Exception:
        return None

def fmt_bytes(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.2f} {u}"
        n /= 1024

def service_active(name):
    return run(["systemctl", "is-active", name], timeout=10).stdout.strip() == "active"

def ssh_accounts():
    bd = load_json(BOT_DATA)
    owners = bd.get("ssh_owners", {}) or {}
    times = bd.get("ssh_time_users", {}) or {}
    out = []
    for user in sorted(owners, key=str.lower):
        st = run(["passwd", "-S", user], timeout=10)
        status = "?"
        if st.returncode == 0:
            parts = st.stdout.split()
            if len(parts) > 1:
                status = "active" if parts[1] == "P" else parts[1]
        out.append({"user": user, "expire": times.get(user, "-"), "status": status})
    return out

def xray_accounts():
    bd = load_json(BOT_DATA)
    xu = bd.get("xray_users", {}) or {}
    out = []
    for cred, meta in xu.items():
        if isinstance(meta, dict):
            out.append({
                "cred": cred,
                "alias": meta.get("alias", ""),
                "expire": meta.get("expire", "-"),
                "protocol": meta.get("protocol", ""),
            })
    return sorted(out, key=lambda x: (x["protocol"], x["alias"].lower()))

def fmt_duration(secs):
    try:
        secs = int(secs)
    except Exception:
        return "-"
    d, secs = divmod(secs, 86400)
    h, secs = divmod(secs, 3600)
    m = secs // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"

def _ps_rows():
    rows = []
    r = run(["ps", "-eo", "pid,ppid,user,etimes,args"], timeout=15)
    for line in r.stdout.splitlines()[1:]:
        parts = line.split(None, 4)
        if len(parts) < 5:
            continue
        try:
            rows.append({
                "pid": int(parts[0]),
                "ppid": int(parts[1]),
                "user": parts[2],
                "etimes": int(parts[3]),
                "args": parts[4],
            })
        except Exception:
            continue
    return rows

def _proc_user(pid):
    try:
        for line in open(f"/proc/{int(pid)}/status"):
            if line.startswith("Uid:"):
                uid = int(line.split()[1])
                return pwd.getpwuid(uid).pw_name
    except Exception:
        pass
    return None

def _ss_sockets():
    sockets = []
    r = run(["ss", "-tinpe", "state", "established"], timeout=15)
    cur = None
    for line in r.stdout.splitlines():
        if line.startswith("ESTAB"):
            parts = line.split()
            rest = " ".join(parts[5:])
            pm = re.search(r'users:\(\("([^"]+)",pid=(\d+)', rest)
            im = re.search(r"ino:(\d+)", rest)
            local = parts[3] if len(parts) > 3 else ""
            peer = parts[4] if len(parts) > 4 else ""
            lm = re.search(r":(\d+)$", local)
            cur = {
                "local": local,
                "peer": peer,
                "local_port": int(lm.group(1)) if lm else 0,
                "pname": pm.group(1) if pm else "",
                "pid": int(pm.group(2)) if pm else 0,
                "ino": im.group(1) if im else "",
                "up": 0,
                "down": 0,
            }
            sockets.append(cur)
        elif cur is not None and line[:1] in (" ", "\t"):
            sm = re.search(r"bytes_sent:(\d+)", line)
            rm = re.search(r"bytes_received:(\d+)", line)
            if sm:
                cur["down"] = int(sm.group(1))
            if rm:
                cur["up"] = int(rm.group(1))
    return sockets

def ssh_session_details():
    rows = _ps_rows()
    by_pid = {r["pid"]: r for r in rows}
    children = {}
    for r in rows:
        children.setdefault(r["ppid"], []).append(r)
    title_user = {}
    for r in rows:
        m = re.match(r"(?:sshd|dropbear): ([A-Za-z_][A-Za-z0-9_-]*)@", r["args"].strip())
        if m:
            title_user[r["pid"]] = m.group(1)

    def resolve_user(pid):
        if pid in title_user:
            return title_user[pid], pid
        row = by_pid.get(pid)
        if row and row["user"] not in ("root", ""):
            return row["user"], pid
        for ch in children.get(pid, []):
            if ch["pid"] in title_user:
                return title_user[ch["pid"]], ch["pid"]
            if ch["user"] not in ("root", ""):
                return ch["user"], ch["pid"]
        if row and row["ppid"] in title_user:
            return title_user[row["ppid"]], pid
        pu = _proc_user(pid)
        if pu and pu != "root":
            return pu, pid
        for ch in children.get(pid, []):
            pu = _proc_user(ch["pid"])
            if pu and pu != "root":
                return pu, ch["pid"]
        return None, pid

    sessions = []
    seen = set()
    for s in _ss_sockets():
        if s["pname"] not in ("sshd", "dropbear") and s["local_port"] not in (22, 143):
            continue
        user, upid = resolve_user(s["pid"]) if s["pid"] else (None, 0)
        if not user or user == "root":
            continue
        key = s["ino"] or f"pid:{s['pid']}:{s['local']}:{s['peer']}"
        if key in seen:
            continue
        seen.add(key)
        loopback = s["peer"].startswith("127.") or s["peer"].startswith("[::1]")
        if s["pname"] == "dropbear":
            transport = "SSL" if loopback else "DROPBEAR"
        else:
            transport = "WS/SSL" if loopback else "SSH"
        etimes = None
        for cand in (upid, s["pid"]):
            if cand in by_pid:
                etimes = by_pid[cand]["etimes"]
                break
        sessions.append({
            "user": user,
            "pid": s["pid"],
            "key": key,
            "transport": transport,
            "etimes": etimes,
            "up": s["up"],
            "down": s["down"],
        })
    if not sessions:
        for pid, user in title_user.items():
            if user == "root":
                continue
            if by_pid.get(pid, {}).get("ppid") in title_user:
                continue
            sessions.append({
                "user": user,
                "pid": pid,
                "key": f"pid:{pid}",
                "transport": "SSH",
                "etimes": by_pid.get(pid, {}).get("etimes"),
                "up": 0,
                "down": 0,
            })
    return sorted(sessions, key=lambda x: (x["user"].lower(), x["pid"]))

def active_ssh_sessions():
    out = {}
    for s in ssh_session_details():
        out[s["user"]] = out.get(s["user"], 0) + 1
    return out

def ssh_active_summary(sessions=None):
    if sessions is None:
        sessions = ssh_session_details()
    per_user = {}
    for s in sessions:
        u = per_user.setdefault(s["user"], {
            "sessions": 0, "up": 0, "down": 0, "total": 0,
            "transports": set(), "max_etimes": None,
        })
        u["sessions"] += 1
        u["up"] += s["up"]
        u["down"] += s["down"]
        u["total"] += s["up"] + s["down"]
        u["transports"].add(s["transport"])
        if s["etimes"] is not None:
            u["max_etimes"] = max(u["max_etimes"] or 0, s["etimes"])
    return {
        "users": len(per_user),
        "sessions": len(sessions),
        "per_user": per_user,
        "up": sum(s["up"] for s in sessions),
        "down": sum(s["down"] for s in sessions),
        "total": sum(s["up"] + s["down"] for s in sessions),
    }

def _now_iso():
    return datetime.now().isoformat(timespec="seconds")

def load_ssh_usage():
    data = load_json(SSH_USAGE_FILE)
    if not isinstance(data, dict) or "users" not in data:
        return {"started": _now_iso(), "updated": _now_iso(), "baselined": False, "users": {}, "sockets": {}}
    data.setdefault("sockets", {})
    data.setdefault("baselined", True)
    return data

def save_ssh_usage(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = SSH_USAGE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, SSH_USAGE_FILE)

def update_ssh_usage(sessions=None):
    if sessions is None:
        sessions = ssh_session_details()
    os.makedirs(STATE_DIR, exist_ok=True)
    lock_f = open(SSH_USAGE_LOCK, "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX)
        state = load_ssh_usage()
        baseline = not state.get("baselined")
        if baseline:
            state["started"] = _now_iso()
        prev = state.get("sockets", {}) or {}
        current = {}
        for s in sessions:
            key = s["key"]
            current[key] = {"user": s["user"], "up": s["up"], "down": s["down"]}
            p = prev.get(key)
            if baseline:
                d_up = d_down = 0
            elif p and p.get("user") == s["user"]:
                d_up = s["up"] - int(p.get("up", 0)) if s["up"] >= int(p.get("up", 0)) else s["up"]
                d_down = s["down"] - int(p.get("down", 0)) if s["down"] >= int(p.get("down", 0)) else s["down"]
            else:
                d_up, d_down = s["up"], s["down"]
            u = state["users"].setdefault(s["user"], {"up": 0, "down": 0, "last_seen": _now_iso()})
            u["up"] = int(u.get("up", 0)) + int(d_up)
            u["down"] = int(u.get("down", 0)) + int(d_down)
            u["last_seen"] = _now_iso()
        state["sockets"] = current
        state["baselined"] = True
        state["updated"] = _now_iso()
        save_ssh_usage(state)
        return state
    finally:
        try:
            fcntl.flock(lock_f, fcntl.LOCK_UN)
        except Exception:
            pass
        lock_f.close()

def reset_ssh_usage():
    os.makedirs(STATE_DIR, exist_ok=True)
    lock_f = open(SSH_USAGE_LOCK, "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX)
        save_ssh_usage({"started": _now_iso(), "updated": _now_iso(), "baselined": False, "users": {}, "sockets": {}})
    finally:
        try:
            fcntl.flock(lock_f, fcntl.LOCK_UN)
        except Exception:
            pass
        lock_f.close()
    return update_ssh_usage()

def ssh_usage_totals(state):
    users = (state or {}).get("users", {}) or {}
    up = sum(int(v.get("up", 0)) for v in users.values())
    down = sum(int(v.get("down", 0)) for v in users.values())
    return {"up": up, "down": down, "total": up + down}

def ssh_create(user, password, days):
    user = (user or "").lower()
    if not USER_RE.match(user):
        return "Invalid username: 3-16 chars, letters/digits/_/-"
    if len(password) < 4:
        return "Password too short, min 4"
    if run(["id", user]).returncode == 0:
        return "User already exists"
    r = run(["useradd", "-s", "/bin/false", user])
    if r.returncode != 0:
        return "useradd failed: " + r.stderr.strip()
    r = run(["chpasswd"], inp=f"{user}:{password}\n")
    if r.returncode != 0:
        run(["userdel", user])
        detail = (r.stderr or r.stdout or "").strip().splitlines()
        return "chpasswd failed" + (": " + detail[0][:120] if detail else "")
    exp = days_to_date(days)
    run(["chage", "-E", exp, user])
    bd = load_json(BOT_DATA)
    bd.setdefault("ssh_owners", {})[user] = "terminal"
    bd.setdefault("ssh_time_users", {})[user] = exp
    bd.setdefault("ssh_banner_titles", {})[user] = "UNLIMITED INTERNET"
    save_json_atomic(BOT_DATA, bd)
    return None

def xray_links(proto, cred, alias):
    d = domain()
    tr = TRANSPORTS[proto]
    wsp = quote(tr["ws"][1], safe="")
    upp = quote(tr["upgrade"][1], safe="")
    svc = tr["grpc"][1]
    a = quote(alias)
    if proto == "vless":
        return [
            ("WS TLS", f"vless://{cred}@{d}:443?encryption=none&security=tls&sni={d}&fp=chrome&type=ws&host={d}&path={wsp}#{a}-WS-TLS"),
            ("WS NTLS", f"vless://{cred}@{d}:80?encryption=none&security=none&type=ws&host={d}&path={wsp}#{a}-WS-NTLS"),
            ("GRPC TLS", f"vless://{cred}@{d}:443?encryption=none&security=tls&sni={d}&fp=chrome&type=grpc&serviceName={svc}&mode=gun#{a}-GRPC-TLS"),
            ("GRPC NTLS", f"vless://{cred}@{d}:{GRPC_NTLS_PORT}?encryption=none&security=none&type=grpc&serviceName={svc}&mode=gun#{a}-GRPC-NTLS"),
            ("UPGRADE TLS", f"vless://{cred}@{d}:443?encryption=none&security=tls&sni={d}&fp=chrome&type=httpupgrade&host={d}&path={upp}#{a}-UPGRADE-TLS"),
            ("UPGRADE NTLS", f"vless://{cred}@{d}:80?encryption=none&security=none&type=httpupgrade&host={d}&path={upp}#{a}-UPGRADE-NTLS"),
        ]
    if proto == "trojan":
        return [
            ("WS TLS", f"trojan://{cred}@{d}:443?security=tls&sni={d}&fp=chrome&type=ws&host={d}&path={wsp}#{a}-WS-TLS"),
            ("WS NTLS", f"trojan://{cred}@{d}:80?security=none&type=ws&host={d}&path={wsp}#{a}-WS-NTLS"),
            ("GRPC TLS", f"trojan://{cred}@{d}:443?security=tls&sni={d}&fp=chrome&type=grpc&serviceName={svc}&mode=gun#{a}-GRPC-TLS"),
            ("GRPC NTLS", f"trojan://{cred}@{d}:{GRPC_NTLS_PORT}?security=none&type=grpc&serviceName={svc}&mode=gun#{a}-GRPC-NTLS"),
            ("UPGRADE TLS", f"trojan://{cred}@{d}:443?security=tls&sni={d}&fp=chrome&type=httpupgrade&host={d}&path={upp}#{a}-UPGRADE-TLS"),
            ("UPGRADE NTLS", f"trojan://{cred}@{d}:80?security=none&type=httpupgrade&host={d}&path={upp}#{a}-UPGRADE-NTLS"),
        ]
    if proto == "vmess":
        def vm(net, port, tls, path, typ="none"):
            obj = {"v": "2", "ps": alias, "add": d, "port": str(port), "id": cred, "aid": "0", "net": net, "type": typ, "host": d, "path": path, "tls": tls, "sni": d if tls == "tls" else ""}
            return "vmess://" + base64.b64encode(json.dumps(obj).encode()).decode()
        return [
            ("WS TLS", vm("ws", 443, "tls", tr["ws"][1])),
            ("WS NTLS", vm("ws", 80, "", tr["ws"][1])),
            ("GRPC TLS", vm("grpc", 443, "tls", svc, "gun")),
            ("GRPC NTLS", vm("grpc", GRPC_NTLS_PORT, "", svc, "gun")),
            ("UPGRADE TLS", vm("httpupgrade", 443, "tls", tr["upgrade"][1])),
            ("UPGRADE NTLS", vm("httpupgrade", 80, "", tr["upgrade"][1])),
        ]
    raw = base64.b64encode(f"aes-256-gcm:{cred}".encode()).decode()
    def ss(port, plugin):
        return f"ss://{raw}@{d}:{port}?plugin={quote(plugin, safe='')}#{a}"
    return [
        ("WS TLS", ss(443, f"v2ray-plugin;mode=websocket;host={d};path={tr['ws'][1]};tls")),
        ("WS NTLS", ss(80, f"v2ray-plugin;mode=websocket;host={d};path={tr['ws'][1]}")),
        ("GRPC TLS", ss(443, f"v2ray-plugin;mode=grpc;host={d};serviceName={svc};tls")),
        ("GRPC NTLS", ss(GRPC_NTLS_PORT, f"v2ray-plugin;mode=grpc;host={d};serviceName={svc}")),
    ]

def xray_link(proto, cred, alias):
    links = xray_links(proto, cred, alias)
    return links[0][1] if links else ""

def _fix_xray_cfg_perms():
    try:
        os.chown(XRAY_CFG, 0, pwd.getpwnam("xray").pw_gid)
    except Exception:
        pass
    try:
        os.chmod(XRAY_CFG, 0o640)
    except Exception:
        pass

def apply_xray(cfg):
    save_json_atomic(XRAY_CFG, cfg)
    _fix_xray_cfg_perms()
    t = run([XRAY_BIN, "run", "-test", "-config", XRAY_CFG], timeout=30)
    if t.returncode != 0:
        backups = sorted([p for p in os.listdir(os.path.dirname(XRAY_CFG)) if p.startswith("config.json.redooxbak-")])
        if backups:
            shutil.copy2(os.path.join(os.path.dirname(XRAY_CFG), backups[-1]), XRAY_CFG)
            _fix_xray_cfg_perms()
        return "Xray config test failed, change rolled back"
    r = run(["systemctl", "restart", "xray.service"], timeout=60)
    if r.returncode != 0:
        return "Xray restart failed: " + r.stderr.strip()
    return None

def xray_create(proto, alias, days):
    if proto not in XRAY_PROTOS:
        return "Unknown protocol", None
    if not ALIAS_RE.match(alias):
        return "Invalid alias", None
    port, path, label = XRAY_PROTOS[proto]
    cfg = load_json(XRAY_CFG)
    inbound = None
    for ib in cfg.get("inbounds", []):
        if ib.get("port") == port:
            inbound = ib
            break
    if inbound is None:
        return "Inbound not found", None
    clients = inbound.setdefault("settings", {}).setdefault("clients", [])
    if any(c.get("email") == alias for c in clients):
        return "Alias already exists for this protocol", None
    if proto == "trojan":
        cred = secrets.token_hex(12)
        client = {"email": alias, "level": 0, "password": cred}
    elif proto == "vless":
        cred = str(uuid.uuid4())
        client = {"id": cred, "email": alias, "level": 0, "flow": ""}
    elif proto == "vmess":
        cred = str(uuid.uuid4())
        client = {"id": cred, "email": alias, "level": 0, "alterId": 0}
    else:
        cred = secrets.token_hex(12)
        client = {"email": alias, "password": cred, "level": 0}
    clients.append(client)
    for tr_name, (tr_port, _tr_val) in TRANSPORTS[proto].items():
        if tr_port == port:
            continue
        for ib in cfg.get("inbounds", []):
            if ib.get("port") == tr_port:
                ib_clients = ib.setdefault("settings", {}).setdefault("clients", [])
                if not any(c.get("password") == cred or c.get("id") == cred for c in ib_clients):
                    ib_clients.append(dict(client))
    e = apply_xray(cfg)
    if e:
        return e, None
    bd = load_json(BOT_DATA)
    bd.setdefault("xray_users", {})[cred] = {
        "alias": alias, "expire": days_to_date(days), "owner": "terminal",
        "handle": "", "protocol": proto,
    }
    save_json_atomic(BOT_DATA, bd)
    return None, cred

def ssh_delete(user):
    bd = load_json(BOT_DATA)
    names = {u.lower(): u for u in (bd.get("ssh_owners", {}) or {})}
    if user.lower() not in names:
        return "SSH account not found"
    user = names[user.lower()]
    run(["userdel", user])
    for key in ("ssh_owners", "ssh_time_users", "ssh_banner_titles"):
        (bd.get(key, {}) or {}).pop(user, None)
    save_json_atomic(BOT_DATA, bd)
    return None

def ssh_renew(user, days):
    bd = load_json(BOT_DATA)
    names = {u.lower(): u for u in (bd.get("ssh_owners", {}) or {})}
    if user.lower() not in names:
        return "SSH account not found", None
    user = names[user.lower()]
    cur = bd.get("ssh_time_users", {}).get(user)
    try:
        base = date.fromisoformat(cur) if cur else date.today()
    except Exception:
        base = date.today()
    if base < date.today():
        base = date.today()
    exp = (base + timedelta(days=days)).isoformat()
    run(["chage", "-E", exp, user])
    bd.setdefault("ssh_time_users", {})[user] = exp
    save_json_atomic(BOT_DATA, bd)
    return None, exp

def ssh_set_password(user, password):
    if len(password) < 4:
        return "Password too short, min 4"
    bd = load_json(BOT_DATA)
    names = {u.lower(): u for u in (bd.get("ssh_owners", {}) or {})}
    user = names.get((user or "").lower(), (user or "").lower())
    r = run(["chpasswd"], inp=f"{user}:{password}\n")
    if r.returncode == 0:
        return None
    detail = (r.stderr or r.stdout or "").strip().splitlines()
    return "chpasswd failed" + (": " + detail[0][:120] if detail else "")

def xray_find(alias):
    bd = load_json(BOT_DATA)
    for cred, meta in (bd.get("xray_users", {}) or {}).items():
        if isinstance(meta, dict) and meta.get("alias", "").lower() == alias.lower():
            return cred, meta
    return None, None

def xray_delete(alias):
    cred, meta = xray_find(alias)
    if not cred:
        return "Xray account not found"
    cfg = load_json(XRAY_CFG)
    for ib in cfg.get("inbounds", []):
        clients = ib.get("settings", {}).get("clients", [])
        if clients:
            ib["settings"]["clients"] = [c for c in clients if c.get("password") != cred and c.get("id") != cred]
    e = apply_xray(cfg)
    if e:
        return e
    bd = load_json(BOT_DATA)
    (bd.get("xray_users", {}) or {}).pop(cred, None)
    save_json_atomic(BOT_DATA, bd)
    return None

def xray_renew(alias, days):
    cred, meta = xray_find(alias)
    if not cred:
        return "Xray account not found", None
    cur = meta.get("expire")
    try:
        base = date.fromisoformat(cur) if cur else date.today()
    except Exception:
        base = date.today()
    if base < date.today():
        base = date.today()
    exp = (base + timedelta(days=days)).isoformat()
    meta["expire"] = exp
    bd = load_json(BOT_DATA)
    bd["xray_users"][cred] = meta
    save_json_atomic(BOT_DATA, bd)
    return None, exp

def backup_accounts(dest_root="/root/redoox-backups"):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = f"{dest_root}/{stamp}"
    os.makedirs(dest, exist_ok=True)
    saved = []
    for src_path in (BOT_DATA, XRAY_CFG, "/etc/passwd", "/etc/group"):
        try:
            shutil.copy2(src_path, os.path.join(dest, os.path.basename(src_path)))
            saved.append(os.path.basename(src_path))
        except Exception:
            pass
    try:
        shutil.copy2("/etc/shadow", os.path.join(dest, "shadow"))
        os.chmod(os.path.join(dest, "shadow"), 0o600)
        saved.append("shadow")
    except Exception:
        pass
    return dest, saved

def print_links(proto, cred, alias):
    for label, link in xray_links(proto, cred, alias):
        print(label)
        print(link)

def arg(i, prompt, default=""):
    if len(sys.argv) > i and sys.argv[i]:
        return sys.argv[i]
    try:
        v = input(prompt).strip()
    except EOFError:
        try:
            sys.stdout.write(prompt)
            sys.stdout.flush()
            with open("/dev/tty") as tty:
                v = tty.readline().strip()
        except Exception:
            v = ""
    return v or default

def days_arg(i):
    v = arg(i, "Days [30]: ", "30")
    try:
        d = int(v)
    except Exception:
        return None
    return d if d > 0 else None


def main():
    root = "/root/redoox-backups"
    if not os.path.isdir(root):
        print("No backups found")
        return 1
    stamps = sorted(os.listdir(root))
    if not stamps:
        print("No backups found")
        return 1
    stamp = arg(1, "Backup stamp [" + stamps[-1] + "]: ", stamps[-1])
    src = os.path.join(root, stamp)
    if not os.path.isdir(src):
        print("Backup not found:", stamp)
        return 1
    confirm = arg(2, f"Type {stamp} to restore: ")
    if confirm != stamp:
        print("Cancelled, nothing restored")
        return 1
    bot_src = os.path.join(src, "bot_data.json")
    cfg_src = os.path.join(src, "config.json")
    if os.path.exists(cfg_src):
        t = run([XRAY_BIN, "run", "-test", "-config", cfg_src], timeout=30)
        if t.returncode != 0:
            print("Backup Xray config test failed, nothing restored")
            return 1
        shutil.copy2(cfg_src, XRAY_CFG)
    if os.path.exists(bot_src):
        shutil.copy2(bot_src, BOT_DATA)
    r = run(["systemctl", "restart", "xray.service"], timeout=60)
    print("Restored", stamp, "xray restart", "OK" if r.returncode == 0 else "FAIL")
    return 0

sys.exit(main())
PYEOF
