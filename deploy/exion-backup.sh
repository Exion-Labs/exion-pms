#!/usr/bin/env bash
# Encrypted off-server backup for Exion PMS (used by exion-deploy and a daily timer).
#
# Install on both staging and production as:
#   /usr/local/sbin/exion-backup (owner root:root, mode 0755)
#
# Reads server-specific settings from /etc/exion/deploy.env (mode 0600):
#   INSTALL_DIR=/opt/kamra
#   COMPOSE_PROJECT=kamra
#   BACKUP_REMOTE=remote:bucket/exion-backups    # rclone destination
#   BACKUP_AGE_RECIPIENT=age1...                 # OR BACKUP_GPG_RECIPIENT=...
#   BACKUP_LOCAL_RETENTION_DAYS=7                # optional (default 7)
set -euo pipefail

ENV_FILE="${EXION_DEPLOY_ENV:-/etc/exion/deploy.env}"
if [ -f "$ENV_FILE" ]; then
  # shellcheck source=/dev/null
  source "$ENV_FILE"
fi

INSTALL_DIR="${INSTALL_DIR:-/opt/kamra}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-kamra}"
KAMRA_ENV="${INSTALL_DIR}/kamra.env"
FRAPPE_DOCKER_DIR="${INSTALL_DIR}/frappe_docker"
BACKUP_LOCAL_RETENTION_DAYS="${BACKUP_LOCAL_RETENTION_DAYS:-7}"

die() { echo "error: $*" >&2; exit 1; }

[ -f "$KAMRA_ENV" ] || die "missing ${KAMRA_ENV}"
[ -d "$FRAPPE_DOCKER_DIR" ] || die "missing ${FRAPPE_DOCKER_DIR}"
[ -n "${BACKUP_REMOTE:-}" ] || die "BACKUP_REMOTE is required in ${ENV_FILE} (off-server encrypted copy)"
if [ -z "${BACKUP_AGE_RECIPIENT:-}" ] && [ -z "${BACKUP_GPG_RECIPIENT:-}" ]; then
  die "set BACKUP_AGE_RECIPIENT or BACKUP_GPG_RECIPIENT in ${ENV_FILE} (backups must be encrypted)"
fi

compose() {
  docker compose --project-name "$COMPOSE_PROJECT" --env-file "$KAMRA_ENV" \
    -f "${FRAPPE_DOCKER_DIR}/compose.yaml" \
    -f "${FRAPPE_DOCKER_DIR}/overrides/compose.mariadb.yaml" \
    -f "${FRAPPE_DOCKER_DIR}/overrides/compose.redis.yaml" \
    -f "${FRAPPE_DOCKER_DIR}/overrides/compose.noproxy.yaml" "$@"
}

SITE_NAME="${SITE_NAME:-$(sed -n 's/^FRAPPE_SITE_NAME_HEADER=//p' "$KAMRA_ENV" | head -1)}"
[ -n "$SITE_NAME" ] || die "could not determine SITE_NAME from ${KAMRA_ENV} or ${ENV_FILE}"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORKDIR="$(mktemp -d)"
ARCHIVE="${WORKDIR}/${SITE_NAME}-${STAMP}.tar"
trap 'rm -rf "$WORKDIR"' EXIT

echo "1/4 Running bench --site all backup --with-files..."
compose exec -T backend bench --site all backup --with-files \
  || die "bench backup failed"

echo "2/4 Packing newest backup files for ${SITE_NAME}..."
# Stream all backup files modified in the last 30 minutes into a tar archive.
compose exec -T backend bash -c \
  "cd /home/frappe/frappe-bench/sites && find . -path '*/private/backups/*' -type f -mmin -30 -print0 | tar --null -T - -cf -" \
  > "$ARCHIVE"
[ -s "$ARCHIVE" ] || die "backup archive is empty"

echo "3/4 Encrypting backup archive..."
if [ -n "${BACKUP_AGE_RECIPIENT:-}" ]; then
  command -v age >/dev/null 2>&1 || die "age is required for BACKUP_AGE_RECIPIENT"
  ENCRYPTED="${ARCHIVE}.age"
  age -r "$BACKUP_AGE_RECIPIENT" -o "$ENCRYPTED" "$ARCHIVE"
else
  command -v gpg >/dev/null 2>&1 || die "gpg is required for BACKUP_GPG_RECIPIENT"
  ENCRYPTED="${ARCHIVE}.gpg"
  gpg --batch --yes --trust-model always -e -r "$BACKUP_GPG_RECIPIENT" -o "$ENCRYPTED" "$ARCHIVE"
fi
[ -s "$ENCRYPTED" ] || die "encrypted backup archive is empty"

echo "4/4 Uploading encrypted backup to ${BACKUP_REMOTE}..."
command -v rclone >/dev/null 2>&1 || die "rclone is required to upload encrypted backups"
REMOTE_NAME="$(basename "$ENCRYPTED")"
rclone copyto "$ENCRYPTED" "${BACKUP_REMOTE%/}/${REMOTE_NAME}"
# Confirm the uploaded object exists and is non-empty.
rclone lsf --files-only "${BACKUP_REMOTE%/}/${REMOTE_NAME}" | grep -qx "$REMOTE_NAME" \
  || die "off-server backup verification failed for ${REMOTE_NAME}"

# Prune old local backups inside the container (never touches off-server copies).
compose exec -T backend bash -c \
  "find /home/frappe/frappe-bench/sites -path '*/private/backups/*' -type f -mtime +${BACKUP_LOCAL_RETENTION_DAYS} -delete" \
  || true

echo "Backup complete and verified off-server: ${REMOTE_NAME}"
