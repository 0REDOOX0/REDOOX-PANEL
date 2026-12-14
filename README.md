# REDOOX PANEL

Premium VPS tunnel panel: Xray (VLESS / VMess / Trojan / Shadowsocks over WS, gRPC and HTTPUpgrade — every account gets TLS and non-TLS links for each transport), VLESS REALITY + Vision on 443, Vision over WS (VLESS Encryption), SSH + Dropbear + SSH WebSocket, OpenVPN (TCP/UDP/992), UDP Custom, BadVPN UDPGW, ProxyDT, web panel and terminal panel with per-user SSH usage accounting.

## Install

Ubuntu 22.04 / Debian 12, run as root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/0REDOOX0/REDOOX-PANEL/main/install.sh)
```

With a domain (recommended, gets a Let's Encrypt certificate):

```bash
DOMAIN=example.com PANEL_PASS=yourpassword bash <(curl -fsSL https://raw.githubusercontent.com/0REDOOX0/REDOOX-PANEL/main/install.sh)
```

Point the domain DNS A record to the server IP before installing.

## After install

- Terminal panel: `menu`
- Web panel: `https://YOUR-DOMAIN:2087/panel-x/`
- REALITY link: `/etc/redoox/reality.txt`
- Vision WS link: `/etc/redoox/vision-ws.txt`

## Ports

| Service | Port |
| --- | --- |
| SSH | 22 |
| Dropbear | 143 |
| WebSocket / SSL | 80, 8080, 443 |
| OpenVPN | 1194 TCP/UDP, 992 UDP |
| UDP Custom | 2100 UDP |
| BadVPN UDPGW | 7300 |
| ProxyDT | 8081 |
| Web panel | 2087 |

SSH WebSocket path: `/fightertunnelssh` · VLESS path: `/vless` · Trojan path: `/trojan-ws` · Vision WS path: `/vision-ws`

## Transports and links

Every Xray account works on all transports with the same credential:

| Transport | TLS | Non-TLS |
| --- | --- | --- |
| WebSocket | 443, paths `/vless` `/vmess` `/trojan-ws` `/ss-ws` | 80, same paths |
| gRPC | 443, services `vless-grpc` `vmess-grpc` `trojan-grpc` `ss-grpc` | 2052, same services |
| HTTPUpgrade | 443, paths `/vless-upgrade` `/vmess-upgrade` `/trojan-upgrade` `/ss-upgrade` | 80, same paths |

The terminal panel (`menu`) and the web panel print all links when an account is created or viewed.
