"""Release Please manifest and dynamic versioning invariants."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def package_version() -> str:
    source = ROOT / "src/herohealth/__init__.py"
    match = re.search(r'^__version__ = "([^"]+)"$', source.read_text(), re.M)
    assert match is not None
    return match.group(1)


def test_manifest_matches_package_version():
    manifest = json.loads((ROOT / ".release-please-manifest.json").read_text())
    assert manifest["."] == package_version()


def test_hatch_reads_init_version():
    text = (ROOT / "pyproject.toml").read_text()
    assert 'dynamic = ["version"]' in text
    assert '[tool.hatch.version]\npath = "src/herohealth/__init__.py"' in text


def test_release_please_bootstrap_and_python_strategy():
    config = json.loads((ROOT / "release-please-config.json").read_text())
    assert config["bootstrap-sha"] == "f3f052859583a3f24bd9c8133d19eede517219d1"
    package = config["packages"]["."]
    assert package["release-type"] == "python"
    assert package["include-v-in-tag"] is True
    assert config["include-component-in-tag"] is False
    assert package["include-component-in-tag"] is False
    for path in (
        ".github",
        "docs",
        "tests",
        "CONTRIBUTING.md",
        "AGENTS.md",
        "release-please-config.json",
    ):
        assert path in package["exclude-paths"]
    ci_section = next(s for s in package["changelog-sections"] if s["type"] == "ci")
    assert ci_section["hidden"] is True
