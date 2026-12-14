"""Regression tests for release metadata, workflow contracts, and artifact checks."""

from email.message import EmailMessage
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github/scripts/verify_distribution.py"
SPEC = importlib.util.spec_from_file_location("verify_distribution", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
release_checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release_checks)

PYPI_CHECK_SCRIPT = ROOT / ".github/scripts/check_pypi_release.py"
PYPI_SPEC = importlib.util.spec_from_file_location("check_pypi_release", PYPI_CHECK_SCRIPT)
assert PYPI_SPEC is not None and PYPI_SPEC.loader is not None
pypi_check = importlib.util.module_from_spec(PYPI_SPEC)
PYPI_SPEC.loader.exec_module(pypi_check)

VERSION_SOURCE = ROOT / "src/herohealth/__init__.py"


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


def test_release_metadata_rejects_component_prefixed_tag(monkeypatch):
    version = package_version()
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", f"herohealth-v{version}")
    with pytest.raises(AssertionError, match="Tag/version mismatch"):
        release_checks.check_metadata(metadata())


def test_release_metadata_requires_aligned_manifest_on_tag(monkeypatch, tmp_path):
    version = package_version()
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", f"v{version}")

    missing = tmp_path / ".release-please-manifest.json"
    monkeypatch.setattr(release_checks, "MANIFEST_SOURCE", missing)
    with pytest.raises(AssertionError, match="manifest missing"):
        release_checks.check_metadata(metadata())

    mismatched = tmp_path / "mismatched.json"
    mismatched.write_text(json.dumps({".": "9.9.9"}))
    monkeypatch.setattr(release_checks, "MANIFEST_SOURCE", mismatched)
    with pytest.raises(AssertionError, match="manifest mismatch"):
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


def test_check_pypi_release_fails_when_version_exists(monkeypatch, capsys):
    payload = json.dumps({"releases": {"0.1.3": [{"filename": "herohealth-0.1.3.tar.gz"}]}})

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return payload.encode()

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Response())
    monkeypatch.setenv("GITHUB_REF_NAME", "v0.1.3")
    with pytest.raises(SystemExit) as exc:
        pypi_check.main()
    assert exc.value.code == 1
    assert "already on PyPI" in capsys.readouterr().err


def test_check_pypi_release_allows_unpublished_version(monkeypatch, capsys):
    payload = json.dumps({"releases": {"0.3.0": [{"filename": "herohealth-0.3.0.tar.gz"}]}})

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self):
            return payload.encode()

    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: Response())
    monkeypatch.setenv("GITHUB_REF_NAME", "v0.4.0")
    pypi_check.main()
    assert "does not yet list herohealth 0.4.0" in capsys.readouterr().out


@pytest.mark.parametrize("bad_ref", ["herohealth-v0.3.0", "main", "v0.3", "0.3.0"])
def test_check_pypi_release_rejects_invalid_ref_names(monkeypatch, bad_ref):
    monkeypatch.setenv("GITHUB_REF_NAME", bad_ref)
    with pytest.raises(SystemExit, match="Unexpected release ref name"):
        pypi_check.main()


def test_manual_release_validation_downloads_artifact_without_publishing():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    verify, publish = workflow.split("  publish:\n    if:", 1)
    publish = "  publish:\n    if:" + publish
    assert "permissions: {}" in verify
    assert "workflow_dispatch:" in verify
    assert "inputs:" in verify and "publish:" in verify
    assert "  verify-artifact:" in verify
    assert "  check-pypi:" in verify
    assert "actions/download-artifact@" in verify
    assert "id-token: write" not in verify
    assert "inputs.publish" in publish
    assert "startsWith(github.ref, 'refs/tags/v')" in publish
    assert "needs: [validate, verify-artifact, check-pypi]" in publish
    assert "pypa/gh-action-pypi-publish@" in publish


def test_release_please_workflow_uses_token_and_native_triggers():
    workflow = (ROOT / ".github/workflows/release-please.yml").read_text()
    assert "googleapis/release-please-action@" in workflow
    assert "token: ${{ secrets.RELEASE_PLEASE_TOKEN }}" in workflow
    assert "permissions: {}" in workflow
    for forbidden in (
        "contents: write",
        "pull-requests: write",
        "actions: write",
        "id-token: write",
        "dispatch-ci",
        "dispatch-publish",
        "dispatch_release_pr_ci.py",
        "verify_release_dispatch.py",
        "gh workflow run",
    ):
        assert forbidden not in workflow
    assert not (ROOT / ".github/scripts/dispatch_release_pr_ci.py").exists()
    assert not (ROOT / ".github/scripts/verify_release_dispatch.py").exists()


def test_ci_workflow_avoids_duplicate_branch_and_pr_runs():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "branches: ['**']" not in workflow
    assert "  push:\n    branches: [main]\n  pull_request:\n    branches: [main]" in workflow
    for required_job in ("  test:", "  actionlint:", "  workflow-security:", "  package:"):
        assert required_job in workflow


def test_release_pr_gate_and_pr_title_workflows():
    gate = (ROOT / ".github/workflows/release-pr-gate.yml").read_text()
    assert "permissions: {}" in gate
    assert "pull-requests: read" in gate
    assert "mergeStateStatus" in gate
    assert "release-please--" in gate

    pr_title = (ROOT / ".github/workflows/pr-title.yml").read_text()
    assert "permissions: {}" in pr_title
    assert "pull-requests: read" in pr_title
    assert "pull_request:" in pr_title
    assert "edited" in pr_title
