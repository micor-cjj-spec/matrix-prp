#!/usr/bin/env python3
"""CIMD/PKCE smoke against disposable Keycloak 26.8 only; no production endpoints.

Runs in the existing isolated GitHub CI Keycloak container AFTER its regular
smoke. The only external URL ever used by Keycloak is official public ChatGPT
CIMD metadata. Never obtains user tokens or prints login HTML, client state or
untrusted response bodies. Fails closed if CIMD egress/policy is unverified.
"""
import json
from datetime import datetime, timezone
import re
import os
import secrets
import hashlib
import base64
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlencode, urlsplit, parse_qs
from urllib.error import HTTPError

from keycloak_ephemeral_smoke import BASE, RESOURCE

CLIENT = "https://chatgpt.com/oauth/client.json"
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
REALM_ADMIN = BASE + "/admin/realms/prp-mcp"
AUTH_URL = BASE + "/realms/prp-mcp/protocol/openid-connect/auth"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        return None


opener = build_opener(NoRedirect())


def request(url, *, method="GET", json_body=None, form=None, bearer=None):
    if not url.startswith(BASE + "/"):
        raise RuntimeError("REFUSED_NON_LOCAL_KEYCLOAK")
    headers = {"Accept": "application/json"}
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif form is not None:
        data = urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if bearer is not None:
        headers["Authorization"] = "Bearer " + bearer
    try:
        response = opener.open(Request(url, data=data, headers=headers, method=method), timeout=20)
    except HTTPError as err:
        response = err
    with response:
        status = response.status
        location = response.headers.get("Location", "")
        raw = response.read(300001)
        if len(raw) > 300000:
            raise RuntimeError("OVERSIZE_KEYCLOAK_RESPONSE")
        return status, location, raw


def read_json(url, bearer):
    status, _, raw = request(url, bearer=bearer)
    if status != 200:
        raise RuntimeError("ADMIN_READ_REJECTED_" + str(status))
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise RuntimeError("ADMIN_DOC_NOT_OBJECT")
    return result


def replace_admin_doc(url, token, value):
    status, _, _ = request(url, method="PUT", json_body=value, bearer=token)
    if status != 204:
        raise RuntimeError("ADMIN_UPDATE_REJECTED_" + str(status))


def admin_token():
    secret = os.environ.get("MCP_TEST_ADMIN_PASSWORD")
    if not secret or len(secret) < 24 or os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("DISPOSABLE_CI_ONLY")
    status, _, body = request(
        BASE + "/realms/master/protocol/openid-connect/token",
        method="POST",
        form={"grant_type": "password", "client_id": "admin-cli",
              "username": "prp-smoke-admin", "password": secret},
    )
    if status != 200:
        raise RuntimeError("DISPOSABLE_ADMIN_LOGIN_FAILED")
    token = json.loads(body).get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("DISPOSABLE_ADMIN_TOKEN_MISSING")
    return token


def policy_docs():
    # These are deliberate negative-test fixtures, not a production installer.
    # PKCE MUST NOT be placed only under the client-id-uri policy.
    profiles = {"profiles": [
        {"name": "ci-chatgpt-cimd", "executors": [
            {"executor": "client-id-metadata-document", "configuration": {
                "cimd-allow-http-scheme": False,
                "cimd-allow-permitted-domains": ["chatgpt.com", "persistent.oaistatic.com"],
                "cimd-restrict-same-domain": False,
                "cimd-required-properties": ["client_id", "client_name", "redirect_uris"],
                "only-allow-confidential-client": False,
            }},
        ]},
        {"name": "ci-anonymous-pkce", "executors": [
            {"executor": "pkce-enforcer", "configuration": {"auto-configure": True}},
        ]},
    ]}
    policies = {"policies": [
        {"name": "ci-chatgpt-cimd-only", "enabled": True,
         "conditions": [{"condition": "client-id-uri", "configuration": {
             "client-id-uri-scheme": ["https"],
             "client-id-uri-allow-permitted-domains": ["chatgpt.com"],
         }}], "profiles": ["ci-chatgpt-cimd"]},
        {"name": "ci-cimd-anonymous-s256", "enabled": True,
         "conditions": [{"condition": "client-updater-context",
                         "configuration": {"update-client-source": ["ByAnonymous"]}}],
         "profiles": ["ci-anonymous-pkce"]},
    ]}
    return profiles, policies


