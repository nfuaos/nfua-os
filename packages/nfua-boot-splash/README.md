# nfua-boot-splash

NFUA OS boot screen: a Plymouth theme (`nfua`, module **script**) with the user's NFUA logo on black
and the NFUA spinner below it, replacing bgrt (motherboard logo + the base distribution's wordmark).

## Where the theme comes from (three folders; since 2026-11-27, B2 artwork 2026-11-29)
The installed folder `/usr/share/plymouth/themes/nfua` (67 files) is put together by `install.py` from:
| repo folder | what | licence |
|---|---|---|
| `theme/nfua/` | `nfua.plymouth`, `nfua.script` | NFUA code, The Unlicense (`LICENSE`) |
| `artwork/` | the user's logo `boot-logo_{200,270,400}.png` (+ `SOURCE.txt`, `SOURCE.sha256`); 200 and 270 go in as `logo-200.png` / `logo-270.png` | NFUA art, CC0 1.0 |
| `theme/spinner/` | `throbber-0001..0060.png`, `bullet.png`, `entry.png`, `lock.png`: NFUA OS spinner and password-prompt artwork (approved B2 set, `SOURCE.sha256`) | NFUA art, CC0 1.0 (`theme/spinner/SOURCE.txt`) |

Until 2026-11-27 all 67 lay in `theme/nfua/` (the logo copies too) and the logo sources in `source/`. In M3
the folder was split by licence, and in M5 (`2026-11-29`) the earlier third-party spinner and prompt
pictures were replaced with the approved NFUA OS B2 artwork (`CC0-1.0`). Only the 2 logo pictures and the
63 spinner/prompt pictures are installed as PNGs; `theme/nfua/` and `artwork/` stay unchanged from `f625d34`.

## The logo size (Real-Hardware Polish pass, 2026-11-26)
The earlier theme (module two-step) drew the 400 x 400 picture 1:1: far too large on 1366 x 768 and
1920 x 1200 laptops, oversized on 4K. Two-step cannot scale its watermark, so the theme is now a Plymouth
script (`theme/nfua/nfua.script`):
- **Size rule** (the block between `# ---- size rule begin` / `end` in the script): logo = 13 % of the
  screen height, rounded, at least 64 px, at most 260 px. 768 lines -> 100 px, 1080 -> 140, 1200 -> 156,
  1440 -> 187, 2160 and taller -> 260 (12 %).
- **Crisp, never upscaled:** drawn from the nearest larger picture of the user's art, `logo-200.png`
  (sizes up to 200) or `logo-270.png` (201..260), byte copies of `artwork/boot-logo_200.png` /
  `boot-logo_270.png`, scaled down by Plymouth's `Image.Scale` (at most to half on the common screens).
- **Layout:** black background; logo centred at 45 % of the height, spinner (64 px frames,
  one turn in 2 s) at 75 %, as before.
- **Several screens:** the smallest screen's height decides the size, so the logo fits each; Plymouth
  gives all screens one centre, so logo and spinner sit in the middle of each. A screen plugged in during
  boot re-runs the layout (hotplug).
- **Texts, each on its own line** (the "text rule" block in the script, 2026-11-27): the boot message
  16 px below the spinner, the update progress below the message (by the message's real height, so a
  message of several lines moves it down), the update title and subtitle between the logo and the spinner
  (13 % of the height below the centre, raised on short screens so the subtitle ends 8 px above the
  spinner). Until then the message and the progress shared one Y and covered each other in the update
  modes, and on screens under about 700 lines the subtitle ran into the spinner.
- **Also drawn by the script:** the disk-encryption password prompt (lock, entry box, bullets), questions,
  boot messages, and the update modes' titles ("Installing updates...", "Do not turn off your computer",
  the progress). Not carried over from two-step: the keyboard-layout and Caps Lock indicators in the
  password prompt (the script module offers no keyboard-layout call).
- HiDPI panels where Plymouth picks device scale 2 (about 192 dpi and more, 1200+ lines) get the rule on
  the logical height, so the logo keeps its 13 %; Plymouth then doubles the picture as it does for every
  theme (slightly soft). Not verified on such a panel.
- Previews (composited with Pillow, never run on a console): `shots/preview-<W>x<H>.png`, made by
  `python3 tools/preview.py [WxH ...]`.

