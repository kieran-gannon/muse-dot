# Security Policy

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities, exposed credentials, privilege-escalation bugs, or privacy leaks.

Instead, report vulnerabilities privately using GitHub’s **Private Vulnerability Reporting** (“Report a vulnerability” under the repository’s **Security** tab). If private reporting is unavailable, open a minimal issue asking for a private contact channel without including exploit details, secrets, or personal data.

## What to Include

- Affected component and commit/revision (e.g., `duplex/duplex.py`, `standalone/run`, `native/overlay/...`).
- Clear reproduction steps or impact summary.
- **Redacted** logs only—strip tokens, keys, pairing files, `state.json`, IP addresses, hostnames, transcripts, and audio recordings.

## Scope

In scope:
- Privilege escalation or sandbox escapes from `UID 23170` (`chroot`) or `UID 23171` (`hey-muse`).
- Bypasses of the five-command allowlist (`DotOnly` executor).
- Authentication or loopback-binding bypasses on ports `8765`, `8792`, or `duplex.sock`.
- Unintended audio transmission or local recording persistence.
- Installer/rollback bugs that could expose secrets or corrupt device recovery.

Out of scope:
- Meta Muse cloud service behavior or mobile app policies (report those directly to Meta).
- Upstream TECHO5 firmware vulnerabilities (report those to [TECHO5](https://github.com/HuskerMinion/techo5-dot)).
- Physical attacks by someone with root SSH or hardware serial access to your own Dot.

## Operational Security Reminders

- Pair only on a dedicated, clean BLE host using a non-admin account ([docs/pairing.md](docs/pairing.md)).
- Use key-based SSH over your local LAN; keep password login disabled.
- Never run the same Muse `pairing.json` identity on two devices simultaneously.
- Use the physical mute switch when you want the microphones disabled.
