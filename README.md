<div align="center">

<a href="https://nfuaos.org">
  <img src="docs/assets/hero-banner.png" alt="NFUA OS — Fast, Familiar Gaming Linux Desktop" width="100%">
</a>

### A fast, familiar gaming desktop built from scratch in Rust. Low input latency, zero-compositor fullscreen with direct GPU scanout, 0.4 GB in-use idle RAM (~0.6 GB `free -m`), and 1-click updates.

**[Website &amp; Downloads](https://nfuaos.org)** · **[Desktop Source](https://github.com/nfuaos/nfua-shell-rs)** · **[All 89 Apps](https://nfuaos.org/inside)** · **[Beta 9.0 Patch Notes](https://nfuaos.org/patches#beta-9.0)** · **[Latency Probe](https://nfuaos.org/probe)** · **[Community Themes](https://nfuaos.org/themes)** · **[Bench Leaderboard](https://nfuaos.org/leaderboard)** · **[Discord](https://nfuaos.org/discord)** · **[Support](https://nfuaos.org/support)**

[![Release](https://img.shields.io/badge/release-26.04%20Beta%209.0-1f6feb?style=flat-square)](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta9.0)
[![Patch Notes](https://img.shields.io/badge/patch%20notes-Beta%209.0-0ea5e9?style=flat-square)](https://nfuaos.org/patches#beta-9.0)
[![Downloads](https://img.shields.io/github/downloads/nfuaos/nfua-os/total?label=downloads&style=flat-square&color=2ea043)](https://github.com/nfuaos/nfua-os/releases)
[![Last Commit](https://img.shields.io/github/last-commit/nfuaos/nfua-os?style=flat-square&color=0ea5e9)](https://github.com/nfuaos/nfua-os/commits/main)
[![Velocity](https://img.shields.io/badge/velocity-1%2C549%20commits%20%2F%2010%20days-38bdf8?style=flat-square)](#engineering-velocity)
[![Codebase](https://img.shields.io/badge/codebase-1.88M%20LOC%20%C2%B7%20101%20crates-f97316?style=flat-square)](#engineering-velocity)
[![Tests](https://img.shields.io/badge/tests-6%2C932%20automated-10b981?style=flat-square)](#engineering-velocity)
[![License](https://img.shields.io/badge/license-Unlicense%20%2F%20GPL--2.0-2ea043?style=flat-square)](LICENSE)
[![Discord](https://img.shields.io/badge/community-Discord-5865F2?style=flat-square)](https://nfuaos.org/discord)

<br>

<a href="https://youtu.be/ZPqpgnPlBuI">
  <img src="docs/assets/launch-video.webp" alt="Watch the NFUA OS launch video on YouTube" width="92%">
</a>

</div>

> [!IMPORTANT]
> **NFUA OS 26.04 Beta 9.0** (`v26.04-beta9.0`) is live with **GPG-signed Standard (`1.69 GB`) &amp; NVIDIA (`2.04 GB`) ISOs**, **NFUA Latency Probe v1.1**, and a **1-click signed OTA update** on `dl.nfuaos.org/apt-rust` ([read the Beta 9.0 Patch Notes](https://nfuaos.org/patches#beta-9.0)):
> - **NFUA Latency Probe v1.1 &amp; Live Global Scoreboard ([nfuaos.org/probe](https://nfuaos.org/probe)):** Cross-platform input-polling &amp; frame-pacing proof tool for Linux and Windows (portable `616 KB` `.exe`) with `3-2-1 → 20 s` standardized benchmark, live Display Stack + OS Mouse Accel (`Flat 1:1`) verification, 1-click online validation, and Gold `S+` proof cards (`100.00%` stability, `1.7 µs` jitter σ, `0` missing reports, `19.0 µs` kernel→app on NFUA OS `7.3.8-nfua3`).
> - **10,000 Hz+ Futureproof Display &amp; Input Pipeline + 2,000 FPS Live Wallpapers:** Zero-compositor direct GPU scanout, drift-free VBlank pacing, and raw kernel `evdev` input ready for `8,000–10,000 Hz+` mice and next-gen ultra-high-Hz displays (`0` hitches > 10 ms across `91,552` measured frames; live wallpapers up to `2,000 FPS`, auto-pausing to `0.00%` CPU in-game).
> - **NFUA HUD v4.1 &amp; Built-In Vulkan Capture (`nfua-capture-d`):** Smooth/Sharp 8-bit 4K HUD text toggle, 0-anchored flatline ECG frametime graph, 6th `Classic Multi` theme across all presets, and built-in `Alt+Z` GPU capture &amp; Instant Replay with custom `Clips` folder picker.
> - **Custom Linux `7.3.8-nfua3` Kernel &amp; Hardened `nfua-sched`:** Universal Clang 21 ThinLTO kernel + prebuilt `nvidia-595-open` modules + automatic Secure Boot fallback (`7.0.0-48-generic`), verified at `ENQ_SKIP_EXITING = 0` and `REFILL_SLICE_DFL = 0` with Dual-CCD game isolation (`7/7` game threads on CCD0, `15/16` hogs on CCD1).
> - **Ironclad Boot &amp; Hardware-Zoo Proof:** Zero-deadlock `nfua-dm` splash handoff (`~3.5 s` cold userspace boot, `0` ordering cycles, `0` failed units with Secure Boot OFF &amp; ON), verified from a **2005 x86-64-v1 CPU (`0` SIGILL)** and **2012 2 GB laptop (`462 MB` idle RAM)** to **4Kn NVMe Btrfs hard power-cut (`0` scrub errors)** and self-healing configs.
> - **Desktop Polish:** Inline Task Manager `Free RAM` / `Trim Idle Apps...` header controls + awake-only GPU 0 30-minute history, fixed Mouse Settings badges, and accurate UEFI GRUB installer summaries.
> - **1-click upgrade on any existing install:** Open **Settings → Updates** or run `sudo apt update && sudo apt full-upgrade`.
>
> Found a bug or hardware quirk? [Open an issue](https://github.com/nfuaos/nfua-os/issues/new/choose) or stop by [Discord](https://nfuaos.org/discord).

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/beta90-hud-style.webp" alt="NFUA HUD v4.1 Layout and Style showing Classic Multi theme, Smooth/Sharp 4K HUD text toggle, and live ECG frametime graph" width="100%">
      <br>
      <sub><strong>NFUA HUD v4.1 — Smooth/Sharp 4K Text, Classic Multi &amp; ECG Graph</strong> — Live 1:1 preview with 0-anchored flatline frametime graph and 6 color themes.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/beta90-hud-capture.webp" alt="NFUA HUD v4.1 Capture tab showing HEVC/H.264/AV1 Vulkan GPU recording, Instant Replay, and custom Clips folder picker" width="100%">
      <br>
      <sub><strong>Built-In Vulkan GPU Capture &amp; Instant Replay (`nfua-capture-d`)</strong> — Codec, FPS, bitrate, dual-track mic, and custom <code>Clips</code> folder picker.</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/assets/beta90-taskmgr-memory.webp" alt="NFUA Task Manager Performance Memory tab with inline Free RAM and Trim Idle Apps buttons, Paged/Non-paged pool counters, and live GPU 0 history" width="88%">
  <br>
  <sub><strong>Task Manager Memory Polish (`nfua-taskmgr`)</strong> — Inline <code>Free RAM</code> &amp; <code>Trim Idle Apps...</code> controls, full pool visibility, and awake-only GPU 0 30-minute history.</sub>
</p>

<a id="engineering-velocity"></a>

## Engineering Velocity — 1,549 Commits &amp; 1.88M LOC in 10 Days

Public releases are mirrored as clean squashed snapshots, so GitHub's Pulse tab only counts one commit per Beta. Here is the live telemetry straight from the development workspace:

<p align="center">
  <img src="docs/assets/dev-velocity.svg" alt="NFUA OS Engineering Velocity: 1,549 commits in 10 days, 1.88M lines of code, 6,932 automated tests, 20 public releases" width="100%">
</p>

---

## Real-Hardware Benchmarks (Up to 10× Faster, 2.5×–44× Less RAM)

The window manager, desktop shell, OS installer, and 89 built-in apps are native binaries rendered directly into shared-memory buffers (`0.00` idle wakeups/s) and compiled into a single stripped **~45 MB** multi-call executable — no GNOME, KDE, Xfce, Qt, GTK, or Electron.

<p align="center">
  <img src="docs/assets/beta20-ram-before-after.webp" alt="Real 4 GB laptop running 16 apps open simultaneously: Beta 1.3 Python 1.6 GB (44%) vs Beta 2.0 native shell 0.8 GB (22%)" width="100%">
  <br>
  <sub><strong>Same 2012 4 GB laptop, exact same 16 open apps + Task Manager:</strong> Beta 1.3 (Python/Qt) used <code>1.6 / 3.7 GB (44%)</code> vs. the native shell using <code>0.8 / 3.7 GB (22%)</code> with <code>0 B</code> swap — <strong>157.9 MB True PSS for all 38 desktop processes combined (~4.9 MB/app)</strong>.</sub>
</p>

| Machine | Metric | Beta 1.3 (Python/Qt) | Beta 2.0+ (Native Rust) | Improvement |
| :--- | :--- | ---: | ---: | ---: |
| **4 GB RAM Laptop (1366×768)** | Idle OS RAM (in-use / `free -m`) | `1,703 MB` (`44.8%`) | **`416 MB` in-use · `~610 MB` `free -m`** | **−1,093 MB (`2.79×` less)** |
| | Idle Shell Only (23 daemons) | — | **`79.5 MB` True PSS** (`0` Python) | **`desktop` 7.1 MB · `taskbar` 6.5 MB · `startmenu` 4.8 MB** |
| | **16 Apps Open + Task Manager** | `1.6 / 3.7 GB` (`44%`) · Committed `4.1 GB` | **`0.8 / 3.7 GB` (`22%`)** · Committed `1.9 GB` | **`2×` less RAM, `0 B` swap** |
| **16 GB Thin-and-Light Laptop** | Idle total OS RAM (`free -m`) | `2,922 MB` | **`1,408 MB`** | **−1,514 MB (`2.08×` less)** |
| | Shell Sum RSS | `1,632.4 MB` (`23` Python procs) | **`403.0 MB`** (`0` NFUA Python) | **`4.05×` less RSS (`105.5 MB` True PSS)** |
| | Hidden Start Menu / Clipboard | `110.2 MB` / `101.6 MB` RSS | **`5.3 MB` / `2.3 MB` PSS** | **`20.8×` / `44×` smaller** |
| **16 GB Desktop Box (1080p)** | Shell Only True PSS | `661.3 MB` | **`114.3 MB`** (`0` NFUA Python) | **`5.8×` less True PSS** |
| **App Startup Latency** | Cold-open shell applets &amp; tools | ~250–600 ms (Python/Qt import) | **~25–60 ms (native ELF)** | **Up to `10×` faster** |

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
      <img src="docs/assets/nfua-startmenu-modern.webp" alt="Modern Titanium Neon Start Menu" width="100%">
      <br>
      <sub><strong>Classic &amp; Modern UI Modes</strong> — Switch live between sharp Classic and rounded Titanium Neon layouts in the zero-scroll 4-tab <strong>Personalization Studio</strong>.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-settings.webp" alt="NFUA Settings Performance page with CPU Mitigations and ZRAM controls" width="100%">
      <br>
      <sub><strong>Settings &amp; Hardware Control</strong> — GPU/CPU power tuning, 4K display modes with <code>No DSC</code> indicator, 15-control visual performance options, font smoothing, and ZRAM controls.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-taskmgr.webp" alt="Native Task Manager with live CPU, Memory, GPU, and Disk graphs" width="100%">
      <br>
      <sub><strong>Native Task Manager</strong> — Instant-open wall-clock CPU, Memory, GPU &amp; Disk graphs, live style switcher, and double-click Summary view.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/nfua-bench.webp" alt="NFUA-IDX v3.0 Hardware Benchmark and ELO rating card" width="100%">
      <br>
      <sub><strong>NFUA-IDX v3.0 Benchmark</strong> — Offline 6-channel hardware benchmark with Flex Card export and an opt-in <a href="https://nfuaos.org/leaderboard">community leaderboard</a>.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-desktop-full.webp" alt="Full NFUA OS dark-mode desktop running Steam and built-in tools" width="100%">
      <br>
      <sub><strong>Full NFUA OS Desktop</strong> — Zero-compositor desktop running Steam + Dota 2 alongside File Explorer, Task Manager, Device Manager, Start Menu, and Registry Editor.</sub>
    </td>
  </tr>
</table>

---

## Why NFUA OS?

- **Real zero-compositor fullscreen:** the desktop ships with the compositor **off by default** (`F12` toggles anytime) so games page-flip straight to the GPU with minimal input latency, proper borderless stacking, and Direct Scanout support.
- **~30-second built-in installer:** A 1.37 MB native installer launches in ~50 ms and handles Btrfs (with atomic rollback), Ext4, LUKS2 + Argon2id, UEFI + Secure Boot + Legacy BIOS, and live HiDPI scaling — no Calamares or Qt6.
- **4K 160 Hz Live Wallpapers (`0%` CPU in games):** Procedural Northern Lights, Midnight Rain, Sakura Night, Twilight Comets, Morphing Polyhedra, and `.mp4` loops with 8 color palettes, 360° hue shift, and automatic pause while gaming.
- **Classic or Modern look + Community Themes:** Pick a sharp classic desktop or a rounded Titanium Neon look, browse [nfuaos.org/themes](https://nfuaos.org/themes), enable optional 160 Hz window physics, and get flat 1:1 raw mouse input out of the box.
- **111 languages everywhere:** All 67 built-in GUI apps ship with live locale switching across 111 languages.
- **Built for real laptops too:** Audited on an LG Gram 14 and a 4 GB HP Pavilion 15 — battery charge-limit persistence across 5 hardware backends, RTD3 dGPU idle, vendor fan profiles, Intel/AMD RAPL power unlock, fractional HiDPI, and working Fn keys.
- **Gaming &amp; streaming ready:** Game Mode (`Win+G`) pauses chosen background apps, a raw XInput2 `Ctrl+Alt+Del` screen rescues frozen fullscreen games in one click, and pre-installed `linux-gamecapture` gives OBS zero-copy Vulkan capture inside Steam Proton containers.
- **Hardened defaults, zero nagging:** Firewall enabled out of the box, hardened SSH, LLMNR off, zero telemetry, zero forced reboots, and manual 1-click updates with explicit confirmations and Btrfs restore points.

---

## Two Signed ISO Editions (Beta 9.0 + 1-Click Signed OTA)

Both ISOs are hosted on **`dl.nfuaos.org/beta9.0`** and **[nfuaos.org](https://nfuaos.org/#download)** with matching GPG signatures &amp; checksums on **[GitHub Releases (`v26.04-beta9.0`)](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta9.0)**. Existing installs upgrade in 1 click via **Settings → Updates** or `sudo apt update && sudo apt full-upgrade` (`dl.nfuaos.org/apt-rust`):

| Edition | Filename &amp; Download | Size | SHA-256 | Best For |
| :--- | :--- | :---: | :--- | :--- |
| **NVIDIA Edition** | `nfua-os-nvidia-26.04-beta9.0-amd64.iso`<br>[Direct Download (R2 CDN)](https://dl.nfuaos.org/beta9.0/nfua-os-nvidia-26.04-beta9.0-amd64.iso) · [SHA256 &amp; GPG](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta9.0) | `2.04 GB (1.90 GiB)` | `942044f086cecebbabfae8456127649c057c84dfd08bc10c78ed5e44c77ef6d5` | NVIDIA GTX 16 / RTX 20–50 — `7.3.8-nfua3` kernel + prebuilt MOK-signed `nvidia-595-open` modules + Canonical-signed `7.0.0-48-generic` Secure Boot auto-fallback, `nfua-dm`, `nftables`, `nfua-sched`, `NFUA HUD v4.1 & Capture`, and `Latency Probe v1.1` |
| **AMD &amp; Intel Edition** | `nfua-os-26.04-beta9.0-amd64.iso`<br>[Direct Download (R2 CDN)](https://dl.nfuaos.org/beta9.0/nfua-os-26.04-beta9.0-amd64.iso) · [SHA256 &amp; GPG](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta9.0) | `1.69 GB (1.57 GiB)` | `34d0eb39afbe5760b4ec220eaa29f65b0092eec078d0fb3079918c51f0039744` | AMD Radeon, Intel Iris Xe / Arc, GTX 10 &amp; older GPUs, laptops, and VMs — `7.3.8-nfua3` + Secure Boot auto-fallback, open-source Mesa / Vulkan, `nfua-dm`, `nftables`, `nfua-sched`, `NFUA HUD v4.1 & Capture`, and `Latency Probe v1.1` |

---

## Game &amp; Anti-Cheat Compatibility

| Category | Status | Notes |
| :--- | :---: | :--- |
| **Epic Games Store &amp; Fortnite Linux Beta (EAC Linux v2)** | ✅ | 1-click install inside **App Installer → Gaming** (official native Linux `.deb` from Epic Games). Enable **UEFI Secure Boot** in BIOS — Canonical-signed Ubuntu 26.04 kernels, `shim-signed`, and signed NVIDIA open modules are included out of the box. |
| **EAC &amp; BattlEye Proton Titles** | ✅ | Titles with Linux/Proton anti-cheat enabled (Elden Ring, DayZ, Arma, Halo MCC, etc.) run cleanly via Steam + Proton / GE-Proton. |
| **Native Linux &amp; Valve Games** | ✅ | Dota 2, Counter-Strike 2, Team Fortress 2, and native Vulkan titles work out of the box. |
| **Steam + Proton &amp; Non-Steam Launchers** | ✅ | Overwatch, Cyberpunk 2077, Baldur's Gate 3, Lutris, Heroic, Prism Launcher, and thousands of PC games. |
| **Streaming &amp; Capture** | ✅ | OBS Studio + pre-installed `linux-gamecapture` for direct zero-copy Vulkan/OpenGL capture across Steam Pressure Vessel / Proton containers. |
| **Proprietary Kernel Anti-Cheat Games** | ❌ | Games whose publishers ship kernel-only anti-cheat drivers that explicitly block Linux. |

Tested a game, anti-cheat title, or GPU setup? Share it in [Issues](https://github.com/nfuaos/nfua-os/issues/new/choose) or [Discord](https://nfuaos.org/discord).

---

## How NFUA OS Compares

Checked December 2026. If anything below goes out of date, [open an issue](https://github.com/nfuaos/nfua-os/issues) and we'll update it.

| | **NFUA OS (Beta 9.0)** | **CachyOS** | **Bazzite** | **Linux Mint** |
| :--- | :--- | :--- | :--- | :--- |
| **Base** | Ubuntu 26.04 LTS | Arch (rolling) | Fedora Atomic (immutable) | Ubuntu LTS |
| **Display Stack** | Custom zero-compositor native display stack (no Xfce/KDE/GNOME) | KDE / GNOME | KDE / GNOME | Cinnamon / Xfce / MATE |
| **Idle RAM (4 GB Laptop)** | **`0.4 GB` in-use** (`~462 MB` on 2 GB VM, `0.8 GB` w/ 16 apps) | ~1.2–1.6 GB | ~1.5–2.0 GB | ~0.9–1.2 GB |
| **Desktop &amp; Apps** | ~30s native installer, 89 built-in apps (incl. Latency Probe v1.1, HUD v4.1 &amp; Capture, NFUA Remote), 111 languages, 2,000 FPS live wallpapers | Upstream DE + gaming tweaks | Steam Deck / console-first | Classic Linux desktop |
| **Gaming &amp; Anti-Cheat** | Custom `7.3.8-nfua3` kernel (Clang 21 ThinLTO + Secure Boot auto-fallback), `nfua-sched`, built-in `NFUA HUD v4.1 & Capture`, 10,000 Hz+ pipeline, 1-click Steam &amp; Epic/Fortnite Beta | Custom kernels &amp; schedulers | Gamescope session, pre-tuned Steam | General purpose (manual setup) |
| **Built-in Benchmarks** | **NFUA-IDX v3.0** + **NFUA Latency Probe v1.1** ([nfuaos.org/probe](https://nfuaos.org/probe)) | None built-in | None built-in | None built-in |
| **Best Fit** | Competitive PC gamers &amp; speed-focused desktop users | Arch tinkerers on rolling updates | Handhelds, HTPCs, immutable setups | General desktop beginners |

---

## Architecture &amp; What's Inside (89 Built-In Apps)

The entire desktop workspace is open source in [`nfuaos/nfua-shell-rs`](https://github.com/nfuaos/nfua-shell-rs) (101 Rust crates, zero Xfce, zero LightDM, zero UFW, zero Qt6/GTK3, zero Electron, zero NFUA Python files on the ISO). The legacy Beta 1.3 Python/Qt codebase remains archived on tag [`v26.04-beta1.3`](https://github.com/nfuaos/nfua-os/tree/v26.04-beta1.3).

| Component | Binary / Path | Role |
| :--- | :--- | :--- |
| **Window Manager** | `nfua-wm` (`1.9 MB`) | Native window manager with zero-compositor fullscreen and direct GPU scanout, snapping, and optional 160 Hz window physics |
| **Display Manager** | `nfua-dm` + `nfua-greeter` | Native display manager and login greeter (replaces LightDM) |
| **Session Supervisor** | `nfua-sessiond` (`1.0 MB`) | Lightweight desktop session lifecycle &amp; crash-recovery supervisor |
| **Root Privilege Daemon** | `nfua-helperd` (`2.6 MB`) | Polkit-gated root D-Bus helper including direct kernel `nftables` firewall |
| **OS Installer** | `nfua-setup` (`1.37 MB`) | Native 6-step HiDPI installer (Btrfs, Ext4, LUKS2, Secure Boot, ~30s install) |
| **Desktop &amp; 89 Apps** | `/usr/lib/nfua-os/nfua-shell-bin` + `/usr/bin/nfua-remote` | Single LTO multi-call binary powering the desktop shell and built-in apps, paired with native NFUA Remote LAN &amp; Phone QR streaming |
| **Distro Packages** | `packages/` | `linux-gamecapture`, `nfua-scroll`, `nfua-iso` (reproducible dual-ISO builder with `87/87` QEMU CI checks), `nfua-live`, `nfua-release`, `nfua-keyring`, `nfua-os-desktop`, `nfua-os-nvidia` |

**Included apps &amp; utilities:**
- **Shell &amp; Workspace:** Taskbar, Start Menu, Desktop &amp; Live Wallpapers, Personalization Studio, File Explorer (tabs, dual pane `F3`, inline archive browsing, network shares), File Dialog, Copy Progress, Instant Search (`Win+S`), Alt+Tab, Action Center, Clipboard History (`Win+V`), Run Box, OSD, Lockscreen, Login Greeter, and fullscreen-proof `Ctrl+Alt+Del`.
- **Everyday Apps:** **NFUA Remote** (LAN desktop/game streaming + iOS/Android QR WebRTC PWA), App Installer, Welcome, PDF Viewer (`nfua-pdf`), Voice Recorder (`nfua-recorder`), Paint, Photo Viewer, Notepad, Calculator, Clock, Sticky Notes, Terminal, Snip (`Print`), Studio, NFUA Card Games, and Classic Minesweeper.
- **Gaming &amp; Performance:** Game Mode (`Win+G`), Game Library, Presets Wheel, `Alt+Shift+Z` Overlay, NFUA-IDX v3.0 Benchmark, and Keybinder.
- **System &amp; Admin:** Task Manager, Resource Monitor, Settings, Device Manager, Disk Management, Services, Event Viewer, Task Scheduler, Registry Editor (with undo history), Computer Management, System Info, Firewall, Folder Sharing, User Accounts, System Properties, Power (`nfua-power`), Sound, Network, Startup, Security, System Restore, Backup, Cleanup, Health Check, and Polkit Agent.

---

## System Requirements

| | Minimum | Recommended |
| :--- | :--- | :--- |
| **CPU** | 64-bit Intel or AMD (x86_64) | Modern 6+ core Intel Core or AMD Ryzen |
| **RAM** | 4 GB *(idles at 0.4 GB in-use / ~0.6 GB `free -m`, 0.8 GB w/ 16 apps)* | 16 GB+ |
| **Storage** | 25 GB free disk space | 64 GB+ NVMe / SATA SSD |
| **GPU** | OpenGL 3.3 / Vulkan-capable GPU | NVIDIA GTX 16 / RTX 20–50 (NVIDIA ISO) or AMD Radeon / Intel Arc (Standard ISO) |
| **Firmware** | UEFI or Legacy BIOS | **UEFI + Secure Boot ON** *(supported out of the box on both editions — required for Fortnite EAC Linux v2)* |

---

## Download, Verify &amp; Flash USB

### 1. Download &amp; Verify GPG + SHA-256

Download `SHA256SUMS`, `SHA256SUMS.asc`, and `NFUA-RELEASE-KEY.asc` from [`release/`](release/), the [GitHub Release `v26.04-beta9.0`](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta9.0), or `https://dl.nfuaos.org/beta9.0/`:

```bash
curl -LO https://dl.nfuaos.org/beta9.0/NFUA-RELEASE-KEY.asc
curl -LO https://dl.nfuaos.org/beta9.0/SHA256SUMS
curl -LO https://dl.nfuaos.org/beta9.0/SHA256SUMS.asc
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
  sudo dd if=nfua-os-nvidia-26.04-beta9.0-amd64.iso of=/dev/sdX bs=4M status=progress oflag=sync
  ```

Updates are always **manual** — NFUA OS never silently reboots or forces background upgrades while you play.

---

## Contributing, Security &amp; Licensing

- **Desktop Shell Source:** [`nfuaos/nfua-shell-rs`](https://github.com/nfuaos/nfua-shell-rs)
- **Bugs &amp; Hardware Reports:** [Open an issue](https://github.com/nfuaos/nfua-os/issues/new/choose)
- **Community &amp; Support:** [Join the NFUA OS Discord](https://nfuaos.org/discord)
- **Security Vulnerabilities:** Please **do not** open a public issue — see [`SECURITY.md`](SECURITY.md) for private disclosure via [GitHub Security Advisories](https://github.com/nfuaos/nfua-os/security/advisories/new)
- **Licensing:** All original NFUA OS code is dedicated to the public domain under **The Unlicense** ([`LICENSE`](LICENSE)); original artwork is **CC0 1.0**; `linux-gamecapture` is **GPL-2.0-or-later**; matching third-party GPL/LGPL source offers are archived in [`release/GPL-SOURCE-OFFER.txt`](release/GPL-SOURCE-OFFER.txt).

---

<sub><strong>Disclaimer:</strong> NFUA OS is an independent open-source project built on Ubuntu 26.04 LTS and is not affiliated with, endorsed by, or sponsored by Canonical Ltd., Valve Corporation, Epic Games, Inc., NVIDIA Corporation, or Mozilla Corporation. Ubuntu, Steam, Proton, Epic Games, Fortnite, NVIDIA, GeForce, Firefox, and all other product names and trademarks are the property of their respective owners.</sub>
