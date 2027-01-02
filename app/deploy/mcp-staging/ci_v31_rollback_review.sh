#!/usr/bin/env bash
# Sourced only by the guarded V31 restore review, after its receipt is sealed.
# The reviewed prior artifact is deliberately pinned to this one PR rehearsal.
run_v31_rollback() (
  set -Eeuo pipefail
  umask 077
  [[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted &&
     "${RUNNER_OS:-}" == Linux && "${GITHUB_REPOSITORY:-}" == micor-cjj-spec/matrix-prp &&
     "${GITHUB_EVENT_NAME:-}" == pull_request && "${PRP_CI_V31_ROLLBACK_REQUIRED:-}" == YES &&
     -z "${DOCKER_HOST:-}" && -z "${DOCKER_CONTEXT:-}" ]] || exit 2
  test "$(docker context show)" = default
  python3 - <<'PY'
import json, os
with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
    event = json.load(f)
p = event["pull_request"]
assert p["number"] == 501
assert p["head"]["repo"]["full_name"] == "micor-cjj-spec/matrix-prp"
assert p["head"]["ref"] == "feat/personal-os-v31-main-promotion-20261127"
PY
  test "$dst" = "prp-mcp-v31-restore-ci-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
  test "$clone_volume" = "${dst}_stage_mysql" || test "$clone_volume" = "volume:${dst}_stage_mysql"
  old_checkout=f6c6abee715c2527231ce942bb3a9ae69528f66a
  old_api=prp-mcp-review-api-ci-only:f6c6abee715c
  old_web=prp-mcp-review-web-ci-only:f6c6abee715c
  old_api_id=sha256:885005f3b0cd8e6ea7e36ef53db5e5ddf4fb61a2cd5067240ae45a88cb6c1d54
  old_web_id=sha256:59ee0f1fa749dafff6f1e7e5ad164218589ddc346739b7d4c06b89887d83f41b
  input="$RUNNER_TEMP/prp-v31-rollback-input"
  test -f "$input/previous.zip" && test ! -L "$input/previous.zip"
  test ! -e "$input/extracted"
  mkdir -m 700 "$input/extracted"
  # Reuse the exact existing ZIP and OCI descriptor readers, no arbitrary unzip.
  PYTHONPATH=../../scripts python3 - "$input" <<'PY'
from pathlib import Path
import sys
from staging_ci_oci_review_intake import unpack, IMAGE_FILES
from collect_review_oci_descriptors import collect_archive, SERVICE_ARCHIVES
from review_oci_runtime import read_object
root = Path(sys.argv[1])
dest = root / "extracted"
unpack(root / "previous.zip", dest, {
    "size": 234944495,
    "zip_digest": "sha256:a2f1acc00d18ea20bc5d9893c9f6509b1fbe0f8383d636bcca5dddce500de90f",
}, IMAGE_FILES)
revision = "f6c6abee715c2527231ce942bb3a9ae69528f66a"
expected = {
    "backend": ("sha256:885005f3b0cd8e6ea7e36ef53db5e5ddf4fb61a2cd5067240ae45a88cb6c1d54",
                "sha256:c0ca33bc238716e6920497f73d2d75436646bb4641ba19c0af8637ba13e994a4"),
    "gateway": ("sha256:59ee0f1fa749dafff6f1e7e5ad164218589ddc346739b7d4c06b89887d83f41b",
                "sha256:d91a531e2a53fb87fc56209d7c7732b8175c6909ce9f6cde5bad4cf1394d2edc"),
}
m = read_object(dest / "REVIEW-MANIFEST.json")
assert m["status"] == "CI_REVIEW_ONLY_NO_RELEASE_AUTHORITY"
assert m["github_source_checkout_sha"] == revision
assert all(m[k] is True for k in ("no_registry_push", "no_host_deployment", "no_g0_b2_approval"))
assert all(m[k] is False for k in ("production_prp_database_touched", "mcp_writes_enabled"))
sums = []
for service, (name, key) in SERVICE_ARCHIVES.items():
    config, archive = expected[service]
    assert m[key] == config
    review, _ = collect_archive(dest / name, revision, config)
    assert review["state"] == "OCI_LAYOUT_DESCRIPTOR_BYTES_MATCH"
    assert review["archive_sha256"] == archive and review["config_digest"] == config
    sums.append(archive.split(":")[1] + "  " + name + "\n")
assert (dest / "SHA256SUMS").read_text(encoding="ascii") == "".join(sums)
PY
  # Do not use an already-loaded substitute tag.
  for tag in "$old_api" "$old_web"; do
    if docker image inspect "$tag" >/dev/null 2>&1; then exit 2; fi
  done
  docker load --input "$input/extracted/backend-image.tar.gz" >/dev/null
  docker load --input "$input/extracted/web-image.tar.gz" >/dev/null
  test "$(docker image inspect -f '{{.Id}}' "$old_api")" = "$old_api_id"
  test "$(docker image inspect -f '{{.Id}}' "$old_web")" = "$old_web_id"
  for tag in "$old_api" "$old_web"; do
    test "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$tag")" = "$old_checkout"
    test "$(docker image inspect -f '{{index .Config.Labels "prp.release-authorized"}}' "$tag")" = false
  done
  new_api_id="$(docker inspect -f '{{.Image}}' "$("${b[@]}" ps -q backend)")"
  new_web_id="$(docker inspect -f '{{.Image}}' "$("${b[@]}" ps -q gateway)")"
  test "$new_api_id" != "$old_api_id"
  test "$new_web_id" != "$old_web_id"
  cat > "$input/old.yaml" <<YAML
