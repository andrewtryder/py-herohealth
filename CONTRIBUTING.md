# Contributing

Install Python 3.12, 3.13, or 3.14, then run `python -m pip install -e '.[dev]'` and `pre-commit install && pre-commit install --hook-type commit-msg`. Run `make lint` and `make test` before submitting changes. Use Conventional Commits, for example `fix: handle expired tokens`.

The package currently supports Python 3.12–3.14. Linux runs the full minimum and latest dependency matrix; targeted macOS and Windows checks are included in CI. Platform-specific behavior is not a guarantee of device compatibility. Ruff and mypy versions are pinned in the development extra and mirrored in pre-commit; update both together.

The project is pre-1.0 and may change behavior between minor releases. Patch releases are intended for compatible fixes; API or protocol changes and their migration implications are documented in the changelog. Research-only wrappers and undocumented service responses may change without notice.

Research contributions belong in `docs/research/`; describe evidence, uncertainties, and app version. Remove credentials, account identifiers, personal health data, and raw captures before sharing. Do not commit APKs or decompiled sources. Tests prohibit external network access; use synthetic credentials and mocked transports. Only explicitly `loopback`-marked local integration tests may open loopback sockets. Do not run tests against a live device or account. Research scripts and documentation are retained in the repository but excluded from distribution artifacts.

Please follow the [code of conduct](https://github.com/andrewtryder/py-herohealth/blob/main/CODE_OF_CONDUCT.md). Report security issues privately as described in the [security policy](https://github.com/andrewtryder/py-herohealth/blob/main/SECURITY.md).

For a release, update the changelog and version, then commit the change and push the matching `v<version>` tag. The release workflow reruns the CI matrix and actionlint for that tag, builds the distributions once, checks their metadata and clean installation, audits their resolved runtime dependencies, and publishes the validated artifacts with OIDC. A manual run of the release workflow validates without publishing. Configure a PyPI trusted publisher for this repository, workflow `release.yml`, and GitHub environment `pypi` before pushing a release tag. A failed check blocks publishing.
