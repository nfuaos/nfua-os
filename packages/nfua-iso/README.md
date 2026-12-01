# NFUA OS installer + live USB (`nfua-iso`)

Builds the NFUA OS ISO: a live session that looks and works like the installed desktop, plus a
Calamares installer with NFUA branding, made reproducibly from the NFUA repos and the Ubuntu
archive.

**Final M3 integration 2026-11-28:** 66 pinned repos (waves 0-3, W-FIX, W4-BASE, backgrounds, W-DEFAULTS;
the library by its own `install-library.py` K1 stage, so no pipeline-side K2 overlay is left), 70 packages
with debs/; nfua-os-desktop depends on all 66 + nfua-release (nfua-commander packaged elsewhere but optional;
overlay, dictate, voice, phonelink, window-memory, scroll not pinned). Samba + wsdd-server in the image with
their services off (hook 26), `sambashare` in Calamares' defaultGroups (must_exist: false), the image's
one-shot `nfua-pmu-capability.service` (+ `/usr/libexec/nfua-os/pmu-capability`) sets Task Manager's GPU
counter helper's real v2 cap_perfmon at boot (the build's user namespace leaves a v3 one the booted system
ignores; live and installed), gate B label `backgrounds` (crimson / midnight-silk JPEGs readable by every
user, no stock desktop picture), gate A icon-source class as a per-repo budget (`[icon_source]` in
config/brand-budget.toml), brand budget reseeded from the shell's shipped counts.
**M3 integration 2026-11-28:** the image carries the 34 NFUA packages (wave 0 + wave 1, nfua-os-desktop),
boots live into the NFUA session and installs: slow 3/0, tests/installs.sh 93/0 (UEFI 32, Secure Boot 32,
BIOS 29; new checks: /usr/local holds no file, live packages purged, NFUA packages, LightDM session nfua +
greeter nfua-greeter, nfua.desktop), first sign-in shows Welcome; quick ISOs only (`--licence-report`:
gate A's licence problems are open in 16 repos). **Status: M2 done 2026-11-27** (tests/installs.sh 75/0 under UEFI, Secure Boot and BIOS; slow live
boots 3/0; release build b352608 with gates B and C clean); **M3 next** (plan:
`notes/briefs/nfua-m3-plan.md`). Nothing is published. Releases are the
user's decision. Work happens in `<apps>/nfua-iso-dev` (branch `dev`); `<apps>/nfua-iso` only
gets fast-forwards. `build/` (a link to a folder outside the apps folder, ignored by git) is the
only place a build writes to.

Contents: 1 Decisions · 2 Build tool · 3 Pipeline · 4 What goes in · 5 What never ships ·
6 Live session, installer, first boot · 7 NVIDIA variant · 8 Disk layout (btrfs) · 9 Licences ·
10 Testing · 11 Milestones · 12 Needs from other projects · 13 Open decisions

## 1. Decisions at a glance

