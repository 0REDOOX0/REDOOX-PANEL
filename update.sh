#!/bin/bash
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\e[0m'
export EROR="[${RED} EROR ${NC}]"
export OKEY="[${GREEN} OKEY ${NC}]"
export INFO="[${YELLOW} INFO ${NC}]"
if [ "${EUID}" -ne 0 ]; then
  echo -e "${EROR} Please Run This Script As Root User !"
  exit 1
fi

REPO="0REDOOX0/REDOOX-PANEL"
BRANCH="main"
RAW="https://raw.githubusercontent.com/$REPO/$BRANCH"
API="https://api.github.com/repos/$REPO"
BIN_DIR="${REDOOX_BIN_DIR:-/usr/bin}"
LOCAL_BIN="${REDOOX_LOCAL_BIN:-/usr/local/bin}"
PANEL_DIR="${REDOOX_PANEL_DIR:-/opt/web-panel}"
STATE_DIR="${REDOOX_STATE_DIR:-/etc/redoox}"
LOG_FILE="${REDOOX_UPDATE_LOG:-/var/log/redoox-update.log}"
FORCE=0
if [ "$1" = "--force" ]; then
  FORCE=1
fi

if [ -z "$REDOOX_UPDATE_REEXEC" ]; then
  SELF_TMP="$(mktemp /tmp/redoox-update.XXXXXX.sh)"
  cp "$0" "$SELF_TMP"
  chmod +x "$SELF_TMP"
  REDOOX_UPDATE_REEXEC=1 exec bash "$SELF_TMP" "$@"
fi

mkdir -p "$STATE_DIR" "$BIN_DIR" "$LOCAL_BIN" "$PANEL_DIR"
touch "$LOG_FILE" 2>/dev/null || LOG_FILE="/tmp/redoox-update.log"

log() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') $1" >> "$LOG_FILE"
  echo -e "$1"
}

LATEST="$(curl -fsSL --max-time 30 "$API/commits/$BRANCH" | python3 -c "import json,sys; print(json.load(sys.stdin).get('sha',''))" 2>/dev/null)"
if [ -z "$LATEST" ]; then
  log "${INFO} GitHub API unreachable, using file-hash sync"
  LATEST="hash-sync"
fi
if [ "$LATEST" != "hash-sync" ]; then
  RAW="https://raw.githubusercontent.com/$REPO/$LATEST"
fi
CURRENT=""
if [ -f "$STATE_DIR/commit" ]; then
  CURRENT="$(cat "$STATE_DIR/commit")"
fi
if [ "$LATEST" = "$CURRENT" ] && [ "$FORCE" = "0" ]; then
  log "${OKEY} REDOOX is up to date (${LATEST:0:7})"
  exit 0
fi
log "${INFO} Updating REDOOX ${CURRENT:0:7} -> ${LATEST:0:7}"

