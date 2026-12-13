#!/usr/bin/env bash
# V31 populated restore, strictly within the existing disposable OCI CI job.
# Never install images, use shared volumes, or read an operator backup.
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
[[ $# == 0 && "${GITHUB_ACTIONS:-}" == true &&
   "${RUNNER_ENVIRONMENT:-}" == github-hosted && "${RUNNER_OS:-}" == Linux &&
   "${GITHUB_REPOSITORY:-}" == micor-cjj-spec/matrix-prp &&
   "${GITHUB_RUN_ID:-}" =~ ^[1-9][0-9]*$ && "${GITHUB_RUN_ATTEMPT:-}" =~ ^[1-9][0-9]*$ &&
   -d "${RUNNER_TEMP:-}" && -z "${DOCKER_HOST:-}" && -z "${DOCKER_CONTEXT:-}" &&
   "$(docker context show)" == default ]] || exit 2
if env | cut -d= -f1 | grep -Eq '^(PRP_STAGE_|COMPOSE_)'; then exit 2; fi
revision="$(git rev-parse HEAD)"
[[ "$revision" == "${GITHUB_SHA:-}" && "$revision" =~ ^[0-9a-f]{40}$ ]] || exit 2
evidence="$RUNNER_TEMP/prp-reviewed-oci-runtime"
[[ -f .env && ! -L .env && -f "$evidence/images.yaml" &&
   -f "$evidence/OCI-RUNTIME-REVIEW.json" ]] || exit 2
python3 - "$evidence/OCI-RUNTIME-REVIEW.json" "$revision" <<'PY'
import json, os, sys
with open(sys.argv[1], encoding="utf-8") as f:
    r = json.load(f)
assert r["result"] == "PASS_CI_ONLY" and r["checkout_commit"] == sys.argv[2]
assert r["run_id"] == int(os.environ["GITHUB_RUN_ID"])
assert r["run_attempt"] == int(os.environ["GITHUB_RUN_ATTEMPT"])
assert r["flyway_version"] == 31 and r["flyway_failed"] == 0
assert r["production_authorized"] is False and r["deployment_authorized"] is False
PY
src="prp-mcp-oci-ci-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
dst="prp-mcp-v31-restore-ci-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
a=(docker compose --project-name "$src" --env-file .env -f compose.yaml -f "$evidence/images.yaml")
b=(docker compose --project-name "$dst" --env-file .env -f compose.yaml -f "$evidence/images.yaml")
[[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$dst")" &&
   -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$dst")" &&
   -z "$(docker network ls -q --filter "label=com.docker.compose.project=$dst")" ]] || exit 2
work="$(mktemp -d "$RUNNER_TEMP/prp-v31-restore.XXXXXXXX")"
cleanup() {
  local rc=$?
  trap - EXIT
  if ! "${b[@]}" down --volumes --remove-orphans >/dev/null 2>&1; then rc=1; fi
  rm -f -- "$work/backup.sql" "$work/tamper.sql" "$work/source.rows" "$work/clone.rows" "$work/source.seed" "$work/clone.seed"
  if ! rmdir -- "$work"; then rc=1; fi
  exit "$rc"
}
trap cleanup EXIT
sql() {
  local project="$1"; shift
  docker compose --project-name "$project" --env-file .env -f compose.yaml -f "$evidence/images.yaml" exec -T mysql \
    sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql --protocol=TCP -h 127.0.0.1 -uroot -N -B --default-character-set=utf8mb4 "$@" matrix_prp_mcp_stage' sh "$@"
}
dump() {
  local project="$1"; shift
  docker compose --project-name "$project" --env-file .env -f compose.yaml -f "$evidence/images.yaml" exec -T mysql \
    sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysqldump --protocol=TCP -h 127.0.0.1 -uroot --single-transaction --quick --hex-blob --set-gtid-purged=OFF --no-tablespaces --default-character-set=utf8mb4 --skip-comments --skip-dump-date --order-by-primary --skip-extended-insert "$@" --databases matrix_prp_mcp_stage' sh "$@"
}
hash() { sha256sum "$1" | cut -d' ' -f1; }
version() {
  sql "$1" -e "SELECT version FROM flyway_schema_history WHERE success=1 ORDER BY installed_rank DESC LIMIT 1;"
}
failed() { sql "$1" -e "SELECT COUNT(*) FROM flyway_schema_history WHERE success=0;"; }
mysql_id="$("${a[@]}" ps -q mysql)"
[[ "$mysql_id" =~ ^[0-9a-f]{64}$ ]] || exit 2
[[ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$mysql_id")" == "$src" ]] || exit 2
mysql_config="$(docker inspect -f '{{.Image}}' "$mysql_id")"
mysql_volume="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Type}}:{{.Name}}{{end}}{{end}}' "$mysql_id")"
[[ "$mysql_config" =~ ^sha256:[0-9a-f]{64}$ && "$mysql_volume" == "volume:${src}_stage_mysql" ]] || exit 2
test "$(version "$src")" = 31
test "$(failed "$src")" = 0
# Freeze only the current disposable application's writers, not the MySQL service.
"${a[@]}" stop gateway backend >/dev/null
for service in backend gateway; do
  id="$("${a[@]}" ps -q --all "$service")"
  [[ "$id" =~ ^[0-9a-f]{64}$ ]]
  test "$(docker inspect -f '{{.State.Running}}' "$id")" = false
