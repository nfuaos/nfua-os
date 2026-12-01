"""A fake package world for the tests: W/root (fake root with standin/world.json and the apt lists folder),
W/home (throwaway HOME), stand-in tools first on PATH. Nothing here touches the real system.
# nfua-harness: exempt (imported by the tests)

    fx = fixture.build(W); fx.env(); fx.world(); fx.set(**changes); fx.calls(); fx.deb(name, version)"""

import json
import os
import shutil
import subprocess
import time

HERE = os.path.dirname(os.path.realpath(__file__))
STANDINS = os.path.join(HERE, "standins")


def pkg(installed=None, candidate=None, summary="", **kw):
    d = {"installed": installed, "candidate": candidate, "summary": summary,
         "description": kw.pop("description", "A test package.\n.\nIt does nothing at all."),
         "depends": [], "conflicts": [], "size": 120000, "isize": 400, "section": "misc"}
    d.update(kw)
    return d


WORLD = {
    "packages": {
        # installed, updates waiting
        "coreutils": pkg("9.4-1", "9.4-1", "basic file, shell and text manipulation utilities", essential=True),
        "python3": pkg("3.14.0-1", "3.14.0-1", "interactive high-level object-oriented language"),
        "libfoo1": pkg("1.0-1", "1.1-1", "foo library", security=True, auto=True),
        "foo-tools": pkg("1.0-1", "1.1-1", "tools for foo", depends=["libfoo1"]),
        "barview": pkg("2.0-1", "2.1-1", "picture viewer", new_depends=["libbar-extra"]),
        "libbar-extra": pkg(None, "2.1-1", "extra codecs for barview", auto=True),
        "heldpkg": pkg("5.0-1", "5.1-1", "a package the user holds", held=True),
        "phasedpkg": pkg("1.0-1", "1.0-2", "rolled out step by step", phased=True),
        # installed, current
        "oldlib": pkg("0.5-1", "0.5-1", "a library nothing needs any more", auto=True),
        "mediaplayer": pkg("4.0-1", "4.0-1", "plays every video file", depends=["libmedia"],
                           homepage="https://player.example.invalid"),
        "libmedia": pkg("4.0-1", "4.0-1", "media decoding library", auto=True),
        "editor-classic": pkg("1.0-1", "1.0-1", "the classic text editor"),
        # not installed
        "streamstudio": pkg(None, "30.0-1", "recorder and streamer for live video", depends=["libstream0"],
                            description="Record and stream your screen.\n.\nScenes, sources and filters.",
                            homepage="https://stream.example.invalid", size=6000000, isize=20000),
        "libstream0": pkg(None, "30.0-1", "streaming library", size=900000, isize=3000),
        "editor-new": pkg(None, "2.0-1", "a newer text editor", conflicts=["editor-classic"]),
        "snapbrowser": pkg(None, "1:1snap1-1", "web browser (wrapper)", snap=True, size=60000, isize=200),
        "gamelauncher": pkg(None, "0.5-1", "launcher for games", section="games"),
        "extra-codec": pkg(None, "1.0-1", "an extra codec only Components & Extras installs"),
        "flatpak": pkg(None, "1.16.6-1", "application deployment framework for desktop apps"),
    },
    "pending": {},
    "slow": 0,
    "patches": "ok",
}

FLATPAK = {"remotes": {}, "installed": {}, "catalog": {
    "org.example.Painter": {"name": "Painter", "desc": "paint pictures", "version": "2.0",
                            "metadata": "[Application]\nname=org.example.Painter\n\n[Context]\nshared=network;ipc;\n"
                                        "sockets=x11;wayland;pulseaudio;\ndevices=dri;\n"
                                        "filesystems=xdg-pictures;home;\n"},
    "org.example.Notes": {"name": "Notes", "desc": "write notes", "version": "1.1",
                          "metadata": "[Application]\nname=org.example.Notes\n"},
}}

