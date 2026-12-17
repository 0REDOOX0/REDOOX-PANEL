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
    ("psiphon", "PSIPHON"),
]

XRAY_PROTOS = {
    "vless": (10012, "/vless", "VLESS"),
    "vmess": (10002, "/vmess", "VMESS"),
    "trojan": (10013, "/trojan-ws", "TROJAN"),
    "shadowsocks": (10004, "/ss-ws", "SHADOWSOCKS"),
}

USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{2,15}$")
ALIAS_RE = re.compile(r"^[A-Za-z0-9_.-]{1,24}$")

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

def gradient_text(text, start=(255, 170, 220), end=(150, 110, 255)):
    if len(text) <= 1:
        return fg(*start) + text + RESET
    out = []
    for i, ch in enumerate(text):
        t = i / (len(text) - 1)
        r = int(start[0] + (end[0] - start[0]) * t)
        g = int(start[1] + (end[1] - start[1]) * t)
        b = int(start[2] + (end[2] - start[2]) * t)
        out.append(fg(r, g, b) + ch)
    return "".join(out) + RESET

GLYPHS = {
    "R": ["██████ ", "██   ██", "██████ ", "██  ██ ", "██   ██"],
    "E": ["███████", "██     ", "█████  ", "██     ", "███████"],
    "D": ["██████ ", "██   ██", "██   ██", "██   ██", "██████ "],
    "O": [" █████ ", "██   ██", "██   ██", "██   ██", " █████ "],
    "X": ["██   ██", " ██ ██ ", "  ███  ", " ██ ██ ", "██   ██"],
}

def logo():
    word = "REDOOX"
    rows = []
    for i in range(5):
        rows.append(" ".join(GLYPHS[ch][i] for ch in word))
    lines = []
    for row in rows:
        lines.append(" " + gradient_text(row))
    lines.append(" " + fg(70, 60, 110) + "░" * (len(rows[0])) + RESET)
    return lines

def chip(text, color_bg):
    return color_bg + DARK + BOLD + f" {text} " + RESET

def section(title, color, color_bg, count=None):
    left = chip(title, color_bg)
    plain_len = len(title) + 2
    tail = ""
    if count is not None:
        tail = chip(str(count), bg(51, 65, 85))
        plain_len += len(str(count)) + 3
    line = color + "─" * max(4, WIDTH - plain_len - 1) + RESET
    return f"{left} {line}{(' ' + tail) if tail else ''}"

def bar(pct, width=18):
    pct = max(0, min(100, float(pct or 0)))
    filled = int(round(width * pct / 100))
    if pct < 60:
        color = GREEN
    elif pct < 85:
        color = YELLOW
    else:
        color = RED
    return color + "█" * filled + fg(51, 65, 85) + "░" * (width - filled) + RESET

def cpu_pct():
    try:
        def snap():
            vals = [int(x) for x in open("/proc/stat").readline().split()[1:]]
            return sum(vals), vals[3] + vals[4]
        t1, i1 = snap()
        time.sleep(0.25)
        t2, i2 = snap()
        if t2 == t1:
            return 0
        return round(100 * (1 - (i2 - i1) / (t2 - t1)))
    except Exception:
        return 0

def mem_info():
    try:
        info = {}
        for line in open("/proc/meminfo"):
            parts = line.split()
            if len(parts) >= 2:
                info[parts[0].rstrip(":")] = int(parts[1]) * 1024
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", 0)
        used = total - avail
        return used, total, (100 * used / total if total else 0)
    except Exception:
        return 0, 0, 0

def disk_info():
    try:
        st = os.statvfs("/")
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = total - free
        return used, total, (100 * used / total if total else 0)
    except Exception:
        return 0, 0, 0

def uptime_text():
    try:
        secs = int(float(open("/proc/uptime").read().split()[0]))
        d, secs = divmod(secs, 86400)
        h, secs = divmod(secs, 3600)
        m = secs // 60
        return f"{d}d {h}h {m}m"
    except Exception:
        return "-"

def os_text():
    try:
        for line in open("/etc/os-release"):
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    return "Ubuntu"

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

def server_traffic():
    out = {"iface": "-", "source": "since boot", "today": None, "month": None, "total": None}
    r = run(["vnstat", "--json"], timeout=15)
    try:
        data = json.loads(r.stdout)
        ifaces = data.get("interfaces", [])
        if ifaces:
            iface = ifaces[0]
            out["iface"] = iface.get("name", "-")
            out["source"] = "vnstat"
            tr = iface.get("traffic", {}) or {}
            total = tr.get("total", {}) or {}
            if total:
                out["total"] = {"rx": int(total.get("rx", 0)), "tx": int(total.get("tx", 0))}
            days = tr.get("day", []) or []
            if days:
                last = days[-1]
                out["today"] = {"rx": int(last.get("rx", 0)), "tx": int(last.get("tx", 0))}
            months = tr.get("month", []) or []
            if months:
                last = months[-1]
                out["month"] = {"rx": int(last.get("rx", 0)), "tx": int(last.get("tx", 0))}
            return out
    except Exception:
        pass
    try:
        route = run(["ip", "route", "show", "default"], timeout=10).stdout
        m = re.search(r"dev (\S+)", route)
        want = m.group(1) if m else None
        best = None
        for line in open("/proc/net/dev").read().splitlines()[2:]:
            name, rest = line.split(":", 1)
            name = name.strip()
            f = rest.split()
            rx, tx = int(f[0]), int(f[8])
            if want and name == want:
                best = (name, rx, tx)
                break
            if name != "lo" and (best is None or rx + tx > best[1] + best[2]):
                best = (name, rx, tx)
        if best:
            out["iface"] = best[0]
            out["total"] = {"rx": best[1], "tx": best[2]}
    except Exception:
        pass
    return out

def xray_stats():
    out = {}
    r = run([XRAY_BIN, "api", "statsquery", "--server=127.0.0.1:10085"], timeout=15)
    try:
        data = json.loads(r.stdout)
        for s in data.get("stat", []):
            m = re.match(r"user>>>(.+)>>>traffic>>>(uplink|downlink)", s.get("name", ""))
            if m:
                out.setdefault(m.group(1), {"up": 0, "down": 0})[
                    "up" if m.group(2) == "uplink" else "down"
                ] = int(s.get("value", 0) or 0)
    except Exception:
        pass
    return out

def option(num, label, color_bg):
    return f"{chip(num, color_bg)} {WHITE}{label:<24}{RESET}"

