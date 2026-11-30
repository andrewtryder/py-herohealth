# Contributing

Install Python 3.12, 3.13, or 3.14, then run `python -m pip install -e '.[dev]'` and `pre-commit install && pre-commit install --hook-type commit-msg`. Run `make lint` and `make test` before submitting changes. Use Conventional Commits, for example `fix: handle expired tokens`.

Research contributions belong in `docs/research/`; describe evidence, uncertainties, and app version. Remove credentials, account identifiers, personal health data, and raw captures before sharing. Do not commit APKs or decompiled sources. Tests prohibit external network access; use synthetic credentials and mocked transports. Only explicitly `loopback`-marked local integration tests may open loopback sockets. Do not run tests against a live device or account. Research scripts and documentation are retained in the repository but excluded from distribution artifacts.

For a release, update the changelog and run `hatch version <version>` (install Hatch separately); pre-releases such as `0.2.0rc1` are supported. Commit the change and push the matching `v<version>` tag. Configure a PyPI trusted publisher for this repository, workflow `release.yml`, and environment `pypi` before pushing a release tag. The workflow publishes that tag with OIDC.
