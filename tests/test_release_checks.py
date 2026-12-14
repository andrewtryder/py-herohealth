"""Regression tests for release metadata and artifact checks."""

from email.message import EmailMessage
import importlib.util
import re
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/verify_distribution.py"
SPEC = importlib.util.spec_from_file_location("verify_distribution", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
release_checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release_checks)

VERSION_SOURCE = Path(__file__).resolve().parents[1] / "src/herohealth/__init__.py"


def package_version() -> str:
    match = re.search(r'^__version__ = "([^"]+)"$', VERSION_SOURCE.read_text(), re.M)
    assert match is not None
    return match.group(1)


def metadata(
    *,
    aiohttp="aiohttp>=3.14.0,<4",
    filelock="filelock>=4.3.1,<5",
    dotenv="python-dotenv>=1.2.4,<2",
    httpx_req="httpx>=0.28.1,<1",
    license_expression="MIT",
    license_file="LICENSE",
    body="See [research](https://github.com/example/research).",
):
    message = EmailMessage()
    message["Name"] = "herohealth"
    message["Version"] = package_version()
    message["License-Expression"] = license_expression
    message["License-File"] = license_file
    message["Requires-Python"] = ">=3.12,<3.15"
    message["Requires-Dist"] = aiohttp
    message["Requires-Dist"] = filelock
    message["Requires-Dist"] = dotenv
    message["Requires-Dist"] = httpx_req
    message["Requires-Dist"] = "websockets>=17.4,<18"
    message.set_payload(body)
    return message.as_string()


def test_release_metadata_accepts_matching_tag(monkeypatch):
    version = package_version()
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", f"v{version}")
    assert release_checks.check_metadata(metadata()) == version


@pytest.mark.parametrize(
    "change",
    [
        {"filelock": "filelock>=3.13,<4"},
        {"dotenv": "python-dotenv>=1,<2"},
        {"license_expression": "Apache-2.0"},
        {"license_file": "OTHER"},
        {"body": "See [research](docs/research/README.md)."},
    ],
)
def test_release_metadata_rejects_unsafe_requirements_and_relative_links(change, monkeypatch):
    monkeypatch.delenv("GITHUB_REF_TYPE", raising=False)
    with pytest.raises(AssertionError):
        release_checks.check_metadata(metadata(**change))


def test_release_metadata_rejects_mismatched_tag(monkeypatch):
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", "v9.9.9")
    with pytest.raises(AssertionError, match="Tag/version mismatch"):
        release_checks.check_metadata(metadata())


@pytest.mark.parametrize(
    "bad_name",
    [
        "project/scripts/live.py",
        "project/docs/capture.json",
        "project/.env.example",
        "project/traffic.pcap",
    ],
)
def test_release_artifact_rejects_forbidden_files(bad_name):
    with pytest.raises(AssertionError):
        release_checks.check_names(["project/herohealth/py.typed", bad_name])


def test_manual_release_validation_downloads_artifact_without_publishing():
    workflow = (SCRIPT.parents[1] / "workflows/release.yml").read_text()
    verify, publish = workflow.split("  publish:\n    if:", 1)
    publish = "  publish:\n    if:" + publish
    assert "workflow_dispatch:" in verify
    assert "inputs:" in verify and "publish:" in verify
    assert "  verify-artifact:" in verify
    assert "  check-pypi:" in verify
    assert "actions/download-artifact@" in verify
    assert "id-token: write" not in verify
    assert "inputs.publish" in publish
    assert "startsWith(github.ref, 'refs/tags/v')" in publish
    assert "needs: [validate, verify-artifact, check-pypi]" in publish


def test_release_please_workflow_dispatches_publishing():
    workflow = (SCRIPT.parents[1] / "workflows/release-please.yml").read_text()
    assert "release-please-action@" in workflow
    assert "dispatch-publish:" in workflow
    assert "gh workflow run release.yml" in workflow
    assert "dispatch_release_pr_ci.py" in workflow
    assert "headSha" not in workflow
    assert "id-token: write" not in workflow
