"""Join existing signed-receipt review to disposable nonce rehearsal.

Explicit synthetic trust configuration only. No live trust, clock, or authority.
"""
import json
import copy

import staging_authenticated_receipts as auth
import staging_receipt_replay_rehearsal as replay

# These findings describe the deliberately offline boundary, not a waiver.
# Any new or substantive finding blocks reservation until reviewed.
OFFLINE_FINDINGS = {
    "TRUSTED_TRUST_ANCHOR_PROVENANCE_NOT_ESTABLISHED",
    "INDEPENDENT_HOST_ATTESTATION_NOT_ESTABLISHED",
    "TRUSTED_CLOCK_NOT_ESTABLISHED",
    "DURABLE_REPLAY_PROTECTION_NOT_ESTABLISHED",
    "UAT_ARTIFACT_BYTES_NOT_VERIFIED",
    "INDEPENDENT_HUMAN_AUTHORITY_NOT_ESTABLISHED",
    "INDEPENDENT_RUNTIME_AUTHENTICITY_NOT_ESTABLISHED",
    "MODULE_SPECIFIC_UAT_NOT_ESTABLISHED",
    "MIGRATION:INDEPENDENT_MIGRATION_PROOF_NOT_ESTABLISHED",
    "BACKUP_RESTORE:INDEPENDENT_RESTORE_PROOF_NOT_ESTABLISHED",
    "RISK:INDEPENDENT_RISK_REVIEW_NOT_ESTABLISHED",
    "HEALTH_V2:MODULE_UAT_EVIDENCE_BYTES_NOT_VERIFIED",
    "UI_V2:MODULE_UAT_EVIDENCE_BYTES_NOT_VERIFIED",
}


def snapshot(value):
    return json.loads(auth.canonical_bytes(value))


def review_and_reserve(directory, expected_candidate, projection, bundle, now,
                       synthetic_trust):
    """Reserve reviewed receipt nonces in one transaction, never authorize.

    Expected candidate is a caller-selected fixture, not an authenticated
    deployment target. Caller time and key provenance remain untrusted.
    """
    candidate = snapshot(expected_candidate)
    projection = snapshot(projection)
    receipts = snapshot(bundle)
    trust = copy.deepcopy(synthetic_trust)
    if (type(trust) is not dict or len(trust) != 6 or
            any(type(key) is not str or not key.startswith("synthetic-") for key in trust)):
        raise ValueError("SYNTHETIC_TRUST_ONLY")
    auth._candidate(candidate)
    report = auth._assess_bundle(candidate, projection, receipts, now, trust)
    if (set(report["signature_checks"]) != set(auth.RECEIPT_ROLES) or
            not all(v is True for v in report["signature_checks"].values()) or
            report["runtime_correlation_claimed"] is not True or
            report["database_correlation_claimed"] is not True or
            report["module_uat_claimed"] != {"health_v2": True, "ui_v2": True} or
            set(report["findings"]) != OFFLINE_FINDINGS):
        raise ValueError("SIGNED_RECEIPT_REVIEW_BLOCKED")
    envelopes = [receipts[k] for k in (
        "runtime_observation", "database_migration", "backup_restore", "risk_review")]
    envelopes.extend(receipts["module_uat"][k] for k in ("health_v2", "ui_v2"))
    # Existing validator accepts expiry equality; reservation is half-open.
    if any(now >= e["expires_at"] for e in envelopes):
        raise ValueError("RECEIPT_EXPIRED_AT_RESERVATION")
    if {e["key_id"] for e in envelopes} != set(trust):
        raise ValueError("SIGNER_INVENTORY_MISMATCH")
    binding = auth.sha256(auth.canonical_bytes({
        "domain": "PRP_OFFLINE_RECEIPT_RESERVATION_V1",
        "candidate": candidate,
        "projection_digest": auth.sha256(auth.canonical_bytes(projection)),
        "receipt_digests": [auth.envelope_digest(e) for e in envelopes],
    }))
    outcome = replay.reserve(directory,
        [(e["nonce"], auth.envelope_digest(e)) for e in envelopes], now)
    return {**outcome, "binding_digest": binding, "review": report}
