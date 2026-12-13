# The backend image for hosted installations (step 8.1, ADR-055).
# Build from the repository root:
#   docker build -f deploy/images/backend/Dockerfile -t acpos-backend:<version> .
# Installs exactly requirements.lock (checksums required), runs as a non-root user, and
# reads every setting from the environment (config/settings/production.py).
ARG PYTHON_IMAGE=python:3.12.16-slim-trixie
FROM ${PYTHON_IMAGE}

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production

# pg_dump and pg_restore 18 for the nightly backup and its restore check (step 8.6): from
# PostgreSQL's own Debian repository, since Debian's client is older than the server.
RUN apt-get update     && apt-get install -y --no-install-recommends ca-certificates postgresql-common     && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y     && apt-get install -y --no-install-recommends postgresql-client-18     && rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 10001 acpos \
    && useradd --system --uid 10001 --gid acpos --no-create-home --shell /usr/sbin/nologin acpos

WORKDIR /app/backend
COPY backend/requirements.lock ./requirements.lock
RUN pip install --require-hashes --only-binary=:all: -r requirements.lock

COPY contracts /app/contracts
COPY backend /app/backend
COPY deploy/images/backend/gunicorn.conf.py deploy/images/backend/healthcheck.py /app/
# Byte-compile once at build time: the container's file system is read-only at run time.
RUN python -m compileall -q /app/backend \
    && chown -R root:root /app && chmod -R a+rX,go-w /app

USER acpos
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "/app/healthcheck.py"]
CMD ["gunicorn", "--config", "/app/gunicorn.conf.py", "config.wsgi:application"]
