# Security Policy

## Reporting a Vulnerability

Please **do not** report security vulnerabilities in public GitHub issues, pull requests, or Discord channels.

Instead, report them privately through GitHub's encrypted vulnerability reporting channel:

1. **GitHub Private Security Advisories (required):**
   [Report a vulnerability privately](https://github.com/nfuaos/nfua-os/security/advisories/new)

### What to include
- Affected component or package (e.g. a Polkit/D-Bus helper, shell app, `nfua-bench`, ISO installer, or `nfuaos.org` / `dl.nfuaos.org`)
- NFUA OS version and ISO edition (Standard or NVIDIA)
- Exact reproduction steps or proof-of-concept
- Potential impact and any suggested remediation

We will acknowledge reports promptly, keep you updated while a fix is prepared, and credit you in the release notes if you would like to be named.

---

## Security Scope

### In scope (NFUA OS maintained)
- All 83 Pure-Rust workspace crates under [`apps/`](apps/) and [`crates/`](crates/) and first-party distro packages under [`packages/`](packages/)
- Privileged D-Bus / Polkit helpers (`nfua-helperd`, `io.github.nfuaos.*`) and their PolicyKit policy files
- ISO build pipeline (`packages/nfua-iso`), live environment, and native Pure-Rust OS installer (`nfua-setup`)
- Official APT repository signing and distribution (`https://dl.nfuaos.org/apt-rust`)
- `nfuaos.org` website, Community Themes Hub (`nfuaos.org/themes`), and NFUA-IDX leaderboard backend

### Out of scope (upstream components)
- Unmodified upstream packages from **Ubuntu 26.04 LTS**, **Debian**, **X.Org**, **Mozilla Firefox**, **Flathub**, **Steam/Proton**, or **NVIDIA** proprietary driver components. Please report vulnerabilities in unmodified upstream software directly to the respective upstream security teams (you are still welcome to notify us if NFUA OS's default configuration exposes or amplifies an upstream issue).

---

## Release Signing & Integrity

All official NFUA OS ISOs and APT repository metadata are signed using a dedicated release signing subkey backed by an offline primary GPG key:

- **Primary Key Fingerprint:** `DEF0 17D6 768B 0C7F 5D27 7037 815B 6BD8 8CD3 15D2`
- **Public Key:** [`release/NFUA-RELEASE-KEY.asc`](release/NFUA-RELEASE-KEY.asc)
- **APT Origin Pinning:** Installed systems verify packages against the NFUA OS release keyring (`nfua-keyring`) with explicit APT origin pinning.

---

## Built-In Security Model (Hardened in Beta 5.0)

NFUA OS 26.04 Beta 5.0 ships after **61 security &amp; real-hardware audits across all 83 Rust crates** with **zero remaining Critical or High issues** and zero personal build-path leaks across shipped release binaries:

- **Firewall enabled by default (`ufw`):** Fresh Beta 5.0 installations enable `ufw` out of the box with a **default-deny incoming** policy and allow outgoing traffic.
- **Hardened SSH defaults (`10-nfua-hardening.conf`):** When SSH is installed/enabled, NFUA OS enforces key-only authentication on WAN interfaces with a LAN-only password fallback, preventing exposed internet password brute-forcing.
- **LLMNR disabled:** Link-Local Multicast Name Resolution is disabled in `systemd-resolved` to mitigate local-network credential-relay and name-poisoning attacks.
- **Full-disk encryption &amp; atomic Btrfs rollback:** `nfua-setup` provisions **LUKS2** encryption with a separate unencrypted 1 GiB `/boot` partition and **Argon2id** key derivation, paired with atomic `RENAME_EXCHANGE` Btrfs snapshot rollback in `nfua-restore`.
- **Polkit privilege separation with grab &amp; arming protection:** Administrative GUI tools (Firewall, Disk Management, Device Manager, Accounts, System Properties, Sharing, Services, App Installer) run unprivileged in the user session and authenticate root actions individually via PolicyKit. The native Polkit agent enforces input grab and brief arming guards to prevent focus-stealing or clickjacking confirmation.
- **Untrusted `.desktop` launcher gate:** The desktop shell gates execution of untrusted `.desktop` launchers behind an explicit user confirmation before launching commands.
- **Terminal &amp; Commander RCE guards:** `nfua-terminal` and `nfua-commander` enforce strict escape-sequence, URI, and command-invocation guards against untrusted input and remote code execution vectors.
- **Lockscreen verified D-Bus sender &amp; ScreenSaver compliance:** `nfua-lockscreen` verifies D-Bus caller credentials before accepting lock/control signals and implements the standard `org.freedesktop.ScreenSaver` interface.
- **Resource &amp; DoS caps:** `nfua-searchd` is bounded by systemd `MemoryMax=512M` plus a `>50k` flat-folder indexing guard, and `earlyoom` protects low-RAM systems against OOM lockups.
- **Zero telemetry &amp; manual updates:** NFUA OS collects no background diagnostics, analytics, or hardware fingerprints; benchmark submission in `nfua-bench` is strictly opt-in, and system updates are always manual and user-initiated.
