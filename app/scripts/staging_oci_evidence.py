"""Offline OCI descriptor-byte and runtime-claim correlation for #323.

No registry, Docker, network, filesystem or signing access. Byte integrity is
not source authenticity, layer verification, or live acceptance.
"""
import hashlib
import json
from release_evidence import REPO, exact, sha, digest, schema

SERVICES = ("backend", "gateway")
ENV = "prp-unified-396"
OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
DOCKER_MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"
OCI_INDEX = "application/vnd.oci.image.index.v1+json"
DOCKER_INDEX = "application/vnd.docker.distribution.manifest.list.v2+json"
CONFIGS = {
    OCI_MANIFEST: "application/vnd.oci.image.config.v1+json",
    DOCKER_MANIFEST: "application/vnd.docker.container.image.v1+json",
}
MAX_BYTES = 2 * 1024 * 1024


def require(ok):
    if not ok:
        raise ValueError("Invalid OCI evidence")


def hash_bytes(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def unique_pairs(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result)
        result[k] = v
    return result


def invalid_constant(_):
    raise ValueError("Invalid JSON constant")


def document(raw, expected_digest):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES)
    require(hash_bytes(raw) == expected_digest)
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs,
                           parse_constant=invalid_constant)
    except (UnicodeError, RecursionError):
        raise ValueError("Invalid OCI JSON") from None
    require(type(value) is dict)
    return value


def positive(value):
    return type(value) is int and value > 0


def descriptor(obj):
    require(type(obj) is dict and digest(obj.get("digest")) and
            type(obj.get("size")) is int and obj["size"] >= 0 and
            type(obj.get("mediaType")) is str)


def validate_candidate(candidate):
    exact(candidate, {"repository", "commit", "tree", "artifact_digest", "schema"}, "OCI candidate")
    require(candidate["repository"] == REPO and sha(candidate["commit"]) and
            sha(candidate["tree"]) and digest(candidate["artifact_digest"]) and
            schema(candidate["schema"]))


def validate_expected(entry):
    exact(entry, {"manifest_digest", "config_digest", "index_digest", "os",
                  "architecture", "variant"}, "OCI expected descriptor")
    require(digest(entry["manifest_digest"]) and digest(entry["config_digest"]) and
            (entry["index_digest"] is None or digest(entry["index_digest"])))
    require(entry["os"] == "linux" and entry["architecture"] in ("amd64", "arm64") and
            (entry["variant"] is None or
             (entry["architecture"] == "arm64" and entry["variant"] == "v8")))
    known = [entry[k] for k in ("manifest_digest", "config_digest", "index_digest")
             if entry[k] is not None]
    require(len(known) == len(set(known)))


def platform_matches(obj, entry):
    return (type(obj) is dict and obj.get("os") == entry["os"] and
            obj.get("architecture") == entry["architecture"] and
            obj.get("variant") == entry["variant"])


def check_image(candidate, entry, blobs):
    exact(blobs, {"manifest", "config", "index"}, "OCI raw bytes")
    manifest = document(blobs["manifest"], entry["manifest_digest"])
    config = document(blobs["config"], entry["config_digest"])
    media = manifest.get("mediaType")
    require(type(media) is str and media in CONFIGS and
            type(manifest.get("schemaVersion")) is int and manifest["schemaVersion"] == 2)
    desc = manifest.get("config")
    descriptor(desc)
    require(desc["mediaType"] == CONFIGS[media] and
            desc["digest"] == entry["config_digest"] and desc["size"] == len(blobs["config"]))
    layers = manifest.get("layers")
    require(type(layers) is list and 0 < len(layers) <= 128)
    for layer in layers:
        descriptor(layer)
        require(layer["mediaType"] in (
            "application/vnd.oci.image.layer.v1.tar",
            "application/vnd.oci.image.layer.v1.tar+gzip",
            "application/vnd.oci.image.layer.v1.tar+zstd",
            "application/vnd.docker.image.rootfs.diff.tar.gzip"))
    require(platform_matches(config, entry))
    rootfs = config.get("rootfs")
    require(type(rootfs) is dict and rootfs.get("type") == "layers" and
            type(rootfs.get("diff_ids")) is list and
            len(rootfs["diff_ids"]) == len(layers) and all(digest(x) for x in rootfs["diff_ids"]))
    image_config = config.get("config")
    labels = image_config.get("Labels") if type(image_config) is dict else None
    require(type(labels) is dict and
            labels.get("org.opencontainers.image.revision") == candidate["commit"])
    if entry["index_digest"] is None:
        require(blobs["index"] is None)
    else:
        index = document(blobs["index"], entry["index_digest"])
        require(type(index.get("schemaVersion")) is int and index["schemaVersion"] == 2 and
                index.get("mediaType") in (OCI_INDEX, DOCKER_INDEX))
        children = index.get("manifests")
        require(type(children) is list and 0 < len(children) <= 128)
        for child in children:
            descriptor(child)
        # Reject ambiguous platform selections, even if one descriptor matches.
        matching = [d for d in children if platform_matches(d.get("platform"), entry)]
        require(len(matching) == 1)
        chosen = matching[0]
        require(chosen["digest"] == entry["manifest_digest"] and chosen["mediaType"] == media and
                chosen["size"] == len(blobs["manifest"]))


