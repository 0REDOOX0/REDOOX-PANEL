#!/usr/bin/env python3
"""ECLIPSE Web Panel v2 — web UI for the Eclipse Tunnel (ORX) installation.

Reads/writes the SAME state as the eclipse-menu terminal panel:
  - SSH accounts : Linux system users + /opt/orxtunnel_bot/bot_data.json
  - Xray accounts: /usr/local/etc/xray/config.json clients + bot_data.json
Extras: per-account traffic (Xray stats API / iptables UID counters for SSH),
SSH login history (collected from sshd/dropbear logs into logins.jsonl).
"""
import base64
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote

BASE_PATH = "/panel-x"
LISTEN = ("127.0.0.1", 3001)
BOT_DATA = "/opt/orxtunnel_bot/bot_data.json"
XRAY_CFG = "/usr/local/etc/xray/config.json"
XRAY_BIN = "/usr/local/bin/xray"
XRAY_ACCESS = "/var/log/xray/access.log"
XRAY_CONN_FILE = "/opt/web-panel/xray_conns.json"
AUTH_FILE = "/opt/web-panel/auth.json"
LOGINS_FILE = "/opt/web-panel/logins.jsonl"
META_FILE = "/opt/web-panel/meta.json"
SERVER_LOCATION = "Spain · Madrid"
SERVER_FLAG = "🇪🇸"
WATERMARK_FILE = "/opt/web-panel/collector.wm"
DEFAULT_DOMAIN = ""
ACCT_CHAIN = "ECLIPSE_ACCT"

SESSIONS = {}
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{2,15}$")
ALIAS_RE = re.compile(r"^[A-Za-z0-9_.-]{1,24}$")
_cache = {}
_cache_lock = threading.Lock()

SERVICES = [
    ("haproxy", "HAProxy", "443 router"),
    ("ssh-ws", "SSH WebSocket", "ws-py3 proxy"),
    ("dropbear_custom", "Dropbear", "port 143"),
    ("ssh", "OpenSSH", "port 22"),
    ("xray", "Xray core", "VLESS/VMess/Trojan/SS"),
    ("openvpn@server-tcp", "OpenVPN TCP", "1194"),
    ("openvpn@server-udp", "OpenVPN UDP", "1194"),
    ("udp-custom", "UDP Custom", "2100"),
    ("badvpn", "BadVPN", "7300"),
    ("proxydt-8081", "ProxyDT", "8081"),
    ("nginx", "Nginx", "gRPC backend"),
]

XRAY_PROTOS = {
    "trojan": (10013, "/trojan-ws", "Trojan"),
    "vless": (10012, "/vless", "VLESS"),
    "vmess": (10002, "/vmess", "VMess"),
    "shadowsocks": (10004, "/ss-ws", "Shadowsocks"),
}


def run(cmd, inp=None, timeout=30):
    return subprocess.run(cmd, input=inp, capture_output=True, text=True, timeout=timeout)


def load_json(path):
    with open(path) as f:
        return json.load(f)


def save_json_atomic(path, data):
    shutil.copy2(path, path + ".panelbak")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def domain():
    try:
        d = load_json(BOT_DATA).get("cloudflare_domain")
        if d:
            return d
    except Exception:
        pass
    try:
        with open("/etc/redoox/domain") as f:
            d = f.read().strip()
            if d:
                return d
    except Exception:
        pass
    return DEFAULT_DOMAIN


def esc(s):
    return html.escape(str(s), quote=True)


def days_to_date(days):
    return (date.today() + timedelta(days=int(days))).isoformat()


def fmt_bytes(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.2f} {u}"
        n /= 1024


def cached(key, ttl, fn):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _cache_lock:
        _cache[key] = (now, val)
    return val


def expiry_badge(exp):
    try:
        d = date.fromisoformat(exp)
    except Exception:
        return f"<span class='pill grey'>{esc(exp)}</span>"
    left = (d - date.today()).days
    if left < 0:
        return f"<span class='pill red'>{esc(exp)} · expired</span>"
    if left <= 7:
        return f"<span class='pill orange'>{esc(exp)} · {left}d left</span>"
    return f"<span class='pill green'>{esc(exp)} · {left}d</span>"


def ssh_accounts():
    bd = load_json(BOT_DATA)
    owners = bd.get("ssh_owners", {})
    times = bd.get("ssh_time_users", {})
    out = []
    for user in sorted(owners):
        st = run(["passwd", "-S", user])
        status = "?"
        if st.returncode == 0:
            parts = st.stdout.split()
            status = "active" if len(parts) > 1 and parts[1] == "P" else (parts[1] if len(parts) > 1 else "?")
        uid = None
        r = run(["id", "-u", user])
        if r.returncode == 0:
            uid = int(r.stdout.strip())
        out.append({"user": user, "expire": times.get(user, "-"),
                    "owner": owners.get(user, ""), "status": status, "uid": uid})
    return out


def ssh_create(user, password, days):
    user = (user or "").lower()
    if not USER_RE.match(user):
        return "Invalid username (3-16 chars, lowercase letters/digits/_/-)."
    if len(password) < 4:
        return "Password too short (min 4)."
    if run(["id", user]).returncode == 0:
        return "User already exists."
    r = run(["useradd", "-s", "/bin/false", user])
    if r.returncode != 0:
        return "useradd failed: " + r.stderr.strip()
    run(["chpasswd"], inp=f"{user}:{password}\n")
    exp = days_to_date(days)
    run(["chage", "-E", exp, user])
    bd = load_json(BOT_DATA)
    bd.setdefault("ssh_owners", {})[user] = "terminal"
    bd.setdefault("ssh_time_users", {})[user] = exp
    bd.setdefault("ssh_banner_titles", {})[user] = "UNLIMITED INTERNET"
    save_json_atomic(BOT_DATA, bd)
    record_created("ssh", user)
    ensure_acct_rules()
    return None


def ssh_delete(user):
    user = (user or "").lower()
    if not USER_RE.match(user):
        return "Invalid username."
    run(["userdel", user])
    bd = load_json(BOT_DATA)
    for k in ("ssh_owners", "ssh_time_users", "ssh_banner_titles"):
        bd.get(k, {}).pop(user, None)
    save_json_atomic(BOT_DATA, bd)
    return None


def ssh_renew(user, days):
    user = (user or "").lower()
    if not USER_RE.match(user):
        return "Invalid username."
    bd = load_json(BOT_DATA)
    cur = bd.get("ssh_time_users", {}).get(user)
    try:
        base = date.fromisoformat(cur) if cur else date.today()
    except Exception:
        base = date.today()
    if base < date.today():
        base = date.today()
    exp = (base + timedelta(days=int(days))).isoformat()
    run(["chage", "-E", exp, user])
    bd.setdefault("ssh_time_users", {})[user] = exp
    save_json_atomic(BOT_DATA, bd)
    return None


MARK_CHAIN = "ECLIPSE_MARK"
IN_CHAIN = "ECLIPSE_IN"


def ensure_acct_rules():
    """Per-UID traffic accounting for SSH tunnel accounts.

    The client-facing SSH socket is accepted by root's listener, so owner
    matching cannot see it. What the account's own processes DO create is
    the outbound leg to the target — count that leg both ways:
    filter OUTPUT counts bytes out on user-created sockets, and a CONNMARK
    set there lets mangle PREROUTING count the replies coming back.
    """
    try:
        uids = [a["uid"] for a in ssh_accounts() if a["uid"]]
        run(["iptables", "-N", ACCT_CHAIN])
        if run(["iptables", "-C", "OUTPUT", "-j", ACCT_CHAIN]).returncode != 0:
            run(["iptables", "-A", "OUTPUT", "-j", ACCT_CHAIN])
        run(["iptables", "-t", "mangle", "-N", MARK_CHAIN])
        if run(["iptables", "-t", "mangle", "-C", "OUTPUT", "-j", MARK_CHAIN]).returncode != 0:
            run(["iptables", "-t", "mangle", "-A", "OUTPUT", "-j", MARK_CHAIN])
        run(["iptables", "-t", "mangle", "-N", IN_CHAIN])
        if run(["iptables", "-t", "mangle", "-C", "PREROUTING", "-j", IN_CHAIN]).returncode != 0:
            run(["iptables", "-t", "mangle", "-A", "PREROUTING", "-j", IN_CHAIN])
        for uid in uids:
            u = str(uid)
            if run(["iptables", "-C", ACCT_CHAIN, "-m", "owner", "--uid-owner", u, "-j", "ACCEPT"]).returncode != 0:
                run(["iptables", "-A", ACCT_CHAIN, "-m", "owner", "--uid-owner", u, "-j", "ACCEPT"])
            if run(["iptables", "-t", "mangle", "-C", MARK_CHAIN, "-m", "owner", "--uid-owner", u,
                    "-j", "CONNMARK", "--set-xmark", u]).returncode != 0:
                run(["iptables", "-t", "mangle", "-A", MARK_CHAIN, "-m", "owner", "--uid-owner", u,
                     "-j", "CONNMARK", "--set-xmark", u])
            if run(["iptables", "-t", "mangle", "-C", IN_CHAIN, "-m", "connmark", "--mark", u, "-j", "ACCEPT"]).returncode != 0:
                run(["iptables", "-t", "mangle", "-A", IN_CHAIN, "-m", "connmark", "--mark", u, "-j", "ACCEPT"])
    except Exception:
        pass