ALTERNATIVES = {"format": 1, "items": {
    "studio": {"kind": "package", "package": "streamstudio"},
    "gone": {"kind": "package", "package": "no-such-package"},
    "flat": {"kind": "package", "package": "flat-only-app", "flatpak": "org.example.Painter"},
    "webedit": {"kind": "web", "title": "Web Editor", "about": "an editor in the browser", "url": "https://web.example.invalid/",
                "price": "free", "categories": "Graphics;"},
    "paidweb": {"kind": "web", "title": "Paid Web Editor", "about": "needs a plan", "url": "https://paid.example.invalid/app",
                "price": "paid"},
    "maker": {"kind": "maker", "title": "Maker Studio", "about": "native, from the maker", "price": "free",
              "url": "https://maker.example.invalid/download", "howto": "Pick the Linux build there, then run it."},
    "fonts": {"kind": "entry", "entry": "core-fonts"}},
    "names": [
        {"title": "Pixelshop", "names": ["pixelshop", "pixel shop"],
         "alternatives": ["studio", "gone", "flat", "webedit", "paidweb", "maker"]},
        {"title": "Studio", "names": ["streamstudio"], "alternatives": ["webedit"]},
        {"title": "Core fonts", "names": ["corefont", "core fonts"], "text": "These fonts come as one package:",
         "alternatives": ["fonts"]}]}

FEATURED = {"format": 1, "curated": [
    {"id": "core-fonts", "title": "Core test fonts", "subtitle": "Test fonts (not free: downloaded at install)",
     "package": "fonts-core-installer", "component": "multiverse",
     "note": "The package downloads the fonts while it is set up and asks for its licence first.",
     "expect": {"folder": "/usr/share/fonts/truetype/corefonts-test", "glob": "*.ttf", "min": 10},
     "failed": "The fonts could not be downloaded (network or mirror problem). Nothing else was changed."}],
    "categories": [
    {"id": "video", "name": "Video and streaming", "packages": ["streamstudio", "mediaplayer", "snapbrowser",
                                                                "no-such-app"]},
    {"id": "games", "name": "Games", "packages": ["gamelauncher"]},
]}


PROGRAMS = {"format": 1, "programs": [
    {"id": "streampro", "title": "Stream Studio", "names": ["stream studio", "streampro", "obsidian stream"],
     "publisher": "Stream Project", "about": "record and stream", "route": {"via": "archive", "package": "streamstudio"}},
    {"id": "painter", "title": "Painter", "names": ["painter", "paint pro"], "publisher": "Example Org",
     "about": "paint pictures", "route": {"via": "flathub", "id": "org.example.Painter"}},
    {"id": "chatter", "title": "Chatter", "names": ["chatter", "chat app"], "publisher": "Chatter Inc.",
     "about": "voice and text chat", "route": {"via": "deb", "url": "https://localhost:1/dl/chatter",
                                               "hosts": ["localhost"], "package": "chatter", "digest": None,
                                               "source": "It does not add an update source."}}]}

GAMING = {"format": 1, "sections": [
    {"id": "launchers", "name": "Launchers & stores", "programs": ["streampro", "painter"]},
    {"id": "voice", "name": "Voice & remote play", "programs": ["chatter"]}]}

