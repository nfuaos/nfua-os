#!/usr/bin/env python3
"""The package stage of nfua-backgrounds (`install.py --system --destdir DIR`, contract K1).
The Unlicense: see LICENSE.

  1. nfua_common.testing.stage: python3 -I -B install.py --system --destdir DIR with a fresh, empty
     HOME and a clean environment (as the ISO pipeline runs it): exit 0, nothing in HOME, the real
     /usr, /etc (and the staged target folders) and the home's install folders unchanged, the
     layout lint clean (architecture all), nothing staged outside the wallpaper/avatar/pixmap paths.
  2. Every JPEG, read back: one per artwork/*.png with the same name, 3840x2160, three components
     each sampled 1x1 (4:4:4, from the frame header itself), baseline, the quantisation tables of
     quality 96, no EXIF / ICC / comment segment, close to its source pixels, a sane file size.
  3. Every avatar PNG, read back: all 7 default avatar sizes in /usr/share/nfua/avatars/,
     /usr/share/pixmaps/nfua-default-avatar.png, and all 7 gallery portraits in
     /usr/share/nfua/avatars/gallery/, matching their repo sources byte for byte and expected sizes.
  4. Deterministic: a second stage gives the same bytes for every file.
  5. No user install: a plain run, --undo and --status exit 2 with the usage line and write nothing;
     --system without --destdir exits 2; a source of the wrong size or mode is refused.
"""
import hashlib
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
if os.environ.get("NFUA_COMMON") and os.environ["NFUA_COMMON"] not in sys.path:
    sys.path.insert(1, os.environ["NFUA_COMMON"])        # tests/all.sh exports the library folder
from PIL import Image  # noqa: E402
from nfua_common.testing import stage  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402
import install  # noqa: E402

t = Checks("nfua-backgrounds system stage")
INSTALL = os.path.join(HERE, "install.py")
TARGET = "/usr/share/backgrounds/nfua"
AVATAR_TARGET = "/usr/share/nfua/avatars"
AVATAR_GALLERY_TARGET = "/usr/share/nfua/avatars/gallery"
PIXMAP_TARGET = "/usr/share/pixmaps/nfua-default-avatar.png"
NAMES = sorted(n[:-4] for n in os.listdir(os.path.join(HERE, "artwork")) if n.endswith(".png"))
DEFAULT_AVATARS = (
    ("nfua-default-avatar.png", (512, 512)),
    ("nfua-default-avatar-48.png", (48, 48)),
    ("nfua-default-avatar-64.png", (64, 64)),
    ("nfua-default-avatar-96.png", (96, 96)),
    ("nfua-default-avatar-128.png", (128, 128)),
    ("nfua-default-avatar-256.png", (256, 256)),
    ("nfua-default-avatar-512.png", (512, 512)),
)
GALLERY_AVATARS = (
    "nfua-avatar-dragon.png",
    "nfua-avatar-fox.png",
    "nfua-avatar-hooded.png",
    "nfua-avatar-phantom.png",
    "nfua-avatar-pilot.png",
    "nfua-avatar-ronin.png",
    "nfua-avatar-wolf.png",
)
WORK = tempfile.mkdtemp(prefix="nfua-backgrounds-test-")
APP_MARKERS = {0xE1: "APP1 (EXIF / XMP)", 0xE2: "APP2 (ICC)", 0xFE: "COM (comment)"}


def segments(data):
    """[(marker, payload)] of a JPEG up to the start of scan (SOS included, without its scan data)."""
    if data[:2] != b"\xff\xd8":
        return None
    out, i = [], 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        m = data[i + 1]
        if m == 0xFF:                      # fill byte
            i += 1
            continue
        n = struct.unpack(">H", data[i + 2:i + 4])[0]
        out.append((m, data[i + 4:i + 2 + n]))
        if m == 0xDA:
            break
        i += 2 + n
    return out


def frame(segs):
    """(marker, width, height, [(component id, h, v)]) from the frame header (SOFn)."""
    for m, p in segs:
        if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w, nc = struct.unpack(">HHB", p[1:6])
            comps = [(p[6 + 3 * k], p[7 + 3 * k] >> 4, p[7 + 3 * k] & 15) for k in range(nc)]
            return m, w, h, comps
    return None


