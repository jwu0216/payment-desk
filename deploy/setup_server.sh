#!/bin/bash
# Prepare the server and start the demo. AWS runs this once, when the server is new:
#
#     ORIGIN_SECRET=... deploy/setup_server.sh
#
# Run it again without ORIGIN_SECRET to update to the newest version. It keeps the
# passwords. It also loads the sample month again, like the nightly reset.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! docker compose version >/dev/null 2>&1; then
    apt-get update -q
    DEBIAN_FRONTEND=noninteractive apt-get install -qy docker.io docker-compose-v2
fi

# With 1 GB of memory, some room on the disk avoids a crash in a busy moment.
if [ ! -f /swapfile ]; then
    fallocate -l 1G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    echo "/swapfile none swap sw 0 0" >> /etc/fstab
    swapon /swapfile
fi

# Ubuntu installs security updates by itself. Some need a restart: do that at night.
cat > /etc/apt/apt.conf.d/60payment-desk <<'SETTINGS'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "08:30";
SETTINGS

# The passwords are made here and never leave the server.
if [ ! -f .env ]; then
    : "${ORIGIN_SECRET:?must be set the first time}"
    (
        umask 077 # only root can read the file
        cat > .env <<SETTINGS
COMPOSE_FILE=compose.yaml:compose.server.yaml
OWNER_PASSWORD=$(openssl rand -hex 24)
WEB_PASSWORD=$(openssl rand -hex 24)
ORIGIN_SECRET=$ORIGIN_SECRET
SETTINGS
    )
fi
unset ORIGIN_SECRET # from here on, the one in .env counts

git pull --ff-only || echo "Could not get newer files. Using the ones already here."
docker compose pull --quiet
docker compose up --detach --remove-orphans
docker image prune --force
