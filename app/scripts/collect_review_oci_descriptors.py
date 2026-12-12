"""Capture EXISTING OCI descriptor bytes from the already-reviewed Docker save.

This does not generate a manifest, push a registry, start a service, extract a
tar path, or prove live runtime identity. A legacy Docker save has no OCI
descriptor evidence and is reported as unavailable.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tarfile

from staging_oci_evidence import (
    CONFIGS, DOCKER_INDEX, OCI_INDEX, MAX_BYTES, check_image, descriptor,
    document, hash_bytes, validate_expected, require,
)
from release_evidence import digest, sha

INDEX_MEDIA = (OCI_INDEX, DOCKER_INDEX)
BLOB_PATH = re.compile(r"blobs/sha256/[0-9a-f]{64}")
MAX_SMALL_BYTES = 64 * 1024 * 1024
MAX_SMALL_FILES = 2048
MAX_ENTRIES = 100000
SERVICE_ARCHIVES = {
    "backend": ("backend-image.tar.gz", "backend_image_id"),
    "gateway": ("web-image.tar.gz", "gateway_image_id"),
}


def parse(raw):
    return document(raw, hash_bytes(raw))


def file_digest(path):
    require(path.is_file() and not path.is_symlink())
    with path.open("rb") as source:
        return "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()


def small_members(path):
    """Stream once, do not extract any archive member to disk."""
    require(path.is_file() and not path.is_symlink())
    data, seen = {}, set()
    total = 0
    with tarfile.open(path, mode="r|gz") as archive:
        for count, member in enumerate(archive, 1):
            require(count <= MAX_ENTRIES)
            name = member.name.removeprefix("./")
            if name not in ("index.json", "oci-layout") and not BLOB_PATH.fullmatch(name):
                continue
            require(name not in seen and member.isreg())
            seen.add(name)
            if member.size > MAX_BYTES:
                # Layers can be huge. Never materialize them; descriptor
                # lookups for any oversized metadata fail closed later.
                require(name not in ("index.json", "oci-layout"))
                continue
            require(member.size >= 0)
            total += member.size
            require(total <= MAX_SMALL_BYTES and len(data) < MAX_SMALL_FILES)
            stream = archive.extractfile(member)
            require(stream is not None)
            raw = stream.read(MAX_BYTES + 1)
            require(len(raw) == member.size)
            data[name] = raw
    return data


def read_descriptor(data, entry):
    descriptor(entry)
    name = "blobs/sha256/" + entry["digest"].split(":", 1)[1]
    raw = data.get(name)
    require(raw is not None and len(raw) == entry["size"])
    return raw, document(raw, entry["digest"])


def collect_archive(path, revision, config_id):
    require(sha(revision) and digest(config_id))
    archive_digest = file_digest(path)
    data = small_members(path)
    if "index.json" not in data and "oci-layout" not in data:
        return {"state": "OCI_DESCRIPTOR_BYTES_NOT_AVAILABLE",
                "archive_sha256": archive_digest,
                "config_digest": config_id, "platform_manifest_digest": None,
                "image_index_digest": None, "layout_index_digest": None,
                "registry_manifest_digest": None}, {}
    require("index.json" in data and "oci-layout" in data)
    layout = parse(data["oci-layout"])
    require(layout.get("imageLayoutVersion") == "1.0.0")
    root = parse(data["index.json"])
    require(type(root.get("schemaVersion")) is int and root["schemaVersion"] == 2)
    root_entries = root.get("manifests")
    require(type(root_entries) is list and 0 < len(root_entries) <= 128)
    candidates = []
    for outer in root_entries:
        descriptor(outer)
        if outer["mediaType"] in CONFIGS:
            candidates.append((outer, None, None))
        elif outer["mediaType"] in INDEX_MEDIA:
            index_raw, index = read_descriptor(data, outer)
            require(index.get("mediaType") == outer["mediaType"])
            children = index.get("manifests")
            require(type(children) is list and 0 < len(children) <= 128)
            for child in children:
                descriptor(child)
                if child["mediaType"] in CONFIGS:
                    candidates.append((child, outer, index_raw))
        else:
            raise ValueError("Unsupported OCI root descriptor")
    require(len(candidates) <= 256)
    matches = []
    for entry, outer, index_raw in candidates:
        manifest_raw, manifest = read_descriptor(data, entry)
        require(manifest.get("mediaType") == entry["mediaType"])
        config = manifest.get("config")
        descriptor(config)
        if config["digest"] != config_id:
            continue
        config_raw, cfg = read_descriptor(data, config)
        require(type(cfg.get("config")) is dict)
        labels = cfg["config"].get("Labels")
        require(type(labels) is dict and labels.get("prp.release-authorized") == "false")
        expected = {"manifest_digest": entry["digest"], "config_digest": config_id,
                    "index_digest": outer["digest"] if outer is not None else None,
                    "os": cfg.get("os"), "architecture": cfg.get("architecture"),
                    "variant": cfg.get("variant")}
        validate_expected(expected)
        check_image({"commit": revision}, expected,
                    {"manifest": manifest_raw, "config": config_raw, "index": index_raw})
        matches.append((expected, manifest_raw, config_raw, index_raw))
    # Do not choose arbitrarily between two descriptors for the tested config.
    require(len(matches) == 1)
    expected, manifest_raw, config_raw, index_raw = matches[0]
    blobs = {"platform-manifest.json": manifest_raw, "config.json": config_raw,
             "layout-index.json": data["index.json"]}
    if index_raw is not None:
        blobs["image-index.json"] = index_raw
    return {"state": "OCI_LAYOUT_DESCRIPTOR_BYTES_MATCH",
            "archive_sha256": archive_digest,
            "config_digest": expected["config_digest"],
            "platform_manifest_digest": expected["manifest_digest"],
            "image_index_digest": expected["index_digest"],
            "layout_index_digest": hash_bytes(data["index.json"]),
            "registry_manifest_digest": None,
            "platform": {k: expected[k] for k in ("os", "architecture", "variant")}}, blobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", required=True)
    args = parser.parse_args()
    revision = os.environ.get("GITHUB_SHA")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    require(os.environ.get("GITHUB_ACTIONS") == "true" and
            os.environ.get("RUNNER_OS") == "Linux" and sha(revision) and sha(args.tree) and
            re.fullmatch(r"[1-9][0-9]{0,19}", run_id) is not None and
            re.fullmatch(r"[1-9][0-9]{0,9}", attempt) is not None and
            os.environ.get("RUNNER_TEMP"))
    temp = Path(os.environ["RUNNER_TEMP"])
    require(temp.is_dir())
    source = temp / "prp-reviewed-oci-images"
    dest = temp / "prp-reviewed-oci-descriptors"
    require(source.is_dir() and not source.is_symlink())
    meta_path = source / "REVIEW-MANIFEST.json"
    require(meta_path.is_file() and not meta_path.is_symlink() and meta_path.stat().st_size <= MAX_BYTES)
    meta = parse(meta_path.read_bytes())
    require(meta.get("github_source_checkout_sha") == revision and
            meta.get("status") == "CI_REVIEW_ONLY_NO_RELEASE_AUTHORITY" and
            meta.get("no_registry_push") is True and meta.get("no_host_deployment") is True)
    dest.mkdir(mode=0o700)
    images = {}
    for service, (archive, key) in SERVICE_ARCHIVES.items():
        report, blobs = collect_archive(source / archive, revision, meta.get(key))
        images[service] = report
        for name, raw in blobs.items():
            path = dest / (service + "-" + name)
            with path.open("xb") as output:
                os.chmod(path, 0o600)
                output.write(raw)
    result = {"schema_version": 1, "source": "ci_docker_save_oci_layout_only",
              "repository": "micor-cjj-spec/matrix-prp",
              "checkout_commit": revision, "checkout_tree": args.tree,
              "run_id": int(run_id), "run_attempt": int(attempt), "images": images,
              "descriptor_bytes_available": all(
                  v["state"] == "OCI_LAYOUT_DESCRIPTOR_BYTES_MATCH" for v in images.values()),
              "registry_manifest_verified": False, "layer_bytes_verified": False,
              "source_authenticated": False, "stage_verified": False,
              "deployment_authorized": False, "production_authorized": False}
    path = dest / "OCI-DESCRIPTOR-REVIEW.json"
    with path.open("x", encoding="utf-8") as output:
        os.chmod(path, 0o600)
        json.dump(result, output, sort_keys=True, indent=2)
        output.write("\n")
    print("OCI_LAYOUT_DESCRIPTOR_BYTES=" +
          ("AVAILABLE" if result["descriptor_bytes_available"] else "NOT_AVAILABLE"))
    print("REGISTRY_MANIFEST_VERIFIED=FALSE")


if __name__ == "__main__":
    main()
