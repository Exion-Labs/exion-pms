#!/usr/bin/env bash
# Shared server-side deploy script for Exion PMS (staging and production).
#
# Install on both staging and production as:
#   /usr/local/sbin/exion-deploy (owner root:root, mode 0755)
#
# Server-specific settings live in /etc/exion/deploy.env (mode 0600):
#   INSTALL_DIR=/opt/kamra
#   COMPOSE_PROJECT=kamra
#   SITE_NAME=pms-test.exionlabs.dev
#   HTTP_PUBLISH_PORT=8085
#   KAMRA_IMAGE=ghcr.io/exion-labs/exion-pms
#   FRAPPE_DOCKER_REF=5c39c58db29128e1a0029d0d92dd858cd23f1c67
#   MIN_FREE_GB=10
#   BACKUP_CMD=/usr/local/sbin/exion-backup
set -euo pipefail

SHA="${1:-}"
DIGEST="${2:-}"

die() { echo "error: $*" >&2; exit 1; }

# 1. Validate inputs strictly and acquire an exclusive lock.
[[ "$SHA" =~ ^[0-9a-f]{40}$ ]] || die "invalid commit SHA (expected 40 lowercase hex chars)"
[[ "$DIGEST" =~ ^sha256:[0-9a-f]{64}$ ]] || die "invalid image digest (expected sha256:<64 hex chars>)"

exec 9>/var/lock/exion-deploy.lock
flock -n 9 || die "another deployment is already in progress"

ENV_FILE="${EXION_DEPLOY_ENV:-/etc/exion/deploy.env}"
if [ -f "$ENV_FILE" ]; then
  # shellcheck source=/dev/null
  source "$ENV_FILE"
fi

INSTALL_DIR="${INSTALL_DIR:-/opt/kamra}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-kamra}"
KAMRA_IMAGE="${KAMRA_IMAGE:-ghcr.io/exion-labs/exion-pms}"
FRAPPE_DOCKER_REF="${FRAPPE_DOCKER_REF:-5c39c58db29128e1a0029d0d92dd858cd23f1c67}"
MIN_FREE_GB="${MIN_FREE_GB:-10}"
BACKUP_CMD="${BACKUP_CMD:-/usr/local/sbin/exion-backup}"
KAMRA_ENV="${INSTALL_DIR}/kamra.env"
FRAPPE_DOCKER_DIR="${INSTALL_DIR}/frappe_docker"
TAG="sha-${SHA}"
IMAGE_REF="${KAMRA_IMAGE}:${TAG}"

[ -f "$KAMRA_ENV" ] || die "missing ${KAMRA_ENV} (run one-time install.sh bootstrap first)"
SITE_NAME="${SITE_NAME:-$(sed -n 's/^FRAPPE_SITE_NAME_HEADER=//p' "$KAMRA_ENV" | head -1)}"
HTTP_PUBLISH_PORT="${HTTP_PUBLISH_PORT:-$(sed -n 's/^HTTP_PUBLISH_PORT=//p' "$KAMRA_ENV" | head -1)}"
HTTP_PUBLISH_PORT="${HTTP_PUBLISH_PORT:-8085}"
[ -n "$SITE_NAME" ] || die "SITE_NAME is not set"

compose() {
  docker compose --project-name "$COMPOSE_PROJECT" --env-file "$KAMRA_ENV" \
    -f "${FRAPPE_DOCKER_DIR}/compose.yaml" \
    -f "${FRAPPE_DOCKER_DIR}/overrides/compose.mariadb.yaml" \
    -f "${FRAPPE_DOCKER_DIR}/overrides/compose.redis.yaml" \
    -f "${FRAPPE_DOCKER_DIR}/overrides/compose.noproxy.yaml" "$@"
}

# 2. Check free disk space and record the currently running image ID.
FREE_GB="$(df -BG --output=avail / | tail -1 | tr -dc '0-9')"
if [ "${FREE_GB:-0}" -lt "$MIN_FREE_GB" ]; then
  die "insufficient disk space: ${FREE_GB} GB free, need at least ${MIN_FREE_GB} GB"
fi

PREV_CONTAINER="$(compose ps -q backend 2>/dev/null || true)"
PREV_IMAGE_ID=""
if [ -n "$PREV_CONTAINER" ]; then
  PREV_IMAGE_ID="$(docker inspect -f '{{.Image}}' "$PREV_CONTAINER" 2>/dev/null || true)"
fi
echo "Deploying ${IMAGE_REF} (approved digest: ${DIGEST})"
echo "Previously running backend image ID: ${PREV_IMAGE_ID:-none}"

# 3. Pull image by tag, confirm RepoDigests contains the approved digest, and pin local image ID.
docker pull --platform linux/amd64 "$IMAGE_REF"

DIGEST_MATCH="$(docker image inspect -f '{{range .RepoDigests}}{{println .}}{{end}}' "$IMAGE_REF" \
  | grep -Fx "${KAMRA_IMAGE}@${DIGEST}" || true)"
if [ -z "$DIGEST_MATCH" ]; then
  die "pulled image ${IMAGE_REF} does not match approved digest ${DIGEST}"
fi
EXPECTED_IMAGE_ID="$(docker image inspect -f '{{.Id}}' "$IMAGE_REF")"
echo "Verified local image ID: ${EXPECTED_IMAGE_ID}"

