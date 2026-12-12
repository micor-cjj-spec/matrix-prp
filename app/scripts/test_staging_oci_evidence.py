import copy
import json
import unittest
from staging_oci_evidence import (
    assess_oci_evidence, hash_bytes, OCI_MANIFEST, OCI_INDEX, CONFIGS,
    DOCKER_MANIFEST, DOCKER_INDEX, REPO, ENV,
)

NOW = 1700001000


def encode(obj):
    return json.dumps(obj, separators=(",", ":")).encode("utf-8")


def dg(value):
    return "sha256:" + value * 64


def fixture(index=True, docker=False):
    c = {"repository": REPO, "commit": "a"*40, "tree": "b"*40,
         "artifact_digest": dg("c"), "schema": 31}
    media = DOCKER_MANIFEST if docker else OCI_MANIFEST
    expected, raw = {}, {}
    for service in ("backend", "gateway"):
        platform = {"os": "linux", "architecture": "amd64"}
        config = encode({**platform, "rootfs": {"type": "layers", "diff_ids": [dg("d")]},
                         "config": {"Labels": {"org.opencontainers.image.revision": c["commit"],
                                               "service": service}}})
        manifest = encode({"schemaVersion": 2, "mediaType": media,
                           "config": {"mediaType": CONFIGS[media], "size": len(config),
                                      "digest": hash_bytes(config)},
                           "layers": [{"mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
                                       "size": 10, "digest": dg("e")}]})
        child = {"mediaType": media, "size": len(manifest), "digest": hash_bytes(manifest),
                 "platform": platform}
        idx = encode({"schemaVersion": 2, "mediaType": DOCKER_INDEX if docker else OCI_INDEX,
                      "manifests": [child]}) if index else None
        expected[service] = {"manifest_digest": hash_bytes(manifest), "config_digest": hash_bytes(config),
                             "index_digest": hash_bytes(idx) if idx else None, **platform,
                             "variant": None}
        raw[service] = {"manifest": manifest, "config": config, "index": idx}
    images = {k: {f: v[f] for f in ("manifest_digest", "config_digest")}
              for k, v in expected.items()}
    before = {"environment": ENV, "candidate": c.copy(), "observed_at": NOW-30, "images": images}
    after = copy.deepcopy(before)
    after["observed_at"] = NOW-5
    return c, expected, raw, {"before": before, "after": after}


