import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from staging_ci_oci_review_intake import (JOB, PREFIXES, PROFILE, validate_policy,
                                          validate_runtime, unpack, assess)
from review_oci_runtime import receipt, prepare_plan
from collect_review_oci_descriptors import collect_archive, SERVICE_ARCHIVES, file_digest
from test_collect_review_oci_descriptors import write_archive, blob
from test_staging_oci_evidence import fixture, encode
from staging_oci_evidence import hash_bytes, OCI_MANIFEST
from unittest.mock import patch


def dg(c):
    return "sha256:" + c * 64


def policy():
    p = {"schema_version": 1, "profile": PROFILE,
         "repository": "micor-cjj-spec/matrix-prp", "branch": "feat/test",
         "head": "a"*40, "base": "b"*40, "checkout": "c"*40, "tree": "d"*40,
         "schema": 31, "run_id": 1, "latest_attempt": 2,
         "job": {"id": 9, "name": JOB, "run_id": 1, "attempt": 1, "head": "a"*40,
                 "checkout": "c"*40, "tree": "d"*40, "parents": ["b"*40, "a"*40],
                 "status": "completed", "conclusion": "success",
                 "started_at": 100, "finished_at": 200}, "artifacts": {}}
    for i, role in enumerate(PREFIXES):
        p["artifacts"][role] = {"id": i+1, "name": f"{PREFIXES[role]}-1-1",
                                "zip_digest": dg(str(i)), "size": 10, "run_id": 1,
                                "attempt": 1, "head": p["head"],
                                "created_at": (110, 120, 170)[i]}
    return p