# 3b. Verify required upstream-blocking site config before backup or container changes.
DEPLOY_MODE="${EXION_DEPLOY_MODE:-deploy}"
check_upstream_config() {
  local raw
  if ! raw="$(compose exec -T backend bench --site "$SITE_NAME" show-config --format json 2>/dev/null)"; then
    echo "unable to read effective site config for ${SITE_NAME}"
    return 1
  fi
  python3 -c '
import json, sys
cfg = json.loads(sys.stdin.read())
cfg = next((v for v in cfg.values() if isinstance(v, dict) and "kamra_managed_updates" in v), cfg)
managed = str(cfg.get("kamra_managed_updates", "")).strip()
telemetry = str(cfg.get("kamra_telemetry", "")).strip()
errors = []
if managed != "1":
    got = managed or "<unset>"
    errors.append(f"kamra_managed_updates must be 1 (got {got})")
if telemetry != "0":
    got = telemetry or "<unset>"
    errors.append(f"kamra_telemetry must be 0 (got {got})")
if errors:
    print("; ".join(errors))
    sys.exit(1)
' <<< "$raw"
}

if ! cfg_err="$(check_upstream_config)"; then
  if [ "$DEPLOY_MODE" = "rollback" ]; then
    echo "warning: ${cfg_err} (continuing because mode=rollback)" >&2
  else
    die "refusing to deploy: ${cfg_err}"
  fi
fi

# 4. Run encrypted off-server backup before changing anything.
[ -x "$BACKUP_CMD" ] || die "backup command not found or not executable: ${BACKUP_CMD}"
echo "Running pre-deploy backup (${BACKUP_CMD})..."
"$BACKUP_CMD" || die "pre-deploy backup failed — aborting without touching containers"

# 5. Extract deploy/install.sh from the verified image and run update.
TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT
EXTRACTED_INSTALLER="${TMPDIR}/install.sh"

docker run --rm --platform linux/amd64 --entrypoint cat "$EXPECTED_IMAGE_ID" \
  /home/frappe/frappe-bench/apps/kamra/deploy/install.sh > "$EXTRACTED_INSTALLER"
chmod +x "$EXTRACTED_INSTALLER"
[ -s "$EXTRACTED_INSTALLER" ] || die "failed to extract deploy/install.sh from ${EXPECTED_IMAGE_ID}"

echo "Running extracted install.sh update..."
INSTALL_DIR="$INSTALL_DIR" \
FRAPPE_DOCKER_REF="$FRAPPE_DOCKER_REF" \
KAMRA_PULL=1 \
KAMRA_PULL_FALLBACK=0 \
KAMRA_IMAGE="$KAMRA_IMAGE" \
KAMRA_TAG="$TAG" \
bash "$EXTRACTED_INSTALLER" update

# 6. Verify all app containers run EXPECTED_IMAGE_ID, stamp kamra_build, check workers & HTTP 200.
APP_SERVICES=(backend frontend websocket queue-short queue-long scheduler)
for svc in "${APP_SERVICES[@]}"; do
  cid="$(compose ps -q "$svc" 2>/dev/null || true)"
  [ -n "$cid" ] || die "service ${svc} is not running"
  status="$(docker inspect -f '{{.State.Status}}' "$cid")"
  [ "$status" = "running" ] || die "service ${svc} status is ${status} (expected running)"
  actual_id="$(docker inspect -f '{{.Image}}' "$cid")"
  if [ "$actual_id" != "$EXPECTED_IMAGE_ID" ]; then
    die "image mismatch on ${svc}: got ${actual_id}, expected ${EXPECTED_IMAGE_ID}"
  fi
done
echo "All app services verified on ${EXPECTED_IMAGE_ID}"

SHORT_SHA="${SHA:0:7}"
compose exec -T backend bench --site all set-config kamra_build "$SHORT_SHA"

check_local_http() {
  local path="$1"
  local url="http://127.0.0.1:${HTTP_PUBLISH_PORT}${path}"
  local code="000"
  for _ in $(seq 1 24); do
    code="$(curl -sS -o /dev/null -w '%{http_code}' -H "Host: ${SITE_NAME}" --max-time 10 "$url" || echo "000")"
    if [ "$code" = "200" ]; then
      echo "OK local check: ${path} -> HTTP 200"
      return 0
    fi
    sleep 5
  done
  die "local check failed for ${url} (last HTTP ${code})"
}

check_local_http "/api/method/ping"
check_local_http "/kamra"

# 7. Keep the current image and the 2 previous images of KAMRA_IMAGE; remove older ones.
echo "Pruning older ${KAMRA_IMAGE} images (keeping 3 newest)..."
mapfile -t ALL_IMAGES < <(docker images "$KAMRA_IMAGE" --format '{{.CreatedAt}}|{{.ID}}' \
  | sort -r | awk -F'|' '!seen[$2]++ {print $2}')
if [ "${#ALL_IMAGES[@]}" -gt 3 ]; then
  for old_id in "${ALL_IMAGES[@]:3}"; do
    if [ "$old_id" != "$EXPECTED_IMAGE_ID" ] && [ "$old_id" != "$PREV_IMAGE_ID" ]; then
      docker image rm "$old_id" >/dev/null 2>&1 || true
    fi
  done
fi

echo "Deploy complete: ${SITE_NAME} running ${IMAGE_REF} (${SHORT_SHA}, ${EXPECTED_IMAGE_ID})"
