import base64
import copy
import subprocess
import tempfile
import unittest
from pathlib import Path

import staging_authenticated_receipts as auth
import staging_receipt_replay_rehearsal as ledger
import staging_signer_manifest_rehearsal as manifest
import test_staging_authenticated_receipts as signed


class ManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        signed.SignedReceiptTests.setUpClass()
        cls.addClassCleanup(signed.SignedReceiptTests.tearDownClass)
        cls.root_dir = tempfile.TemporaryDirectory(prefix="prp-manifest-test-")
        cls.addClassCleanup(cls.root_dir.cleanup)
        cls.root = Path(cls.root_dir.name)
        cls.private = cls.root / "root.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519",
                        "-out", str(cls.private)], check=True, capture_output=True)
        cls.public = subprocess.check_output(["openssl", "pkey", "-in", str(cls.private),
                                              "-pubout"], text=True)
        cls.pin = auth.sha256(auth._public_key_der(cls.public))

    def setUp(self):
        self.fixture = signed.SignedReceiptTests()
        self.candidate, self.projection, self.bundle = self.fixture.bundle()
        self.inventory = {
            "schema_version": 1, "environment": auth.ENV, "generation": 3,
            "issued_at": signed.NOW-20, "expires_at": signed.NOW+300,
            "revoked_spki": [], "signers": [
                {"key_id": key, "role": row["role"],
                 "spki": base64.b64encode(auth._public_key_der(row["public_key_pem"])).decode(),
                 "not_before": row["not_before"], "not_after": row["not_after"]}
                for key, row in self.fixture.trust_store.items()],
        }
        self.temp = tempfile.TemporaryDirectory(prefix=ledger.PREFIX)
        self.addCleanup(self.temp.cleanup)
        ledger.create(self.temp.name)

    def sign(self, doc):
        msg = self.root / "message.bin"
        msg.write_bytes(manifest.message(doc))
        raw = subprocess.check_output(["openssl", "pkeyutl", "-sign", "-inkey",
                                       str(self.private), "-rawin", "-in", str(msg)])
        return base64.b64encode(raw).decode()

    def run_review(self, doc=None, sig=None, pin=None, generation=3, digest=None):
        doc = self.inventory if doc is None else doc
        return manifest.review_and_reserve(
            self.temp.name, self.candidate, self.projection, self.bundle, signed.NOW,
            doc, self.sign(doc) if sig is None else sig, self.public,
            self.pin if pin is None else pin,
            auth.sha256(manifest.message(doc)) if digest is None else digest, generation)

    def test_valid_manifest_then_replay(self):
        out = self.run_review()
        self.assertEqual(out["signer_manifest_generation"], 3)
        self.assertFalse(out["trusted_key_provenance_verified"])
        self.assertFalse(out["deployment_authorized"])
        with self.assertRaisesRegex(ValueError, "NONCE_REPLAY"):
            self.run_review()

    def test_rollback_generation_and_exact_digest(self):
        for options in ({"generation":4}, {"digest":"sha256:"+"0"*64}):
            with self.assertRaises(ValueError):
                self.run_review(**options)
        self.run_review()

    def test_wrong_root_and_signature(self):
        with self.assertRaises(ValueError):
            self.run_review(pin="sha256:"+"0"*64)
        with self.assertRaises(ValueError):
            self.run_review(sig=base64.b64encode(b"x"*64).decode())
        self.run_review()

    def test_revoked_and_duplicate_key(self):
        for mode in ("revoked","duplicate","root"):
            doc = copy.deepcopy(self.inventory)
            if mode == "revoked":
                doc["revoked_spki"] = [auth.sha256(base64.b64decode(doc["signers"][0]["spki"]))]
            elif mode == "duplicate":
                doc["signers"][1]["spki"] = doc["signers"][0]["spki"]
            else:
                doc["signers"][1]["spki"] = base64.b64encode(auth._public_key_der(self.public)).decode()
            with self.assertRaisesRegex(ValueError, "ROOT_REUSE_DUPLICATE_OR_REVOKED_KEY"):
                self.run_review(doc=doc)
        self.run_review()

    def test_missing_duplicate_role_and_inactive(self):
        for mode in ("missing","duplicate","inactive"):
            doc = copy.deepcopy(self.inventory)
            if mode == "missing":
                doc["signers"].pop()
            elif mode == "duplicate":
                doc["signers"][1]["role"] = doc["signers"][0]["role"]
            else:
                doc["signers"][1]["not_after"] = signed.NOW
            with self.assertRaises(ValueError):
                self.run_review(doc=doc)
        self.run_review()

    def test_expired_future_manifest_wrong_environment(self):
        for edit in ({"expires_at":signed.NOW}, {"issued_at":signed.NOW+1},
                     {"environment":"production"}):
            with self.assertRaises(ValueError):
                self.run_review(doc={**self.inventory, **edit})
        self.run_review()

    def test_signed_manifest_tamper(self):
        sig = self.sign(self.inventory)
        doc = {**self.inventory, "expires_at":signed.NOW+301}
        with self.assertRaisesRegex(ValueError, "MANIFEST_SIGNATURE_INVALID"):
            self.run_review(doc=doc, sig=sig)
        self.run_review()
