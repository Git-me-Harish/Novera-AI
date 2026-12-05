#!/bin/bash
# =============================================================================
# Novera AI — production entrypoint (Render and any single-container host)
#
#   1. Check the data directory is writable (uploads live there).
#   2. Wait for PostgreSQL (max 60 s).
#   3. Run Alembic migrations. A failed migration stops the deploy: starting
#      the app on a half-migrated schema corrupts data quietly, and the host
#      keeps the previous version running when the new one never turns healthy.
#   4. Start the document worker, restarted if it exits. It runs in this
#      container because it reads the uploaded files from the same disk, and a
#      Render disk attaches to one service only. RUN_DOCUMENT_WORKER=false
#      turns it off once uploads move to object storage and it runs separately.
#   5. Start Gunicorn with Uvicorn workers in the foreground.
#
# Environment: DATABASE_URL, PORT, WEB_CONCURRENCY, GUNICORN_TIMEOUT,
#              RUN_DOCUMENT_WORKER, UPLOAD_DIR, PROCESSED_DIR.
# =============================================================================
set -euo pipefail
cd /app

# ── 0. Drop root ─────────────────────────────────────────────────────────────
# The container starts as root only so a freshly attached disk (owned by root)
# can be handed to the app user; everything below runs as `novera`.
if [ "$(id -u)" = "0" ]; then
    mkdir -p /app/data /app/logs
    as_app() { setpriv --reuid=novera --regid=novera --init-groups "$@"; }
    # Owner alone is not enough: directories can arrive read-only too.
    if [ -n "$(find /app/data /app/logs \( ! -user novera -o \( -type d ! -perm -u+w \) \) -print -quit)" ] \
        || ! as_app test -w /app/data; then
        echo "Repairing ownership and permissions of /app/data"
        chown -R novera:novera /app/data /app/logs
        chmod -R u+rwX /app/data /app/logs
    fi
    # HOME must follow the user: libraries read ~/.postgresql, ~/.cache, etc.
    exec env HOME=/app USER=novera LOGNAME=novera \
        setpriv --reuid=novera --regid=novera --init-groups bash "$0" "$@"
fi

echo "Starting Novera AI $(date -u '+%Y-%m-%d %H:%M:%S UTC') as $(id -un)"

# ── 1. Data directory ────────────────────────────────────────────────────────
UPLOAD_DIR="${UPLOAD_DIR:-./data/uploads}"
PROCESSED_DIR="${PROCESSED_DIR:-./data/processed}"
mkdir -p "$UPLOAD_DIR/branding" "$PROCESSED_DIR" logs 2>/dev/null || true
if ! touch "$UPLOAD_DIR/.write-test" 2>/dev/null; then
    echo "ERROR: $UPLOAD_DIR is not writable by $(id -un). Uploads would fail."
    echo "       Check the persistent disk mount path and its permissions."
    exit 1
fi
rm -f "$UPLOAD_DIR/.write-test"

# ── 2. PostgreSQL ────────────────────────────────────────────────────────────
echo "Waiting for PostgreSQL..."
attempt=0
until python - <<'PYEOF'
import sys
from sqlalchemy import create_engine, text
from app.core.config import settings
try:
    with create_engine(settings.sync_database_url, pool_pre_ping=True).connect() as conn:
        conn.execute(text("SELECT 1"))
except Exception as exc:  # never print the URL: it carries the password
    print(f"  not ready: {type(exc).__name__}", file=sys.stderr)
    sys.exit(1)
PYEOF
do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ]; then
        echo "ERROR: PostgreSQL not reachable after 60 seconds."
        exit 1
    fi
    sleep 2
done
echo "PostgreSQL is ready"

# ── 3. Migrations ────────────────────────────────────────────────────────────
echo "Running migrations..."
alembic -c /app/alembic.ini upgrade heads
echo "Migrations complete"

# ── 4. Document worker ───────────────────────────────────────────────────────
if [ "${RUN_DOCUMENT_WORKER:-true}" = "true" ]; then
    (
        while true; do
            python -m app.workers.document_worker || true
            echo "Document worker exited; restarting in 5 s"
            sleep 5
        done
    ) &
    echo "Document worker started"
fi

# ── 5. Web server ────────────────────────────────────────────────────────────
echo "Launching Gunicorn: ${WEB_CONCURRENCY:-2} workers on port ${PORT:-8000}"
exec gunicorn app.main:app \
    --worker-class uvicorn.workers.UvicornWorker \
    --workers "${WEB_CONCURRENCY:-2}" \
    --bind "0.0.0.0:${PORT:-8000}" \
    --timeout "${GUNICORN_TIMEOUT:-120}" \
    --graceful-timeout 30 \
    --keep-alive 5 \
    --log-level info \
    --access-logfile - \
    --error-logfile -