# a tiny DEP-11 file like the archive's (apps, an add-on, a font, quoting, a cached icon)
DEP11 = """---
File: DEP-11
Version: '1.0'
Origin: standin-main
MediaBaseUrl: https://appstream.example.invalid/media
---
Type: desktop-application
ID: org.example.streamstudio.desktop
Package: streamstudio
Name:
  C: Stream Studio
  de: Stream-Studio
Summary:
  C: 'Record and stream: scenes, sources and filters'
Description:
  C: >-
    <p>Record and stream your screen.</p>
Categories:
- AudioVideo
Icon:
  cached:
  - name: streamstudio_org.example.streamstudio.png
    width: 64
    height: 64
  stock: streamstudio
Launchable:
  desktop-id:
  - org.example.streamstudio.desktop
---
Type: desktop-application
ID: mediaplayer.desktop
Package: mediaplayer
Name:
  C: "Media Player"
Summary:
  C: Plays every video file
---
Type: addon
ID: libbar-extra.addon
Package: libbar-extra
Extends:
- barview.desktop
Name:
  C: Bar extra codecs
Summary:
  C: Codecs
---
Type: console-application
ID: editor-new
Package: editor-new
Name:
  C: New Editor
Summary:
  C: A newer text editor
"""
def _png(size=64):
    """A plain square test icon (a blue tile with a lighter centre), built here."""
    import struct
    import zlib
    rows = b""
    for y in range(size):
        rows += b"\0" + b"".join(bytes((90, 170, 255, 255)) if size // 4 <= x < 3 * size // 4 and
                                 size // 4 <= y < 3 * size // 4 else bytes((20, 90, 200, 255)) for x in range(size))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


PNG = _png()


class Fixture:
    def __init__(self, folder):
        self.folder = folder
        self.root = os.path.join(folder, "root")
        self.home = os.path.join(folder, "home")
        self.log = os.path.join(folder, "standin.log")
        os.makedirs(os.path.join(self.root, "standin"), exist_ok=True)
        lists = os.path.join(self.root, "var", "lib", "apt", "lists")
        os.makedirs(lists, exist_ok=True)
        with open(os.path.join(lists, "standin_Packages"), "w") as f:
            f.write("first\n")
        old = time.time() - 3 * 86400
        os.utime(os.path.join(lists, "standin_Packages"), (old, old))
        os.makedirs(self.home, exist_ok=True)
        self.apps = os.path.join(folder, "apps")
        self.extras = os.path.join(folder, "extras.json")
        make_extras(self)
        with open(os.path.join(self.root, "standin", "flatpak.json"), "w") as f:
            json.dump(FLATPAK, f, indent=1)
        self.alternatives = os.path.join(folder, "alternatives.json")
        with open(self.alternatives, "w") as f:
            json.dump(ALTERNATIVES, f)
        self.featured = os.path.join(folder, "featured.json")
        with open(self.featured, "w") as f:
            json.dump(FEATURED, f)
        self.programs = os.path.join(folder, "programs.json")
        self.set_programs(PROGRAMS)
        self.hwsetup = make_hwsetup(folder)
        self.gaming = os.path.join(folder, "gaming.json")
        with open(self.gaming, "w") as f:
            json.dump(GAMING, f)
        import gzip
        dep = os.path.join(lists, "standin_dists_x_main_dep11_Components-amd64.yml.gz")
        with gzip.open(dep, "wt", encoding="utf-8") as f:
            f.write(DEP11)
        os.utime(dep, (old, old))
        icons = os.path.join(self.root, "var", "lib", "swcatalog", "icons", "standin-main", "64x64")
        os.makedirs(icons, exist_ok=True)
        with open(os.path.join(icons, "streamstudio_org.example.streamstudio.png"), "wb") as f:
            f.write(PNG)
        self.reset()

    def hwsetup_calls(self):
        """The argv lists the stand-in Hardware setup was run with (one JSON line each)."""
        try:
            with open(os.path.join(self.hwsetup, "calls.jsonl")) as f:
                return [json.loads(l) for l in f if l.strip()]
        except OSError:
            return []

    def set_programs(self, data):
        with open(self.programs, "w") as f:
            json.dump(data, f)

    def reset(self, **changes):
        w = json.loads(json.dumps(WORLD))
        w.update(changes)
        self._write(w)

    def _write(self, w):
        with open(os.path.join(self.root, "standin", "world.json"), "w") as f:
            json.dump(w, f, indent=1)

    def world(self):
        with open(os.path.join(self.root, "standin", "world.json")) as f:
            return json.load(f)

    def set(self, **changes):
        w = self.world()
        w.update(changes)
        self._write(w)

    def pkgs(self):
        return self.world()["packages"]

    def calls(self, cmd=None):
        try:
            with open(self.log) as f:
                rows = [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []
        return [r for r in rows if cmd is None or r["cmd"] == cmd]

    def env(self, **extra):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_CONFIG_HOME", "XDG_STATE_HOME",
                                                                        "XDG_DATA_HOME", "XDG_CACHE_HOME",
                                                                        "CLAUDE", "ANTIGRAVITY_", "AGY_"))}
        e.update({"PATH": STANDINS + ":" + os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home,
                  "NFUA_INSTALL_ROOT": self.root, "STANDIN_LOG": self.log, "NFUA_INSTALL_FEATURED": self.featured,
                  "NFUA_APPS_DIR": self.apps, "NFUA_INSTALL_EXTRAS": self.extras,
                  "NFUA_INSTALL_ALTERNATIVES": self.alternatives,
                  "NFUA_INSTALL_PROGRAMS": self.programs,
                  "NFUA_INSTALL_GAMING": self.gaming, "NFUA_INSTALL_APP_BROWSER": "chromium-standin",
                  "NFUA_INSTALL_HWSETUP": self.hwsetup})
        e.update(extra)
        return e

    def apply_env(self, **extra):
        for k in [k for k in os.environ if k.startswith(("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME",
                                                           "XDG_CACHE_HOME"))]:
            del os.environ[k]
        os.environ.update(self.env(**extra))

    def deb(self, package, version, depends="", name=None, arch="all"):
        """A real (tiny) .deb built with dpkg-deb in the test folder."""
        src = os.path.join(self.folder, "debsrc-%s-%s" % (package, version))
        shutil.rmtree(src, ignore_errors=True)
        os.makedirs(os.path.join(src, "DEBIAN"))
        os.makedirs(os.path.join(src, "usr", "share", "doc", package))
        with open(os.path.join(src, "DEBIAN", "control"), "w") as f:
            f.write("Package: %s\nVersion: %s\nArchitecture: %s\nMaintainer: Test <t@example.invalid>\n%s"
                    "Description: test package %s\n A file made by the tests.\n" %
                    (package, version, arch, "Depends: %s\n" % depends if depends else "", package))
        with open(os.path.join(src, "usr", "share", "doc", package, "README"), "w") as f:
            f.write("test\n")
        out = os.path.join(self.folder, name or "%s_%s_%s.deb" % (package, version, arch))
        subprocess.run(["dpkg-deb", "--build", "--root-owner-group", src, out], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out



HWSETUP_STANDIN = r"""import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "claude": sorted(k for k in os.environ if k.startswith("CLAUDE"))}) + "\n")
print("stand-in hardware setup: %s" % " ".join(sys.argv[1:]))
rc = os.path.join(here, "exit-code")
sys.exit(int(open(rc).read()) if os.path.exists(rc) else 0)
"""


def make_hwsetup(folder):
    """A stand-in Hardware setup folder: its install.py records every call and exits with exit-code (0)."""
    d = os.path.join(folder, "hwsetup-standin")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "install.py"), "w") as f:
        f.write(HWSETUP_STANDIN)
    return d