def q96_tables():
    """The quantisation tables PIL / libjpeg make for quality 96 (a small picture of the test's own)."""
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (40, 20, 60)).save(buf, "JPEG", quality=96, subsampling=0)
    with Image.open(io.BytesIO(buf.getvalue())) as im:
        return {k: list(v) for k, v in im.quantization.items()}


def digests(run):
    out = {}
    for rel in run.files:
        with open(os.path.join(run.dest, rel), "rb") as f:
            out[rel] = hashlib.sha256(f.read()).hexdigest()
    return out


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def check_avatar_file(staged_path, source_path, expected_size, label):
    t.ok(os.path.isfile(staged_path), "%s: staged file exists" % label, staged_path)
    t.eq(sha256_file(staged_path), sha256_file(source_path), "%s: matches source bytes" % label)
    with Image.open(staged_path) as im:
        t.ok(im.format == "PNG" and im.size == expected_size and im.mode in ("RGB", "RGBA"),
             "%s: PNG %dx%d %s" % (label, expected_size[0], expected_size[1], im.mode),
             (im.format, im.size, im.mode))


def stage_part():
    wallpaper_must = ["%s/%s.jpg" % (TARGET, n) for n in NAMES]
    default_must = ["%s/%s" % (AVATAR_TARGET, n) for n, _sz in DEFAULT_AVATARS]
    gallery_must = ["%s/%s" % (AVATAR_GALLERY_TARGET, n) for n in GALLERY_AVATARS]
    must = sorted(wallpaper_must + default_must + gallery_must + [PIXMAP_TARGET])
    t.eq(len(NAMES), 5, "five source pictures in artwork/", NAMES)
    predicted = [TARGET, os.path.dirname(TARGET), AVATAR_TARGET, AVATAR_GALLERY_TARGET,
                 os.path.dirname(PIXMAP_TARGET)] + must
    run1 = stage.run(INSTALL, predicted=predicted)
    run2 = None
    try:
        stage.check(t, run1, arch="all", must=must, allow_warnings=False)
        t.eq(sorted(run1.staged), must, "staged exactly the expected wallpapers and avatars, nothing else")
        t.eq(sorted(os.listdir(run1.dest)), ["usr"], "DESTDIR holds only usr/ (no scratch, no etc/)")
        modes = {p: oct(os.stat(os.path.join(run1.dest, p)).st_mode & 0o7777) for p in run1.files}
        t.ok(all(m == "0o644" for m in modes.values()), "every staged file is a plain 644 file", modes)
        q96 = q96_tables()
        total = 0
        for n in NAMES:
            p = os.path.join(run1.dest, TARGET.lstrip("/"), n + ".jpg")
            with open(p, "rb") as f:
                data = f.read()
            total += len(data)
            segs = segments(data) or []
            fr = frame(segs)
            t.ok(fr is not None and fr[0] == 0xC0, "%s: a baseline JPEG (SOF0)" % n, fr and hex(fr[0]))
            t.ok(fr is not None and fr[1:3] == (3840, 2160), "%s: 3840x2160 in the frame header" % n, fr and fr[1:3])
            t.ok(fr is not None and len(fr[3]) == 3 and all(c[1:] == (1, 1) for c in fr[3]),
                 "%s: 4:4:4 (three components, every one sampled 1x1)" % n, fr and fr[3])
            bad = [APP_MARKERS[m] for m, _p in segs if m in APP_MARKERS]
            t.eq(bad, [], "%s: no EXIF, ICC or comment segment" % n)
            with Image.open(io.BytesIO(data)) as im:
                t.ok(im.format == "JPEG" and im.size == (3840, 2160) and im.mode == "RGB",
                     "%s: PIL reads it as a 3840x2160 RGB JPEG" % n, (im.format, im.size, im.mode))
                tables = {k: list(v) for k, v in im.quantization.items()}
                t.eq(tables, q96, "%s: the quantisation tables of quality 96" % n)
                got = im.convert("RGB").resize((480, 270), Image.BOX)
            with Image.open(os.path.join(HERE, "artwork", n + ".png")) as src:
                want = src.convert("RGB").resize((480, 270), Image.BOX)
            diff = [abs(a - b) for a, b in zip(got.tobytes(), want.tobytes())]
            mean = sum(diff) / len(diff)
            t.ok(mean < 1.0 and max(diff) < 16, "%s: the same picture as its source (mean difference %.3f, "
                 "largest %d of 255 on a box-filtered copy)" % (n, mean, max(diff)), (mean, max(diff)))
            t.ok(300_000 < len(data) < 2_000_000, "%s: %d bytes (between 0.3 and 2 MB)" % (n, len(data)), len(data))
            print("size %s.jpg %d" % (n, len(data)))
        t.ok(total < 5_000_000, "all five together %d bytes (under 5 MB)" % total, total)
        for name, expected_size in DEFAULT_AVATARS:
            check_avatar_file(
                os.path.join(run1.dest, AVATAR_TARGET.lstrip("/"), name),
                os.path.join(HERE, "avatars", "default", name),
                expected_size,
                "default/" + name,
            )
        check_avatar_file(
            os.path.join(run1.dest, PIXMAP_TARGET.lstrip("/")),
            os.path.join(HERE, "avatars", "default", "nfua-default-avatar.png"),
            (512, 512),
            "pixmaps/nfua-default-avatar.png",
        )
        for name in GALLERY_AVATARS:
            check_avatar_file(
                os.path.join(run1.dest, AVATAR_GALLERY_TARGET.lstrip("/"), name),
                os.path.join(HERE, "avatars", "gallery", name),
                (256, 256),
                "gallery/" + name,
            )
        run2 = stage.run(INSTALL)
        t.eq(run2.rc, 0, "a second stage exits 0", run2.err[-300:])
        t.eq(digests(run2), digests(run1), "deterministic: the second stage gives the same bytes for every file")
    finally:
        run1.cleanup()
        if run2:
            run2.cleanup()


