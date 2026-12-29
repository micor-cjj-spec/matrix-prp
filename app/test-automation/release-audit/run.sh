#!/usr/bin/env bash
set -euo pipefail
role=${1:?}
case "$role" in
  send) uid=65171; result=inventory ;;
  review) uid=65172; result=review ;;
  verify) uid=65173; result=verified ;;
  *) exit 2 ;;
esac
src=app/deploy/remote-executor-v11
work=$(mktemp -d "$RUNNER_TEMP/release-check.XXXXXXXX")
chmod 755 "$work"
install -m 0444 app/test-automation/release-audit/audit.mjs "$src/closed_uat_bundle.py" app/deploy/publication-hold.json "$work/"
if [[ $role == send ]]; then
  mkdir -m 755 "$work/modules"
  install -m 0444 "$src"/{bridge,executor,host_controller,host_event_source,host_ingress,host_ops,host_readonly_receipts,host_receipt_outbox,host_records,host_task_transport,protocol,readonly_evidence,readonly_review,task_grant}.py "$work/modules/"
else
  install -m 0444 incoming/inventory.json "$work/"
fi
if [[ $role == verify ]]; then
  install -m 0444 returned/review.json "$work/"
fi
image='node:22-bookworm-slim@sha256:3f85f6ebae3420802287ac84c5d8f12390b5b594d1348c23940151ea59a2e3e6'
docker pull "$image"
mkdir -p out
docker run --rm --pull=never --network=none --read-only --cap-drop=ALL \
  --security-opt=no-new-privileges=true --user="$uid:$uid" --ipc=none \
  --memory=192m --memory-swap=192m --pids-limit=48 --cpus=0.5 --log-driver=none \
  --mount="type=bind,src=$work,dst=/audit,readonly" --workdir=/audit \
  --entrypoint=/usr/local/bin/node "$image" audit.mjs "$role" \
  "$GITHUB_SHA" "$GITHUB_RUN_ID" "$GITHUB_RUN_ATTEMPT" "${REVIEWER_PIN:-}" >"out/$result.json"
test -s "out/$result.json"
if [[ $role == review ]]; then
  # Carry the public key fingerprint through the job output, separately from the artifact.
  python3 -I - <<'PY' >>"$GITHUB_OUTPUT"
import base64, hashlib, json, pathlib
review = json.loads(pathlib.Path('out/review.json').read_bytes())
assert set(review) == {'publicKey', 'signature'}
print('reviewer=' + hashlib.sha256(base64.b64decode(review['publicKey'], validate=True)).hexdigest())
PY
fi
if [[ $role == verify ]]; then
  cat out/verified.json
fi
