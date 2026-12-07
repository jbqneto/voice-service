#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ -f .env ]]; then echo 'Existing .env preserved. Edit SECURE_COOKIE=false for local HTTP only.'; exit 0; fi
umask 077
cp .env.example .env
sed -i "s/^ADMIN_USERNAME=.*/ADMIN_USERNAME=neto/; s/^ADMIN_PASSWORD=.*/ADMIN_PASSWORD=$(openssl rand -hex 24)/; s/^ADMIN_API_KEY=.*/ADMIN_API_KEY=$(openssl rand -hex 32)/; s/^SECURE_COOKIE=.*/SECURE_COOKIE=false/" .env
chmod 600 .env
printf 'Created .env. Open it locally to read your login credentials. Do not commit it.\n'