done
# Seed two explicitly synthetic owners and representative V29/V30/V31 relations.
# No genuine password hash, OAuth client or external model credential is used.
test "$(sql "$src" -e 'SELECT COUNT(*) FROM prp_users WHERE id IN (928001,928002)')" = 0
sql "$src" <<'SQL'
START TRANSACTION;
INSERT INTO prp_users(id,username,display_name,password_hash,is_admin,enabled)
 VALUES (928001,'ci_restore_a','Synthetic restore A','CI_ONLY_FAKE_HASH',0,1),
        (928002,'ci_restore_b','Synthetic restore B','CI_ONLY_FAKE_HASH',0,1);
INSERT INTO prp_tasks(user_id,module_code,title,description,priority,status,created_at,updated_at,deleted)
 VALUES (928001,'work','Synthetic restore task A','ci-only','low','todo',NOW(6),NOW(6),0),
        (928002,'work','Synthetic restore task B','ci-only','low','todo',NOW(6),NOW(6),0);
INSERT INTO prp_finance_transactions(user_id,type,amount,category,account,merchant,note,transaction_date,created_at,updated_at,deleted)
 VALUES (928001,'expense',4.25,'synthetic','cash','','ci-only',CURRENT_DATE(),NOW(6),NOW(6),0);
INSERT INTO prp_wellness_meals(id,user_id,meal_date,meal_type,note,idempotency_key)
 VALUES (929001,928001,'2026-11-20','LUNCH','synthetic only','ci-restore-a'),
        (929002,928002,'2026-11-20','LUNCH','synthetic only','ci-restore-b');
INSERT INTO prp_wellness_meal_items(id,meal_id,food_id,food_name,grams,calories,protein_g,carbs_g,fat_g,is_estimate)
 VALUES (930001,929001,NULL,'Synthetic meal A',100,120,8,22,2,1),
        (930002,929002,NULL,'Synthetic meal B',110,130,9,23,2,1);
INSERT INTO prp_wellness_meal_analyses(meal_id,version_number,source_type,raw_extraction_json,analysis_json)
 VALUES (929001,1,'synthetic','{}','{}'),(929002,1,'synthetic','{}','{}');
INSERT INTO prp_wellness_meal_item_nutrients(meal_item_id,source_type,confidence_level)
 VALUES (930001,'synthetic','low'),(930002,'synthetic','low');
INSERT INTO prp_goals(id,user_id,title,domain,status,request_key,created_at,updated_at)
 VALUES (931001,928001,'Synthetic goal A','work','PLANNED','ci-restore-a',NOW(6),NOW(6)),
        (931002,928002,'Synthetic goal B','work','PLANNED','ci-restore-b',NOW(6),NOW(6));
