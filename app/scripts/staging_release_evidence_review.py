"""P3.6 offline advisory report; never a trusted collector or authorization gate."""
from release_evidence import inventory, exact, digest, sha, schema
from staging_build_evidence import assess_build
from staging_runtime_evidence import assess_runtime
from staging_database_evidence import assess_database
from staging_oci_evidence import assess_oci_evidence
from staging_s6_status import project_s6
from release_evidence import markdown as inventory_markdown

FIELDS = {"schemaVersion", "source", "state", "candidate", "bindingDigest",
          "readSmoke", "apiPassed", "checksExecuted", "identityCorrelation",
          "findings", "deploymentAuthorized", "productionAuthorized",
          "releaseEligible", "liveVerified"}
REQUIRED_FINDINGS = {"SOURCE_AUTHENTICITY_NOT_ESTABLISHED",
                     "BUSINESS_UAT_NOT_ESTABLISHED",
                     "ARTIFACT_BYTES_NOT_VERIFIED_HERE",
                     "BACKUP_RESTORE_NOT_ESTABLISHED", "HOLD_AND_RISK_NOT_REVIEWED",
                     "INDEPENDENT_HUMAN_PROOF_NOT_ESTABLISHED"}
OPTIONAL_FINDINGS = {"READ_SMOKE_NOT_PASS", "STAGE_IDENTITY_MISSING",
                     "STAGE_IDENTITY_MISMATCH", "STALE_OR_UNBRACKETED_OBSERVATION",
                     "STALE_SMOKE"}
SMOKE_STATES = {"API_SMOKE_PASS", "API_SMOKE_INCOMPLETE", "BLOCKED_RUNNER",
                "BLOCKED_NO_SESSION", "BLOCKED_WRONG_ORIGIN",
                "BLOCKED_TEST_IDENTITY_NOT_CONFIRMED"}


def validate_projection(projection):
    """Validate the shared untrusted P3.6 projection contract."""
    exact(projection, FIELDS, "offline staging projection")
    p = projection
    if (type(p["schemaVersion"]) is not int or p["schemaVersion"] != 1 or
            p["source"] != "offline_unverified_staging_review" or p["state"] != "BLOCKED" or
            any(p[k] is not False for k in ("deploymentAuthorized", "productionAuthorized",
                                            "releaseEligible", "liveVerified")) or
            not digest(p["bindingDigest"])):
        raise ValueError("Invalid offline projection")
    c = p["candidate"]
    exact(c, {"commit", "artifactDigest", "schema"}, "projection candidate")
    if not sha(c["commit"]) or not digest(c["artifactDigest"]) or not schema(c["schema"]):
        raise ValueError("Invalid projection candidate")
    findings = p["findings"]
    if (type(findings) is not list or len(findings) > 11 or
            any(type(f) is not str for f in findings) or
            len(set(findings)) != len(findings) or
            not REQUIRED_FINDINGS <= set(findings) <= REQUIRED_FINDINGS | OPTIONAL_FINDINGS):
        raise ValueError("Invalid projection findings")
    smoke, passed, checks = p["readSmoke"], p["apiPassed"], p["checksExecuted"]
    if (type(smoke) is not str or smoke not in SMOKE_STATES or
            type(passed) is not int or type(checks) is not int or
            not 0 <= passed <= 9 or not passed <= checks <= 11 or
            (smoke == "API_SMOKE_PASS") != (passed == 9 and checks == 11) or
            (smoke.startswith("BLOCKED_") and (passed or checks)) or
            ("READ_SMOKE_NOT_PASS" in findings) != (smoke != "API_SMOKE_PASS") or
            p["identityCorrelation"] != ("INCOMPLETE" if set(findings) & OPTIONAL_FINDINGS
                                         else "CLAIMED_MATCH_ONLY")):
        raise ValueError("Inconsistent offline projection")
    return p



def correlate_oci_uat(oci_snapshot, runtime_snapshot, oci_report, runtime_report):
    """Join already validated claims; legacy image IDs are not manifest IDs."""
    findings = []
    observations = {}
    if not (oci_report["descriptor_bytes_match"] and oci_report["runtime_correlation_claimed"]
            and runtime_report["runtime_correlation_claimed"]):
        findings.append("OCI_UAT_COMPONENT_INCOMPLETE")
    for phase in ("before", "after"):
        o = oci_snapshot["runtime"][phase]
        u = runtime_snapshot[phase]
        if o is None or u is None:
            findings.append("OCI_UAT_OBSERVATION_MISSING")
            observations[phase] = None
            continue
        if o["observed_at"] != u["observed_at"]:
            findings.append("OCI_UAT_OBSERVATION_TIME_MISMATCH")
        images = {}
        for service in ("backend", "gateway"):
            i = o["images"][service]
            config = u["services"][service]["config_digest"]
            if i is None or i["config_digest"] != config:
                findings.append("OCI_UAT_CONFIG_DIGEST_MISMATCH:" + service)
            images[service] = {"oci_manifest_digest": i["manifest_digest"] if i else None,
                               "oci_config_digest": i["config_digest"] if i else None,
                               "uat_config_digest": config}
        observations[phase] = {"oci_observed_at": o["observed_at"],
                               "uat_observed_at": u["observed_at"], "images": images}
    return {"source": "unverified_caller_assertions", "correlation_claimed": not findings,
            "observations": observations, "findings": sorted(set(findings)),
            "source_authenticated": False, "stage_verified": False}