def _ssh_traffic_raw():
    out = {}
    try:
        r = run(["iptables", "-L", ACCT_CHAIN, "-v", "-x", "-n"], timeout=15)
        for line in r.stdout.splitlines():
            m = re.search(r"^\s*\d+\s+(\d+)\s+ACCEPT.*owner UID match (\d+)", line)
            if m:
                out[int(m.group(2))] = out.get(int(m.group(2)), 0) + int(m.group(1))
        r = run(["iptables", "-t", "mangle", "-L", IN_CHAIN, "-v", "-x", "-n"], timeout=15)
        for line in r.stdout.splitlines():
            m = re.search(r"^\s*\d+\s+(\d+)\s+ACCEPT.*connmark match\s+(0x[0-9a-fA-F]+|\d+)", line)
            if m:
                uid = int(m.group(2), 0)
                out[uid] = out.get(uid, 0) + int(m.group(1))
    except Exception:
        pass
    return out


def ssh_traffic():
    return cached("ssh_traffic", 15, _ssh_traffic_raw)


def _active_sessions_raw():
    out = {}
    try:
        r = run(["ps", "-eo", "args"], timeout=15)
        for line in r.stdout.splitlines():
            m = re.match(r"sshd: ([a-z_][a-z0-9_-]*)@", line.strip())
            if m:
                out[m.group(1)] = out.get(m.group(1), 0) + 1
    except Exception:
        pass
    return out


def active_sessions():
    return cached("active_sessions", 15, _active_sessions_raw)


ACCEPT_RES = [
    re.compile(r"Accepted (?:password|publickey) for (\S+) from (\S+)"),
    re.compile(r"[Pp]assword auth succeeded for '?(\S+?)'? from (\S+?)(?::\d+)?\s*$"),
]


def parse_login_line(line):
    for rx in ACCEPT_RES:
        m = rx.search(line)
        if m:
            return m.group(1), m.group(2)
    return None


def load_logins():
    events = []
    try:
        with open(LOGINS_FILE) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        events.append(json.loads(line))
                    except Exception:
                        pass
    except FileNotFoundError:
        pass
    return events


def append_logins(events):
    if not events:
        return
    with open(LOGINS_FILE, "a") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")


def collector_loop():
    """Every 60s: pull Accepted-login events for panel SSH users from the journal.

    Uses a relative --since window (journalctl rejects the ISO 'T' timestamps
    it itself prints in short-iso) with an overlapping window; events are
    deduped against everything already stored, so overlaps never duplicate.
    """
    seen = {(e["ts"], e["user"], e["ip"]) for e in load_logins()}
    while True:
        try:
            users = set(load_json(BOT_DATA).get("ssh_owners", {}))
            r = run(["journalctl", "-u", "ssh", "-u", "dropbear_custom", "--since", "-3 minutes",
                     "--no-pager", "-o", "short-iso", "--grep", "Accepted|auth succeeded"],
                    timeout=60)
            new = []
            for line in r.stdout.splitlines():
                parsed = parse_login_line(line)
                if parsed and parsed[0] in users:
                    ev = {"ts": line[:19], "user": parsed[0], "ip": parsed[1]}
                    key = (ev["ts"], ev["user"], ev["ip"])
                    if key not in seen:
                        seen.add(key)
                        new.append(ev)
            if new:
                append_logins(new)
        except Exception:
            pass
        time.sleep(60)


def backfill_logins():
    """One-time: mine /var/log/auth.log for past logins of current SSH users."""
    marker = LOGINS_FILE + ".backfilled"
    if os.path.exists(marker):
        return
    try:
        users = list(load_json(BOT_DATA).get("ssh_owners", {}))
        events = []
        year = date.today().year
        for user in users:
            r = run(["grep", "-a", "-E", "Accepted password for " + user + " |auth succeeded for '" + user + "'",
                     "/var/log/auth.log"], timeout=120)
            for line in r.stdout.splitlines():
                parsed = parse_login_line(line)
                if not parsed:
                    continue
                m = re.match(r"(\w{3})\s+(\d+) (\d{2}:\d{2}:\d{2})", line)
                if not m:
                    continue
                try:
                    dt = datetime.strptime(f"{year} {m.group(1)} {m.group(2)} {m.group(3)}",
                                           "%Y %b %d %H:%M:%S")
                except Exception:
                    continue
                events.append({"ts": dt.isoformat(), "user": parsed[0], "ip": parsed[1]})
        events.sort(key=lambda e: e["ts"])
        existing = load_logins()
        seen = {(e["ts"], e["user"], e["ip"]) for e in existing}
        append_logins([e for e in events if (e["ts"], e["user"], e["ip"]) not in seen])
        open(marker, "w").write("done")
    except Exception:
        pass


def user_logins(user):
    evs = [e for e in load_logins() if e["user"] == user]
    evs.sort(key=lambda e: e["ts"], reverse=True)
    return evs


def xray_users():
    bd = load_json(BOT_DATA)
    xu = bd.get("xray_users", {})
    out = []
    for cred, meta in xu.items():
        out.append({"cred": cred, "alias": meta.get("alias", ""),
                    "expire": meta.get("expire", "-"),
                    "protocol": meta.get("protocol", ""),
                    "owner": meta.get("owner", "")})
    return sorted(out, key=lambda x: (x["protocol"], x["alias"]))


def _inbound(cfg, port):
    for ib in cfg.get("inbounds", []):
        if ib.get("port") == port:
            return ib
    return None


def _apply_xray(cfg):
    save_json_atomic(XRAY_CFG, cfg)
    t = run([XRAY_BIN, "run", "-test", "-config", XRAY_CFG], timeout=30)
    if t.returncode != 0:
        shutil.copy2(XRAY_CFG + ".panelbak", XRAY_CFG)
        return "Xray config test failed, change rolled back."
    r = run(["systemctl", "restart", "xray.service"], timeout=60)
    if r.returncode != 0:
        return "Xray restart failed: " + r.stderr.strip()
    return None


def xray_create(proto, alias, days):
    if proto not in XRAY_PROTOS:
        return "Unknown protocol."
    if not ALIAS_RE.match(alias):
        return "Invalid alias."
    port, path, _ = XRAY_PROTOS[proto]
    cfg = load_json(XRAY_CFG)
    ib = _inbound(cfg, port)
    if ib is None:
        return "Inbound not found in Eclipse xray config."
    clients = ib.setdefault("settings", {}).setdefault("clients", [])
    if any(c.get("email") == alias for c in clients):
        return "Alias already exists for this protocol."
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
        tr_ib = _inbound(cfg, tr_port)
        if tr_ib is not None:
            tr_clients = tr_ib.setdefault("settings", {}).setdefault("clients", [])
            if not any(c.get("password") == cred or c.get("id") == cred for c in tr_clients):
                tr_clients.append(dict(client))
    err = _apply_xray(cfg)
    if err:
        return err
    bd = load_json(BOT_DATA)
    bd.setdefault("xray_users", {})[cred] = {
        "alias": alias, "expire": days_to_date(days), "owner": "terminal",
        "handle": "", "protocol": proto,
    }
    save_json_atomic(BOT_DATA, bd)
    record_created("xray", cred)
    return None


def xray_delete(cred):
    bd = load_json(BOT_DATA)
    meta = bd.get("xray_users", {}).get(cred)
    if not meta:
        return "User not found."
    proto = meta.get("protocol")
    if proto in XRAY_PROTOS:
        port, _, _ = XRAY_PROTOS[proto]
        cfg = load_json(XRAY_CFG)
        for ib in cfg.get("inbounds", []):
            clients = ib.get("settings", {}).get("clients", [])
            if clients:
                ib["settings"]["clients"] = [
                    c for c in clients if c.get("password") != cred and c.get("id") != cred
                ]
        err = _apply_xray(cfg)
        if err:
            return err
    bd["xray_users"].pop(cred, None)
    save_json_atomic(BOT_DATA, bd)
    return None


