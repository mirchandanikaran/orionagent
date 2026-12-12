#!/usr/bin/env bash
# Installs ORION on Ubuntu 24.04+ or Debian 12+. Safe to run again to update.
#   sudo ./install.sh [--share /path/to/folder] [--enable-firewall]
set -euo pipefail

SHARE=""
ENABLE_FW=no
PORT=8443
DICT_URL=https://github.com/globalwordnet/english-wordnet/releases/download/2026-edition/english-wordnet-2026-json.zip
DICT_SHA=126d271824ccfb57a991bbdfdf4d73b2662bda54b461a010b1aed83eb2a04597

die() { echo "ERROR: $*" >&2; exit 1; }
say() { echo; echo "==> $*"; }

while [[ $# -gt 0 ]]; do
  case $1 in
    --share) [[ $# -ge 2 ]] || die "--share needs a folder"; SHARE=$2; shift 2 ;;
    --enable-firewall) ENABLE_FW=yes; shift ;;
    *) die "unknown option: $1" ;;
  esac
done
[[ $EUID -eq 0 ]] || die "run with sudo"
SRC=$(cd "$(dirname "$0")" && pwd)
[[ -z $SHARE ]] || SHARE=$(realpath -m "$SHARE")

say "Installing packages"
apt-get update -q
apt-get install -y python3 python3-flask python3-psutil openssl curl unzip iproute2 ufw fail2ban nmap arp-scan lynis chkrootkit

# ORION has no login and runs as root, so it must never start without a firewall in front of it.
say "Checking the firewall"
if ! grep -q "^Status: active" <<<"$(ufw status)"; then
  [[ $ENABLE_FW == yes ]] || die "the ufw firewall is off. ORION has no login and runs as root.
Re-run with --enable-firewall to turn it on (SSH stays open; other incoming services get blocked)."
  mkdir -p /run/sshd
  ssh_ports=$( (sshd -T 2>/dev/null || true) | awk '$1=="port"{print $2}')
  for p in ${ssh_ports:-22}; do ufw allow "$p/tcp"; done
  ufw default deny incoming
  ufw --force enable
fi
grep -q "deny (incoming)" <<<"$(ufw status verbose)" || die "ufw allows incoming traffic by default. Run: sudo ufw default deny incoming"

say "Opening port $PORT to private networks and Tailscale only"
ufw allow in on tailscale0 to any port $PORT proto tcp
for dev in /sys/class/net/*; do
  [[ -e $dev/device ]] || continue  # physical cards only
  i=${dev##*/}
  for net in $(ip -4 route show dev "$i" scope link | awk '{print $1}'); do
    if [[ $net =~ ^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.) ]]; then
      ufw allow in on "$i" from "$net" to any port $PORT proto tcp
    fi
  done
done

say "Copying ORION to /opt/orion"
install -d -m 755 /opt/orion
cp -r "$SRC"/*.py "$SRC"/static /opt/orion/
chown -R root:root /opt/orion

say "Settings and certificate"
install -d -m 700 /etc/orion
install -d -m 755 /var/lib/orion
if [[ ! -f /etc/orion/orion.env ]]; then
  owner=${SUDO_USER:-root}
  cat > /etc/orion/orion.env <<ENV
# Folder shown in the file browser
ORION_SHARE=${SHARE:-/srv/orion-share}
# Where "run ..." commands start
ORION_SHELL_DIR=$(getent passwd "$owner" | cut -d: -f6)
# Extra names this server is reached by, comma separated
# ORION_HOSTS=orion.example.lan
# Network cards and their labels (detected automatically)
# ORION_IFACES=eth0=Home LAN
# Card running a Wi-Fi hotspot, to list its clients
# ORION_AP_IFACE=wlan0
ENV
elif [[ -n $SHARE ]]; then
  sed -i "s|^ORION_SHARE=.*|ORION_SHARE=$SHARE|" /etc/orion/orion.env
fi
share_dir=$(sed -n 's/^ORION_SHARE=//p' /etc/orion/orion.env)
if [[ -n $share_dir && ! -d $share_dir ]]; then
  install -d -m 775 -o "${SUDO_USER:-root}" "$share_dir"
fi

if [[ ! -f /etc/orion/cert.pem ]]; then
  names="DNS:$(hostname),DNS:$(hostname).local,DNS:localhost,IP:127.0.0.1"
  for ip in $(hostname -I); do [[ $ip == *:* ]] || names+=",IP:$ip"; done
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$(hostname) ORION" \
    -addext "subjectAltName=$names" -keyout /etc/orion/key.pem -out /etc/orion/cert.pem 2>/dev/null
  chmod 600 /etc/orion/key.pem
fi

say "Offline dictionary (Open English WordNet 2026, CC BY 4.0)"
if [[ ! -d /var/lib/orion/src/oewn/src/yaml ]]; then
  zip=/var/lib/orion/src/oewn.zip
  install -d /var/lib/orion/src/oewn
  if curl -fL -o "$zip" "$DICT_URL" && echo "$DICT_SHA  $zip" | sha256sum -c --quiet; then
    unzip -q -o "$zip" -d /var/lib/orion/src/oewn
  else
    echo "WARNING: dictionary download failed; ORION will use the online fallback. Re-run to retry."
  fi
  rm -f "$zip"
fi
# Built here so the service's memory limit is not hit on first start.
(cd /opt/orion && ORION_STATE=/var/lib/orion python3 -c 'import lexicon; lexicon.ensure()')

say "fail2ban and the service"
install -m 644 "$SRC/deploy/fail2ban-filter.conf" /etc/fail2ban/filter.d/orion.conf
install -m 644 "$SRC/deploy/fail2ban-jail.local" /etc/fail2ban/jail.d/orion.local
install -m 644 "$SRC/deploy/orion.service" /etc/systemd/system/orion.service
# The package's daily job tries to e-mail its report; ORION runs the scan itself.
systemctl disable --now chkrootkit.timer 2>/dev/null || true
systemctl daemon-reload
systemctl enable fail2ban orion
systemctl restart orion
systemctl restart fail2ban
sleep 3
systemctl is-active --quiet orion || die "ORION did not start. See: journalctl -u orion -n 50"

say "Done"
for ip in $(hostname -I); do [[ $ip == *:* ]] || echo "  https://$ip:$PORT"; done
echo "Accept the certificate warning once."
echo "For the file browser, root needs a password:  sudo passwd root"
