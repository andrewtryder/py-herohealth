# Contributing

Install Python 3.12, 3.13, or 3.14, then run `python -m pip install -e '.[dev]'` and `pre-commit install && pre-commit install --hook-type commit-msg`. Run `make lint` and `make test` before submitting changes. Use Conventional Commits, for example `fix: handle expired tokens`.

The package currently supports Python 3.12–3.14. CI runs the full minimum and latest dependency matrix on Ubuntu only, plus a cross-repository compatibility check against `ha-herohealth` (`ha-compat.yml`). Platform-specific behavior is not a guarantee of device compatibility. Ruff and mypy versions are pinned in the development extra and mirrored in pre-commit; update both together.

The project is pre-1.0 and may change behavior between minor releases. Patch releases are intended for compatible fixes; API or protocol changes and their migration implications are documented in the changelog. Research-only wrappers and undocumented service responses may change without notice.

## Ecosystem Ownership Policy

- **Hero API & Protocol**: Changes to `/frontend/*` endpoints, headers, OAuth PKCE/refresh, account discovery, and WebSocket framing belong in `py-herohealth`.
- **Dispensing Safety & Models**: Eligibility windows, PRN preflight rules, journal schemas, unknown-outcome holds, vacation/device metadata extraction, and schedule calculations belong in `py-herohealth`.
- **Downstream Consumers**: Home Assistant integration behavior (config flows, entities, coordinator, HA services, HA `Store` adapter) lives in [`ha-herohealth`](https://github.com/andrewtryder/ha-herohealth), which pins published `herohealth` releases from PyPI.
- **Versioning & Release Sequencing**: `py-herohealth` and `ha-herohealth` follow independent semantic versioning and independent release cycles. Publish and verify new `herohealth` releases on PyPI before updating downstream `ha-herohealth` pins (`custom_components/hero_health/manifest.json`, `pyproject.toml`, and `uv.lock`) via its dependency-update workflow or `uv lock --upgrade-package herohealth`.

Research contributions belong in `docs/research/`; describe evidence, uncertainties, and app version. Remove credentials, account identifiers, personal health data, and raw captures before sharing. Do not commit APKs or decompiled sources. Tests prohibit external network access; use synthetic credentials and mocked transports. Only explicitly `loopback`-marked local integration tests may open loopback sockets. Do not run tests against a live device or account. Research scripts and documentation are retained in the repository but excluded from distribution artifacts.

Please follow the [code of conduct](https://github.com/andrewtryder/py-herohealth/blob/main/CODE_OF_CONDUCT.md). Report security issues privately as described in the [security policy](https://github.com/andrewtryder/py-herohealth/blob/main/SECURITY.md).

## Releases

Do not hand-edit `__version__` in [`src/herohealth/__init__.py`](src/herohealth/__init__.py) or bump `.release-please-manifest.json` for a normal release. [Release Please](https://github.com/googleapis/release-please) authenticates with `secrets.RELEASE_PLEASE_TOKEN` (matching `ha-herohealth`) and opens a release pull request on `main` from conventional commits (`fix:` patch, `feat:` minor while pre-1.0). CI-only, documentation-only, and test-only maintenance changes are excluded from unnecessary package releases via Conventional Commit rules (`ci:`, `docs:`, `test:`, `chore:`) and `exclude-paths` in `release-please-config.json`.

1. Merge feature and fix pull requests into `main` using Conventional Commits.
2. Wait for the **Release Please** workflow to open or update the release pull request.
3. Confirm required checks (**CI**, **Pull request title**, **Release pull request gate**, and **HA Compatibility**) pass natively on the release pull request (`pull_request` event). Wait until the release pull request is up to date with `main` and **Release pull request gate** is green.
4. Review the release pull request changelog and version, then merge it without bypassing required checks or using administrative merge.
5. Release Please creates the `v*` tag and GitHub Release, which natively triggers **Publish** (`release.yml`) via `push: tags: ['v*']`.
6. **Publish** rebuilds and validates artifacts (including tag and `.release-please-manifest.json` version alignment), confirms the version is not already on PyPI, and stops at the protected `pypi` environment.
7. A maintainer approves the `pypi` deployment in the GitHub Actions UI after reviewing the validation summary and SHA-256 manifest. Never approve publication through the API or disable environment protection.

Manual validation: run **Publish** (`workflow_dispatch`) with `publish=false` (default) on a branch to exercise validation without uploading. Trusted publishing is configured for owner `andrewtryder`, repository `py-herohealth`, workflow `release.yml`, environment `pypi`.
