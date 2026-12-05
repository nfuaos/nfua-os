# Security Policy

## Reporting a Vulnerability

Please **do not** report security vulnerabilities in public GitHub issues, pull requests, or Discord channels.

Instead, report them privately through one of these channels:

1. **GitHub Private Security Advisories (preferred):**
   [Report a vulnerability privately](https://github.com/nfuaos/nfua-os/security/advisories/new)
2. **Email:** `hinoobfromua@gmail.com` (please include `[SECURITY]` in the subject line)

### What to include
- Affected component or package (e.g. a Polkit/D-Bus helper, shell app, `nfua-bench`, ISO installer, or `nfuaos.org` / `dl.nfuaos.org`)
- NFUA OS version and ISO edition (Standard or NVIDIA)
- Exact reproduction steps or proof-of-concept
- Potential impact and any suggested remediation

We will acknowledge reports promptly, keep you updated while a fix is prepared, and credit you in the release notes if you would like to be named.

---

## Security Scope

### In scope (NFUA OS maintained)
- All first-party NFUA OS packages under [`packages/`](packages/)
- Privileged D-Bus / Polkit helpers (`io.github.nfuaos.*`) and their PolicyKit policy files
- ISO build pipeline (`packages/nfua-iso`), live environment, and native Pure-Rust OS installer (`nfua-setup`)
- Official APT repository signing and distribution (`https://dl.nfuaos.org/apt-rust`)
- `nfuaos.org` website and NFUA-IDX leaderboard backend

### Out of scope (upstream components)
- Unmodified upstream packages from **Ubuntu 26.04 LTS**, **Debian**, **X.Org**, **Mozilla Firefox**, **Flathub**, **Steam/Proton**, or **NVIDIA** proprietary driver components. Please report vulnerabilities in unmodified upstream software directly to the respective upstream security teams (you are still welcome to notify us if NFUA OS's default configuration exposes or amplifies an upstream issue).

---

## Release Signing & Integrity

All official NFUA OS ISOs and APT repository metadata are signed using a dedicated release signing subkey backed by an offline primary GPG key:

- **Primary Key Fingerprint:** `DEF0 17D6 768B 0C7F 5D27 7037 815B 6BD8 8CD3 15D2`
- **Public Key:** [`release/NFUA-RELEASE-KEY.asc`](release/NFUA-RELEASE-KEY.asc)
- **APT Origin Pinning:** Installed systems verify packages against the NFUA OS release keyring (`nfua-keyring`) with explicit APT origin pinning.

---

## Built-In Security Model

- **Zero telemetry:** NFUA OS collects no background diagnostics, analytics, or hardware fingerprints. Leaderboard benchmark submission in `nfua-bench` is strictly opt-in.
- **Polkit-gated privilege separation:** Administrative GUI tools (Firewall, Disk Management, Device Manager, Accounts, System Properties, Sharing, Services, App Installer) run unprivileged in the user session and authenticate root actions individually via PolicyKit.
- **No silent auto-updates:** Updates are manual and user-initiated.
- **System recovery:** Btrfs snapshot / restore point support (`nfua-restore`) lets you roll back system changes cleanly.
