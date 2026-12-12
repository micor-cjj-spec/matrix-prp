"""CI-only exported OCI runtime binding. No host, network or release authority."""
import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from collect_review_oci_descriptors import collect_archive, file_digest, parse, SERVICE_ARCHIVES
from staging_oci_evidence import require
from release_evidence import sha, digest

REPO = "micor-cjj-spec/matrix-prp"
SERVICES = ("backend", "gateway", "mysql")
MAX_JSON = 2 * 1024 * 1024


def read_object(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_JSON)
    return parse(path.read_bytes())


def write_object(path, value):
    with path.open("x", encoding="utf-8") as output:
        os.chmod(path, 0o600)
        json.dump(value, output, sort_keys=True, indent=2)
        output.write("\n")


def prepare_plan(source, descriptors, revision, tree, run, attempt):
    require(source.is_dir() and not source.is_symlink() and
            descriptors.is_dir() and not descriptors.is_symlink())
    meta = read_object(source / "REVIEW-MANIFEST.json")
    desc = read_object(descriptors / "OCI-DESCRIPTOR-REVIEW.json")
    require(meta.get("schema_version") == 1 and
            meta.get("status") == "CI_REVIEW_ONLY_NO_RELEASE_AUTHORITY" and
            meta.get("github_source_checkout_sha") == revision and
            meta.get("no_host_deployment") is True and meta.get("no_registry_push") is True and
            meta.get("no_g0_b2_approval") is True and
            meta.get("production_prp_database_touched") is False and
            meta.get("mcp_writes_enabled") is False)
    require(desc.get("schema_version") == 1 and desc.get("repository") == REPO and
            desc.get("source") == "ci_docker_save_oci_layout_only" and
            desc.get("checkout_commit") == revision and desc.get("checkout_tree") == tree and
            desc.get("run_id") == run and desc.get("run_attempt") == attempt and
            desc.get("descriptor_bytes_available") is True and
            desc.get("registry_manifest_verified") is False and
            desc.get("stage_verified") is False and desc.get("production_authorized") is False)
    require(type(desc.get("images")) is dict and set(desc["images"]) == set(SERVICES[:2]))
    images = {}
    sums = []
    for service, (archive, key) in SERVICE_ARCHIVES.items():
        config = meta.get(key)
        require(digest(config))
        # Re-read the actual archive; do not trust the earlier sidecar as input.
        report, raw = collect_archive(source / archive, revision, config)
        require(report["state"] == "OCI_LAYOUT_DESCRIPTOR_BYTES_MATCH" and
                report == desc["images"][service] and digest(report["platform_manifest_digest"]))
        for name, value in raw.items():
            path = descriptors / (service + "-" + name)
            require(path.is_file() and not path.is_symlink() and path.stat().st_size == len(value)
                    and path.read_bytes() == value)
        images[service] = report
        sums.append(report["archive_sha256"].split(":", 1)[1] + "  " + archive + "\n")
    require(images["backend"]["config_digest"] != images["gateway"]["config_digest"])
    sums_path = source / "SHA256SUMS"
    require(sums_path.is_file() and not sums_path.is_symlink() and
            sums_path.stat().st_size <= 1024 and sums_path.read_text(encoding="ascii") == "".join(sums))
    return {"schema_version": 1, "repository": REPO, "checkout_commit": revision,
            "checkout_tree": tree, "run_id": run, "run_attempt": attempt, "images": images,
            "descriptor_receipt_digest": file_digest(descriptors / "OCI-DESCRIPTOR-REVIEW.json")}


def snapshot(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2048)
    lines = path.read_text(encoding="ascii").splitlines()
    require(len(lines) == 4 and re.fullmatch(r"[1-9][0-9]{0,19}", lines[0]) is not None)
    services = {}
    for line in lines[1:]:
        fields = line.split()
        require(len(fields) == 4)
        name, container, image, running = fields
        require(name in SERVICES and name not in services and
                re.fullmatch(r"[0-9a-f]{64}", container) is not None and
                digest(image) and running == "true")
        services[name] = {"container_id": container, "config_digest": image}
    require(set(services) == set(SERVICES) and len({v["container_id"] for v in services.values()}) == 3)
    return {"observed_at": int(lines[0]), "services": services}


def receipt(plan, before, after, schema, failed, now):
    require(type(schema) is int and schema > 0 and type(failed) is int and failed == 0)
    require(0 <= now - before["observed_at"] <= 900 and
            before["observed_at"] <= after["observed_at"] <= now and
            before["services"] == after["services"])
    for service in SERVICES[:2]:
        require(before["services"][service]["config_digest"] == plan["images"][service]["config_digest"])
    return {**plan, "source": "disposable_ci_exported_oci_runtime", "result": "PASS_CI_ONLY",
            "before": before, "after": after, "flyway_version": schema, "flyway_failed": failed,
            "checks": ["health", "web", "migration_policy", "flyway", "mcp_tables",
                       "wrong_host_denied", "wrong_api_prefix_denied"],
            "registry_manifest_verified": False, "source_authenticated": False,
            "shared_stage_verified": False, "business_uat_verified": False,
            "production_authorized": False, "deployment_authorized": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "finish"))
    p.add_argument("--schema", type=int)
    p.add_argument("--failed", type=int)
    args = p.parse_args()
    env = os.environ
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], text=True).strip()
    require(env.get("GITHUB_ACTIONS") == "true" and env.get("RUNNER_OS") == "Linux" and
            env.get("GITHUB_REPOSITORY") == REPO and sha(revision) and sha(tree) and
            revision == env.get("GITHUB_SHA") and env.get("RUNNER_TEMP") and
            re.fullmatch(r"[1-9][0-9]{0,19}", env.get("GITHUB_RUN_ID", "")) is not None and
            re.fullmatch(r"[1-9][0-9]{0,9}", env.get("GITHUB_RUN_ATTEMPT", "")) is not None)
    temp = Path(env["RUNNER_TEMP"])
    dest = temp / "prp-reviewed-oci-runtime"
    run, attempt = int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_ATTEMPT"])
    if args.action == "prepare":
        require(args.schema is None and args.failed is None)
        plan = prepare_plan(temp / "prp-reviewed-oci-images", temp / "prp-reviewed-oci-descriptors",
                            revision, tree, run, attempt)
        dest.mkdir(mode=0o700)
        write_object(dest / "PLAN.json", plan)
        print(plan["images"]["backend"]["config_digest"], plan["images"]["gateway"]["config_digest"])
    else:
        import time
        require(dest.is_dir() and not dest.is_symlink())
        plan = read_object(dest / "PLAN.json")
        require((plan["checkout_commit"], plan["checkout_tree"], plan["run_id"], plan["run_attempt"]) ==
                (revision, tree, run, attempt))
        result = receipt(plan, snapshot(dest / "before.txt"), snapshot(dest / "after.txt"),
                         args.schema, args.failed, int(time.time()))
        write_object(dest / "OCI-RUNTIME-REVIEW.json", result)
        print("EXPORTED_OCI_RUNTIME_IDENTITY=PASS_CI_ONLY")
        print("SHARED_STAGE_VERIFIED=FALSE")


if __name__ == "__main__":
    main()
