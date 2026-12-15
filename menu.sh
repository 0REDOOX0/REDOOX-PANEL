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

clear
echo -e "${CYAN}════════════════════════════════════════════${NC}"
VER="$(cat /etc/redoox/commit 2>/dev/null | cut -c1-7)"
echo -e "${WHITE}  REDOOX PANEL · MAIN MENU ${VER}${NC}"
echo -e "${CYAN}════════════════════════════════════════════${NC}"
echo -e "${GREEN}[1]${NC} SSH Menu"
echo -e "${GREEN}[2]${NC} VLESS Menu"
echo -e "${GREEN}[3]${NC} VMESS Menu"
echo -e "${GREEN}[4]${NC} Trojan Menu"
echo -e "${GREEN}[5]${NC} Shadowsocks Menu"
echo -e "${GREEN}[6]${NC} List Xray Accounts"
echo -e "${GREEN}[7]${NC} Xray Link"
echo -e "${GREEN}[8]${NC} Renew Xray"
echo -e "${GREEN}[9]${NC} Delete Expired (XP)"
echo -e "${GREEN}[10]${NC} Backup"
echo -e "${GREEN}[11]${NC} Restore"
echo -e "${GREEN}[12]${NC} Running Services"
echo -e "${GREEN}[13]${NC} Restart Services"
echo -e "${GREEN}[14]${NC} Update (GitHub)"
echo -e "${GREEN}[0]${NC} Exit"
echo -e "${CYAN}════════════════════════════════════════════${NC}"
read -p "Select: " opt
case $opt in
  1) menu-ssh.sh ;;
  2) menu-vless.sh ;;
  3) menu-vmess.sh ;;
  4) menu-trojan.sh ;;
  5) menu-ss.sh ;;
  6) list-xray.sh ;;
  7) xray-link.sh ;;
  8) renew-xray.sh ;;
  9) xp.sh ;;
  10) backup.sh ;;
  11) restore.sh ;;
  12) running.sh ;;
  13) restart.sh ;;
  14) update.sh ;;
  0) exit 0 ;;
  *) echo -e "${EROR} Invalid option" ;;
esac
