#!/usr/bin/env bash
set -Eeuo pipefail
: "${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in the deployment environment}"
: "${BACKUP_DIR:=/var/backups/menmozhi-retail}"
: "${COMPOSE_FILE:=docker-compose.yml}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
docker compose -f "$COMPOSE_FILE" exec -T db sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" pg_dump -U menmozhi -d menmozhi_retail -Fc' > "$BACKUP_DIR/postgres-$STAMP.dump"
docker compose -f "$COMPOSE_FILE" exec -T api tar -czf - -C /app/uploads . > "$BACKUP_DIR/uploads-$STAMP.tar.gz"
docker compose -f "$COMPOSE_FILE" exec -T valkey sh -c 'valkey-cli BGSAVE >/dev/null; while [ "$(valkey-cli INFO persistence | tr -d "\r" | grep "^rdb_bgsave_in_progress:" | cut -d: -f2)" = "1" ]; do sleep 1; done'
docker compose -f "$COMPOSE_FILE" cp valkey:/data/appendonlydir "$BACKUP_DIR/valkey-aof-$STAMP"
docker compose -f "$COMPOSE_FILE" cp valkey:/data/dump.rdb "$BACKUP_DIR/dump-$STAMP.rdb" || true
sha256sum "$BACKUP_DIR"/postgres-"$STAMP".dump "$BACKUP_DIR"/uploads-"$STAMP".tar.gz > "$BACKUP_DIR/SHA256SUMS-$STAMP"
echo "Backup created: $STAMP"