def dashboard():
    ssh = ssh_accounts()
    xray = xray_accounts()
    details = ssh_session_details()
    summary = ssh_active_summary(details)
    try:
        usage_state = update_ssh_usage(details)
    except Exception:
        usage_state = load_ssh_usage()
    usage_totals = ssh_usage_totals(usage_state)
    stats = xray_stats()
    total_traffic = sum(v["up"] + v["down"] for v in stats.values())
    expired = sum(1 for a in ssh if is_expired(a["expire"])) + sum(1 for a in xray if is_expired(a["expire"]))
    proto_counts = {k: 0 for k in XRAY_PROTOS}
    for a in xray:
        if a["protocol"] in proto_counts:
            proto_counts[a["protocol"]] += 1
    cpu = cpu_pct()
    mem_used, mem_total, mem_pct = mem_info()
    disk_used, disk_total, disk_pct = disk_info()
    svc = [(name, label, service_active(name)) for name, label in SERVICES]
    all_ok = all(ok for _, _, ok in svc)
    lines = []
    lines.extend(logo())
    lines.append(
        f"{PINK}{BOLD}PREMIUM VPS PANEL{RESET} {GREY}|{RESET} {PURPLE}{BOLD}VIP EDITION{RESET}"
        f"   {chip('● ACTIVE' if all_ok else '● CHECK SERVICES', bg(22, 163, 74) if all_ok else bg(220, 38, 38))}"
    )
    lines.append(f"{YELLOW}●{RESET} {WHITE}{LOCATION}{RESET} {GREY}·  REDOOX Tunnel  ·{RESET} {CYAN}{SERVER_IP}{RESET}")
    lines.append("")
    lines.append(section("SERVER", CYAN, bg(34, 211, 238)))
    lines.append(f"{GREY}DOMAIN{RESET}  {WHITE}{domain()}{RESET}")
    lines.append(f"{GREY}OS{RESET}      {WHITE}{os_text()}{RESET}   {GREY}UPTIME{RESET} {WHITE}{uptime_text()}{RESET}")
    lines.append(f"{GREY}CPU{RESET}     {bar(cpu)} {WHITE}{cpu}%{RESET}")
    lines.append(f"{GREY}RAM{RESET}     {bar(mem_pct)} {WHITE}{mem_pct:.0f}%{RESET} {GREY}{fmt_bytes(mem_used)} / {fmt_bytes(mem_total)}{RESET}")
    lines.append(f"{GREY}DISK{RESET}    {bar(disk_pct)} {WHITE}{disk_pct:.0f}%{RESET} {GREY}{fmt_bytes(disk_used)} / {fmt_bytes(disk_total)}{RESET}")
    lines.append("")
    lines.append(section("SERVICES", GREEN, bg(74, 222, 128)))
    svc_text = []
    for _, label, ok in svc:
        dot = GREEN + "●" + RESET if ok else RED + "●" + RESET
        svc_text.append(f"{WHITE}{label}{RESET} {dot}")
    lines.append("  ".join(svc_text[:6]))
    lines.append("  ".join(svc_text[6:]))
    lines.append(f"{GREY}HOST{RESET} {GREEN}[POINTED]{RESET}   {GREY}PANEL{RESET} {CYAN}https://{domain()}:2087/panel-x/{RESET}")
    lines.append("")
    lines.append(section("USERS", PURPLE, bg(192, 132, 252)))
    lines.append(
        f"{PURPLE}{BOLD}SSH {len(ssh)}{RESET}   {CYAN}VLESS {proto_counts['vless']}{RESET}   "
        f"{TEAL}VMESS {proto_counts['vmess']}{RESET}   {PINK}TROJAN {proto_counts['trojan']}{RESET}   "
        f"{YELLOW}SS {proto_counts['shadowsocks']}{RESET}"
    )
    lines.append(
        f"{ORANGE}{BOLD}TOTAL {len(ssh) + len(xray)}{RESET}  {GREEN}SSH ONLINE {summary['users']} USERS · {summary['sessions']} SESSIONS{RESET}  "
        f"{RED}EXPIRED {expired}{RESET}"
    )
    lines.append(
        f"{GREY}SSH TRAFFIC{RESET} {WHITE}{fmt_bytes(usage_totals['total'])}{RESET} {GREY}(now {fmt_bytes(summary['total'])}){RESET}  "
        f"{GREY}XRAY TRAFFIC{RESET} {WHITE}{fmt_bytes(total_traffic)}{RESET}"
    )
    lines.append("")
    lines.append(section("PROTOCOLS · CREATE", CYAN, bg(34, 211, 238), 6))
    lines.append(f"{option('01', 'SSH VIP', bg(34, 211, 238))} {option('04', 'TROJAN', bg(34, 211, 238))}")
    lines.append(f"{option('02', 'VLESS', bg(34, 211, 238))} {option('05', 'SHADOWSOCKS', bg(34, 211, 238))}")
    lines.append(f"{option('03', 'VMESS', bg(34, 211, 238))} {option('21', 'TRIAL 1 DAY', bg(250, 204, 21))}")
    lines.append("")
    lines.append(section("ACCOUNTS", PURPLE, bg(192, 132, 252), 8))
    lines.append(f"{option('06', 'LIST ACCOUNTS', bg(192, 132, 252))} {option('09', 'RENEW / EDIT', bg(192, 132, 252))}")
    lines.append(f"{option('07', 'ACCOUNT INFO / LINK', bg(192, 132, 252))} {option('10', 'DELETE ACCOUNT', bg(192, 132, 252))}")
    lines.append(f"{option('08', 'ONLINE USERS', bg(192, 132, 252))} {option('22', 'SSH TRAFFIC', bg(192, 132, 252))}")
    lines.append(f"{option('11', 'XRAY TRAFFIC', bg(192, 132, 252))} {option('23', 'SERVER TRAFFIC', bg(192, 132, 252))}")
    lines.append("")
    lines.append(section("SERVER TOOLS", ORANGE, bg(251, 146, 60), 6))
    lines.append(f"{option('12', 'STATUS / SERVICES', bg(251, 146, 60))} {option('15', 'LIVE ERROR TEST', bg(251, 146, 60))}")
    lines.append(f"{option('13', 'CLEAN RAM CACHE', bg(251, 146, 60))} {option('16', 'PACKET TEST', bg(251, 146, 60))}")
    lines.append(f"{option('14', 'SERVER INFO', bg(251, 146, 60))} {option('17', 'BACKUP ACCOUNTS', bg(251, 146, 60))}")
    lines.append(f"{option('24', 'PSIPHON', bg(251, 146, 60))}")
    lines.append("")
    lines.append(section("SETTINGS", CYAN, bg(96, 165, 250), 4))
    lines.append(f"{option('18', 'DOMAIN / SSL', bg(96, 165, 250))} {option('20', 'PANEL / ABOUT', bg(96, 165, 250))}")
    lines.append(f"{option('19', 'SSH BANNER / PORTS', bg(96, 165, 250))} {option('00', 'EXIT', bg(74, 222, 128))}")
    lines.append("")
    lines.append(f"{GREY}Telegram{RESET} {CYAN}https://t.me/xrida010001{RESET}")
    return "\n".join(lines)

def clear():
    sys.stdout.write("\033[2J\033[H")

def pause():
    try:
        input(f"\n{chip('ENTER', bg(74, 222, 128))} {GREY}back to REDOOX panel...{RESET}")
    except (EOFError, KeyboardInterrupt):
        pass

def ask(prompt, default=""):
    suffix = f" {GREY}[{default}]{RESET}" if default else ""
    try:
        val = input(f"{chip('>', bg(34, 211, 238))} {WHITE}{prompt}{RESET}{suffix} {CYAN}:{RESET} ").strip()
    except (EOFError, KeyboardInterrupt):
        return ""
    return val or default