class OciEvidenceTests(unittest.TestCase):
    def check(self, args):
        result = assess_oci_evidence(*args, NOW)
        self.assertEqual(result["state"], "BLOCKED")
        for key in ("source_authenticated", "image_layers_verified", "runtime_verified",
                    "stage_verified", "deployment_authorized", "production_authorized", "live_verified"):
            self.assertIs(result[key], False)
        return result

    def test_platform_manifest_config_and_index_exact_bytes(self):
        for index in (True, False):
            for docker in (True, False):
                result = self.check(fixture(index, docker))
                self.assertTrue(result["descriptor_bytes_match"])
                self.assertTrue(result["runtime_correlation_claimed"])

    def test_historical_config_only_is_missing_not_verified(self):
        c, expected, raw, obs = fixture()
        expected["backend"] = raw["backend"] = None
        obs["before"]["images"]["backend"] = obs["after"]["images"]["backend"] = None
        result = self.check((c, expected, raw, obs))
        self.assertFalse(result["descriptor_bytes_match"])
        self.assertFalse(result["runtime_correlation_claimed"])
        self.assertIn("BACKEND_OCI_DESCRIPTOR_BYTES_MISSING", result["findings"])

    def test_raw_bytes_not_reserialized(self):
        for kind in ("manifest", "config", "index"):
            args = fixture()
            args[2]["backend"][kind] += b" "
            self.assertFalse(self.check(args)["descriptor_bytes_match"])

    def test_config_id_cannot_substitute_for_manifest(self):
        args = fixture()
        args[1]["backend"]["manifest_digest"] = args[1]["backend"]["config_digest"]
        with self.assertRaises(ValueError):
            self.check(args)

    def test_archive_digest_not_manifest_digest(self):
        args = fixture()
        args[1]["backend"]["manifest_digest"] = args[0]["artifact_digest"]
        self.assertFalse(self.check(args)["descriptor_bytes_match"])

    def test_rehashed_manifest_with_wrong_config_reference(self):
        args = fixture(False)
        raw = args[2]["backend"]
        manifest = json.loads(raw["manifest"])
        manifest["config"]["size"] += 1
        raw["manifest"] = encode(manifest)
        args[1]["backend"]["manifest_digest"] = hash_bytes(raw["manifest"])
        self.assertFalse(self.check(args)["descriptor_bytes_match"])

    def test_revision_label_must_match_candidate(self):
        args = fixture(False)
        raw = args[2]["backend"]
        config = json.loads(raw["config"])
        config["config"]["Labels"]["org.opencontainers.image.revision"] = "f"*40
        raw["config"] = encode(config)
        args[1]["backend"]["config_digest"] = hash_bytes(raw["config"])
        manifest = json.loads(raw["manifest"])
        manifest["config"].update(digest=hash_bytes(raw["config"]), size=len(raw["config"]))
        raw["manifest"] = encode(manifest)
        args[1]["backend"]["manifest_digest"] = hash_bytes(raw["manifest"])
        self.assertFalse(self.check(args)["descriptor_bytes_match"])

    def test_index_platform_ambiguity(self):
        args = fixture()
        raw = args[2]["backend"]
        index = json.loads(raw["index"])
        index["manifests"].append(copy.deepcopy(index["manifests"][0]))
        raw["index"] = encode(index)
        args[1]["backend"]["index_digest"] = hash_bytes(raw["index"])
        self.assertFalse(self.check(args)["descriptor_bytes_match"])

    def test_index_wrong_platform(self):
        args = fixture()
        raw = args[2]["backend"]
        index = json.loads(raw["index"])
        index["manifests"][0]["platform"]["architecture"] = "arm64"
        raw["index"] = encode(index)
        args[1]["backend"]["index_digest"] = hash_bytes(raw["index"])
        self.assertFalse(self.check(args)["descriptor_bytes_match"])

    def test_duplicate_json_fields_rejected_even_when_digest_matches(self):
        args = fixture(False)
        raw = args[2]["backend"]
        raw["manifest"] = b'{"schemaVersion":2,' + raw["manifest"][1:]
        args[1]["backend"]["manifest_digest"] = hash_bytes(raw["manifest"])
        self.assertFalse(self.check(args)["descriptor_bytes_match"])

    def test_runtime_candidate_and_config_mismatch_not_byte_failure(self):
        args = fixture()
        obs = args[3]
        obs["before"]["candidate"]["commit"] = "f"*40
        obs["after"]["images"]["backend"]["config_digest"] = dg("f")
        result = self.check(args)
        self.assertTrue(result["descriptor_bytes_match"])
        self.assertFalse(result["runtime_correlation_claimed"])
        self.assertIn("RUNTIME_TARGET_OR_CANDIDATE_MISMATCH", result["findings"])

    def test_stale_missing_wrong_target_or_unordered_runtime(self):
        for key, value in (("environment", "production"), ("observed_at", NOW-901),
                           ("observed_at", NOW+1), ("observed_at", NOW-40)):
            args = fixture()
            args[3]["after"][key] = value
            self.assertFalse(self.check(args)["runtime_correlation_claimed"])
        args = fixture()
        args[3]["before"] = None
        self.assertFalse(self.check(args)["runtime_correlation_claimed"])

    def test_no_mutation_and_no_raw_config_in_result(self):
        args = fixture()
        original = copy.deepcopy(args)
        result = self.check(args)
        self.assertEqual(args, original)
        self.assertNotIn("Labels", json.dumps(result))
        self.assertNotIn("diff_ids", json.dumps(result))

    def test_integration_into_existing_review_is_advisory(self):
        from test_release_evidence import fixture as release_fixture
        from test_staging_release_evidence_review import projection
        from staging_release_evidence_review import build_review
        bundle = release_fixture(True)
        c, expected, raw, obs = fixture()
        snapshot = {"candidate_tree": c["tree"], "expected": expected, "raw_bytes": raw, "runtime": obs}
        report = build_review(bundle, projection(), oci_snapshot=snapshot, oci_now=NOW)
        self.assertEqual(report["state"], "HELD")
        self.assertIn("oci:OCI_BUILD_TREE_UNBOUND", report["blockers"])
        self.assertFalse(report["offline_oci_review"]["live_verified"])
        self.assertFalse(report["production_authorized"])
