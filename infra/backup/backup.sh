#!/bin/sh
set -eu
umask 077

BACKUPS=/backups
FAILED=/tmp/backup-failed
RETRY_SECONDS=900

take() {
  folder="$BACKUPS/$1-$(date -u +%Y%m%d-%H%M%S)"
  partial="$folder.partial"
  mkdir -p "$partial" &&
    pg_dump -Fc -f "$partial/db.dump" &&
    tar -czf "$partial/artifacts.tar.gz" -C /data/artifacts . &&
    printf '%s\n' "$STITCH_VERSION" > "$partial/version" &&
    (cd "$partial" && sha256sum db.dump artifacts.tar.gz version > SHA256SUMS) &&
    chown -R "$(stat -c %u:%g "$BACKUPS")" "$partial" &&
    mv "$partial" "$folder" &&
    basename "$folder"
}

forget_old() {
  kept=0
  for folder in $(ls -1dr "$BACKUPS"/daily-*); do
    case "$folder" in
      *.partial)
        rm -r -- "$folder"
        continue
        ;;
    esac
    kept=$((kept + 1))
    [ "$kept" -le "$BACKUP_KEEP_DAYS" ] || rm -r -- "$folder"
  done
}

seconds_to_next() {
  now="$(date -u +%s)"
  next=$((now / 86400 * 86400 + BACKUP_HOUR_UTC * 3600))
  [ "$next" -gt "$now" ] || next=$((next + 86400))
  echo $((next - now))
}

pause() {
  sleep "$1" &
  wait $!
}

schedule() {
  trap 'exit 0' TERM INT
  rm -f "$FAILED"
  while true; do
    pause "$(seconds_to_next)"
    until name="$(take daily)"; do
      touch "$FAILED"
      echo "Backup failed. Trying again in $((RETRY_SECONDS / 60)) minutes." >&2
      pause "$RETRY_SECONDS"
    done
    rm -f "$FAILED"
    forget_old
    echo "Backup saved: $name"
  done
}

case "$1" in
  schedule) schedule ;;
  take) take "$2" ;;
esac
