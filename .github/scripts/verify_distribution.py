"""Inspect and smoke-test the exact wheel and sdist built by CI."""

from __future__ import annotations

import argparse
import email
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

FORBIDDEN = {"scripts", "tests", "captures", "artifacts", "docs", "__pycache__"}
ROOT = Path(__file__).resolve().parents[2]
VERSION_SOURCE = ROOT / "src/herohealth/__init__.py"
MANIFEST_SOURCE = ROOT / ".release-please-manifest.json"


def check_names(names: list[str]) -> None:
    assert any(name.endswith("herohealth/py.typed") for name in names), "py.typed missing"
    for name in names:
        parts = {part.lower() for part in Path(name).parts}
        assert not parts.intersection(FORBIDDEN), f"Unexpected artifact: {name}"
        assert not any(part == ".env" or part.startswith(".env.") for part in parts), name
        assert not name.lower().endswith((".apk", ".apks", ".pcap", ".pcapng", ".har", ".pyc")), (
            name
        )


def check_metadata(raw: str) -> str:
    metadata = email.message_from_string(raw)
    assert metadata["Name"] == "herohealth"
    assert metadata["License-Expression"] == "MIT"
    assert "LICENSE" in metadata.get_all("License-File", [])
    match = re.search(r'^__version__ = "([^"]+)"$', VERSION_SOURCE.read_text(), re.M)
    assert match is not None and metadata["Version"] == match.group(1)
    assert SpecifierSet(metadata["Requires-Python"]) == SpecifierSet(">=3.12,<3.15")
    requirements = [Requirement(item) for item in metadata.get_all("Requires-Dist", [])]
    expected = {
        "aiohttp": ">=3.14.0,<4",
        "filelock": ">=4.3.1,<5",
        "python-dotenv": ">=1.2.4,<2",
        "httpx": ">=0.28.1,<1",
        "websockets": ">=17.4,<18",
    }
    runtime = [item for item in requirements if not item.marker or "extra" not in str(item.marker)]
    assert len(runtime) == len(expected), "Unexpected runtime dependencies"
    for requirement in runtime:
        name = requirement.name.lower()
        assert name in expected and requirement.specifier == SpecifierSet(expected[name]), name
    readme = metadata.get_payload()
    for target in re.findall(r"\]\(([^)]+)\)", readme):
        assert target.startswith(("https://", "http://", "mailto:", "#")), (
            f"Relative README link: {target}"
        )
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        assert os.environ.get("GITHUB_REF_NAME") == "v" + metadata["Version"], (
            "Tag/version mismatch"
        )
        if MANIFEST_SOURCE.is_file():
            import json as json_module

            manifest = json_module.loads(MANIFEST_SOURCE.read_text())
            root_version = manifest.get(".")
            assert root_version == metadata["Version"], "Release Please manifest mismatch"
    return metadata["Version"]


def run() -> None:
    if sys.flags.optimize:
        raise RuntimeError("Run distribution validation without Python optimization")
    parser = argparse.ArgumentParser()
    parser.add_argument("dist", type=Path)
    parser.add_argument("--runtime-requirements", required=True, type=Path)
    args = parser.parse_args()
    wheels = list(args.dist.glob("*.whl"))
    sdists = list(args.dist.glob("*.tar.gz"))
    assert len(wheels) == len(sdists) == 1 and len(list(args.dist.iterdir())) == 2
    with zipfile.ZipFile(wheels[0]) as wheel:
        names = wheel.namelist()
        check_names(names)
        assert any(name.endswith(".dist-info/licenses/LICENSE") for name in names)
        assert "herohealth/__init__.py" in names and "herohealth/cli.py" in names
        metadata_paths = [name for name in names if name.endswith(".dist-info/METADATA")]
        assert len(metadata_paths) == 1
        version = check_metadata(wheel.read(metadata_paths[0]).decode("utf-8"))
    with tarfile.open(sdists[0], "r:gz") as sdist:
        names = sdist.getnames()
        check_names(names)
        for required in ("LICENSE", "README.md", "SECURITY.md", "pyproject.toml"):
            assert any(name.endswith("/" + required) for name in names), required
        metadata_paths = [
            member for member in sdist.getmembers() if member.name.endswith("/PKG-INFO")
        ]
        assert len(metadata_paths) == 1
        stream = sdist.extractfile(metadata_paths[0])
        assert stream is not None
        assert check_metadata(stream.read().decode("utf-8")) == version
    for artifact in (wheels[0], sdists[0]):
        verify_install(artifact, version, args.runtime_requirements)
    print(
        f"Validated {len(names)} sdist files, {len(files_from_wheel(wheels[0]))} wheel files and both clean installations."
    )


def verify_install(artifact: Path, version: str, runtime_requirements: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="herohealth-release-check-") as directory:
        root = Path(directory)
        venv = root / "venv"
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        bindir = venv / ("Scripts" if os.name == "nt" else "bin")
        python = bindir / ("python.exe" if os.name == "nt" else "python")
        subprocess.run(
            [str(python), "-m", "pip", "install", str(artifact.resolve())],
            cwd=root,
            env=env,
            check=True,
        )
        subprocess.run([str(python), "-m", "pip", "check"], cwd=root, env=env, check=True)
        smoke = """import importlib.resources, socket, herohealth
from pathlib import Path
from herohealth import AsyncHeroClient, HeroClient, HeroError, AuthError, RateLimitError, TokenSet, DispenseError, DispenseOutcomeUnknown, summarize
assert herohealth.__version__ == EXPECTED_VERSION
assert "site-packages" in herohealth.__file__
assert importlib.resources.files("herohealth").joinpath("py.typed").is_file()
assert issubclass(RateLimitError, AuthError) and issubclass(AuthError, HeroError)
assert AsyncHeroClient is not None
def deny(*args, **kwargs): raise AssertionError("unexpected network use")
socket.socket.connect = deny
socket.socket.connect_ex = deny
socket.getaddrinfo = deny
with HeroClient(token_path=Path("tokens.json")) as client:
    assert client.home and client.user
"""
        subprocess.run(
            [str(python), "-c", f"EXPECTED_VERSION = {version!r}\n" + smoke],
            cwd=root,
            env=env,
            check=True,
        )
        cli = bindir / ("herohealth.exe" if os.name == "nt" else "herohealth")
        subprocess.run(
            [str(cli), "--help"], cwd=root, env=env, check=True, stdout=subprocess.DEVNULL
        )
        result = subprocess.run(
            [str(python), "-m", "pip", "list", "--format=json"],
            cwd=root,
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        excluded = {"herohealth", "pip", "setuptools", "wheel"}
        packages = json.loads(result.stdout)
        dependencies = [
            f"{item['name']}=={item['version']}"
            for item in packages
            if item["name"].lower() not in excluded
        ]
        assert dependencies, "Runtime dependencies missing"
        if artifact.suffix == ".whl":
            runtime_requirements.write_text("\n".join(sorted(dependencies)) + "\n")


def files_from_wheel(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as wheel:
        return wheel.namelist()


if __name__ == "__main__":
    run()