INSERT INTO prp_personal_assertions(id,user_id,subject_type,subject_ref,predicate,object_type,object_value,origin,status,request_key,created_at,updated_at)
 VALUES (932001,928001,'USER','928001','prefers','TEXT','synthetic A','USER','PENDING','ci-restore-a',NOW(6),NOW(6)),
        (932002,928002,'USER','928002','prefers','TEXT','synthetic B','USER','PENDING','ci-restore-b',NOW(6),NOW(6));
COMMIT;
SQL
seed_snapshot() {
  sql "$1" <<'SQL'
SELECT 'owners'; SELECT * FROM prp_users WHERE id IN (928001,928002) ORDER BY id;
SELECT 'tasks'; SELECT * FROM prp_tasks WHERE user_id IN (928001,928002) ORDER BY id;
SELECT 'finance'; SELECT * FROM prp_finance_transactions WHERE user_id IN (928001,928002) ORDER BY id;
SELECT 'meals'; SELECT * FROM prp_wellness_meals WHERE id IN (929001,929002) ORDER BY id;
SELECT 'items'; SELECT * FROM prp_wellness_meal_items WHERE id IN (930001,930002) ORDER BY id;
SELECT 'analyses'; SELECT * FROM prp_wellness_meal_analyses WHERE meal_id IN (929001,929002) ORDER BY id;
SELECT 'nutrients'; SELECT * FROM prp_wellness_meal_item_nutrients WHERE meal_item_id IN (930001,930002) ORDER BY meal_item_id;
SELECT 'goals'; SELECT * FROM prp_goals WHERE id IN (931001,931002) ORDER BY id;
SELECT 'assertions'; SELECT * FROM prp_personal_assertions WHERE id IN (932001,932002) ORDER BY id;
SELECT 'history'; SELECT installed_rank,version,type,script,checksum,success FROM flyway_schema_history ORDER BY installed_rank;
SQL
}
test "$(sql "$src" -e 'SELECT COUNT(*) FROM prp_goals WHERE id IN (931001,931002)')" = 2
test "$(sql "$src" -e 'SELECT COUNT(*) FROM prp_personal_assertions WHERE id IN (932001,932002)')" = 2
seed_snapshot "$src" > "$work/source.seed"
dump "$src" --routines --events --triggers > "$work/backup.sql"
test -s "$work/backup.sql"
backup_sha="$(hash "$work/backup.sql")"
cp -- "$work/backup.sql" "$work/tamper.sql"
printf '\n-- CI-only archive drift\n' >> "$work/tamper.sql"
verify_backup() { test "$(hash "$1")" = "$backup_sha"; }
if verify_backup "$work/tamper.sql"; then exit 3; fi
rm -- "$work/tamper.sql"
verify_backup "$work/backup.sql"
dump "$src" --no-create-info --skip-triggers --skip-routines --skip-events > "$work/source.rows"
# Start only an empty, separately labelled MySQL volume; no image rebuild or pull.
"${b[@]}" up -d --no-build --pull never mysql
clone_id="$("${b[@]}" ps -q mysql)"
[[ "$clone_id" =~ ^[0-9a-f]{64}$ && "$clone_id" != "$mysql_id" ]]
test "$(docker inspect -f '{{.Image}}' "$clone_id")" = "$mysql_config"
test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$clone_id")" = "$dst"
clone_volume="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Type}}:{{.Name}}{{end}}{{end}}' "$clone_id")"
test "$clone_volume" = "volume:${dst}_stage_mysql"
test "$clone_volume" != "$mysql_volume"
ready=0
for _ in $(seq 1 75); do
  if sql "$dst" -e 'SELECT 1' >/dev/null 2>&1; then ready=1; break; fi
  sleep 2
