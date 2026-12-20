# Changelog

All notable changes are documented here following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This project uses [Conventional Commits](https://www.conventionalcommits.org/).

## [0.3.1](https://github.com/andrewtryder/py-herohealth/compare/v0.3.0...v0.3.1) (2026-12-20)


### Bug Fixes

* avoid printing OAuth endpoint URL in probe output ([#14](https://github.com/andrewtryder/py-herohealth/issues/14)) ([4f02d54](https://github.com/andrewtryder/py-herohealth/commit/4f02d542c93c805016132accf7e1966308f5f776))

## [0.3.0](https://github.com/andrewtryder/py-herohealth/compare/v0.2.1...v0.3.0) (2026-12-14)


### Features

* add AsyncHeroClient, PRN dispensing, shared protocol core, and persistence interfaces ([22ca5a3](https://github.com/andrewtryder/py-herohealth/commit/22ca5a37fb089950725cc39afd2d83610a442719))
* consolidate Hero Health SDK with native async support and PRN dispensing ([2df92dd](https://github.com/andrewtryder/py-herohealth/commit/2df92dd3dacb60549f8480e6156c0688b51fc57e))


### Bug Fixes

* harden dispensing safety, persistence scoping, and sync/async parity ([02fd89b](https://github.com/andrewtryder/py-herohealth/commit/02fd89bd7b94b70a4c6a98d1147fc5bd964007b0))
* require journal callbacks on low-level WS dispense and reconcile deferred identity ([946807f](https://github.com/andrewtryder/py-herohealth/commit/946807f6160959613ddf66bf736bf578d72c302d))

## [0.2.1](https://github.com/andrewtryder/py-herohealth/compare/v0.2.0...v0.2.1) (2026-11-30)


### Bug Fixes

* bind shared-cache adopts to credential session identity ([5dd68d6](https://github.com/andrewtryder/py-herohealth/commit/5dd68d6e937051e969b0cb8a98380a4b308632c4))
* isolate auth caches and unresolved account discovery ([23b59e9](https://github.com/andrewtryder/py-herohealth/commit/23b59e989072aa84b93608e96daee424f463c804))

## [0.2.0](https://github.com/andrewtryder/py-herohealth/compare/v0.1.3...v0.2.0) (2026-11-30)


### Features

* add HeroClientConfig and typed HTTP helpers ([b9fdcf1](https://github.com/andrewtryder/py-herohealth/commit/b9fdcf1cd6b4f726713ef10184a962c537dbcf9f))
* export configuration and validation error types ([a3fc0c0](https://github.com/andrewtryder/py-herohealth/commit/a3fc0c08c4cfb2afc3c6b45a3c057da5bfdcec06))
* support config, transport injection, and refresh locking ([8d7d188](https://github.com/andrewtryder/py-herohealth/commit/8d7d188a61c42169dc5a115f2d5440e869298671))


### Bug Fixes

* coordinate refresh rotation and unresolved account discovery ([9a9c205](https://github.com/andrewtryder/py-herohealth/commit/9a9c2058a9d84b5a3bab657bc946b8c4e73f7d30))
* validate HeroClientConfig for all construction paths ([af2eaa2](https://github.com/andrewtryder/py-herohealth/commit/af2eaa22e0eac1a791ac05ebbb02531a25befb5e))

## [0.1.3](https://github.com/andrewtryder/py-herohealth/compare/herohealth-v0.1.2...herohealth-v0.1.3) (2026-11-30)


### Bug Fixes

* add CLI version reporting ([21fb6b0](https://github.com/andrewtryder/py-herohealth/commit/21fb6b07d4804d99c3075fedf965e05386b9b95e))
* improve account selection and credential cache reliability ([6ffb1c8](https://github.com/andrewtryder/py-herohealth/commit/6ffb1c858372682b54acb54e67c46c97c2611021))
* improve resource cleanup and private file permissions ([59c2bdf](https://github.com/andrewtryder/py-herohealth/commit/59c2bdf4559e0976135c6f68cdb01dac26c2910b))

## [Unreleased]

## [0.1.2] - 2026-11-30

### Changed

- Raise minimum supported versions for `filelock`, `python-dotenv`, `httpx`, and `websockets`, and align CI minimum-dependency installs with those floors.
- Update Hatchling, pytest, and pytest-cov development dependencies.

## [0.1.1] - 2026-11-30

A maintenance release focused on usability, documentation, package presentation, and development infrastructure. Existing Python SDK interfaces and safety safeguards are unchanged.

### Documentation

- Redesign the README with an approachable quick-start guide, improved Python and CLI examples, and expanded authentication, configuration, and error-handling documentation.
- Clarify supported functionality and experimental API limitations.
- Improve security and contribution guidance.

### Packaging

- Modernize SPDX license metadata.
- Expand package discovery keywords.
- Improve distribution verification and clean wheel and source-distribution installation checks.

### Development and CI

- Update GitHub Actions to modern, immutable release pins.
- Update pre-commit hooks, Ruff, and mypy.
- Add GitHub Actions security analysis with zizmor.
- Expand minimum-dependency testing on Ubuntu.
- Improve scheduled dependency auditing and release artifact verification.

## [0.1.0] - 2026-11-30

### Added

- Unofficial Hero cloud client, OAuth authentication and guarded dispense flow.
- Reverse-engineering research and endpoint inventory.
- Public `HeroError` base class, API documentation, and coverage reporting.

### Changed

- Support Python 3.12 through 3.14.
- Reject untrusted credential destinations, credential-bearing redirects, malformed token data, and ambiguous dispense inputs.
- Remove sensitive response content from HTTP and OAuth error messages and restrict published distribution contents.
- Require filelock 4.2.1 or newer within major version 4 to exclude vulnerable releases.
- Require python-dotenv 1.2.2 or newer within major version 1 to exclude vulnerable releases.
- Gate publishing on the same test matrix, dependency audit, and validated build used by CI.
