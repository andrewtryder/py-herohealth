# Security policy

Report suspected vulnerabilities privately using [GitHub's vulnerability reporting](https://github.com/andrewtryder/py-herohealth/security/advisories/new) or email [atr@andrewtryder.com](mailto:atr@andrewtryder.com).
Do not include credentials, account identifiers, personal health data, or raw
captures in a report; describe the issue with synthetic examples instead. Do
not open a public issue with vulnerability details.

The latest release in the 0.2.x series is supported. Older published releases may
receive critical fixes at maintainer discretion; 0.1.x is no longer actively supported.

Protect passwords, access and refresh tokens, cached token files, account data,
and logs containing personal health information. Use a private cache directory;
the lock and journal only coordinate clients sharing that directory.
On Windows, configure the directory's access controls explicitly; POSIX file
permission bits do not establish equivalent Windows ACL protection.

This is an unofficial, reverse-engineered API. Protocols and responses can
change without notice. The OAuth callback's state value is checked when
present, but observed behavior also permits a missing state; the full protocol
and the resulting CSRF protection are not verified. Do not assume the client
offers stronger guarantees than the observed behavior.

Medication and device mutations, including dispense, are experimental and can
affect a real device. A preflight is not proof that a physical operation is
safe. Never automatically retry an operation whose outcome is unknown; check
the device and account first.
