#!/usr/bin/env bash
# Starts the backend for the browser journeys with a temporary data directory.
# It serves the built client from web/dist, so build the client first. The second
# argument is the instant at which the server starts to count its time.
set -euo pipefail

port="$1"
export JOURNEY_NOW="$2"
manage="$(cd "$(dirname "$0")" && pwd)/manage.py"
data_dir="$(mktemp -d)"
trap 'rm -rf "$data_dir"' EXIT

cd "$(dirname "$0")/../../../backend"
export SECRET_KEY=journeys-only-not-a-real-secret
export TUXEDO_ENV_FILE=/dev/null
export TUXEDO_DATA_DIR="$data_dir"
export DEBUG=False
export TUXEDO_AUTH_THROTTLE=1000/m
export DJANGO_SUPERUSER_USERNAME=journey
export DJANGO_SUPERUSER_PASSWORD=journey-passphrase-42
export DJANGO_SUPERUSER_EMAIL=journey@example.test

uv run python -B "$manage" migrate --noinput >/dev/null
uv run python -B "$manage" createsuperuser --noinput >/dev/null
uv run python -B "$manage" runserver "127.0.0.1:${port}" --noreload --nothreading
