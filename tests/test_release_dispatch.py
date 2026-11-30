"""Release Please CI dispatch and tag normalization regressions."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DISPATCH = ROOT / ".github/scripts/dispatch_release_pr_ci.py"
VERIFY = ROOT / ".github/scripts/verify_release_dispatch.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_normalize_tag_name_strips_ref_prefix():
    verify = _load(VERIFY, "verify_release_dispatch")
    assert verify.normalize_tag_name("refs/tags/v0.2.0") == "v0.2.0"
    assert verify.normalize_tag_name("v0.2.0") == "v0.2.0"
    assert verify.normalize_tag_name("refs/tags/herohealth-v0.1.3") == "herohealth-v0.1.3"


def test_dispatch_release_pr_ci_requires_pr_number(monkeypatch):
    dispatch = _load(DISPATCH, "dispatch_release_pr_ci")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("PRS", json.dumps([{"version": "0.2.0"}]))
    with pytest.raises(SystemExit, match="numeric PR number"):
        dispatch.main()


def test_dispatch_release_pr_ci_dispatches_head_oid(monkeypatch):
    dispatch = _load(DISPATCH, "dispatch_release_pr_ci")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("PRS", json.dumps([{"number": 7, "headBranchName": "release/v0.2.0"}]))

    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if argv[:3] == ["gh", "pr", "view"]:
            payload = {
                "number": 7,
                "headRefOid": "abc123" * 5 + "abcd",
                "headRefName": "release-please--branches--main",
                "baseRefName": "main",
                "headRepository": {"nameWithOwner": "owner/repo"},
            }
            return type("R", (), {"returncode": 0, "stdout": json.dumps(payload), "stderr": ""})()
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    dispatch.main()
    assert calls[-1] == [
        "gh",
        "workflow",
        "run",
        "ci.yml",
        "--repo",
        "owner/repo",
        "--ref",
        "abc123" * 5 + "abcd",
    ]


def test_release_please_config_uses_v_prefixed_tags_only():
    config = json.loads((ROOT / "release-please-config.json").read_text())
    assert config["include-component-in-tag"] is False
    package = config["packages"]["."]
    assert package["include-v-in-tag"] is True
    assert package["include-component-in-tag"] is False


def test_release_please_workflow_uses_dispatch_script():
    workflow = (ROOT / ".github/workflows/release-please.yml").read_text()
    assert "dispatch_release_pr_ci.py" in workflow
    assert "headSha" not in workflow


def test_verify_release_dispatch_rejects_component_prefixed_tag(monkeypatch):
    verify = _load(VERIFY, "verify_release_dispatch")
    monkeypatch.setattr(verify, "package_version", lambda: "0.2.0")
    monkeypatch.setattr(verify, "manifest_version", lambda: "0.2.0")
    monkeypatch.setattr(
        __import__("sys"),
        "argv",
        [
            "verify_release_dispatch.py",
            "--repository",
            "owner/repo",
            "--tag",
            "herohealth-v0.2.0",
            "--version",
            "0.2.0",
            "--sha",
            "deadbeef",
        ],
    )
    with pytest.raises(SystemExit, match="Tag mismatch"):
        verify.run()


def test_check_pypi_release_fails_when_version_exists(monkeypatch, capsys):
    pypi = _load(ROOT / ".github/scripts/check_pypi_release.py", "check_pypi_release")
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
        pypi.main()
    assert exc.value.code == 1
    assert "already on PyPI" in capsys.readouterr().err