TRANSPORTS = {
    "vless": {"ws": (10012, "/vless"), "grpc": (10005, "vless-grpc"), "upgrade": (10021, "/vless-upgrade")},
    "vmess": {"ws": (10002, "/vmess"), "grpc": (10006, "vmess-grpc"), "upgrade": (10022, "/vmess-upgrade")},
    "trojan": {"ws": (10013, "/trojan-ws"), "grpc": (10007, "trojan-grpc"), "upgrade": (10023, "/trojan-upgrade")},
    "shadowsocks": {"ws": (10004, "/ss-ws"), "grpc": (10008, "ss-grpc"), "upgrade": (10024, "/ss-upgrade")},
}
GRPC_NTLS_PORT = 2052

def xray_links_for(proto, cred, alias):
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

def xray_link(u):
    links = xray_links_for(u["protocol"], u["cred"], u["alias"] or "redoox")
    return links[0][1] if links else ""


def _xray_stats_raw():
    out = {}
    try:
        r = run([XRAY_BIN, "api", "statsquery", "--server=127.0.0.1:10085"], timeout=15)
        data = json.loads(r.stdout)
        for s in data.get("stat", []):
            m = re.match(r"user>>>(.+)>>>traffic>>>(uplink|downlink)", s.get("name", ""))
            if m:
                out.setdefault(m.group(1), {"up": 0, "down": 0})[
                    "up" if m.group(2) == "uplink" else "down"] = int(s.get("value", 0))
    except Exception:
        pass
    return out


def xray_stats():
    return cached("xray_stats", 20, _xray_stats_raw)


def _xray_last_seen_raw(alias):
    try:
        r = run(["bash", "-c",
                 f"tail -c 33554432 {XRAY_ACCESS} | grep -a 'email: {alias}' | tail -1"],
                timeout=20)
        line = r.stdout.strip()
        m = re.match(r"(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2})", line)
        if m:
            return m.group(1)
    except Exception:
        pass
    return None


def xray_last_seen(alias):
    return cached("seen:" + alias, 60, lambda: _xray_last_seen_raw(alias))


def xray_since():
    try:
        r = run(["systemctl", "show", "xray.service", "-p", "ActiveEnterTimestamp", "--value"])
        return r.stdout.strip()
    except Exception:
        return ""


_conn_lock = threading.Lock()
_conn_state = {"offset": 0, "counts": {}, "ips": {}}
EMAIL_RE = re.compile(r"email: ([A-Za-z0-9_.\-]+)")
DATE_RE = re.compile(r"^(\d{4})/(\d{2})/(\d{2}) ")
FROM_RE = re.compile(r"from (?:tcp:)?(\d{1,3}(?:\.\d{1,3}){3}):\d+")


def _conn_add(alias, day, n=1):
    c = _conn_state["counts"].setdefault(alias, {"total": 0, "days": {}})
    c["total"] += n
    if day:
        c["days"][day] = c["days"].get(day, 0) + n
        if len(c["days"]) > 35:
            for old in sorted(c["days"])[:-35]:
                del c["days"][old]


def _conn_scan(f, start):
    """Scan access-log lines from byte offset; return new offset."""
    f.seek(start)
    data = f.read()
    if not data:
        return start
    last_nl = data.rfind(b"\n")
    if last_nl < 0:
        return start
    chunk = data[:last_nl + 1]
    for line in chunk.decode("utf-8", "ignore").splitlines():
        m = EMAIL_RE.search(line)
        if not m:
            continue
        d = DATE_RE.match(line)
        day = f"{d.group(1)}-{d.group(2)}-{d.group(3)}" if d else None
        _conn_add(m.group(1), day)
        fm = FROM_RE.search(line)
        if fm and fm.group(1) != "127.0.0.1":
            per = _conn_state.setdefault("ips", {}).setdefault(m.group(1), {})
            per[fm.group(1)] = per.get(fm.group(1), 0) + 1
    return start + last_nl + 1


def _conn_save():
    tmp = XRAY_CONN_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(_conn_state, f)
    os.replace(tmp, XRAY_CONN_FILE)


def xray_conn_loop():
    global _conn_state
    try:
        if os.path.exists(XRAY_CONN_FILE):
            with _conn_lock:
                _conn_state = load_json(XRAY_CONN_FILE)
    except Exception:
        pass
    while True:
        try:
            with _conn_lock:
                size = os.path.getsize(XRAY_ACCESS)
                off = _conn_state.get("offset", 0)
                if size < off:
                    off = 0
                with open(XRAY_ACCESS, "rb") as f:
                    _conn_state["offset"] = _conn_scan(f, off)
                _conn_save()
        except Exception:
            pass
        time.sleep(60)


def xray_conn_stats(alias):
    with _conn_lock:
        c = _conn_state.get("counts", {}).get(alias, {"total": 0, "days": {}})
        today = date.today().isoformat()
        ips = _conn_state.get("ips", {}).get(alias, {})
        return {"total": c.get("total", 0), "today": c.get("days", {}).get(today, 0),
                "ips": sorted(ips.items(), key=lambda kv: -kv[1]), "ip_count": len(ips)}


def xray_conn_totals():
    with _conn_lock:
        today = date.today().isoformat()
        total = sum(c.get("total", 0) for c in _conn_state.get("counts", {}).values())
        today_n = sum(c.get("days", {}).get(today, 0) for c in _conn_state.get("counts", {}).values())
        return total, today_n


def load_meta():
    try:
        return load_json(META_FILE)
    except Exception:
        return {}


def record_created(kind, key):
    try:
        meta = load_meta()
        meta.setdefault(kind, {}).setdefault(key, date.today().isoformat())
        tmp = META_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(meta, f, indent=2)
        os.replace(tmp, META_FILE)
    except Exception:
        pass


def meta_created(kind, key):
    return load_meta().get(kind, {}).get(key)


_hist = {}
_hist_lock = threading.Lock()


def sampler_loop():
    """Every 5s, sample per-user counters so status pages can show live speed."""
    while True:
        try:
            now = time.time()
            snap = {}
            for alias, v in _xray_stats_raw().items():
                snap["xray:" + alias] = (v["up"], v["down"])
            traf = _ssh_traffic_raw()
            for a in ssh_accounts():
                if a["uid"]:
                    snap["ssh:" + a["user"]] = (traf.get(a["uid"], 0), 0)
            with _hist_lock:
                for k, val in snap.items():
                    dq = _hist.setdefault(k, [])
                    dq.append((now, val[0], val[1]))
                    while len(dq) > 72:
                        dq.pop(0)
        except Exception:
            pass
        time.sleep(5)


def speed_of(key):
    """(up B/s, down B/s, sparkline [total B/s ...]) from sampled history."""
    with _hist_lock:
        dq = list(_hist.get(key, []))
    if len(dq) < 2:
        return 0.0, 0.0, []
    spark = []
    for i in range(1, len(dq)):
        dt = dq[i][0] - dq[i - 1][0]
        if dt <= 0:
            continue
        spark.append(((dq[i][1] - dq[i - 1][1]) + (dq[i][2] - dq[i - 1][2])) / dt)
    tail = dq[-4:]
    dt = tail[-1][0] - tail[0][0]
    if dt <= 0:
        return 0.0, 0.0, spark[-30:]
    up = (tail[-1][1] - tail[0][1]) / dt
    down = (tail[-1][2] - tail[0][2]) / dt
    return max(up, 0.0), max(down, 0.0), spark[-30:]


def _remaining(expires_iso):
    try:
        exp = datetime.fromisoformat(expires_iso)
    except Exception:
        return "", 0
    secs = int((exp - datetime.now()).total_seconds())
    if secs <= 0:
        return "expired", 0
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h}h {m}m", secs


