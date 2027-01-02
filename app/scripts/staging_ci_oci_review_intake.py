"""Offline, current-source CI OCI review intake. Not a release-package witness.

Provider metadata and job identity are independently supplied REVIEW CLAIMS.
Re-read the three ZIPs and existing archive/descriptor/runtime contracts.
No network, Docker, host, signer, or deployment access.
"""
import argparse
import json
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path

from release_evidence import REPO, exact, sha, digest, schema
from collect_review_oci_descriptors import file_digest, SERVICE_ARCHIVES
from review_oci_runtime import prepare_plan, read_object, receipt, snapshot
from staging_evidence_intake import pos, branch_name, require

PROFILE = "ci_exported_oci_review_v1"
JOB = ("mcp-integrated-runtime-oci / Build final Vue Nginx/Java runtime "
       "images and inspect them without live services")
PREFIXES = {"images": "prp-mcp-oci-review", "descriptors": "prp-oci-descriptors",
            "runtime": "prp-oci-runtime-review"}
SMALL = 2 * 1024 * 1024
LARGE = 2 * 1024**3
SERVICES = ("backend", "gateway", "mysql")
IMAGE_FILES = {"REVIEW-MANIFEST.json", "SHA256SUMS"} | {
    v[0] for v in SERVICE_ARCHIVES.values()}
DESC_REQUIRED = {"OCI-DESCRIPTOR-REVIEW.json"} | {
    service + "-" + name for service in SERVICES[:2] for name in
    ("platform-manifest.json", "config.json", "layout-index.json")}
DESC_OPTIONAL = {service + "-image-index.json" for service in SERVICES[:2]}


def validate_policy(p):
    exact(p, {"schema_version", "profile", "repository", "branch", "head",
              "base", "checkout", "tree", "schema", "run_id", "latest_attempt",
              "job", "artifacts"}, "CI review policy")
    require(type(p["schema_version"]) is int and p["schema_version"] == 1 and
            p["profile"] == PROFILE and p["repository"] == REPO and
            branch_name(p["branch"]) and all(sha(p[k]) for k in
            ("head", "base", "checkout", "tree")) and p["head"] != p["base"] and
            schema(p["schema"]) and pos(p["run_id"]) and pos(p["latest_attempt"]),
            "CI review policy identity")
    j = p["job"]
    exact(j, {"id", "name", "run_id", "attempt", "head", "checkout",
              "tree", "parents", "status", "conclusion", "started_at",
              "finished_at"}, "OCI job claim")
    require(all(pos(j[k]) for k in ("id", "run_id", "attempt", "started_at",
            "finished_at")) and j["name"] == JOB and
            j["run_id"] == p["run_id"] and j["attempt"] <= p["latest_attempt"] and
            (j["head"], j["checkout"], j["tree"], j["parents"]) ==
            (p["head"], p["checkout"], p["tree"], [p["base"], p["head"]]) and
            j["status"] == "completed" and j["conclusion"] == "success" and
            j["started_at"] <= j["finished_at"], "OCI job identity")
    exact(p["artifacts"], PREFIXES, "artifact roles")
    for role, a in p["artifacts"].items():
        exact(a, {"id", "name", "zip_digest", "size", "run_id", "attempt",
                  "head", "created_at"}, "artifact metadata claim")
        require(all(pos(a[k]) for k in ("id", "size", "run_id", "attempt",
                "created_at")) and digest(a["zip_digest"]) and
                a["size"] <= (LARGE if role == "images" else 16 * SMALL) and
                a["name"] == f"{PREFIXES[role]}-{j['run_id']}-{j['attempt']}" and
                (a["run_id"], a["attempt"], a["head"]) ==
                (j["run_id"], j["attempt"], p["head"]) and
                j["started_at"] <= a["created_at"] <= j["finished_at"],
                "artifact identity")
    a = p["artifacts"]
    require(len({v["id"] for v in a.values()}) == 3 and
            len({v["zip_digest"] for v in a.values()}) == 3 and
            a["images"]["created_at"] <= a["descriptors"]["created_at"] <=
            a["runtime"]["created_at"], "artifact roles/order")