services:
  backend:
    image: $old_api
    pull_policy: never
  gateway:
    image: $old_web
    pull_policy: never
YAML
  old=("${b[@]}" -f "$input/old.yaml")
  phases="$input/phases.tsv"
  test ! -e "$phases"
  # Both app services are stopped before the baseline and each switch.
  "${b[@]}" stop gateway backend >/dev/null
  seed_snapshot "$dst" > "$work/clone.seed"
  cmp -s "$work/source.seed" "$work/clone.seed"
  # A cross-owner supersession must fail on the restored clone.
  if sql "$dst" -e 'UPDATE prp_personal_assertions SET supersedes_id=932001 WHERE id=932002' > "$input/fk.log" 2>&1; then exit 1; fi
  grep -q 'ERROR 1452' "$input/fk.log"
  rm -f "$input/fk.log"
  seed_snapshot "$dst" > "$work/clone.seed"
  cmp -s "$work/source.seed" "$work/clone.seed"
  check_mysql() {
    test "$("${b[@]}" ps -q mysql)" = "$clone_id"
    test "$(docker inspect -f '{{.Image}}' "$clone_id")" = "$mysql_config"
    test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/mysql"}}{{.Type}}:{{.Name}}{{end}}{{end}}' "$clone_id")" = "$clone_volume"
    test "$(version "$dst")" = 31
    test "$(failed "$dst")" = 0
  }
  phase() {
    local name="$1" expected_api="$2" expected_web="$3"
    shift 3
    local -a cmd=("$@")
    check_mysql
    "${cmd[@]}" up -d --no-deps --no-build --pull never --force-recreate backend gateway
    local ok=0 aid wid
    for _ in $(seq 1 75); do
      if curl -fsS -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/api/health >/dev/null 2>&1; then ok=1; break; fi
      sleep 3
    done
    test "$ok" = 1
    curl -fsS -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/prp/ >/dev/null
    test "$(curl -sS -o /dev/null -w '%{http_code}' -H 'Host: micor.top' http://127.0.0.1:18081/api/health)" = 421
    test "$(curl -sS -o /dev/null -w '%{http_code}' -H 'Host: prp-test.micor.top' http://127.0.0.1:18081/prp/api/mcp)" = 404
    aid="$("${cmd[@]}" ps -q backend)"
    wid="$("${cmd[@]}" ps -q gateway)"
    [[ "$aid" =~ ^[0-9a-f]{64}$ && "$wid" =~ ^[0-9a-f]{64}$ ]]
    test "$(docker inspect -f '{{.Image}}' "$aid")" = "$expected_api"
    test "$(docker inspect -f '{{.Image}}' "$wid")" = "$expected_web"
    for id in "$aid" "$wid"; do
      test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$id")" = "$dst"
    done
    check_mysql
    "${cmd[@]}" stop gateway backend >/dev/null
    for id in "$aid" "$wid"; do test "$(docker inspect -f '{{.State.Running}}' "$id")" = false; done
    check_mysql
    seed_snapshot "$dst" > "$work/clone.seed"
    cmp -s "$work/source.seed" "$work/clone.seed"
    printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$aid" "$wid" "$expected_api" "$expected_web" >> "$phases"
  }
  phase old_baseline "$old_api_id" "$old_web_id" "${old[@]}"
  phase new_forward "$new_api_id" "$new_web_id" "${b[@]}"
  phase old_rollback "$old_api_id" "$old_web_id" "${old[@]}"
  test "$("${a[@]}" ps -q mysql)" = "$mysql_id"
  dump "$src" --no-create-info --skip-triggers --skip-routines --skip-events > "$work/clone.rows"
  cmp -s "$work/source.rows" "$work/clone.rows"
  python3 - "$evidence" "$phases" "$old_api_id" "$old_web_id" "$new_api_id" "$new_web_id" "$(hash "$work/source.seed")" <<'PY'
