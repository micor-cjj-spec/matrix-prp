set -Eeuo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
work="$(mktemp -d)"
image="prp-p4-upstream-ci:$GITHUB_RUN_ID"
chmod 755 "$work"
trap 'docker image rm "$image" >/dev/null 2>&1 || true; sudo rm -rf "$work"' EXIT
AUTH=329ca6eb024ca3486e711fabc0ad2c428cde6221
SDK=3e7e3afcc8fd2ee5750a76bf3ff579c9f9fe6393
P4=c459ac4c56ebdd2be6808f9f7bac46995625714a
P42=fea1d7e1bd83511710e1f768e5c26b3d826f3d78
P43A=e99996646c78ff1fd7678675bb7b926fa4eeada6
test "$(git rev-parse "$P4:app/observability/p4/ci_grafana_mcp.py")" = e3a220f59b08d9e4aa3758facccf5c5bf5db4d9b
test "$(git rev-parse "$P42:app/observability/p4_2/ci_owner_gateway.py")" = 1cd05335b71953da3fdd4bcf42759147d9420e11
test "$(git rev-parse "$P42:app/observability/p4_2/owner_gateway.py")" = 9898d0102fb75bf538a1eadfea5c25dbb300e826
git archive "$AUTH" app/ops app/deploy/systemd | tar -x -C "$work"
git show "$SDK:app/ops/sdk_spike_ci.py" > "$work/app/ops/sdk_spike_ci.py"
git show "$P4:app/observability/p4/ci_grafana_mcp.py" > "$work/exact-p4.py"
git archive "$P42" app/observability/p4_2 | tar -x -C "$work"
git archive "$P43A" app/observability/p4_3a | tar -x -C "$work"
# Verify the immutable official archive AND SBOM before extracting anything.
release='https://github.com/grafana/mcp-grafana/releases/download/v2.4.0'
manifest='mcp-grafana_2.4.0_checksums.txt'
archive='mcp-grafana_Linux_x86_64.tar.gz'
sbom="$archive.sbom.json"
mkdir "$work/release" "$work/binary"
for file in "$manifest" "$manifest.sigstore.json" "$archive" "$sbom"; do
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --retry 2 --connect-timeout 15 --max-time 180 "$release/$file" -o "$work/release/$file"
done
identity='https://github.com/grafana/mcp-grafana/.github/workflows/release.yml@refs/tags/v2.4.0'
cosign verify-blob --bundle "$work/release/$manifest.sigstore.json" --certificate-identity "$identity" --certificate-oidc-issuer https://token.actions.githubusercontent.com "$work/release/$manifest"
cp "$work/release/$manifest" "$work/tampered"
echo tampered >> "$work/tampered"
if cosign verify-blob --bundle "$work/release/$manifest.sigstore.json" --certificate-identity "$identity" --certificate-oidc-issuer https://token.actions.githubusercontent.com "$work/tampered" >/dev/null 2>&1; then exit 1; fi
python - "$work/release" "$manifest" "$archive" "$sbom" "$work/binary" <<'PY'
import hashlib,json,re,sys,tarfile
from pathlib import Path
folder,manifest,archive,sbom,binary=sys.argv[1:]
folder,binary=Path(folder),Path(binary)
entries={}
for line in (folder/manifest).read_text().splitlines():
    m=re.fullmatch(r"([0-9a-f]{64}) [ *](.+)",line)
    assert m and m[2] not in entries
    entries[m[2]]=m[1]
pinned={archive:"6758ec29de0c300f662a4c74682048e7ab34722515296095928dd0d9c9bfc01f",
        sbom:"27b68b8c6fbe324f25b5381d96a1f868be31944adef35b23ab94534e1df6732b"}
for name in (archive,sbom):
    with (folder/name).open("rb") as stream:
        sha=hashlib.file_digest(stream,"sha256").hexdigest()
    assert entries[name]==sha==pinned[name]
    print("OBS_P43B_SIGNED_ASSET="+name+"|"+sha)
doc=json.loads((folder/sbom).read_text())
packages=doc["packages"]
assert doc["spdxVersion"].startswith("SPDX-") and packages
go=[p for p in packages if any("pkg:golang/" in r.get("referenceLocator","") for r in p.get("externalRefs",[]))]
assert go
print("OBS_P43B_SIGNED_SBOM_PACKAGES="+str(len(packages))+"|GO="+str(len(go)))
with tarfile.open(folder/archive,"r:gz") as tar:
    candidates=[x for x in tar.getmembers() if x.name in ("mcp-grafana","./mcp-grafana")]
    assert len(candidates)==1 and candidates[0].isreg() and 0<candidates[0].size<250*1024*1024
    data=tar.extractfile(candidates[0]).read()
assert hashlib.sha256(data).hexdigest()=="7b7c5d2ffd284faabf4e5d7d814ed5e066ddddcc348b4a1cdd4ca1ba68057b58"
target=binary/"mcp-grafana"
target.write_bytes(data)
target.chmod(0o555)
print("OBS_P43B_VERIFIED_BINARY_SHA256="+hashlib.sha256(data).hexdigest())
PY
go version -m "$work/binary/mcp-grafana" > "$work/buildinfo"
cat "$work/buildinfo"
grep -Eq 'path[[:space:]]+github.com/grafana/mcp-grafana/v2/cmd/mcp-grafana$' "$work/buildinfo"
grep -Eq 'build[[:space:]]+CGO_ENABLED=0$' "$work/buildinfo"
grep -Eq 'build[[:space:]]+GOOS=linux$' "$work/buildinfo"
grep -Eq 'build[[:space:]]+GOARCH=amd64$' "$work/buildinfo"
grep -q 'vcs.revision=7f717bceff42080b3eeb026506672e8ba4fbdce7' "$work/buildinfo"
readelf -l "$work/binary/mcp-grafana" > "$work/elf-program"
readelf -d "$work/binary/mcp-grafana" > "$work/elf-dynamic"
! grep -Eq 'INTERP|Requesting program interpreter' "$work/elf-program"
! grep -q '(NEEDED)' "$work/elf-dynamic"
echo 'OBS_P43B_BINARY_STATIC_LINKAGE=PASS; MINIZIP_VENDORED_CODE_NOT_EXCLUDED'

