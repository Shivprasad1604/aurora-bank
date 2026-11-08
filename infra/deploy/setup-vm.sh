#!/usr/bin/env bash
# One-time setup of the PBIP VM (SPEC §24): Ubuntu 24.04 LTS, 4 vCPU / 16 GB, a DNS name.
#
#   sudo PBIP_DOMAIN=bank.example.com ACME_EMAIL=ops@example.com bash setup-vm.sh
#
# Installs Docker Engine + compose plugin (official repo), rclone, a firewall (22/80/443 only),
# unattended security upgrades, a `pbip` deploy user, /opt/pbip, and the nightly backup timer.
# Caddy runs as a container (docker-compose.prod.yml) and obtains TLS certificates itself.
# Idempotent: safe to re-run.
set -euo pipefail

: "${PBIP_DOMAIN:?set PBIP_DOMAIN (DNS A records for it and auth./grafana./mail. must point here)}"
: "${ACME_EMAIL:?set ACME_EMAIL for certificate notices}"

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq ca-certificates curl gnupg ufw unattended-upgrades rclone gettext-base

# --- Docker Engine (official repository) -------------------------------------------------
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

# Container logs: rotate so a noisy service cannot fill the disk.
cat > /etc/docker/daemon.json <<'EOF'
{"log-driver": "json-file", "log-opts": {"max-size": "50m", "max-file": "5"}}
EOF
systemctl restart docker

# --- cosign (verifies signed images before deploy) ---------------------------------------
if ! command -v cosign > /dev/null; then
  curl -fsSL -o /usr/local/bin/cosign \
    "https://github.com/sigstore/cosign/releases/download/v2.4.1/cosign-linux-$(dpkg --print-architecture)"
  chmod +x /usr/local/bin/cosign
fi

# --- Firewall: SSH + HTTP(S) only. Postgres, Redis and the services are never exposed. -----
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

# --- Automatic security updates -----------------------------------------------------------
dpkg-reconfigure -f noninteractive unattended-upgrades

# --- Deploy user and directories ----------------------------------------------------------
id pbip > /dev/null 2>&1 || useradd --create-home --shell /bin/bash pbip
usermod -aG docker pbip
install -d -o pbip -g pbip -m 0750 /opt/pbip /var/backups/pbip
if [[ ! -f /opt/pbip/.env ]]; then
  install -o pbip -g pbip -m 0600 /dev/null /opt/pbip/.env
  echo "Created empty /opt/pbip/.env — fill it from infra/compose/.env.example with production"
  echo "secrets (ENV=prod, PBIP_DOMAIN=$PBIP_DOMAIN, ACME_EMAIL=$ACME_EMAIL, GHCR_OWNER, PBIP_TAG, ...)."
fi

# --- Nightly backup at 02:00 IST (20:30 UTC) ----------------------------------------------
cat > /etc/systemd/system/pbip-backup.service <<'EOF'
[Unit]
Description=PBIP nightly database backup
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
User=pbip
EnvironmentFile=/opt/pbip/.env
WorkingDirectory=/opt/pbip
ExecStart=/opt/pbip/infra/deploy/backup.sh /var/backups/pbip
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

echo "VM ready. Next: deploy with the GitHub 'deploy' workflow (docs/ops/deployment.md)."