def configure(token):
    profiles_endpoint = REALM_ADMIN + "/client-policies/profiles"
    policies_endpoint = REALM_ADMIN + "/client-policies/policies"
    original_profiles = read_json(profiles_endpoint, token)
    original_policies = read_json(policies_endpoint, token)
    if original_profiles.get("profiles") or original_policies.get("policies"):
        raise RuntimeError("CI_REALM_POLICIES_NOT_EMPTY")
    profiles, policies = policy_docs()
    replace_admin_doc(profiles_endpoint, token, profiles)
    replace_admin_doc(policies_endpoint, token, policies)
    found_profiles = read_json(profiles_endpoint, token)
    found_policies = read_json(policies_endpoint, token)
    expected_profiles = {x["name"] for x in profiles["profiles"]}
    expected_policies = {x["name"] for x in policies["policies"]}
    if not expected_profiles.issubset({x.get("name") for x in found_profiles.get("profiles", [])}):
        raise RuntimeError("CIMD_PROFILES_NOT_ACTIVE")
    if not expected_policies.issubset({
        x.get("name") for x in found_policies.get("policies", []) if x.get("enabled")
    }):
        raise RuntimeError("CIMD_POLICIES_NOT_ACTIVE")
    print("PASS CIMD: two isolated profiles and policies active in disposable Keycloak.")


def auth_request(method, *, scope="openid"):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": CLIENT, "response_type": "code", "redirect_uri": REDIRECT,
        "scope": scope, "state": state, "resource": RESOURCE,
    }
    if method == "S256":
        params.update({"code_challenge_method": "S256", "code_challenge": challenge})
    elif method == "plain":
        params.update({"code_challenge_method": "plain", "code_challenge": verifier})
    status, location, body = request(AUTH_URL + "?" + urlencode(params))
    # Report only a static category for failures; never print HTML, URL,
    # OAuth state, remotely-supplied content, or client metadata.
    lower = body[:10000].decode("utf-8", errors="replace").lower()
    diagnostic = "UNCLASSIFIED"
    for text, code in (
        ("client not found", "CLIENT_NOT_FOUND"),
        ("invalid client metadata", "INVALID_CLIENT_METADATA"),
        ("invalid redirect_uri", "INVALID_REDIRECT"),
        ("invalid scope", "INVALID_SCOPE"),
        ("invalid target", "INVALID_TARGET"),
        ("unable to fetch", "METADATA_FETCH_FAILED"),
        ("could not fetch", "METADATA_FETCH_FAILED"),
        ("pkce", "PKCE_POLICY_REJECTED"),
    ):
        if text in lower:
            diagnostic = code
            break
    # We never submit a login form, so a proper S256 request can only reach
    # Keycloak's login UI; no authorization code or user credential is used.
    error = None
    if status == 302 and location:
        parsed = urlsplit(location)
        if parsed.scheme == "https" and parsed.netloc == "chatgpt.com":
            query = parse_qs(parsed.query)
            if query.get("state") == [state]:
                error = query.get("error", [None])[0]
    return status, error, location, diagnostic


def require_pkce_result(mode, *, scope="openid"):
    status, error, location, diagnostic = auth_request(mode, scope=scope)
    if mode == "S256":
        # 200 login page or an internal Keycloak redirect to its login route.
        internal = location.startswith(BASE + "/realms/prp-mcp/") or location.startswith("/realms/prp-mcp/")
        if not (status == 200 or (status == 302 and internal)) or error:
            raise RuntimeError("S256_AUTHORIZATION_NOT_ACCEPTED_HTTP_" + str(status) + "_" + diagnostic)
    else:
        # Fail closed: an authorization/login page is NOT a rejection.
        # Errors may be a Keycloak 400 or an OAuth error redirect.
        if not (status == 400 or (status == 302 and error in {"invalid_request", "unauthorized_client"})):
            raise RuntimeError("PKCE_" + mode.upper() + "_NOT_ENFORCED_HTTP_" + str(status))