def pill(text, color_bg):
    return chip(text, color_bg)

def field(label, value, color=WHITE):
    return f"  {GREY}{label:<14}{RESET} {color}{value}{RESET}"

def card(title_text, color, color_bg):
    print(section(title_text, color, color_bg))

def page(title_text, subtitle=""):
    clear()
    print(" " + gradient_text("██████  ███████ ██████   █████   █████  ██   ██"))
    print(f"{PINK}{BOLD}REDOOX{RESET} {GREY}· PREMIUM VPS PANEL · VIP EDITION{RESET}   {chip('● ACTIVE', bg(22, 163, 74))}")
    print()
    print(section(title_text, CYAN, bg(34, 211, 238)))
    if subtitle:
        print(f"{GREY}{subtitle}{RESET}")
    print()

def table_head(cols):
    print("  " + "".join(f"{CYAN}{BOLD}{name:<{width}}{RESET}" for name, width in cols))
    print(f"  {fg(51, 65, 85)}{'─' * (WIDTH - 4)}{RESET}")

def wrap_text(text, width=72):
    return [text[i:i + width] for i in range(0, len(text), width)] or [""]

def ask_days(default=30):
    val = ask("Days", str(default))
    try:
        days = int(val)
    except Exception:
        return None
    return days if 1 <= days <= 3650 else None

def title(text, subtitle=""):
    page(text, subtitle)

def ok(text):
    print(f"\n{chip('✓ SUCCESS', bg(74, 222, 128))} {GREEN}{BOLD}{text}{RESET}")

def err(text):
    print(f"\n{chip('✗ ERROR', bg(248, 113, 113))} {RED}{BOLD}{text}{RESET}")

def ssh_create(user, password, days):
    user = (user or "").lower()
    if not USER_RE.match(user):
        return "Invalid username: 3-16 chars, letters/digits/_/-"
    if len(password) < 8:
        return "Password too short, min 8"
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

def create_ssh(days_default=30):
    title("01 · CREATE SSH VIP", "New SSH account on the same REDOOX state — existing accounts are not touched.")
    card("SERVER", CYAN, bg(34, 211, 238))
    print(field("DOMAIN", domain(), CYAN))
    print(field("IP", SERVER_IP))
    print(field("PORTS", "SSH 22 · Dropbear 143 · SSL 443 · WS 80/8080"))
    print()
    card("NEW ACCOUNT", PURPLE, bg(192, 132, 252))
    user = ask("Username")
    password = ask("Password", secrets.token_hex(4))
    days = ask_days(days_default)
    if days is None:
        err("Invalid days")
        return pause()
    e = ssh_create(user, password, days)
    if e:
        err(e)
    else:
        ok("SSH account created")
        print()
        card("ACCOUNT DETAILS", GREEN, bg(74, 222, 128))
        print(field("HOST", domain(), CYAN))
        print(field("IP", SERVER_IP))
        print(field("USERNAME", user, YELLOW))
        print(field("PASSWORD", password, YELLOW))
        print(field("EXPIRE", days_to_date(days), GREEN))
        print(field("SSH / SSL", "22 / 143 · 443"))
        print(field("WEBSOCKET", "80 / 8080"))
    pause()

TRANSPORTS = {
    "vless": {"ws": (10012, "/vless"), "grpc": (10005, "vless-grpc"), "upgrade": (10021, "/vless-upgrade")},
    "vmess": {"ws": (10002, "/vmess"), "grpc": (10006, "vmess-grpc"), "upgrade": (10022, "/vmess-upgrade")},
    "trojan": {"ws": (10013, "/trojan-ws"), "grpc": (10007, "trojan-grpc"), "upgrade": (10023, "/trojan-upgrade")},
    "shadowsocks": {"ws": (10004, "/ss-ws"), "grpc": (10008, "ss-grpc"), "upgrade": (10024, "/ss-upgrade")},
}
GRPC_NTLS_PORT = 2052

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

def apply_xray(cfg):
    save_json_atomic(XRAY_CFG, cfg)
    t = run([XRAY_BIN, "run", "-test", "-config", XRAY_CFG], timeout=30)
    if t.returncode != 0:
        backups = sorted([p for p in os.listdir(os.path.dirname(XRAY_CFG)) if p.startswith("config.json.redooxbak-")])
        if backups:
            shutil.copy2(os.path.join(os.path.dirname(XRAY_CFG), backups[-1]), XRAY_CFG)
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

def create_xray(proto, days_default=30):
    label = XRAY_PROTOS[proto][2]
    port, path, _ = XRAY_PROTOS[proto]
    title(f"CREATE {label}", "New Xray account on the same REDOOX state — existing accounts are not touched.")
    card("SERVER", CYAN, bg(34, 211, 238))
    print(field("DOMAIN", domain(), CYAN))
    print(field("PROTOCOL", f"{label} · WS + gRPC + Upgrade · TLS/NTLS"))
    print(field("PATH", path))
    print(field("INBOUND", f"127.0.0.1:{port}"))
    print()
    card("NEW ACCOUNT", PURPLE, bg(192, 132, 252))
    alias = ask("Alias / username")
    days = ask_days(days_default)
    if days is None:
        err("Invalid days")
        return pause()
    e, cred = xray_create(proto, alias, days)
    if e:
        err(e)
    else:
        ok(f"{label} account created")
        print()
        card("ACCOUNT DETAILS", GREEN, bg(74, 222, 128))
        print(field("ALIAS", alias, YELLOW))
        print(field("PROTOCOL", label, CYAN))
        print(field("EXPIRE", days_to_date(days), GREEN))
        print()
        card("CONFIG LINKS", PINK, bg(244, 114, 182))
        for link_label, link in xray_links(proto, cred, alias):
            print(f"  {YELLOW}{link_label}{RESET}")
            print(f"{CYAN}{link}{RESET}")
    pause()

def trial():
    title("21 · TRIAL 1 DAY", "Choose the trial protocol — account expires after 1 day.")
    card("PROTOCOLS", YELLOW, bg(250, 204, 21))
    print(f"{option('1', 'SSH VIP', bg(34, 211, 238))} {option('3', 'VMESS', bg(34, 211, 238))}")
    print(f"{option('2', 'VLESS', bg(34, 211, 238))} {option('4', 'TROJAN', bg(34, 211, 238))}")
    print()
    choice = ask("Select")
    if choice == "1":
        create_ssh(1)
    elif choice in ("2", "3", "4"):
        create_xray({"2": "vless", "3": "vmess", "4": "trojan"}[choice], 1)
    else:
        pause()

def expiry_text(exp):
    left = days_left(exp)
    if left is None:
        return str(exp)
    if left < 0:
        return f"{RED}{exp} expired{RESET}"
    if left <= 7:
        return f"{YELLOW}{exp} ({left}d left){RESET}"
    return f"{GREEN}{exp} ({left}d){RESET}"

