# Changelog

All notable changes are documented here following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This project uses [Conventional Commits](https://www.conventionalcommits.org/).

## [Unreleased]

### Changed

- Modernize CI, development tooling, package metadata, and contributor documentation.
- Add minimum dependency, cross-platform, and source-distribution validation to CI.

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