## Install (root part, run AS USER: the installer asks sudo itself for each step)
| Command | What |
|---|---|
| `python3 install.py --check` | the theme folder is sound (only regular PNG files + nfua.plymouth + nfua.script, signatures, sizes, every picture the script loads is there and every picture there is used) |
| `python3 install.py --system --dry-run` | every step, no root, changes nothing |
| `python3 install.py --system` | saves the current `/usr/share/plymouth/themes/nfua` (tar) and the `default.plymouth` choice to `/var/backups/nfua-boot-splash/<time>/`, replaces the theme folder as a whole (a checked private copy, staged as `.nfua-new` then moved), notes the backup in `/var/backups/nfua-boot-splash/latest` right after it is made (before the old theme is deleted, so a run that stops half-way still leaves `--undo` its backup; a second run in the same second gets its own `<time>-2` folder), makes it the `default.plymouth` alternative (priority 120), `update-initramfs -u` (about a minute) |
| `python3 install.py --system --undo [--dry-run]` | the newest backup back (the earlier theme folder, or none), the earlier default (or the alternative removed), a left-over `.nfua-new` removed, `update-initramfs -u`. `latest` is used only when it names a folder directly below `/var/backups/nfua-boot-splash` (normal form, no `..`, not a link, exists); otherwise nothing changes |
| `python3 install.py --system --status` | JSON: installed / older / not installed, the default, the newest backup, `packaged` |
| `python3 install.py --system --destdir DIR` | the package `nfua-boot-splash` (NFUA OS image, contract K1): the checked theme as `DIR/usr/share/plymouth/themes/nfua/*` (0644), nothing else; no sudo, no home folder. The package's `packaging/postinst` offers it as a `default.plymouth` choice (priority 120), `prerm` takes it back; `packaging/package.toml` (architecture all; Depends plymouth, plymouth-label) |

Refuses under sudo, from an automation session (only `--check`, `--dry-run`, `--status` there) and inside a test
harness or with a HOME that is not the account's own. Where the package owns the theme
(`/var/lib/dpkg/info/nfua-boot-splash.list` exists: NFUA OS), `--system` and `--system --undo` (also as dry
runs) refuse and change nothing: dpkg keeps that folder. The earlier root launcher for the two-step theme
stays as it was; the next root launcher calls `install.py --system` instead.

NFUA OS ISO: the image carries this theme as the package nfua-boot-splash (nfua-iso `config/repos.toml` pins
this repo; with this commit its staging is `install.py --system --destdir` (K1) instead of a copy of
`theme/`, and the package description lives here in `packaging/`; hook 35 sets the alternative before the
live initramfs is made; the installed system's initramfs is made by the installer from the same files).

## Tests
`bash tests/all.sh` (harness id `bootsplash`, see the README's apps.toml entry text below): `test_theme.py`
runs the script's own size-rule block (translated line by line to Python: no Plymouth interpreter runs
outside plymouthd) for 768 / 1080 / 1200 / 2160 and every height 200..8640 against an independent model
(no upscaling, monotonic), runs the script's text rule block the same way for every height 480..8640 (incl.
768 / 1080 / 1200 / 2160) and checks that no text overlaps another, the logo or the spinner and that it stays
on the screen, checks the pictures against `artwork/SOURCE.sha256` and `theme/spinner/SOURCE.sha256`, the
licence note of `theme/spinner` (a `Licence:` line the release check reads; none in `artwork/`), that each part
holds only its own files, that the put-together theme matches its parts (and `nfua.plymouth`, `nfua.script`, and the logo PNGs match `f625d34`), the Plymouth file, the
spinner frames, brackets / statement ends and that every API name the script calls exists in the installed
`script.so`. `test_install.py`: `install.py --system` into fake roots (`$NFUA_BOOT_SPLASH_ROOT`: files below
it, commands logged, sudo never called): fresh install + undo, a run that dies after its backup at every later step (undo
still finds that backup), a second run that dies (undo goes back to that run's backup), a tampered `latest`
(outside the folder, `..`, links, missing, not UTF-8: refused, nothing changes), this PC's case (the old two-step theme kept
in the backup and put back byte for byte), dry runs change nothing, status, a broken theme installs nothing,
every refusal, a read-only dry run on this computer; the package stage (`nfua_common.testing.stage`: a fresh
HOME and a clean environment as the image build runs it, the layout lint, exactly the 67 theme files byte for
byte, 0644, nothing outside DIR, the real system unchanged; usage errors; DIR `/` refused); a packaged theme
(the dpkg list file in the fake root: install, dry run and undo refuse, nothing changes); and install/undo flow
parity against `f625d34` (ignoring the replaced spinner PNG bytes). The suite ends by checking the real theme folder,
`default.plymouth` and the backup folder are unchanged.

## Open (the owner / coordinator)
- postinst could also `dpkg-trigger update-initramfs` (the stock themes do), so an updated theme reaches the boot
  image of an installed system at once; not added here (the image build's hooks were tested without it).

apps.toml entry (the coordinator adds it):
```
[[app]]
id = "bootsplash"
name = "Boot screen"
dir = "nfua-boot-splash"
kind = "data"              # Plymouth theme + its root installer: no process, no launcher
nfua_native = true
[[app.test]]
name = "all"
cmd = "bash tests/all.sh"
timeout = 120
```