printf 'FROM scratch\nCOPY mcp-grafana /mcp-grafana\nUSER 65532:65532\nENTRYPOINT ["/mcp-grafana"]\n' > "$work/binary/Dockerfile"
docker build --network none --pull=false -t "$image" "$work/binary"
test "$(docker image inspect -f '{{.Config.User}}' "$image")" = 65532:65532
export P43B_CI_BINARY_IMAGE="$image"
export P43B_CI_BINARY_ID="$(docker image inspect -f '{{.Id}}' "$image")"
python - "$work" <<'PY'
import json, os, subprocess, sys
from pathlib import Path
w=Path(sys.argv[1])
def replace(s,a,b):
    assert s.count(a)==1, a
    return s.replace(a,b)
pins={
    "prom/prometheus-linux-amd64@sha256:295d34eaac6077215ba64a18e08775dfe634edbce2415dae00e907d561150d80":"sha256:6b80d1bfeb2301fb093d7ee42e312d017322b7b784b0c563a8e3850cd1227cba",
    "grafana/grafana@sha256:a407164a8b74c003eb78b3fd861c6a267fb802b704a4b628493ce4513ae792c1":"sha256:41a505309486f4fd8844eabc09d5b49d68f60279d7334d102a9d577f4ce4498e",
}
for ref, ident in pins.items():
    subprocess.run(["docker","pull","--platform","linux/amd64",ref],check=True)
    info=json.loads(subprocess.check_output(["docker","image","inspect",ref]))[0]
    assert info["Id"]==ident and ref in info["RepoDigests"] and info["Os"]=="linux" and info["Architecture"]=="amd64"
    print("OBS_UPSTREAM_P4_PIN="+ref+"|"+ident)
s=(w/"exact-p4.py").read_text()
s=replace(s,"quay.io/prometheus/prometheus@sha256:aafa9d694e6a883c02db516d9f6e5b84e14195f49a2a6456a4cca815edda72b9","prom/prometheus-linux-amd64@sha256:295d34eaac6077215ba64a18e08775dfe634edbce2415dae00e907d561150d80")
s=replace(s,"grafana/grafana@sha256:81556409ba48b2b922e0adb69a2511337d8ba7578f11962eefa6149a2d815101","grafana/grafana@sha256:a407164a8b74c003eb78b3fd861c6a267fb802b704a4b628493ce4513ae792c1")
# Native product probe: same historical checks, signed nonroot binary instead of vulnerable image.
a='                run("docker","pull","--platform","linux/amd64",tag,timeout=300)'
b='''                if key=="mcp":
                    tag=os.environ["P43B_CI_BINARY_IMAGE"]
                    image=json.loads(run("docker","image","inspect",tag))[0]
                    check(image["Id"]==os.environ["P43B_CI_BINARY_ID"] and image["Config"]["User"]=="65532:65532","signed-binary-image")
                    refs[key]=image["Id"]
                    continue
'''
(w/"p4-native.py").write_text(replace(s,a,b+a))
# Owner gateway imports product helpers only; keep all auth and upstream negative cases.
(w/"p4_1_ci.py").write_text(s)
p=w/"app/observability/p4_2/ci_owner_gateway.py"
s=p.read_text()
a='                p41.run("docker", "pull", "--platform", "linux/amd64", tag, timeout=300)'
b='''                if key=="mcp":
                    tag=os.environ["P43B_CI_BINARY_IMAGE"]
                    image=json.loads(p41.run("docker","image","inspect",tag))[0]
                    check(image["Id"]==os.environ["P43B_CI_BINARY_ID"] and image["Config"]["User"]=="65532:65532","signed-binary-image")
                    images[key]=image["Id"]
                    continue
'''
s=replace(s,a,b+a)
anchor='            check(now % 30 == 0, "real-samples-at-fixed-window-end")'
hook="\n            from ci_runtime import exercise\n            exercise(mcp_url, upstream_caller, viewer_token, work, p41_path, Path(__file__).resolve().parent / 'owner_gateway.py')\n            p41.eventually(aligned_metrics_ready, \"post-process-aligned-metric-readiness\", seconds=90)\n            now = ready[\"now\"]"
p.write_text(replace(s,anchor,anchor+hook))
for p in (p,w/"p4-native.py",w/"p4_1_ci.py"):
    compile(p.read_text(),str(p),"exec")
PY
python "$work/p4-native.py"
python -m unittest discover -s "$work/app/ops" -p 'test_*.py' -v
python -m venv "$work/venv"
python app/observability/p4_3b/materialize.py --install-locked "$work/venv"
"$work/venv/bin/python" "$work/app/ops/sdk_spike_ci.py"
sudo chown -R root:root "$work/venv"
sudo chmod -R go-w "$work/venv"
cp "$work/app/observability/p4_3a/"{ci_runtime,runtime}.py "$work/app/observability/p4_2/"
"$work/venv/bin/python" "$work/app/observability/p4_2/ci_owner_gateway.py" "$work" "$work/p4_1_ci.py"
echo 'OBS_UPSTREAM_P4_COMPAT=PASS; CI_ONLY'
