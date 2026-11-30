#!/usr/bin/env python3
"""Validate Release Please tag and version metadata before dispatching publish."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

VERSION_SOURCE = Path(__file__).resolve().parents[2] / "src/herohealth/__init__.py"
MANIFEST = Path(__file__).resolve().parents[2] / ".release-please-manifest.json"


def normalize_tag_name(tag: str) -> str:
    """Return the bare Git tag name without a refs/tags/ prefix."""
    return tag.removeprefix("refs/tags/")


def package_version() -> str:
    match = re.search(r'^__version__ = "([^"]+)"$', VERSION_SOURCE.read_text(), re.M)
    if not match:
        raise SystemExit("Could not read package __version__")
    return match.group(1)


def manifest_version() -> str:
    data = json.loads(MANIFEST.read_text())
    version = data.get(".")
    if not isinstance(version, str):
        raise SystemExit("Invalid .release-please-manifest.json root version")
    return version


def git_tag_commit(repository: str, tag: str) -> str:
    bare_tag = normalize_tag_name(tag)
    result = subprocess.run(
        [
            "gh",
            "api",
            f"/repos/{repository}/git/ref/tags/{bare_tag}",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout)
    object_sha = payload["object"]["sha"]
    object_type = payload["object"]["type"]
    if object_type == "tag":
        tag_result = subprocess.run(
            ["gh", "api", f"/repos/{repository}/git/tags/{object_sha}"],
            check=True,
            capture_output=True,
            text=True,
        )
        return json.loads(tag_result.stdout)["object"]["sha"]
    return object_sha


def run() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", default="")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()

    repository = (
        args.repository
        or subprocess.check_output(
            ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
            text=True,
        ).strip()
    )

    expected_tag = f"v{args.version}"
    normalized_tag = normalize_tag_name(args.tag)
    if normalized_tag != expected_tag:
        raise SystemExit(f"Tag mismatch: expected {expected_tag!r}, got {normalized_tag!r}")
    if "herohealth-" in normalized_tag or not normalized_tag.startswith("v"):
        raise SystemExit(f"Unsupported release tag format: {normalized_tag!r}")

    package = package_version()
    manifest = manifest_version()
    if package != args.version or manifest != args.version:
        raise SystemExit(
            f"Version mismatch: release={args.version!r}, package={package!r}, manifest={manifest!r}"
        )

    commit = git_tag_commit(repository, normalized_tag)
    if commit != args.sha:
        raise SystemExit(f"Tag {normalized_tag!r} points at {commit}, expected {args.sha}")

    print(
        f"Verified {normalized_tag} at {commit} with aligned package/manifest version {args.version}."
    )


if __name__ == "__main__":
    run()