def assess_oci_evidence(candidate, expected, raw_bytes, runtime, now):
    """Verify supplied descriptor bytes, and separately correlate untrusted runtime claims."""
    validate_candidate(candidate)
    require(positive(now))
    exact(expected, set(SERVICES), "OCI expected images")
    exact(raw_bytes, set(SERVICES), "OCI image bytes")
    exact(runtime, {"before", "after"}, "OCI runtime observations")
    findings = []
    image_results = {}
    for name in SERVICES:
        entry, blobs = expected[name], raw_bytes[name]
        verified = False
        if entry is None or blobs is None:
            findings.append(name.upper() + "_OCI_DESCRIPTOR_BYTES_MISSING")
        if entry is not None:
            validate_expected(entry)
        if entry is not None and blobs is not None:
            try:
                check_image(candidate, entry, blobs)
                verified = True
            except (ValueError, TypeError, RecursionError):
                findings.append(name.upper() + "_OCI_DESCRIPTOR_BYTES_INVALID")
        image_results[name] = {
            "descriptor_bytes_match": verified,
            "manifest_digest": entry["manifest_digest"] if entry is not None else None,
            "config_digest": entry["config_digest"] if entry is not None else None,
            "index_digest": entry["index_digest"] if entry is not None else None,
        }

    observations = []
    runtime_findings = []
    for key in ("before", "after"):
        obs = runtime[key]
        if obs is None:
            runtime_findings.append("RUNTIME_" + key.upper() + "_MISSING")
            continue
        exact(obs, {"environment", "candidate", "observed_at", "images"}, "OCI observation")
        validate_candidate(obs["candidate"])
        require(positive(obs["observed_at"]))
        exact(obs["images"], set(SERVICES), "OCI observed images")
        if obs["environment"] != ENV or obs["candidate"] != candidate:
            runtime_findings.append("RUNTIME_TARGET_OR_CANDIDATE_MISMATCH")
        if not 0 <= now - obs["observed_at"] <= 900:
            runtime_findings.append("RUNTIME_OBSERVATION_STALE_OR_FUTURE")
        for name in SERVICES:
            image = obs["images"][name]
            if image is None:
                runtime_findings.append(name.upper() + "_RUNTIME_DESCRIPTOR_MISSING")
                continue
            exact(image, {"manifest_digest", "config_digest"}, "OCI runtime image")
            require(digest(image["manifest_digest"]) and digest(image["config_digest"]))
            entry = expected[name]
            if entry is None or any(image[k] != entry[k] for k in image):
                runtime_findings.append(name.upper() + "_RUNTIME_DESCRIPTOR_MISMATCH")
        observations.append(obs)
    if len(observations) == 2 and (observations[0]["observed_at"] > observations[1]["observed_at"] or
            observations[0]["images"] != observations[1]["images"]):
        runtime_findings.append("RUNTIME_CHANGED_OR_UNORDERED")
    findings.extend(runtime_findings)
    return {
        "state": "BLOCKED",
        "source": "offline_descriptor_bytes_and_unverified_runtime_claims",
        "candidate": dict(candidate),
        "images": image_results,
        "descriptor_bytes_match": all(x["descriptor_bytes_match"] for x in image_results.values()),
        "runtime_correlation_claimed": not runtime_findings,
        "findings": sorted(set(findings + [
            "REGISTRY_SOURCE_AUTHENTICITY_NOT_ESTABLISHED",
            "LAYER_BYTES_NOT_VERIFIED",
            "INDEPENDENT_RUNTIME_AUTHENTICITY_NOT_ESTABLISHED",
        ])),
        "source_authenticated": False,
        "image_layers_verified": False,
        "runtime_verified": False,
        "stage_verified": False,
        "deployment_authorized": False,
        "production_authorized": False,
        "live_verified": False,
    }
