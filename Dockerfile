# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# One image: the built React client and the Django backend that serves it.

FROM node:22-bookworm-slim@sha256:c88745c2d38bc82ba20d2bdfdb18423b1d2b8968dbcfc6dbae140044ed14b31e AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.12.9@sha256:8b940d3a9d65bed080436972241af2e21c84b5e8c9193f7014ed71479ee795ff AS uv

# Alpine 3.25 has a SQLite library with the correction of the WAL mode (3.51.3).
FROM python:3.12-alpine3.25@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-dev
COPY backend/ ./
COPY --from=web /src/web/dist /app/client
# Ready before the first request: each file of the client also compressed, and
# the Python code compiled. The user of the image cannot write either of them.
RUN .venv/bin/python -m whitenoise.compress --quiet client \
    && .venv/bin/python -m compileall -q -j 0 --invalidation-mode unchecked-hash .

FROM python:3.12-alpine3.25@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc AS runtime
ARG VERSION=development
ARG REVISION=unknown
LABEL org.opencontainers.image.source="https://github.com/HenriqueMayer/TuxedoFinance" \
      org.opencontainers.image.licenses="PolyForm-Noncommercial-1.0.0" \
      org.opencontainers.image.version="$VERSION" \
      org.opencontainers.image.revision="$REVISION"
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    TUXEDO_DATA_DIR=/data TUXEDO_KEY_FILE=/keys/secrets.key TUXEDO_BACKUP_DIR=/backups TUXEDO_CLIENT_DIR=/app/client TUXEDO_ENV_FILE=/dev/null \
    DEBUG=False HTTPS=False
WORKDIR /app
COPY --from=build /app /app
RUN addgroup -g 10001 tuxedo && adduser -u 10001 -G tuxedo -H -D tuxedo \
    && mkdir /data /keys /backups && chown tuxedo:tuxedo /data /keys /backups && chmod 700 /data /keys /backups
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "healthcheck.py"]
# Make a backup when an update changes the database, apply migrations, then serve. SQLite in WAL mode supports the two workers.
# The control socket of gunicorn is off: the user of the image has no home
# folder to hold it, and nothing in the image uses it.
CMD ["sh", "-c", "python manage.py backup --before-update && python manage.py migrate --noinput && exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --no-control-socket"]