def left_pill(exp):
    left = days_left(exp)
    if left is None:
        return pill("?", bg(100, 116, 139))
    if left < 0:
        return pill("EXPIRED", bg(248, 113, 113))
    if left <= 7:
        return pill(f"{left}D LEFT", bg(250, 204, 21))
    return pill(f"{left}D", bg(74, 222, 128))

def list_accounts():
    ssh = ssh_accounts()
    xray = xray_accounts()
    details = ssh_session_details()
    summary = ssh_active_summary(details)
    try:
        usage_state = update_ssh_usage(details)
    except Exception:
        usage_state = load_ssh_usage()
    usage_users = usage_state.get("users", {}) or {}
    title("06 · LIST ACCOUNTS", f"Total {len(ssh) + len(xray)} accounts · SSH {len(ssh)} · Xray {len(xray)} · SSH online now {summary['users']} users")
    card("SSH ACCOUNTS", PURPLE, bg(192, 132, 252))
    table_head([("USERNAME", 18), ("EXPIRE", 12), ("USAGE", 13), ("LEFT", 14), ("STATE", 14)])
    for a in ssh:
        u = usage_users.get(a["user"], {}) or {}
        used = int(u.get("up", 0)) + int(u.get("down", 0))
        live = summary["per_user"].get(a["user"], {}).get("sessions", 0)
        state = pill(f"ONLINE {live}", bg(74, 222, 128)) if live else f"{GREY}{a['status']}{RESET}"
        print(f"  {WHITE}{a['user']:<18}{RESET}{GREY}{str(a['expire']):<12}{RESET}{CYAN}{fmt_bytes(used):<13}{RESET}{left_pill(a['expire']):<23} {state}")
    if not ssh:
        print(f"  {GREY}No SSH accounts{RESET}")
    print(f"  {GREY}SSH usage counted since {str(usage_state.get('started', '-'))[:16]} · online = active users now, not IPs{RESET}")
    print()
    card("XRAY ACCOUNTS", CYAN, bg(34, 211, 238))
    table_head([("ALIAS", 20), ("PROTOCOL", 16), ("EXPIRE", 16), ("LEFT", 14)])
    for a in xray:
        print(f"  {WHITE}{a['alias']:<20}{RESET}{CYAN}{a['protocol'].upper():<16}{RESET}{GREY}{str(a['expire']):<16}{RESET}{left_pill(a['expire'])}")
    if not xray:
        print(f"  {GREY}No Xray accounts{RESET}")
    pause()

def account_info():
    title("07 · ACCOUNT INFO / LINK", "Type an SSH username or an Xray alias.")
    card("SEARCH", PURPLE, bg(192, 132, 252))
    name = ask("Username or alias")
    found = False
    for a in ssh_accounts():
        if a["user"].lower() == name.lower():
            found = True
            details = ssh_session_details()
            summary = ssh_active_summary(details)
            try:
                usage_state = update_ssh_usage(details)
            except Exception:
                usage_state = load_ssh_usage()
            live = summary["per_user"].get(a["user"], {})
            u = (usage_state.get("users", {}) or {}).get(a["user"], {}) or {}
            print()
            card("SSH ACCOUNT", PURPLE, bg(192, 132, 252))
            print(field("TYPE", "SSH VIP", CYAN))
            print(field("HOST", domain(), CYAN))
            print(field("IP", SERVER_IP))
            print(field("USERNAME", a["user"], YELLOW))
            print(field("EXPIRE", expiry_text(a["expire"])))
            print(field("STATUS", a["status"]))
            print(field("PORTS", "SSH 22 · Dropbear 143 · SSL 443 · WS 80/8080"))
            print(field("ONLINE NOW", f"YES · {live.get('sessions', 0)} sessions" if live else "NO", GREEN if live else GREY))
            if live:
                print(field("NOW TRAFFIC", f"↑ {fmt_bytes(live['up'])} · ↓ {fmt_bytes(live['down'])} · {fmt_bytes(live['total'])}", CYAN))
                print(field("CONNECTED", fmt_duration(live.get("max_etimes"))))
            print(field("TOTAL USED", f"↑ {fmt_bytes(u.get('up', 0))} · ↓ {fmt_bytes(u.get('down', 0))} · {fmt_bytes(int(u.get('up', 0)) + int(u.get('down', 0)))}", CYAN))
            print(field("COUNTED SINCE", str(usage_state.get("started", "-"))[:16]))
            print(field("LAST SEEN", str(u.get("last_seen", "-"))[:16]))
    for a in xray_accounts():
        if a["alias"].lower() == name.lower():
            found = True
            print()
            card("XRAY ACCOUNT", CYAN, bg(34, 211, 238))
            print(field("TYPE", a["protocol"].upper(), CYAN))
            print(field("HOST", domain(), CYAN))
            print(field("ALIAS", a["alias"], YELLOW))
            print(field("EXPIRE", expiry_text(a["expire"])))
            print()
            card("CONFIG LINKS", PINK, bg(244, 114, 182))
            for link_label, link in xray_links(a["protocol"], a["cred"], a["alias"]):
                print(f"  {YELLOW}{link_label}{RESET}")
                print(f"{CYAN}{link}{RESET}")
    if not found:
        err("Account not found")
    pause()

def online_users():
    details = ssh_session_details()
    summary = ssh_active_summary(details)
    try:
        usage_state = update_ssh_usage(details)
    except Exception:
        usage_state = load_ssh_usage()
    totals = ssh_usage_totals(usage_state)
    stats = xray_stats()
    title("08 · ONLINE USERS", f"Active now: {summary['users']} SSH users · {summary['sessions']} sessions · counted by user, not by IP")
    card("SSH ACTIVE NOW", GREEN, bg(74, 222, 128))
    print(field("ACTIVE USERS", f"{summary['users']} users", GREEN))
    print(field("SESSIONS", f"{summary['sessions']} established sessions"))
    print(field("NOW TRAFFIC", f"↑ {fmt_bytes(summary['up'])} · ↓ {fmt_bytes(summary['down'])} · {fmt_bytes(summary['total'])}", CYAN))
    print(field("SSH TOTAL", f"{fmt_bytes(totals['total'])} since {str(usage_state.get('started', '-'))[:16]}", CYAN))
    print()
    table_head([("USERNAME", 18), ("SESSIONS", 10), ("UP", 12), ("DOWN", 12), ("TOTAL", 12), ("STATUS", 10)])
    if summary["per_user"]:
        for user, v in sorted(summary["per_user"].items(), key=lambda x: -x[1]["total"]):
            print(f"  {WHITE}{user:<18}{RESET}{YELLOW}{v['sessions']:<10}{RESET}{GREEN}{fmt_bytes(v['up']):<12}{RESET}{CYAN}{fmt_bytes(v['down']):<12}{RESET}{BOLD}{fmt_bytes(v['total']):<12}{RESET}{pill('ONLINE', bg(74, 222, 128))}")
    else:
        print(f"  {GREY}No active SSH users right now{RESET}")
    print(f"  {GREY}Active = established SSH/Dropbear/WS sessions right now · connection IPs are not counted{RESET}")
    print()
    card("XRAY ACTIVITY", CYAN, bg(34, 211, 238))
    table_head([("ALIAS", 24), ("TRAFFIC", 20), ("STATUS", 16)])
    if stats:
        for alias, v in sorted(stats.items()):
            print(f"  {WHITE}{alias:<24}{RESET}{CYAN}{fmt_bytes(v['up'] + v['down']):<20}{RESET}{pill('ACTIVE', bg(34, 211, 238))}")
    else:
        print(f"  {GREY}No Xray traffic counters yet{RESET}")
    pause()