def verify_authorization_error_issuer():
    """RFC 9207: unsolicited prompt=none error callback must identify issuer.

    The error is produced by Keycloak (NO login, NO user code/token). Never
    follow or print the ChatGPT callback URL or its state.
    """
    from urllib.parse import urlencode, urlsplit, parse_qs
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": CLIENT,
        "response_type": "code",
        "redirect_uri": REDIRECT,
        "scope": "openid offline_access prp.tasks.read",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "resource": RESOURCE,
        "prompt": "none",
    }
    status, location, _ = request(AUTH_URL + "?" + urlencode(params))
    if status != 302:
        raise RuntimeError("NO_LOGIN_ERROR_RESPONSE_MUST_REDIRECT")
    callback = urlsplit(location)
    expected = urlsplit(REDIRECT)
    if (callback.scheme != "https" or callback.netloc != expected.netloc
            or callback.path != expected.path or callback.fragment
            or callback.username or callback.password):
        raise RuntimeError("ERROR_REDIRECT_TO_UNEXPECTED_ORIGIN")
    q = parse_qs(callback.query, keep_blank_values=True)
    if (q.get("state") != [state]
            or q.get("error") != ["login_required"]
            or q.get("iss") != [BASE + "/realms/prp-mcp"]):
        raise RuntimeError("RFC9207_ERROR_CALLBACK_ISS_STATE_MISMATCH")
    if "code" in q or "access_token" in q or "id_token" in q:
        raise RuntimeError("ERROR_CALLBACK_CONTAINED_UNEXPECTED_TOKEN")
    print("PASS RFC9207: prompt=none error redirect preserves state and exact issuer, no token/code.")


def verify_persisted(token):
    from urllib.parse import quote
    status, _, body = request(REALM_ADMIN + "/clients?clientId=" + quote(CLIENT, safe=""), bearer=token)
    if status != 200:
        raise RuntimeError("CIMD_CLIENT_READ_FAILED")
    clients = json.loads(body)
    exact = [c for c in clients if c.get("clientId") == CLIENT]
    if len(exact) != 1:
        raise RuntimeError("CIMD_CLIENT_NOT_REGISTERED")
    client = exact[0]
    if client.get("attributes", {}).get("pkce.code.challenge.method") != "S256":
        raise RuntimeError("CIMD_CLIENT_S256_NOT_PERSISTED")
    if client.get("redirectUris") != [REDIRECT]:
        raise RuntimeError("CIMD_CLIENT_CALLBACK_MISMATCH")
    if client.get("publicClient") is not False or client.get("fullScopeAllowed") is not False:
        raise RuntimeError("CIMD_CLIENT_SCOPE_OR_AUTH_BROADENED")
    from urllib.parse import quote
    internal_id = client.get("id")
    if not isinstance(internal_id, str) or not internal_id:
        raise RuntimeError("CIMD_CLIENT_INTERNAL_ID_MISSING")
    endpoint = REALM_ADMIN + "/clients/" + quote(internal_id, safe="") + "/optional-client-scopes"
    status, _, raw = request(endpoint, bearer=token)
    if status != 200:
        raise RuntimeError("CIMD_CLIENT_OPTIONAL_SCOPE_READ_FAILED")
    optional = json.loads(raw)
    if not isinstance(optional, list):
        raise RuntimeError("CIMD_CLIENT_OPTIONAL_SCOPE_NOT_ARRAY")
    names = {s.get("name") for s in optional if isinstance(s, dict)}
    if names != {"prp.tasks.read", "offline_access"}:
        raise RuntimeError("CIMD_CLIENT_TASK_OFFLINE_SCOPE_MISMATCH")
    detail_status, _, detail_raw = request(
        REALM_ADMIN + "/clients/" + quote(internal_id, safe=""), bearer=token)
    if detail_status != 200:
        raise RuntimeError("EXACT_CLIENT_DETAILS_UNAVAILABLE")
    details = json.loads(detail_raw)
    attributes = details.get("attributes", {})
    if attributes.get("token.endpoint.auth.signing.alg") != "RS256":
        raise RuntimeError("EXACT_CLIENT_SIGNED_JWT_ALGORITHM_MISSING")
    if (attributes.get("use.jwks.url") != "true"
            or attributes.get("jwks.url") != "https://chatgpt.com/oauth/jwks.json"):
        raise RuntimeError("EXACT_CLIENT_OFFICIAL_JWKS_MISMATCH")
    mappers = details.get("protocolMappers", [])
    if [m.get("config", {}).get("included.custom.audience") for m in mappers] != [RESOURCE]:
        raise RuntimeError("EXACT_CLIENT_RESOURCE_AUDIENCE_MISMATCH")
    print("PASS CLIENT: exact callback, S256 and limited task/offline optional scopes verified.")



