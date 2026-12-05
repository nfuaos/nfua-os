<div align="center">

<a href="https://nfuaos.org">
  <img src="docs/assets/hero-banner.png" alt="NFUA OS — Pure-Rust Gaming Linux Desktop" width="100%">
</a>

### 100% Pure-Rust gaming Linux OS (`nfua-wm` + `nfua-sessiond` + `nfua-helperd` + `nfua-setup` + 86 built-in apps) — **0.69 GB idle RAM**, **~30s Pure-Rust OS installer**, **Live Art Engine**, **real uncomposited hardware fullscreen**, **Day 1 Fortnite Linux Beta**, **Laptop Command Center**, and **1-click live OTA updates**.

**[Website &amp; Downloads](https://nfuaos.org)** · **[Pure-Rust Shell Source](https://github.com/nfuaos/nfua-shell-rs)** · **[All 86 Apps](https://nfuaos.org/inside)** · **[Beta 4.0 Patch Notes](https://nfuaos.org/patches#beta-4.0)** · **[Bench Leaderboard](https://nfuaos.org/leaderboard)** · **[Discord](https://nfuaos.org/discord)** · **[Support](https://nfuaos.org/support)**

[![Release](https://img.shields.io/badge/release-26.04%20Beta%204.0-1f6feb?style=flat-square)](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta4.0)
[![Patch Notes](https://img.shields.io/badge/patch%20notes-Beta%204.0-0ea5e9?style=flat-square)](https://nfuaos.org/patches#beta-4.0)
[![Downloads](https://img.shields.io/github/downloads/nfuaos/nfua-os/total?label=downloads&style=flat-square&color=2ea043)](https://github.com/nfuaos/nfua-os/releases)
[![Last Commit](https://img.shields.io/github/last-commit/nfuaos/nfua-os?style=flat-square&color=0ea5e9)](https://github.com/nfuaos/nfua-os/commits/main)
[![Velocity](https://img.shields.io/badge/velocity-881%20commits%20%2F%205%20days-38bdf8?style=flat-square)](#engineering-velocity)
[![Pure Rust](https://img.shields.io/badge/pure%20rust-1.19M%20LOC%20%C2%B7%2082%20crates-f97316?style=flat-square)](#engineering-velocity)
[![Tests](https://img.shields.io/badge/tests-3%2C843%20automated-10b981?style=flat-square)](#engineering-velocity)
[![License](https://img.shields.io/badge/license-Unlicense%20%2F%20GPL--2.0-2ea043?style=flat-square)](LICENSE)
[![Discord](https://img.shields.io/badge/community-Discord-5865F2?style=flat-square)](https://nfuaos.org/discord)

<br>

<a href="https://youtu.be/ZPqpgnPlBuI">
  <img src="docs/assets/launch-video.webp" alt="Watch the NFUA OS launch video on YouTube" width="92%">
</a>

</div>

> [!IMPORTANT]
> **NFUA OS 26.04 Beta 4.0 (Pure-Rust OS Installer, Zero-Python &amp; Live Art Engine)** (`v26.04-beta4.0`) is live with **sub-2.00 GiB Standard &amp; NVIDIA ISOs** hosted directly on [GitHub Releases](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta4.0) + `dl.nfuaos.org/beta4.0` and 1-click GPG-signed APT OTA ([read the visual Patch Notes](https://nfuaos.org/patches#beta-4.0))! Ships the native **Pure-Rust OS Installer (`nfua-setup`)** (`1.37 MB`, `50 ms` launch, ~30s Btrfs/Ext4 install across UEFI, Secure Boot &amp; Legacy BIOS — **zero Calamares, zero Qt6/KF6, zero NFUA Python files on the ISO!**), the **Live Art Engine** (**Physically Accurate Northern Lights / Aurora Borealis** `3.3 ms` 4K, **`Midnight Rain`** `0.69 ms` 4K, **`Sakura Night`** `0.35 ms` 4K, **`Twilight Comets`** `2.7 ms` 4K, **Morphing Polyhedra** `1.4 ms` 4K, **8 Color Themes + 360° Hue Shift**, **Monitor-Hz Auto FPS**, **Custom 5–500 FPS**, `0.00%` CPU in games), a zero-scroll **Horizontal Tabbed Personalization Studio** (`960×680`, 4 tabs), modernized **15-control Performance Options + native Pure-Rust font smoothing**, and crisp esports defaults (**Crisp Springs** physics, **Centered Taskbar**, **Esports Folders**, **Flat 1:1 Raw Mouse**, and **Non-DSC 144 Hz 4K** live display init). Zero Xfce, zero Calamares, zero Qt6/KF6, zero Electron, zero NFUA Python files on the ISO. Found a bug or hardware quirk? [Open an issue](https://github.com/nfuaos/nfua-os/issues/new/choose) or drop by [Discord](https://nfuaos.org/discord).

> [!NOTE]
> The Pure-Rust desktop workspace (`Cargo.toml`, `crates/nfua-common-rs`, `apps/nfua-*-rs` — mirrored in [`nfuaos/nfua-shell-rs`](https://github.com/nfuaos/nfua-shell-rs)) powers the entire shell, window manager, root Polkit daemon, and native `nfua-setup` OS installer with zero Xfce, zero Qt6/KF6, zero Electron, and zero NFUA Python files on the ISO. The legacy Beta 1.3 implementation remains archived on tag [`v26.04-beta1.3`](https://github.com/nfuaos/nfua-os/tree/v26.04-beta1.3).

<a id="engineering-velocity"></a>

## Engineering Velocity — 881 Commits & 1.19M Lines of Pure Rust in 5 Days

Because public releases are mirrored cleanly as squashed snapshots, GitHub's Pulse widget only sees 1 commit per Beta. Here is the real daily telemetry straight from the Pure-Rust workspace git history:

<p align="center">
  <img src="docs/assets/dev-velocity.svg" alt="NFUA OS Engineering Velocity: 881 commits in 5 days, 1.19M lines of Pure Rust, 3,843 automated tests, 12 public releases" width="100%">
</p>

---

## Pure-Rust Optimization — Real-Hardware Benchmarks (Up to 10× Faster, 2.5×–44× Less RAM)

The entire desktop shell, window manager, and 86 everyday apps are written from scratch in **Pure Rust** — zero GNOME, KDE, Xfce, Qt, GTK, or Electron. Rendered with `tiny-skia` + AVX2 SIMD into MIT-SHM buffers over `x11rb` (`0.00` idle wakeups/s), compiled with LTO into a single stripped **~45 MB** multi-call binary.

<p align="center">
  <img src="docs/assets/beta20-ram-before-after.webp" alt="Real 4 GB laptop running 16 apps open simultaneously: Beta 1.3 Python 1.6 GB (44%) vs Beta 2.0 Pure Rust 0.8 GB (22%)" width="100%">
  <br>
  <sub><strong>Same 2012 4 GB RAM laptop, exact same 16 open apps + Task Manager:</strong> Beta 1.3 Python used <code>1.6 / 3.7 GB (44%)</code> vs. Beta 2.0 Pure Rust using <code>0.8 / 3.7 GB (22%)</code> with <code>0 B</code> swap — <strong>157.9 MB True PSS for all 38 NFUA processes combined (~4.9 MB/app)</strong>.</sub>
</p>

| Machine | Metric | Beta 1.3 (Python/Qt) | Beta 2.0 (Pure-Rust) | Improvement |
| :--- | :--- | ---: | ---: | ---: |
| **4 GB RAM Laptop (1366×768)** | Idle total OS RAM (`free -m`) | `1,703 MB` (`44.8%`) | **`691 MB` (`18.2%`)** | **−1,012 MB (`2.46×` less)** |
| | Idle NFUA Shell Only (23 daemons) | — | **`79.5 MB` True PSS** (`0` Python) | **`desktop` 7.1 MB · `taskbar` 6.5 MB · `startmenu` 4.8 MB** |
| | **16 Apps Open + Task Manager** | `1.6 / 3.7 GB` (`44%`) · Committed `4.1 GB` | **`0.8 / 3.7 GB` (`22%`)** · Committed `1.9 GB` | **`2×` less RAM, `0 B` swap** |
| **16 GB Thin-and-Light Laptop** | Idle total OS RAM (`free -m`) | `2,922 MB` | **`1,408 MB`** | **−1,514 MB (`2.08×` less)** |
| | NFUA Shell Sum RSS | `1,632.4 MB` (`23` Python procs) | **`403.0 MB`** (`0` NFUA Python) | **`4.05×` less RSS (`105.5 MB` True PSS)** |
| | Hidden Start Menu / Clipboard | `110.2 MB` / `101.6 MB` RSS | **`5.3 MB` / `2.3 MB` PSS** | **`20.8×` / `44×` smaller** |
| **16 GB Desktop Box (1080p)** | NFUA Shell Only True PSS | `661.3 MB` | **`114.3 MB`** (`0` NFUA Python) | **`5.8×` less True PSS** |
| **App Startup Latency** | Cold-open shell applets &amp; tools | ~250–600 ms (Python/Qt import) | **~25–60 ms (native ELF)** | **Up to `10×` faster** |

> **Beta 4.0 Zero-Python &amp; Zero-Calamares architecture:** Replacing Xfce and all root D-Bus helpers with native Rust binaries (`nfua-wm`, `nfua-sessiond`, `nfua-helperd`, and `nfua-shell-bin`) removed every Python desktop daemon, and **Beta 4.0** finishes the Pure-Rust transition by replacing Calamares, Qt6/KF6 (`92` packages / `139 MB` unpacked), and the final live warning script with **`nfua-setup` (`1.37 MB`, `50 ms` start)** — leaving **zero Calamares, zero Qt6/KF6, and zero NFUA Python files on the ISO**, and cutting both ISOs under **2.00 GiB**.

---

## Desktop Showcase (200% Pixel-Perfect Lossless Captures)

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-install.webp" alt="NFUA App Installer with 1-click Steam and Epic Games Store Fortnite Linux Beta" width="100%">
      <br>
      <sub><strong>App Installer (Day 1 Fortnite Ready)</strong> — 1-click official native Linux <strong>Epic Games Store (Fortnite Linux Beta)</strong>, Steam, GE-Proton, OBS Studio, Lutris, Heroic &amp; Flathub.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-startmenu-modern.webp" alt="Modern Titanium Neon C6 Start Menu in Pure Rust" width="100%">
      <br>
      <sub><strong>Dual-Mode UI: Classic &amp; Modern (Titanium Neon)</strong> — Live 1-click switching across 4 independent Layout &amp; Style controls, zero-scroll 4-tab <strong>Personalization Studio</strong> (<code>960×680</code>), and X11 <code>SHAPE</code> rounded popups.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-settings.webp" alt="NFUA Settings Performance page with CPU Mitigations and ZRAM controls" width="100%">
      <br>
      <sub><strong>Settings &amp; Hardware Control</strong> — True Power Engine GPU/CPU tuning, 4K display modes with <code>No DSC</code> badge, 15-control Performance Options + Pure-Rust font smoothing, and ZRAM controls.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-taskmgr.webp" alt="Pure-Rust Task Manager with live CPU, Memory, GPU, and Disk graphs" width="100%">
      <br>
      <sub><strong>Pure-Rust Task Manager</strong> — Instant-open wall-clock CPU, Memory, GPU &amp; Disk graphs, <code>Options → Style</code> switcher, double-click Summary view, and low-overhead monitoring.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-bench.webp" alt="NFUA-IDX v3.0 Hardware Benchmark and ELO rating card" width="100%">
      <br>
      <sub><strong>NFUA-IDX v3.0 Benchmark</strong> — Offline 6-channel hardware index (Potato PC → Supercomputer) with Flex Card export and opt-in <a href="https://nfuaos.org/leaderboard">community leaderboard</a>.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-desktop-full.webp" alt="Full NFUA OS dark-mode X11 desktop running Steam and built-in tools" width="100%">
      <br>
      <sub><strong>Full NFUA OS Desktop</strong> — Uncomposited X11 running Steam + Dota 2, File Explorer, Task Manager, Device Manager, Start Menu &amp; Registry Editor.</sub>
    </td>
  </tr>
</table>

---

## Why X11 + Pure Rust?

- **Real Uncomposited Hardware Fullscreen:** X11 with the compositor **OFF by default** (`F12` toggles anytime) lets games scan out directly to the GPU (true page-flipping) rather than forcing Wayland-style composited borderless buffering — plus automatic borderless fullscreen stacking above the taskbar.
- **Pure-Rust OS Installer (`nfua-setup`) &amp; ~30s Hardware Install:** `1.37 MB` native binary opening in `50 ms` across 6 HiDPI steps (`100%–200%` live scaling), supporting **Btrfs** (`@`, `@home`, `@log`, `@restore`) &amp; **Ext4**, **UEFI + Secure Boot + Legacy BIOS**, Erase / Replace / Manual partitioning (*Edit partitions...* + *Refresh*), OOBE carry-over, and zero Calamares / Qt6 / Python bloat.
- **Live Art Engine (`0.00%` CPU in Games &amp; Paused):** Software-rendered 4K procedural art — **Physically Accurate Northern Lights (Aurora Borealis)** (`3.3 ms`), **`Midnight Rain`** (`0.69 ms`), **`Sakura Night`** (`0.35 ms`), **`Twilight Comets`** (`2.7 ms`), and **Morphing Polyhedra** (`1.4 ms`) — plus `.mp4` loops, **8 Color Themes + 360° Hue Shift**, **Monitor-Hz Auto FPS**, **Custom `5–500 FPS`**, continuous animation behind desktop context menus, and a `0%` CPU default wallpaper matching the login greeter.
- **Horizontal Personalization Studio &amp; Esports Defaults:** Zero-scroll `960×680` 4-tab Studio (`Background`, `Colors`, `Layout &amp; Style`, `Desktop &amp; Icons`), **15-control Performance Options** + native **Pure-Rust font smoothing**, **Crisp Springs** window physics, **Centered Taskbar**, **Esports Folders**, **Flat 1:1 Raw Mouse** (`libinput` zero accel), and **Non-DSC 144 Hz 4K** live display init.
- **Dedicated Laptop Command Center (`System → Laptop`):** Auto-detected vendor fan/cooling profiles, Intel/AMD RAPL PL1 CPU power-limit unlock, multi-vendor battery charge limits, 1-click Intel `i915` PSR2 display-freeze fix, and out-of-the-box Fn media/brightness hotkeys.
- **Zero-Copy OBS Vulkan Capture Inside Steam Pressure Vessel:** Pre-installed `linux-gamecapture` bridges Steam Linux Runtime / Proton containers directly to host OBS via a peer-UID-verified abstract Unix socket (`@linux-gamecapture-<uid>`) with zero extra frame copies.
- **Game Mode (`Win+G`) &amp; Fullscreen-Proof `Ctrl+Alt+Del`:** Freezes selected background apps (`SIGSTOP`), pins game CPU cores cleanly, and gives you a raw XInput2 `Ctrl+Alt+Del` rescue overlay that pops over frozen fullscreen games with 1-click *Kill game*.
- **Familiar Classic &amp; Modern Workflow, 86 Built-In Apps:** Classic or Modern Taskbar, inline taskbar search pill, tabbed File Explorer with non-blocking copies &amp; dual pane (`F3`), brand-new Pure-Rust **PDF Viewer** (`nfua-pdf`) and **1-Button Voice Recorder** (`nfua-recorder`), Instant Search (`Win+S`), Clipboard History (`Win+V`), Snip (`Print`), Task Manager, Device Manager, Disk Management, Services, Event Viewer, Task Scheduler, Firewall, and Registry Editor with full undo history.
- **Full control with guardrails:** Zero telemetry, zero forced updates, zero forced accounts. System-changing tools use explicit confirmations, Polkit privilege elevation, and automatic restore points.

---

## Two Signed Sub-2 GiB ISO Editions (Beta 4.0 ISOs + 1-Click OTA)

Both Standard and NVIDIA ISOs are now **under 2.00 GiB**, so both editions are hosted directly on **[GitHub Releases (`v26.04-beta4.0`)](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta4.0)** as well as **`dl.nfuaos.org/beta4.0`** and **[nfuaos.org](https://nfuaos.org/#download)**:

| Edition | Filename &amp; Mirrors | Size | SHA-256 | Best For |
| :--- | :--- | :---: | :--- | :--- |
| **NVIDIA Edition** | `nfua-os-nvidia-26.04-beta4.0-amd64.iso`<br>[GitHub Release](https://github.com/nfuaos/nfua-os/releases/download/v26.04-beta4.0/nfua-os-nvidia-26.04-beta4.0-amd64.iso) · [R2 Mirror](https://dl.nfuaos.org/beta4.0/nfua-os-nvidia-26.04-beta4.0-amd64.iso) | `2.07 GB (1.93 GiB)` | `f0a8319f814db7542cd4a84502c6bca374327961f13704d80e302c2c3aac5475` | NVIDIA GTX 16 / RTX 20–50 — ships with Canonical-signed `nvidia-driver-595-open` (Secure Boot ready), 32-bit Vulkan/Steam libs, 4 EAC v2 GRUB flags, and GPU power-cap support |
| **AMD & Intel Edition** | `nfua-os-26.04-beta4.0-amd64.iso`<br>[GitHub Release](https://github.com/nfuaos/nfua-os/releases/download/v26.04-beta4.0/nfua-os-26.04-beta4.0-amd64.iso) · [R2 Mirror](https://dl.nfuaos.org/beta4.0/nfua-os-26.04-beta4.0-amd64.iso) | `1.74 GB (1.62 GiB)` | `ece3c6fd85570a30a805ec9d8f6fa37bf4af55fb3a49525536a7136beb003606` | AMD Radeon, Intel Iris Xe / Arc, GTX 10 &amp; older GPUs, laptops, and VMs — open-source Mesa / Vulkan drivers |

---

## Game &amp; Anti-Cheat Compatibility

| Category | Status | Notes |
| :--- | :---: | :--- |
| **Epic Games Store &amp; Fortnite Linux Beta (EAC Linux v2)** | ✅ | **Day 1 1-click install** right inside **App Installer → Gaming** (official native Linux `.deb` direct from Epic Games). Enable **UEFI Secure Boot** in BIOS — NFUA OS ships Canonical-signed Ubuntu 26.04 kernels, `shim-signed`, and Canonical-signed NVIDIA open modules so EAC Linux v2 attestation works out of the box! |
| **EAC &amp; BattlEye Proton Titles** | ✅ | Games with Linux/Proton anti-cheat runtime enabled (e.g., Elden Ring, DayZ, Arma, Halo MCC, etc.) run cleanly via Steam + Proton / GE-Proton |
| **Native Linux &amp; Valve Games** | ✅ | Dota 2, Counter-Strike 2, Team Fortress 2, and native Vulkan titles run out of the box |
| **Steam + Proton / GE-Proton &amp; Non-Steam Launchers** | ✅ | Overwatch, Cyberpunk 2077, Baldur's Gate 3, Lutris, Heroic, Prism Launcher &amp; thousands of PC games |
| **Streaming &amp; Capture** | ✅ | OBS Studio + pre-installed `linux-gamecapture` for direct zero-copy Vulkan/OpenGL capture (works across Steam Pressure Vessel / Proton containers via peer-UID-verified abstract Unix socket) |
| **Kernel-Driver Anti-Cheat Games (Unsupported on Linux)** | ❌ | Titles whose publishers enforce proprietary kernel anti-cheat drivers that block Linux |

Tested a game, anti-cheat title, or GPU configuration? Share it in [Issues](https://github.com/nfuaos/nfua-os/issues/new/choose) or [Discord](https://nfuaos.org/discord).

---

## How NFUA OS Compares

Checked December 2026. If any detail below becomes outdated, [open an issue](https://github.com/nfuaos/nfua-os/issues) and we'll update it.

| | **NFUA OS (Beta 4.0)** | **CachyOS** | **Bazzite** | **Linux Mint** |
| :--- | :--- | :--- | :--- | :--- |
| **Base** | Ubuntu 26.04 LTS | Arch (rolling) | Fedora Atomic (immutable) | Ubuntu LTS |
| **Display Stack** | **100% Xfce-Free Pure-Rust** (`nfua-wm` + `nfua-sessiond` + `nfua-shell-rs`) on uncomposited **X11** | KDE / GNOME / Wayland | KDE / GNOME / Wayland | Cinnamon / Xfce / MATE |
| **Idle RAM (4 GB Laptop)** | **`0.69 GB`** (`0.8 GB` w/ 16 apps open) | ~1.2–1.6 GB | ~1.5–2.0 GB | ~0.9–1.2 GB |
| **Desktop Experience** | `nfua-setup` (`1.37 MB`, ~30s Pure-Rust installer) + 86 built-in Pure-Rust apps + `nfua-wm` (**Crisp Springs**) + Live Art Engine + Classic &amp; Modern UI | Upstream DE + gaming tweaks | Steam Deck / console-first | Classic Linux desktop |
| **Gaming &amp; Anti-Cheat** | 1-click seamless Steam (`GE-Proton10-34`) &amp; **Epic Games / Fortnite Beta** (Secure Boot + 4 EAC v2 flags + GPU auto-fix), Game Mode (`Win+G`), `Alt+Z` HUD, `linux-gamecapture` | Custom kernels, schedulers, gaming meta-package | Gamescope session, pre-tuned Steam/Proton | General purpose (manual gaming setup) |
| **Built-in Benchmark** | **NFUA-IDX v3.0** (6-channel ELO + web leaderboard) | None built-in | None built-in | None built-in |
| **Target User** | Competitive PC gamers &amp; speed-obsessed power users | Arch tinkerers chasing rolling updates | Handhelds, HTPCs, immutable Fedora users | General desktop beginners |

---

## What's Inside (86 Built-In Apps &amp; Services)

- **Pure-Rust Stack (`nfua-wm`, `nfua-sessiond`, `nfua-helperd`, `nfua-setup`, [`nfuaos/nfua-shell-rs`](https://github.com/nfuaos/nfua-shell-rs)):** 100% Xfce-free, zero-Python native X11 window manager (`nfua-wm`, `1.9 MB`), session supervisor (`nfua-sessiond`, `1.0 MB`), 11/11 root Polkit D-Bus daemon (`nfua-helperd`, `2.6 MB`), native OS installer (`nfua-setup`, `1.37 MB`, `50 ms` launch), and single stripped multi-call desktop binary (`/usr/lib/nfua-os/nfua-shell-bin`) powering the entire desktop — Taskbar, Start Menu, Desktop + Live Art Engine &amp; Horizontal Personalization Studio, File Explorer (inline archive browsing, smart extract &amp; Map Network Drive), Copy Progress, File Dialog, Alt+Tab, Action Center, Instant Search, Run Box, Clipboard, OSD, Fullscreen `Ctrl+Alt+Del`, Lockscreen, Login Greeter, Task Manager, Settings, App Installer, Welcome, PDF Viewer, Voice Recorder, Paint, Photo Viewer, Notepad, Calculator, Clock, Sticky Notes, Terminal, Studio, Game Mode, Game Library, Presets Wheel, `Alt+Z` Overlay, NFUA-IDX Benchmark, Keybinder, Device Manager, Disk Management, Services, Event Viewer, Task Scheduler, Registry Editor, Computer Management, System Info, Resource Monitor, Firewall, Folder Sharing, User Accounts, System Properties, Power, Sound, Network, Startup, Security, System Restore, Backup, Cleanup, Health Check, Polkit Agent &amp; more.
- **Distro Packages &amp; Builder (`packages/`):** `linux-gamecapture`, `nfua-scroll` (with default game exclusions), `nfua-iso` reproducible sub-2 GiB dual-ISO builder (`87/87` automated UEFI + Legacy BIOS QEMU CI checks), `nfua-live` (zero Python), `nfua-setup` (`1.37 MB` Pure-Rust OS installer, zero Calamares / Qt6), `nfua-release`, `nfua-keyring`, `nfua-os-desktop`, and `nfua-os-nvidia`.

---

## System Requirements

| | Minimum | Recommended |
| :--- | :--- | :--- |
| **CPU** | 64-bit Intel or AMD (x86_64) | Modern 6+ core Intel Core or AMD Ryzen |
| **RAM** | 4 GB *(idles at 0.69 GB, 0.8 GB w/ 16 apps!)* | 16 GB+ |
| **Storage** | 25 GB free disk space | 64 GB+ NVMe / SATA SSD |
| **GPU** | OpenGL 3.3 / Vulkan-capable GPU | NVIDIA GTX 16 / RTX 20–50 (NVIDIA ISO) or AMD Radeon / Intel Arc (Standard ISO) |
| **Firmware** | UEFI or Legacy BIOS | **UEFI + Secure Boot ON** *(supported out of the box on both Standard &amp; NVIDIA editions via Canonical-signed kernels &amp; NVIDIA open modules — required for Fortnite EAC Linux v2)* |

---

## Download, Verify &amp; Flash USB

### 1. Download &amp; Verify GPG + SHA-256

Download `SHA256SUMS`, `SHA256SUMS.asc`, and `NFUA-RELEASE-KEY.asc` from [`release/`](release/), the [GitHub Release `v26.04-beta4.0`](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta4.0), or `https://dl.nfuaos.org/beta4.0/`:

```bash
curl -LO https://dl.nfuaos.org/beta4.0/NFUA-RELEASE-KEY.asc
curl -LO https://dl.nfuaos.org/beta4.0/SHA256SUMS
curl -LO https://dl.nfuaos.org/beta4.0/SHA256SUMS.asc
gpg --import NFUA-RELEASE-KEY.asc
# Expected offline primary key fingerprint:
# DEF0 17D6 768B 0C7F 5D27 7037 815B 6BD8 8CD3 15D2
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
```

### 2. Write to a USB Drive (4 GB+ stick)

- **Ventoy** (recommended — just drop the `.iso` file onto your Ventoy USB)
- **Rufus** or **balenaEtcher** on another PC
- **Linux CLI** (replace `/dev/sdX` with your USB device):
  ```bash
  sudo dd if=nfua-os-nvidia-26.04-beta4.0-amd64.iso of=/dev/sdX bs=4M status=progress oflag=sync
  ```

Updates are always **manual** — NFUA OS never silently reboots or forces background upgrades while you play.

---

## Contributing, Security &amp; Licensing

- **Pure-Rust Desktop Shell Source:** [`nfuaos/nfua-shell-rs`](https://github.com/nfuaos/nfua-shell-rs)
- **Bugs &amp; Hardware Reports:** [Open an issue](https://github.com/nfuaos/nfua-os/issues/new/choose)
- **Community &amp; Support:** [Join the NFUA OS Discord](https://nfuaos.org/discord)
- **Security Vulnerabilities:** Please **do not** open a public issue — see [`SECURITY.md`](SECURITY.md) for private disclosure via [GitHub Security Advisories](https://github.com/nfuaos/nfua-os/security/advisories/new)
- **Licensing:** All original NFUA OS code is dedicated to the public domain under **The Unlicense** ([`LICENSE`](LICENSE)); original artwork is **CC0 1.0**; `linux-gamecapture` is **GPL-2.0-or-later**; matching third-party GPL/LGPL source offers are archived in [`release/GPL-SOURCE-OFFER.txt`](release/GPL-SOURCE-OFFER.txt).

---

<sub><strong>Disclaimer:</strong> NFUA OS is an independent open-source project built on Ubuntu 26.04 LTS and is not affiliated with, endorsed by, or sponsored by Canonical Ltd., Valve Corporation, Epic Games, Inc., NVIDIA Corporation, or Mozilla Corporation. Ubuntu, Steam, Proton, Epic Games, Fortnite, NVIDIA, GeForce, Firefox, and all other product names and trademarks are the property of their respective owners.</sub>
