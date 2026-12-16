#!/bin/bash
if [ "${EUID}" -ne 0 ]; then
  echo "Please Run This Script As Root User !"
  exit 1
fi
exec python3 /usr/bin/redoox-menu.py "$@"
