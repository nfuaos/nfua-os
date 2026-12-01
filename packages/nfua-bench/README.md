# NFUA Performance Index (`nfua-bench`)

Fast, deterministic, offline hardware benchmark, Elo ladder & privacy-safe Flex Card exporter (`NFUA-IDX v3.0`, `Season 2026`).

## Features
- **6 Calibrated Real Benchmarks (`NFUA-IDX v3.0`, Log-Bell Elo where 2,100 = 50th pct, 3,000 = 2026 OC Flagship, +400 ELO = 2× speed):**
  1. **CPU Single-Core** — Deterministic integer/FP/bitmix compute throughput (`MOps/s`).
  2. **CPU Multi-Core** — Post-warmup barrier-synchronized all-core scaling + first/second-half thermal throttling check.
  3. **Memory (RAM)** — Multi-thread (up to 16T) synchronized streaming triad bandwidth (`GB/s`) + Sattolo pointer-chase DRAM latency (`ns`, 256 MB full / 32 MB quick).
  4. **GPU** — Heavy 3D raymarch + multi-octave fractal + Phong offscreen OpenGL shader render via Qt `QOffscreenSurface`, capping software/llvmpipe fallback cleanly (`<= 900 ELO`).
  5. **Primary Storage** — Safe temporary file in cache/chosen mount (`O_DIRECT` with graceful `fsync` fallback, always unlinked on exit/signal): QD8 striped sequential R/W + QD1 & QD32 4K random IOPS.
  6. **Desktop & Media** — Time-bounded 1080p UI & video-frame raster pacing (`fps_1080p_eq`) + wake-free VA-API/NVDEC decode probe.
- **7 Hardware Tiers (`Tiers & Guide`):** `Potato PC`, `Wooden PC`, `Toaster`, `Office PC`, `Gaming PC`, `Esports PC`, `Supercomputer`, plus offline World Percentile (`Top X% in the world`), auto Hardware Flex/Roast badges, and Limiting Factor advice.
- **Before / After History:** Local history in `~/.local/share/nfua/bench/history.json` with Elo + linear `%` speed delta comparisons (`+65 ELO (+11.9%)`).
- **Privacy-Safe `1200x675` PNG Flex Card & Optional 1-Click Opt-In Leaderboard Upload:** `Copy Flex Card`, `Save PNG…`, `Export Sanitized JSON…`, and opt-in `Submit to Leaderboard` strictly strip username, hostname, home path, IPs, mount paths, and serial numbers.

## Command Line
```
nfua-bench                                    open GUI
nfua-bench --run --json [--quick] [--mount P] run benchmarks headlessly
nfua-bench --compare [--json]                 compare latest two runs
nfua-bench --export-card OUT.png [--run-id]   export 1200x675 PNG Flex Card
nfua-bench --export-json OUT.json [--run-id]  export sanitized leaderboard JSON
nfua-bench --status | --get | --set | --keys  settings/status hooks
nfua-bench --quit | --version | --help
```

## Tests
Run `tests/all.sh` inside the NFUA harness:
```
prlimit --core=1:1 bash tests/all.sh
```