class CurrentSourceIntakeTests(unittest.TestCase):
    def test_original_artifact_attempt_preserved_after_job_retry(self):
        validate_policy(policy())
        for key, value in (("attempt", 2), ("head", "f"*40), ("run_id", 2),
                           ("name", "release.tar.gz")):
            p = policy()
            p["artifacts"]["images"][key] = value
            with self.assertRaises(ValueError):
                validate_policy(p)

    def test_checkout_parents_job_success_and_distinct_artifacts(self):
        for key, value in (("parents", ["a"*40, "b"*40]), ("tree", "f"*40),
                           ("conclusion", "failure"), ("attempt", 3)):
            p = policy()
            p["job"][key] = value
            with self.assertRaises(ValueError):
                validate_policy(p)
        p = policy()
        p["artifacts"]["runtime"]["id"] = p["artifacts"]["images"]["id"]
        with self.assertRaises(ValueError):
            validate_policy(p)

    def test_receipt_correlates_exact_schema_and_no_authority(self):
        p = policy()
        plan = {"schema_version": 1, "run_id": 1, "run_attempt": 1,
                "images": {"backend": {"config_digest": dg("a")},
                           "gateway": {"config_digest": dg("b")}}}
        before = {"observed_at": 130, "services": {
            service: {"container_id": str(i)*64, "config_digest": dg(c)}
            for i, (service, c) in enumerate(zip(("backend", "gateway", "mysql"), "abc"), 1)}}
        after = copy.deepcopy(before)
        after["observed_at"] = 150
        observed = receipt(plan, before, after, 31, 0, 200)
        with tempfile.TemporaryDirectory() as d:
            validate_runtime(p, plan, observed, Path(d))
        for key, value in (("production_authorized", True), ("flyway_version", 30),
                           ("flyway_failed", False), ("result", "PASS")):
            bad = dict(observed, **{key: value})
            with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
                validate_runtime(p, plan, bad, Path(d))
        bad = copy.deepcopy(observed)
        bad["after"]["services"]["mysql"]["container_id"] = "4"*64
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            validate_runtime(p, plan, bad, Path(d))

    def test_zip_fixed_members_and_actual_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "artifact.zip"
            dest = root / "dest"
            dest.mkdir()
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("receipt.json", "{}")
            def metadata():
                return {"size": path.stat().st_size,
                        "zip_digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}
            unpack(path, dest, metadata(), {"receipt.json"})
            self.assertEqual((dest / "receipt.json").read_bytes(), b"{}")
            with self.assertRaises(ValueError):
                unpack(path, dest, dict(metadata(), zip_digest=dg("a")), {"receipt.json"})
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("../escape", "{}")
            with self.assertRaises(ValueError):
                unpack(path, dest, metadata(), {"receipt.json"})
            self.assertFalse((root / "escape").exists())

    def test_invalid_input_fails_before_review(self):
        p = policy()
        p["artifacts"]["runtime"]["attempt"] = 2
        with patch("staging_ci_oci_review_intake.prepare_plan") as plan:
            with self.assertRaises(ValueError):
                assess(p, {})
            plan.assert_not_called()

    def test_actual_three_zip_intake_with_existing_oci_fixture(self):
        p = policy()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source, desc, runtime = (root / k for k in ("images", "descriptors", "runtime"))
            for directory in (source, desc, runtime):
                directory.mkdir()
            _, _, raw, _ = fixture(index=False)
            meta = {"schema_version": 1, "status": "CI_REVIEW_ONLY_NO_RELEASE_AUTHORITY",
                    "github_source_checkout_sha": p["checkout"], "no_host_deployment": True,
                    "no_registry_push": True, "no_g0_b2_approval": True,
                    "production_prp_database_touched": False, "mcp_writes_enabled": False}
            reports, sums = {}, []
            for service, (name, key) in SERVICE_ARCHIVES.items():
                config = json.loads(raw[service]["config"])
                config["config"]["Labels"].update({
                    "org.opencontainers.image.revision": p["checkout"],
                    "prp.release-authorized": "false"})
                config_bytes = encode(config)
                config_id = hash_bytes(config_bytes)
                manifest = json.loads(raw[service]["manifest"])
                manifest["config"].update(size=len(config_bytes), digest=config_id)
                manifest_bytes = encode(manifest)
                manifest_id = hash_bytes(manifest_bytes)
                entry = {"mediaType": OCI_MANIFEST, "size": len(manifest_bytes),
                         "digest": manifest_id,
                         "platform": {"os": "linux", "architecture": "amd64"}}
                write_archive(source / name, [
                    (blob(config_id), config_bytes), (blob(manifest_id), manifest_bytes),
                    ("index.json", encode({"schemaVersion": 2, "manifests": [entry]})),
                    ("oci-layout", b'{"imageLayoutVersion":"1.0.0"}')])
                meta[key] = config_id
                report, sidecars = collect_archive(source / name, p["checkout"], config_id)
                reports[service] = report
                sums.append(report["archive_sha256"].split(":", 1)[1] + "  " + name + "\n")
                for filename, data in sidecars.items():
                    (desc / (service + "-" + filename)).write_bytes(data)
            (source / "REVIEW-MANIFEST.json").write_bytes(encode(meta))
            (source / "SHA256SUMS").write_text("".join(sums), encoding="ascii")
            descriptor = {"schema_version": 1, "repository": p["repository"],
                          "source": "ci_docker_save_oci_layout_only",
                          "checkout_commit": p["checkout"], "checkout_tree": p["tree"],
                          "run_id": p["run_id"], "run_attempt": 1, "images": reports,
                          "descriptor_bytes_available": True, "registry_manifest_verified": False,
                          "stage_verified": False, "production_authorized": False}
            (desc / "OCI-DESCRIPTOR-REVIEW.json").write_bytes(encode(descriptor))
            plan = prepare_plan(source, desc, p["checkout"], p["tree"], 1, 1)
            before = {"observed_at": 130, "services": {
                service: {"container_id": str(i)*64,
                          "config_digest": reports[service]["config_digest"]
                          if service in reports else dg("c")}
                for i, service in enumerate(("backend", "gateway", "mysql"), 1)}}
            after = copy.deepcopy(before)
            after["observed_at"] = 150
            (runtime / "OCI-RUNTIME-REVIEW.json").write_bytes(
                encode(receipt(plan, before, after, 31, 0, 200)))
            paths = {}
            for role, directory in (("images", source), ("descriptors", desc), ("runtime", runtime)):
                path = root / (role + ".zip")
                with zipfile.ZipFile(path, "w") as z:
                    for file in directory.iterdir():
                        z.write(file, file.name)
                p["artifacts"][role].update(size=path.stat().st_size, zip_digest=file_digest(path))
                paths[role] = path
            result = assess(p, paths)
            self.assertEqual(result["state"], "CI_REVIEW_ONLY")
            self.assertEqual((result["artifact_attempt"], result["latest_attempt_claimed"]), (1, 2))
            self.assertTrue(result["provider_zip_bytes_match"])
            self.assertTrue(result["runtime_receipt_correlated"])
            for key in ("source_authenticated", "full_ci_verified", "registry_manifest_verified",
                        "stage_verified", "release_eligible", "production_authorized",
                        "deployment_authorized", "layer_bytes_verified"):
                self.assertIs(result[key], False)
            p["schema"] = 30
            with self.assertRaises(ValueError):
                assess(p, paths)
