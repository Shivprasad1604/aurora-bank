#!/usr/bin/env bash
# One-time setup of the backend VM (ADR 0019): Oracle Cloud Always Free, Ubuntu 22.04/24.04,
# Ampere A1 (arm64) with 2+ OCPU and 12 GB (an x86 micro VM with 1 GB is too small).
#
#   git clone <this repo> /opt/pbip && cd /opt/pbip
#   sudo bash infra/deploy/setup-vm.sh
#
# Installs Docker Engine + compose plugin, uv + Python 3.12, make, git, rclone and gettext (envsubst);
# opens ports 80/443 in the instance firewall; rotates container logs; adds the nightly backup timer.
# Idempotent. NOTE: it cannot open the cloud-side firewall. In the OCI console, add ingress rules for
# TCP 80 and 443 (source 0.0.0.0/0) to the subnet's security list (docs/ops/deployment.md).
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
RUN_USER="${SUDO_USER:-ubuntu}"

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq ca-certificates curl gnupg git make rclone gettext-base unattended-upgrades \
  iptables-persistent netfilter-persistent

# --- Docker Engine (official repository) ------------------------------------------------
install -m 0755 -d /etc/apt/keyrings
if [[ ! -f /etc/apt/keyrings/docker.asc ]]; then
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
fi
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" > /etc/apt/sources.list.d/docker.list
apt-get update -q
apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
usermod -aG docker "$RUN_USER"

# Container logs: rotate so a noisy service cannot fill the boot volume.
cat > /etc/docker/daemon.json <<'EOF'
{"log-driver": "json-file", "log-opts": {"max-size": "50m", "max-file": "5"}}
EOF
systemctl restart docker

# --- uv (runs the seed and training tools on the VM) ------------------------------------
if ! sudo -u "$RUN_USER" bash -lc 'command -v uv' > /dev/null 2>&1; then
  sudo -u "$RUN_USER" bash -lc 'curl -LsSf https://astral.sh/uv/install.sh | sh'
fi

# --- Instance firewall. Oracle's Ubuntu images ship iptables rules that reject everything but
# SSH, and ufw fights with them, so add ACCEPT rules ahead of the REJECT and persist them. ----
for port in 80 443; do
  iptables -C INPUT -p tcp --dport "$port" -j ACCEPT 2> /dev/null \
    || iptables -I INPUT 1 -p tcp --dport "$port" -j ACCEPT
done
netfilter-persistent save

dpkg-reconfigure -f noninteractive unattended-upgrades

# --- Directories and the nightly backup (02:00 IST = 20:30 UTC) --------------------------
install -d -o "$RUN_USER" -g "$RUN_USER" -m 0750 /var/backups/pbip
cat > /etc/systemd/system/pbip-backup.service <<EOF
[Unit]
Description=PBIP nightly database backup
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$REPO
ExecStart=/bin/bash -c 'set -a; . $REPO/infra/compose/.env; set +a; exec $REPO/infra/deploy/backup.sh /var/backups/pbip'
EOF
cat > /etc/systemd/system/pbip-backup.timer <<'EOF'
[Unit]
Description=Run the PBIP backup nightly

[Timer]
OnCalendar=*-*-* 20:30:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now pbip-backup.timer

echo "VM ready (arch: $(uname -m)). Log out and in again so '$RUN_USER' picks up the docker group."
echo "Next: infra/deploy/make-env.sh, then infra/deploy/deploy.sh (docs/ops/deployment.md)."
