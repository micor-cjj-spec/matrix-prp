#!/usr/bin/env python3
"""Preserved #130 exact-client inline JWKS code/refresh regression. Disposable CI only."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import quote
from urllib.request import build_opener, ProxyHandler
from unittest.mock import patch

import ci_chatgpt_cimd_pkce as cimd
import ci_chatgpt_exact_client_authcode as exact
from ci_embedded_jwks_rotation import keypair
from ci_static_client_jwt import assertion, ASSERTION_TYPE, TOKEN_ENDPOINT

CONTAINER = "prp-mcp-keycloak-ci"
IMAGES = {"quay.io/keycloak/keycloak:26.8.0", "quay.io/keycloak/keycloak:26.8.1"}


def inspect_container(template):
    result = subprocess.run(["docker", "inspect", "--format", template, CONTAINER],
                            capture_output=True, text=True, timeout=8, check=False)
    if result.returncode:
        raise RuntimeError("DISPOSABLE_CONTAINER_REQUIRED")
    return result.stdout.strip()


def guard():
    exact.assert_disposable()
    parts = inspect_container('{{.Name}}|{{.State.Running}}|{{.Config.Image}}|{{index .Config.Labels "prp.disposable-ci"}}').split("|")
    if (len(parts) != 4 or parts[0] != "/" + CONTAINER or parts[1] != "true"
            or parts[2] not in IMAGES or parts[3] != "true"):
        raise RuntimeError("DISPOSABLE_CONTAINER_REQUIRED")
    ports = json.loads(inspect_container("{{json .NetworkSettings.Ports}}"))
    if ports.get("8080/tcp") != [{"HostIp": "127.0.0.1", "HostPort": "18080"}]:
        raise RuntimeError("DISPOSABLE_LOOPBACK_REQUIRED")


def check_guard():
    valid = "/prp-mcp-keycloak-ci|true|quay.io/keycloak/keycloak:26.8.0|true"
    for bad in ("/other|true|quay.io/keycloak/keycloak:26.8.0|true",
                valid.replace("|true|", "|false|", 1), valid.replace(":26.8.0", ":latest"),
                valid.rsplit("|", 1)[0] + "|<no value>"):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, bad, "")):
            try:
                guard()
            except RuntimeError as exc:
                if str(exc) != "DISPOSABLE_CONTAINER_REQUIRED":
                    raise
            else:
                raise RuntimeError("GUARD_NEGATIVE_ACCEPTED")
    for code, outputs, expected in ((1, [""], "DISPOSABLE_CONTAINER_REQUIRED"),
            (0, [valid, '{"8080/tcp":[{"HostIp":"0.0.0.0","HostPort":"18080"}]}'], "DISPOSABLE_LOOPBACK_REQUIRED")):
        with patch.object(subprocess, "run", side_effect=[subprocess.CompletedProcess([], code, x, "") for x in outputs]):
            try:
                guard()
            except RuntimeError as exc:
                if str(exc) != expected:
                    raise
            else:
                raise RuntimeError("GUARD_NEGATIVE_ACCEPTED")
    guard()
    print("PASS EXACT INLINE CI: six disposable guard negatives and actual loopback identity.")


def client_snapshot(token):
    url = cimd.REALM_ADMIN + "/clients?clientId=" + quote(exact.CLIENT, safe="")
    status, _, raw = cimd.request(url, bearer=token)
    matches = [c for c in json.loads(raw) if c.get("clientId") == exact.CLIENT] if status == 200 else []
    if len(matches) != 1:
        raise RuntimeError("EXACT_CLIENT_NOT_UNIQUE")
    endpoint = cimd.REALM_ADMIN + "/clients/" + quote(matches[0]["id"], safe="")
    original = cimd.read_json(endpoint, token)
    if (original.get("clientId") != exact.CLIENT or original.get("redirectUris") != [exact.CALLBACK]
            or original.get("publicClient") is not False or original.get("fullScopeAllowed") is not False
            or original.get("standardFlowEnabled") is not True or original.get("consentRequired") is not True
            or original.get("serviceAccountsEnabled") is not False or original.get("clientAuthenticatorType") != "client-jwt"
            or set(original.get("optionalClientScopes") or []) != {"prp.tasks.read", "offline_access"}):
        raise RuntimeError("EXACT_CLIENT_SECURITY_SHAPE_DRIFT")
    attrs = original.get("attributes") or {}
    if (attrs.get("use.jwks.url") != "false" or not attrs.get("jwt.credential.certificate")
            or attrs.get("use.jwks.string") == "true" or attrs.get("pkce.code.challenge.method") != "S256"
            or attrs.get("prp.ci.refresh-resource-guard") != "enabled"):
        raise RuntimeError("PRIOR_DISPOSABLE_CERT_STAGE_NOT_VERIFIED")
    return endpoint, original


def check_identity(current, original):
    for name in ("id", "clientId", "redirectUris", "publicClient", "fullScopeAllowed", "standardFlowEnabled",
                 "consentRequired", "serviceAccountsEnabled", "clientAuthenticatorType"):
        if current.get(name) != original.get(name):
            raise RuntimeError("EXACT_CLIENT_IDENTITY_DRIFT")
    for name in ("defaultClientScopes", "optionalClientScopes"):
        if set(current.get(name) or []) != set(original.get(name) or []):
            raise RuntimeError("EXACT_CLIENT_SCOPE_DRIFT")
    def mappers(client):
        return sorted(json.dumps(m, sort_keys=True) for m in client.get("protocolMappers") or [])
    if mappers(current) != mappers(original):
        raise RuntimeError("EXACT_CLIENT_MAPPER_DRIFT")


def activate_inline(token, endpoint, original, jwk):
    client = copy.deepcopy(original)
    attrs = client["attributes"]
    attrs.pop("jwt.credential.certificate", None)
    attrs.pop("jwks.url", None)
    attrs.update({"use.jwks.url": "false", "use.jwks.string": "true",
                  "jwks.string": json.dumps({"keys": [jwk]}, separators=(",", ":")),
                  "token.endpoint.auth.signing.alg": "RS256"})
    cimd.replace_admin_doc(endpoint, token, client)
    current = cimd.read_json(endpoint, token)
    check_identity(current, original)
    actual = current.get("attributes") or {}
    if (actual.get("use.jwks.url") != "false" or actual.get("use.jwks.string") != "true"
            or json.loads(actual.get("jwks.string", "null")) != {"keys": [jwk]}
            or actual.get("pkce.code.challenge.method") != "S256"):
        raise RuntimeError("INLINE_KEY_NOT_ACTIVE")
    # Keycloak PUT can retain inert attributes. This proves selected inline
    # credential mode, not physical deletion of all legacy attributes.


def restore_client(token, endpoint, original):
    snapshot = copy.deepcopy(original)
    snapshot["attributes"]["use.jwks.string"] = "false"
    cimd.replace_admin_doc(endpoint, token, snapshot)
    current = cimd.read_json(endpoint, token)
    check_identity(current, original)
    attrs = current.get("attributes") or {}
    for name in ("use.jwks.url", "jwt.credential.certificate", "pkce.code.challenge.method",
                 "prp.ci.refresh-resource-guard", "token.endpoint.auth.signing.alg"):
        if attrs.get(name) != original["attributes"].get(name):
            raise RuntimeError("CERT_MODE_RESTORE_FAILED")
    if attrs.get("use.jwks.string") != "false":
        raise RuntimeError("INLINE_MODE_NOT_DISABLED")
    print("PASS EXACT INLINE CI: original disposable certificate mode restored.")


def negative_assertions(key, jwk):
    for kind, kid, aud, expires, bad_signature in (
            ("unknown_kid", "ci-unknown-key", TOKEN_ENDPOINT, 60, False),
            ("wrong_aud", jwk["kid"], "https://invalid.example.invalid/token", 60, False),
            ("expired", jwk["kid"], TOKEN_ENDPOINT, -90, False),
            ("wrong_signature", jwk["kid"], TOKEN_ENDPOINT, 60, True)):
        status, _, raw = cimd.request(TOKEN_ENDPOINT, method="POST", form={
            "grant_type": "refresh_token", "refresh_token": "ci-invalid-refresh-token",
            "client_id": exact.CLIENT, "client_assertion_type": ASSERTION_TYPE,
            "client_assertion": assertion(key, issuer=exact.CLIENT, subject=exact.CLIENT, kid=kid, aud=aud,
                                          expires=expires, replace_signature=bad_signature)})
        if status not in (400, 401) or json.loads(raw).get("error") != "invalid_client":
            raise RuntimeError("INVALID_CLIENT_ASSERTION_NOT_REJECTED_" + kind.upper())
        print("PASS EXACT INLINE CI: " + kind + " rejected as invalid_client.")


def main():
    check_guard()
    cimd.opener = build_opener(ProxyHandler({}), cimd.NoRedirect())
    token = cimd.admin_token()
    endpoint, original = client_snapshot(token)
    with tempfile.TemporaryDirectory(prefix="prp-exact-inline-", dir=os.environ["RUNNER_TEMP"]) as temp:
        key, jwk = keypair(Path(temp))
        try:
            activate_inline(token, endpoint, original, jwk)
            cimd.require_pkce_result("S256", scope=exact.SCOPE)
            for mode in ("missing", "plain"):
                cimd.require_pkce_result(mode)
            negative_assertions(key, jwk)
            exact.run_flow(token, key, kid=jwk["kid"], no_proxy=True, cleanup_user=True)
        finally:
            restore_client(token, endpoint, original)
    print("EXACT_INLINE_AUTHCODE_CI_PROOF=PASS; REAL_CHATGPT_SIGNATURE_VERIFIED=FALSE; LIVE_REALM_CHANGED=FALSE")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("EXACT_INLINE_AUTHCODE_CI_PROOF=FAIL")
        raise SystemExit(1) from None
