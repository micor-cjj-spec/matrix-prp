"""Offline checks for the disposable Keycloak metadata classifier."""
import subprocess
import unittest
from unittest.mock import patch, call

import ci_chatgpt_cimd_pkce as probe


class ParserEvidence(unittest.TestCase):
    def classify(self, stderr, status=0, stdout=b""):
        result = subprocess.CompletedProcess([], status, stdout, stderr)
        with patch("subprocess.run", return_value=result) as run:
            value = probe.chatgpt_parser_blocker("2026-01-01T00:00:01+00:00")
            self.assertEqual(run.call_args.args[0][2:4], ["--since", "2026-01-01T00:00:01+00:00"])
            return value

    def test_ip_range(self):
        self.assertEqual(self.classify(b'Unrecognized field "client_ip_ranges_uri"'), "client_ip_ranges_uri")

    def test_methods(self):
        self.assertEqual(self.classify(b'', stdout=b'Unrecognized field "token_endpoint_auth_methods_supported"'),
                         "token_endpoint_auth_methods_supported")

    def test_unknown_ambiguous_and_failed_read(self):
        known = b'Unrecognized field "client_ip_ranges_uri"'
        for message in (b"", b"HTTP 400", b'Unrecognized field "client_ip_ranges_uri_other"',
                        known + b'\nUnrecognized field "other"'):
            self.assertIsNone(self.classify(message))
        self.assertIsNone(self.classify(known, 1))

    def test_no_fallback_without_matching_evidence(self):
        for status, evidence in ((400, None), (500, "client_ip_ranges_uri")):
            error = RuntimeError(f"S256_AUTHORIZATION_NOT_ACCEPTED_HTTP_{status}_UNCLASSIFIED")
            with patch.multiple(probe, admin_token=lambda: None, configure=lambda _: None), \
                    patch.object(probe, "require_pkce_result", side_effect=error), \
                    patch.object(probe, "chatgpt_parser_blocker", return_value=evidence), \
                    patch.object(probe, "ensure_offline_access") as prereg:
                with self.assertRaises(RuntimeError):
                    probe.main()
                prereg.assert_not_called()

    def test_specific_http_error_takes_precedence_over_parser_log(self):
        for category in ("INVALID_REDIRECT", "INVALID_SCOPE", "INVALID_TARGET",
                         "METADATA_FETCH_FAILED", "CLIENT_NOT_FOUND", "PKCE_POLICY_REJECTED",
                         "INVALID_CLIENT_METADATA", "UNCLASSIFIED_EXTRA"):
            with self.subTest(category=category), \
                    patch.multiple(probe, admin_token=lambda: None, configure=lambda _: None), \
                    patch.object(probe, "auth_request", return_value=(400, None, "", category)), \
                    patch.object(probe, "chatgpt_parser_blocker", return_value="client_ip_ranges_uri") as logs, \
                    patch.object(probe, "ensure_offline_access", side_effect=AssertionError("unexpected fallback")):
                with self.assertRaisesRegex(RuntimeError, "^S256_AUTHORIZATION_NOT_ACCEPTED_HTTP_400_" + category + "$"):
                    probe.main()
                logs.assert_not_called()

    def test_prereg_still_checks_full_scope_and_pkce(self):
        error = RuntimeError("S256_AUTHORIZATION_NOT_ACCEPTED_HTTP_400_UNCLASSIFIED")
        with patch.multiple(probe, admin_token=lambda: None, configure=lambda _: None,
                            ensure_offline_access=lambda _: None, install_exact_preregistered=lambda _: None,
                            disable_dynamic_cimd_after_preregistration=lambda _: None,
                            verify_persisted=lambda _: None, verify_authorization_error_issuer=lambda: None), \
                patch.object(probe, "require_pkce_result", side_effect=[error, None, None, None, None]) as check, \
                patch.object(probe, "chatgpt_parser_blocker", return_value="client_ip_ranges_uri"), \
                patch("builtins.print"):
            probe.main()
            self.assertEqual(check.call_args_list, [call("S256"), call("S256"),
                             call("S256", scope="openid offline_access prp.tasks.read"),
                             call("missing"), call("plain")])