def plain(args, home):
    env = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": home,
           "XDG_CONFIG_HOME": os.path.join(home, ".config"), "XDG_DATA_HOME": os.path.join(home, ".local", "share")}
    if os.environ.get("NFUA_COMMON"):
        env["NFUA_COMMON"] = os.environ["NFUA_COMMON"]
    return subprocess.run([sys.executable, "-I", "-B", INSTALL] + args, capture_output=True, text=True, env=env,
                          cwd=home, stdin=subprocess.DEVNULL, timeout=120)


def no_user_part():
    home = os.path.join(WORK, "home")
    os.makedirs(home)
    for args in ([], ["--undo"], ["--status"], ["--dry-run"]):
        r = plain(args, home)
        t.ok(r.returncode == 2 and "usage: install.py --system --destdir DIR" in r.stderr,
             "install.py %s: exit 2 with the usage line (no user install)" % (" ".join(args) or "(plain)"),
             (r.returncode, r.stdout[-200:], r.stderr[-200:]))
    r = plain(["--system"], home)
    t.eq(r.returncode, 2, "install.py --system without --destdir: exit 2", r.stderr[-200:])
    left = [os.path.join(d, n) for d, _s, names in os.walk(home) for n in names]
    t.eq(left, [], "nothing written into the HOME by those runs")