def unpack(path, dest, metadata, required, optional=()):
    """No extractall, paths or special files. Bound sizes before copying."""
    require(path.is_file() and not path.is_symlink() and
            path.stat().st_size == metadata["size"] and
            file_digest(path) == metadata["zip_digest"], "provider ZIP bytes")
    with zipfile.ZipFile(path) as z:
        rows = z.infolist()
        names = {i.filename for i in rows}
        require(len(rows) == len(names) and required <= names <= required | set(optional),
                "ZIP member inventory")
        total = 0
        for i in rows:
            limit = LARGE if i.filename.endswith(".tar.gz") else SMALL
            total += i.file_size
            require(not i.is_dir() and not i.flag_bits & 1 and
                    stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG) and
                    0 < i.file_size <= limit and total <= LARGE,
                    "ZIP member type/size")
            with z.open(i) as source, (dest / i.filename).open("xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            require((dest / i.filename).stat().st_size == i.file_size, "ZIP member size")


def validate_runtime(p, plan, observed, tmp):
    j = p["job"]
    for phase in ("before", "after"):
        s = observed[phase]
        exact(s, {"observed_at", "services"}, "runtime snapshot")
        require(pos(s["observed_at"]), "runtime clock")
        exact(s["services"], SERVICES, "runtime services")
        rows = [str(s["observed_at"])]
        for service in SERVICES:
            v = s["services"][service]
            exact(v, {"container_id", "config_digest"}, "runtime service")
            require(type(v["container_id"]) is str and
                    re.fullmatch(r"[0-9a-f]{64}", v["container_id"]) is not None and
                    digest(v["config_digest"]), "runtime service identity")
            rows.append(f"{service} {v['container_id']} {v['config_digest']} true")
        path = tmp / (phase + ".txt")
        path.write_text("\n".join(rows) + "\n", encoding="ascii")
        require(snapshot(path) == s, "runtime snapshot structure")
    before, after = observed["before"], observed["after"]
    require(p["artifacts"]["descriptors"]["created_at"] <= before["observed_at"] <=
            after["observed_at"] <= p["artifacts"]["runtime"]["created_at"],
            "runtime and artifact chronology")
    expected = receipt(plan, before, after, p["schema"], 0, j["finished_at"])
    require(observed == expected and all(type(observed[k]) is int for k in
            ("schema_version", "run_id", "run_attempt", "flyway_failed", "flyway_version")) and
            all(observed[k] is False for k in ("registry_manifest_verified",
                "source_authenticated", "shared_stage_verified", "business_uat_verified",
                "production_authorized", "deployment_authorized")), "runtime receipt")


def assess(p, paths):
    validate_policy(p)
    exact(paths, PREFIXES, "ZIP inputs")
    with tempfile.TemporaryDirectory(prefix="prp-ci-oci-review-") as directory:
        tmp = Path(directory)
        for role, required, optional in (
                ("images", IMAGE_FILES, ()), ("descriptors", DESC_REQUIRED, DESC_OPTIONAL),
                ("runtime", {"OCI-RUNTIME-REVIEW.json"}, ())):
            dest = tmp / role
            dest.mkdir(mode=0o700)
            unpack(Path(paths[role]), dest, p["artifacts"][role], required, optional)
        j = p["job"]
        plan = prepare_plan(tmp / "images", tmp / "descriptors", p["checkout"],
                            p["tree"], p["run_id"], j["attempt"])
        expected_names = DESC_REQUIRED | {
            s + "-image-index.json" for s, image in plan["images"].items()
            if image["image_index_digest"] is not None}
        require({x.name for x in (tmp / "descriptors").iterdir()} == expected_names,
                "descriptor sidecar inventory")
        observed = read_object(tmp / "runtime" / "OCI-RUNTIME-REVIEW.json")
        validate_runtime(p, plan, observed, tmp)
        return {"schema_version": 1, "source": PROFILE, "state": "CI_REVIEW_ONLY",
                "candidate_head": p["head"], "base_claimed": p["base"],
                "checkout": p["checkout"], "tree": p["tree"], "schema": p["schema"],
                "repository": REPO, "run_id": p["run_id"],
                "artifact_attempt": j["attempt"], "latest_attempt_claimed": p["latest_attempt"],
                "oci_job_id_claimed": j["id"], "artifacts": p["artifacts"],
                "images": plan["images"], "descriptor_receipt_digest": plan["descriptor_receipt_digest"],
                "runtime_receipt_digest": file_digest(tmp / "runtime" / "OCI-RUNTIME-REVIEW.json"),
                "provider_zip_bytes_match": True, "descriptor_bytes_match": True,
                "runtime_receipt_correlated": True, "layer_bytes_verified": False,
                "source_authenticated": False, "full_ci_verified": False,
                "registry_manifest_verified": False, "runtime_verified": False,
                "stage_verified": False, "business_uat_verified": False,
                "release_eligible": False, "deployment_authorized": False,
                "production_authorized": False, "live_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, required=True)
    for role in PREFIXES:
        parser.add_argument("--" + role, type=Path, required=True)
    args = parser.parse_args()
    result = assess(read_object(args.policy), {role: getattr(args, role) for role in PREFIXES})
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
