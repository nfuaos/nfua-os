<div align="center">

<a href="https://nfuaos.org">
  <img src="docs/assets/hero-banner.png" alt="NFUA OS — Fast, Classic-Feel Linux Desktop" width="100%">
</a>

### A fast, classic-feel Linux desktop built on X11 for zero-latency gaming, native hardware benchmarking, and total user control.

**[Website &amp; Downloads](https://nfuaos.org)** · **[All 84 Apps](https://nfuaos.org/inside)** · **[Patch Notes](https://nfuaos.org/patches)** · **[Launch Video](https://youtu.be/ZPqpgnPlBuI)** · **[Bench Leaderboard](https://nfuaos.org/leaderboard)** · **[Discord](https://nfuaos.org/discord)** · **[Support](https://nfuaos.org/support)**

[![Release](https://img.shields.io/github/v/release/nfuaos/nfua-os?label=release&style=flat-square&color=1f6feb)](https://github.com/nfuaos/nfua-os/releases/latest)
[![Patch Notes](https://img.shields.io/badge/patch%20notes-Beta%201.3-0ea5e9?style=flat-square)](https://nfuaos.org/patches#beta-1.3)
[![License](https://img.shields.io/badge/license-Unlicense%20%2F%20GPL--2.0-2ea043?style=flat-square)](LICENSE)
[![Base](https://img.shields.io/badge/base-Ubuntu%2026.04%20LTS-e95420?style=flat-square)](https://ubuntu.com)
[![Desktop](https://img.shields.io/badge/desktop-Xfce%204.20%20%2F%20X11-00a8e8?style=flat-square)](https://xfce.org)
[![Discord](https://img.shields.io/badge/community-Discord-5865F2?style=flat-square)](https://nfuaos.org/discord)

<br>

<a href="https://youtu.be/ZPqpgnPlBuI">
  <img src="docs/assets/launch-video.webp" alt="Watch the NFUA OS launch video on YouTube (13:18)" width="92%">
</a>

</div>

> [!IMPORTANT]
> **NFUA OS 26.04 Beta 1.3** (our permanently archived final Pure-Python baseline) is a public beta ([read the visual Patch Notes](https://nfuaos.org/patches#beta-1.3)). Try it from a live USB or secondary drive first, and back up important data before installing over an existing system. Found a bug or hardware quirk? [Open an issue](https://github.com/nfuaos/nfua-os/issues/new/choose) or drop by [Discord](https://nfuaos.org/discord).

---

## Desktop Showcase

<p align="center">
  <img src="docs/assets/shot-desktop-full.webp" alt="NFUA OS full desktop showing Steam, File Explorer, native C++/Qt6 Task Manager, Device Manager, Start Menu, and Registry Editor" width="100%">
  <br>
  <sub>Full dark-mode X11 desktop running Steam, File Explorer, native C++/Qt6 Task Manager, Device Manager, classic Start Menu, and Registry Editor — zero compositor blur, crisp hard-pixel rendering.</sub>
</p>

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-presets.webp" alt="NFUA OS Start button and Performance Presets Wheel" width="100%">
      <br>
      <sub><strong>Performance Presets Wheel</strong> — 1-click radial profiles (Max FPS, Max Smoothness, Normal) controlling compositor, Game Mode, frame cap, V-Sync, and GPU power limit.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-gamelibrary.webp" alt="NFUA OS unified Game Library with per-game performance settings" width="100%">
      <br>
      <sub><strong>Unified Game Library</strong> — Steam, Proton, and local games in one fast launcher with per-game Game Mode, CPU split, FPS cap, and MangoHud presets.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-appinstaller.webp" alt="NFUA OS App Installer with gaming tools, Flathub, and APT packages" width="100%">
      <br>
      <sub><strong>App Installer</strong> — Curated 1-click installs for Steam, GE-Proton, OBS Studio, Lutris, Heroic, Prism Launcher, MangoHud, Gamescope, and browsers.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-display.webp" alt="NFUA OS Display settings with 4K refresh rate, HDMI link inspection, and NVIDIA GPU power cap" width="100%">
      <br>
      <sub><strong>Display &amp; GPU Controls</strong> — High-refresh 4K modes with 15-second keep-or-revert safety, HDMI link inspection, and persistent GPU power limits.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-settings.webp" alt="NFUA OS Settings showing transparent config file paths and live toggles" width="100%">
      <br>
      <sub><strong>Transparent Settings</strong> — Every toggle shows the exact config file and key it updates. Zero hidden telemetry, zero forced accounts.</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/assets/shot-leaderboard.png" alt="NFUA-IDX v3.0 Community Leaderboard with 7 performance tiers from Potato PC to Supercomputer" width="100%">
      <br>
      <sub><strong>NFUA-IDX v3.0 Benchmark</strong> — Offline 6-channel hardware index (Potato PC → Supercomputer) with Flex Card export and opt-in <a href="https://nfuaos.org/leaderboard">community leaderboard</a>.</sub>
    </td>
  </tr>
</table>

---

## Why X11 and a Classic-Feel Shell?

- **Lowest possible input latency:** X11 with the window compositor **OFF by default** (toggleable anytime in **Settings → Visual effects** or via the **Presets Wheel**) eliminates forced compositor buffering and frame-pacing overhead in competitive shooters and MOBAs.
- **Game Mode (`Win+G`):** Freezes selected background applications (`SIGSTOP`) and isolates CPU cores cleanly between the game and system background tasks, automatically restoring everything when the game exits.
- **Familiar power-user workflow, zero relearning:** Classic bottom-left Start Menu, sharp taskbar, Alt+Tab switcher, `Win+R` Run box, `Win+V` Clipboard history, `Win+Shift+S` Snip tool, `Ctrl+Alt+Del` hardware-level rescue screen (works even over frozen fullscreen games), File Explorer, native C++/Qt6 Task Manager, Device Manager, Disk Management, Services, Event Viewer, Task Scheduler, Firewall, and Registry Editor (over Xfce/dconf/shell keys with full undo history).
- **Full control with guardrails:** No hidden telemetry, no forced updates, no forced online accounts. System-changing tools use explicit confirmations, Polkit privilege elevation, and Btrfs restore points so you stay in charge.

---

## Two Signed ISO Editions

Download official, GPG-signed ISOs from **[nfuaos.org](https://nfuaos.org)** or the **[GitHub Latest Release](https://github.com/nfuaos/nfua-os/releases/latest)**:

| Edition | Filename | Size | Best For |
| :--- | :--- | :---: | :--- |
| **NVIDIA Edition** | `nfua-os-nvidia-beta1.3-amd64.iso` | `2.19 GB` | NVIDIA GTX 16 / RTX 20–50 series — ships with `nvidia-driver-595-open`, 32-bit Vulkan/Steam libs, and GPU power-cap support out of the box |
| **Standard Edition** | `nfua-os-beta1.3-amd64.iso` | `1.86 GB` | AMD Radeon, Intel Iris Xe / Arc, legacy GPUs, laptops, and VMs — uses open-source Mesa / Vulkan drivers |

---

## Game & Software Compatibility

| Category | Status | Notes |
| :--- | :---: | :--- |
| **Native Linux &amp; Valve Games** | ✅ | Dota 2, Counter-Strike 2, Team Fortress 2, and native Vulkan titles run out of the box |
| **Steam + Proton / GE-Proton** | ✅ | Overwatch, Elden Ring, Cyberpunk 2077, Baldur's Gate 3, and thousands of Steam/Epic/GOG games |
| **Streaming &amp; Capture** | ✅ | OBS Studio + pre-installed `linux-gamecapture` for direct zero-copy Vulkan/OpenGL game capture |
| **Everyday Desktop &amp; Creative Apps** | ✅ | Firefox, Chrome, Discord, VLC/mpv, LibreOffice, GIMP, Blender, VS Code via App Installer (APT + Flathub) |
| **Kernel-Level Anti-Cheat Games** | ❌ | Valorant, League of Legends (Vanguard), Fortnite, FACEIT, and other titles whose developers explicitly block Linux |

Tested a game or GPU configuration? Share it in [Issues](https://github.com/nfuaos/nfua-os/issues/new/choose) or [Discord](https://nfuaos.org/discord).

---

## How NFUA OS Compares

Checked December 2026. If any detail below becomes outdated, [open an issue](https://github.com/nfuaos/nfua-os/issues) and we'll update it.

| | **NFUA OS** | **CachyOS** | **Bazzite** | **Linux Mint** |
| :--- | :--- | :--- | :--- | :--- |
| **Base** | Ubuntu 26.04 LTS | Arch (rolling) | Fedora Atomic (immutable) | Ubuntu LTS |
| **Display Stack** | Xfce 4.20 + **X11** (compositor off by default) | KDE / GNOME / Wayland | KDE / GNOME / Wayland | Cinnamon / Xfce / MATE |
| **Desktop Experience** | Custom classic desktop suite (84 native packages) | Upstream DE + gaming tweaks | Steam Deck / console-first | Classic Linux desktop |
| **Gaming Features** | Game Mode (`Win+G` CPU split + app freeze), Presets Wheel, Game Library, MangoHud, `linux-gamecapture` | Custom kernels, schedulers, gaming meta-package | Gamescope session, pre-tuned Steam/Proton | General purpose (manual gaming setup) |
| **Built-in Benchmark** | **NFUA-IDX v3.0** (6-channel ELO + web leaderboard) | None built-in | None built-in | None built-in |
| **Target User** | Competitive PC gamers &amp; classic-desktop power users | Arch tinkerers chasing rolling updates | Handhelds, HTPCs, immutable Fedora users | General desktop beginners |

---

## What's Inside (`packages/`)

NFUA OS ships **84 packages** (83 first-party NFUA packages plus `linux-gamecapture`), all audited in this repository:

| Layer | Packages |
| :--- | :--- |
| **Core Classic Shell** | `nfua-taskbar`, `nfua-tray`, `nfua-startmenu`, `nfua-desktop`, `nfua-explorer`, `nfua-filedialog`, `nfua-alttab`, `nfua-actioncenter`, `nfua-search`, `nfua-run`, `nfua-clipboard`, `nfua-osd`, `nfua-cad`, `nfua-lockscreen`, `nfua-greeter`, `nfua-edge-grab`, `nfua-window-memory`, `nfua-keys`, `nfua-scroll`, `nfua-theme`, `nfua-backgrounds`, `nfua-cursors`, `nfua-boot-splash`, `python3-nfua-common` |
| **Gaming &amp; Performance** | `nfua-gamemode`, `nfua-games`, `nfua-presets`, `nfua-overlay`, `nfua-bench`, `nfua-keybinder`, `linux-gamecapture` |
| **System Administration** | `nfua-taskmgr` (C++/Qt6), `nfua-settings`, `nfua-devmgr`, `nfua-diskmgmt`, `nfua-services`, `nfua-eventviewer`, `nfua-tasksched`, `nfua-regedit`, `nfua-compmgmt`, `nfua-msinfo`, `nfua-resmon`, `nfua-firewall`, `nfua-sharing`, `nfua-accounts`, `nfua-sysprop`, `nfua-power`, `nfua-sound`, `nfua-network`, `nfua-devices`, `nfua-programs`, `nfua-startup`, `nfua-security`, `nfua-restore`, `nfua-backup`, `nfua-cleanup`, `nfua-syscheck`, `nfua-polkit-agent` |
| **Apps &amp; Utilities** | `nfua-install`, `nfua-welcome`, `nfua-studio`, `nfua-calc`, `nfua-notepad`, `nfua-paint`, `nfua-photoviewer`, `nfua-snip`, `nfua-clock`, `nfua-sticky`, `nfua-terminal`, `nfua-fontmgr`, `nfua-dictate`, `nfua-voice`, `nfua-phonelink`, `nfua-import`, `nfua-hwsetup` |
| **Distro &amp; Build System** | `nfua-iso`, `nfua-live`, `nfua-calamares-settings`, `nfua-session`, `nfua-shell`, `nfua-release`, `nfua-keyring`, `nfua-os-desktop`, `nfua-os-nvidia` |

---

## NFUA-IDX v3.0 Hardware Benchmark (`nfua-bench`)

Every NFUA OS install includes an offline, deterministic 6-channel hardware benchmark with zero background data collection:

1. **CPU Single-Core** · **CPU Multi-Core** · **Memory Bandwidth &amp; Latency** · **GPU 3D (Vulkan/OpenGL)** · **Direct-I/O NVMe/SSD Storage** · **Desktop &amp; Media**
2. Generates a shareable **Flex Card PNG** and places your rig into one of **7 ELO tiers**:
   `Potato PC (<1,000)` → `Wooden PC (1,000+)` → `Toaster (1,500+)` → `Office PC (1,900+)` → `Gaming PC (2,300+)` → `Esports PC (2,650+)` → `Supercomputer (3,000+)`
3. **100% opt-in upload** to [nfuaos.org/leaderboard](https://nfuaos.org/leaderboard) — nothing leaves your PC unless you click upload.

---

## System Requirements

| | Minimum | Recommended |
| :--- | :--- | :--- |
| **CPU** | 64-bit Intel or AMD (x86_64) | Modern 6+ core Intel Core or AMD Ryzen |
| **RAM** | 4 GB | 16 GB+ |
| **Storage** | 25 GB free disk space | 64 GB+ NVMe / SATA SSD |
| **GPU** | OpenGL 3.3 / Vulkan-capable GPU | NVIDIA GTX 16 / RTX 20–50 (NVIDIA ISO) or AMD Radeon / Intel Arc (Standard ISO) |
| **Firmware** | UEFI or Legacy BIOS | UEFI (Secure Boot off for NVIDIA open modules if not enrolled) |

---

## Download, Verify &amp; Flash USB

### 1. Download &amp; Verify GPG + SHA-256

Download `SHA256SUMS`, `SHA256SUMS.asc`, and `NFUA-RELEASE-KEY.asc` from [`release/`](release/), the [GitHub Release](https://github.com/nfuaos/nfua-os/releases/latest), or `https://dl.nfuaos.org/beta1.3/`:

```bash
gpg --import NFUA-RELEASE-KEY.asc
# Expected offline primary key fingerprint:
# DEF0 17D6 768B 0C7F 5D27 7037 815B 6BD8 8CD3 15D2
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
```

### 2. Write to a USB Drive (4 GB+ stick)

- **Ventoy** (recommended — just drop the `.iso` file onto your Ventoy USB)
- **Rufus** or **balenaEtcher** on Windows / macOS
- **Linux CLI** (replace `/dev/sdX` with your USB device):
  ```bash
  sudo dd if=nfua-os-nvidia-beta1.3-amd64.iso of=/dev/sdX bs=4M status=progress oflag=sync
  ```

### 3. Official APT Update Channel

Installed systems receive signed package updates from:

```text
https://dl.nfuaos.org/apt   (Suite: resolute, Component: main)
```

Upgrade an existing Beta 1.1 or Beta 1.2 install anytime via **App Installer → Updates** or:

```bash
sudo apt update && sudo apt full-upgrade
```

Updates are always **manual** — NFUA OS never silently reboots or forces background upgrades while you play.

---

## Repository Layout &amp; Building From Source

```text
nfua-os/
├── docs/assets/       # Screenshots and visual media used in documentation
├── packages/          # All 84 packages (shell apps, nfua-bench, nfua-iso builder, etc.)
├── release/           # Signed SHA256SUMS, NFUA-RELEASE-KEY.asc, README & license notices
├── .github/           # Bug report, hardware report, and feature request templates
├── CREDITS.md         # Third-party software, icon, font, and upstream attributions
├── SECURITY.md        # Private vulnerability disclosure policy and security scope
└── LICENSE            # Public domain dedication (The Unlicense) & GPL-2.0 note
```

ISO and APT package build scripts live in [`packages/nfua-iso/`](packages/nfua-iso/) (see its README for host build dependencies and UEFI QEMU verification steps).

---

## Contributing, Security &amp; Credits

- **Bugs &amp; Hardware Reports:** [Open an issue](https://github.com/nfuaos/nfua-os/issues/new/choose)
- **Community &amp; Support:** [Join the NFUA OS Discord](https://nfuaos.org/discord)
- **Security Vulnerabilities:** Please **do not** open a public issue — see [`SECURITY.md`](SECURITY.md) for private disclosure via GitHub Security Advisories or `hinoobfromua@gmail.com`
- **Upstream Attributions &amp; Asset Licences:** See [`CREDITS.md`](CREDITS.md)

---

## Licensing

- All original NFUA OS source code is dedicated to the public domain under **The Unlicense** (see [`LICENSE`](LICENSE) and each package's `copyright` file).
- Original NFUA OS artwork (logo, wallpapers, avatars, UI icons) is dedicated under **CC0 1.0 Universal**.
- `packages/linux-gamecapture` is licensed under **GPL-2.0-or-later** (see [`packages/linux-gamecapture/COPYING`](packages/linux-gamecapture/COPYING)).
- Complete corresponding source archives for third-party GPL/LGPL components shipped on the ISOs are published alongside each release (see [`release/GPL-SOURCE-OFFER.txt`](release/GPL-SOURCE-OFFER.txt)).

---

<sub><strong>Disclaimer:</strong> NFUA OS is an independent open-source project built on Ubuntu 26.04 LTS and is not affiliated with, endorsed by, or sponsored by Canonical Ltd., Microsoft Corporation, Valve Corporation, NVIDIA Corporation, or Mozilla Corporation. Ubuntu, Windows, Steam, Proton, NVIDIA, GeForce, Firefox, and all other product names and trademarks are the property of their respective owners.</sub>
