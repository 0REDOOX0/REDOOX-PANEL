#!/bin/bash
clear
echo -e "\033[0;36m━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\033[0m"
echo -e "\033[1;37m          REDOOX · PSIPHON\033[0m"
echo -e "\033[0;36m━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\033[0m"
if systemctl is-active --quiet psiphon; then
  echo -e "Status: \033[0;32mACTIVE\033[0m (SSH 3001 · OSSH 3002)"
else
  echo -e "Status: \033[0;31mINACTIVE\033[0m"
fi
echo ""
echo "HTTP Custom (psiphon2):"
cat /etc/redoox/psiphon-httpcustom.txt 2>/dev/null || echo "not generated yet"
echo ""
echo ""
echo "Server entry:"
cat /etc/redoox/psiphon-entry.txt 2>/dev/null || echo "not generated yet"
echo ""