done
test "$ready" = 1
test "$(sql "$dst" -e 'SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()')" = 0
verify_backup "$work/backup.sql"
sql "$dst" < "$work/backup.sql"
test "$(version "$dst")" = 31
test "$(failed "$dst")" = 0
dump "$dst" --no-create-info --skip-triggers --skip-routines --skip-events > "$work/clone.rows"
cmp -s "$work/source.rows" "$work/clone.rows"
seed_snapshot "$dst" > "$work/clone.seed"
cmp -s "$work/source.seed" "$work/clone.seed"
# Start the exact previously loaded backend/gateway archives on the restored DB.
"${b[@]}" up -d --no-build --pull never
healthy=0
for _ in $(seq 1 75); do
  if curl -fsS -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/api/health >/dev/null 2>&1; then healthy=1; break; fi
  sleep 3
done
test "$healthy" = 1
curl -fsS -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/prp/ >/dev/null
test "$(version "$dst")" = 31
test "$(failed "$dst")" = 0
test "$("${b[@]}" ps -q mysql)" = "$clone_id"
test "$("${a[@]}" ps -q mysql)" = "$mysql_id"
seed_snapshot "$dst" > "$work/clone.seed"
cmp -s "$work/source.seed" "$work/clone.seed"
dump "$src" --no-create-info --skip-triggers --skip-routines --skip-events > "$work/clone.rows"
cmp -s "$work/source.rows" "$work/clone.rows"
verify_backup "$work/backup.sql"
api_id="$(docker inspect -f '{{.Image}}' "$("${b[@]}" ps -q backend)")"
web_id="$(docker inspect -f '{{.Image}}' "$("${b[@]}" ps -q gateway)")"
python3 - "$evidence" "$api_id" "$web_id" "$mysql_id" "$clone_id" "$mysql_config" "$backup_sha" "$(hash "$work/source.rows")" "$(hash "$work/source.seed")" <<'PY'
import hashlib, json, sys
from pathlib import Path
directory, api, web, src, clone, mysql, backup, rows, seeded = sys.argv[1:]
directory = Path(directory)
runtime_bytes = (directory / "OCI-RUNTIME-REVIEW.json").read_bytes()
runtime = json.loads(runtime_bytes)
assert runtime["images"]["backend"]["config_digest"] == api
assert runtime["images"]["gateway"]["config_digest"] == web
assert runtime["before"]["services"]["mysql"]["container_id"] == src
assert runtime["before"]["services"]["mysql"]["config_digest"] == mysql
assert src != clone
receipt = {
    "schema_version": 1, "source": "disposable_ci_populated_v31_restore",
    "result": "PASS_CI_ONLY", "checkout_commit": runtime["checkout_commit"],
    "checkout_tree": runtime["checkout_tree"], "run_id": runtime["run_id"],
    "run_attempt": runtime["run_attempt"], "flyway_version": 31, "flyway_failed": 0,
    "runtime_receipt_digest": "sha256:" + hashlib.sha256(runtime_bytes).hexdigest(),
    "backup_sha256": "sha256:" + backup, "full_data_dump_sha256": "sha256:" + rows,
    "seeded_business_and_history_sha256": "sha256:" + seeded,
    "source_mysql_id": src, "restored_mysql_id": clone, "mysql_config_digest": mysql,
    "backend_config_digest": api, "gateway_config_digest": web,
    "separate_mysql_volume": True, "tamper_rejected": True,
    "full_data_parity_before_start": True, "seeded_rows_history_parity_after_start": True,
    "source_unchanged_after_snapshot": True, "restored_health_web_pass": True,
    "previous_application_rollback_verified": False, "source_authenticated": False,
    "shared_stage_verified": False, "production_authorized": False,
    "deployment_authorized": False,
}
with (directory / "V31-RESTORE-REVIEW.json").open("x", encoding="utf-8") as f:
    json.dump(receipt, f, sort_keys=True, indent=2)
    f.write("\n")
PY
echo "CI_POPULATED_V31_BACKUP_RESTORE_EXACT_OCI=PASS_CI_ONLY"
if [[ "${PRP_CI_V31_ROLLBACK_REQUIRED:-}" == YES ]]; then
  source ./ci_v31_rollback_review.sh
  run_v31_rollback
else
  echo "PREVIOUS_APPLICATION_ROLLBACK_VERIFIED=FALSE"
fi
echo "SHARED_STAGE_VERIFIED=FALSE"
