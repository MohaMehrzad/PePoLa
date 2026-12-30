# Reporting a security concern

PePoLa is experimental. Start with the current source on `main` and state the revision, operating system and tool version you examined. The [hardening report](HARDENING.md) describes the boundaries of the existing checks.

Keep sensitive information out of public issues, pull requests and example programs. Use **Security → Report a vulnerability** on the GitHub repository when that option is available. If it is unavailable, request a private reporting channel in a public issue without disclosing details.

Include the affected component, expected behavior, observed impact and a minimal example using disposable data. Remove credentials, personal information, machine-specific paths and private programs before sharing.

Build and test unfamiliar projects in an isolated workspace. Inspect scripts and generated code before running them. The interpreter's expression budget limits evaluation. A native executable has the permissions of the account that starts it.
