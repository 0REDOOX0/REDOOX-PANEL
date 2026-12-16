# REDOOX PANEL

Premium VPS tunnel panel: Xray (VLESS / VMess / Trojan / Shadowsocks over WS, gRPC and HTTPUpgrade — every account gets TLS and non-TLS links for each transport), VLESS REALITY + Vision on 443, Vision over WS (VLESS Encryption), SSH + Dropbear + SSH WebSocket, OpenVPN (TCP/UDP/992), UDP Custom, BadVPN UDPGW, ProxyDT, web panel and terminal panel with per-user SSH usage accounting.

## Compatibility

| System | Status |
|---|---|
| Ubuntu 22.04 LTS | Supported |
| Ubuntu 24.04 LTS | Supported (components tested on 24.04.5) |
| Ubuntu 26.04 LTS | Supported (all packages verified in resolute; HAProxy config validated on HAProxy 3.2.25, the 26.04 version) |
| Debian 11+ | Supported |

Ubuntu 26.04 notes: OpenSSH 10.2 socket activation is handled (`ssh.socket` restart), the Dropbear binary path is auto-detected, and Go is installed optionally (only needed for the udp-custom build fallback).

## Install

Ubuntu 22.04 / Debian 12, run as root:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/0REDOOX0/REDOOX-PANEL/main/setup.sh)
```

With a domain (recommended, gets a Let's Encrypt certificate):

```bash
DOMAIN=example.com PANEL_PASS=yourpassword bash <(curl -fsSL https://raw.githubusercontent.com/0REDOOX0/REDOOX-PANEL/main/setup.sh)
```

Point the domain DNS A record to the server IP before installing.

## Auto update

The VPS updates itself from this repo every 6 hours (`redoox-update.timer`): new or changed scripts (menu, commands, web panel) are downloaded, syntax-checked and installed automatically, and any new file in `migrations/` is applied once (server config changes ship as migrations). Run `update.sh` any time to update immediately, or use menu option 14. Current version: `/etc/redoox/commit`, log: `/var/log/redoox-update.log`, backups: `/root/redoox-backups/update-*`.

## After install

- Web panel: `https://YOUR-DOMAIN:2087/panel-x/`
- Terminal menu: `menu` (each job is its own `.sh` file in `/usr/bin`, see below)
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

Every script and the web panel print all links when an account is created or viewed.

## Commands

Each job is its own bash file in `/usr/bin` — run `menu` or call a file directly with arguments or without (it will ask):

| Command | Job |
| --- | --- |
| `add-ssh.sh <user> <password> <days>` | Create SSH account |
| `del-ssh.sh <user>` | Delete SSH account |
| `renew-ssh.sh <user> <days>` | Renew SSH account |
| `list-ssh.sh` | List SSH accounts with usage |
| `ssh-usage.sh` | Per-user SSH traffic |
| `add-vless.sh <alias> <days>` | Create VLESS account + all links |
| `add-vmess.sh <alias> <days>` | Create VMess account + all links |
| `add-trojan.sh <alias> <days>` | Create Trojan account + all links |
| `add-ss.sh <alias> <days>` | Create Shadowsocks account + all links |
| `del-vless.sh <alias>` / `del-vmess.sh` / `del-trojan.sh` / `del-ss.sh` | Delete Xray account |
| `renew-xray.sh <alias> <days>` | Renew Xray account |
| `list-xray.sh` | List Xray accounts |
| `xray-link.sh <alias>` | Show all links of an account |
| `running.sh` | Service states |
| `backup.sh` | Backup account state |
| `restart.sh [name...]` | Restart services |
| `restore.sh [stamp]` | Restore a backup |
| `xp.sh` | Delete expired accounts |

## Psiphon

The panel installs a Psiphon server (official psiphond binary) for HTTP Custom:

- SSH on port 3001, OSSH on port 3002, FRONTED-MEEK-OSSH on port 8880 (HTTP Custom Psiphon mode)
- Meek fronting uses the panel domain: add its DNS A record proxied (orange cloud) with Cloudflare SSL mode Flexible so Cloudflare forwards HTTPS to the meek listener on 8880
- Server entry: `/etc/redoox/psiphon-entry.txt`
- HTTP Custom psiphon2 string: `/etc/redoox/psiphon-httpcustom.txt`
- Menu option 24 (PSIPHON) shows both, or run `psiphon.sh`