def status_data(name):
    """Public, read-only status for one account (xray alias or ssh user)."""
    if not re.match(r"^[A-Za-z0-9_.\-]{1,32}$", name or ""):
        return None
    for u in xray_users():
        if u["alias"] == name:
            st = xray_stats().get(name, {"up": 0, "down": 0})
            conn = xray_conn_stats(name)
            ls = xray_last_seen(name)
            online = False
            if ls:
                try:
                    online = (datetime.now() - datetime.strptime(ls, "%Y/%m/%d %H:%M:%S")).total_seconds() < 180
                except Exception:
                    pass
            up_s, down_s, spark = speed_of("xray:" + name)
            created = meta_created("xray", u["cred"])
            rem_txt, _ = _remaining(u["expire"])
            prog = None
            if created:
                try:
                    c = date.fromisoformat(created)
                    e = date.fromisoformat(u["expire"])
                    total = max((e - c).days, 1)
                    prog = min(max((date.today() - c).days / total * 100, 0), 100)
                except Exception:
                    pass
            return {
                "found": True, "kind": "xray", "name": name,
                "protocol": XRAY_PROTOS.get(u["protocol"], ("", "", u["protocol"]))[2],
                "transport": "WS + gRPC + Upgrade · TLS/NTLS",
                "icon": "⚡", "expired": rem_txt == "expired",
                "online": online, "last_seen": ls,
                "speed_up": round(up_s), "speed_down": round(down_s), "spark": [round(x) for x in spark],
                "usage_up": st["up"], "usage_down": st["down"],
                "connections": conn["total"], "ips": conn["ip_count"],
                "created": created, "expires": u["expire"],
                "remaining": rem_txt, "progress": prog,
                "location": SERVER_LOCATION, "flag": SERVER_FLAG,
                "link": xray_link(u),
                "links": xray_links_for(u["protocol"], u["cred"], u["alias"] or "redoox"),
            }
    for a in ssh_accounts():
        if a["user"] == name:
            evs = user_logins(name)
            traf = ssh_traffic().get(a["uid"], 0) if a["uid"] else 0
            up_s, down_s, spark = speed_of("ssh:" + name)
            active = active_sessions().get(name, 0)
            created = meta_created("ssh", name)
            rem_txt, _ = _remaining(a["expire"])
            prog = None
            if created:
                try:
                    c = date.fromisoformat(created)
                    e = date.fromisoformat(a["expire"])
                    total = max((e - c).days, 1)
                    prog = min(max((date.today() - c).days / total * 100, 0), 100)
                except Exception:
                    pass
            return {
                "found": True, "kind": "ssh", "name": name,
                "protocol": "SSH", "transport": "SSH · WebSocket · UDP Custom",
                "icon": "🔐", "expired": rem_txt == "expired",
                "online": active > 0, "sessions": active,
                "last_seen": (evs[0]["ts"].replace("T", " ") if evs else None),
                "speed_up": round(up_s + down_s), "speed_down": 0, "spark": [round(x) for x in spark],
                "usage_up": traf, "usage_down": 0,
                "connections": len(evs), "ips": len({e["ip"] for e in evs}),
                "created": created, "expires": a["expire"],
                "remaining": rem_txt, "progress": prog,
                "location": SERVER_LOCATION, "flag": SERVER_FLAG,
                "link": "",
            }
    return None


def auth_user_ok(user, password):
    try:
        a = load_json(AUTH_FILE)
    except Exception:
        return False
    if user != a.get("user"):
        return False
    h = hashlib.sha256(password.encode()).hexdigest()
    return secrets.compare_digest(h, a.get("pass_sha256", ""))


CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:'Segoe UI',system-ui,Arial,sans-serif;background:#0a0e1a;color:#d7e0f0}
a{color:#58a6ff;text-decoration:none}
.top{position:fixed;top:0;left:0;right:0;height:56px;background:linear-gradient(90deg,#101736,#1b1140);display:flex;align-items:center;padding:0 20px;z-index:10;border-bottom:1px solid #26305a}
.top .logo{font-size:19px;font-weight:700;color:#fff;letter-spacing:.5px}
.top .dom{margin-left:14px;color:#8fa3c8;font-size:13px}
.top .right{margin-left:auto;font-size:13px;color:#8fa3c8}
.side{position:fixed;left:0;top:56px;bottom:0;width:208px;background:#0d1226;padding:18px 12px;border-right:1px solid #1d2547}
.side a{display:flex;gap:10px;align-items:center;padding:11px 12px;border-radius:10px;color:#b9c6e2;margin-bottom:5px;font-size:14.5px}
.side a:hover{background:#182046;color:#fff}.side a.on{background:linear-gradient(90deg,#243b8f,#3b2a7a);color:#fff}
.main{margin-left:208px;padding:82px 26px 30px;max-width:1150px}
h2.pt{color:#fff;margin:2px 0 18px;font-size:21px}
.card{background:#121830;border:1px solid #232c52;border-radius:14px;padding:18px;margin-bottom:18px;box-shadow:0 4px 18px rgba(0,0,0,.25)}
.card h3{margin:0 0 14px;font-size:15.5px;color:#fff}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid #1e2749;vertical-align:middle}
th{color:#8496bd;font-weight:600;font-size:12.5px;text-transform:uppercase;letter-spacing:.4px}
tr:hover td{background:#151c3a}
input,select{background:#0a0e1e;border:1px solid #2b3763;color:#e6ecf7;border-radius:9px;padding:9px 11px;margin:0 6px 8px 0;font-size:14px}
button{background:#2f6bff;color:#fff;border:0;border-radius:9px;padding:9px 15px;cursor:pointer;font-size:13.5px}
button:hover{background:#1f56d8}.danger{background:#c62f24}.danger:hover{background:#a32419}
.ghost{background:#1c2547}.ghost:hover{background:#27335f}
.small{font-size:12.5px;color:#8496bd}
.pill{display:inline-block;padding:3px 10px;border-radius:20px;font-size:12px;font-weight:600}
.pill.green{background:#0f3d24;color:#3ddc84}.pill.red{background:#471512;color:#ff8a7a}
.pill.orange{background:#47310d;color:#ffb84d}.pill.grey{background:#232c47;color:#9fb0d0}
.pill.blue{background:#12325e;color:#6cb6ff}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:#3ddc84;box-shadow:0 0 7px #3ddc84;margin-right:6px}
.dot.off{background:#3a4568;box-shadow:none}
.flash{background:#0f3520;border:1px solid #1f6b3a;color:#a7f3c7;padding:11px 15px;border-radius:10px;margin-bottom:16px}
.err{background:#3a1713;border:1px solid #7a2b20;color:#ffb4a2;padding:11px 15px;border-radius:10px;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:13px;margin-bottom:18px}
.stat{background:linear-gradient(160deg,#141c3d,#10162c);border:1px solid #26305c;border-radius:14px;padding:15px}
.stat .lbl{color:#8496bd;font-size:12.5px}.stat b{display:block;font-size:21px;color:#fff;margin-top:5px}
.stat .sub2{color:#6d7ea6;font-size:12px;margin-top:3px}
code{background:#0a0e1e;padding:2px 7px;border-radius:6px;font-size:12px;word-break:break-all}
.linkbox{width:100%;background:#0a0e1e;color:#8fd0ff;border:1px solid #26305c;border-radius:8px;padding:8px;font-size:12px}
.login{max-width:370px;margin:110px auto}
.kv{display:grid;grid-template-columns:170px 1fr;gap:8px 14px;font-size:14px}
.kv div:nth-child(odd){color:#8496bd}
@media(max-width:760px){.side{display:none}.main{margin:0;padding:76px 14px 20px}}
/* ---- animations & 3D ---- */
@keyframes fadeUp{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:translateY(0)}}
@keyframes floaty{0%,100%{transform:translateY(0) rotateX(0deg)}50%{transform:translateY(-8px) rotateX(3deg)}}
@keyframes glowPulse{0%,100%{text-shadow:0 0 12px rgba(88,166,255,.45)}50%{text-shadow:0 0 26px rgba(150,90,255,.85)}}
@keyframes bgDrift{0%{background-position:0% 0%,100% 0%,50% 100%}50%{background-position:30% 20%,70% 30%,50% 60%}100%{background-position:0% 0%,100% 0%,50% 100%}}
@keyframes dotPulse{0%,100%{box-shadow:0 0 5px #3ddc84}50%{box-shadow:0 0 13px #3ddc84}}
body{background-image:radial-gradient(600px 300px at 15% -5%,rgba(47,107,255,.16),transparent 60%),radial-gradient(700px 340px at 90% 0%,rgba(123,47,255,.13),transparent 60%),radial-gradient(900px 500px at 50% 115%,rgba(0,200,255,.07),transparent 60%);background-size:120% 120%;animation:bgDrift 26s ease-in-out infinite}
.top .logo{animation:glowPulse 4s ease-in-out infinite}
.grid{perspective:900px}
.stat{transform-style:preserve-3d;transition:transform .25s ease,box-shadow .25s ease;will-change:transform;animation:fadeUp .55s both}
.stat:hover{box-shadow:0 18px 34px rgba(0,0,0,.5),0 0 0 1px #3550a0}
.grid .stat:nth-child(2){animation-delay:.06s}.grid .stat:nth-child(3){animation-delay:.12s}
.grid .stat:nth-child(4){animation-delay:.18s}.grid .stat:nth-child(5){animation-delay:.24s}
.grid .stat:nth-child(6){animation-delay:.3s}
.card{animation:fadeUp .55s both;transition:box-shadow .25s ease}
.card:hover{box-shadow:0 10px 28px rgba(0,0,0,.4)}
h2.pt{animation:fadeUp .45s both}
.side a{transition:all .22s ease}.side a:hover{transform:translateX(5px)}
button{transition:all .18s ease}button:hover{transform:translateY(-1px) scale(1.03)}
button:active{transform:scale(.97)}
tr td{transition:background .2s ease}
.dot:not(.off){animation:dotPulse 2s ease-in-out infinite}
.pill{transition:transform .18s ease}.pill:hover{transform:scale(1.07)}
.login{animation:floaty 7s ease-in-out infinite;transform-style:preserve-3d}
.linkbox{transition:all .2s ease}.linkbox:focus{box-shadow:0 0 0 2px #2f6bff;outline:none}
input,select{transition:border-color .2s ease,box-shadow .2s ease}
input:focus,select:focus{border-color:#2f6bff;box-shadow:0 0 0 2px rgba(47,107,255,.35);outline:none}
"""

JS = """
<script>
// 3D tilt on stat cards
document.querySelectorAll('.stat').forEach(function(el){
  el.addEventListener('mousemove',function(e){
    var r=el.getBoundingClientRect();
    var x=(e.clientX-r.left)/r.width-.5, y=(e.clientY-r.top)/r.height-.5;
    el.style.transform='rotateY('+(x*14)+'deg) rotateX('+(-y*14)+'deg) translateZ(6px)';
  });
  el.addEventListener('mouseleave',function(){el.style.transform='';});
});
// animated counters
document.querySelectorAll('[data-count]').forEach(function(el){
  var target=parseInt(el.getAttribute('data-count'),10)||0, t0=null;
  function step(ts){
    if(!t0)t0=ts;
    var p=Math.min((ts-t0)/900,1), ease=1-Math.pow(1-p,3);
    el.textContent=Math.round(target*ease).toLocaleString('en-US');
    if(p<1)requestAnimationFrame(step);
  }
  requestAnimationFrame(step);
});
</script>
"""


def page(title, body, active=""):
    nav = "".join(
        f'<a class="{"on" if active == k else ""}" href="{BASE_PATH}{href}">{icon} {label}</a>'
        for k, href, icon, label in [
            ("dash", "/", "📊", "Dashboard"),
            ("ssh", "/ssh", "🔐", "SSH Accounts"),
            ("xray", "/xray", "⚡", "Xray Accounts"),
            ("logout", "/logout", "🚪", "Logout"),
        ]
    )
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)} — ECLIPSE Panel</title><style>{CSS}</style></head>
<body>
<div class="top"><span class="logo">🌘 ECLIPSE PANEL</span><span class="dom">{esc(domain())}</span>
<span class="right">linked to your Eclipse script · same ports · same accounts</span></div>
<div class="side">{nav}</div>
<div class="main">{body}</div>{JS}</body></html>"""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def send_html(self, code, body):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def redirect(self, to):
        self.send_response(303)
        self.send_header("Location", BASE_PATH + to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def session(self):
        m = re.search(r"ecsession=([a-f0-9]+)", self.headers.get("Cookie", ""))
        if m and m.group(1) in SESSIONS:
            return SESSIONS[m.group(1)]
        return None

    def form(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n).decode()
        return {k: v[0] for k, v in parse_qs(raw).items()}

    def send_json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if not path.startswith(BASE_PATH):
            return self.send_html(404, "not found")
        path = path[len(BASE_PATH):] or "/"
        q = parse_qs(urlparse(self.path).query)
        if path.startswith("/status/"):
            rest = path[len("/status/"):]
            if rest.endswith(".json"):
                d = status_data(rest[:-5])
                return self.send_json(200 if d else 404, d or {"found": False})
            d = status_data(rest)
            if not d:
                return self.send_html(404, self.status_html(None))
            return self.send_html(200, self.status_html(d))
        sess = self.session()
        if path == "/login":
            return self.send_html(200, self.login_page())
        if path == "/logout":
            m = re.search(r"ecsession=([a-f0-9]+)", self.headers.get("Cookie", ""))
            if m:
                SESSIONS.pop(m.group(1), None)
            self.send_response(303)
            self.send_header("Location", BASE_PATH + "/login")
            self.send_header("Set-Cookie", "ecsession=; Path=/; Max-Age=0")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if not sess:
            return self.redirect("/login")
        if path == "/":
            return self.send_html(200, self.dashboard(sess))
        if path == "/ssh":
            return self.send_html(200, self.ssh_page(sess, q))
        if path == "/ssh/view":
            return self.send_html(200, self.ssh_detail(sess, q.get("u", [""])[0]))
        if path == "/xray":
            return self.send_html(200, self.xray_page(sess, q))
        if path == "/xray/view":
            return self.send_html(200, self.xray_detail(sess, q.get("c", [""])[0]))
        return self.send_html(404, "not found")

    def do_POST(self):
        path = urlparse(self.path).path
        if not path.startswith(BASE_PATH):
            return self.send_html(404, "not found")
        path = path[len(BASE_PATH):] or "/"
        form = self.form()
        if path == "/login":
            if auth_user_ok(form.get("username", ""), form.get("password", "")):
                tok = secrets.token_hex(24)
                SESSIONS[tok] = {"csrf": secrets.token_hex(16), "t": time.time()}
                self.send_response(303)
                self.send_header("Location", BASE_PATH + "/")
                self.send_header("Set-Cookie", f"ecsession={tok}; Path=/; HttpOnly; SameSite=Lax")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            return self.send_html(200, self.login_page("Wrong username or password."))
        sess = self.session()
        if not sess:
            return self.redirect("/login")
        if form.get("csrf") != sess["csrf"]:
            return self.send_html(403, "CSRF check failed")
        try:
            if path == "/ssh/create":
                err = ssh_create(form.get("user", "").strip(), form.get("password", ""), form.get("days", "30"))
                return self.redirect("/ssh?" + ("err=" + quote(err) if err else "ok=SSH+account+created"))
            if path == "/ssh/delete":
                err = ssh_delete(form.get("user", ""))
                return self.redirect("/ssh?" + ("err=" + quote(err) if err else "ok=SSH+account+deleted"))
            if path == "/ssh/renew":
                err = ssh_renew(form.get("user", ""), form.get("days", "30"))
                return self.redirect("/ssh?" + ("err=" + quote(err) if err else "ok=SSH+account+renewed"))
            if path == "/xray/create":
                err = xray_create(form.get("protocol", ""), form.get("alias", "").strip(), form.get("days", "30"))
                return self.redirect("/xray?" + ("err=" + quote(err) if err else "ok=Xray+account+created"))
            if path == "/xray/delete":
                err = xray_delete(form.get("cred", ""))
                return self.redirect("/xray?" + ("err=" + quote(err) if err else "ok=Xray+account+deleted"))
            if path == "/service/restart":
                name = form.get("name", "")
                if name in dict((s[0], s) for s in SERVICES):
                    run(["systemctl", "restart", name + ".service"], timeout=90)
                return self.redirect("/?ok=Service+restarted")
        except Exception as e:
            return self.send_html(500, "error: " + esc(e))
        return self.send_html(404, "not found")

    def status_html(self, d):
        if d is None:
            inner = """<div class="scard"><div class="sicon">🔍</div>
<h1 class="sname">Account not found</h1>
<p class="small" style="text-align:center">This status link is not valid. Check the username and try again.</p></div>"""
            return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Status — ECLIPSE</title><style>{CSS}</style></head><body>
<div class="swrap">{inner}</div></body></html>"""
        init = json.dumps(d)
        badge_cls = "red" if d["expired"] else "green"
        badge_txt = "Expired" if d["expired"] else "Active"
        prog = d["progress"] if d["progress"] is not None else 0
        created_row = (f"<div class='srow'><span>🗓️ Created</span><b>{esc(d['created'])}</b></div>"
                       if d["created"] else "")
        link_block = "".join(
            f"<p class='small'>{esc(lbl)}</p><input class='linkbox' readonly value='{esc(lnk)}' onclick='this.select()'>"
            for lbl, lnk in d.get("links", []))
        inner = f"""
<div class="scard">
  <div class="sicon">{d['icon']}</div>
  <h1 class="sname">{esc(d['name'])}</h1>
  <div class="sbadges">
    <span class="pill blue">{esc(d['protocol'])}</span>
    <span class="pill grey">{esc(d['transport'])}</span>
    <span class="pill {badge_cls}" id="st-badge">{badge_txt}</span>
  </div>
  <div class="srow"><span>📍 Location</span><b>{d['flag']} {esc(d['location'])}</b></div>
  <div class="srow"><span>📶 Live</span><b><span class="dot" id="st-dot"></span><span id="st-live">…</span></b></div>
  <div class="srow"><span>🔌 Connections</span><b id="st-conn">—</b></div>
  <div class="srow"><span>🌐 IPs used</span><b id="st-ips">—</b></div>
  <div class="srow"><span>🚀 Current speed</span><b>↓ <span id="st-dn">0 B/s</span> · ↑ <span id="st-up">0 B/s</span></b></div>
  <canvas id="spark" width="340" height="44"></canvas>
  <div class="srow"><span>📊 Usage</span><b id="st-usage">—</b></div>
  <div class="srow smallrow"><span></span><span class="small" id="st-usage2"></span></div>
  {created_row}
  <div class="srow"><span>⏰ Expires</span><b>{esc(d['expires'])}</b></div>
  <div class="sbar"><div class="sbarfill" id="st-prog" style="width:{prog:.0f}%"></div></div>
  <div class="srow"><span>⌛ Time remaining</span><b id="st-rem">—</b></div>
  {link_block}
  <p class="small" style="text-align:center;margin-top:14px">🌘 ECLIPSE · refreshes automatically every 5 seconds</p>
</div>"""
        return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(d['name'])} — ECLIPSE status</title><style>{CSS}
.swrap{{max-width:430px;margin:0 auto;padding:86px 14px 26px}}
.scard{{background:linear-gradient(165deg,#131a36,#0c1122);border:1px solid #2a3763;border-radius:22px;padding:26px 22px;box-shadow:0 24px 60px rgba(0,0,0,.55);animation:fadeUp .6s both}}
.sicon{{width:76px;height:76px;margin:2px auto 10px;border-radius:20px;display:flex;align-items:center;justify-content:center;font-size:36px;background:linear-gradient(140deg,#2f6bff,#7b2fff);box-shadow:0 10px 30px rgba(80,80,255,.45);animation:floaty 6s ease-in-out infinite}}
.sname{{text-align:center;color:#fff;font-size:26px;margin:4px 0 10px}}
.sbadges{{display:flex;gap:7px;justify-content:center;flex-wrap:wrap;margin-bottom:16px}}
.srow{{display:flex;justify-content:space-between;align-items:center;padding:9px 2px;border-bottom:1px solid #1d2547;font-size:14.5px}}
.srow span{{color:#93a5c9}}.srow b{{color:#eef3ff}}
.smallrow{{border-bottom:1px solid #1d2547;padding-top:0}}
.sbar{{height:9px;background:#0a0e1e;border-radius:6px;margin:12px 0 2px;overflow:hidden}}
.sbarfill{{height:100%;background:linear-gradient(90deg,#2f6bff,#00c2ff);border-radius:6px;transition:width 1s ease}}
#spark{{width:100%;height:44px;display:block;margin:6px 0 2px}}
</style></head><body>
<div class="top"><span class="logo">🌘 ECLIPSE</span><span class="dom">account status</span></div>
<div class="swrap">{inner}</div>
<script>
var NAME = {json.dumps(d['name'])};
var EXPIRES = {json.dumps(d['expires'])};
function fb(n){{n=+n||0;var u=['B','KB','MB','GB','TB'],i=0;while(n>=1024&&i<4){{n/=1024;i++}}return (i?n.toFixed(2):Math.round(n))+' '+u[i]}}
function live(d){{
  var el=document.getElementById('st-live'), dot=document.getElementById('st-dot');
  if(d.expired){{el.textContent='Expired';dot.className='dot off';return}}
  if(d.online){{dot.className='dot';
    el.textContent=(d.speed_down+d.speed_up)>0?'Connected, traffic flowing':'Connected, no traffic right now';}}
  else{{dot.className='dot off';el.textContent='Offline'+(d.last_seen?' · last seen '+d.last_seen:'')}}
}}
function draw(sp){{
  var c=document.getElementById('spark');if(!c||!sp||sp.length<2)return;
  var x=c.getContext('2d'),W=c.width,H=c.height,mx=Math.max.apply(null,sp.concat([1]));
  x.clearRect(0,0,W,H);x.beginPath();
  sp.forEach(function(v,i){{var px=i/(sp.length-1)*W,py=H-4-(v/mx)*(H-10);i?x.lineTo(px,py):x.moveTo(px,py)}});
  x.strokeStyle='#3fa9ff';x.lineWidth=2;x.stroke();
  x.lineTo(W,H);x.lineTo(0,H);x.closePath();x.fillStyle='rgba(63,169,255,.14)';x.fill();
}}
function apply(d){{
  if(!d||!d.found)return;
  live(d);
  document.getElementById('st-conn').textContent=d.connections.toLocaleString('en-US');
  document.getElementById('st-ips').textContent=d.ips;
  document.getElementById('st-dn').textContent=fb(d.speed_down)+'/s';
  document.getElementById('st-up').textContent=fb(d.speed_up)+'/s';
  document.getElementById('st-usage').textContent=fb(d.usage_up+d.usage_down)+' / ∞';
  document.getElementById('st-usage2').textContent='↓ '+fb(d.usage_down)+' · ↑ '+fb(d.usage_up)+' · Unlimited';
  if(d.progress!=null)document.getElementById('st-prog').style.width=d.progress+'%';
  draw(d.spark);
}}
function tick(){{
  var exp=new Date(EXPIRES+'T00:00:00'), s=Math.max(0,Math.floor((exp-new Date())/1000));
  var dd=Math.floor(s/86400),hh=Math.floor(s%86400/3600),mm=Math.floor(s%3600/60),ss=s%60;
  document.getElementById('st-rem').textContent=dd+'d '+hh+'h '+mm+'m '+ss+'s';
}}
apply({init});
tick();setInterval(tick,1000);
setInterval(function(){{fetch('{BASE_PATH}/status/'+encodeURIComponent(NAME)+'.json').then(function(r){{return r.json()}}).then(apply).catch(function(){{}})}},5000);
</script></body></html>"""

    def login_page(self, err=""):
        e = f'<div class="err">{esc(err)}</div>' if err else ""
        return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Login — ECLIPSE Panel</title><style>{CSS}</style></head>
<body><div class="card login"><h3 style="font-size:19px">🌘 ECLIPSE Web Panel</h3>{e}
<form method="post" action="{BASE_PATH}/login">
<input name="username" placeholder="Username" style="width:100%"><br>
<input name="password" type="password" placeholder="Password" style="width:100%"><br>
<button style="width:100%">Login</button></form>
<p class="small">Linked to your Eclipse Tunnel script — same protocols, same ports, same accounts.</p>
</div></body></html>"""

    def flash(self, q):
        if q.get("ok"):
            return f'<div class="flash">✅ {esc(q["ok"][0])}</div>'
        if q.get("err"):
            return f'<div class="err">⚠️ {esc(q["err"][0])}</div>'
        return ""

    def dashboard(self, sess):
        up = run(["uptime", "-p"]).stdout.strip().replace("up ", "")
        load = open("/proc/loadavg").read().split()[:3]
        mem = run(["free", "-h"]).stdout.splitlines()[1].split()
        disk = run(["df", "-h", "/"]).stdout.splitlines()[1].split()
        stats = xray_stats()
        tot_up = sum(v["up"] for v in stats.values())
        tot_down = sum(v["down"] for v in stats.values())
        online = 0
        for u in xray_users():
            ls = xray_last_seen(u["alias"])
            if ls:
                try:
                    dt = datetime.strptime(ls, "%Y/%m/%d %H:%M:%S")
                    if (datetime.now() - dt).total_seconds() < 180:
                        online += 1
                except Exception:
                    pass
        sess_now = sum(active_sessions().values())
        conn_total, conn_today = xray_conn_totals()
        try:
            nssh = len(load_json(BOT_DATA).get("ssh_owners", {}))
            nx = len(load_json(BOT_DATA).get("xray_users", {}))
        except Exception:
            nssh = nx = 0
        rows = ""
        for name, label, note in SERVICES:
            st = run(["systemctl", "is-active", name + ".service"]).stdout.strip()
            pill = "<span class='pill green'>active</span>" if st == "active" else f"<span class='pill red'>{esc(st)}</span>"
            rows += (f"<tr><td><b>{esc(label)}</b><br><span class='small'>{esc(note)}</span></td><td>{pill}</td>"
                     f"<td><form method='post' action='{BASE_PATH}/service/restart'>"
                     f"<input type='hidden' name='csrf' value='{sess['csrf']}'>"
                     f"<input type='hidden' name='name' value='{esc(name)}'>"
                     f"<button class='ghost'>Restart</button></form></td></tr>")
        d = domain()
        body = f"""
<h2 class="pt">📊 Dashboard</h2>
<div class="grid">
<div class="stat"><span class="lbl">🖥️ Uptime</span><b>{esc(up)}</b><div class="sub2">load {' '.join(load)}</div></div>
<div class="stat"><span class="lbl">💾 RAM</span><b>{mem[2]} / {mem[1]}</b><div class="sub2">disk {disk[2]} / {disk[1]} ({disk[4]})</div></div>
<div class="stat"><span class="lbl">🔐 SSH accounts</span><b data-count="{nssh}">{nssh}</b><div class="sub2">{sess_now} session(s) active now</div></div>
<div class="stat"><span class="lbl">⚡ Xray accounts</span><b data-count="{nx}">{nx}</b><div class="sub2">{online} online now</div></div>
<div class="stat"><span class="lbl">📈 Xray traffic</span><b>{fmt_bytes(tot_up + tot_down)}</b><div class="sub2">↑ {fmt_bytes(tot_up)} · ↓ {fmt_bytes(tot_down)} (since Xray start)</div></div>
<div class="stat"><span class="lbl">🔌 Xray connections</span><b data-count="{conn_total}">{conn_total}</b><div class="sub2">{conn_today} today · counted from Xray log</div></div>
</div>
<div class="card"><h3>Services — Eclipse script</h3><table>{rows}</table></div>
<div class="card"><h3>Protocols &amp; ports (unchanged from your script)</h3>
<table>
<tr><th>Protocol</th><th>Access</th><th>Detail</th></tr>
<tr><td>SSH Direct</td><td>{esc(d)} : 22 / 143</td><td>OpenSSH / Dropbear</td></tr>
<tr><td>SSH WebSocket / SSL</td><td>{esc(d)} : 443</td><td>Payload: <code>GET /fightertunnelssh HTTP/1.1[crlf]Host: {esc(d)}[crlf]Upgrade: websocket[crlf]Connection: Upgrade[crlf][crlf]</code></td></tr>
<tr><td>VLESS / VMess / Trojan / SS / SOCKS / HTTP (WS)</td><td>{esc(d)} : 443</td><td>Paths /vless /vmess /trojan-ws /ss-ws /socks-ws /http-ws</td></tr>
<tr><td>VLESS Reality</td><td>{esc(d)} : 8443</td><td>TCP Reality</td></tr>
<tr><td>Hysteria</td><td>{esc(d)} : 10018</td><td>UDP/TLS</td></tr>
<tr><td>UDP Custom</td><td>UDP 2100</td><td>HTTP Custom UDP</td></tr>
<tr><td>OpenVPN</td><td>1194 TCP/UDP</td><td></td></tr>
<tr><td>BadVPN</td><td>UDP 7300</td><td>udpgw</td></tr>
<tr><td>ProxyDT</td><td>{esc(d)} : 8081</td><td></td></tr>
</table></div>"""
        return page("Dashboard", body, "dash")

    def ssh_page(self, sess, q):
        traffic = ssh_traffic()
        active = active_sessions()
        all_logins = load_logins()
        rows = ""
        for a in ssh_accounts():
            evs = [e for e in all_logins if e["user"] == a["user"]]
            last = evs[-1] if evs else None
            last_txt = (f"{esc(last['ts'].replace('T', ' '))}<br><span class='small'>from {esc(last['ip'])}</span>"
                        if last else "<span class='small'>—</span>")
            now = active.get(a["user"], 0)
            dot = "<span class='dot'></span>online" if now else "<span class='dot off'></span>offline"
            traf = fmt_bytes(traffic.get(a["uid"], 0)) if a["uid"] else "—"
            nips = len({e["ip"] for e in evs})
            rows += (f"<tr><td><b>{esc(a['user'])}</b><br><span class='small'>{dot}</span></td>"
                     f"<td>{last_txt}</td><td>{len(evs)}</td><td><b>{nips}</b> <span class='small'>IP(s)</span></td><td>{traf}</td>"
                     f"<td>{expiry_badge(a['expire'])}</td>"
                     f"<td><a href='{BASE_PATH}/ssh/view?u={quote(a['user'])}'><button class='ghost'>👁 View</button></a> "
                     f"<a href='{BASE_PATH}/status/{quote(a['user'])}' target='_blank'><button class='ghost'>📄 Status</button></a> "
                     f"<form method='post' action='{BASE_PATH}/ssh/renew' style='display:inline'>"
                     f"<input type='hidden' name='csrf' value='{sess['csrf']}'>"
                     f"<input type='hidden' name='user' value='{esc(a['user'])}'>"
                     f"<input name='days' value='30' size='3'><button>+days</button></form> "
                     f"<form method='post' action='{BASE_PATH}/ssh/delete' style='display:inline' "
                     f"onsubmit=\"return confirm('Delete {esc(a['user'])}?')\">"
                     f"<input type='hidden' name='csrf' value='{sess['csrf']}'>"
                     f"<input type='hidden' name='user' value='{esc(a['user'])}'>"
                     f"<button class='danger'>Delete</button></form></td></tr>")
        d = domain()
        body = f"""{self.flash(q)}
<h2 class="pt">🔐 SSH Accounts</h2>
<div class="card"><table><tr><th>User</th><th>Last login</th><th>Logins</th><th>IPs</th><th>Traffic</th><th>Expires</th><th>Actions</th></tr>{rows}</table>
<p class="small">Traffic = per-account counter on the server (started today, counts from now on). Logins are recorded from the SSH/Dropbear logs. Connect: host <code>{esc(d)}</code> · ports 22 / 143 direct, 443 WS/SSL · path <code>/fightertunnelssh</code></p></div>
<div class="card"><h3>Create SSH account</h3>
<form method="post" action="{BASE_PATH}/ssh/create">
<input type="hidden" name="csrf" value="{sess['csrf']}">
<input name="user" placeholder="username" required>
<input name="password" placeholder="password" required>
<input name="days" type="number" value="30" min="1" max="3650" style="width:90px"> days
<button>Create</button></form></div>"""
        return page("SSH Accounts", body, "ssh")

    def ssh_detail(self, sess, user):
        user = (user or "").lower()
        if not USER_RE.match(user):
            return page("SSH", "<div class='err'>Invalid user</div>", "ssh")
        accts = {a["user"]: a for a in ssh_accounts()}
        a = accts.get(user)
        if not a:
            return page("SSH", "<div class='err'>Account not found</div>", "ssh")
        evs = user_logins(user)
        traffic = ssh_traffic()
        active = active_sessions().get(user, 0)
        hist = "".join(
            f"<tr><td>{esc(e['ts'].replace('T', ' '))}</td><td>{esc(e['ip'])}</td></tr>"
            for e in evs[:25]) or "<tr><td colspan='2' class='small'>No logins recorded yet</td></tr>"
        ip_stats = {}
        for e in evs:
            s = ip_stats.setdefault(e["ip"], {"n": 0, "last": e["ts"]})
            s["n"] += 1
            if e["ts"] > s["last"]:
                s["last"] = e["ts"]
        ip_rows = "".join(
            f"<tr><td><code>{esc(ip)}</code></td><td>{s['n']}</td><td>{esc(s['last'].replace('T', ' '))}</td></tr>"
            for ip, s in sorted(ip_stats.items(), key=lambda kv: -kv[1]["n"])
        ) or "<tr><td colspan='3' class='small'>No IPs recorded yet</td></tr>"
        d = domain()
        body = f"""
<h2 class="pt">🔐 {esc(user)}</h2>
<div class="grid">
<div class="stat"><span class="lbl">Status</span><b>{'🟢 online now' if active else '⚪ offline'}</b><div class="sub2">{active} active session(s)</div></div>
<div class="stat"><span class="lbl">Traffic</span><b>{fmt_bytes(traffic.get(a['uid'], 0))}</b><div class="sub2">server counter (from today)</div></div>
<div class="stat"><span class="lbl">Total logins</span><b>{len(evs)}</b><div class="sub2">recorded</div></div>
<div class="stat"><span class="lbl">Expires</span><b style="font-size:16px">{esc(a['expire'])}</b><div class="sub2">password status: {esc(a['status'])}</div></div>
</div>
<div class="card"><h3>Account info</h3><div class="kv">
<div>Username</div><div><code>{esc(user)}</code></div>
<div>Host</div><div><code>{esc(d)}</code></div>
<div>Ports</div><div>22 · 143 · 443 (WS/SSL)</div>
<div>WS payload</div><div><code>GET /fightertunnelssh HTTP/1.1[crlf]Host: {esc(d)}[crlf]Upgrade: websocket[crlf]Connection: Upgrade[crlf][crlf]</code></div>
<div>Last login</div><div>{esc(evs[0]['ts'].replace('T', ' ') + ' from ' + evs[0]['ip']) if evs else '—'}</div>
<div>Public status page</div><div><a href="{BASE_PATH}/status/{esc(user)}" target="_blank">https://{esc(domain())}:2087{BASE_PATH}/status/{esc(user)}</a> <span class="small">(share with the customer — no login needed)</span></div>
</div></div>
<div class="card"><h3>🌐 IPs using this account ({len(ip_stats)})</h3>
<table><tr><th>IP</th><th>Logins</th><th>Last seen</th></tr>{ip_rows}</table>
<p class="small">127.0.0.1 = login through the WebSocket proxy (the phone's real IP is hidden by the proxy). Direct logins (ports 22/143) show the real IP.</p></div>
<div class="card"><h3>Login history (latest 25)</h3>
<table><tr><th>Time (UTC)</th><th>From IP</th></tr>{hist}</table>
<p class="small">Logins through WebSocket show 127.0.0.1 — that is the local WS proxy; direct logins show the real IP.</p></div>
<p><a href="{BASE_PATH}/ssh">← back to SSH accounts</a></p>"""
        return page(user, body, "ssh")

    def xray_page(self, sess, q):
        stats = xray_stats()
        rows = ""
        for u in xray_users():
            st = stats.get(u["alias"], {"up": 0, "down": 0})
            ls = xray_last_seen(u["alias"])
            online = False
            if ls:
                try:
                    online = (datetime.now() - datetime.strptime(ls, "%Y/%m/%d %H:%M:%S")).total_seconds() < 180
                except Exception:
                    pass
            dot = "<span class='dot'></span>" if online else "<span class='dot off'></span>"
            seen_txt = (esc(ls) if ls else "—")
            link = xray_link(u)
            conn = xray_conn_stats(u["alias"])
            rows += (f"<tr><td><span class='pill blue'>{esc(XRAY_PROTOS.get(u['protocol'], ('', '', u['protocol']))[2])}</span></td>"
                     f"<td><b>{esc(u['alias'])}</b><br><span class='small'>{dot}{seen_txt}</span></td>"
                     f"<td><b>{conn['total']}</b><br><span class='small'>{conn['today']} today</span></td>"
                     f"<td><b>{conn['ip_count']}</b> <span class='small'>IP(s)</span></td>"
                     f"<td>↑ {fmt_bytes(st['up'])}<br>↓ {fmt_bytes(st['down'])}</td>"
                     f"<td><b>{fmt_bytes(st['up'] + st['down'])}</b></td>"
                     f"<td>{expiry_badge(u['expire'])}</td>"
                     f"<td><input class='linkbox' readonly value='{esc(link)}' onclick='this.select()'></td>"
                     f"<td><a href='{BASE_PATH}/xray/view?c={quote(u['cred'])}'><button class='ghost'>👁</button></a> "
                     f"<a href='{BASE_PATH}/status/{quote(u['alias'])}' target='_blank'><button class='ghost'>📄</button></a> "
                     f"<form method='post' action='{BASE_PATH}/xray/delete' style='display:inline' "
                     f"onsubmit=\"return confirm('Delete this account?')\">"
                     f"<input type='hidden' name='csrf' value='{sess['csrf']}'>"
                     f"<input type='hidden' name='cred' value='{esc(u['cred'])}'>"
                     f"<button class='danger'>Delete</button></form></td></tr>")
        opts = "".join(f'<option value="{k}">{v[2]}</option>' for k, v in XRAY_PROTOS.items())
        body = f"""{self.flash(q)}
<h2 class="pt">⚡ Xray Accounts</h2>
<div class="card"><table><tr><th>Protocol</th><th>Alias · last seen</th><th>Connections</th><th>IPs</th><th>Traffic</th><th>Total</th><th>Expires</th><th>Link (click to select)</th><th></th></tr>{rows}</table>
<p class="small">Xray has no SSH-style logins — each accepted connection is logged per user, and that is what the Connections column counts (from the Xray access log). IPs = distinct addresses that connected with this account since IP tracking was enabled (2026-11-25); if the app connects through Cloudflare, you will see Cloudflare IPs, not the phone's own IP. Traffic is counted by the Xray core per user since it last started ({esc(xray_since())}). Same users as Eclipse (bot_data + xray config), on {esc(domain())}:443 WS + TLS.</p></div>
<div class="card"><h3>Create Xray account</h3>
<form method="post" action="{BASE_PATH}/xray/create">
<input type="hidden" name="csrf" value="{sess['csrf']}">
<select name="protocol">{opts}</select>
<input name="alias" placeholder="alias (e.g. user1)" required>
<input name="days" type="number" value="30" min="1" max="3650" style="width:90px"> days
<button>Create</button></form></div>"""
        return page("Xray Accounts", body, "xray")

    def xray_detail(self, sess, cred):
        users = {u["cred"]: u for u in xray_users()}
        u = users.get(cred)
        if not u:
            return page("Xray", "<div class='err'>Account not found</div>", "xray")
        st = xray_stats().get(u["alias"], {"up": 0, "down": 0})
        ls = xray_last_seen(u["alias"]) or "—"
        link = xray_link(u)
        all_links = "".join(
            f"<p class='small'>{esc(lbl)}</p><input class='linkbox' readonly value='{esc(lnk)}' onclick='this.select()'>"
            for lbl, lnk in xray_links_for(u["protocol"], u["cred"], u["alias"] or "redoox"))
        conn = xray_conn_stats(u["alias"])
        body = f"""
<h2 class="pt">⚡ {esc(u['alias'])} <span class='pill blue'>{esc(XRAY_PROTOS.get(u['protocol'], ('', '', u['protocol']))[2])}</span></h2>
<div class="grid">
<div class="stat"><span class="lbl">↑ Upload</span><b>{fmt_bytes(st['up'])}</b></div>
<div class="stat"><span class="lbl">↓ Download</span><b>{fmt_bytes(st['down'])}</b></div>
<div class="stat"><span class="lbl">Total traffic</span><b>{fmt_bytes(st['up'] + st['down'])}</b><div class="sub2">since Xray start</div></div>
<div class="stat"><span class="lbl">🔌 Connections (logins)</span><b data-count="{conn['total']}">{conn['total']}</b><div class="sub2">{conn['today']} today · from Xray log</div></div>
<div class="stat"><span class="lbl">Last seen</span><b style="font-size:15px">{esc(ls)}</b><div class="sub2">last connection in Xray log</div></div>
<div class="stat"><span class="lbl">Expires</span><b style="font-size:16px">{esc(u['expire'])}</b></div>
</div>
<div class="card"><h3>🌐 IPs using this account ({conn['ip_count']})</h3>
<table><tr><th>IP</th><th>Connections</th></tr>{''.join(f"<tr><td><code>{esc(ip)}</code></td><td>{n}</td></tr>" for ip, n in conn['ips'][:20]) or "<tr><td colspan='2' class='small'>No IPs recorded yet — tracking started 2026-11-25</td></tr>"}</table>
<p class="small">Counted from the Xray access log since IP tracking was enabled. If the app connects through Cloudflare, these are Cloudflare entry IPs, not the phone's own IP.</p></div>
<div class="card"><h3>Connection links</h3>
{all_links}
<div class="kv" style="margin-top:14px">
<div>Credential</div><div><code>{esc(u['cred'])}</code></div>
<div>Server</div><div><code>{esc(domain())}:443</code> · WS · TLS · path <code>{esc(XRAY_PROTOS.get(u['protocol'], ('', '', ''))[1])}</code></div>
<div>Public status page</div><div><a href="{BASE_PATH}/status/{esc(u['alias'])}" target="_blank">https://{esc(domain())}:2087{BASE_PATH}/status/{esc(u['alias'])}</a> <span class="small">(share with the customer — no login needed)</span></div>
</div></div>
<p><a href="{BASE_PATH}/xray">← back to Xray accounts</a></p>"""
        return page(u["alias"], body, "xray")


if __name__ == "__main__":
    ensure_acct_rules()
    threading.Thread(target=collector_loop, daemon=True).start()
    threading.Thread(target=backfill_logins, daemon=True).start()
    threading.Thread(target=xray_conn_loop, daemon=True).start()
    threading.Thread(target=sampler_loop, daemon=True).start()
    ThreadingHTTPServer(LISTEN, Handler).serve_forever()