| Topic | Decision |
|---|---|
| Base | Ubuntu 26.04 LTS (`resolute`), amd64; archive packages used unmodified |
| Desktop | Xfce 4.20 on X11 with the NFUA shell apps, as an own session "NFUA OS" (plain Xfce stays available as a second session) |
| Build tool | own pipeline on **mmdebstrap** in rootless `unshare` mode, then casper + GRUB + xorriso |
| Live system | casper (the live boot every Ubuntu flavour uses; Calamares' Ubuntu path expects it) |
| Installer | Calamares 3.3.14 from the archive + our own package `nfua-calamares-settings` (settings, branding, slideshow) |
| Boot | UEFI with Secure Boot (signed shim, GRUB, kernel from the archive) and legacy BIOS; one hybrid ISO for DVD and USB |
| NFUA apps | one `.deb` per repo (`nfua-<app>`), meta-packages `nfua-desktop` / `nfua-extras` / `nfua-nvidia`; a signed NFUA apt repo later |
| Variants | `nfua-os` (open drivers) and `nfua-os-nvidia` (NVIDIA driver in the live session and the install) |
| File system | btrfs with `@`, `@home`, `@log`, `@restore` (+ `@swap` only for a swap file); agreed with nfua-restore (section 8) |
| Licences | NFUA code Unlicense, NFUA art CC0 1.0, third-party parts keep theirs; free fonts only |
| Build host | nothing changes outside `build/`: no sudo, no mounts, no host packages (one tool, see 2) |

## 2. Build tool

| | live-build (archive: Ubuntu's `3.0~a57` fork) | mkosi 26 | debootstrap + chroot script | **mmdebstrap (unshare) + own pipeline** |
|---|---|---|---|---|
| Root on the build host | yes (`sudo lb build`, mounts `/proc`, `/dev` into the chroot) | no (own sandbox) | yes | **no** (user namespace + subuid range) |
| casper live ISO | through Ubuntu's livecd-rootfs hooks, made for Launchpad's builders | no ISO output (disk images, UKIs, trees) | by hand | by hand (a few hundred lines) |
| State | old fork kept for Ubuntu's own builds; Debian's newer live-build uses live-boot, not casper | modern, built around systemd-boot / UKIs | old, slow, one mirror | maintained, fast, reproducible tars (`SOURCE_DATE_EPOCH`), hooks, several mirrors |
| Risk to the host | bind mounts of host `/dev`, `/proc` in a root chroot: one wrong `rm -rf` reaches the host | low | as live-build | lowest: no real mounts, and with tar output no foreign-owned file lands on disk |

**Choice: mmdebstrap in `--mode=unshare`, driven by our own pipeline.** Why:

1. **Rootless by construction.** The build runs as the normal user inside a user namespace
   (the user's subuid range exists, `newuidmap` is present, unprivileged namespaces are
   allowed on this machine). No sudo, nothing mounted on the host, nothing written outside
   `build/`. It is the only option where "never change the host" holds by design, not by care.
2. **Tar out, squashfs in.** mmdebstrap writes the image as a tar; `sqfstar` (squashfs-tools
   4.7) turns it into `filesystem.squashfs` with the right owners. No root-owned or
   subuid-owned files are left in `build/`, so it can be deleted like any folder.
3. **casper**, because Calamares' Ubuntu path and every Ubuntu flavour use it: the well-trodden road.
4. **Secure Boot for free:** shim, GRUB, the kernel and the prebuilt NVIDIA modules come signed
   from the archive; the pipeline only arranges them on the ISO.
5. **Reproducible:** one archive snapshot (`snapshot.ubuntu.com` timestamp) + pinned NFUA
   commits + `SOURCE_DATE_EPOCH` give the same package set every time; the manifest is kept with
   every ISO. Byte-identical ISOs are a later goal (sorted squashfs, fixed times in xorriso).
6. **Small and readable:** a Python pipeline (standard library only) and short shell hooks,
   instead of a framework whose defaults we would fight.

mkosi stays an option later for ready-made VM images for testers. live-build is not used.

**What the build host needs:** only mmdebstrap (plus `dpkg-deb`, part of dpkg on every Debian-based
host, for the `debs/` packages since wave B2). Two ways (the user chose (a), section 13):
- (a) download its one `.deb` from the archive and unpack it into `build/tools`: no change to
  the host at all (works here because unprivileged namespaces are not restricted);
- (b) install the package `mmdebstrap`: the way on a stock Ubuntu, where unprivileged
  namespaces are restricted and its AppArmor profile (already shipped) allows them.

Everything else (GRUB images, mtools, xorriso, dosfstools) runs from a throwaway **tool tree**
that mmdebstrap makes from the same archive snapshot, so the boot files match the image's
packages. Downloads: about 2-3 GB of packages per variant into `build/cache`, reused between
builds. Disk: about 20-40 GB for a full build with both variants.

## 3. Pipeline

```
repos.toml (NFUA repos + pinned commits)      config/ (package lists, hooks, files, grub, calamares)
 1 sources  git archive <commit> of each repo -> build/src/<repo>   (never a working folder:
            no untracked files, no history)
 2 gate A   personal (hard) + licence (hard) of build/src; after staging, the brand-term
            hits of each package against config/brand-budget.toml (section "M3 package pipeline")
 3 debs     each repo staged (K1 install.py --system --destdir in the builder tree, or a copy)
            and packaged -> build/pkgs; the distro's own packages of debs/ -> build/debs; all
            linted (own rules + lintian) -> build/repo (local apt repo, copy:// [trusted=yes],
            no key material: Q9); hook 15 checks they are installed at the built versions; hook 05 drops its line first
 4 image    mmdebstrap --mode=unshare resolute <lists> + build/repo + hooks
            -> build/<variant>/rootfs.tar
 5 gate B   leak scan of the image tar (section 5)
 6 live     sqfstar -> casper/filesystem.squashfs; vmlinuz + initrd taken from the tar;
            filesystem.manifest, filesystem.size, .disk/info, md5sum.txt (casper's disc check)
 7 boot     in the tool tree: GRUB BIOS El Torito image + boot_hybrid.img; ESP image with
            shim, signed GRUB and MOK manager (mtools)
 8 iso      xorriso: hybrid ISO (BIOS + UEFI El Torito, MBR + GPT, ESP appended)
            -> build/out/nfua-os[-nvidia]-<ver>-amd64.iso + SHA256SUMS + .manifest; gate C
 9 test     QEMU without any display (section 10)
```

Repository layout (planned):

```
nfua_iso/          the pipeline: build steps, gates, ISO assembly, QEMU test runner
config/packages/   base, desktop, nfua, live-only, nvidia, never (forbidden) lists
config/variants/   standard.toml, nvidia.toml
config/hooks/      numbered scripts run inside the image (mmdebstrap customize hooks)
config/files/      files copied into the image (live settings, distro defaults)
config/grub/       live boot menu template
calamares/         source of nfua-calamares-settings (settings.conf, modules/, branding/nfua/)
debs/              the distro's own small packages as package trees (nfua-release, wave B2)
config/repos.toml  which NFUA repos at which commit (today: nfua-common + nfua-hwsetup, below)
tests/             pipeline + gate unit tests, QEMU boot / install tests (through the shell harness)
build/             work area: a link to a cache folder, ignored by git, carries CACHEDIR.TAG
```

### Using it

```
./nfua-iso tools                       # tool tree from the archive snapshot (once)
./nfua-iso build [--quick]             # image + gate B + squashfs + ISO + gate C -> build/out/
./nfua-iso qemu --firmware bios|uefi|secureboot [--gpu std|virtio|qxl] [--size WxH] [--direct]
     [--name RUN] [--disk-gb N | --from-disk | --reuse-disk] [--serial-edit [--kernel-args " ..."]]
     [--key SECONDS:qcode+qcode | --key "SECONDS:'text'"]... [--shots 10,60,...] [--memory MiB]
./nfua-iso gate [--iso] | gate --selftest    # leak gates on the last build / prove they work
./nfua-iso clean                       # leftovers of a stopped build in build/tmp
```
`--quick` uses zstd instead of xz for the squashfs (a faster build, a bigger ISO): for test VMs
only, never a release. (`linux-generic` depends on the firmware and microcode packages, so a test
image has them too.)
mmdebstrap runs in `--mode=root` inside a private user namespace (`unshare --map-root-user
--map-auto` with its own mount, PID, UTS and IPC namespaces): the user is root there and the
user's subordinate ids are the image's other owners. mmdebstrap's own `unshare` mode maps root
to the subordinate range only, which cannot enter a home folder with mode 750. Suites:
`tests/all.sh` (fast: config, path safety, boot menu, installer config, gate self-check),
`tests/slow.sh` (quick ISO + QEMU live boots) and `tests/installs.sh` (quick ISO + a full install,
first boot and layout check under UEFI, Secure Boot and BIOS; `tests/install.sh FIRMWARE` runs
one). `--serial-edit` types an edit of the first GRUB entry into the VM (serial console, more
kernel arguments); `--key` sends keys into the VM over QMP; screenshots and serial logs stay in
`build/vm/RUN/`.

### Found while building M1

- **Owners:** mmdebstrap's own `unshare` mode cannot reach a build folder under a home folder
  with mode 750; root mode inside our own user namespace can (see "Using it").
- **Package cache:** apt's `partial/` folder belongs to apt's sandbox user; it is dropped before
  the cache is synced out, so `build/cache` holds only the user's own files.
- **The image is built without Recommends** (mmdebstrap's default); every package is listed on
  purpose. The installed system gets apt's normal setting back (mmdebstrap removes its config).
- **ssl-cert makes a "snakeoil" key pair at install time**, which every system made from the
  image would share. The image drops it; `nfua-snakeoil.service` makes a fresh pair at first boot.
- **Secure Boot GRUB loads nothing from disk:** no modules and no fonts (it prints "prohibited by
  secure boot policy"). The menu loads them on BIOS only; the signed GRUB has its own built in.
- **Gate exceptions** (`config/gate-allow.txt`) are archive content that only looks like a hit
  (example addresses in debconf templates, the PEM header as a MIME-detection rule).
- **Still Ubuntu-branded in M1:** `/etc/issue`, the console login line, the default Xfce look.
  `nfua-release` (wave B2: os-release, lsb-release, issue, the login message) and the NFUA session
  (M3) replace them.

### Found while building M2

- **Calamares copies the squashfs with rsync**, which the image did not have (unpackfs failed
  with code 127): `rsync` is now a base package (the restore engine's ext4 mode needs it too).
- **No root partition without `partitionLayout`** in Calamares 3.3.14 "Erase disk": only the EFI
  partition was planned. The explicit one-partition layout fixes it.
- **A London default** made the installer pick British English and a GB keyboard; the offline
  default is now New York (US English).
- **Ubuntu's grub-install names its firmware entry after `GRUB_DISTRIBUTOR`** ("NFUA OS"), so
  adding ours made two; the finish step now replaces every entry that starts our shim (since
  H-08 only entries on the target EFI partition, section 6).
- **Open (2026-11-26, not seen in a build yet):** a later GRUB / shim package update on an installed
  system runs grub-install through `grub-multi-install` without `--bootloader-id`; grub-install then
  takes the EFI folder from the first word of `GRUB_DISTRIBUTOR` (`EFI/nfua` + a firmware entry) next to
  the installer's `EFI/ubuntu`. The signed GRUB reads its config through `EFI/ubuntu/grub.cfg`, which
  stays, so it still boots; to be checked with a package update in the slow install suite.
- **apt 3 refuses local .deb files with `--no-download`** ("Pathname to install is not
  absolute"); the BIOS GRUB swap installs them without it (nothing else is needed).
- **The TLS key pair** is made at the first boot of the installed system, as planned (M1).

### Found while integrating M3 (2026-11-28)

- **The install test's Calamares lost its output and then failed in the `mount` job** (`umount -v`
  exit 1): the live session started Calamares with its output on the serial port, the serial login
  prompt then hung that port up, and `umount -v` exits 1 when it cannot write its "unmounted" line
  (the unmount itself worked). Timing only: the NFUA session starts Calamares at another moment than the
  stock Xfce session did. Not a bug of a real install (nobody points the installer at a serial port).
  Since then (`nfua.test=install` only) the output goes to `/run/nfua-test/calamares.log` and
  `test-watch` copies it to the serial console with a fresh open each second; when the installer
  reports a failed command it also prints the processes that hold the target mounts, mount namespace
  copies, a process list and the installer log's tail (kernel log + serial).

- **Session checks** (`tests/session-checks.py RUN FIRMWARE`, by hand after `tests/install.sh`): signs the test
  user in over QMP, writes the session's environment / xfconf / process / capability / Low-RAM state into
  `~/nfua-check-1.txt`, sets `scale.json` 1.5, signs out and in, writes `~/nfua-check-2.txt`, opens the
  polkit dialog (`pkexec true`), the Start menu and the lock screen with screenshots; an inspect boot prints
  the check files. Results of the final M3 run: README "Final M3 integration" and the notes file.
- **QEMU screenshots between keys were taken only after the last key** (`nfua_iso/qemu.py` sent every key
  first, then took the shots): keys and screenshots now share one timeline, so a scripted session (sign in,
  terminal, sign out, sign in, dialog, Start menu, lock) can be photographed step by step.

### M3 package pipeline (wave 0c, 2026-11-27)

`./nfua-iso packages [--licence-report]` (also the first part of `image` / `build`):
1. **sources**: `git archive` of every pin -> `build/src/<repo>` (with `parts`, the root licence file
   is exported too, for gate A).
2. **gate A** (`nfua_iso/gatea.py`), one source of truth with the shell (wave 0b): `nfua-shell
   --brand-check --tree build/src/<repo>... --shipped --release --json`, per repo: personal details
   (every file; library rules + the local rules file + this machine's names) and the release problems
   (root Unlicense `LICENSE`, licence classes of the shipped files) stop the build; `shipped.brand`
   (file names + text of what the package carries) may not exceed `config/brand-budget.toml` (seeded
   2026-11-27 from the shell's own `--shipped` count of every repo's main folder; a repo without a line
   has 0). A shell without exported-tree support gets the same rules in-process (said in the log).
3. **stage** (`nfua_iso/packages.py`, `nfua_iso/builder.py`): `stage = "install"` (default) runs
   `python3 -E -s -B /src/install.py --system --destdir /out` (K1) inside the **builder tree**
   (`./nfua-iso builder`: build-essential, cmake, Qt 6 and X11 / systemd development files, PyQt6, PIL,
   GI from the same snapshot, cached as `build/builder/tree` + `tree.json` like the tool tree), as
   root of a private user namespace with no network, a clean environment, the export read-only at
   `/src`, the staged pinned library read-only at `/usr/lib/python3/dist-packages/nfua_common`
   (`$NFUA_COMMON` points there) and an empty HOME that must stay empty; only `usr/` and `etc/` may come
   out. `stage = "copy"` copies the export (or its `subdir`) to `dest` without tests, docs, `shots/`,
   `packaging/` (library, hwsetup, boot splash until their installers have K1).
4. (the brand budget is part of step 2: the shell's shipped count of the export)
5. **metadata** (K2 reader `nfua_iso/pkgtoml.py`): `packaging/package.toml` of the repo, or
   `config/packaging/<repo>/` for the copy repos (both = error). Strict: unknown keys at any level,
   wrong types, names, sections, relations, accelerators or a duplicate hotkey are build errors; the
   long description is folded into control form; no brand terms in summary / description. Optional
   `main = "<path>"`: `version = "auto"` = root `VERSION` file, else the module-level `__version__`
   (or `VERSION`) in `main`, else `0`. Package version `<base>+<YYYYMMDD>.<HHMMSS>.g<short id>` from the
   pin's committer time (UTC).
6. **package**: `DEBIAN/control` (Maintainer placeholder, Priority optional, `python3` added to
   Depends when the package has Python code), `md5sums`, `conffiles` (every file under `/etc`),
   maintainer scripts = `#!/bin/sh` + `set -e` + the Q10 steps (postinst `configure`: `python3 -m
   compileall -q` of the package's own `/usr/lib/nfua/<app>` or `nfua_common` folder; prerm: their
   `__pycache__` removed) + the repo's fragment (`packaging/preinst|postinst|prerm|postrm`, no `#!`),
   `/usr/share/doc/<pkg>/copyright` (DEP-5: `nfua-shell --copyright <repo> --tree build/src/<repo>
   --json`, its `text`; the in-process classifier only for an older shell or a repo the shell does not
   know) and `changelog.gz`; dpkg-deb with
   root owners, fixed modes and the commit time (reproducible: same pin, same bytes).
7. **K3**: every package.toml's `[[hotkey]]` rows go to the session repo's staging as
   `--hotkeys FILE.json` (the repo marked `session = true`, staged last); its exit 2 (a key two
   packages want) stops the build with its message.
8. **debs/**: nfua-release, nfua-os-desktop (metapackage, `Depends: @DEPENDS@` from
   `config/meta/nfua-os-desktop.list`; not `nfua-desktop`, which is the Desktop app's own package),
   nfua-live, nfua-calamares-settings (conffiles + changelog added). Staged ELF files are stripped with
   the builder tree's binutils (`.comment` / `.note` removed, `--strip-unneeded` for libraries), as
   dh_strip would.
9. **lint** (`debs.lint`, every package): control fields, root owners, modes 0644 / 0755, allowed
   places (`usr/{bin,sbin,lib,libexec,share}`, `etc`; never `/usr/local`, `/home`, `/var` ...),
   conffiles = the `/etc` files, scripts (`#!/bin/sh`, `set -e`, `sh -n`), no tests / `.git` /
   `__pycache__` / repo `*.md`, ELF only x86-64 and only in `amd64` packages, Python syntax, wrappers'
   targets, `usr/bin/nfua-*` not a link, desktop entries (Name, Type, Exec; menu, login, session and greeter folders only: a file manager's
   service menu has its own form), login entries only in
   `/etc/xdg/xdg-nfua/autostart` with `OnlyShowIn` naming XFCE (live-only packages excepted), D-Bus
   service Exec + bus policy in `/usr/share/dbus-1/system.d`, polkit XML, the DEP-5 copyright. Then
   **lintian** from the tool tree (in its own namespace): an error tag fails unless
   `config/lintian-allow.txt` lists it with its reason; warnings go to `build/logs/lintian.log`.
10. **local repo** (`nfua_iso/localrepo.py`, stdlib): `build/repo` + `Packages` + `Release`;
    mmdebstrap gets `deb [trusted=yes] copy://<build>/repo ./`; `nfua.list` (nfua-os-desktop) and
    `live-only.list` pull the packages; hook 15 checks each is installed at the built version.

Gate B labels added: `nfua-owner` (every file under `/usr/lib/nfua`, `/usr/libexec/nfua`,
`/usr/share/nfua`, dist-packages `nfua_common` belongs to a package; postinst byte code under the Q10
roots excepted), `usr-local` (no file under `/usr/local`), `nfua-dev` (no tests / `.git` / repo
`*.md` in NFUA files), `pycache` (byte code only under `/usr/lib/nfua/*` and `nfua_common`, never
shipped in a package), `session` (no NFUA login entry in `/etc/xdg/autostart` except live-only
packages, every `/etc/xdg/xdg-nfua/autostart` entry `OnlyShowIn` XFCE; with nfua-session installed:
`nfua.desktop` with `DesktopNames=NFUA;XFCE`, and once `m1-placeholder` is dropped LightDM
`user-session=nfua` (+ `greeter-session=nfua-greeter` with that package)), `nfua-wiring` (our
wrappers' targets, desktop and D-Bus Exec programs exist in the image, system services have their bus
policy, polkit files parse), `placeholder` (xfce4-panel, xfdesktop4, network-manager-gnome gone once
`m1-placeholder` leaves the variant), `copyright` (every installed NFUA package has its DEP-5 file).
Files of our own packages are always read (never trusted by md5 like archive files).
Since the M3 integration (2026-11-28) the `m1-placeholder` list is gone: the stock panel, desktop, power
manager, network applet and clipboard plugin are on `never.list`, LightDM's default session is `nfua` with
the `nfua-greeter` (live: casper's autologin names no session, so the live user gets the NFUA session too;
installed: Calamares' displaymanager module writes `desktopFile: nfua` and prefers `nfua-greeter.desktop`).

## 4. What goes in

### 4.1 System packages (from the archive)

Exact lists go to `config/packages/*.list` at M1; by role:

- **Base:** the parts of `ubuntu-minimal` listed by name (wave B2, M-30: the meta-package Depends on
  `ubuntu-pro-client`, whose apt hook, login messages and timers advertise a paid support service;
  `base.list` names the meta-package's other 35 Depends of 1.570.x, the time-daemon alternative as
  `chrony`, and `never.list` refuses the meta-package and the client), `linux-generic` (HWE meta after point releases), `linux-firmware`,
  CPU microcode, `shim-signed`, `grub-efi-amd64-signed`, `grub-pc` (BIOS installs),
  `efibootmgr`, `os-prober` (dual boot), `btrfs-progs`, `dosfstools`, `ntfs-3g`, `exfatprogs`,
  `cryptsetup` + `cryptsetup-initramfs` (an encrypted system disk unlocks at boot), `initramfs-tools`
  (listed, not left to a Recommends), `systemd-zram-generator` (swap in compressed RAM), `plymouth` +
  `plymouth-label` (NFUA theme), `fwupd`, `ubuntu-drivers-common` (driver manager), `smartmontools`,
  `ddcutil`, `lm-sensors`.
- **The image installs without Recommends** (mmdebstrap), so what a fresh install needs is listed by
  name (wave B0, 2026-11-27): `wpasupplicant` (Wi-Fi) and `dnsmasq-base` (NetworkManager's hotspot /
  shared connections) in `base.list`; `xserver-xorg-video-fbdev` + `xserver-xorg-video-vesa` (Safe
  Graphics: X11 on the firmware frame buffer when `nomodeset` keeps the kernel drivers off),
  `libspa-0.2-bluetooth` + `pipewire-alsa`, `xdg-user-dirs`, `avahi-daemon` + `libnss-mdns`, `python3-gi`
  + `gir1.2-gtk-3.0` and the polkit authentication agent `mate-polkit` in `desktop.list`. `polkitd` has
  no agent of its own (every password prompt failed without one); `mate-polkit` is small (GTK 3, the
  agent program + its autostart entry), and its `/etc/xdg/autostart/polkit-mate-authentication-agent-1.desktop`
  carries `NotShowIn=GNOME;KDE;` only, so it starts in the Xfce session (`DesktopNames=XFCE`, LightDM
  `user-session=xfce`), live and installed, with no drop-in of ours (the build PC runs the same
  agent in its own Xfce X11 session). Tests: `Packages` in `tests/unit.py`; the QEMU install test
  (`tests/install.sh`) checks the installed packages and the agent's autostart lines.
- **Hardware video decode (wave B1, M-16, 2026-11-27):** `desktop.list` has the VA-API drivers:
  `mesa-libgallium` (AMD and other Mesa cards; in this release `mesa-va-drivers` is only a name it
  provides, so the real package is listed), `intel-media-va-driver-non-free` (Intel Gen8+, incl.
  Gen12+ AV1; **multiverse**, so both variants' `components` list multiverse, like the installed
  system's sources from hook 80; it conflicts with the free `intel-media-va-driver`, which no list
  names), `i965-va-driver` (Intel Gen4-7) and `libva-drm2` (the VA-API runtime the browser opens;
  mpv pulls it too). `nvidia-vaapi-driver` is in `nvidia.list` only: it ships only with the NVIDIA
  driver, and its name matches the NVIDIA package rule, so hook 77 puts it on
  `remove-nvidia.list` and the installer's `gpudriver` step removes it with the driver (section 7).
  Names checked with `apt-cache policy` on the build PC (resolute archive, not the build's
  snapshot). **Browser defaults:** `config/files/common/etc/firefox/policies/policies.json` (the
  browser package's system policy path; live and installed). Nothing is locked and no home page or
  search engine is set: every preference is `"Status": "default"` (the user can change it in the
  browser's settings or its config page): the four decode preferences on
  (`media.ffmpeg.vaapi.enabled`, `media.hardware-video-decoding.force-enabled`, `gfx.webrender.all`,
  `widget.dmabuf.force-enabled`); data submission off (`datareporting.policy.dataSubmissionEnabled`)
  and the new tab page's own telemetry off; sponsored shortcuts, sponsored stories and sponsored
  address-bar suggestions off (`FirefoxHome` / `FirefoxSuggest` with `"Locked": false`, plus the
  matching new tab / address bar preferences). Studies have no non-locking switch: the browser's
  `Preferences` policy does not accept the studies or health-report preferences, and its
  `DisableFirefoxStudies` / `DisableTelemetry` policies lock the setting, so neither is used (open
  decision, wave B1 report). Tests: `VideoDecode` in `tests/unit.py`, gate B label `browser-policy`.
- **Hardware and services:** Xorg + input drivers, mesa (GL, Vulkan, VA-API), NetworkManager
  (+ Wi-Fi, VPN plugins the Network app imports), BlueZ, CUPS + common printer drivers +
  `ipp-usb`, PipeWire + WirePlumber + `pipewire-pulse` + `pulseaudio-utils`, `udisks2`,
  `upower`, `accountsservice`, `polkitd`, `gnome-keyring` (+ PAM unlock), `ufw` (off until the
  user turns it on), `samba` + `wsdd` (sharing off until turned on), `gvfs` + backends +
  `gvfs-fuse`, `xdg-desktop-portal` (+ GTK portal as file-dialog fallback).
- **Xfce parts the shell keeps:** `xfwm4`, `xfce4-session`, `xfconf`, `xfce4-settings`
  (xfsettingsd), `xfce4-terminal`, LightDM + `lightdm-gtk-greeter` (fallback greeter),
  `xsecurelock` (lock screen engine), `qt6ct`, `x11-utils`, `x11-xserver-utils`, `xdotool`
  (dictation typing).
- **Runtime of the NFUA apps** (from the import scan; each package states its own Depends):
  `python3-pyqt6` (+ SVG / multimedia parts the apps use), `python3-gi` + typelibs (GLib, Gio,
  GTK 3, GdkPixbuf, Pango, Xfconf, Wnck), `python3-dbus`, `python3-pil`, `python3-psutil`,
  `python3-cairo`, `python3-xdg`, `python3-systemd`, `python3-chardet`; Qt 6 runtime for the
  C++ apps.
- **Fonts (free only, 4.2)** and **cursors**: NFUA cursors (default, when ready) +
  `breeze-cursor-theme` as the ready-made alternative.
- **Archive apps** (decisions 13): Firefox (Mozilla's apt repository), mpv, archive tools the
  Explorer calls (`7zip`, `unzip`, and since wave B2 `7zip-rar` + `unrar` for RAR archives, both
  multiverse). No office suite by default (App Installer offers one).
- **Day-1 hardware and apps (wave B2, M-18 / M-26 / X1):** `cups-browsed` (network printers appear by
  themselves), `sane-airscan` (driverless network scanners), `steam-devices` (udev access to game
  controllers and VR headsets; the package name only, no brand text anywhere in the UI), `pkexec`
  (a package of its own: every NFUA app's system change asks for the password through polkit,
  wave B2 X1), `flatpak` with its main remote **pre-enabled** (user decision 2026-11-27, replaces
  decision 13.11): hook `25-flatpak.sh` downloads `https://dl.flathub.org/repo/flathub.flatpakrepo`
  at build time over https, `nfua_iso/flatpakrepo.py` checks it (only the known keys, `Url` = the
  pinned address, the signing key's fingerprint = the pin in `config/flatpak.toml`) and puts it in
  `/etc/flatpak/remotes.d/` (flatpak's static system remotes, read by every user; nothing is
  installed from it). **Pinned 2026-11-27:** `6E5C05D979C76DAF93C081354184DD4D907A7CAE` (Flathub Repo
  Signing Key, rsa4096 2017-06-16, expires 2027-06-14: re-check and re-pin before then), compared by the
  user with the key Flathub publishes; another key or none stops the build. Gate B
  label `flatpak-remote`.
- **Default programs (wave B2, M-27):** `/etc/skel/.config/mimeapps.list` (every new account and the
  live user): pictures -> `nfua-photoviewer.desktop`, text / logs / plain config files ->
  `nfua-notepad.desktop`, audio / video -> `mpv.desktop` (the archive package's entry), `.deb` /
  AppImage -> `nfua-install.desktop`, programs and installers of the other system's format ->
  `nfua-games.desktop`, fonts -> `nfua-fontview.desktop`, folders and archives ->
  `nfua-explorer.desktop`. Every id and type is checked against the apps' own committed `.desktop`
  sources (`MimeDefaults` in `tests/unit.py`); until the M3 packages are in the image an id without
  its file is skipped by the desktop's lookup (the next program for the type opens it).
- **Live only** (removed by the installer, exact list, never a blind autoremove): `casper`,
  `calamares`, `nfua-calamares-settings`, `nfua-live`.
- **Never installed:** `snapd` (default; decision 13), `unattended-upgrades`,
  `update-notifier`, `update-manager`, PackageKit (updates are manual, through App Installer);
  `apport`, `whoopsie`, `ubuntu-report`, `popularity-contest` (no reporting); motd news and apt
  news off (wave B2, M-30: `ubuntu-minimal`, `ubuntu-pro-client` (+ `-l10n`, `ubuntu-pro-auto-attach`,
  `ubuntu-advantage-tools`), `motd-news-config`, `landscape-common` / `landscape-client` and
  `ubuntu-release-upgrader-core` in `never.list`; nfua-release masks `motd-news.timer`); `ubuntu-restricted-extras` and the core-fonts downloader (non-free fonts);
  `xfce4-panel`, `xfdesktop4`, `xfce4-notifyd`, `xfce4-screensaver`, `pavucontrol`, `imwheel`,
  `xcape` (each replaced by an NFUA app). `xfce4-power-manager` only if Power Options still
  needs it as its fallback (question for the Power chat). No KDE desktop parts: Calamares'
  framework libraries come and go with Calamares.

### 4.2 Fonts

Ship only free fonts, all from archive packages except `nfua-fonts`:
`fonts-liberation` (metric twins of the common sans / serif / mono faces), `fonts-cascadia-code`,
`fonts-crosextra-carlito`, `fonts-crosextra-caladea`, `fonts-dejavu-core`, `fonts-wine` (Tahoma
twin, LGPL; the library chat's proposal), `fonts-noto-core` (other scripts),
`fonts-noto-color-emoji`, and our `nfua-fonts` (Selawik under OFL + the Fluent icon font under
MIT, unmodified, licence texts beside them, as the library README describes). CJK fonts are a
download (size). Font smoothing on for fresh users (library default). Never on the ISO: the
classic proprietary UI, web and symbol fonts, or any font file without its licence next to it
(the shell's release check refuses such files). Users who want the proprietary faces install them
themselves from App Installer, with that package's own licence prompt.

### 4.3 NFUA apps

**Packaging: one source package per repo → binary package `nfua-<app>`.** Layout:

| What | Where |
|---|---|
| app code **and its own read-only data** (icons it carries, QML, data tables, compiled helpers) | `/usr/lib/nfua/nfua-<app>/`: the folder is named after the package, the same name as the app's folder in a development checkout, so an app keeps finding its files next to its own code |
| command | `/usr/bin/nfua-<app>`: a two-line `sh` wrapper, `exec /usr/bin/python3 /usr/lib/nfua/nfua-<app>/run.py "$@"` (or the app's compiled binary), not a symlink |
| menu / autostart | `/usr/share/applications/nfua-<app>.desktop`, `/etc/xdg/autostart/` (`OnlyShowIn=NFUA`) |
| user services | `/usr/lib/systemd/user/` |
| root helper | `/usr/libexec/nfua/`, D-Bus `/usr/share/dbus-1/system-services/` + `system.d/`, polkit `/usr/share/polkit-1/actions/` (`io.github.nfuaos.<Name>1`); its state in `/var/lib/nfua/<app>/` |
| system-wide defaults | `/etc/xdg/nfua/<app>/` (read-only defaults; the user's `~/.config/nfua/<app>/` wins) |
| library | `python3-nfua-common` → `/usr/lib/python3/dist-packages/nfua_common` |
| shared art | `nfua-icons` → `/usr/share/nfua/assets` (CC0, PROVENANCE, SHA256SUMS); `nfua-cursors` → `/usr/share/icons/`; `nfua-theme` (window frames) → `/usr/share/themes/NFUA*`; `nfua-fonts` |
| docs | `/usr/share/doc/nfua-<app>/copyright` (DEP-5 from `nfua-shell --copyright`) |

Rules for the installed layout (agreed with the library chat, 0.2.15):
- **One name:** `/usr/lib/nfua/nfua-<app>` only, no short-name folders. `apps.folder("nfua-calc")`
  is that folder when the library itself runs from `dist-packages`, and the development checkout
  next to the library when it runs from one (the library's own location decides, so an
  installed library never mixes with a checkout; `$NFUA_APPS_DIR` still overrides for tests).
- **No per-app folder under `/usr/share/nfua/`:** the only shared data folder there is `assets`
  (found through the library). Everything else an app reads ships inside its own code folder.
- **The wrapper, not a symlink:** it does not depend on the script's executable bit or shebang,
  keeps `sys.path[0]` = the app's folder (plain `python3`, not `-I` / `-P`), works the same for a
  compiled app, and can grow an environment line later without touching the package layout.

**In the image (since M3 wave 0c every NFUA part is a package, section "M3 package pipeline"):** the
pipeline's sources step (`nfua_iso/sources.py`) exports the pinned commits of `config/repos.toml` with
`git archive` into `build/src/<repo>` and each becomes one package (hook 30 is retired): the
library's `nfua_common/` (python3-nfua-common) to
`/usr/lib/python3/dist-packages/` (with `data/brand-banned.txt`, clean since library 0.2.39: personal
patterns live in a local file outside the repo; without `data/legacy-names.txt`, the rename's table of
pre-rebrand names (wave B0: `exclude` in `repos.toml`, gate B label `legacy-names` for any
`*legacy-names.txt`): with no table `nfua_common.legacy.table_files()` skips the file, so the library
knows no old names and uses only the new folders), `nfua-hwsetup` (without `tests/` and docs) to
`/usr/lib/nfua/nfua-hwsetup/`, `nfua-boot-splash` (its `theme/nfua`) to `/usr/share/plymouth/themes/nfua`
and `nfua-session` (its own K1 installer).
Pins are full ids of each repo's main branch; `needs` stops the build when a pin lacks what the
installer calls (`install.py` must have `--distro`; pins after Wave B2, 2026-11-27: library `0569353`,
hwsetup `b05dd09`, boot splash `37e05f6`, session `1f5bb17`). None is live-only: the installed system
keeps them. Gate B reads the files of every NFUA package (never trusted as archive content).

Distro glue packages: `nfua-session` (session file, `NFUA` desktop name, system defaults under
`/etc/xdg/nfua`: window theme, shortcuts, scale, smoothing, cursors), `nfua-release`
(os-release, issue, GRUB distributor, plymouth theme, wallpaper; its first part is built since wave
B2, below), `nfua-apt-source` (the NFUA
apt repo + key, once it exists), `nfua-live`, `nfua-calamares-settings`.
**`nfua-release` (wave B2, M-25 / M-30; ISO only, never installed on a development PC):** source
`debs/nfua-release/` (Unlicense), built + linted by `nfua_iso/debs.py`, installed into the image by
hook 15. It ships `/usr/lib/os-release` (`PRETTY_NAME="NFUA OS 26.04"`, `NAME="NFUA OS"`,
`VERSION_ID="26.04"`, `ID=nfuaos`, `ID_LIKE="ubuntu debian"`, `VERSION_CODENAME=resolute`,
`UBUNTU_CODENAME=resolute`) and copies of `/etc/lsb-release` (`DISTRIB_ID=NFUAOS`,
`DISTRIB_DESCRIPTION="NFUA OS 26.04"`), `/etc/issue` (`NFUA OS 26.04 \n \l`), `/etc/issue.net` and
`/etc/legal` (the once-per-user note of the login message). The preinst diverts each base-files copy
(`dpkg-divert --rename`) to `/usr/lib/nfua-release/base-files/<path>`, also
`/etc/update-motd.d/10-help-text` (the base distribution's help and support links; diverted out of
the run-parts folder, nothing in its place); the login message then reads "Welcome to NFUA OS 26.04
(GNU/Linux ...)" from `00-header` + lsb-release. The four `/etc` files are base-files **conffiles**,
which dpkg cannot share with a second package, so nfua-release does not ship them: its postinst
copies them from `/usr/share/nfua-release/etc/` and records their checksums (a copy changed by hand
is left alone; on removal it is kept in `/var/backups/nfua-release/`). The postinst masks
`motd-news.timer` (a `/dev/null` link, only when nothing is there). Removal (postrm) deletes our
copies, takes every diversion back with `--rename` (a base-files update made meanwhile went to the
diverted place, so the current base-files version comes back) and unmasks the timer it masked. Tests
(`NfuaRelease`): build + lint (owners root:root, modes, no file under `/etc`, scripts `sh -n` + `set
-e`, control fields), the maintainer scripts against a fake root (`DPKG_ROOT`) with the real
`dpkg-divert` (a normal user cannot change the computer's own dpkg database; the test checks it is
unchanged): install, upgrade, base-files update while diverted, hand edits, removal and purge. Gate
B label `release` (os-release fields, the four files name NFUA OS, the six diversions, no
`10-help-text`). The `Maintainer:` address `hinoobfromua@gmail.com` is the official project contact.

Meta-packages: `nfua-desktop` (core set + glue + fonts + theme + cursors + icons), `nfua-extras`,
`nfua-nvidia`.

Why per repo and not one big package: each repo is published on its own; App Installer updates
and reverts packages one update set at a time, so a fix to one app ships alone; a user can remove
an app they do not want, and the meta-package keeps the "everything" path. Root helpers ship
inside their app's package, so on a distro install apt sets them up and nobody runs launchers.

**Core** (in `nfua-desktop`, on every ISO; names are the post-rename `nfua-<app>` ones,
`repos.toml` maps them to today's folders until the live switch):

| Area | Apps |
|---|---|
| Shell | Taskbar + notification area, Start menu, Desktop, Explorer (copy dialog, archives), Open / Save dialog (portal), Notification Center, Search, Alt+Tab / Task View, Run, Snip, Clipboard history, Volume / brightness indicator, Lock screen, Login screen, Ctrl+Alt+Del window, Start-key tap and wheel-speed helpers, window frames theme, edge resize + snapping, Cursors |
| System | Settings, Power Options, Task Manager, Resource Monitor, Event Viewer (+ watcher), Services, Device Manager (+ drivers), System Information, Disk Management, Computer Management, Registry Editor, Task Scheduler, System Properties, User Accounts, Firewall, Folder sharing, Sound, Network Settings (+ password agent), Devices and Printers, Installed Programs, App Installer, Disk Cleanup, Fonts + Font Viewer, Restore points (when ready), Backup and Restore, NFUA Startup, Key Binder, NFUA Studio, Welcome, shell tools (status / restart / doctor; the test harness goes into a separate dev package, not on the ISO) |
| Programs | NFUA Commander, Calculator, Notepad, Paint, Photo Viewer, Clock, Sticky Notes, Import photos and videos |

**Extras** (`nfua-extras`; decision 13.5: Game Mode, Presets and Overlay preinstalled, Voice
Commands + Dictation offered in Welcome): Game Mode, Performance Presets, NFUA Overlay
(+ gpu-screen-recorder built from source, GPL-3), Voice Commands, Dictation (its speech model is
a large download), the browser extensions.

**Not in the distro:** the personal projects and PC-only tools listed in section 5.

## 5. What never ships

Never in the image or on the ISO:

1. **Anything from the build machine** except `git archive` exports of the repos in
   `repos.toml`. The pipeline never copies a file from a home folder, `/etc` or `/usr` of the
   build host; the image is made only of archive packages, our packages and `config/files`.
2. **Personal data:** user and host names, home paths, e-mail addresses, LAN addresses and
   host names, smart-home, second-PC and IP cam details, the user's city, monitor and hardware
   names, game and streaming setup (the library's personal rules + the local untracked rules
   file).
3. **Secrets:** keyrings, API and git tokens, SSH / GPG private keys, browser profiles, saved
   Wi-Fi / VPN connections, the build's signing keys (only the public half of the release key
   may ship; the throwaway build key never does).
4. **Non-free or unknown-origin files:** non-free fonts, the personal cursor theme converted
   from another system, any icon whose slot origin is not `ours`, files on the library's
   known-hash list, the icon creation evidence pack.
5. **Personal projects and PC-only tools:** smart-home tools, the trading bot, IP cam tools,
   the AI assistant app tweaks, game scripts and per-game settings, the clone and cloud backup
   scripts, the own media-player build, `window-memory`, the sign-in keyboard scripts, the PC's
   helper commands (DDC brightness hotkey, screen off, shutdown countdown, display fix,
   adaptive-sync switch, restart-to-other-system shortcuts), the local patch re-applier and its
   patches (the distro never patches packaged files after install: what must change ships as our
   own package or a `dpkg-divert`), notes, briefs, AI session files.
6. **This PC's tuning:** `mitigations=off` and other kernel parameters, sysctl / zram tuning,
   the display driver's adaptive-sync block, the GPU power cap, CPU pinning; the distro keeps
   Ubuntu's defaults except where section 4 says otherwise.
7. **Machine identity:** `/etc/machine-id` empty (made at first boot), no SSH host keys, no
   D-Bus machine id, no random seed, no apt lists, no logs, nothing in `/home` or `/root`,
   generic host name (`nfua-os` in the live session; the installer sets the real one).
8. **Development leftovers:** `.git` folders, test fixtures copied from real screenshots, test
   logs, `__pycache__`.

**Enforcement: the build fails, it never only warns.**
- **Gate A (sources, M3 wave 0c, decision Q2):** `nfua_common.brand`'s personal rules (with the local
  rules file) and the shell's release licence check (root Unlicense `LICENSE`, every file classed) on
  every exported repo (the shell's `--brand-check --tree ... --shipped --release --json`): 0, hard;
  the shipped brand terms of each repo at most its budget in `config/brand-budget.toml` (budgets only
  go down; 0 at M5). `build --quick --licence-report` (test
  images only; the slow suites use it) prints the licence problems instead of stopping.
- **Gate B (image):** every text file of the image tar against the personal rules (including the
  build host's own user name, host name and home path, and the hashed e-mail list), private-key
  and token patterns, the known-hash list, forbidden packages (`never.list`) and paths
  (`/home/*/*`, `/root/.ssh`, `/etc/NetworkManager/system-connections/*`, `*.keyring` …), and the
  machine-identity checks of point 7.
- **This PC's tuning and the NVIDIA parts (gate B, since Wave C):** label `pc-tuning` for
  `mitigations=off` or a `nvidia-smi -pl` / `--power-limit` call in any non-archive text file (the
  shipped NFUA code folders `/usr/lib/nfua/*` and the library are not read for it: code may name the
  setting to detect it; the installer step that removes it is allowed in `gate-allow.txt`) and for
  this PC's own files (`/etc/sysctl.d/90-desktop-tuning.conf`, `91-zram.conf`, `92-split-lock.conf`,
  `93-nmi-watchdog.conf`, `94-memory-headroom.conf`, `/etc/systemd/zram-generator.conf`, the
  adaptive-sync X config, any `*gpu-power-limit*` / `*power-limit*.service`); label `nvidia` for an
  NVIDIA driver package (`nvidia-*`, `libnvidia-*`, `linux-modules|objects|signatures-nvidia-*`,
  `xserver-xorg-video-nvidia*`; not the firmware package nouveau loads) or NVIDIA unit / tool files in
  a variant without the `nvidia` list; label `nvidia-condition` for an own (non-archive) unit file or
  drop-in of an NVIDIA unit, in any variant, without `ConditionPathExists=/proc/driver/nvidia/gpus`
  or with an empty `ConditionPathExists=` (that resets nfua-hwsetup's condition); label
  `nvidia-removal` (NVIDIA variant, since the Part 2 polish) for an installed NVIDIA driver package
  that `/usr/share/nfua-live/remove-nvidia.list` does not name (so it would stay on computers without
  NVIDIA); label `legacy-names` (wave B0) for any `*legacy-names.txt` (the rename's table of old
  names: the image holds none); label `browser-policy` (wave B1, M-16) when
  `etc/firefox/policies/policies.json` is missing from the image, is not valid JSON, has a policy
  other than `Preferences` / `FirefoxHome` / `FirefoxSuggest`, a preference without
  `"Status": "default"`, a `Locked` other than `false`, or one of the four decode preferences off.
  The same text check runs on the ISO tree (gate C: boot menu).
- **Gate C (ISO):** the same scan on everything outside the squashfs (boot menu, `.disk`, texts).
- The gates' own tests plant a fake personal string, a fake key and a fake font in a scratch
  image and expect the build to stop.

## 6. Live session, installer, first boot

### Live session
- **Boot menu** (GRUB, NFUA look): "Try or install NFUA OS" (default), "NFUA OS (safe
  graphics)" (`nomodeset`), on the NVIDIA ISO "NFUA OS (open-source graphics driver)"
  (section 7), "Check this USB / disc for errors" (casper), "Firmware settings" (UEFI),
  "Boot from the next disk".
- **casper** makes the live user at boot (`nfua`, "Live session", no password, host
  `nfua-os`); LightDM signs it in to the NFUA session.
- **Same desktop as an installed system**, from the same packages and defaults. Extra in the
  live session (`nfua-live`): "Install NFUA OS" on the desktop and first in Start, one
  notification "This is a live session: changes are lost at restart", no Welcome, no lock
  screen, no sleep on idle.
- **Boot splash** (Real-Hardware Polish pass, 2026-11-26): Plymouth (`plymouth` + `plymouth-label` in
  `base.list`) with the pinned `nfua-boot-splash` theme: a script theme, the NFUA logo at about 13 % of
  the screen height (100 px on 768 lines, 140 on 1080, 156 on 1200, 260 on 4K; drawn from the 200 / 270
  px art and only scaled down), black, the stock spinner, password prompts drawn by the theme. Hook
  `35-boot-splash.sh` (before hook 50 makes the live initramfs) checks the theme the `nfua-boot-splash`
  package installed as `/usr/share/plymouth/themes/nfua` (owned by that package, script module, regular
  PNG files + the theme file and script only; the package's postinst offers it as a `default.plymouth`
  alternative, priority 120, its prerm takes it back) and sets it as the image's choice; the installer's initramfs step builds the installed system's
  boot image from the same files.

### Installer (Calamares)
Pages: Welcome (language; checks: 25 GB disk, 3.5 GiB RAM as the kernel counts it = a 4 GB
machine, power connected on laptops) → Location → Keyboard → Partitions → Users → Summary →
Install (NFUA slideshow) → Finished (restart).

Where it lives (since M3 wave 0c two packages of `debs/`, both on `live-only.list`, so the installer's
removelive step purges them; `/usr/share/nfua-live/remove-files.list` (hook 10) names their folders and
the build-time lists no package owns): `debs/nfua-calamares-settings/` (`/etc/calamares`, conffiles) and
`debs/nfua-live/` (the rest):
- `etc/calamares/settings.conf`, `modules/*.conf`, `branding/nfua/` (branding.desc, show.qml);
- `usr/share/applications/nfua-install-os.desktop` + `etc/xdg/autostart/nfua-live-session.desktop`
  → `usr/libexec/nfua-live/session-start` puts "Install NFUA OS" on the live desktop;
- `usr/libexec/nfua-live/install-os` (starts Calamares as root through the live user's sudo) and
  `install-step` (the four NFUA steps below, run by Calamares' shellprocess on the live side,
  refusing any target that is not Calamares' own `/tmp/calamares-root-*`) and `install-warning`
  (the warning window of the espcheck step: the image's GTK through
  `usr/share/nfua-live/install-warning.py`, xmessage when that cannot show);
- QEMU tests only, inert otherwise: `nfua.test=install` on the kernel line opens the installer by
  itself with its log on the serial console; `nfua.test=inspect` prints an installed disk's
  layout there (`test-inspect`, read-only mounts).

- **Partitions:** "Erase disk" preselected (btrfs, section 8; encryption optional, off), "Manual".
  "Install alongside" / "Replace a partition" appear when the disk has other systems. A new EFI
  system partition is 512 MiB; an existing one is reused. Local-time vs UTC clock for dual boot:
  the **clock** step below (wave B2, M-17). Calamares 3.3.14 needs the explicit `partitionLayout` (one root
  partition, file system as picked) or it makes no root partition.
- **Users:** full name, login name (made from the name), computer name (`<first name>-pc`),
  password (any length; "Require strong passwords" off by default: the user decides),
  "Log in automatically" off. The first user is an administrator (`sudo`, plus adm, cdrom, dip,
  lpadmin, plugdev); root stays locked.
- **Location default** when offline: America/New_York, so language and keyboard stay US English
  unless the user picks otherwise (a London default turned them British).
- **Job order:** partition, mount (subvolumes of section 8), **espcheck** (shared EFI folder
  warning, below), unpackfs (the squashfs, copied with
  rsync), machine id, fstab, locale, keyboard (system-wide, so Welcome starts from it), users,
  LightDM (session Xfce until the NFUA session at M3), network, hardware clock, **clock** (below),
  **bootpkg** (BIOS only: `grub-pc` from the ISO's `pool/` replaces `grub-efi-amd64` offline),
  **removelive** (purges exactly the packages in `remove-packages.list`: the live-only list plus
  what only they needed, computed at build time by hook 75, which fails the build if it would
  touch a system package; then deletes the live-only files), **gpudriver** (NVIDIA ISO only,
  section 7), **defaults** (below), initramfs,
  GRUB config (`GRUB_DISTRIBUTOR="NFUA OS"` in `/etc/default/grub` from the branding's
  `bootloaderEntryName`; `/etc/default/grub.d/50-nfua.cfg` turns os-prober on; the defaults step's
  nfua-hwsetup adds `60-nfua-distributor.cfg` with the same name, read after `/etc/default/grub`, so a
  later rewrite of that file by a GRUB package update keeps the name, and `/etc/grub.d/06_nfua_menu_colors`
  keeps the menu white on black; the boot loader step's grub-mkconfig runs after both),
  boot loader, **finish** (fstab rewritten to `subvol=@…` by name, section 8; on EFI: shim + GRUB
  copied to `EFI/BOOT` as the fallback path only when that path is free or ours, `BOOTX64.CSV`
  renamed, the firmware entries **on the target EFI partition** that start our shim or carry the
  name "NFUA OS" replaced by exactly one "NFUA OS" entry), unmount.
- **defaults step (Wave C, 2026-11-26):** after removelive (the target's packages are in place),
  before initramfs, GRUB config and boot loader; run on the live side; everything it does is logged
  to the target's `/var/log/nfua-install.log` (the slow install test reads it).
  1. **Hardware defaults:** `python3 -I -B /usr/lib/nfua/nfua-hwsetup/install.py --distro --target
     <target> [--ram-bytes N] [--locale L] [--timezone TZ]` (RAM from `/proc/meminfo` of the machine
     being installed to; language from the target's `/etc/default/locale`, time zone from its
     `/etc/localtime` link or `/etc/timezone`, both as Calamares wrote them; a value that does not
     look like one is left out). nfua-hwsetup writes the RAM-scaled sysctl / zram / coredump
     defaults, the NVIDIA unit conditions, its GPU first-boot unit and the Wi-Fi country (its README).
     A failure or a missing nfua-hwsetup is a warning, never fatal: the archive's base defaults are a
     working system.
  2. **Installed initramfs: `MODULES=dep`** in `/etc/initramfs-tools/conf.d/nfua-modules.conf` of the
     target (the live image keeps `MODULES=most`, it must boot anywhere). initramfs-tools then packs
     only the drivers this computer needs to reach its system disk (storage controller, file system,
     dm-crypt, the keyboards present at install). Its dep mode stops when the system file system has
     no block device it can see, so the step writes the drop-in only when it finds one (else
     `MODULES=most` stays, warned). **Risk:** a changed path to the system disk (the disk moved to
     another computer, the firmware's disk mode switched between AHCI / RAID / VMD, an NVMe disk put
     into a USB case) can stop the boot at the initramfs prompt ("ALERT! ... does not exist"), and on
     an encrypted system a keyboard type not connected at install may not work at the password
     prompt. GPU, network, sound and USB changes do not matter (those drivers load from the system
     disk). Before such a change: `sudo rm /etc/initramfs-tools/conf.d/nfua-modules.conf && sudo
     update-initramfs -u -k all`. After it: switch the firmware setting back, or boot the NFUA OS USB,
     mount the system (`subvol=@`), delete the file in it and run `update-initramfs -u -k all` in a
     chroot. Every rebuild (kernel updates) looks at the computer again, so once a changed computer
     has booted, the next rebuild matches it. No first-boot step can repair this case (the system
     never reaches it); nfua-hwsetup's first-boot unit is for the GPU only.
  3. **Kernel line: the CPU mitigations stay on.** The image's `/etc/default/grub` is the archive's
     (`quiet splash`); any `mitigations=off` on the target's `GRUB_CMDLINE_LINUX` /
     `GRUB_CMDLINE_LINUX_DEFAULT` (`/etc/default/grub`, `/etc/default/grub.d/*.cfg`) is removed here,
     other words and stronger choices (`mitigations=auto,nosmt`) stay, comments are not touched.
     Calamares' GRUB config step after it keeps the parameters it finds (`grubcfg.conf` sets none).
     **The user's own choice later:** System Properties' Startup and Recovery covers the boot menu
     (default system, timeouts, other systems), not the kernel line. Either add a file
     `/etc/default/grub.d/90-local.cfg` with
     `GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT mitigations=off"` and run
     `sudo update-grub` (undo: delete the file, `sudo update-grub`), or press `e` in the boot menu for
     one boot. Turning the mitigations off makes the CPU faster in some workloads and leaves it open to
     the side-channel attacks they block.
  Tests: `Defaults` in `tests/unit.py` (stand-in nfua-hwsetup that records its arguments, fake
  `/proc/meminfo`, fake target, a findmnt stand-in).
- **clock step (wave B2, M-17, 2026-11-27):** right after Calamares' `hwclock` (which wrote the
  session's time to the hardware clock in UTC), on the live side. When this computer has another
  system that keeps the hardware clock in **local time**, the installed system reads it as local
  time too: `/etc/adjtime` of the target gets `LOCAL` on its third line (what `timedatectl
  set-local-rtc 1` writes; drift lines of an existing file kept). Such a system is an `os-prober`
  entry of type `chain` (BIOS) or `efi` (UEFI): a system that starts through its own boot manager;
  or, when os-prober misses it (an encrypted system partition), that boot manager's file
  `EFI/*/Boot/bootmgfw.efi` (any case) on the target EFI partition. Entries of type `linux`, `macosx`
  and `hurd` keep the clock in UTC and change nothing; a plain NTFS data volume is no system and
  changes nothing either. The clock itself: rewritten in local time (`hwclock --systohc --localtime
  --noadjfile`) only when the live session's time is network synchronized (`timedatectl`
  NTPSynchronized); otherwise it came from the hardware clock as the other system left it (local
  time), which Calamares' UTC write did not change, so it stays. A failed write is a warning. No
  other system found: nothing changes (UTC). Record `/var/lib/nfua-install/clock.record` (`rtc
  local|utc`, `found ...`, `hwclock local|kept`), log `/var/log/nfua-install.log`. Switch back
  later: `timedatectl set-local-rtc 0` (Settings' own toggle is the Settings app's part). Tests:
  `Clock` in `tests/unit.py` (stand-in os-prober / timedatectl / hwclock: never the real clock).
- **"Install NFUA OS" (wave B2 X1):** `install-os` starts Calamares through the live user's
  password-free sudo; when that is not there, through `pkexec` (the session's polkit agent asks for
  the password); a closed or refused prompt shows a message (xmessage) instead of nothing. Tests:
  `InstallOs`.
- **Firmware entries and the fallback path (H-08, 2026-11-26):** the finish step matches entries
  by the target EFI partition's PARTUUID (`blkid`, compared without case with the `HD(n,GPT,…)`
  device path of `efibootmgr -v`; MBR disks: disk signature + partition number). Entries on any
  other partition or disk, another NFUA OS install's included, are never touched; without a
  PARTUUID nothing is changed (grub-install's own entry stays and boots). `EFI/BOOT/BOOTX64.EFI`
  (found without case, e.g. `EFI/Boot/bootx64.efi`) is written only when missing or when
  `EFI/BOOT/nfua-os-fallback.sha256` holds its current checksum (we wrote it and nobody replaced
  it since); another system's fallback loader is left as it is, not backed up and replaced: it
  is that system's way back when the firmware forgets its entries, and our system keeps its own
  firmware entry. The partition number comes from sysfs: the partition's own `partition` file, or
  for a device-mapper partition (kpartx / multipath: `/dev/mapper/NAME` -> `dm-N`, no `partition`
  file) the `partN-` prefix of its `dm/uuid`; an EFI file system with no disk and partition number (a
  whole loop device, a dm device that is no partition) changes no entry. Our entry is added first and
  only then are the old ones dropped: firmware that refuses it (locked or full NVRAM) keeps them,
  the step says so and the install goes on (wave B0; until then a failed `efibootmgr -c` or the
  missing `partition` file stopped the installer after the fallback path was written). Tests:
  `EfiFinish` in `tests/unit.py` (stand-in `efibootmgr` / `blkid` / `findmnt` / `lsblk`, a fake sysfs
  via `NFUA_INSTALL_SYS`, two disks, a multipath link, a loop device, an efibootmgr that fails).
- **Boot loader detail:** the archive's signed GRUB looks for its config in the EFI folder named
  `ubuntu` (its built-in prefix is `/EFI/ubuntu`), so that folder keeps its technical name (as on
  other Ubuntu-based systems). Known limit: a second Ubuntu-based system on the same EFI
  partition uses the same folder, and the last one installed owns it: Calamares' grub-install
  replaces that system's `shimx64.efi`, `grubx64.efi` and `grub.cfg` stub, so its firmware entry
  (if kept) starts our GRUB, which lists it through os-prober; when that system updates GRUB it
  takes the folder back and our entry then starts its GRUB. A different bootloader id does not
  help with the signed GRUB (it still reads `/EFI/ubuntu/grub.cfg`).
- **Shared EFI folder warning (H-08 follow-up, user decision 2026-11-26: warn, never refuse,
  never overwrite silently):** the `espcheck` step runs right after `mount`, before anything is
  copied. When the target EFI partition (found without case: `EFI/Ubuntu`) holds an
  `EFI/ubuntu` folder with boot files of another system, a warning window opens (title "This
  EFI partition is shared with another system"): which EFI partition, the other system's
  partition and label, that it will then start through NFUA OS's boot menu, that it takes the
  folder back at its next GRUB update (NFUA OS then starts through its menu), that its own
  partition is not changed, and how to keep the systems apart (Manual partitioning with an EFI
  partition of its own, or Erase disk on another disk). **Continue installing** is the default
  (also when the window is closed or cannot be shown at all); a copy of the folder goes to
  `/var/backups/nfua-install/EFI-ubuntu-before-install` on the new system first. **Stop
  installing** ends the install with that reason before anything reaches the EFI partition (the
  partitions made so far stay; Manual partitioning removes them). The owner comes from the
  folder's GRUB stub (`search.fs_uuid`): no warning when the stub points at a file system no
  disk has any more (that system was removed) or at the target itself; the warning names no
  partition ("could not be found out") for an encrypted system (`cryptomount` in the stub) or
  boot files without a stub. The firmware entries and the fallback path stay as above (finish
  step). Tests: `EspCheck` + `InstallWarning` in `tests/unit.py` (stand-in tools and dialog).
  Not yet seen in a VM: the window itself over Calamares (needs an ISO rebuild and a QEMU UEFI
  install onto a disk whose EFI partition already has another system's `EFI/ubuntu`).
- **Branding** (`branding/nfua`): product name NFUA OS, NFUA blue sidebar, slideshow in QML with
  our own texts. Pictures: the archive's Adwaita disk icon as a placeholder until the user
  assigns the slots `installer.logo`, `installer.icon`, `installer.welcome`.
- **Offline install works** (everything is on the ISO); when online, the chosen language's
  packs are added (M3).

### First boot after install
- LightDM → NFUA login screen → sign in.
- **First sign-in of every user:** Welcome (`nfua-welcome --first-sign-in`, already built):
  keyboard layouts + switch key, look (Light / Dark, accent, Studio preset), optional components
  (App Installer). Skippable, never blocks sign-in, once per user.
- **Fresh-user defaults** (`nfua-session`): scale from the screen (100 % on ordinary screens),
  font smoothing on, NFUA window theme, NFUA cursors, the shell's keyboard shortcuts, updates
  manual (the automatic switch in Settings › Update is off until the user turns it on).
- First-boot GPU check: nfua-hwsetup's gpu-manager first-boot unit (written by the installer's
  defaults step; behaviour in its README). Note: the archive's own `gpu-manager.service`
  (`ubuntu-drivers-common`) is already enabled before the display manager in the image. systemd
  makes the machine id. The TLS key pair comes from `nfua-snakeoil.service`.

## 7. NVIDIA variant

`nfua-os-nvidia-<ver>-amd64.iso` = the standard image + `nfua-nvidia`.

- **Driver:** the archive's recommended branch with **open kernel modules**, today
  `nvidia-driver-595-open` + `linux-modules-nvidia-595-open-generic`. These prebuilt modules
  are signed by the distribution: they load under Secure Boot with no DKMS and no key to enrol,
  and they follow kernel updates through their meta-package.
- **Older cards:** open modules need a Turing-generation (2018) or newer GPU. Older cards
  (the closed 580 branch: `nvidia-driver-580` + `linux-modules-nvidia-580-generic`; NVIDIA's
  support list is checked at build time) start the live session through the boot entry
  "open-source graphics driver": a casper-bottom hook lifts the nouveau blacklist and
  blacklists the NVIDIA modules for that boot only. After install, Device Manager's driver page
  offers 580.
- **Install (step `gpudriver`, Part 2 polish 2026-11-26):** the installed system keeps the NVIDIA
  driver when the live session drives an NVIDIA graphics device with it: a PCI device of class 0300
  (VGA) or 0302 (3D controller, the discrete GPU of a hybrid laptop) and vendor 10de whose sysfs
  driver is `nvidia`, or an entry in `/proc/driver/nvidia/gpus`. Otherwise (no NVIDIA graphics
  device; an NVIDIA sound function does not count; or an NVIDIA card on nouveau / no driver: an
  older card or the "open-source graphics driver" entry) the driver leaves and nouveau / the other
  vendor's free driver stays; the user can add the NVIDIA driver later from Device Manager.
  - **Safe Graphics (2026-11-27):** a live session started with `nomodeset` on its kernel line
    (`/proc/cmdline`; the "safe graphics" entry) binds no graphics driver, so a card with no driver
    says nothing about the NVIDIA driver. There the driver stays when an NVIDIA graphics device
    (0300 / 0302) that has no driver is one the image's driver supports: its sysfs `modalias`
    matches a pattern of the `Modaliases:` field of the installed NVIDIA driver package in the
    target's dpkg status (`nvidia(pci:v000010DEd<id>sv*sd*bc03sc*i*, ...)`, the list the
    distribution's driver detection uses; only letters, digits, `:` and `*` count). The record
    then has `reason safe-graphics nomodeset, a supported NVIDIA card`. A card on another driver
    (nouveau despite nomodeset), a card the list does not name (an older card), a card without a
    readable modalias or an image whose package has no such field (warned): removed as before.
  - **What leaves:** exactly `/usr/share/nfua-live/remove-nvidia.list`, made at build time by hook
    `77-nvidia-lists.sh`: every installed NVIDIA driver package (gate B's rule: `nvidia-*` incl.
    `nvidia-prime` / `nvidia-settings` / `nvidia-kernel-common-*` / `nvidia-compute-utils-*`,
    `libnvidia-*`, `linux-modules|objects|signatures-nvidia-*`, `xserver-xorg-video-nvidia*`) plus
    what only they needed (live-only and NVIDIA purges simulated together, the live-only part
    taken off); the hook fails the build if the list would touch a package of the system lists or
    misses an NVIDIA package, and gate B (`nvidia-removal`) fails an NVIDIA image whose list does
    not name every installed NVIDIA package. The step purges the listed packages that are installed
    (`apt-get purge --no-download`, offline: with them go the units, `nvidia-persistenced`, the
    modprobe files incl. the nouveau blacklist, the udev rules, the X and LightDM PRIME files,
    `prime-select` and its `/etc/prime-discrete`), then moves NVIDIA-named files no installed
    package owns (modprobe.d, X config, systemd units and enable links, udev rules, LightDM,
    initramfs hooks, `/etc/prime-discrete`, `prime-select`, `nvidia-*` tools) to
    `/var/backups/nfua-install/nvidia-leftovers/` (moved, not deleted). The firmware package
    `linux-firmware-nvidia-graphics` stays (nouveau loads it). The initramfs step after it rebuilds
    without the NVIDIA modules; gpu-manager (ubuntu-drivers-common, stays) then finds no NVIDIA driver
    to select.
  - **Order:** after removelive, before defaults: nfua-hwsetup's distro mode writes its NVIDIA unit
    conditions only for units that stay (none after a removal).
  - **Record:** `/var/lib/nfua-install/gpu-driver.record` (`decision keep|remove`, the devices or
    the reason, `purged PKG` / `left PKG` / `moved PATH` lines) and `/var/log/nfua-install.log` (the
    apt output). `install-step gpudriver-plan <target>` prints the same decision and package list
    and writes nothing.
  - **Failures:** a failed purge is a warning, never fatal: the packages stay inert (their units get
    nfua-hwsetup's GPU condition in the defaults step), and no leftovers move (2026-11-27: the
    maintainer-script files such as `/etc/prime-discrete` stay with the packages still installed;
    the record says `leftovers kept: the purge failed`). PCI devices that cannot be read keep the
    driver (warned). The standard ISO carries no list: the step only logs that.
  - **Live session:** hook 77 gives each NVIDIA unit of the NVIDIA live image a live-only drop-in
    `59-nfua-live-needs-driver.conf` with `ConditionPathExists=/proc/driver/nvidia/gpus` (listed in
    `remove-files.list`, so the installed system never keeps it); on an NVIDIA computer the
    condition holds and the live session is unchanged.
- **Video decode:** `nvidia-vaapi-driver` (VA-API on the NVIDIA driver, M-16) is in `nvidia.list`
  and leaves with the driver (it matches the NVIDIA package rule, so it is on `remove-nvidia.list`).
  Device Manager's later driver installs on the standard ISO do not add it yet (a follow-up for
  nfua-devmgr).
- **Defaults that ship:** `nvidia-drm.modeset=1`, NVIDIA's suspend / resume services on.
  Nothing from this PC's own GPU setup (no adaptive-sync block, no power cap).
- **Gating (Wave C):** NVIDIA packages only through `config/packages/nvidia.list`, which only
  `config/variants/nvidia.toml` lists; gate B fails a build of any other variant that has an NVIDIA
  driver package or unit (section 5). The units' `ConditionPathExists=/proc/driver/nvidia/gpus`
  drop-ins are written into the installed system by nfua-hwsetup (defaults step, section 6); the
  image ships no NVIDIA unit files or drop-ins of its own, and gate B refuses one without that
  condition or one that resets it. Checked on the last standard build's file list (2026-11-20):
  no NVIDIA driver package, unit or tool (only `linux-firmware-nvidia-graphics`, which nouveau
  loads, and the archive's `gpu-manager.service` of `ubuntu-drivers-common`, enabled before the
  display manager). The removal on a computer without the NVIDIA driver in use: the "Install"
  line above (fast tests only so far: fake target roots, a stand-in chroot / sysfs / proc; no NVIDIA
  ISO has been built or installed yet, M4).
- **Hybrid laptops:** PRIME on-demand by default, switchable in Settings (laptop GPU brief).
- **The standard ISO** stays on free drivers (mesa, nouveau); its users get the NVIDIA driver
  online from Device Manager / App Installer (`ubuntu-drivers` picks the branch).
- Size: a few hundred MB larger. Same pipeline, variant file `config/variants/nvidia.toml`.

## 8. Disk layout (btrfs)

"Erase disk" makes GPT with a 512 MiB EFI system partition (FAT32, `/boot/efi`) and one btrfs
partition for the rest (LUKS2 optional); BIOS machines get MBR with the same btrfs partition. On
the btrfs top level (subvolid 5):

| Subvolume | Mounted at | In restore points | Why |
|---|---|---|---|
| `@` | `/` | **yes, this is the system part** | holds `/boot` (kernels, initrds, GRUB config and modules), `/var/lib/dpkg` and `/var/cache/debconf`, so a point always has a matching kernel, modules and package state |
| `@home` | `/home` | never | personal files are never part of a restore |
| `@log` | `/var/log` | no | logs survive a restore, so you can still read why something broke |
| `@restore` | `/var/lib/nfua-restore/snapshots` | holds them | read-only snapshots of `@` live outside `@`, so restoring `@` never deletes points; the same path the ext4 engine uses |
| `@swap` | `/swap` | no | only when the user picks a swap file (no copy-on-write, never snapshotted); the default swap is zram |

- **No `@cache`:** Debian-style systems keep debconf's database in `/var/cache/debconf`, which
  must roll back with dpkg's state; apt's downloaded packages are shared extents in snapshots and
  Disk Cleanup removes them.
- **Mount options:** `noatime,compress=zstd:1` (free-space cache v2, async discard and SSD
  mode are kernel defaults). GRUB 2.14 reads zstd btrfs.
- **Encryption:** LUKS2 with a PBKDF2 key slot, so GRUB can unlock it and `/boot` stays inside
  `@` (GRUB cannot read Argon2 slots). Checked in QEMU at M2.
- The GRUB entry "NFUA OS: restore points" ships in nfua-restore's package (`/etc/grub.d/`).

### Restore method (agreed with nfua-restore, 2026-11-20; the same text is in its README)

The layout above and these rules are agreed between this installer and the restore engine.

- **Root by name:** fstab mounts `/` with `subvol=@` and GRUB boots `rootflags=subvol=@`, never
  `subvolid=`. The engine refuses a root mounted by `subvolid=`. The installer writes it that
  way (Calamares' fstab step, normalized after install if needed) and the M2 install test checks
  both fstab and grub.cfg.
- **A point** is `btrfs subvolume snapshot -r / /var/lib/nfua-restore/snapshots/<id>` (read-only,
  inside `@restore`). Making a point mounts nothing; only a restore mounts the top level
  (subvolid 5) at `/run/nfua-restore/top`, as root.
- **A restore** (at the next boot): the old `@` moves into `@restore` as the undo point
  (`@restore/<undo-id>`, read-only, type "Undo", pruned like the other points); the new `@` is a
  writable snapshot of `@restore/<id>`. There is no top-level `@old-<time>`. GRUB needs no change
  because it boots `@` by name; the ESP only holds shim, GRUB and a stub config pointing at
  `@/boot/grub`, which stays valid.
- **Carried from the old `@` into the new one:** the restore index and results in
  `/var/lib/nfua-restore` (outside `snapshots/`), the restore system's own files,
  `/boot/grub/grubenv`, and GRUB's module folders (they must match the GRUB on the ESP). Kernels,
  initrds and `grub.cfg` roll back with dpkg and debconf.
- **Nested subvolumes** inside `@` (container engines, machines, portables) are recorded with each
  point (`nfua-restore --scan` lists them). At a restore they are moved into the new `@`, so
  container data is kept.

## 9. Licences

- **NFUA code:** The Unlicense (`LICENSE` in every repo, this one included; DEP-5
  `debian/copyright` per package from `nfua-shell --copyright`).
- **NFUA art** (icons, logo, wallpapers, boot splash, installer slideshow, cursors): CC0 1.0,
  with `PROVENANCE.md` + `SHA256SUMS` in `nfua-icons` and the "made with AI assistance"
  disclosure in its README.
- **Third-party:** every archive package keeps its `/usr/share/doc/<package>/copyright`.
  Calamares is GPL-3 (live session only). The NVIDIA ISO carries NVIDIA's non-free user-space
  driver (archive "restricted"; NVIDIA's licence allows redistributing it unmodified; its text is
  read before the first release). Firmware comes from `linux-firmware` (redistributable).
  `intel-media-va-driver-non-free` comes from multiverse (redistributable binary parts; its
  copyright file is read before the first release, like the NVIDIA licence).
  Fonts: OFL, Apache, MIT, LGPL, GPL with font exception. gpu-screen-recorder: GPL-3 (extras).
  `7zip-rar` and `unrar` (wave B2) are multiverse: redistributable, not free software (the RAR
  decompression licence); `steam-devices` is udev rules only. Flatpak's pre-enabled remote ships no
  application: each app a user installs from it carries its own licence.
- **ISO root:** `README.txt` (what NFUA OS is, "based on Ubuntu", checksums, how to write a USB
  stick), `LICENSES/` (Unlicense, CC0 1.0, where the per-package copyright files are),
  `SOURCES.txt`.
- **Source for GPL / LGPL binaries:** proposal: every release gets a matching **sources bundle**
  (the source packages of exactly the versions in the ISO manifest, from the same archive
  snapshot), published next to the ISO. It meets the source offer without relying on any other
  site. Several GB; decision 13.9.
- **Ubuntu's marks:** the Ubuntu name and logos do not appear in NFUA OS's interface or art
  (boot splash, GRUB, wallpapers, installer, os-release name); "based on Ubuntu" is stated as a
  plain fact in README.txt and Settings › About. `os-release` (`nfua-release`, through a
  `dpkg-divert` of the base-files copy): `NAME="NFUA OS"`, `ID=nfuaos`,
  `ID_LIKE="ubuntu debian"`, `VERSION_CODENAME=resolute`, `UBUNTU_CODENAME=resolute`, so
  tools that look for the Ubuntu base keep working. Canonical's IP policy is read before the
  first public release (not legal advice; the user decides).

## 10. Testing

- **QEMU with KVM and `-display none`:** no window anywhere, not even a hidden X server. The
  VM's screen is read with QMP `screendump` into the test's folder; the serial console is logged.
  Input reaches the VM only through QMP input events (never the host's input tools).
- **Matrix:** BIOS (SeaBIOS), UEFI (OVMF), UEFI + Secure Boot (OVMF secure-boot code with the
  standard key store) × std VGA / virtio-gpu / QXL × 1366×768, 1920×1080, 3840×2160.
- **Tests:** boot to the live desktop (screenshot + shell processes up, read over the serial
  console); Calamares install driven by QMP clicks, each page checked by a screenshot; first
  boot of the installed disk (login screen, then Welcome); btrfs layout and fstab options;
  Secure Boot install boots; live-only packages gone; gates fail on planted fakes.
- **Host safety:** user-mode networking only (no bridge, no tap), no host devices passed in,
  disk images only in `build/`, each VM stopped by its pid, nothing on the host's screen.
  Writing a real USB stick is the user's step (instructions in README.txt); a build or test
  never writes to a device.
- **Before a release (and after any change to the installer, the image hooks or `repos.toml`):**
  the slow suites `tests/slow.sh` (quick ISO + live boots BIOS / UEFI / Secure Boot, about 15 min)
  and `tests/installs.sh` (quick ISO + full install, first boot and layout check under UEFI, Secure
  Boot and BIOS, about 40 min; it checks the defaults step's log, `MODULES=dep` and the kernel line),
  for both variants when the NVIDIA ISO exists (M4; the inspect step prints the installed NVIDIA
  packages and `gpu-driver.record`). The fast suite (`tests/all.sh`) covers the
  steps with stand-ins only (the gpudriver step: `GpuDriver`, hook 77: `NvidiaLists`).
- **Through the shell harness:** an `iso` row in apps.toml (coordinator): fast suite = pipeline
  and gate unit tests; slow suite = ISO build + QEMU boot (marked slow).

## 11. Milestones

| | Done when |
|---|---|
| **M0 design** | this README; section 13 decided by the user 2026-11-20; btrfs layout agreed with nfua-restore |
| **M1 base ISO** | rootless toolchain; base Xfce image without NFUA apps; casper ISO boots BIOS, UEFI and Secure Boot in QEMU to a desktop; gates B and C work (gate A comes with the first NFUA sources, M3) |
| **M2 installer** | Calamares config + branding; install to btrfs in QEMU; installed system boots; live-only packages gone. Done when `tests/installs.sh` passes under UEFI, Secure Boot and BIOS |
| **M3 NFUA desktop** | NFUA packages built from pinned commits (needs section 12's library and app parts); the live session looks like the real desktop; Welcome at first sign-in |
| **M4 NVIDIA** | the NVIDIA ISO boots live with the driver (virtual GPU: package and module checks; real hardware: the user's test) and installs |
| **M5 release candidate** | brand / personal / licence 0, manifest, sources bundle, SHA256SUMS + signature, README.txt; the user decides about publishing |

## 12. Needs from other projects (routed by the coordinator)

- **Library (`nfua_common`):** an installed layout: when it runs from `dist-packages`,
  `apps.folder()` / the apps folder lookup find apps in `/usr/lib/nfua/<app>` (dev checkouts
  keep working); the fresh-user scale default (today 200 % with no scale file) comes from the
  screen; confirm the "finding the library" lines fall back to the installed package when the
  dev folder does not exist.
- **Every app:** a staged install for packaging, e.g. `install.py --system --destdir DIR`:
  writes only under DIR in the `/usr` layout of 4.3 (code, launcher, desktop files, autostart in
  `/etc/xdg/autostart`, root helper + D-Bus + polkit files) and nothing into a home folder;
  per-user first-run setup moves into the app's first start or into Welcome.
- **Shell tools:** `--copyright` per package (exists); the release brand / licence check usable
  on an exported tree; an `iso` row in apps.toml.
- **Restore:** layout and restore method agreed 2026-11-20 (section 8); its GRUB entry ships in
  its package.
- **Welcome:** stay hidden in the live session (`boot=casper` on the kernel command line); start
  the keyboard step from the system default the installer wrote.
- **Login screen / Lock screen:** live session (autologin, no lock); the greeter works from a
  fresh LightDM config.
- **Power Options:** does the distro need `xfce4-power-manager` installed as the power-key
  fallback?
- **Studio:** the default preset for a fresh user (the live session's look).
- **App Installer / Settings › Update:** the NFUA apt repo client and key (`nfua-apt-source`),
  when the user sets up the repo.
- **Device Manager drivers:** the NVIDIA 580 path for older cards after install.
- **Art (the user):** logo variant for boot splash, installer and GRUB background; wallpaper;
  slideshow pictures, all by slot.

## 13. Decisions (the user, 2026-11-20)

1. **Build tool on the host:** mmdebstrap's one `.deb`, fetched with `apt-get download` (checked
   against the host's signed package lists) and unpacked into `build/tools`; nothing is installed
   on the host. Up to about 2-3 GB of archive packages per variant into `build/cache`. Downloads
   only from the Ubuntu archive / `snapshot.ubuntu.com`, plus Mozilla's apt repository for
   Firefox.
2. **`build/`** is a link to a folder in the user's cache folder (outside the apps folder), so
   backups that copy the apps folder carry only the link; it also holds `CACHEDIR.TAG`.
3. **Web browser:** Firefox from Mozilla's own apt repository (Ubuntu's `firefox` package
   installs a snap, and the image has no snapd).
4. **Media player:** mpv.
5. **Extras:** Game Mode, Performance Presets and Overlay preinstalled; Voice Commands +
   Dictation offered in Welcome (speech model download).
6. **Languages on the ISO:** English + Ukrainian; others added at install when online.
7. **Default cursors:** NFUA cursors.
8. **Disk encryption:** offered, off by default.
9. **Version and names:** NFUA OS 1.0, files `nfua-os-1.0-amd64.iso` and
   `nfua-os-nvidia-1.0-amd64.iso`; editions from the branding guide later.
10. **Sources bundle with each release:** yes.
11. **Flatpak / snap:** no snap. Flatpak: changed by the user on 2026-11-27 (wave B2, M-26): installed,
    with its main remote pre-enabled system-wide (section 4.1); App Installer can use it at once.