def build_review(bundle, projection, *, build_snapshot=None, expected_jobs=None, now=None,
                 runtime_snapshot=None, runtime_now=None, database_snapshot=None, database_now=None,
                 oci_snapshot=None, oci_now=None,
                 s6_observation=None, s6_now=None):
    """Combine existing inventory and untrusted projection without promoting any gate."""
    report = inventory(bundle)
    p = validate_projection(projection)
    c, findings = p["candidate"], p["findings"]
    smoke, passed, checks = p["readSmoke"], p["apiPassed"], p["checksExecuted"]
    candidate = report["candidate"]
    matched = (candidate["commit"] == c["commit"] and
               candidate["artifact_digest"] == c["artifactDigest"] and
               candidate["schema"] == c["schema"])
    # Inventory remains an inventory of claims, not a source of authenticated facts.
    # Do not transform read smoke, even on exact identity, into a staging pass.
    stage = next(row for row in report["gates"] if row["gate"] == "staging")
    stage["underlying_claimed_status"] = stage["status"]
    stage["underlying_claimed_reason"] = stage["reason"]
    if stage["status"] == "pass":
        stage.update(status="pending", reason="OFFLINE_READ_SMOKE_NOT_UAT")
    blockers = list(report["blockers"])
    blockers.append("staging:OFFLINE_READ_SMOKE_NOT_UAT")
    if not matched:
        blockers.append("staging:PROJECTION_CANDIDATE_MISMATCH")
    report["blockers"] = blockers
    report["state"] = "HELD" if report["hold_state"] == "active" else "BLOCKED"
    report["production_authorized"] = False
    report["offline_staging_projection"] = {
        "source": "unverified_caller_assertions", "candidate_match_claimed": matched,
        "binding_digest_claimed": p["bindingDigest"], "read_smoke_claimed": smoke,
        "api_passed_claimed": passed, "checks_executed_claimed": checks,
        "identity_correlation_claimed": p["identityCorrelation"],
        "findings": sorted(findings), "ci_artifact_run_binding_verified": False,
    }
    if build_snapshot is not None:
        build = assess_build(candidate, build_snapshot, expected_jobs, now)
        claimed_ci = bundle["evidence"].get("ci")
        if (claimed_ci is None or
                (claimed_ci["run_id"], claimed_ci["run_attempt"]) !=
                (build["ci_run_id_claimed"], build["ci_attempt_claimed"])):
            blockers.append("build:INVENTORY_CI_RUN_MISMATCH")
            build["candidate_match_claimed"] = False
        blockers.extend("build:" + f for f in build["findings"])
        report["offline_build_review"] = build
    elif expected_jobs is not None or now is not None:
        raise ValueError("Incomplete build snapshot parameters")
    if oci_snapshot is not None:
        exact(oci_snapshot, {"candidate_tree", "expected", "raw_bytes", "runtime"}, "OCI snapshot")
        oci_candidate = {**candidate, "tree": oci_snapshot["candidate_tree"]}
        oci = assess_oci_evidence(oci_candidate, oci_snapshot["expected"],
                                  oci_snapshot["raw_bytes"], oci_snapshot["runtime"], oci_now)
        if build_snapshot is None or build_snapshot["candidate_tree"] != oci_candidate["tree"]:
            blockers.append("oci:OCI_BUILD_TREE_UNBOUND")
        blockers.extend("oci:" + f for f in oci["findings"])
        report["offline_oci_review"] = oci
    elif oci_now is not None:
        raise ValueError("Incomplete OCI snapshot parameters")
    if runtime_snapshot is not None:
        runtime = assess_runtime(candidate, p, runtime_snapshot, runtime_now)
        blockers.extend("runtime:" + f for f in runtime["findings"])
        report["offline_runtime_review"] = runtime
    elif runtime_now is not None:
        raise ValueError("Incomplete runtime snapshot parameters")
    if oci_snapshot is not None and runtime_snapshot is not None:
        cross = correlate_oci_uat(oci_snapshot, runtime_snapshot,
                                  report["offline_oci_review"], report["offline_runtime_review"])
        report["offline_oci_uat_correlation"] = cross
        blockers.extend("runtime:" + f for f in cross["findings"])
    if database_snapshot is not None:
        database = assess_database(candidate, database_snapshot, database_now)
        claimed_risk = bundle["evidence"].get("risk")
        if claimed_risk is None or claimed_risk["risk"] != database["risk_classification_claimed"]:
            blockers.append("risk:INVENTORY_RISK_CLASSIFICATION_MISMATCH")
            database["correlation_claimed"]["risk"] = False
        if runtime_snapshot is not None and runtime_snapshot["before"] is not None:
            finished = database["migration_finished_at_claimed"]
            if finished is None or finished > runtime_snapshot["before"]["observed_at"]:
                blockers.append("migration:MIGRATION_NOT_BEFORE_UAT")
                database["correlation_claimed"]["migration"] = False
        for gate, findings in database["findings"].items():
            blockers.extend(gate + ":" + finding for finding in findings)
        report["offline_database_review"] = database
    elif database_now is not None:
        raise ValueError("Incomplete database snapshot parameters")
    for gate, field in (("build", "offline_build_review"), ("runtime", "offline_runtime_review"),
                        ("migration", "offline_database_review"),
                        ("backup_restore", "offline_database_review"), ("risk", "offline_database_review")):
        if field not in report:
            blockers.append(gate + ":OFFLINE_REVIEW_MISSING")
    blockers.append("approval:INDEPENDENT_HUMAN_PROOF_NOT_ESTABLISHED")
    # Preserve original failure/status evidence, but never display an unverified
    # positive staging, database, risk or approval assertion as a passing gate.
    for row in report["gates"]:
        if row["gate"] in {"migration", "backup_restore", "risk", "approval"}:
            row["underlying_claimed_status"] = row["status"]
            row["underlying_claimed_reason"] = row["reason"]
            if row["status"] == "pass":
                row.update(status="pending", reason="INDEPENDENT_PROOF_NOT_ESTABLISHED")
    report["blockers"] = list(dict.fromkeys(blockers))
    if s6_observation is not None:
        s6 = project_s6(report, s6_observation, s6_now)
        report["s6_status"] = s6
        report["blockers"] = list(dict.fromkeys(report["blockers"] +
                                               ["s6:" + f for f in s6["findings"]]))
    elif s6_now is not None:
        raise ValueError("Incomplete S6 observation parameters")
    return report