def ssh_traffic():
    details = ssh_session_details()
    summary = ssh_active_summary(details)
    try:
        usage_state = update_ssh_usage(details)
    except Exception:
        usage_state = load_ssh_usage()
    totals = ssh_usage_totals(usage_state)
    started = str(usage_state.get("started", "-"))[:16]
    title("22 · SSH TRAFFIC", f"Active now: {summary['users']} users · {summary['sessions']} sessions · total {fmt_bytes(totals['total'])} since {started}")
    card("ACTIVE NOW · CURRENT SESSIONS", GREEN, bg(74, 222, 128))
    print(field("ACTIVE USERS", f"{summary['users']} users · {summary['sessions']} sessions", GREEN))
    print(field("NOW TRAFFIC", f"↑ {fmt_bytes(summary['up'])} · ↓ {fmt_bytes(summary['down'])} · {fmt_bytes(summary['total'])}", CYAN))
    print()
    table_head([("USERNAME", 18), ("SESSIONS", 10), ("CONNECTED", 12), ("UP", 12), ("DOWN", 12), ("TOTAL", 12)])
    if summary["per_user"]:
        for user, v in sorted(summary["per_user"].items(), key=lambda x: -x[1]["total"]):
            via = "/".join(sorted(v["transports"]))
            print(f"  {WHITE}{user:<18}{RESET}{YELLOW}{v['sessions']:<10}{RESET}{GREY}{fmt_duration(v.get('max_etimes')):<12}{RESET}{GREEN}{fmt_bytes(v['up']):<12}{RESET}{CYAN}{fmt_bytes(v['down']):<12}{RESET}{BOLD}{fmt_bytes(v['total']):<12}{RESET}")
            print(f"  {'':<18}{GREY}via {via}{RESET}")
    else:
        print(f"  {GREY}No active SSH users right now{RESET}")
    print()
    card("TOTAL PER USER", PURPLE, bg(192, 132, 252))
    usage_users = usage_state.get("users", {}) or {}
    accounts = {a["user"] for a in ssh_accounts()}
    names = sorted(set(usage_users) | accounts, key=str.lower)
    rows = []
    for user in names:
        u = usage_users.get(user, {}) or {}
        up, down = int(u.get("up", 0)), int(u.get("down", 0))
        rows.append((user, up, down, up + down, str(u.get("last_seen", "-"))[:16]))
    top = max([r[3] for r in rows] or [1])
    if rows:
        for user, up, down, used, last_seen in sorted(rows, key=lambda x: -x[3]):
            live = summary["per_user"].get(user, {}).get("sessions", 0)
            mark = f" {pill(f'ONLINE {live}', bg(74, 222, 128))}" if live else ""
            print(f"  {WHITE}{user:<18}{RESET} {bar(100 * used / top, 16)} {BOLD}{fmt_bytes(used)}{RESET}{mark}")
            print(f"  {'':<18} {GREEN}↑ {fmt_bytes(up)}{RESET}   {CYAN}↓ {fmt_bytes(down)}{RESET}   {GREY}last {last_seen}{RESET}")
    else:
        print(f"  {GREY}No SSH usage counted yet{RESET}")
    print()
    card("SERVER", CYAN, bg(34, 211, 238))
    srv = server_traffic()
    print(field("SSH TOTAL", f"↑ {fmt_bytes(totals['up'])} · ↓ {fmt_bytes(totals['down'])} · {fmt_bytes(totals['total'])}", CYAN))
    print(field("COUNTED SINCE", started))
    print(field("INTERFACE", f"{srv['iface']} · {srv['source']}"))
    if srv.get("today"):
        print(field("TODAY", f"RX {fmt_bytes(srv['today']['rx'])} · TX {fmt_bytes(srv['today']['tx'])}"))
    if srv.get("month"):
        print(field("THIS MONTH", f"RX {fmt_bytes(srv['month']['rx'])} · TX {fmt_bytes(srv['month']['tx'])}"))
    if srv.get("total"):
        print(field("SERVER TOTAL", f"RX {fmt_bytes(srv['total']['rx'])} · TX {fmt_bytes(srv['total']['tx'])}"))
    print(f"\n  {GREY}SSH usage updates every 30s · active users are counted by username, never by IP{RESET}")
    choice = ask("R reset SSH counters, ENTER back", "")
    if choice.strip().lower() == "r":
        confirm = ask("Type RESET to clear SSH counters")
        if confirm == "RESET":
            reset_ssh_usage()
            ok("SSH counters reset")
        else:
            err("Reset cancelled")
        pause()

def server_traffic_screen():
    details = ssh_session_details()
    summary = ssh_active_summary(details)
    try:
        usage_state = update_ssh_usage(details)
    except Exception:
        usage_state = load_ssh_usage()
    totals = ssh_usage_totals(usage_state)
    stats = xray_stats()
    xray_total = sum(v["up"] + v["down"] for v in stats.values())
    srv = server_traffic()
    title("23 · SERVER TRAFFIC", f"SSH active now: {summary['users']} users · {summary['sessions']} sessions")
    card("ACCOUNTED TRAFFIC", CYAN, bg(34, 211, 238))
    print(field("SSH TOTAL", f"↑ {fmt_bytes(totals['up'])} · ↓ {fmt_bytes(totals['down'])} · {fmt_bytes(totals['total'])}", CYAN))
    print(field("SSH NOW", f"↑ {fmt_bytes(summary['up'])} · ↓ {fmt_bytes(summary['down'])} · {fmt_bytes(summary['total'])}"))
    print(field("XRAY TOTAL", fmt_bytes(xray_total), CYAN))
    print(field("SSH + XRAY", fmt_bytes(totals["total"] + xray_total), GREEN))
    print(field("SSH SINCE", str(usage_state.get("started", "-"))[:16]))
    print()
    card("SERVER INTERFACE", PURPLE, bg(192, 132, 252))
    print(field("INTERFACE", srv["iface"]))
    print(field("SOURCE", srv["source"]))
    if srv.get("today"):
        print(field("TODAY", f"RX {fmt_bytes(srv['today']['rx'])} · TX {fmt_bytes(srv['today']['tx'])} · {fmt_bytes(srv['today']['rx'] + srv['today']['tx'])}"))
    if srv.get("month"):
        print(field("THIS MONTH", f"RX {fmt_bytes(srv['month']['rx'])} · TX {fmt_bytes(srv['month']['tx'])} · {fmt_bytes(srv['month']['rx'] + srv['month']['tx'])}"))
    if srv.get("total"):
        label = "ALL TIME" if srv["source"] == "vnstat" else "SINCE BOOT"
        print(field(label, f"RX {fmt_bytes(srv['total']['rx'])} · TX {fmt_bytes(srv['total']['tx'])} · {fmt_bytes(srv['total']['rx'] + srv['total']['tx'])}"))
    print(f"\n  {GREY}Interface totals include every service · SSH/Xray totals are per-account accounting{RESET}")
    pause()

