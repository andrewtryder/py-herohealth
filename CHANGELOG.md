# Changelog

All notable changes are documented here following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). This project uses [Conventional Commits](https://www.conventionalcommits.org/).

## [0.1.0] - Unreleased

### Added

- Unofficial Hero cloud client, OAuth authentication and guarded dispense flow.
- Reverse-engineering research and endpoint inventory.
- Public `HeroError` base class, API documentation, and coverage reporting.

### Changed

- Support Python 3.12 through 3.14.
- Reject untrusted credential destinations, credential-bearing redirects, malformed token data, and ambiguous dispense inputs.
- Remove sensitive response content from HTTP and OAuth error messages and restrict published distribution contents.
