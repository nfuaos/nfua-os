<div align="center">

<a href="https://nfuaos.org">
  <img src="docs/assets/hero-banner.png" alt="NFUA OS — Fast, Familiar X11 Gaming Linux Desktop" width="100%">
</a>

### A fast, familiar X11 gaming desktop built from scratch in Rust. Low input latency, real uncomposited fullscreen, 0.4 GB in-use idle RAM (~0.6 GB `free -m`), and 1-click updates.

**[Website &amp; Downloads](https://nfuaos.org)** · **[Desktop Source](https://github.com/nfuaos/nfua-shell-rs)** · **[All 87 Apps](https://nfuaos.org/inside)** · **[Beta 8.1 Patch Notes](https://nfuaos.org/patches#beta-8.1)** · **[Community Themes](https://nfuaos.org/themes)** · **[Bench Leaderboard](https://nfuaos.org/leaderboard)** · **[Discord](https://nfuaos.org/discord)** · **[Support](https://nfuaos.org/support)**

[![Release](https://img.shields.io/badge/release-26.04%20Beta%208.1-1f6feb?style=flat-square)](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta8.1)
[![Patch Notes](https://img.shields.io/badge/patch%20notes-Beta%208.1-0ea5e9?style=flat-square)](https://nfuaos.org/patches#beta-8.1)
[![Downloads](https://img.shields.io/github/downloads/nfuaos/nfua-os/total?label=downloads&style=flat-square&color=2ea043)](https://github.com/nfuaos/nfua-os/releases)
[![Last Commit](https://img.shields.io/github/last-commit/nfuaos/nfua-os?style=flat-square&color=0ea5e9)](https://github.com/nfuaos/nfua-os/commits/main)
[![Velocity](https://img.shields.io/badge/velocity-1%2C232%20commits%20%2F%209%20days-38bdf8?style=flat-square)](#engineering-velocity)
[![Codebase](https://img.shields.io/badge/codebase-1.72M%20LOC%20%C2%B7%2087%20crates-f97316?style=flat-square)](#engineering-velocity)
[![Tests](https://img.shields.io/badge/tests-5%2C140%20automated-10b981?style=flat-square)](#engineering-velocity)
[![License](https://img.shields.io/badge/license-Unlicense%20%2F%20GPL--2.0-2ea043?style=flat-square)](LICENSE)
[![Discord](https://img.shields.io/badge/community-Discord-5865F2?style=flat-square)](https://nfuaos.org/discord)

<br>

<a href="https://youtu.be/ZPqpgnPlBuI">
  <img src="docs/assets/launch-video.webp" alt="Watch the NFUA OS launch video on YouTube" width="92%">
</a>

</div>

> [!IMPORTANT]
> **NFUA OS 26.04 Beta 8.1** (`v26.04-beta8.1`) is live with **371 MB smaller signed Standard &amp; NVIDIA ISOs** and a **1-click GPG-signed OTA update** on `dl.nfuaos.org/apt-rust` ([read the Beta 8.1 Patch Notes](https://nfuaos.org/patches#beta-8.1)):
> - **Slimmer Dual-Kernel ISOs (−371 MB):** Standard dropped from `2.06 GB` to **`1.69 GB`** (`1.57 GiB`) and NVIDIA dropped from `2.41 GB` to **`2.04 GB`** (`1.90 GiB`) — both still ship the custom `7.3.8-nfua2` kernel plus automatic Secure Boot fallback to Canonical-signed `7.0.0-48-generic`. Pruned datacenter/ARM firmware, unused kernel headers, and legacy Qt6/GTK3/LightDM/UFW packages while keeping desktop/laptop GPU, Wi-Fi, Bluetooth, and audio firmware intact, with `zstd -19` live initrds.
> - **Native Display Manager (`nfua-dm`) &amp; Direct `nftables` Firewall:** Replaced LightDM and Python `ufw` with our native display manager (`nfua-dm`) and direct kernel `nftables` firewall service — zero LightDM, zero UFW, zero Qt6, zero `xdg-desktop-portal-gtk` in the image.
> - **Built-In XDG Portal &amp; Event-Driven Input Guard:** Added built-in XDG `Settings` and `OpenURI` portal support in `nfua-filedialog`, plus a single event-driven XInput2/XKB `nfua-input-guard` replacing 4 legacy shell watchers.
> - **NFUA HUD v3 — New Minimalist Floating Style:** Added a transparent 0%-background outlined HUD preset with color-coded `GPU` / `CPU` / `VRAM` / `RAM` / `API` / `AVG` / `1%` / `0.1%` rows, right-aligned columns, and superscript units (`MHz`, `W`, `GiB`, `FPS`, `ms`).
> - **Everyday Desktop Polish &amp; Installer Hardening:** Full continuous all-page PDF scrolling, instant permanent delete on SMB/CIFS/GVFS network shares, draggable Task Manager sidebar splitter, direct APT package links from System Properties, and private `0700` mount parents, whole-disk mount &amp; UEFI boot-path checks, `openat2` cleanup protection, and Btrfs nested subvolume recovery.
> - **1-click upgrade on any existing install:** Open **Settings → Updates** or run `sudo apt update && sudo apt full-upgrade`.
>
> Found a bug or hardware quirk? [Open an issue](https://github.com/nfuaos/nfua-os/issues/new/choose) or stop by [Discord](https://nfuaos.org/discord).

<p align="center">
  <img src="docs/assets/beta81-hud-minimalist.webp" alt="NFUA HUD v3 Settings showing the new transparent Minimalist floating style with color-coded GPU, CPU, VRAM, RAM, API, AVG, 1%, and 0.1% rows" width="88%">
  <br>
  <sub><strong>NFUA HUD v3 — New Minimalist Floating Style (`nfua-hud-settings`)</strong> — Transparent 0%-background outlined telemetry with color-coded <code>GPU</code> / <code>CPU</code> / <code>VRAM</code> / <code>RAM</code> / <code>API</code> / <code>AVG</code> / <code>1%</code> / <code>0.1%</code> rows, right-aligned columns, and superscript units.</sub>
</p>

<a id="engineering-velocity"></a>

## Engineering Velocity — 1,232 Commits &amp; 1.72M LOC in 9 Days

Public releases are mirrored as clean squashed snapshots, so GitHub's Pulse tab only counts one commit per Beta. Here is the live telemetry straight from the development workspace:

<p align="center">
  <img src="docs/assets/dev-velocity.svg" alt="NFUA OS Engineering Velocity: 1,232 commits in 9 days, 1.72M lines of code, 5,140 automated tests, 19 public releases" width="100%">
</p>

---

## Real-Hardware Benchmarks (Up to 10× Faster, 2.5×–44× Less RAM)

The window manager, desktop shell, OS installer, and 87 built-in apps are native binaries rendered directly into MIT-SHM buffers over `x11rb` (`0.00` idle wakeups/s) and compiled into a single stripped **~45 MB** multi-call executable — no GNOME, KDE, Xfce, Qt, GTK, or Electron.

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
      <img src="docs/assets/shot-desktop-full.webp" alt="Full NFUA OS dark-mode X11 desktop running Steam and built-in tools" width="100%">
      <br>
      <sub><strong>Full NFUA OS Desktop</strong> — Uncomposited X11 running Steam + Dota 2 alongside File Explorer, Task Manager, Device Manager, Start Menu, and Registry Editor.</sub>
    </td>
  </tr>
</table>

---

## Why NFUA OS?

- **Real uncomposited fullscreen:** X11 ships with the compositor **off by default** (`F12` toggles anytime) so games page-flip straight to the GPU with minimal input latency, proper borderless stacking, and Direct Scanout support.
- **~30-second built-in installer:** A 1.37 MB native installer launches in ~50 ms and handles Btrfs (with atomic rollback), Ext4, LUKS2 + Argon2id, UEFI + Secure Boot + Legacy BIOS, and live HiDPI scaling — no Calamares or Qt6.
- **4K 160 Hz Live Wallpapers (`0%` CPU in games):** Procedural Northern Lights, Midnight Rain, Sakura Night, Twilight Comets, Morphing Polyhedra, and `.mp4` loops with 8 color palettes, 360° hue shift, and automatic pause while gaming.
- **Classic or Modern look + Community Themes:** Pick a sharp classic desktop or a rounded Titanium Neon look, browse [nfuaos.org/themes](https://nfuaos.org/themes), enable optional 160 Hz window physics, and get flat 1:1 raw mouse input out of the box.
- **111 languages everywhere:** All 67 built-in GUI apps ship with live locale switching across 111 languages.
- **Built for real laptops too:** Audited on an LG Gram 14 and a 4 GB HP Pavilion 15 — battery charge-limit persistence across 5 hardware backends, RTD3 dGPU idle, vendor fan profiles, Intel/AMD RAPL power unlock, fractional HiDPI, and working Fn keys.
- **Gaming &amp; streaming ready:** Game Mode (`Win+G`) pauses chosen background apps, a raw XInput2 `Ctrl+Alt+Del` screen rescues frozen fullscreen games in one click, and pre-installed `linux-gamecapture` gives OBS zero-copy Vulkan capture inside Steam Proton containers.
- **Hardened defaults, zero nagging:** Firewall enabled out of the box, hardened SSH, LLMNR off, zero telemetry, zero forced reboots, and manual 1-click updates with explicit confirmations and Btrfs restore points.

---

## Two Signed ISO Editions (Beta 8.1 + 1-Click Signed OTA)

Both ISOs are hosted on **`dl.nfuaos.org/beta8.1`** and **[nfuaos.org](https://nfuaos.org/#download)** with matching GPG signatures &amp; checksums on **[GitHub Releases (`v26.04-beta8.1`)](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta8.1)**. Existing installs upgrade in 1 click via **Settings → Updates** or `sudo apt update && sudo apt full-upgrade` (`dl.nfuaos.org/apt-rust`):

| Edition | Filename &amp; Download | Size | SHA-256 | Best For |
| :--- | :--- | :---: | :--- | :--- |
| **NVIDIA Edition** | `nfua-os-nvidia-26.04-beta8.1-amd64.iso`<br>[Direct Download (R2 CDN)](https://dl.nfuaos.org/beta8.1/nfua-os-nvidia-26.04-beta8.1-amd64.iso) · [SHA256 &amp; GPG](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta8.1) | `2.04 GB (1.90 GiB)` | `b1e38ede42c9150558f053c4cacdea2775f26e01d6278546b51f8d7d45a58ed7` | NVIDIA GTX 16 / RTX 20–50 — `7.3.8-nfua2` kernel + prebuilt MOK-signed `nvidia-595-open` modules + Canonical-signed `7.0.0-48-generic` Secure Boot auto-fallback, `nfua-dm`, `nftables`, `nfua-sched`, and `NFUA HUD v3` |
| **AMD &amp; Intel Edition** | `nfua-os-26.04-beta8.1-amd64.iso`<br>[Direct Download (R2 CDN)](https://dl.nfuaos.org/beta8.1/nfua-os-26.04-beta8.1-amd64.iso) · [SHA256 &amp; GPG](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta8.1) | `1.69 GB (1.57 GiB)` | `9c276a98c158ee0cc1721e922ea8e03242d4b49d1636e95d03eaed817c73c50b` | AMD Radeon, Intel Iris Xe / Arc, GTX 10 &amp; older GPUs, laptops, and VMs — `7.3.8-nfua2` + Secure Boot auto-fallback, open-source Mesa / Vulkan, `nfua-dm`, `nftables`, `nfua-sched`, and `NFUA HUD v3` |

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

| | **NFUA OS (Beta 8.1)** | **CachyOS** | **Bazzite** | **Linux Mint** |
| :--- | :--- | :--- | :--- | :--- |
| **Base** | Ubuntu 26.04 LTS | Arch (rolling) | Fedora Atomic (immutable) | Ubuntu LTS |
| **Display Stack** | Custom native stack on uncomposited **X11** (no Xfce/KDE/GNOME) | KDE / GNOME / Wayland | KDE / GNOME / Wayland | Cinnamon / Xfce / MATE |
| **Idle RAM (4 GB Laptop)** | **`0.4 GB` in-use** (`~0.6 GB` `free -m`, `0.8 GB` w/ 16 apps) | ~1.2–1.6 GB | ~1.5–2.0 GB | ~0.9–1.2 GB |
| **Desktop &amp; Apps** | ~30s native installer, 87 built-in apps (incl. NFUA Remote LAN + Phone QR streaming), 111 languages, 4K 160 Hz live wallpapers, Classic &amp; Modern UI | Upstream DE + gaming tweaks | Steam Deck / console-first | Classic Linux desktop |
| **Gaming &amp; Anti-Cheat** | Custom `7.3.8-nfua2` kernel (Clang 21 ThinLTO + Secure Boot auto-fallback), `nfua-sched`, built-in `NFUA HUD v3`, 1-click Steam &amp; Epic/Fortnite Beta, `linux-gamecapture` | Custom kernels &amp; schedulers | Gamescope session, pre-tuned Steam | General purpose (manual setup) |
| **Built-in Benchmark** | **NFUA-IDX v3.0** (6-channel ELO + web leaderboard) | None built-in | None built-in | None built-in |
| **Best Fit** | Competitive PC gamers &amp; speed-focused desktop users | Arch tinkerers on rolling updates | Handhelds, HTPCs, immutable setups | General desktop beginners |

---

## Architecture &amp; What's Inside (87 Built-In Apps)

The entire desktop workspace is open source in [`nfuaos/nfua-shell-rs`](https://github.com/nfuaos/nfua-shell-rs) (87 Rust crates, zero Xfce, zero LightDM, zero UFW, zero Qt6/GTK3, zero Electron, zero NFUA Python files on the ISO). The legacy Beta 1.3 Python/Qt codebase remains archived on tag [`v26.04-beta1.3`](https://github.com/nfuaos/nfua-os/tree/v26.04-beta1.3).

| Component | Binary / Path | Role |
| :--- | :--- | :--- |
| **Window Manager** | `nfua-wm` (`1.9 MB`) | Native X11 window manager with uncomposited fullscreen, snapping, and optional 160 Hz window physics |
| **Display Manager** | `nfua-dm` + `nfua-greeter` | Native X11 display manager and login greeter (replaces LightDM) |
| **Session Supervisor** | `nfua-sessiond` (`1.0 MB`) | Lightweight desktop session lifecycle &amp; crash-recovery supervisor |
| **Root Privilege Daemon** | `nfua-helperd` (`2.6 MB`) | Polkit-gated root D-Bus helper including direct kernel `nftables` firewall |
| **OS Installer** | `nfua-setup` (`1.37 MB`) | Native 6-step HiDPI installer (Btrfs, Ext4, LUKS2, Secure Boot, ~30s install) |
| **Desktop &amp; 87 Apps** | `/usr/lib/nfua-os/nfua-shell-bin` + `/usr/bin/nfua-remote` | Single LTO multi-call binary powering the desktop shell and built-in apps, paired with native NFUA Remote LAN &amp; Phone QR streaming |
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

Download `SHA256SUMS`, `SHA256SUMS.asc`, and `NFUA-RELEASE-KEY.asc` from [`release/`](release/), the [GitHub Release `v26.04-beta8.1`](https://github.com/nfuaos/nfua-os/releases/tag/v26.04-beta8.1), or `https://dl.nfuaos.org/beta8.1/`:

```bash
curl -LO https://dl.nfuaos.org/beta8.1/NFUA-RELEASE-KEY.asc
curl -LO https://dl.nfuaos.org/beta8.1/SHA256SUMS
curl -LO https://dl.nfuaos.org/beta8.1/SHA256SUMS.asc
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
  sudo dd if=nfua-os-nvidia-26.04-beta8.1-amd64.iso of=/dev/sdX bs=4M status=progress oflag=sync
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
