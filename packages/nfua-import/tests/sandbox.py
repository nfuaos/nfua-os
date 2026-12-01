"""A fenced fake world: the home of 'jdoe' (Pictures, Videos), a stand-in GVfs with an Android
phone (MTP), an iPhone (AFC, can be locked), a camera (gphoto2), a memory card (udisks, file://)
and a plain USB stick without DCIM; the stand-in `gio` (fake_gio.py) and notify-send.
Every write of the program is fenced into this folder ($NFUA_IMPORT_FENCE).

The real files this program could touch are fingerprinted before and checked after."""
import hashlib
import json
import os
import pwd
import shutil
import stat
import struct
import sys
import tempfile
import time
import urllib.parse

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
REAL_FILES = [os.path.join(REAL_HOME, ".config", "nfua", "import"),
              os.path.join(REAL_HOME, ".local", "state", "nfua", "import")]
REAL_DIRS = [os.path.join(REAL_HOME, "Pictures"), os.path.join(REAL_HOME, "Videos")]

PIXEL = "mtp://Google_Pixel_7_ABC123/"
IPHONE = "afc://00008110-001A2B3C4D5E801E/"
IPHONE_DOCS = "afc://00008110-001A2B3C4D5E801E:3/"           # "Documents on ..." (app documents)
IPHONE_PTP = "gphoto2://Apple_Inc._iPhone_00008110001A2B3C4D5E801E/"   # PTP serial = UDID without dash
CAMERA = "gphoto2://Canon_Inc._Canon_EOS_R6/"
CARD_UUID = "1A2B-3C4D"


def fingerprint():
    out = {}
    for p in REAL_FILES:
        if os.path.isdir(p):
            for r, _d, fs in os.walk(p):
                for f in fs:
                    q = os.path.join(r, f)
                    try:
                        with open(q, "rb") as fh:
                            out[q] = hashlib.sha1(fh.read()).hexdigest()
                    except OSError:
                        out[q] = "?"
        else:
            out[p] = os.path.lexists(p)
    for d in REAL_DIRS:                         # names only: these can be huge
        try:
            out[d] = sorted(os.listdir(d))
        except OSError:
            out[d] = None
    return out


def tiff_date(when):
    """A little-endian TIFF block: IFD0 -> EXIF IFD with DateTimeOriginal."""
    d = time.strftime("%Y:%m:%d %H:%M:%S", time.localtime(when)).encode() + b"\x00"
    t = b"II*\x00" + struct.pack("<I", 8)
    t += struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1, 26) + struct.pack("<I", 0)
    t += struct.pack("<H", 1) + struct.pack("<HHII", 0x9003, 2, len(d), 44) + struct.pack("<I", 0)
    return t + d


def jpeg(when=None, body=None, seed=b""):
    """A JPEG-looking file with an EXIF date (when given); `body` a real JPEG to put it in."""
    app1 = b""
    if when:
        payload = b"Exif\x00\x00" + tiff_date(when)
        app1 = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    if body:
        return body[:2] + app1 + body[2:]
    return b"\xff\xd8" + app1 + b"\xff\xdb" + hashlib.sha256(seed or os.urandom(8)).digest() * 40 + b"\xff\xd9"


def heic(when, seed):
    """HEIC-looking bytes: an ftyp box and, later, an Exif item with the TIFF block."""
    return (b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64 + b"\x00\x00\x00\x06Exif\x00\x00"
            + tiff_date(when) + hashlib.sha256(seed).digest() * 50)


def mp4(when, seed):
    secs = int(when) + 2082844800
    mvhd = b"mvhd" + b"\x00\x00\x00\x00" + struct.pack(">II", secs, secs) + b"\x00" * 80
    moov = struct.pack(">I", 8 + 4 + len(mvhd)) + b"moov" + struct.pack(">I", 4 + len(mvhd)) + mvhd
    mdat = hashlib.sha256(seed).digest() * 64
    return struct.pack(">I", 16) + b"ftypisom" + b"\x00" * 4 + struct.pack(">I", 8 + len(mdat)) + b"mdat" + mdat + moov


def write(p, data, mtime=None):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)
    if mtime:
        os.utime(p, (mtime, mtime))


def T(y, mo, d, h=12, mi=0, s=0):
    return time.mktime((y, mo, d, h, mi, s, 0, 0, -1))