import hashlib, json, re, sys
from pathlib import Path
d, phases, old_api, old_web, new_api, new_web, seed = sys.argv[1:]
d = Path(d)
raw = (d / "V31-RESTORE-REVIEW.json").read_bytes()
restore = json.loads(raw)
assert restore["result"] == "PASS_CI_ONLY" and restore["flyway_version"] == 31
assert restore["previous_application_rollback_verified"] is False
assert restore["backend_config_digest"] == new_api and restore["gateway_config_digest"] == new_web
assert restore["seeded_business_and_history_sha256"] == "sha256:" + seed
assert all(restore[k] is False for k in ("source_authenticated", "shared_stage_verified", "production_authorized", "deployment_authorized"))
records = []
for line in Path(phases).read_text(encoding="ascii").splitlines():
    name, aid, wid, api, web = line.split("\t")
    assert all(re.fullmatch(r"[0-9a-f]{64}", x) for x in (aid, wid))
    records.append({"phase": name, "backend_id": aid, "gateway_id": wid,
                    "backend_config_digest": api, "gateway_config_digest": web})
assert [(x["phase"], x["backend_config_digest"], x["gateway_config_digest"]) for x in records] == [
    ("old_baseline", old_api, old_web), ("new_forward", new_api, new_web),
    ("old_rollback", old_api, old_web)]
assert len({x[k] for x in records for k in ("backend_id", "gateway_id")}) == 6
out = {
    "schema_version": 1, "source": "disposable_ci_same_v31_application_rollback",
    "result": "PASS_CI_ONLY", "checkout_commit": restore["checkout_commit"],
    "checkout_tree": restore["checkout_tree"], "run_id": restore["run_id"],
    "run_attempt": restore["run_attempt"], "flyway_version": 31, "flyway_failed": 0,
    "restore_receipt_digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
    "previous_artifact_id": 16626269172, "previous_run_id": 48998263351,
    "previous_run_attempt": 1, "previous_head": "9a835d010be43a15109581be349ba4f170419abc",
    "previous_checkout": "f6c6abee715c2527231ce942bb3a9ae69528f66a",
    "previous_zip_digest": "sha256:a2f1acc00d18ea20bc5d9893c9f6509b1fbe0f8383d636bcca5dddce500de90f",
    "restored_mysql_id": restore["restored_mysql_id"], "mysql_config_digest": restore["mysql_config_digest"],
    "seeded_business_and_history_sha256": "sha256:" + seed, "phases": records,
    "same_mysql_identity": True, "seeded_business_and_history_parity": True,
    "source_unchanged": True, "cross_owner_fk_rejected": True,
    "health_web_and_route_denials": True, "source_authenticated": False,
    "shared_stage_verified": False, "business_uat_verified": False,
    "production_authorized": False, "deployment_authorized": False,
}
with (d / "V31-ROLLBACK-REVIEW.json").open("x", encoding="utf-8") as f:
    json.dump(out, f, indent=2, sort_keys=True)
    f.write("\n")
PY
  echo 'CI_SAME_V31_OLD_NEW_OLD_EXACT_OCI_ROLLBACK=PASS_CI_ONLY'
)
