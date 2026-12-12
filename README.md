# orionagent

**ORION** is a self-hosted server dashboard with a rule-based voice assistant (no AI), a security panel and a file browser. Python + Flask on the back, plain HTML/CSS/JS on the front, installable as an app (PWA).

> **Warning: the dashboard has no login and runs as root.** Anyone who can reach it can control the machine, including running root commands. Use it only on a network you trust or over a VPN such as Tailscale. Never expose port 8443 to the internet. The file browser asks for the root password, but that does not protect anything from someone who can already use the dashboard.

## Features

- Live CPU, memory, temperature, disk and network; services, processes, logs, ports
- Voice and typed commands, taught shortcuts, offline dictionary, timers
- Defense Grid: fail2ban, device sweeps, file-integrity watch, port/rootkit/Lynis scans, lockdown
- File browser: upload, download (folders as zip), rename, delete
- A 3D hologram core and a virtual pet dog

## Requirements

Ubuntu 24.04+ or Debian 12+, systemd, and Chrome, Edge or Safari for voice.

## Install

```bash
git clone https://github.com/mirchandanikaran/orionagent.git
cd orionagent
sudo ./install.sh --share /path/to/your/folder --enable-firewall
```

- `--share` is the folder the file browser shows (default `/srv/orion-share`).
- `--enable-firewall` turns on `ufw` if it is off: SSH stays open, **other incoming services get blocked**. Allow those first if the machine runs any.

The installer opens port 8443 only to private networks and Tailscale, and prints the address. Then set a root password for the file browser with `sudo passwd root`.

To share the same folder over the network, set up Samba separately.

## Settings

Edit `/etc/orion/orion.env`, then `sudo systemctl restart orion`.

| Variable | Meaning |
|---|---|
| `ORION_SHARE` | Folder shown in the file browser |
| `ORION_SHELL_DIR` | Where `run ...` commands start |
| `ORION_HOSTS` | Extra host names to accept (others are refused) |
| `ORION_IFACES` | Network cards to watch, e.g. `eth0=Home LAN` |
| `ORION_AP_IFACE` | Card running a Wi-Fi hotspot |

## Trusted certificate and app install

1. Install [Tailscale](https://tailscale.com/download) on the server and sign in.
2. Enable **HTTPS Certificates** in the Tailscale admin console (this records the machine name in public certificate logs).
3. Within 15 minutes, open `https://<machine>.<tailnet>.ts.net:8443`.
4. Install: Android Chrome ⋮ → *Add to Home screen*; Mac Safari *File → Add to Dock*; Chrome: install icon in the address bar.

## Update

```bash
git pull && sudo ./install.sh
```

## Where things live

| Path | Contents |
|---|---|
| `/opt/orion` | Code |
| `/etc/orion` | Settings and certificates |
| `/var/lib/orion` | Dictionary and saved state |