class World:
    def __init__(self, jpeg_body=None):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="nfua-import-test-"))
        r = self.root
        self.home = os.path.join(r, "home", "jdoe")
        self.gvfs = os.path.join(r, "gvfs")
        self.tree = os.path.join(self.gvfs, "tree")
        self.card = os.path.join(r, "media", "jdoe", "CARD")
        self.stick = os.path.join(r, "media", "jdoe", "STICK")
        self.log = os.path.join(r, "calls.log")
        self.body = jpeg_body
        for d in (self.home, self.gvfs, os.path.join(r, "bin"), os.path.join(r, "run"), self.stick):
            os.makedirs(d, exist_ok=True)
        os.chmod(os.path.join(r, "run"), 0o700)
        p = os.path.join(r, "bin", "notify-send")
        write(p, '#!/bin/sh\necho "notify-send $*" >> "%s"\nexit 0\n' % self.log)
        os.chmod(p, 0o755)
        p = os.path.join(r, "bin", "gio")
        write(p, '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, os.path.join(HERE, "tests", "fake_gio.py")))
        os.chmod(p, 0o755)
        write(os.path.join(self.home, ".config", "user-dirs.dirs"),
              'XDG_PICTURES_DIR="$HOME/Pictures"\nXDG_VIDEOS_DIR="$HOME/Videos"\n')
        self.pictures = os.path.join(self.home, "Pictures")
        self.videos = os.path.join(self.home, "Videos")
        os.makedirs(self.pictures)
        os.makedirs(self.videos)
        self.make_pixel()
        self.make_iphone()
        os.makedirs(os.path.join(self.tree, "gphoto2", IPHONE_PTP.split("://")[1].strip("/")), exist_ok=True)
        self.make_camera()
        self.make_card()
        write(os.path.join(self.stick, "notes.txt"), "not photos")
        self.volumes = [
            {"name": "Pixel 7", "monitor": "MTP", "activation_root": PIXEL, "mounted": True, "uri": PIXEL,
             "unix_device": "/dev/bus/usb/001/007"},
            # as GIO shows a trusted iPhone: only the documents service over AFC (the media root is
            # not listed), and the same phone over PTP with an EMPTY tree
            {"name": "Documents on Alice's iPhone", "monitor": "Afc", "activation_root": IPHONE_DOCS,
             "uuid": "00008110-001A2B3C4D5E801E", "mounted": False},
            {"name": "iPhone", "monitor": "GPhoto2", "activation_root": IPHONE_PTP, "mounted": True, "uri": IPHONE_PTP,
             "unix_device": "/dev/bus/usb/003/006"},
            {"name": "Canon EOS R6", "monitor": "GPhoto2", "activation_root": CAMERA, "mounted": True, "uri": CAMERA},
            {"name": "CARD", "monitor": "UDisks2", "uuid": CARD_UUID, "unix_device": "/dev/sdz1", "mounted": True,
             "uri": "file://" + urllib.parse.quote(self.card)},
            {"name": "STICK", "monitor": "UDisks2", "uuid": "9999-0000", "unix_device": "/dev/sdy1", "mounted": True,
             "uri": "file://" + urllib.parse.quote(self.stick)},
        ]
        self.save_volumes()
        self.set_flags()

    # ---- devices ----
    def dev_file(self, uri, rel, data, mtime):
        sch, host = uri.split("://")[0], uri.split("://")[1].strip("/")
        write(os.path.join(self.tree, sch, host, rel), data, mtime)

    def make_pixel(self):
        P, S = PIXEL, "Internal shared storage/"
        t1 = T(2026, 11, 1, 10, 15)
        self.dev_file(P, S + "DCIM/Camera/PXL_20261101_101500123.jpg", jpeg(t1, self.body, b"p1"), t1)
        self.dev_file(P, S + "DCIM/Camera/PXL_20261101_103000456.jpg", jpeg(T(2026, 11, 1, 10, 30), self.body, b"p2"),
                      T(2026, 11, 1, 10, 30))
        # a picture whose name and EXIF say nothing: the modification time counts
        self.dev_file(P, S + "DCIM/Camera/PXL_20261101_120000000.mp4", mp4(T(2026, 11, 1, 12), b"v1"), T(2026, 11, 1, 12))
        t3 = T(2026, 11, 5, 18, 0)
        self.dev_file(P, S + "DCIM/Camera/PXL_20261105_180000000.jpg", jpeg(t3, self.body, b"p3"), t3)
        self.dev_file(P, S + "Pictures/Screenshots/Screenshot_20261106-090000.png", b"\x89PNG\r\n\x1a\nshot" * 20,
                      T(2026, 11, 6, 9))
        self.dev_file(P, S + "Android/media/com.app/cache.jpg", jpeg(None, None, b"skip"), T(2026, 11, 6))
        self.dev_file(P, S + "DCIM/.thumbnails/1.jpg", jpeg(None, None, b"thumb"), T(2026, 11, 6))
        self.dev_file(P, S + "Download/readme.pdf", b"%PDF-1.4", T(2026, 11, 6))

    def make_iphone(self):
        P = IPHONE
        t = T(2026, 10, 20, 15, 0)
        self.dev_file(P, "DCIM/100APPLE/IMG_0001.HEIC", heic(t, b"i1"), t)
        self.dev_file(P, "DCIM/100APPLE/IMG_0001.MOV", mp4(t, b"i1live"), t)
        self.dev_file(P, "DCIM/100APPLE/IMG_0001.AAE", b"<plist>edit</plist>", t)
        self.dev_file(P, "DCIM/100APPLE/IMG_0002.JPG", jpeg(t + 600, self.body, b"i2"), t + 600)
        self.dev_file(P, "DCIM/100APPLE/IMG_0003.MOV", mp4(t + 1200, b"i3"), t + 1200)
        self.dev_file(P, "DCIM/100APPLE/IMG_0099.AAE", b"<plist>orphan</plist>", t)
        # the phone's own data beside DCIM: never photos to import
        self.dev_file(P, "PhotoData/Thumbnails/V2/DCIM/100APPLE/IMG_0001.JPG", jpeg(None, None, b"th"), t)
        self.dev_file(P, "Downloads/downloads.28.sqlitedb", b"db", t)
        self.dev_file(P, "Books/cover.jpg", jpeg(None, None, b"book"), t)

    def make_camera(self):
        P = CAMERA
        t = T(2026, 9, 3, 8, 0)
        self.dev_file(P, "store_00010001/DCIM/100CANON/IMG_1000.CR3", b"II*\x00\x08\x00\x00\x00raw" * 30, t)
        self.dev_file(P, "store_00010001/DCIM/100CANON/IMG_1000.JPG", jpeg(t, self.body, b"c1"), t)

    def make_card(self):
        t = T(2026, 8, 15, 14, 0)
        write(os.path.join(self.card, "DCIM", "101MSDCF", "DSC00001.JPG"), jpeg(t, self.body, b"k1"), t)
        write(os.path.join(self.card, "DCIM", "101MSDCF", "DSC00002.JPG"), jpeg(t + 60, self.body, b"k2"), t + 60)
        write(os.path.join(self.card, "PRIVATE", "M4ROOT", "CLIP", "C0001.MP4"), mp4(t + 120, b"k3"), t + 120)

    def save_volumes(self):
        with open(os.path.join(self.gvfs, "volumes.json"), "w") as f:
            json.dump(self.volumes, f, indent=1)

    def load_volumes(self):
        with open(os.path.join(self.gvfs, "volumes.json")) as f:
            self.volumes = json.load(f)
        return self.volumes

    def set_flags(self, **flags):
        with open(os.path.join(self.gvfs, "flags.json"), "w") as f:
            json.dump(flags, f)

    def iphone(self, locked=0, hide_dcim=0, mounted=None):
        self.load_volumes()
        for v in self.volumes:
            if v.get("activation_root") == IPHONE_DOCS:
                v["locked"], v["hide_dcim"] = locked, hide_dcim
                if mounted is not None:
                    v["mounted"] = mounted
        self.save_volumes()
        if mounted is False:
            try:
                os.remove(os.path.join(self.gvfs, "afc_mounted.json"))
            except OSError:
                pass

    def device_path(self, uri, rel):
        sch, host = uri.split("://")[0], uri.split("://")[1].strip("/")
        return os.path.join(self.tree, sch, host, rel)

    def gio_calls(self):
        try:
            with open(os.path.join(self.gvfs, "calls.log")) as f:
                return f.read()
        except OSError:
            return ""

    # ---- environment ----
    def env(self, **more):
        from nfua_common import automation
        r = self.root
        e = {k: v for k, v in os.environ.items()
             if not automation.is_marker(k) and not k.startswith(("NFUA_IMPORT_", "XDG_", "FAKE_"))}
        e.update(HOME=self.home, USER="jdoe", XDG_CONFIG_HOME=os.path.join(self.home, ".config"),
                 XDG_STATE_HOME=os.path.join(self.home, ".local", "state"),
                 XDG_DATA_HOME=os.path.join(self.home, ".local", "share"),
                 XDG_CACHE_HOME=os.path.join(self.home, ".cache"), XDG_RUNTIME_DIR=os.path.join(r, "run"),
                 NFUA_IMPORT_TEST="1", NFUA_IMPORT_FENCE=r, NFUA_IMPORT_GIO=os.path.join(r, "bin", "gio"),
                 NFUA_IMPORT_NOTIFY=os.path.join(r, "bin", "notify-send"), FAKE_GVFS=self.gvfs, TMPDIR=r)
        e.update({k: str(v) for k, v in more.items()})
        return e

    def apply(self, **more):
        from nfua_common import automation
        for k in [k for k in os.environ if automation.is_marker(k) or k.startswith(("NFUA_IMPORT_", "FAKE_"))]:
            del os.environ[k]
        os.environ.update(self.env(**more))

    def calls(self):
        try:
            with open(self.log) as f:
                return f.read()
        except OSError:
            return ""

    def files_under(self, d):
        out = []
        for cur, _dirs, fs in os.walk(d):
            for f in fs:
                out.append(os.path.relpath(os.path.join(cur, f), d))
        return sorted(out)

    def close(self):
        def fix(func, p, _e):
            try:
                os.chmod(os.path.dirname(p), 0o700)
                os.chmod(p, stat.S_IRWXU)
                func(p)
            except OSError:
                pass
        if "/nfua-import-test-" in self.root:
            shutil.rmtree(self.root, onexc=fix)
