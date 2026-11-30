#!/usr/bin/env python3
"""Dispatch CI on a Release Please release pull request head commit."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from typing import Any

RELEASE_LABEL = "autorelease: pending"
EXPECTED_BASE = "main"
WORKFLOW_FILE = "ci.yml"
SEMANTIC_TITLE = re.compile(
    r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([\w\-./]+\))?!?: .+"
)
BLOCKED_MERGE = frozenset({"BEHIND", "DIRTY"})


def parse_prs_output(raw: str) -> list[dict[str, Any]]:
    text = raw.strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise SystemExit(f"Release Please PR output is not valid JSON: {err}") from err
    if not isinstance(data, list):
        raise SystemExit("Release Please PR output must be a JSON array.")
    return [entry for entry in data if isinstance(entry, dict)]


def resolve_pr_number(repository: str, prs: list[dict[str, Any]]) -> int | None:
    if prs:
        number = prs[0].get("number")
        if isinstance(number, int):
            return number
        raise SystemExit(
            f"Release Please PR output does not include a numeric PR number; got {number!r}."
        )

    result = subprocess.run(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            repository,
            "--state",
            "open",
            "--label",
            RELEASE_LABEL,
            "--json",
            "number",
            "--limit",
            "1",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            "Unable to list open release pull requests: "
            f"{result.stderr.strip() or result.stdout.strip()}"
        )
    candidates = json.loads(result.stdout or "[]")
    if not candidates:
        return None
    number = candidates[0].get("number")
    if not isinstance(number, int):
        raise SystemExit("Open release pull request is missing a PR number.")
    return number


def fetch_pr_details(repository: str, number: int) -> dict[str, Any]:
    result = subprocess.run(
        [
            "gh",
            "pr",
            "view",
            str(number),
            "--repo",
            repository,
            "--json",
            "number,state,title,headRefOid,headRefName,baseRefName,headRepository,mergeStateStatus",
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
    for key in ("number", "headRefOid", "headRefName", "baseRefName", "state", "mergeStateStatus"):
        if payload.get(key) in (None, ""):
            raise SystemExit(f"Pull request #{number} is missing {key!r}.")
    return payload


def validate_pr(repository: str, details: dict[str, Any]) -> None:
    number = int(details["number"])
    if str(details["state"]).upper() != "OPEN":
        raise SystemExit(f"Pull request #{number} is not open.")
    if str(details["baseRefName"]) != EXPECTED_BASE:
        raise SystemExit(
            f"Pull request #{number} targets {details['baseRefName']!r}, expected {EXPECTED_BASE!r}."
        )
    head_repo = details.get("headRepository") or {}
    if isinstance(head_repo, dict):
        owner = (head_repo.get("nameWithOwner") or "").strip()
        if owner and owner.lower() != repository.lower():
            raise SystemExit(
                f"Pull request #{number} head repository {owner!r} does not match {repository!r}."
            )
    merge_state = str(details["mergeStateStatus"]).upper()
    if merge_state in BLOCKED_MERGE:
        raise SystemExit(
            f"Release pull request #{number} is {merge_state}; "
            "wait for Release Please to update it with the latest main before merging."
        )
    title = str(details.get("title") or "")
    if not SEMANTIC_TITLE.match(title):
        raise SystemExit(f"Release pull request #{number} title is not Conventional Commit format.")


def has_active_dispatch(repository: str, head_sha: str) -> bool:
    result = subprocess.run(
        [
            "gh",
            "run",
            "list",
            "--repo",
            repository,
            "--workflow",
            WORKFLOW_FILE,
            "--event",
            "workflow_dispatch",
            "--json",
            "headSha,status",
            "--limit",
            "10",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return False
    rows = json.loads(result.stdout or "[]")
    for row in rows:
        if row.get("headSha") == head_sha and row.get("status") in ("queued", "in_progress"):
            return True
    return False


def dispatch_ci(repository: str, head_branch: str) -> None:
    dispatch = subprocess.run(
        [
            "gh",
            "workflow",
            "run",
            WORKFLOW_FILE,
            "--repo",
            repository,
            "--ref",
            head_branch,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if dispatch.returncode != 0:
        raise SystemExit(
            f"CI workflow dispatch failed: {dispatch.stderr.strip() or dispatch.stdout.strip()}"
        )


def verify_dispatch_run(repository: str, head_sha: str, *, timeout_s: float = 90.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        result = subprocess.run(
            [
                "gh",
                "run",
                "list",
                "--repo",
                repository,
                "--workflow",
                WORKFLOW_FILE,
                "--event",
                "workflow_dispatch",
                "--json",
                "databaseId,headSha,status,conclusion",
                "--limit",
                "5",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            for row in json.loads(result.stdout or "[]"):
                if row.get("headSha") == head_sha:
                    print(
                        f"CI workflow_dispatch run {row.get('databaseId')} targets {head_sha[:12]}."
                    )
                    return
        time.sleep(5)
    raise SystemExit(
        f"No workflow_dispatch CI run found for head commit {head_sha[:12]} within {timeout_s:.0f}s."
    )


def main() -> None:
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not repository:
        raise SystemExit("GITHUB_REPOSITORY is required.")

    prs = parse_prs_output(os.environ.get("PRS", ""))
    number = resolve_pr_number(repository, prs)
    if number is None:
        print("No open Release Please pull request to dispatch CI for.")
        return
    details = fetch_pr_details(repository, number)
    validate_pr(repository, details)

    head_sha = str(details["headRefOid"])
    head_branch = str(details["headRefName"])
    base_branch = str(details["baseRefName"])

    print(
        f"Release PR #{number} ({head_branch} @ {head_sha[:12]} into {base_branch}, "
        f"mergeState={details['mergeStateStatus']})."
    )

    if has_active_dispatch(repository, head_sha):
        print(f"CI already queued or running for {head_sha[:12]}; skipping duplicate dispatch.")
        return

    dispatch_ci(repository, head_branch)
    verify_dispatch_run(repository, head_sha)


if __name__ == "__main__":
    main()