def refuse_part():
    bad = os.path.join(WORK, "bad")
    os.makedirs(bad)
    small = os.path.join(bad, "small.png")
    Image.new("RGB", (1920, 1080), (10, 10, 10)).save(small)
    grey = os.path.join(bad, "grey.png")
    Image.new("L", (3840, 2160), 10).save(grey)
    for p, what in ((small, "a 1920x1080 source"), (grey, "a greyscale source")):
        try:
            install.jpeg_bytes(p)
            t.ok(False, "%s is refused" % what)
        except SystemExit as e:
            t.ok("must be 3840x2160 RGB" in str(e), "%s is refused" % what, str(e))
    bad_avatar = os.path.join(bad, "avatar-bad-size.png")
    Image.new("RGB", (128, 128), (10, 10, 10)).save(bad_avatar)
    bad_avatar_grey = os.path.join(bad, "avatar-grey.png")
    Image.new("L", (256, 256), 10).save(bad_avatar_grey)
    bad_avatar_jpg = os.path.join(bad, "avatar.jpg")
    Image.new("RGB", (256, 256), (10, 10, 10)).save(bad_avatar_jpg, "JPEG")
    bad_avatar_trunc = os.path.join(bad, "avatar-trunc.png")
    with open(os.path.join(HERE, "avatars", "default", "nfua-default-avatar-48.png"), "rb") as f:
        raw_png = f.read()
    with open(bad_avatar_trunc, "wb") as f:
        f.write(raw_png[:-20])
    for p, what, expect in (
        (bad_avatar, "a wrong-sized avatar PNG", "must be PNG 256x256 RGB/RGBA"),
        (bad_avatar_grey, "a greyscale avatar PNG", "must be PNG 256x256 RGB/RGBA"),
        (bad_avatar_jpg, "a JPEG avatar source", "must be PNG 256x256 RGB/RGBA"),
    ):
        try:
            install.png_bytes(p, (256, 256))
            t.ok(False, "%s is refused" % what)
        except SystemExit as e:
            t.ok(expect in str(e), "%s is refused" % what, str(e))
    try:
        install.png_bytes(bad_avatar_trunc, (48, 48))
        t.ok(False, "a truncated avatar PNG is refused")
    except SystemExit as e:
        t.ok("corrupt or unreadable" in str(e), "a truncated avatar PNG is refused", str(e))
    t.eq([n for n, _p in install.sources(bad)],
         ["avatar-bad-size", "avatar-grey", "avatar-trunc", "grey", "small"],
         "sources(): the .png files sorted by name")


def source_manifest_part():
    avatars_dir = os.path.join(HERE, "avatars")
    manifest = os.path.join(avatars_dir, "SOURCE.txt")
    t.ok(os.path.isfile(manifest), "avatars/SOURCE.txt exists", manifest)
    expected = sorted(
        ["default/%s" % n for n, _sz in DEFAULT_AVATARS] +
        ["gallery/%s" % n for n in GALLERY_AVATARS]
    )
    actual_on_disk = sorted(
        os.path.relpath(os.path.join(d, n), avatars_dir)
        for d, _dirs, names in os.walk(avatars_dir)
        for n in names if n.endswith(".png")
    )
    t.eq(actual_on_disk, expected, "avatars/ holds exactly the 14 expected PNGs")
    recorded = {}
    dups = []
    with open(manifest, encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("  ", 1)
            if len(parts) == 2 and len(parts[0]) == 64 and all(c in "0123456789abcdef" for c in parts[0]):
                digest, rel = parts
                if rel in recorded:
                    dups.append(rel)
                recorded[rel] = digest
    t.eq(dups, [], "avatars/SOURCE.txt has no duplicate entries")
    t.eq(sorted(recorded), expected, "avatars/SOURCE.txt lists all 14 avatar PNGs")
    for rel in expected:
        t.eq(recorded.get(rel), sha256_file(os.path.join(avatars_dir, rel)),
             "avatars/SOURCE.txt sha256 matches %s" % rel)
    r = subprocess.run(["sha256sum", "-c", "SOURCE.txt"], cwd=avatars_dir,
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30)
    t.eq(r.returncode, 0, "sha256sum -c avatars/SOURCE.txt exits 0", r.stdout + r.stderr)


t.section(stage_part, "stage")
t.section(source_manifest_part, "avatars manifest")
t.section(no_user_part, "no user install")
t.section(refuse_part, "sources")
real = os.path.realpath(WORK)
if os.path.basename(real).startswith("nfua-backgrounds-test-") and \
        os.path.dirname(real) == os.path.realpath(tempfile.gettempdir()):
    shutil.rmtree(real, ignore_errors=True)
sys.exit(t.finish())
