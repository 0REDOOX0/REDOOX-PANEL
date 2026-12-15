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

mkdir -p "$STATE_DIR" "$BIN_DIR" "$LOCAL_BIN" "$PANEL_DIR"
touch "$LOG_FILE" 2>/dev/null || LOG_FILE="/tmp/redoox-update.log"

log() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') $1" >> "$LOG_FILE"
  echo -e "$1"
}

LATEST="$(curl -fsSL --max-time 30 "$API/commits/$BRANCH" | python3 -c "import json,sys; print(json.load(sys.stdin).get('sha',''))" 2>/dev/null)"
if [ -z "$LATEST" ]; then
  log "${EROR} Cannot reach GitHub API"
  exit 1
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
if [ -z "$TREE" ]; then
  log "${EROR} Cannot fetch repo tree"
  exit 1
fi
FILES="$(echo "$TREE" | python3 -c "
import json,sys
tree=json.load(sys.stdin).get('tree',[])
for item in tree:
    p=item.get('path','')
    if item.get('type')=='blob' and (p.endswith('.sh') or p in ('panel.py','ws-bridge.py','proxydt.py')):
        print(p)
")"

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

APPLIED_FILE="$STATE_DIR/applied-migrations"
touch "$APPLIED_FILE"
MIGRATIONS="$(echo "$TREE" | python3 -c "
import json,sys
tree=json.load(sys.stdin).get('tree',[])
for item in tree:
    p=item.get('path','')
    if item.get('type')=='blob' and p.startswith('migrations/') and p.endswith('.sh'):
        print(p)
" | sort)"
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
  if bash "$tmp"; then
    echo "$name" >> "$APPLIED_FILE"
    log "${OKEY} Migration applied: $name"
  else
    log "${EROR} Migration failed: $name (will retry next update)"
    FAILED=1
    break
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
  echo "$LATEST" > "$STATE_DIR/commit"
  log "${OKEY} REDOOX updated to ${LATEST:0:7} (backup: $BACKUP_DIR)"
  exit 0
else
  log "${EROR} Update finished with errors, version not marked (backup: $BACKUP_DIR)"
  exit 1
fi
