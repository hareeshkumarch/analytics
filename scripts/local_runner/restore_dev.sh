#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

BACKUP_DIR="${1:?Usage: restore_dev.sh <backup_dir>}"
test -f "$BACKUP_DIR/db.dump" || { echo "Missing $BACKUP_DIR/db.dump" >&2; exit 1; }

docker compose exec -T postgres pg_restore -U postgres -d analytics_poc \
  --clean --if-exists --single-transaction --no-owner < "$BACKUP_DIR/db.dump"

if [ -f "$BACKUP_DIR/artifacts.tar.gz" ]; then
  docker compose exec -T api tar -xzf - -C /data/artifacts < "$BACKUP_DIR/artifacts.tar.gz"
fi

docker compose exec -T api python -m app.jobs.reconcile

echo "Restored from $BACKUP_DIR. Restart the api and worker so they reload state: docker compose restart api worker"
