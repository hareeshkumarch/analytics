#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."

BACKUP_DIR="${1:-./backups/$(date +%Y%m%d_%H%M%S)}"
mkdir -p "$BACKUP_DIR"

docker compose exec -T postgres pg_dump -U postgres -Fc analytics_poc > "$BACKUP_DIR/db.dump"

docker compose exec -T api tar -czf - -C /data/artifacts . > "$BACKUP_DIR/artifacts.tar.gz"

echo "Backup created at $BACKUP_DIR"
