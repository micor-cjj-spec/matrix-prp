"""Closed admission and file permission regression; no live keys/network."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import host_ingress as i
from protocol import InvalidJob, canonical


class IngressTests(unittest.TestCase):
    def test_closed_lease_blocks_before_key_or_store_or_network(self):
        with patch.object(i, "admission_enabled", return_value=False), \
             patch.object(i, "identities") as keys, \
             patch.object(i, "request_store") as store, \
             patch.object(i, "accept") as accept:
            with self.assertRaises(InvalidJob):
                i.process_event(b"{}")
            keys.assert_not_called()
            store.assert_not_called()
            accept.assert_not_called()

    def test_bounded_event_before_keys(self):
        with patch.object(i, "admission_enabled", return_value=True), \
             patch.object(i, "_OWNER_LOOKUP") as lookup, \
             patch.object(i, "identities") as keys:
            for raw in (b"", b"x"*(i.MAX_EVENT+1), b"[]", b'{"x":1,"x":2}'):
                with self.assertRaises(InvalidJob):
                    i.process_event(raw)
            keys.assert_not_called()
            lookup.assert_not_called()

    def test_valid_lease_alone_cannot_authorize_private_access(self):
        with patch.object(i.os.path, "lexists", return_value=False), \
             patch.object(i, "read_private", return_value=canonical(
                 {"version": 1, "issuedAt": 100, "expiresAt": 200})) as read, \
             patch.object(i, "identities") as keys, \
             patch.object(i, "request_store") as store, \
             patch.object(i, "accept") as accept:
            with self.assertRaisesRegex(InvalidJob, "^independent verifier unavailable$"):
                i.process_event(canonical({"action": "created"}), lambda: 150)
            read.assert_called_once_with(i.LEASE, 0o600, 1024)
            keys.assert_not_called()
            store.assert_not_called()
            accept.assert_not_called()

    def test_recheck_after_authentication_before_store_mutation(self):
        store = Mock()
        guard = i.GuardedStore(store, lambda: 150)
        with patch.object(i, "admission_enabled", return_value=False):
            with self.assertRaises(InvalidJob):
                guard.apply({}, 42, b"pin", lambda: 150)
        store.apply.assert_not_called()
        with patch.object(i, "admission_enabled", return_value=True):
            guard.apply({}, 42, b"pin", lambda: 150)
        store.apply.assert_called_once()

    def test_fixed_identity_permissions_and_no_links(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "recipient.key"
            p.write_bytes(b"fixture")
            p.chmod(0o600)
            uid = os.geteuid()
            # Temporary fixture parent is under /tmp; production checks every
            # ancestor independently, without this test-only patch.
            with patch.object(i.controller, "trusted_directory"):
                self.assertEqual(i.read_private(p, 0o600, 16, uid), b"fixture")
                p.chmod(0o644)
                with self.assertRaises(InvalidJob):
                    i.read_private(p, 0o600, 16, uid)
                p.chmod(0o600)
                link = p.with_name("link")
                os.link(p, link)
                with self.assertRaises(InvalidJob):
                    i.read_private(p, 0o600, 16, uid)
                link.unlink()
                link.symlink_to(p)
                with self.assertRaises(OSError):
                    i.read_private(link, 0o600, 16, uid)

    def test_dedicated_config_and_store_composition(self):
        keys = tuple(b"fixture-" + bytes([n]) for n in range(5))
        store = Mock()
        with patch.object(i, "admission_enabled", return_value=True), \
             patch.object(i, "_OWNER_LOOKUP") as lookup, \
             patch.object(i, "identities", return_value=keys), \
             patch.object(i, "request_store", return_value=store), \
             patch.object(i, "accept", return_value="encrypted-fixture") as accept:
            self.assertEqual(i.process_event(canonical({"action": "created"})),
                             "encrypted-fixture")
            args = accept.call_args.args
            self.assertEqual(args[1:3], (i.REPOSITORY, "refs/heads/main"))
            self.assertIs(args[3].store, store)
            self.assertEqual(args[4:9], keys)
            self.assertIs(args[9], lookup)


if __name__ == "__main__":
    unittest.main()