def traffic():
    stats = xray_stats()
    total = sum(v["up"] + v["down"] for v in stats.values())
    title("11 · XRAY TRAFFIC", f"Total since Xray core start: {fmt_bytes(total)}")
    card("USERS BY TRAFFIC", CYAN, bg(34, 211, 238))
    if not stats:
        print(f"  {GREY}No traffic counters yet{RESET}")
    top = max([v["up"] + v["down"] for v in stats.values()] or [1])
    for alias, v in sorted(stats.items(), key=lambda x: -(x[1]["up"] + x[1]["down"])):
        used = v["up"] + v["down"]
        print(f"  {WHITE}{alias:<18}{RESET} {bar(100 * used / top, 16)} {BOLD}{fmt_bytes(used)}{RESET}")
        print(f"  {'':<18} {GREEN}↑ {fmt_bytes(v['up'])}{RESET}   {CYAN}↓ {fmt_bytes(v['down'])}{RESET}")
    pause()

def renew_edit():
    title("09 · RENEW / EDIT", "Renew SSH or Xray, or change an SSH password.")
    card("SEARCH", PURPLE, bg(192, 132, 252))
    name = ask("Username or alias")
    bd = load_json(BOT_DATA)
    ssh_names = {u.lower(): u for u in (bd.get("ssh_owners", {}) or {})}
    if name.lower() in ssh_names:
        user = ssh_names[name.lower()]
        print()
        card("SSH ACCOUNT", PURPLE, bg(192, 132, 252))
        print(field("USERNAME", user, YELLOW))
        print(field("EXPIRE", expiry_text(bd.get("ssh_time_users", {}).get(user, "-"))))
        print()
        card("ACTION", CYAN, bg(34, 211, 238))
        print(f"{option('1', 'RENEW DAYS', bg(192, 132, 252))} {option('2', 'CHANGE PASSWORD', bg(192, 132, 252))}")
        print()
        choice = ask("Select")
        if choice == "1":
            days = ask_days(30)
            if days is None:
                err("Invalid days")
            else:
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
                ok(f"{user} renewed until {exp}")
        elif choice == "2":
            password = ask("New password")
            if len(password) < 8:
                err("Password too short, min 8")
            else:
                r = run(["chpasswd"], inp=f"{user}:{password}\n")
                if r.returncode == 0:
                    ok("Password changed")
                else:
                    detail = (r.stderr or r.stdout or "").strip().splitlines()
                    err("chpasswd failed" + (": " + detail[0][:120] if detail else ""))
        return pause()
    for cred, meta in (bd.get("xray_users", {}) or {}).items():
        if isinstance(meta, dict) and meta.get("alias", "").lower() == name.lower():
            print()
            card("XRAY ACCOUNT", CYAN, bg(34, 211, 238))
            print(field("ALIAS", meta.get("alias"), YELLOW))
            print(field("PROTOCOL", str(meta.get("protocol", "")).upper(), CYAN))
            print(field("EXPIRE", expiry_text(meta.get("expire", "-"))))
            print()
            days = ask_days(30)
            if days is None:
                err("Invalid days")
            else:
                cur = meta.get("expire")
                try:
                    base = date.fromisoformat(cur) if cur else date.today()
                except Exception:
                    base = date.today()
                if base < date.today():
                    base = date.today()
                exp = (base + timedelta(days=days)).isoformat()
                meta["expire"] = exp
                save_json_atomic(BOT_DATA, bd)
                ok(f"{meta.get('alias')} renewed until {exp}")
            return pause()
    err("Account not found")
    pause()

def delete_account():
    title("10 · DELETE ACCOUNT", "Only the one account you confirm by exact name will be deleted.")
    card("⚠ WARNING", RED, bg(248, 113, 113))
    print(f"  {YELLOW}Nothing is deleted until you type the exact username / alias.{RESET}")
    print()
    card("SEARCH", PURPLE, bg(192, 132, 252))
    name = ask("Username or alias")
    bd = load_json(BOT_DATA)
    ssh_names = {u.lower(): u for u in (bd.get("ssh_owners", {}) or {})}
    if name.lower() in ssh_names:
        user = ssh_names[name.lower()]
        confirm = ask(f"Type {user} to delete SSH account")
        if confirm != user:
            err("Cancelled, nothing deleted")
            return pause()
        run(["userdel", user])
        bd = load_json(BOT_DATA)
        for key in ("ssh_owners", "ssh_time_users", "ssh_banner_titles"):
            (bd.get(key, {}) or {}).pop(user, None)
        save_json_atomic(BOT_DATA, bd)
        ok(f"SSH account {user} deleted")
        return pause()
    for cred, meta in list((bd.get("xray_users", {}) or {}).items()):
        if isinstance(meta, dict) and meta.get("alias", "").lower() == name.lower():
            alias = meta.get("alias")
            confirm = ask(f"Type {alias} to delete {meta.get('protocol')} account")
            if confirm != alias:
                err("Cancelled, nothing deleted")
                return pause()
            proto = meta.get("protocol")
            if proto in XRAY_PROTOS:
                port = XRAY_PROTOS[proto][0]
                cfg = load_json(XRAY_CFG)
                for ib in cfg.get("inbounds", []):
                    clients = ib.get("settings", {}).get("clients", [])
                    if clients:
                        ib["settings"]["clients"] = [
                            c for c in clients if c.get("password") != cred and c.get("id") != cred
                        ]
                e = apply_xray(cfg)
                if e:
                    err(e)
                    return pause()
            bd = load_json(BOT_DATA)
            (bd.get("xray_users", {}) or {}).pop(cred, None)
            save_json_atomic(BOT_DATA, bd)
            ok(f"{proto} account {alias} deleted")
            return pause()
    err("Account not found")
    pause()

def status():
    states = [(name, label, service_active(name)) for name, label in SERVICES]
    active = sum(1 for _, _, ok_svc in states if ok_svc)
    title("12 · STATUS / SERVICES", f"{active}/{len(states)} services active")
    card("SERVICES", GREEN, bg(74, 222, 128))
    table_head([("SERVICE", 20), ("UNIT", 24), ("STATUS", 16)])
    for name, label, ok_svc in states:
        state = pill("● ACTIVE", bg(74, 222, 128)) if ok_svc else pill("● INACTIVE", bg(248, 113, 113))
        print(f"  {WHITE}{label:<20}{RESET}{GREY}{name:<24}{RESET}{state}")
    pause()

