# Hardware setup

NFUA OS project `nfua-hwsetup` (harness id `hwsetup`), started 2026-11-26 (Part 2 Wave B). It holds the
system-level defaults that depend on the machine's hardware: they are installed only where the hardware
matches, so on a machine without it the installer changes nothing and says why. Not an app: no window, no
launcher, nothing resident; one installer with five parts for an installed machine (`--system`), a user part
(`--user`) and, since Wave C, the distro defaults the ISO installer writes into its target (`--distro`).

## Commands

| Command | What | Root |
|---|---|---|
| `python3 install.py --plan [--json]` | what this computer has (graphics, laptop evidence, `ip -br link`) and what each part would do | none, changes nothing |
| `python3 install.py --system` | detect, plan, install the root parts that match; a failed step stops it (exit 1) with the record saying what was written; a command still due (update-grub after a written file) is kept `pending` and run by the next `--system` | run **AS USER in a terminal**: one `sudo` call per step, record in `~/.local/share/nfua-hwsetup/system-record.json`. Started without a terminal (and without `$SUDO_ASKPASS`, and sudo would ask) it refuses before any step: "sudo cannot ask for your password here (no terminal)" (X1; no graphical program of the shell runs it: Network Settings uses the polkit-guarded helper) |
| `python3 install.py --system --skip ID[,ID]` / `--skip none` | opt out of parts (`xconf`, `bridge`, `route`, `regdomain`, `distributor`) whatever the hardware says; kept in the record (`skip`), honoured by every later `--system`; `none` ends it. With nothing else to do it needs no root (the record is in the home) | AS USER |
| `python3 install.py --system --dry-run` | every step it would take | none |
| `python3 install.py --system --undo [--dry-run]` | puts back what it changed: backups restored from `/var/backups/nfua-hwsetup/<time>/`, its own files removed, the ARP values and the port's power setting set back; a file changed since the install is left alone and reported. Every step's result counts: what failed (a restore, a remove, a value, a reload / update-grub) stays in the record and the exit is 1 (run it again); the record is deleted only after a full undo. Whether a backup is there is asked as root (`sudo test -e`: the backup folder is root's, mode 700) | AS USER |
| `python3 install.py --system --status` | per file: installed / older than this version / changed since / not installed (JSON) | none |
| `python3 install.py --user [--dry-run \| --undo \| --status]` | the user part (home folder only) | none |
| `python3 install.py --user --refresh` | run by the sign-in autostart: rewrites the render node when it moved | none |
| `python3 install.py --user --auto [--dry-run]` | run by the packaged session autostart: applies or refreshes user defaults on matching hardware unless `--user --undo` opted out | none |
| `python3 install.py --user --browser APP-ID=NAME-flags.conf [--dry-run]` | the user part + that sandboxed browser's own flags file `~/.var/app/APP-ID/config/NAME-flags.conf` (App Installer runs it after it installed a Chromium-based browser); nothing on a computer that gets neither half | none |
| `python3 install.py --distro --target ROOT [--ram-bytes N] [--locale L] [--timezone TZ] [--dry-run [--json]]` | the distro defaults into an installed system's root (below) | the ISO installer, **as root** |
| `python3 install.py --distro --target ROOT --undo [--dry-run]` | removes / restores what `--distro` wrote there | as root |
| `python3 install.py --boot [--root DIR] [--dry-run [--json] \| --undo [--dry-run]]` | boot-time hardware & laptop quirks (`xconf`, `bridge`, `dgpu-pm`, `nvidia-sleep`, `route`, `skel-vaapi`), invoked by `nfua-gpu-firstboot` | **as root** (or `--root DIR` in tests) |
| `python3 install.py --system --destdir DIR` | the package `nfua-hwsetup` (NFUA OS image, contract K1; below): writes only under DIR | none; also as root of the image build's user namespace |

Under euid 0 only `--distro`, `--boot` (and `--version`) run; everything else refuses (the `--system` record belongs
in the user's home). An automation session may only use `--plan`, `--dry-run`, `--status` and `--system --skip`
(the record alone); a test harness or a HOME that is not the account's own never changes the real system.

## The installer contract (`--distro`, for the ISO build)
`python3 install.py --distro --target ROOT [--ram-bytes N] [--locale L] [--timezone TZ] [--dry-run]`
writes the distro defaults into ROOT, the installed system's root as the installer mounted it.
- The ISO calls it as `python3 -I -B /usr/lib/nfua/nfua-hwsetup/install.py --distro --target ROOT …` as root,
  cwd elsewhere, with the library installed as `/usr/lib/python3/dist-packages/nfua_common` (0.2.37 or later):
  install.py puts its own folder on the path itself and uses `$NFUA_COMMON` / sibling `nfua-common` only
  when that folder exists; a test harness is recognised by its own variables only (HOME may be unset).
  Tested exactly that way on a copy (`test_distro.py`).
- Runs as root inside the installer (the one mode allowed under euid 0). Exit 0 = done (or nothing to do),
  1 = a write failed (stopped), 2 = refused / usage.
- **Refuses** ROOT = `/`, the running system's root (same device + inode), and any folder on the running
  root's file system (an installer target is a separately mounted file system), a relative path, a missing
  folder, a folder without `etc/`. Refused even as a dry run. An automation session may only dry-run it.
- Values not given are read from ROOT: `etc/default/locale` (or `etc/locale.conf`), `etc/timezone` or the
  `etc/localtime` link (read as text, not followed); the RAM from `/proc/meminfo` (MemTotal) of the running
  installer, which runs on the computer being installed. `--locale` counts as the language (LANG).
- `--dry-run --json` prints the plan: `{"target", "refused", "values": {ram_bytes, ram_from, locale,
  locale_from, timezone, timezone_from, country, country_from}, "parts": [{"id", "title", "install", "why",
  "notes", "files": [{"path", "mode", "text"}], "links": [{"path", "target"}]}]}`; a refusal is
  `{"target", "refused": "<why>"}` with exit 2.
- Record: `ROOT/var/lib/nfua-hwsetup/distro-record.json` (file checksums, backups, the values); a file found
  at one of its names is copied to `ROOT/var/backups/nfua-hwsetup/<time>/` first. A second run rewrites
  nothing that is current. `--undo` removes / restores what is still as written, leaves a file changed since.
- **HARD RULE (own tuning stays):** every part first looks for the target's own setting and leaves it alone
  (a key set in another `etc/sysctl.d` file or `etc/sysctl.conf`, an own `zram-generator.conf` or
  `zram-generator.conf.d`, `MaxUse=` in `coredump.conf` / `coredump.conf.d`, a condition or a device wait
  already in a unit or drop-in, a `cfg80211 ieee80211_regdom` option in another modprobe.d file). So a
  clone of this PC (90-desktop-tuning, 94-memory-headroom, its own zram config, the H-41 wait) keeps all of it.
- Not here: the kernel command line (mitigations), the initramfs (MODULES=dep) and packages: the ISO build.

The parts `--distro` writes:
| Part | File(s) in ROOT | When |
|---|---|---|
| memory | `/etc/sysctl.d/60-nfua-memory.conf`: `vm.min_free_kbytes` = 1 % of RAM in KiB, at least 65536 (64 MiB), at most 1048576 (1 GiB) (4 GiB -> 65536, 16 GiB -> 167772, 64 GiB -> 671089); `vm.swappiness = 100` when zram is configured. The header explains the formula with this computer's numbers | always (a key the target sets itself is left out) |
| zram | `/etc/systemd/zram-generator.conf`: `[zram0]` `zram-size = ram`, `compression-algorithm = zstd` when the target's kernel has it (`CONFIG_ZRAM_BACKEND_ZSTD=y`, older kernels `CONFIG_CRYPTO_ZSTD`) | the target has systemd's zram generator and no zram config of its own |
| coredump | `/etc/systemd/coredump.conf.d/60-nfua-coredump.conf`: `MaxUse=150M` | no own MaxUse |
| nvidia | `/etc/systemd/system/<unit>.d/60-nfua-needs-driver.conf`: `ConditionPathExists=/proc/driver/nvidia/gpus` for nvidia-persistenced, -powerd, -hibernate, -suspend, -resume, -suspend-then-hibernate (and a `gpu-power-limit.service` if the target carries one); `nvidia-persistenced.service.d/61-nfua-wait-for-devices.conf`: waits up to 10 s for `/dev/nvidiactl` + `/dev/nvidiaN` (H-41) | only units the target has (the NVIDIA variant) |
| gpu-firstboot | the unit runs the package's `/usr/libexec/nfua/nfua-gpu-firstboot` when the target has it (NFUA OS: nothing goes to `/usr/local`), else a copy written to `/usr/local/libexec/nfua-hwsetup/nfua-gpu-firstboot`; + `/etc/systemd/system/nfua-gpu-firstboot.service` (Type=oneshot, `Before=display-manager.service`, `WantedBy=display-manager.service`, `ExecStart=-…`, `TimeoutStartSec=90`, `ConditionPathExists=/usr/bin/gpu-manager`) + its wants link | the target has `/usr/bin/gpu-manager` |
| regdomain | `/etc/modprobe.d/nfua-regdom.conf`: `options cfg80211 ieee80211_regdom=XX` | a country was found |
| distributor | `/etc/default/grub.d/60-nfua-distributor.cfg`: `GRUB_DISTRIBUTOR="NFUA OS"` + `/etc/grub.d/06_nfua_menu_colors` (part 5 below); no update-grub: the ISO's boot loader step (grub-mkconfig) runs after this step | the target has GRUB (`etc/default/grub`, `update-grub` or `grub-mkconfig`) and no grub.d file read after ours sets the name |

The first-boot script keeps a fingerprint of the display-class PCI devices (address + vendor:device:driver from
sysfs, nothing woken) in `/var/lib/nfua-hwsetup/gpu-fingerprint` and runs `gpu-manager` (at most 60 s) only
at the first start and when the fingerprint changed; every problem is logged to the journal and it always
exits 0, so the display manager never waits more than 90 s and never fails because of it. When gpu-manager
fails or takes too long (124) the fingerprint is not written (an older one stays), so the next start tries
again. On change or first check, it also reconciles `/etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf`:
if a hybrid discrete GPU (`boot_vga != 1`) is bound to `nvidia` and that file carries the `nfua-hwsetup, hybrid GPU sleep`
marker, it moves it to `/var/backups/nfua-hwsetup/xconf-before-nvidia.conf`; if switching back to Mesa
(`nouveau`/`amdgpu`/`radeon`) with no connected/active outputs on it and the backup exists, it restores it.
The distribution's own `gpu-manager.service` (the image enables it; it runs at every start and compares the
cards with its last start itself) is never doubled: the script runs gpu-manager only when that unit is
missing, masked or not enabled (no `*.wants/gpu-manager.service` link in `etc/systemd/system` or
`usr/lib/systemd/system`), or when one of its own conditions (unit file + `gpu-manager.service.d` drop-ins:
`ConditionPathExists=`, `ConditionKernelCommandLine=`, read as systemd reads them: an empty `Condition…=`
resets every condition before it, `|` makes a condition triggering (at least one of those must hold), `!`
negates, spaces around `=` allowed) keeps it from running at this start. A kernel command line word that
switches it off (`!nogpumanager`) is the user's choice and wins over every other condition: then nothing
runs. Otherwise the
one-shot only keeps the fingerprint. On this PC that unit is enabled, without conditions (read-only check).

### The Wi-Fi country
Derived (`nfua_hwsetup/helper.py` `derive()`), in this order: the **regional** locale categories
(`LC_ALL`, `LC_ADDRESS`, `LC_TELEPHONE`, `LC_MEASUREMENT`, `LC_PAPER`, `LC_MONETARY`, `LC_NAME`, `LC_TIME`,
`LC_NUMERIC`: uk_UA -> UA), then the **time zone** (`zone.tab`, else the first country of `zone1970.tab`; old
names followed through `tzdata.zi` links, Europe/Kiev -> Europe/Kyiv), then the **language** (`LANG`), else
none (the world rules "00" stay and no file is written). The language counts after the time zone because
en_US is the installer's default language almost everywhere: LANG=en_US + Europe/Kyiv gives UA, not US.
A country must be one the wireless regulatory database (`regulatory.db`) knows, else the zone tables'
`iso3166.tab` (when the database is missing). Why a module option: cfg80211 reads it whenever it loads, it
works with every driver that follows the kernel's rules, needs no daemon or package and survives a change of
network manager (adapters that manage their own rules keep their firmware's country either way).

## The package nfua-hwsetup (NFUA OS M3 wave 1, 2026-11-27)
`python3 install.py --system --destdir DIR` (contract K1; `--system` with `--destdir` is the package stage, before
every other rule of install.py, so it also runs as root of the image build's user namespace; DIR `/` and any other
word are refused) writes only under DIR:
- `/usr/lib/nfua/nfua-hwsetup/`: this folder as the image's copy staging carried it (install.py, `nfua_hwsetup/`,
  `system/`; no tests, docs, LICENSE, `packaging/`): the installer's defaults step runs its `--distro`.
- `/usr/libexec/nfua/nfua-hwsetup-helper` (644, a copy of `nfua_hwsetup/helper.py`: the bus runs it as `python3 -I -B`, so no executable bit without a `#!` line),
  `/usr/share/dbus-1/system-services/io.github.nfuaos.HwSetup1.service` (`Exec=/usr/bin/python3 -I -B
  /usr/libexec/nfua/nfua-hwsetup-helper`, `User=root`), the bus policy in `/usr/share/dbus-1/system.d/` (plan Q13;
  the user installer keeps `/etc/dbus-1/system.d` on a development PC) and the polkit action
  `/usr/share/polkit-1/actions/io.github.nfuaos.hwsetup.policy`: the Wi-Fi country helper is bus-activated on
  every NFUA OS system (it does nothing until Network Settings calls it; the password every time).
- `/usr/libexec/nfua/nfua-gpu-firstboot` (755) + `/usr/lib/systemd/system/nfua-gpu-firstboot.service`: `--distro`'s first-boot unit runs this copy when the target has it (applying `gpu-manager` and `install.py --boot` quirks), so an installed NFUA OS keeps `/usr/local` empty.
- `/etc/xdg/xdg-nfua/autostart/nfua-hwsetup-user.desktop`: NFUA session autostart running `install.py --user --auto` so each account gets VA-API and hybrid GPU defaults at sign-in.
- `/usr/bin/prime-run` (755): PRIME render offload wrapper (`__NV_PRIME_RENDER_OFFLOAD=1` etc.) for discrete
  NVIDIA GPUs (`nvidia-prime` does not ship `/usr/bin/prime-run`).
Package description: `packaging/package.toml` (architecture all; Depends python3, python3-nfua-common, python3-gi,
gir1.2-glib-2.0; Recommends polkitd, iw). Until it the image staged this repo by a copy with the metadata in
nfua-iso's `config/packaging/nfua-hwsetup/`.

Next to the package, `install.py --system` (the user's root parts) plans no Wi-Fi country helper where
`/usr/libexec/nfua/nfua-hwsetup-helper` exists ("the package nfua-hwsetup ships this helper": dpkg keeps those
files); every other part is unchanged. On this PC (no package, no Wi-Fi) nothing changes: `tests/test_package.py`
runs `--plan --json`, `--system --dry-run`, `--system --status`, `--user --dry-run` (this PC's stand-in and two
laptops) and `--distro` into a target without the package against the commit before (124f74b): the same output and
files.

## Detection (`nfua_hwsetup/detect.py`, read only, wake-free; connectors and the port above a GPU through
`nfua_common.gpu.connectors()` / `pci_parent()`, library 0.2.37)
- **Hybrid laptop** = an integrated GPU on i915 / xe / amdgpu (an APU) drives a built-in panel (an eDP / LVDS /
  DSI connector) next to a discrete GPU on amdgpu / radeon / nouveau / nvidia, on a computer with laptop
  evidence (DMI chassis type portable / laptop / notebook / convertible / ..., or a system battery; a wireless
  mouse's battery does not count). The card list is `nfua_common.gpu.cards()` / `real_gpus()` (0.2.36: reads
  `power/runtime_status` first and never a sleeping card's other files). Connector names come from the
  `sys/class/drm` listing; a connector's `enabled` file is read only while its card is awake; the port above
  the discrete GPU is found from the sysfs device path (its `class`, `vendor`, `device`, `power/control`).
  PCI config space is never read (reading it resumes the device).
- **Network**: physical interfaces = `sys/class/net/*` with a `device` (not lo, tunnels, VPNs, bridges);
  kind ethernet / wireless; `ip -br link` for the report.
- `$NFUA_SYSROOT` = a fake sysfs / proc tree for tests.

## The parts
### 1. Hybrid GPU sleep (root)
- `/etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf`: `Section "ServerFlags"` / `Option "AutoAddGPU" "off"`.
  The X server no longer opens the discrete GPU as a second GPU screen, so it can runtime-suspend.
  **Still works:** PRIME render offload through the render node, `DRI_PRIME=1 <program>` (OpenGL and Vulkan on
  Mesa drivers; tested by hand on the audit's older hybrid laptop: radeonsi + RADV still render on the discrete
  GPU). **Does not work while it is installed:** screens on outputs wired to the discrete GPU (some laptops wire
  HDMI there; no reverse PRIME without the GPU screen), and `xrandr --listproviders` shows one provider. The plan
  names those outputs in a warning; when a screen is connected to one of them now, the file is NOT installed.
  Takes effect at the next sign-in.
  **Not installed when the discrete GPU is on the nvidia driver**: that driver's PRIME render offload
  (`__NV_PRIME_RENDER_OFFLOAD=1`) needs the card as an X GPU screen, which this file removes; the driver's own
  runtime power management keeps such a card asleep instead.
- `/etc/udev/rules.d/80-nfua-hybrid-gpu-bridge-pm.rules`: `power/control = auto` for the PCIe port above the
  discrete GPU (matched by address + vendor + device id), so the port can power down with the GPU; also set now.
  Skipped when the port is already `auto` (unless this installer's rule set it) or the GPU sits on the root bus.
- The audit's older laptop (discrete GPU in runtime state "error" + an integrated GPU with an LVDS panel) plans
  both, and the plan notes that the "error" card stays unavailable until the next start.

### 2. Chromium-based apps: video decoding on the GPU, the integrated GPU on a hybrid laptop (user part, `install.py --user`)
Two halves, each only where the hardware matches; nothing patches an app.

**Video decoding (M-16, every computer whose decoding GPU is on i915 / xe / amdgpu / radeon).** The decoding
GPU is the integrated one on a hybrid laptop, else the card that drives the desktop (boot_vga). One
`--enable-features=AcceleratedVideoDecodeLinuxGL,AcceleratedVideoDecodeLinuxZeroCopyGL,AcceleratedVideoEncoder`
line (VA-API decoding / zero-copy / encoding on X11) goes into every browser flags file this part keeps:
`~/.config/chromium-flags.conf` and the own flags file of each sandboxed Chromium-based browser App Installer
set up (`--browser APP-ID=NAME-flags.conf` -> `~/.var/app/APP-ID/config/NAME-flags.conf`, the file those
browsers' launchers read; remembered in the installer's state, so `--refresh` and `--undo` cover it).
"Clean": a browser keeps only the LAST `--enable-features` switch, so the user's own `--enable-features`
lines are merged into that one line (no second line that would cancel the first); a feature the user turned
off with `--disable-features` is left out (the user's choice wins); a rewrite never piles features up; no
other switches (no GPU blocklist or driver-workaround overrides). A card on NVIDIA's driver or nouveau gets
nothing (decoding there needs other drivers / firmware): **this PC (one NVIDIA card) changes nothing**
(`test_real.py`). The VA-API drivers themselves come with the ISO (Wave B1); a browser without them falls back
to software decoding. Electron apps' `electron-flags.conf` gets no features (only the render node below).

**Hybrid laptops only:**
- `~/.config/environment.d/60-nfua-hwsetup-igpu.conf`: `DRI_PRIME=pci-<integrated GPU's address>` (e.g.
  `pci-0000_00_02_0`), written **only** when all discrete GPUs use Mesa drivers (`amdgpu` / `radeon` /
  `nouveau`). The session imports environment.d at sign-in, so every OpenGL / EGL / Vulkan program on Mesa
  picks the integrated GPU by its address, whatever order the drivers loaded in. On Intel/AMD + NVIDIA
  proprietary hybrids this file is not written (and a stale managed copy is removed cleanly).
- `--render-node-override=/dev/dri/renderD<N>` (the integrated GPU's render node) in
  `~/.config/chromium-flags.conf`, `~/.config/electron-flags.conf` and the browsers' own flags files:
  Chromium's GPU process and video decoding open a render node of their own, by default the first one, which
  is the discrete GPU's when that driver registered first (the older laptop: the discrete GPU is renderD128,
  an Electron app kept it awake), so the browser never wakes a sleeping discrete GPU. The node must exist in
  `/dev/dri` (looked up by name, never opened); without it no override is written. These files are read by the
  launchers that support a flags file; a launcher without one still gets the environment variable on Mesa hybrids.
  The user's own lines in those files stay; `--undo` gives them back their old text.
- Render node numbers follow the drivers' load order, so an autostart entry
  (`~/.config/autostart/nfua-hwsetup-igpu-refresh.desktop` → `install.py --user --refresh`) rewrites the files
  at sign-in when the number moved (the plain /dev/dri/renderD<N> path is written, not the udev by-path link:
  the GPU process sandbox may not allow the link).
- Games opt in to the discrete GPU with `DRI_PRIME=1` in their launch options on Mesa hybrids (a value set
  for one program replaces the session's), or `prime-run <program>` / `prime-run %command%` on NVIDIA hybrids.

Tested on stand-in `/sys/class/drm` + `/dev/dri` trees (`test_user.py`): an awake Intel-type iGPU with a
sleeping AMD-type or NVIDIA-driver dGPU that registered first (override = the iGPU's renderD129, not the
default renderD128; the node moved at the next start: `--refresh` follows it), no `/dev/dri` node, one
i915 laptop, one amdgpu desktop, this PC's one NVIDIA card. **Not verified on real hybrid hardware here.**

### 3. Dual network route protection (root)
Installed when the computer has two or more physical network interfaces.
- `/etc/sysctl.d/90-nfua-route-heal.conf`: `net.ipv4.conf.all.arp_ignore = 1` (answer ARP only on the
  interface that holds the address) and `arp_announce = 2` (use that interface's own address as the ARP
  source), applied at once with `sysctl -p`; `--undo` sets the old values back.
- `/etc/NetworkManager/dispatcher.d/90-nfua-route-heal` (root, 755, `python3 -I`): on up / down / dhcp4-change /
  connectivity-change / reapply, for every physical interface that is up and holds a global IPv4 address, when no
  routing table has that address's subnet route on that interface it adds it back with the interface's own
  metric (its default route's, else 100 cable / 600 wireless), so the lower-metric (cable) route stays
  preferred. It never deletes or replaces a route; every route it adds is logged (tag `nfua-route-heal`); a
  subnet is added once per interface (secondary addresses on it add nothing more); when `ip -j` fails (an
  error, no output, no JSON list) it changes nothing (a failed query is never an empty table). The
  case it fixes (the testing laptop, 2026-11-22): the cable's subnet route was lost while the wireless one
  stayed, replies for the cable's address left through the wireless interface, and turning the wireless off
  took the laptop off the network although the cable had link. Without NetworkManager only the sysctl file
  goes in.

### 4. Wi-Fi country helper (root, only with a Wi-Fi adapter)
A Wi-Fi adapter = a wireless physical interface in `sys/class/net` or a radio in `sys/class/ieee80211`.
- `/usr/local/libexec/nfua-hwsetup/nfua-hwsetup-helper` (755, a copy of `nfua_hwsetup/helper.py`: standard
  library + gi, root never runs code from the home), `/etc/dbus-1/system.d/io.github.nfuaos.HwSetup1.conf`,
  `/usr/share/dbus-1/system-services/io.github.nfuaos.HwSetup1.service` (bus-activated as root, quits after
  60 s idle), `/usr/share/polkit-1/actions/io.github.nfuaos.hwsetup.policy` (action
  `io.github.nfuaos.hwsetup.regdomain`, auth_admin: the password every time); then the bus reloads its
  configuration (`busctl call … ReloadConfig`).
- Interface `io.github.nfuaos.HwSetup1`: `GetInfo() -> s` (JSON: configured country and file, the derived
  country and why, the valid codes, iw present; no password) and `SetRegdomain(s country) -> s` (JSON:
  applied, previous, file, applied_now, detail). The code is checked before the password; a caller with
  CLAUDE* in its environment or a parent's is refused; then `/etc/modprobe.d/nfua-regdom.conf` is written
  and `iw reg set XX` applies it at once ("00" removes the file: the world rules). Log:
  `/var/lib/nfua-hwsetup/regdomain-changes.log`. At most 4 requests are worked on at once (another one gets
  `…Error.Busy` at once); the parent walk fails closed past 128 parents. A locale counts only as a whole
  name (`ll_CC[.codeset][@modifier]`), and the file's comment line never takes a line break from its source.
- Network Settings > Wi-Fi > Country or region > Change… uses it (greyed with "needs the Hardware setup
  helper" without it). `--undo` removes the helper and leaves the country the user chose (it says where).

### 5. GRUB boot menu name "NFUA OS" (root; Real-Hardware Polish pass, 2026-11-26)
Every computer with GRUB (not hardware-dependent; `--skip distributor` opts out).
- `/etc/default/grub.d/60-nfua-distributor.cfg` (644): `GRUB_DISTRIBUTOR="NFUA OS"` and nothing else.
  update-grub reads `/etc/default/grub` first and then `grub.d/*.cfg` in name order, so the drop-in wins
  over a `GRUB_DISTRIBUTOR` in `/etc/default/grub` (that file is not touched); the kernel command line
  (`GRUB_CMDLINE_LINUX(_DEFAULT)`, mitigations=off on this PC) and every other setting stay as they are
  (`test_grubname.py` reads the files the way grub-mkconfig does before and after: only GRUB_DISTRIBUTOR
  differs). A grub.d file read after ours that sets the name itself wins and the part is skipped.
- `/etc/grub.d/06_nfua_menu_colors` (755): the base distribution's theme script `05_debian_theme` keeps
  the white-on-black menu only for its own names and gives any other name cyan on blue; this script runs
  after it and prints the two monochrome `menu_color_*` lines again, so the menu looks as before.
- Then `update-grub` (only when a file was written); `--undo` removes / restores both and runs it again.
- GRUB titles the entry "NFUA OS GNU/Linux" ("Advanced options for NFUA OS GNU/Linux"): its `10_linux`
  appends "GNU/Linux" to every name but the base distribution's own. Changing that would mean patching a
  packaged script; not done.
- Not changed by this part, noted for the coordinator: `grub-install` (run by a GRUB / shim package update
  through `grub-multi-install`) names its EFI folder after the first word of GRUB_DISTRIBUTOR, so the next
  such update makes `EFI/nfua` + a firmware entry next to the existing `EFI/ubuntu` (with 'Kubuntu' it
  would make `EFI/kubuntu` the same way); the signed GRUB loads its config through `EFI/ubuntu/grub.cfg`,
  which stays. Not verified by running grub-install here.

## This PC (2026-11-26, `install.py --plan`)
One discrete GPU on the nvidia driver (card1), no integrated GPU, chassis type 3, no battery: both hybrid
parts and the user part plan **nothing to do** ("one graphics processor: not a hybrid laptop"). Two physical
Ethernet ports (one up, one without carrier) and a VPN tunnel: the route part **plans to install** (two
physical interfaces); with one cable connected it changes nothing in practice. Whether to run `--system` here
is the user's choice; the user said **no** (2026-11-26), to be kept with `python3 install.py --system --skip route`
(AS USER; the record only, no root). No Wi-Fi adapter: the Wi-Fi country helper plans nothing. So with the
opt-out `--system` plans only the GRUB name part here (drop-in + colour script + update-grub; the
`GRUB_DISTRIBUTOR='Kubuntu'` and `mitigations=off` in /etc/default/grub stay; /etc/default/grub.d is empty
here, nothing overrides the drop-in): the user's root launcher ran `python3 install.py --system` AS USER on
2026-11-26 22:40; since then both files are installed and current (the record lists them + `skip: route`)
and a dry run plans nothing (`test_real.py` accepts planned or installed-and-current). Not installed here:
the Wi-Fi country helper, the route part, the first-boot script (`--distro` only). `--distro` refuses `/` and every folder on this PC's root file
system (tested on the real one, dry runs only).

## Tests
`bash tests/all.sh` (harness `nfua-shell --test hwsetup`), "N passed, M failed". Stand-in sysfs / proc trees
shaped like the real ones (`tests/fakesys.py`: this PC, the older hybrid laptop, an nvidia hybrid, outputs
on the discrete GPU, an APU + discrete pair, a desktop with two GPUs, a panel without a battery, one NIC);
the installer runs into a fake root (`$NFUA_HWSETUP_ROOT`: files below it, commands logged to
`<root>/var/log/nfua-hwsetup/commands.log`, sudo never called; a sudo stand-in records any call) with a fake
HOME; a stand-in for root (`$NFUA_HWSETUP_ROOT_RUNNER`, fake roots only) fails chosen steps and sees
through a locked backup folder (`test_system.py`, `test_grubname.py`: failed writes, copies, removes,
commands, port values, a missing backup, update-grub pending). `test_distro.py`: `--distro` into fake targets (4 / 16 / 64 GiB, floor, cap, zram / zstd conditions, NVIDIA
units, gpu-manager, eight locale / time zone cases on stand-in zone tables and a stand-in regulatory.db, the
record, backups, undo, the HARD RULE on a target with its own tuning, every refusal, euid 0).
`test_grubname.py`: the GRUB name part (this PC's GRUB settings in a fake root: dry run, install,
update-grub once, current on a second run, status, undo; a foreign file at our name backed up and put back;
`--skip distributor`; a later / earlier grub.d file; no GRUB; only GRUB_DISTRIBUTOR differs when the files
are read as grub-mkconfig reads them; the colour script's output; this PC's 10_linux uses the name only for
titles; `--distro` into targets, a later own drop-in, no GRUB). `test_firstboot.py`: the first-boot script on fake roots with a stand-in gpu-manager (once, unchanged,
changed, failing / hanging past the limit without a fingerprint, missing, the stock unit enabled, its
conditions: switch-off first, empty resets, triggering `|`, no GPU). `test_helper.py`: the helper on a
private dbus-daemon with a stand-in polkit (also one that keeps its dialog open: the Busy limit) and a
stand-in iw; locale / source injection, the parent walk on a fake /proc. `test_package.py`: the package stage (as the image build runs it, the layout lint, the code folder byte for byte,
the helper / first-boot / D-Bus / polkit files, nothing under /usr/local or /etc, euid 0, DIR `/` refused), the
staged copy's `--distro` with and without the packaged first-boot script, `--system` next to a packaged helper, and
the unchanged modes against 124f74b. `test_routeheal.py`: secondary
addresses, failing `ip` queries (also through the real runner with a stand-in ip). `test_real.py` reads this PC's
real state (dry runs only); `real_snapshot.py` before and after the suite proves the real system folders
(also the `--distro` and helper ones), ARP values, PCI port power settings and home files did not change.
Not verified on real hardware: everything hybrid (this PC has no integrated GPU) and the dispatcher on a live
NetworkManager.

## Layout
`install.py` (front end), `nfua_hwsetup/detect.py`, `plan.py` (what each part would write and why, the GRUB name texts),
`system.py` (root steps, record, backups, undo, status, opt-out), `user.py` (user part), `distro.py`
(`--distro`), `helper.py` (the Wi-Fi country rules + the root helper), `system/90-nfua-route-heal` (the
dispatcher script), `system/nfua-gpu-firstboot` (the first-boot script), `system/io.github.nfuaos.HwSetup1.*`
+ `io.github.nfuaos.hwsetup.policy`, `tests/`.
