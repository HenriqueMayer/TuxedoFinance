#!/usr/bin/env bash
# Starts one backend for each worker of the browser journeys, each with its own
# temporary database. They serve the built client from web/dist, so build the
# client first. Arguments: the first port, the number of servers, and the instant
# at which the servers start to count their time.
set -euo pipefail

first="$1"
count="$2"
export JOURNEY_NOW="$3"
manage="$(cd "$(dirname "$0")" && pwd)/manage.py"
data="$(mktemp -d)"
trap 'kill $(jobs -p) 2>/dev/null || true; wait; rm -rf "$data"' EXIT
trap 'exit 0' INT TERM

cd "$(dirname "$0")/../../../backend"
export SECRET_KEY=journeys-only-not-a-real-secret
export TUXEDO_ENV_FILE=/dev/null
export DEBUG=False
export TUXEDO_AUTH_THROTTLE=1000/m
export ALLOW_SIGNUPS=True
# A bank that does not exist: it calls nothing. Pluggy is here for its form:
# no journey connects with it, so nothing calls outside.
export TUXEDO_BANK_SERVICES=invented,pluggy
export TUXEDO_KEY_FILE="$data/secrets.key"
export DJANGO_SUPERUSER_USERNAME=journey
export DJANGO_SUPERUSER_PASSWORD=journey-passphrase-42
export DJANGO_SUPERUSER_EMAIL=journey@example.test

# The database is prepared once, and each server gets a copy.
export TUXEDO_DATA_DIR="$data/new"
uv run python -B "$manage" migrate --noinput >/dev/null
uv run python -B "$manage" createsuperuser --noinput >/dev/null

# The last port answers last: Playwright waits for it.
for ((worker = 0; worker < count; worker++)); do
  port=$((first + worker))
  if ((worker == count - 1)); then
    for ((ready = first; ready < port; ready++)); do
      curl --silent --fail --output /dev/null --retry 60 --retry-delay 1 --retry-all-errors \
        "http://127.0.0.1:${ready}/api/health"
    done
  fi
  cp -r "$data/new" "$data/$port"
  TUXEDO_DATA_DIR="$data/$port" TUXEDO_BACKUP_DIR="$data/$port/backups" uv run python -B "$manage" runserver "127.0.0.1:${port}" \
    --noreload --nothreading &
done
wait