def chatgpt_parser_blocker(since):
    # Only classify the current probe. Never emit container output or unknown fields.
    import subprocess
    result = subprocess.run(
        ["docker", "logs", "--since", since, "prp-mcp-keycloak-ci"],
        capture_output=True, timeout=8, check=False,
    )
    if result.returncode:
        return None
    fields = set(re.findall(rb'Unrecognized field "([^"]*)"', result.stdout + b"\n" + result.stderr))
    if fields == {b"token_endpoint_auth_methods_supported"}:
        return "token_endpoint_auth_methods_supported"
    if fields == {b"client_ip_ranges_uri"}:
        return "client_ip_ranges_uri"
    return None


def ensure_offline_access(token):
    # A realm generated from explicit client scopes may not contain Keycloak's
    # built-in offline_access scope. This is a disposable-CI-only fixture.
    endpoint = REALM_ADMIN + "/client-scopes"
    status, _, raw = request(endpoint, bearer=token)
    if status != 200:
        raise RuntimeError("CI_OFFLINE_SCOPE_LIST_FAILED")
    names = {item.get("name") for item in json.loads(raw)}
    if "offline_access" not in names:
        status, _, _ = request(endpoint, method="POST", bearer=token, json_body={
            "name": "offline_access", "protocol": "openid-connect",
            "attributes": {
                "include.in.token.scope": "true",
                "display.on.consent.screen": "true",
                "consent.screen.text": "Offline Access",
            },
        })
        if status != 201:
            raise RuntimeError("CI_OFFLINE_SCOPE_CREATE_FAILED")
    status, _, raw = request(endpoint, bearer=token)
    if status != 200 or "offline_access" not in {
        item.get("name") for item in json.loads(raw)
    }:
        raise RuntimeError("CI_OFFLINE_SCOPE_NOT_AVAILABLE")
    print("PASS PREREG: offline_access scope available in disposable Realm.")


def install_exact_preregistered(token):
    """Fallback proof only: exact ChatGPT client pre-registration in CI realm."""
    from urllib.parse import quote
    endpoint = REALM_ADMIN + "/clients"
    status, _, raw = request(endpoint + "?clientId=" + quote(CLIENT, safe=""), bearer=token)
    if status != 200 or json.loads(raw):
        raise RuntimeError("STATIC_CLIENT_MUST_NOT_PREEXIST")
    # Use the official public ChatGPT ID, callback, and JWKS verbatim.
    # This is not generic/anonymous DCR, no secrets, and no user token.
    representation = {
        "clientId": CLIENT,
        "name": "Disposable exact ChatGPT OAuth pre-registration",
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": False,
        "clientAuthenticatorType": "client-jwt",
        "standardFlowEnabled": True,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "consentRequired": True,
        "fullScopeAllowed": False,
        "redirectUris": [REDIRECT],
        "webOrigins": [],
        "defaultClientScopes": ["basic"],
        "optionalClientScopes": ["prp.tasks.read", "offline_access"],
        "attributes": {
            "use.jwks.url": "true",
            "jwks.url": "https://chatgpt.com/oauth/jwks.json",
            "pkce.code.challenge.method": "S256",
            "token.endpoint.auth.signing.alg": "RS256",
        },
        "protocolMappers": [{
            "name": "PRP MCP exact audience",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-audience-mapper",
            "config": {
                # Exact HTTPS resource audience, not the internal bearer
                # client's identifier. Token claims must still be verified
                # from a real isolated authorization-code exchange.
                "included.custom.audience": RESOURCE,
                "id.token.claim": "false",
                "access.token.claim": "true",
            },
        }],
    }
    status, _, _ = request(endpoint, method="POST", json_body=representation, bearer=token)
    if status != 201:
        raise RuntimeError("EXACT_CLIENT_PREREGISTRATION_REJECTED_" + str(status))
    status, _, raw = request(endpoint + "?clientId=" + quote(CLIENT, safe=""), bearer=token)
    if status != 200:
        raise RuntimeError("EXACT_CLIENT_READ_FAILED")
    matches = [x for x in json.loads(raw) if x.get("clientId") == CLIENT]
    if len(matches) != 1 or matches[0].get("publicClient") is not False:
        raise RuntimeError("EXACT_CLIENT_NOT_CONFIDENTIAL")
    print("PASS PREREG: exact ChatGPT ID/callback/JWKS/S256 configured in disposable Realm.")



