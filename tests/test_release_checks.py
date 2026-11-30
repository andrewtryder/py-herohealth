"""Regression tests for release metadata and artifact checks."""

from email.message import EmailMessage
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".github/scripts/verify_distribution.py"
SPEC = importlib.util.spec_from_file_location("verify_distribution", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
release_checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release_checks)


def metadata(
    *,
    filelock="filelock>=4.2.1,<5",
    dotenv="python-dotenv>=1.2.2,<2",
    body="See [research](https://github.com/example/research).",
):
    message = EmailMessage()
    message["Name"] = "herohealth"
    message["Version"] = "0.1.0"
    message["Requires-Python"] = ">=3.12,<3.15"
    message["Requires-Dist"] = filelock
    message["Requires-Dist"] = dotenv
    message["Requires-Dist"] = "httpx>=0.27,<1"
    message["Requires-Dist"] = "websockets>=14,<16"
    message.set_payload(body)
    return message.as_string()


def test_release_metadata_accepts_matching_tag(monkeypatch):
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", "v0.1.0")
    assert release_checks.check_metadata(metadata()) == "0.1.0"


@pytest.mark.parametrize(
    "change",
    [
        {"filelock": "filelock>=3.13,<4"},
        {"dotenv": "python-dotenv>=1,<2"},
        {"body": "See [research](docs/research/README.md)."},
    ],
)
def test_release_metadata_rejects_unsafe_requirements_and_relative_links(change, monkeypatch):
    monkeypatch.delenv("GITHUB_REF_TYPE", raising=False)
    with pytest.raises(AssertionError):
        release_checks.check_metadata(metadata(**change))


def test_release_metadata_rejects_mismatched_tag(monkeypatch):
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    monkeypatch.setenv("GITHUB_REF_NAME", "v0.1.1")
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