TS="$(date +%Y%m%d%H%M%S)"
BACKUP_DIR="/root/redoox-backups/update-$TS"
mkdir -p "$BACKUP_DIR"
cp "$BIN_DIR"/*.sh "$BACKUP_DIR/" 2>/dev/null || true
cp "$PANEL_DIR/panel.py" "$BACKUP_DIR/" 2>/dev/null || true
cp "$LOCAL_BIN/ws-bridge.py" "$LOCAL_BIN/proxydt.py" "$BACKUP_DIR/" 2>/dev/null || true

WORK="$(mktemp -d)"
TREE="$(curl -fsSL --max-time 30 "$API/git/trees/$BRANCH?recursive=1")"
FALLBACK_FILES="setup.sh update.sh menu.sh add-ssh.sh del-ssh.sh renew-ssh.sh list-ssh.sh ssh-usage.sh add-vless.sh del-vless.sh add-vmess.sh del-vmess.sh add-trojan.sh del-trojan.sh add-ss.sh del-ss.sh renew-xray.sh list-xray.sh xray-link.sh backup.sh restore.sh restart.sh running.sh xp.sh panel.py ws-bridge.py proxydt.py redoox-menu.py"
FALLBACK_MIGRATIONS="migrations/001-v2-transports.sh migrations/002-haproxy-8080-fix.sh migrations/003-certbot-real-cert.sh migrations/004-psiphon.sh migrations/005-psiphon-meek.sh migrations/007-vps-fixes.sh migrations/008-services-repair.sh"
if [ -n "$TREE" ]; then
  FILES="$(echo "$TREE" | python3 -c "
import json,sys
tree=json.load(sys.stdin).get('tree',[])
for item in tree:
    p=item.get('path','')
    if item.get('type')=='blob' and (p.endswith('.sh') or p in ('panel.py','ws-bridge.py','proxydt.py','redoox-menu.py')):
        print(p)
")"
else
  FILES="$FALLBACK_FILES"
fi

CHANGED_PANEL=0
CHANGED_BRIDGE=0
CHANGED_PROXY=0
FAILED=0
for f in $FILES; do
  case "$f" in
    migrations/*) continue ;;
  esac
  dest=""
  case "$f" in
    *.sh) dest="$BIN_DIR/$(basename "$f")" ;;
    panel.py) dest="$PANEL_DIR/panel.py" ;;
    ws-bridge.py) dest="$LOCAL_BIN/ws-bridge.py" ;;
    proxydt.py) dest="$LOCAL_BIN/proxydt.py" ;;
    redoox-menu.py) dest="$BIN_DIR/redoox-menu.py" ;;
  esac
  tmp="$WORK/$(basename "$f")"
  if ! curl -fsSL --max-time 60 "$RAW/$f" -o "$tmp"; then
    log "${EROR} Download failed: $f"
    FAILED=1
    continue
  fi
  case "$f" in
    *.sh)
      if ! bash -n "$tmp" 2>/dev/null; then
        log "${EROR} Syntax check failed, kept old: $f"
        FAILED=1
        continue
      fi
      ;;
    *.py)
      if ! python3 -m py_compile "$tmp" 2>/dev/null; then
        log "${EROR} Compile check failed, kept old: $f"
        FAILED=1
        continue
      fi
      ;;
  esac
  if [ -f "$dest" ] && cmp -s "$tmp" "$dest"; then
    continue
  fi
  cp "$tmp" "$dest"
  case "$f" in
    *.sh) chmod +x "$dest" ;;
  esac
  log "${OKEY} Updated $f"
  case "$f" in
    panel.py) CHANGED_PANEL=1 ;;
    ws-bridge.py) CHANGED_BRIDGE=1 ;;
    proxydt.py) CHANGED_PROXY=1 ;;
  esac
done

ln -sf "$BIN_DIR/menu.sh" "$BIN_DIR/menu" 2>/dev/null || true
for obsolete in menu-ssh.sh menu-vless.sh menu-vmess.sh menu-trojan.sh menu-ss.sh; do
  if [ -f "$BIN_DIR/$obsolete" ]; then
    rm -f "$BIN_DIR/$obsolete"
    log "${OKEY} Removed obsolete $obsolete"
  fi
done

APPLIED_FILE="$STATE_DIR/applied-migrations"
touch "$APPLIED_FILE"
if [ -n "$TREE" ]; then
  MIGRATIONS="$(echo "$TREE" | python3 -c "
import json,sys
tree=json.load(sys.stdin).get('tree',[])
for item in tree:
    p=item.get('path','')
    if item.get('type')=='blob' and p.startswith('migrations/') and p.endswith('.sh'):
        print(p)
" | sort)"
else
  MIGRATIONS="$FALLBACK_MIGRATIONS"
fi
for m in $MIGRATIONS; do
  name="$(basename "$m")"
  if grep -qx "$name" "$APPLIED_FILE"; then
    continue
  fi
  tmp="$WORK/$name"
  if ! curl -fsSL --max-time 60 "$RAW/$m" -o "$tmp"; then
    log "${EROR} Migration download failed: $name"
    FAILED=1
    break
  fi
  chmod +x "$tmp"
  log "${INFO} Running migration $name"
  bash "$tmp"
  rc=$?
  if [ "$rc" = "0" ]; then
    echo "$name" >> "$APPLIED_FILE"
    log "${OKEY} Migration applied: $name"
  elif [ "$rc" = "2" ]; then
    log "${INFO} Migration pending: $name (will retry next update)"
  else
    log "${EROR} Migration failed: $name (will retry next update)"
    FAILED=1
  fi
done

if [ "$CHANGED_PANEL" = "1" ]; then
  systemctl restart web-panel 2>/dev/null || true
fi
if [ "$CHANGED_BRIDGE" = "1" ]; then
  systemctl restart ssh-ws 2>/dev/null || true
fi
if [ "$CHANGED_PROXY" = "1" ]; then
  systemctl restart proxydt-8081 2>/dev/null || true
fi

if [ "$FAILED" = "0" ]; then
  if [ "$LATEST" != "hash-sync" ]; then
    echo "$LATEST" > "$STATE_DIR/commit"
  fi
  log "${OKEY} REDOOX updated to ${LATEST:0:7} (backup: $BACKUP_DIR)"
  exit 0
else
  log "${EROR} Update finished with errors, version not marked (backup: $BACKUP_DIR)"
  exit 1
fi
