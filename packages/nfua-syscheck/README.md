# System Check (`nfua-syscheck`)

On-demand NFUA OS health diagnostics, hardware latency audit, and opt-in background watchdog (`M-55`).

## Diagnostic Tabs
1. **Processes, GPU & Gaming**: invisible/stuck GPU processes (`0` mapped windows, not in tray, idle > 30 min), orphaned Wine/Proton leftovers (never touched while a visible game shares their `WINEPREFIX`), laptop high-wakeup drain spotter (`Close Cleanly` `SIGTERM` only / `Ignore App`), plus read-only USB/PCIe Gaming Hardware Path & Latency Audit (`$NFUA_SYSROOT` overrideable).
2. **Graphics, Display & Video**: GPU driver/`llvmpipe` fallback, VA-API/NVDEC/AV1 decode readiness, hybrid dual-GPU check, Vulkan/32-bit/udev/compositor/scale sanity, 2-tier GPU VRAM Health & Memory Test, and Live Display Link, DSC & Cable Health telemetry (`--display-link-json`).
3. **Audio & Network**: PipeWire/WirePlumber/`Dummy Output`/Bluetooth HFP checks + user-confirmed Restart Audio Stack, Link -> Router -> DNS -> Internet troubleshooter, stuck VPN DNS check, and user-confirmed Flush DNS.
4. **Storage, Memory & Packages**: `/` & `/boot/efi` space, SSD TRIM, SMART/NVMe wear, read-only NTFS (dual-boot Fast Startup) notice, `dpkg --audit`/`apt-get check` + safe Terminal repair instructions, and 3-tier RAM diagnostics (EDAC/MCE/OOM/channel/XMP check, live mmap Quick RAM Test, and memtest86+ boot instructions).
5. **Shell Integrity & Support Export**: `nfua-shell --doctor`, failed systemd units, crash logs, user-confirmed service restart, opt-in 2-3h background watchdog timer (disabled by default; skips fullscreen games), and privacy-scrubbed Support Report export.

## Fast CLI Hooks
- `nfua-syscheck --preflight --json`: fast (`<= 0.25 s`) live blocker check used by Game Mode (`Win+G`).
- `nfua-syscheck --display-link-json`: live display link / DSC / cable error JSON for Settings.
- `nfua-syscheck --watchdog [--dry-run]`: periodic background check.

## Safety
All mutating actions (Clean Close, Restart Audio, Flush DNS, Repair Packages, Boot Memtest, Watchdog Timer toggle) are strictly refused inside AI agent sessions via `nfua_common.automation`.
