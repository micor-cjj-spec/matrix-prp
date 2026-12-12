"""S6 v2: project status without confusing a running environment with acceptance.

Inputs remain assertions, including issue references. No network, host, signer
or deployment access. Existing P3.6/P3.7 evidence reviews retain their meaning.
"""
import hashlib
import json

from release_evidence import REPO, exact, sha, digest, schema

ENV = "prp-unified-396"
SERVICES = ("backend", "gateway")
FRESH_SECONDS = 900


def require(condition):
    if not condition:
        raise ValueError("Invalid S6 observation")


def positive(value):
    return type(value) is int and value > 0


def validate_observation(data, now):
    exact(data, {"schema_version", "repository", "issue", "environment", "source",
                 "evidence_comment_id", "observed_at", "delivery_scope",
                 "delivery_status", "runtime_status", "tree", "artifact_digest",
                 "services", "flyway_version", "flyway_failed"}, "S6 observation")
    require(type(data["schema_version"]) is int and data["schema_version"] == 2 and
            data["repository"] == REPO and type(data["issue"]) is int and
            data["issue"] == 396 and data["environment"] == ENV and
            data["source"] == "operator_report_claim" and
            positive(data["evidence_comment_id"]) and positive(data["observed_at"]) and
            data["observed_at"] <= now)
    require(data["delivery_scope"] == "basic_environment" and
            data["delivery_status"] in ("pending", "completed", "unknown") and
            data["runtime_status"] in ("proposed", "provisioned", "running", "unknown"))
    require(data["tree"] is None or sha(data["tree"]))
    require(data["artifact_digest"] is None or digest(data["artifact_digest"]))
    exact(data["services"], SERVICES, "S6 services")
    for service in data["services"].values():
        if service is None:
            continue
        exact(service, {"source_commit", "config_digest", "manifest_digest"}, "S6 service")
        require(sha(service["source_commit"]) and digest(service["config_digest"]) and
                (service["manifest_digest"] is None or digest(service["manifest_digest"])))
        require(service["manifest_digest"] != service["config_digest"])
    require(data["flyway_version"] is None or schema(data["flyway_version"]))
    require(data["flyway_failed"] is None or
            (type(data["flyway_failed"]) is int and data["flyway_failed"] >= 0))