def disable_dynamic_cimd_after_preregistration(token):
    # A static exact-client alternative is only meaningful when the generic
    # CIMD policy is NOT intercepting URI-shaped client IDs. Test this
    # explicitly in disposable CI, without changing the live Realm.
    endpoint = REALM_ADMIN + "/client-policies/policies"
    data = read_json(endpoint, token)
    found = 0
    for policy in data.get("policies", []):
        if policy.get("name") == "ci-chatgpt-cimd-only":
            policy["enabled"] = False
            found += 1
    if found != 1:
        raise RuntimeError("EXACT_CIMD_POLICY_NOT_FOUND")
    replace_admin_doc(endpoint, token, data)
    reread = read_json(endpoint, token)
    disabled = [p for p in reread.get("policies", [])
                if p.get("name") == "ci-chatgpt-cimd-only" and not p.get("enabled")]
    if len(disabled) != 1:
        raise RuntimeError("DYNAMIC_CIMD_POLICY_STILL_ACTIVE")
    print("PASS PREREG: dynamic CIMD interception explicitly disabled in disposable Realm.")


def main():
    token = admin_token()
    configure(token)
    # First prove the built-in parser behavior with the actual official
    # ChatGPT metadata URL. A known Keycloak 26.8 compatibility failure
    # is NOT reported as successful native CIMD.
    since = datetime.now(timezone.utc).isoformat()
    try:
        require_pkce_result("S256")
    except RuntimeError as exc:
        # A known log marker must never override a specific HTTP diagnostic.
        if str(exc) != "S256_AUTHORIZATION_NOT_ACCEPTED_HTTP_400_UNCLASSIFIED":
            raise
        field = chatgpt_parser_blocker(since)
        if not field:
            raise
        print("KNOWN BLOCKER: Keycloak 26.8 native CIMD rejects ChatGPT field " + field + ".")
        # A pre-registered, narrowly scoped exact client can be a valid
        # *alternative* to dynamic CIMD. Verify it independently rather than
        # rewriting a third-party metadata document or relaxing the parser.
        ensure_offline_access(token)
        install_exact_preregistered(token)
        disable_dynamic_cimd_after_preregistration(token)
        require_pkce_result("S256")
        verify_persisted(token)
        # A bare 'openid' probe is insufficient: ChatGPT's actual grant
        # requests both optional offline_access and PRP task-read scope.
        # This verifies only the authorization/login entry; no user login,
        # consent, code exchange or real ChatGPT assertion is simulated.
        require_pkce_result("S256", scope="openid offline_access prp.tasks.read")
        print("PASS PREREG: real three-scope authorization reaches login entry without OAuth error.")
        verify_authorization_error_issuer()
        for mode in ("missing", "plain"):
            require_pkce_result(mode)
            print("PASS PREREG: " + mode + " PKCE rejected on exact client.")
        print("PASS PREREG: disposable exact-client auth page & PKCE only; no token flow.")
        return

    verify_persisted(token)
    verify_authorization_error_issuer()
    for mode in ("missing", "plain"):
        require_pkce_result(mode)
        print("PASS CIMD: " + mode + " PKCE rejected on registered client.")
    # Every result is isolated CI behavior only; no real third-party login.
    print("PASS CIMD: isolated Keycloak 26.8 policy behavior verified; no user tokens.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Do not leak response body, HTML, OAuth state, callbacks or client
        # credentials into public CI logs; emit only controlled error reasons.
        code = str(exc)
        if len(code) > 100 or any(x in code.lower() for x in ("https://", "access_token", "password")):
            code = "CIMD_CI_UNVERIFIED"
        print("FAIL CIMD: " + code)
        raise SystemExit(1) from None
