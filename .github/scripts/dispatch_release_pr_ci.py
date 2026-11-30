#!/usr/bin/env python3
"""Dispatch CI on a Release Please release pull request head commit."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any


def _parse_prs(raw: str) -> list[dict[str, Any]]:
    text = raw.strip()
    if not text:
        raise SystemExit("Release Please output did not include any pull requests.")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise SystemExit(f"Release Please PR output is not valid JSON: {err}") from err
    if not isinstance(data, list) or not data:
        raise SystemExit("Release Please PR output is empty.")
    first = data[0]
    if not isinstance(first, dict):
        raise SystemExit("Release Please PR entry is malformed.")
    return data


def _pr_fields(repository: str, number: int) -> dict[str, Any]:
    result = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            str(number),
            "--repo",
            repository,
            "--json",
            "number,headRefOid,headRefName,baseRefName,headRepository",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"Unable to load pull request #{number}: {result.stderr.strip() or result.stdout}"
        )
    payload = json.loads(result.stdout)
    for key in ("number", "headRefOid", "headRefName", "baseRefName"):
        if not payload.get(key):
            raise SystemExit(f"Pull request #{number} is missing {key!r}.")
    head_repo = payload.get("headRepository") or {}
    if isinstance(head_repo, dict):
        owner = (head_repo.get("nameWithOwner") or "").strip()
        if owner and owner.lower() != repository.lower():
            raise SystemExit(
                f"Pull request #{number} head repository {owner!r} "
                f"does not match {repository!r}."
            )
    return payload


def main() -> None:
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not repository:
        raise SystemExit("GITHUB_REPOSITORY is required.")

    prs = _parse_prs(os.environ.get("PRS", ""))
    entry = prs[0]
    number = entry.get("number")
    if not isinstance(number, int):
        raise SystemExit(
            f"Release Please PR output does not include a numeric PR number; got {number!r}."
        )

    details = _pr_fields(repository, number)
    head_sha = str(details["headRefOid"])
    head_branch = str(details["headRefName"])
    base_branch = str(details["baseRefName"])

    print(
        f"Dispatching CI for release PR #{number} "
        f"({head_branch} @ {head_sha[:12]} into {base_branch})."
    )

    dispatch = subprocess.run(
        [
            "gh",
            "workflow",
            "run",
            "ci.yml",
            "--repo",
            repository,
            "--ref",
            head_sha,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if dispatch.returncode != 0:
        raise SystemExit(
            "CI workflow dispatch failed: "
            f"{dispatch.stderr.strip() or dispatch.stdout.strip()}"
        )


if __name__ == "__main__":
    main()