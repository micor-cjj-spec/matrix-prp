#!/usr/bin/env bash
# Disposable GitHub Actions / staging CI runner ONLY.
# Never point it at production PRP and never use real user data.
set -euo pipefail
cd "$(dirname "$0")"
if [[ "${GITHUB_ACTIONS:-}" != "true" || "${RUNNER_TEMP:-}" == "" ]]; then
  echo "This destructive test (removes its OWN disposable volumes) is only for a GitHub Actions temporary runner." >&2
  exit 2
fi
mode="${1:-}"
if [[ $# -gt 1 || ( -n "$mode" && "$mode" != "--review-archive" ) ]]; then
  echo "Unsupported disposable smoke mode" >&2
  exit 2
fi
project="prp-mcp-stage-ci"
umask 077
compose=(docker compose --project-name "$project" --env-file .env -f compose.yaml)
if [[ "$mode" == "--review-archive" ]]; then
  # Same GitHub-hosted OCI job, exact checkout and current exported archives.
  # Never accept caller-supplied paths, image tags, Docker endpoint or stage secrets.
  [[ "${RUNNER_OS:-}" == Linux && "${GITHUB_REPOSITORY:-}" == micor-cjj-spec/matrix-prp &&
     "${GITHUB_RUN_ID:-}" =~ ^[1-9][0-9]*$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[1-9][0-9]*$ &&
     -z "${DOCKER_HOST:-}" && -z "${DOCKER_CONTEXT:-}" ]] || exit 2
  if env | cut -d= -f1 | grep -Eq '^(PRP_STAGE_|COMPOSE_)'; then
    echo "Inherited Compose/staging settings are forbidden" >&2
    exit 2
  fi
  project="prp-mcp-oci-ci-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
  [[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$project")" &&
     -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$project")" &&
     -z "$(docker network ls -q --filter "label=com.docker.compose.project=$project")" ]] || exit 2
  [[ ! -e .env && ! -L .env ]] || exit 2
  ids="$(python3 ../../scripts/review_oci_runtime.py prepare)"
  read -r expected_api expected_web <<< "$ids"
  [[ "$expected_api" =~ ^sha256:[0-9a-f]{64}$ && "$expected_web" =~ ^sha256:[0-9a-f]{64}$ ]] || exit 2
  revision="$(git rev-parse HEAD)"
  api="prp-mcp-review-api-ci-only:${revision:0:12}"
  web="prp-mcp-review-web-ci-only:${revision:0:12}"
  archive="$RUNNER_TEMP/prp-reviewed-oci-images"
  evidence="$RUNNER_TEMP/prp-reviewed-oci-runtime"
  # Remove only these exact reviewed tags; never force-delete other images.
  test "$(docker image inspect -f '{{.Id}}' "$api")" = "$expected_api"
  test "$(docker image inspect -f '{{.Id}}' "$web")" = "$expected_web"
  docker image rm "$api" "$web" >/dev/null
  if docker image inspect "$api" >/dev/null 2>&1 || docker image inspect "$web" >/dev/null 2>&1; then
    exit 2
  fi
  docker load --input "$archive/backend-image.tar.gz" >/dev/null
  docker load --input "$archive/web-image.tar.gz" >/dev/null
  test "$(docker image inspect -f '{{.Id}}' "$api")" = "$expected_api"
  test "$(docker image inspect -f '{{.Id}}' "$web")" = "$expected_web"
  for image in "$api" "$web"; do
    test "$(docker image inspect -f '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image")" = "$revision"
    test "$(docker image inspect -f '{{ index .Config.Labels "prp.release-authorized" }}' "$image")" = false
  done
  cat > "$evidence/images.yaml" <<EOF
services:
  backend:
    image: $api
    pull_policy: never
  gateway:
    image: $web
    pull_policy: never
EOF
  compose=(docker compose --project-name "$project" --env-file .env -f compose.yaml -f "$evidence/images.yaml")
fi
python3 prepare_env.py --stage-host prp-test.micor.top --auth-host auth-test.micor.top
python3 check_env.py --env-file .env
cleanup() {
  "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
  rm -f .env
}
trap cleanup EXIT

if [[ "$mode" == "--review-archive" ]]; then
  # No backend or gateway build or pull is permitted in this mode.
  "${compose[@]}" up -d --no-build
else
  # Build actual PRP Java 21 JAR and /prp/ SPA from the selected PR commit.
  BUILDKIT_PROGRESS=plain bash ci_retry_maven_build.sh OCI "${compose[@]}" build backend
  "${compose[@]}" build gateway
  "${compose[@]}" up -d
fi

capture_runtime() {
  local dest="$1" service container
  {
    date +%s
    for service in backend gateway mysql; do
      container="$("${compose[@]}" ps -q "$service")"
      [[ "$container" =~ ^[0-9a-f]{64}$ ]] || return 1
      printf '%s ' "$service"
      docker inspect --type container -f '{{.Id}} {{.Image}} {{.State.Running}}' "$container"
    done
  } > "$dest"
}

healthy=0
for attempt in $(seq 1 75); do
  if curl -fsS -H 'Host: prp-test.micor.top'       http://127.0.0.1:18081/api/health >/dev/null 2>&1; then
    healthy=1
    break
  fi
  sleep 3
done
if [[ "$healthy" != 1 ]]; then
  echo "PRP staging failed health. Only masked, recent staging container status follows." >&2
  "${compose[@]}" ps >&2
  exit 1
fi
if [[ "$mode" == "--review-archive" ]]; then
  capture_runtime "$evidence/before.txt"
  curl -fsS -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/api/health >/dev/null
fi
echo 'Stage health: PASS'
if ! curl -fsS -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/prp/ >/dev/null; then
  echo 'Stage Web: FAILED to serve /prp/' >&2
  exit 1
fi
echo 'Stage Web: PASS'

# Check the immutable, hash-verified migration registry before asserting schema.
# Never silently accept a newer DB version not present in the reviewed manifest.
node ../../scripts/verify-db-migrations.mjs
expected_version=$(node -p "Math.max(...require('../migration-policy.json').rules.map(r => r.version))")
if [[ ! "$expected_version" =~ ^[0-9]+$ ]]; then
  echo 'Stage Flyway migration manifest is invalid' >&2
  exit 1
fi
# Fresh database must contain all approved MCP migration tables, not production data.
schema=$( "${compose[@]}" exec -T mysql sh -c \
  'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -N -B matrix_prp_mcp_stage -e "SELECT version FROM flyway_schema_history WHERE success=1 ORDER BY installed_rank DESC LIMIT 1;"')
if [[ "$schema" != "$expected_version" ]]; then
  echo "Stage Flyway expected approved version $expected_version, got version: $schema" >&2
  exit 1
fi
echo "Stage Flyway: PASS approved version $expected_version"
tables=$( "${compose[@]}" exec -T mysql sh -c \
  'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -N -B matrix_prp_mcp_stage -e "SHOW TABLES LIKE '\''prp_mcp_%'\'';"')
for expected in prp_mcp_client_grants prp_mcp_identity_links prp_mcp_link_tickets prp_mcp_write_drafts prp_mcp_pairing_grant_leases; do
  if ! grep -q "^${expected}$" <<< "$tables"; then
    echo "Stage Flyway table missing: $expected" >&2
    exit 1
  fi
done
echo 'Stage MySQL: PASS all five MCP schema tables'

wrong_host=$(curl -sS -o /dev/null -w '%{http_code}'   -H 'Host: micor.top' http://127.0.0.1:18081/api/health)
if [[ "$wrong_host" != 421 ]]; then
  echo "Stage Host rejection expected 421, got $wrong_host" >&2
  exit 1
fi
echo 'Stage Host rejection: PASS'
wrong_path=$(curl -sS -o /dev/null -w '%{http_code}'   -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/prp/api/mcp)
if [[ "$wrong_path" != 404 ]]; then
  echo "Stage mistaken /prp/api/mcp route expected 404, got $wrong_path" >&2
  exit 1
fi
echo 'Stage wrong API prefix: PASS'

echo "PASS: isolated PRP stage backend + Web actually start; approved Flyway version migrated only the fresh test DB."
echo "PASS: 127.0.0.1:18081 staging routing and wrong Host/path rejection; OAuth remains OFF."

if [[ "$mode" == "--review-archive" ]]; then
  failed=$("${compose[@]}" exec -T mysql sh -c \
    'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -N -B matrix_prp_mcp_stage -e "SELECT COUNT(*) FROM flyway_schema_history WHERE success=0;"')
  [[ "$failed" == 0 ]] || exit 1
  capture_runtime "$evidence/after.txt"
  python3 ../../scripts/review_oci_runtime.py finish --schema "$schema" --failed "$failed"
  if [[ "$schema" == 31 ]]; then
    bash ci_v31_restore_review.sh
  fi
fi