def project_s6(report, observation, now):
    """Called by the existing offline build_review, never by an authority gate."""
    require(positive(now))
    require(report["state"] in ("BLOCKED", "HELD") and
            report["release_eligible"] is False and report["deployment_authorized"] is False and
            report["production_authorized"] is False and report["live_verified"] is False)
    validate_observation(observation, now)
    c = report["candidate"]
    obs = observation
    services = obs["services"]
    fresh = now - obs["observed_at"] <= FRESH_SECONDS
    findings = []
    if not fresh:
        findings.append("S6_OBSERVATION_STALE")
    if obs["runtime_status"] != "running":
        findings.append("S6_RUNTIME_RUNNING_NOT_CLAIMED")
    if any(services[k] is None for k in SERVICES):
        findings.append("S6_SERVICE_IDENTITY_MISSING")
    elif any(services[k]["source_commit"] != c["commit"] for k in SERVICES):
        findings.append("S6_SERVICE_SOURCE_CANDIDATE_MISMATCH")
        if services["backend"]["source_commit"] != services["gateway"]["source_commit"]:
            findings.append("S6_MIXED_SERVICE_SOURCE_COMMITS")
    if any(services[k] is None or services[k]["manifest_digest"] is None for k in SERVICES):
        findings.append("S6_PLATFORM_MANIFEST_MISSING")
    if (obs["tree"] is None or obs["artifact_digest"] is None or
            obs["artifact_digest"] != c["artifact_digest"]):
        findings.append("S6_TREE_OR_ARCHIVE_UNBOUND")
    build = report.get("offline_build_review")
    if (not build or not build["candidate_match_claimed"] or
            build["source_tree_claimed"] != obs["tree"]):
        findings.append("S6_BUILD_CANDIDATE_UNBOUND")
    if obs["flyway_version"] is None or obs["flyway_version"] != c["schema"] or obs["flyway_failed"] != 0:
        findings.append("S6_FLYWAY_UNBOUND_OR_FAILED")
    oci = report.get("offline_oci_review")
    if (not oci or not oci["descriptor_bytes_match"] or not oci["runtime_correlation_claimed"] or
            oci["candidate"] != {**c, "tree": obs["tree"]} or
            "oci:OCI_BUILD_TREE_UNBOUND" in report["blockers"]):
        findings.append("S6_OCI_CANDIDATE_UNBOUND")
    elif any(services[k] is None or
             any(services[k][f] != oci["images"][k][f]
                 for f in ("config_digest", "manifest_digest")) for k in SERVICES):
        findings.append("S6_OCI_RUNTIME_IMAGE_MISMATCH")
    smoke = report.get("offline_staging_projection")
    if (not smoke or not smoke["candidate_match_claimed"] or
            smoke["identity_correlation_claimed"] != "CLAIMED_MATCH_ONLY" or
            (smoke["read_smoke_claimed"], smoke["api_passed_claimed"],
             smoke["checks_executed_claimed"]) != ("API_SMOKE_PASS", 9, 11)):
        findings.append("S6_READ_SMOKE_UNBOUND_OR_INCOMPLETE")
    rt = report.get("offline_runtime_review")
    if not rt or not rt["runtime_correlation_claimed"]:
        findings.append("S6_BUSINESS_UAT_UNBOUND")
    cross = report.get("offline_oci_uat_correlation")
    if not cross or not cross["correlation_claimed"]:
        findings.append("S6_OCI_UAT_CORRELATION_UNBOUND")
    else:
        before, after = (cross["observations"][phase] for phase in ("before", "after"))
        # Re-evaluate the entire joined observation window against the S6 clock.
        if not (0 <= now - before["oci_observed_at"] <= FRESH_SECONDS and
                before["oci_observed_at"] <= after["oci_observed_at"] <= obs["observed_at"] <= now):
            findings.append("S6_OCI_UAT_OBSERVATION_STALE_OR_UNORDERED")
    db = report.get("offline_database_review")
    if not db or not all(db["correlation_claimed"].values()):
        findings.append("S6_DATABASE_RESTORE_RISK_UNBOUND")
    # No caller-supplied observation, hash or issue comment is authentic proof.
    result = {
        "schema_version": 2,
        "issue": 396,
        "environment": ENV,
        "source": "offline_unverified_s6_projection",
        "status": "blocked",
        "runtime_status": obs["runtime_status"] if fresh else "unknown",
        "last_reported_runtime_status": obs["runtime_status"],
        "delivery_scope": obs["delivery_scope"],
        "delivery_status_claimed": obs["delivery_status"],
        "original_full_acceptance": "blocked",
        "observed_at": obs["observed_at"],
        "evaluated_at": now,
        "observation_fresh_claimed": fresh,
        "evidence_comment_id_claimed": obs["evidence_comment_id"],
        "candidate": dict(c),
        "runtime_tree_claimed": obs["tree"],
        "runtime_archive_digest_claimed": obs["artifact_digest"],
        "services_claimed": {k: dict(v) if v is not None else None for k, v in services.items()},
        "flyway_version_claimed": obs["flyway_version"],
        "flyway_failed_claimed": obs["flyway_failed"],
        "candidate_correlation_claimed": not findings,
        "oci_uat_correlation": cross,
        "production_release_state": report["state"],
        "findings": sorted(set(findings + [
            "S6_SOURCE_AUTHENTICITY_NOT_ESTABLISHED",
            "S6_INDEPENDENT_ACCEPTANCE_NOT_ESTABLISHED",
        ])),
        "source_authenticated": False,
        "stage_verified": False,
        "stage_deployment_authorized": False,
        "deployment_authorized": False,
        "production_authorized": False,
        "live_verified": False,
    }
    # Integrity only; binds the complete sanitized advisory projection.
    raw = json.dumps({"domain": "PRP_S6_OFFLINE_V2", "projection": result},
                     sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    result["binding_digest"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    return result
