import copy
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from collect_review_oci_descriptors import collect_archive
from staging_oci_evidence import hash_bytes, OCI_MANIFEST, OCI_INDEX
from test_staging_oci_evidence import fixture, encode


def blob(digest):
    return "blobs/sha256/" + digest.split(":", 1)[1]


def archive_entries(nested=False):
    candidate, expected, images, _ = fixture(index=False)
    exp, raw = expected["backend"], images["backend"]
    # CI-only label is required by the real exporter.
    config = json.loads(raw["config"])
    config["config"]["Labels"]["prp.release-authorized"] = "false"
    conf = encode(config)
    conf_id = hash_bytes(conf)
    manifest = json.loads(raw["manifest"])
    manifest["config"].update(size=len(conf), digest=conf_id)
    manifest_raw = encode(manifest)
    manifest_id = hash_bytes(manifest_raw)
    entry = {"mediaType": OCI_MANIFEST, "size": len(manifest_raw), "digest": manifest_id,
             "platform": {"os": "linux", "architecture": "amd64"}}
    rows = [(blob(conf_id), conf), (blob(manifest_id), manifest_raw)]
    if nested:
        idx = encode({"schemaVersion": 2, "mediaType": OCI_INDEX, "manifests": [entry]})
        idx_id = hash_bytes(idx)
        rows.append((blob(idx_id), idx))
        entry = {"mediaType": OCI_INDEX, "size": len(idx), "digest": idx_id}
    root = encode({"schemaVersion": 2, "manifests": [entry]})
    rows += [("index.json", root), ("oci-layout", b'{"imageLayoutVersion":"1.0.0"}')]
    return candidate["commit"], conf_id, manifest_id, rows


def write_archive(path, rows):
    with tarfile.open(path, "w:gz") as archive:
        for name, raw in rows:
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            archive.addfile(info, io.BytesIO(raw))


class ReviewDescriptorCaptureTests(unittest.TestCase):
    def run_rows(self, revision, conf_id, rows):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "image.tar.gz"
            write_archive(path, rows)
            return collect_archive(path, revision, conf_id)

    def test_preserve_exact_platform_bytes_and_optional_index(self):
        for nested in (False, True):
            revision, conf_id, manifest_id, rows = archive_entries(nested)
            report, raw = self.run_rows(revision, conf_id, rows)
            self.assertEqual(report["state"], "OCI_LAYOUT_DESCRIPTOR_BYTES_MATCH")
            self.assertEqual(report["platform_manifest_digest"], manifest_id)
            self.assertEqual(hash_bytes(raw["platform-manifest.json"]), manifest_id)
            self.assertEqual(hash_bytes(raw["config.json"]), conf_id)
            self.assertEqual(raw["layout-index.json"], dict(rows)["index.json"])
            self.assertIsNone(report["registry_manifest_digest"])
            self.assertEqual("image-index.json" in raw, nested)

    def test_legacy_docker_save_never_synthesizes_manifest(self):
        revision, conf_id, _, _ = archive_entries()
        report, raw = self.run_rows(revision, conf_id, [("manifest.json", b"[]")])
        self.assertEqual(report["state"], "OCI_DESCRIPTOR_BYTES_NOT_AVAILABLE")
        self.assertIsNone(report["platform_manifest_digest"])
        self.assertEqual(raw, {})

    def test_partial_layout_is_invalid(self):
        revision, conf_id, _, rows = archive_entries()
        with self.assertRaises(ValueError):
            self.run_rows(revision, conf_id, [(k, v) for k, v in rows if k != "oci-layout"])

    def test_corrupt_content_addressed_manifest_fails(self):
        revision, conf_id, manifest_id, rows = archive_entries()
        rows = [(k, v+b" " if k == blob(manifest_id) else v) for k, v in rows]
        with self.assertRaises(ValueError):
            self.run_rows(revision, conf_id, rows)

    def test_duplicate_archive_members_rejected(self):
        revision, conf_id, _, rows = archive_entries()
        with self.assertRaises(ValueError):
            self.run_rows(revision, conf_id, rows+[rows[0]])

    def test_wrong_config_or_revision_rejected(self):
        revision, conf_id, _, rows = archive_entries()
        with self.assertRaises(ValueError):
            self.run_rows(revision, "sha256:"+"f"*64, rows)
        with self.assertRaises(ValueError):
            self.run_rows("f"*40, conf_id, rows)

    def test_duplicate_platform_candidate_rejected(self):
        revision, conf_id, _, rows = archive_entries()
        root = json.loads(dict(rows)["index.json"])
        root["manifests"].append(copy.deepcopy(root["manifests"][0]))
        rows = [(k, encode(root) if k == "index.json" else v) for k, v in rows]
        with self.assertRaises(ValueError):
            self.run_rows(revision, conf_id, rows)
