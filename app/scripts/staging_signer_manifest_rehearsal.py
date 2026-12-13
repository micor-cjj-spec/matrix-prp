"""Offline signed signer inventory review. No live provisioning or trust source.

The expected root fingerprint, manifest digest, generation and time must be
provided by an independent trusted controller in a future implementation.
Here they are explicit synthetic inputs, never operational authority.
"""
import base64
import re

import staging_authenticated_receipts as auth
import staging_receipt_replay_adapter as adapter

DOMAIN = "PRP_OFFLINE_SIGNER_MANIFEST_V1"
MAX_TTL = 86400


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def integer(x):
    return type(x) is int and 0 < x <= 2**53 - 1


def pem_from_der(encoded):
    require(type(encoded) is str and len(encoded) == 60, "INVALID_SPKI")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError("INVALID_SPKI") from exc
    require(base64.b64encode(raw).decode("ascii") == encoded, "INVALID_SPKI")
    pem = "-----BEGIN PUBLIC KEY-----\n" + encoded + "\n-----END PUBLIC KEY-----\n"
    require(auth._public_key_der(pem) == raw, "INVALID_SPKI")
    return pem, auth.sha256(raw)


def message(manifest):
    return auth.canonical_bytes({"domain": DOMAIN, "manifest": manifest})


def review(manifest, signature, root_pem, expected_root, expected_digest,
           expected_generation, now):
    # Snapshot canonical JSON once, to avoid later use of a different manifest.
    manifest = adapter.snapshot(manifest)
    auth.exact(manifest, {"schema_version", "environment", "generation", "issued_at",
                         "expires_at", "signers", "revoked_spki"}, "signer inventory")
    require(type(manifest["schema_version"]) is int and manifest["schema_version"] == 1
            and manifest["environment"] == auth.ENV, "WRONG_MANIFEST_DOMAIN")
    require(integer(now) and integer(expected_generation)
            and integer(manifest["generation"])
            and manifest["generation"] == expected_generation, "GENERATION_MISMATCH")
    require(integer(manifest["issued_at"]) and integer(manifest["expires_at"])
            and manifest["issued_at"] <= now < manifest["expires_at"]
            and manifest["expires_at"] - manifest["issued_at"] <= MAX_TTL,
            "MANIFEST_TIME_INVALID")
    root = auth.sha256(auth._public_key_der(root_pem))
    require(auth.digest(expected_root) and root == expected_root, "ROOT_PIN_MISMATCH")
    binding = auth.sha256(message(manifest))
    require(auth.digest(expected_digest) and binding == expected_digest, "MANIFEST_PIN_MISMATCH")
    require(type(signature) is str and len(signature) <= 128, "INVALID_SIGNATURE")
    try:
        sig = base64.b64decode(signature, validate=True)
    except ValueError as exc:
        raise ValueError("INVALID_SIGNATURE") from exc
    require(len(sig) == 64 and auth._verify_ed25519(root_pem, message(manifest), sig)[0],
            "MANIFEST_SIGNATURE_INVALID")
    rows = manifest["signers"]
    revoked = manifest["revoked_spki"]
    require(type(rows) is list and len(rows) == 6 and type(revoked) is list
            and len(revoked) <= 128 and all(auth.digest(x) for x in revoked)
            and len(set(revoked)) == len(revoked), "INVALID_SIGNER_INVENTORY")
    trust, fingerprints, roles = {}, set(), set()
    for row in rows:
        auth.exact(row, {"key_id", "role", "spki", "not_before", "not_after"}, "signer")
        key, role = row["key_id"], row["role"]
        require(type(key) is str and re.fullmatch(r"synthetic-[A-Za-z0-9_.-]{1,54}", key)
                and type(role) is str and role in auth.RECEIPT_ROLES.values()
                and key not in trust and role not in roles, "DUPLICATE_OR_INVALID_SIGNER")
        pem, fingerprint = pem_from_der(row["spki"])
        require(fingerprint != root and fingerprint not in fingerprints
                and fingerprint not in revoked, "ROOT_REUSE_DUPLICATE_OR_REVOKED_KEY")
        require(integer(row["not_before"]) and integer(row["not_after"])
                and row["not_before"] <= now < row["not_after"], "SIGNER_NOT_ACTIVE")
        trust[key] = {"role": role, "environment": auth.ENV, "public_key_pem": pem,
                      "not_before": row["not_before"], "not_after": row["not_after"]}
        fingerprints.add(fingerprint)
        roles.add(role)
    require(roles == set(auth.RECEIPT_ROLES.values()), "ROLE_INVENTORY_MISMATCH")
    return trust, binding


def review_and_reserve(directory, expected_candidate, projection, bundle, now,
                       manifest, signature, root_pem, expected_root,
                       expected_digest, expected_generation):
    trust, binding = review(manifest, signature, root_pem, expected_root,
                            expected_digest, expected_generation, now)
    # The existing adapter verifies the receipt signature, role, candidate,
    # validity and nonce transaction. No alternate approval path is introduced.
    outcome = adapter.review_and_reserve(directory, expected_candidate, projection,
                                         bundle, now, trust)
    return {**outcome, "signer_manifest_digest": binding,
            "signer_manifest_generation": expected_generation,
            "trusted_key_provenance_verified": False}
