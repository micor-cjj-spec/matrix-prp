#!/usr/bin/env python3
"""#533 review-only evidence contract. No IO, approval issuance or live execution.

Inputs are asserted evidence, never authenticated simply by matching this
schema. Even a fully consistent bundle is NOT authority. No production or
legacy B2 gate is modified; a future trusted collector/controller is separate.
"""
import hashlib
import json
import re

MODE = "UNIFIED_STAGING_REVIEW_ONLY"
REPO = "micor-cjj-spec/matrix-prp"
OWNER = 123868412
REPO_ID = 1261866723
HEAD = "c89783f1c997d61e625d61bae5e9425b05f23933"
TARGET = {
    "repository": REPO,
    "repository_id": REPO_ID,
    "pr": 533,
    "head": HEAD,
    "backend": "sha256:73dcf77f636821771628ab85ff6f7a97b8a329a142bcc3ca3952eee781c4493e",
    "gateway": "sha256:639ab5518d60d6d9e4d75f9f515d206e70faf86215af1cd635532b9f59c05bae",
    "resource": "https://prp-test.micor.top/api/mcp",
    "issuer": "https://auth-test.micor.top/realms/prp-mcp",
    "database": "matrix_prp_mcp218_533",
    "route_before": "bb7b269746a24eb48d384241746cce0dbc931229c246e5a1e83bca864f3a1cc8",
    "route_candidate": "cff0cd74d5a486f1f7a968f51b994b4dde7d490915d64146bc97dbfe5fed5097",
    "route_file": "/etc/nginx/conf.d/prp-mcp-test.conf",
    "old_port": 23080,
    "new_port": 25330,
    "owner_ids": [2, 3],
    "client": "https://chatgpt.com/oauth/client.json",
    "added_scopes": ["prp.reviews.read", "prp.video.read"],
    "writes_enabled": False,
    "ai_enabled": False,
}
ORIGINAL_SCOPES = frozenset({
    "prp.tasks.read", "prp.finance.read", "prp.wellness.read",
    "prp.write.create", "prp.write.update", "prp.write.delete",
    "prp.write.status", "prp.write.confirm",
    "prp.wellness.write.confirm", "prp.wellness.write.create",
    "prp.wellness.write.status",
})
HOLD_BLOB = "a6b2d96412701189378ecc727b59cad837d7ad2a"
REQUIRED_CHECKS = frozenset({
    "exact_images", "route_static_delta", "host_sni_authority",
    "raw_uri", "http2_ipv6", "unauthenticated_denial",
    "wrong_route_denial", "external_positive",
    "rollback_watchdog", "v31_preserved", "no_conflicting_window",
})
MAX_TIME = 2**53 - 1
MAX_FRESH = 3600


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def exact(obj, keys, reason):
    require(type(obj) is dict and set(obj) == set(keys), reason)


def digest(obj):
    return hashlib.sha256(json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False).encode("ascii")).hexdigest()


# Immutable binding prevents accidental Python bool == int acceptance and
# mutation of caller-owned target dictionaries. No callable execution hooks.
TARGET_HASH = digest(TARGET)


def positive(n):
    return type(n) is int and 0 < n <= MAX_TIME


def sha256(s):
    return type(s) is str and re.fullmatch("[0-9a-f]{64}", s) is not None


def attest_shape(receipt, target_hash, nonce, now):
    exact(receipt, {"target_hash", "nonce", "captured_at", "dump_sha256",
                    "source_tables", "restored_tables", "source_clients_hash",
                    "restored_clients_hash", "source_policy_hash",
                    "restored_policy_hash", "source_jwks_hash",
                    "restored_jwks_hash"}, "RECOVERY_SCHEMA")
    require(receipt["target_hash"] == target_hash and receipt["nonce"] == nonce,
            "RECOVERY_BINDING")
    at = receipt["captured_at"]
    require(positive(at) and 0 <= now - at <= MAX_FRESH, "RECOVERY_STALE_OR_FUTURE")
    require(sha256(receipt["dump_sha256"]), "DUMP_HASH_INVALID")
    for name in ("source_tables", "restored_tables"):
        tables = receipt[name]
        require(type(tables) is dict and len(tables) == 101 and all(
            type(k) is str and re.fullmatch("[A-Za-z0-9_]{1,63}", k)
            and sha256(v) for k, v in tables.items()), "TABLE_FINGERPRINTS_INVALID")
    require(receipt["source_tables"] == receipt["restored_tables"],
            "TABLE_FINGERPRINT_MISMATCH")
    for name in ("clients", "policy", "jwks"):
        first = receipt["source_" + name + "_hash"]
        second = receipt["restored_" + name + "_hash"]
        require(sha256(first) and sha256(second) and first == second,
                "RECOVERY_INVENTORY_MISMATCH")


def review(bundle, now, consumed_nonces=()):
    """Return sanitized consistency report. No persistent replay or trust proof."""
    report = {"mode": MODE, "consistent": False, "reason": "INVALID_EVIDENCE",
              "live_verified": False, "deployment_permitted": False,
              "production_authorized": False, "b2_authorized": False,
              "independent_review": False}
    try:
        require(positive(now), "INVALID_CLOCK")
        exact(bundle, {"mode", "target", "request", "recovery", "checks",
                       "original_scopes", "hold_blob"}, "BUNDLE_SCHEMA")
        require(bundle["mode"] == MODE and digest(bundle["target"]) == TARGET_HASH,
                "TARGET_MISMATCH")
        require(bundle["hold_blob"] == HOLD_BLOB, "HOLD_MISMATCH")
        scopes = bundle["original_scopes"]
        require(type(scopes) is list and len(scopes) == 11 and
                all(type(s) is str for s in scopes) and
                frozenset(scopes) == ORIGINAL_SCOPES, "ORIGINAL_SCOPES_MISMATCH")
        req = bundle["request"]
        exact(req, {"repository_id", "actor_id", "comment_id", "target_hash",
                    "nonce", "requested_at", "expires_at"}, "REQUEST_SCHEMA")
        require(type(req["repository_id"]) is int and req["repository_id"] == REPO_ID
                and type(req["actor_id"]) is int and req["actor_id"] == OWNER
                and positive(req["comment_id"]), "OWNER_OR_REPO_MISMATCH")
        nonce = req["nonce"]
        require(type(nonce) is str and re.fullmatch("[0-9a-f]{32}", nonce)
                and nonce not in consumed_nonces, "NONCE_INVALID_OR_REPLAYED")
        require(req["target_hash"] == TARGET_HASH, "REQUEST_BINDING")
        start, end = req["requested_at"], req["expires_at"]
        require(positive(start) and positive(end) and start <= now < end
                and 0 < end - start <= MAX_FRESH, "REQUEST_STALE_OR_FUTURE")
        attest_shape(bundle["recovery"], TARGET_HASH, nonce, now)
        checks = bundle["checks"]
        exact(checks, REQUIRED_CHECKS, "CHECK_SCHEMA")
        require(all(v is True for v in checks.values()), "CHECK_NOT_PASS")
        report.update(consistent=True, reason="CONSISTENT_ASSERTIONS_NOT_AUTHORITY",
                      binding_sha256=digest(bundle))
    except ValueError as exc:
        # Only fixed reason tokens are returned, not untrusted input data.
        reason = str(exc)
        if re.fullmatch("[A-Z_]+", reason):
            report["reason"] = reason
    except (TypeError, OverflowError, RecursionError):
        pass
    return report