def clean_ram():
    title("13 · CLEAN RAM CACHE", "Cache only — no account and no service is touched.")
    before_used, mem_total, before_pct = mem_info()
    card("BEFORE", ORANGE, bg(251, 146, 60))
    print(f"  {GREY}RAM{RESET}  {bar(before_pct)} {WHITE}{before_pct:.0f}%{RESET} {GREY}{fmt_bytes(before_used)} / {fmt_bytes(mem_total)}{RESET}")
    run(["sync"], timeout=30)
    try:
        with open("/proc/sys/vm/drop_caches", "w") as f:
            f.write("3\n")
        ok("RAM cache cleaned")
    except Exception as e:
        err(str(e))
    mem_used, mem_total, mem_pct = mem_info()
    print()
    card("AFTER", GREEN, bg(74, 222, 128))
    print(f"  {GREY}RAM{RESET}  {bar(mem_pct)} {WHITE}{mem_pct:.0f}%{RESET} {GREY}{fmt_bytes(mem_used)} / {fmt_bytes(mem_total)}{RESET}")
    pause()

def server_info():
    cpu = cpu_pct()
    mem_used, mem_total, mem_pct = mem_info()
    disk_used, disk_total, disk_pct = disk_info()
    ssh = ssh_accounts()
    xray = xray_accounts()
    title("14 · SERVER INFO", f"{LOCATION} · {domain()} · {SERVER_IP}")
    card("SERVER", CYAN, bg(34, 211, 238))
    print(field("DOMAIN", domain(), CYAN))
    print(field("IP", SERVER_IP))
    print(field("LOCATION", LOCATION))
    print(field("OS", os_text()))
    print(field("UPTIME", uptime_text(), GREEN))
    print(field("KERNEL", run(["uname", "-r"]).stdout.strip()))
    print(field("HOSTNAME", socket.gethostname()))
    print()
    card("RESOURCES", GREEN, bg(74, 222, 128))
    print(f"  {GREY}CPU{RESET}   {bar(cpu)} {WHITE}{cpu}%{RESET}")
    print(f"  {GREY}RAM{RESET}   {bar(mem_pct)} {WHITE}{mem_pct:.0f}%{RESET} {GREY}{fmt_bytes(mem_used)} / {fmt_bytes(mem_total)}{RESET}")
    print(f"  {GREY}DISK{RESET}  {bar(disk_pct)} {WHITE}{disk_pct:.0f}%{RESET} {GREY}{fmt_bytes(disk_used)} / {fmt_bytes(disk_total)}{RESET}")
    print()
    card("ACCOUNTS", PURPLE, bg(192, 132, 252))
    print(field("SSH", str(len(ssh)), YELLOW))
    print(field("XRAY", str(len(xray)), YELLOW))
    print(field("TOTAL", str(len(ssh) + len(xray)), GREEN))
    print(field("WEB PANEL", f"https://{domain()}:2087/panel-x/", CYAN))
    pause()

def live_test():
    checks = [
        ("SSH", "127.0.0.1", 22), ("Dropbear", "127.0.0.1", 143),
        ("HAProxy HTTPS", "127.0.0.1", 443), ("HAProxy HTTP", "127.0.0.1", 80),
        ("SSH-WS", "127.0.0.1", 10015), ("Xray VMess", "127.0.0.1", 10002),
        ("Xray VLESS", "127.0.0.1", 10012), ("Xray Trojan", "127.0.0.1", 10013),
        ("Web Panel", "127.0.0.1", 3001), ("ProxyDT", "127.0.0.1", 8081),
    ]
    results = []
    for label, host, port in checks:
        s = socket.socket()
        s.settimeout(2)
        try:
            s.connect((host, port))
            results.append((label, port, True))
        except Exception:
            results.append((label, port, False))
        finally:
            s.close()
    opened = sum(1 for _, _, ok_port in results if ok_port)
    title("15 · LIVE ERROR TEST", f"{opened}/{len(results)} ports open")
    card("PORTS", ORANGE, bg(251, 146, 60))
    table_head([("SERVICE", 24), ("PORT", 16), ("STATUS", 16)])
    for label, port, ok_port in results:
        state = pill("● OPEN", bg(74, 222, 128)) if ok_port else pill("● CLOSED", bg(248, 113, 113))
        print(f"  {WHITE}{label:<24}{RESET}{GREY}{str(port):<16}{RESET}{state}")
    if opened == len(results):
        ok("All checked ports are open")
    else:
        err(f"{len(results) - opened} port(s) closed")
    pause()

def packet_test():
    title("16 · PACKET TEST", "Ping 1.1.1.1 · 5 packets")
    card("PING", ORANGE, bg(251, 146, 60))
    r = run(["ping", "-c", "5", "-W", "2", "1.1.1.1"], timeout=20)
    out = (r.stdout or r.stderr).strip()
    for line in out.splitlines():
        if "bytes from" in line:
            print(f"  {GREEN}●{RESET} {WHITE}{line}{RESET}")
        elif "packets transmitted" in line:
            print()
            card("RESULT", GREEN, bg(74, 222, 128))
            print(f"  {WHITE}{line}{RESET}")
        elif "rtt" in line or "round-trip" in line:
            print(f"  {CYAN}{line}{RESET}")
        elif line.strip():
            print(f"  {GREY}{line}{RESET}")
    pause()

def backup_accounts():
    title("17 · BACKUP ACCOUNTS", "Copy of account state — accounts are not changed.")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = f"/root/redoox-backups/{stamp}"
    os.makedirs(dest, exist_ok=True)
    saved = []
    for src in (BOT_DATA, XRAY_CFG, "/etc/passwd", "/etc/group"):
        try:
            shutil.copy2(src, os.path.join(dest, os.path.basename(src)))
            saved.append(os.path.basename(src))
        except Exception:
            pass
    try:
        shutil.copy2("/etc/shadow", os.path.join(dest, "shadow"))
        os.chmod(os.path.join(dest, "shadow"), 0o600)
        saved.append("shadow")
    except Exception:
        pass
    card("BACKUP", GREEN, bg(74, 222, 128))
    print(field("PATH", dest, CYAN))
    print(field("FILES", ", ".join(saved)))
    print(field("SSH", str(len(ssh_accounts())), YELLOW))
    print(field("XRAY", str(len(xray_accounts())), YELLOW))
    ok("Backup saved, accounts were not changed")
    pause()

def domain_ssl():
    d = domain()
    title("18 · DOMAIN / SSL", f"{d} · {SERVER_IP}")
    card("DOMAIN", CYAN, bg(96, 165, 250))
    print(field("DOMAIN", d, CYAN))
    print(field("IP", SERVER_IP))
    print(field("HOST", "POINTED", GREEN))
    print(field("WEB PANEL", f"https://{d}:2087/panel-x/", CYAN))
    print()
    card("SSL CERTIFICATE", GREEN, bg(74, 222, 128))
    cert = f"/etc/letsencrypt/live/{d}/fullchain.pem"
    if os.path.exists(cert):
        r = run(["openssl", "x509", "-in", cert, "-noout", "-enddate", "-startdate", "-subject"])
        for line in r.stdout.strip().splitlines():
            key, _, value = line.partition("=")
            print(field(key.upper(), value.strip()))
        print(field("STATUS", pill("● VALID FILE", bg(74, 222, 128))))
    else:
        print(f"  {YELLOW}No Let's Encrypt cert file found for this domain{RESET}")
    pause()

