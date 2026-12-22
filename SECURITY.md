# Security

## Report a problem

Please don't open a public issue for a security problem. On GitHub, open the Security tab and press "Report a vulnerability". Only the maintainer can see the report.

Say what you found, how to repeat it and which version you used (`./start.sh --version`, or `start.bat --version` on Windows). Leave out your API keys.

One person maintains Race in their spare time, so there is no promised response time. Fixes go into the latest version only.

## What Race is built for

Race is a tool for one person on their own computer. It has no user accounts, company login or audit trail, and it isn't meant to run on the open internet.

The [threat model](docs/threat-model.md) lists what Race protects, how, and what it doesn't cover.

## Checks

Every change on GitHub runs [these checks](.github/workflows/checks.yml):

- the full test suite on Mac, Windows and Linux, including the security tests
- a scan of every package for reported vulnerabilities, repeated each week
- a scan of the Python code for risky patterns
- a scan of the Git history for leaked keys

No independent security review or penetration test has been done.
