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
echo -e "${WHITE}  REDOOX PANEL · SHADOWSOCKS MENU${NC}"
echo -e "${CYAN}════════════════════════════════════════════${NC}"
echo -e "${GREEN}[1]${NC} Add Shadowsocks"
echo -e "${GREEN}[2]${NC} Delete Shadowsocks"
echo -e "${GREEN}[3]${NC} Renew Xray"
echo -e "${GREEN}[4]${NC} List Xray"
echo -e "${GREEN}[5]${NC} Xray Link"
echo -e "${GREEN}[6]${NC} Back"
echo -e "${GREEN}[0]${NC} Exit"
echo -e "${CYAN}════════════════════════════════════════════${NC}"
read -p "Select: " opt
case $opt in
  1) add-ss.sh ;;
  2) del-ss.sh ;;
  3) renew-xray.sh ;;
  4) list-xray.sh ;;
  5) xray-link.sh ;;
  6) menu.sh ;;
  0) exit 0 ;;
  *) echo -e "${EROR} Invalid option" ;;
esac