def banner_ports():
    title("19 · SSH BANNER / PORTS", f"{domain()} · {SERVER_IP}")
    card("PORTS", CYAN, bg(96, 165, 250))
    table_head([("SERVICE", 24), ("PORT", 20), ("TYPE", 16)])
    ports = [
        ("SSH", "22", "TCP"), ("Dropbear", "143", "TCP"),
        ("SSL Tunnel", "443", "TLS"), ("SSH WebSocket", "80 / 8080", "WS"),
        ("SSH-WS internal", "10015", "WS"), ("OpenVPN", "1194 / 992", "TCP/UDP"),
        ("UDP Custom", "2100", "UDP"), ("BadVPN", "7300", "UDP"),
        ("ProxyDT", "8081", "TCP"), ("Web Panel", "2087", "HTTPS"),
    ]
    for label, port, kind in ports:
        print(f"  {WHITE}{label:<24}{RESET}{YELLOW}{port:<20}{RESET}{GREY}{kind}{RESET}")
    banner_dir = "/etc/ssh_banners"
    print()
    card("PER-USER BANNERS", PURPLE, bg(192, 132, 252))
    if os.path.isdir(banner_dir) and os.listdir(banner_dir):
        for name in sorted(os.listdir(banner_dir)):
            print(f"  {GREEN}●{RESET} {CYAN}{name}{RESET}")
    else:
        print(f"  {GREY}No per-user banners{RESET}")
    pause()

def about_panel():
    title("20 · PANEL / ABOUT", "REDOOX Premium VPS Panel · VIP Edition")
    card("PANEL", PINK, bg(244, 114, 182))
    print(field("NAME", "REDOOX", PINK))
    print(field("EDITION", "PREMIUM VPS PANEL · VIP", PURPLE))
    print(field("SERVER", f"{LOCATION} · {SERVER_IP}"))
    print(field("DOMAIN", domain(), CYAN))
    print(field("ENGINE", "REDOOX Tunnel state"))
    print(field("ACCOUNTS", f"SSH {len(ssh_accounts())} · Xray {len(xray_accounts())}", YELLOW))
    print()
    card("FEATURES", CYAN, bg(34, 211, 238))
    features = [
        "Create SSH / VLESS / VMess / Trojan / Shadowsocks",
        "Trial 1 day · List · Info / Link · Online · Traffic",
        "SSH traffic per user · active users now by username, not IP",
        "Renew / Edit · Delete with exact-name confirmation",
        "Status · Clean RAM · Live test · Packet test · Backup",
        "Domain / SSL · SSH banner / ports",
    ]
    for item in features:
        print(f"  {GREEN}✓{RESET} {WHITE}{item}{RESET}")
    print()
    card("TELEGRAM", CYAN, bg(96, 165, 250))
    print(f"  {CYAN}https://t.me/xrida010001{RESET}")
    pause()

def psiphon_screen():
    title("24 \u00b7 PSIPHON", "Psiphon server for HTTP Custom \u2014 SSH 3001 \u00b7 OSSH 3002.")
    card("PSIPHON", ORANGE, bg(251, 146, 60))
    print(field("STATUS", "ACTIVE" if service_active("psiphon") else "INACTIVE", GREEN if service_active("psiphon") else RED))
    print(field("IP", SERVER_IP))
    print()
    card("HTTP CUSTOM (psiphon2)", PINK, bg(244, 114, 182))
    try:
        print(open("/etc/redoox/psiphon-httpcustom.txt").read().strip())
    except OSError:
        err("Psiphon entry not generated yet \u2014 run update.sh")
    print()
    card("SERVER ENTRY", CYAN, bg(96, 165, 250))
    try:
        print(open("/etc/redoox/psiphon-entry.txt").read().strip())
    except OSError:
        err("Psiphon entry not generated yet \u2014 run update.sh")
    pause()


def main():
    if "--render" in sys.argv:
        print(dashboard())
        return 0
    if "--check" in sys.argv:
        print(f"ssh={len(ssh_accounts())} xray={len(xray_accounts())} domain={domain()}")
        return 0
    if "--ssh-usage-update" in sys.argv:
        details = ssh_session_details()
        summary = ssh_active_summary(details)
        state = update_ssh_usage(details)
        totals = ssh_usage_totals(state)
        print(json.dumps({
            "active_users": summary["users"],
            "sessions": summary["sessions"],
            "current_up": summary["up"],
            "current_down": summary["down"],
            "current_total": summary["total"],
            "cumulative_up": totals["up"],
            "cumulative_down": totals["down"],
            "cumulative_total": totals["total"],
            "started": state.get("started"),
            "updated": state.get("updated"),
            "per_user": {
                u: {"sessions": v["sessions"], "up": v["up"], "down": v["down"], "total": v["total"]}
                for u, v in summary["per_user"].items()
            },
        }))
        return 0
    if "--ssh-usage" in sys.argv:
        details = ssh_session_details()
        summary = ssh_active_summary(details)
        state = update_ssh_usage(details)
        totals = ssh_usage_totals(state)
        print(f"active_users={summary['users']} sessions={summary['sessions']}")
        print(f"current_total={fmt_bytes(summary['total'])} cumulative_total={fmt_bytes(totals['total'])} since={state.get('started')}")
        for user, v in sorted(summary["per_user"].items()):
            print(f"{user} sessions={v['sessions']} up={fmt_bytes(v['up'])} down={fmt_bytes(v['down'])} total={fmt_bytes(v['total'])}")
        return 0
    if "--ssh-usage-reset" in sys.argv:
        state = reset_ssh_usage()
        print(f"reset ok since={state.get('started')}")
        return 0
    actions = {
        "1": lambda: create_ssh(), "01": lambda: create_ssh(),
        "2": lambda: create_xray("vless"), "02": lambda: create_xray("vless"),
        "3": lambda: create_xray("vmess"), "03": lambda: create_xray("vmess"),
        "4": lambda: create_xray("trojan"), "04": lambda: create_xray("trojan"),
        "5": lambda: create_xray("shadowsocks"), "05": lambda: create_xray("shadowsocks"),
        "6": list_accounts, "06": list_accounts,
        "7": account_info, "07": account_info,
        "8": online_users, "08": online_users,
        "9": renew_edit, "09": renew_edit,
        "10": delete_account,
        "11": traffic,
        "12": status,
        "13": clean_ram,
        "14": server_info,
        "15": live_test,
        "16": packet_test,
        "17": backup_accounts,
        "18": domain_ssl,
        "19": banner_ports,
        "20": about_panel,
        "21": trial,
        "22": ssh_traffic,
        "23": server_traffic_screen,
        "24": psiphon_screen,
    }
    while True:
        clear()
        print(dashboard())
        try:
            choice = input(f"\n{chip('>', bg(74, 222, 128))} {WHITE}Select option{RESET} {GREY}[ 1-24 ]{RESET} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice in ("0", "00", "q", "exit"):
            return 0
        action = actions.get(choice)
        if action:
            try:
                action()
            except KeyboardInterrupt:
                pause()
        else:
            err("Invalid option")
            time.sleep(1)

if __name__ == "__main__":
    sys.exit(main())
