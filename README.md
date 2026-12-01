<p align="center">
  <a href="https://nfuaos.org">
    <img src="https://nfuaos.org/assets/og-home.png" alt="NFUA OS" width="760">
  </a>
</p>

# NFUA OS — 26.04 Beta 1.1

**NFUA OS** is a fast, classic-feel Linux desktop distribution built on **Ubuntu 26.04 LTS + Xfce/X11** with a complete suite of custom native desktop tools, zero-latency gaming presets, hardware benchmarking (**NFUA-IDX v3.0**), zero telemetry, and transparent user control.

- **Website &amp; Signed ISO Downloads:** https://nfuaos.org
- **NFUA-IDX v3.0 Community Leaderboard:** https://nfuaos.org/leaderboard
- **Discord Community:** https://nfuaos.org/discord
- **Support Development:** https://nfuaos.org/support

---

## Key Highlights

- **Zero-Latency X11 Gaming:** Compositor OFF by default (`F12` toggles), **Game Mode (`Win+G`)** freezes background apps &amp; splits CPU cores cleanly, **Performance Presets Wheel**, pre-installed **MangoHud (`Alt+R`)**, and **Game Library** for Steam / Proton / local games.
- **Complete Native Classic-Feel Shell:** Taskbar, Start Menu, File Explorer, Desktop, C++/Qt6 Task Manager, Action Center, Settings, Device Manager, Disk Management, Services, Task Scheduler, Registry Editor, Event Viewer, Firewall, App Installer, and more — all under [`packages/`](packages/).
- **NFUA-IDX v3.0 (`nfua-bench`):** Offline 6-channel hardware benchmark (CPU Single, CPU Multi, Memory Bandwidth &amp; Latency, GPU 3D, Direct-I/O NVMe/SSD Storage, Desktop &amp; Media) with 7 tiers (**Potato PC → Supercomputer**), Flex Card PNG export, and 1-click opt-in upload to [nfuaos.org/leaderboard](https://nfuaos.org/leaderboard).
- **Signed Dual ISOs &amp; Official APT Channel:**
  - **NVIDIA Edition** (`nfua-os-nvidia-beta1-amd64.iso` — GTX 16 / RTX 20–50 ready out of the box with NVIDIA 595 open kernel modules + 32-bit Steam/Vulkan libs)
  - **Standard Edition** (`nfua-os-beta1-amd64.iso` — AMD Radeon, Intel Iris Xe/Arc, legacy GPUs &amp; laptops)
  - **Official APT Repo:** `https://dl.nfuaos.org/apt` (`resolute`)

---

## Repository Layout

```text
nfua-os/
├── packages/          # All 84 NFUA OS packages (shell apps, nfua-common, nfua-bench, nfua-iso, etc.)
├── release/           # Signed SHA256SUMS, GPG public key (NFUA-RELEASE-KEY.asc), README & license notices
└── .github/           # Bug report & feature request templates
```

## Verifying Official ISO Downloads

Download `SHA256SUMS`, `SHA256SUMS.asc`, and `NFUA-RELEASE-KEY.asc` from [`release/`](release/) or `https://dl.nfuaos.org/beta1/`:

```bash
gpg --import NFUA-RELEASE-KEY.asc
# Expected primary key fingerprint:
# DEF0 17D6 768B 0C7F 5D27 7037 815B 6BD8 8CD3 15D2
gpg --verify SHA256SUMS.asc SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
```

## Licensing

- All original NFUA OS packages are dedicated to the public domain under **The Unlicense** (see [`LICENSE`](LICENSE) and each package's `LICENSE` file).
- `packages/linux-gamecapture` is licensed under **GPL-2.0-only** (see its `LICENSE` file).
- Complete corresponding source archives for all third-party GPL/LGPL components shipped on the ISOs are published alongside the release (see [`release/GPL-SOURCE-OFFER.txt`](release/GPL-SOURCE-OFFER.txt)).