def build(folder):
    return Fixture(folder)


def fake_elf(update=""):
    """A minimal 64-bit ELF with a .upd_info section and the AppImage type-2 mark (never runnable)."""
    import struct
    upd = update.encode().ljust(1024, b"\0")
    shstr = b"\0.upd_info\0.shstrtab\0"
    data_off = 64
    upd_off, str_off = data_off, data_off + len(upd)
    shoff = str_off + len(shstr)
    head = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"AI\x02" + b"\0" * 5
    head += struct.pack("<HHIQQQIHHHHHH", 2, 0x3E, 1, 0, 0, shoff, 0, 64, 0, 0, 64, 3, 2)
    sh = b"\0" * 64
    sh += struct.pack("<IIQQQQIIQQ", 1, 1, 0, 0, upd_off, len(upd), 0, 0, 1, 0)
    sh += struct.pack("<IIQQQQIIQQ", 11, 3, 0, 0, str_off, len(shstr), 0, 0, 1, 0)
    return head + upd + shstr + sh


def make_png(size, rgb):
    """A real one-colour RGB PNG (zlib + crc from the standard library)."""
    import struct
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    row = b"\0" + bytes(rgb) * size
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(row * size)) + chunk(b"IEND", b""))


def appimage(fx, name, version, update="", icon="png", file_name=None):
    """A fake AppImage in the test folder: fake ELF + a real squashfs (mksquashfs) with a .desktop file, an icon
    reached through a .DirIcon link, and an AppRun that would leave a mark if anything ever ran it."""
    src = os.path.join(fx.folder, "appsrc-%s-%s" % (name, version))
    shutil.rmtree(src, ignore_errors=True)
    os.makedirs(os.path.join(src, "usr", "share", "icons"))
    low = name.lower()
    with open(os.path.join(src, low + ".desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=%s\nComment=a test app called %s\nExec=AppRun\n"
                "Icon=%s\nCategories=Utility;\nX-AppImage-Version=%s\n" % (name, name, low, version))
    with open(os.path.join(src, "AppRun"), "w") as f:
        f.write("#!/bin/sh\ntouch %s\n" % os.path.join(fx.folder, "APPRUN-WAS-RUN"))
    os.chmod(os.path.join(src, "AppRun"), 0o755)
    if icon == "png":
        png = make_png(16, (0x22, 0x88, 0xdd))
        with open(os.path.join(src, "usr", "share", "icons", low + ".png"), "wb") as f:
            f.write(png)
        os.symlink("usr/share/icons/%s.png" % low, os.path.join(src, ".DirIcon"))
    sq = os.path.join(fx.folder, "sq-%s-%s.squashfs" % (name, version))
    if os.path.exists(sq):
        os.unlink(sq)
    subprocess.run(["mksquashfs", src, sq, "-quiet", "-no-progress", "-all-root", "-noappend"], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = os.path.join(fx.folder, file_name or "%s-%s-x86_64.AppImage" % (name, version))
    with open(out, "wb") as f:
        f.write(fake_elf(update))
        with open(sq, "rb") as g:
            f.write(g.read())
    os.chmod(out, 0o755)
    return out


def zsync_source(fx, url, path):
    """The stand-in zsync answers `url` with a copy of `path`."""
    p = os.path.join(fx.root, "standin", "zsync.json")
    try:
        with open(p) as f:
            m = json.load(f)
    except (OSError, ValueError):
        m = {}
    m[url] = path
    with open(p, "w") as f:
        json.dump(m, f)


def trashed(fx):
    d = os.path.join(fx.home, ".local", "share", "Trash", "files")
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def remove(folder):
    """The test's own temporary folder, nothing else (prefix and place are checked)."""
    import tempfile
    real = os.path.realpath(folder)
    if os.path.dirname(real) == os.path.realpath(tempfile.gettempdir()) and \
            os.path.basename(real).startswith("nfua-install-"):
        shutil.rmtree(real, ignore_errors=True)


MODULE_INSTALL = """#!/usr/bin/env python3
import os, sys
cmd = os.path.join(os.environ["HOME"], ".local", "bin", "%(name)s")
if sys.argv[1:] == ["--undo"]:
    os.path.exists(cmd) and os.unlink(cmd)
    print("removed " + cmd)
else:
    os.makedirs(os.path.dirname(cmd), exist_ok=True)
    open(cmd, "w").write("#!/bin/sh\\necho %(name)s\\n")
    os.chmod(cmd, 0o755)
    print("installed " + cmd)
"""
SCRIPT = """#!/bin/bash
M="$HOME/.local/share/%(name)s.built"
case "${1:-}" in
  --status) [ -f "$M" ]; exit $?;;
  --pinned) exit %(pinned)d;;
  --undo) rm -f "$M"; echo "undone"; exit 0;;
  "") [ %(pinned)d = 0 ] || { echo "not pinned"; exit 1; }; mkdir -p "$(dirname "$M")"; echo built > "$M"; echo "built %(name)s"; exit %(rc)d;;
esac
exit 2
"""


def make_extras(fx):
    """Fake NFUA modules in fx.apps (found through $NFUA_APPS_DIR) and a test extras catalog."""
    for name in ("nfua-fakeoverlay", "nfua-fakegame"):
        d = os.path.join(fx.apps, name)
        os.makedirs(os.path.join(d, "tools"), exist_ok=True)
        with open(os.path.join(d, "install.py"), "w") as f:
            f.write(MODULE_INSTALL % {"name": name})
        for script, pinned, rc in (("tools/rec-build.sh", 0, 0), ("tools/unpinned-build.sh", 3, 0),
                                   ("tools/broken-build.sh", 0, 4)):
            with open(os.path.join(d, script), "w") as f:
                f.write(SCRIPT % {"name": name + "-" + os.path.basename(script), "pinned": pinned, "rc": rc})
    data = {"format": 1, "components": [
        {"id": "overlay", "name": "Fake overlay", "about": "a test module",
         "steps": [{"kind": "module", "module": "nfua-fakeoverlay"}]},
        {"id": "rec", "name": "Fake recorder", "requires": ["overlay"], "about": "apt + script",
         "steps": [{"kind": "apt", "packages": ["libstream0"]},
                   {"kind": "script", "module": "nfua-fakeoverlay", "script": "tools/rec-build.sh"}]},
        {"id": "unpinned", "name": "Not pinned", "about": "a script that is not ready",
         "steps": [{"kind": "apt", "packages": ["gamelauncher"]},
                   {"kind": "script", "module": "nfua-fakeoverlay", "script": "tools/unpinned-build.sh",
                    "ready": "--pinned", "not_ready": "its source is not pinned yet"}]},
        {"id": "broken", "name": "Broken build", "about": "a script that fails",
         "steps": [{"kind": "script", "module": "nfua-fakegame", "script": "tools/broken-build.sh"}]},
        {"id": "codec", "name": "Fake game part", "about": "apt + module",
         "steps": [{"kind": "apt", "packages": ["extra-codec"]}, {"kind": "module", "module": "nfua-fakegame"}]},
        {"id": "missing", "name": "Missing module", "about": "no such folder",
         "steps": [{"kind": "module", "module": "nfua-nothere"}]},
        {"id": "escape", "name": "Escaping script", "about": "a path out of its folder",
         "steps": [{"kind": "script", "module": "nfua-fakegame", "script": "../nfua-fakeoverlay/tools/rec-build.sh"}]},
    ], "bundles": [
        {"id": "streamer", "name": "Fake streamer", "about": "bundle", "parts": ["apt:streamstudio", "rec"],
         "guide": ["Open the studio.", "Add the game capture."]},
    ]}
    with open(fx.extras, "w") as f:
        json.dump(data, f, indent=1)