def unified_markdown(report):
    """Render the offline combined report, never a release or live receipt."""
    if (report["state"] not in ("HELD", "BLOCKED") or
            any(report[k] is not False for k in ("release_eligible", "deployment_authorized",
                                                "production_authorized", "live_verified"))):
        raise ValueError("Unsafe offline report")
    lines = [inventory_markdown(report).rstrip(), "", "## P3.6 offline review sections", "",
             "All matching evidence is asserted only. No trusted collection, release or live approval.", "",
             "| Section | Evidence | Responsible reviewer |", "| --- | --- | --- |"]
    for title, field, owner in (
            ("Read smoke", "offline_staging_projection", "Staging owner (#396)"),
            ("CI and artifact", "offline_build_review", "CI / build maintainer"),
            ("OCI descriptor bytes", "offline_oci_review", "CI / build maintainer"),
            ("OCI / UAT correlation", "offline_oci_uat_correlation", "Staging owner / CI maintainer"),
            ("S6 environment status", "s6_status", "Staging owner / CI maintainer"),
            ("Runtime and UAT", "offline_runtime_review", "Staging owner / module owner"),
            ("Migration, restore, risk", "offline_database_review", "Database / security reviewer")):
        lines.append("| " + title + " | " + ("Assertions reviewed; unverified" if field in report else
                     "Missing") + " | " + owner + " |")
    database = report.get("offline_database_review")
    if database is not None:
        lines.extend(["", "### Claimed database transition",
                      "- Schema: V%d -> V%d" % (database["baseline_schema_claimed"],
                                               database["target_schema_claimed"]),
                      "- Migration versions: " + (", ".join("V%d" % v for v in
                            database["migration_versions_claimed"]) or "none"),
                      "- Risk: " + database["risk_classification_claimed"],
                      "- Restore verification: NOT ESTABLISHED"])
    lines += ["", "Independent human approval: NOT ESTABLISHED.",
              "Production deployment and LIVE verification: NOT AUTHORIZED.", ""]
    return "\n".join(lines)
