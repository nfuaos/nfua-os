# nfua-backgrounds

The NFUA OS wallpapers and user avatars as a distro package (`nfua-backgrounds`, milestones M3 & M5):
five original procedural 4K (3840x2160) dark wallpapers, sources in `artwork/` (PNG), packaged as
4:4:4 JPEG (no chroma subsampling) in `/usr/share/backgrounds/nfua/`, plus the default user avatar
and 7 selectable gallery portraits in `avatars/` (PNG), packaged in `/usr/share/nfua/avatars/` and
`/usr/share/pixmaps/nfua-default-avatar.png`.

| file | default for |
|---|---|
| nfua-midnight-silk-4k | the desktop |
| nfua-crimson-chevron-4k | the sign-in screen and the lock screen |
| nfua-ember-ridge-4k, nfua-emerald-blade-4k, nfua-amethyst-eclipse-4k | choices |
| avatars/default/nfua-default-avatar{,-48,-64,-96,-128,-256,-512}.png | default user avatar (`/usr/share/nfua/avatars/` + `/usr/share/pixmaps/nfua-default-avatar.png`) |
| avatars/gallery/nfua-avatar-*.png | selectable account gallery portraits (`/usr/share/nfua/avatars/gallery/`) |

The defaults are set by the packages that show the pictures (nfua-desktop, nfua-greeter,
nfua-lockscreen, nfua-accounts); this package only installs the files and changes no setting.

## The package stage

    python3 install.py --system --destdir DIR

converts every `artwork/<name>.png` into `DIR/usr/share/backgrounds/nfua/<name>.jpg` (mode 644)
with PIL (python3-pil at stage time): quality 96, subsampling 0 (4:4:4), optimised Huffman tables,
baseline, no EXIF / ICC / comment segment, and stages the PNG avatars from `avatars/default/` and
`avatars/gallery/` into `DIR/usr/share/nfua/avatars/`, `DIR/usr/share/nfua/avatars/gallery/`, and
`DIR/usr/share/pixmaps/nfua-default-avatar.png` (mode 644). The same sources give the same bytes on
every stage (with the same libjpeg). A wallpaper source that is not 3840x2160 RGB or an avatar PNG
that does not match its expected size/mode is refused. It writes nothing outside DIR and nothing in
a home folder. Wallpaper sizes (2026-11-28): 0.68 to 0.80 MB each, 3.77 MB for all five (the PNG
sources are 28 MB).

There is no user install: `install.py` without `--system` (also `--undo`, `--status`) prints the
usage line and exits 2. The package description is `packaging/package.toml` (architecture all,
no Depends).

## Tests

    bash tests/all.sh

No screen, no bus: the K2 check of `packaging/package.toml`, then `tests/system_stage.py` stages
twice through `nfua_common.testing.stage` (fresh HOME, clean environment, real /usr, /etc and
home install folders checked unchanged) and reads every JPEG and PNG back: one per source,
3840x2160 4:4:4 baseline q96 JPEGs with no metadata segments, close to source, sane size; all 14
avatar PNGs + `/usr/share/pixmaps/nfua-default-avatar.png` matching source dimensions and sha256
digests; deterministic across stages; plus the exit-2 usage of the user modes and refusal of wrong
sources.

Art: CC0 1.0; code: Unlicense (LICENSE). Plan: `notes/briefs/nfua-m3-plan.md`, user decision 2026-11-28 / M5 2026-11-29.
