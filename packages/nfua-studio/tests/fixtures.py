"""A stand-in world for the tests, all inside the test's own throwaway HOME: an <apps> folder with
stand-in manifests (and a stand-in shell folder with apps.toml + legacy rows), test pictures
drawn here (plain shapes, never real icons), and the real user files watched for changes.

    w = fixtures.World()          # sets $NFUA_APPS_DIR, $NFUA_ASSETS_DIR, $NFUA_ICONS_FILE ...
    w.pic("good.svg") ...
    w.real_unchanged()            # [] when the real user's icon files were not touched
"""
import json
import os
import pwd
import stat
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
from nfua_studio import wire   # noqa: E402,F401
if os.environ.get("NFUA_HARNESS") in ("offscreen", "noscreen"):
    from nfua_common.testing import offscreen   # noqa: E402
    offscreen.setup(app="nfua-studio")          # throwaway HOME + XDG folders, before any Qt import


def guard_home():
    """The test must run with a throwaway HOME (never the real one)."""
    from nfua_common import automation
    real = pwd.getpwuid(os.getuid()).pw_dir
    home = os.path.realpath(os.path.expanduser("~"))
    if home == os.path.realpath(real):
        sys.exit("FAIL the test runs with the real HOME (use the harness)")
    for k in automation.keys():
        del os.environ[k]
    return home


SVG_GOOD = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">'
            '<rect x="4" y="4" width="24" height="24" fill="currentColor"/></svg>')
SVG_COLOUR = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
              '<rect x="3" y="3" width="13" height="26" fill="#e81123"/>'
              '<rect x="16" y="3" width="13" height="26" fill="#107c10"/></svg>')
SVG_SCRIPT = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><script>alert(1)</script>'
              '<rect x="4" y="4" width="24" height="24"/></svg>')
SVG_NOVIEW = ('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20">'
              '<rect x="2" y="2" width="36" height="16" fill="#202020"/></svg>')
SVG_ENTITY = ('<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]>'
              '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><text>&a;</text></svg>')


DEFAULT_KEYS = ('{"height": cli.Int(40, 24, 96, "bar height"), "colour": cli.Text("#202020", "colour"), '
                '"lock": cli.Bool(True, "locked"), "items": cli.ReadOnly([], "a list", "lists")}')


def manifest(app, slots):
    return {"format": 1, "app": app, "root": "..", "slots": slots}


def slot(sid, where, sizes, tint=False, fallback=None, current=None, origin="ours"):
    return {"id": sid, "where": where, "sizes": sizes, "current": current, "origin": origin,
            "source": None, "fallback": fallback, "tint": tint}


class World:
    def __init__(self, base=None):
        self.home = guard_home()
        self.base = base or os.path.join(self.home, "world")
        self.apps = os.path.join(self.base, "apps")
        self.pics = os.path.join(self.base, "pics")
        self.temp_root = os.path.join(self.base, "choosing")       # like $NFUA_ASSETS_DIR while choosing
        os.makedirs(self.pics, exist_ok=True)
        os.makedirs(self.temp_root, exist_ok=True)
        os.environ["NFUA_APPS_DIR"] = self.apps
        os.environ["NFUA_ASSETS_DIR"] = self.temp_root
        os.environ["NFUA_ICONS_FILE"] = os.path.join(self.home, ".config", "nfua", "shell", "icons.json")
        real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
        os.environ["PATH"] = os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep)
                                             if d and not os.path.realpath(d).startswith(real + os.sep))
        self.real = self._real_files()
        self.real_before = {p: self._sig(p) for p in self.real}
        self.make_apps()

    # ------------------------------------------------------------ real files (must not change)
    def _real_files(self):
        real = pwd.getpwuid(os.getuid()).pw_dir
        out = []
        for root in (os.path.join(real, ".config"), os.path.join(real, ".local", "share"), os.path.join(real, ".local", "state")):
            try:
                names = os.listdir(root)
            except OSError:
                continue
            for n in names:
                d = os.path.join(root, n)
                if os.path.isdir(d) and (n == "nfua" or os.path.isfile(os.path.join(d, "theme.json"))):
                    out += [os.path.join(d, "icons.json"), os.path.join(d, "shell", "icons.json"),
                            os.path.join(d, "studio")]
        return sorted(set(out))

    @staticmethod
    def _sig(p):
        try:
            st = os.stat(p)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def real_unchanged(self):
        return [p for p in self.real if self._sig(p) != self.real_before[p]]

    # ------------------------------------------------------------ stand-in apps
    def write(self, rel, data):
        p = os.path.join(self.apps, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data, indent=1))
        return p

    def make_apps(self):
        self.write("nfua-shell/apps.toml",
                   '[[app]]\nid = "alpha"\nname = "Alpha"\ndir = "nfua-alpha"\nkind = "resident"\n\n'
                   '[[app]]\nid = "calc"\nname = "Calc"\ndir = "nfua-calc"\nkind = "ondemand"\n')
        self.write("nfua-shell/legacy-names.txt", "folder     nfua-alpha     oldalpha\n")
        self.write("nfua-alpha/assets/slots.json", manifest("alpha", [
            slot("alpha.app", "the alpha window icon", [16, 24, 32, 48], fallback="fluent:paint_brush"),
            slot("alpha.glyph", "a small glyph in the alpha bar", [16, 20], tint=True),
        ]))
        self.write("oldalpha/assets/slots.json", manifest("alpha", [slot("alpha.old", "old copy", [16])]))
        self.write("nfua-calc/assets/slots.json", manifest("calc", [
            slot("calc.app", "calculator window icon", [16, 32], fallback="fluent:calculator"),
            slot("calc.menu", "menu button", [16], tint=True, current="icons/menu.svg", origin="unknown"),
            slot("calc.old", "old third-party picture", [16], current="icons/old.svg", origin=__import__(
                "nfua_common.assets", fromlist=["ORIGINS"]).ORIGINS[1]),
        ]))
        self.write("nfua-calc/icons/menu.svg", SVG_GOOD)
        self.write("nfua-calc/icons/old.svg", SVG_COLOUR)
        self.write("nfua-calc-dev/assets/slots.json", manifest("calc", [slot("calc.dev", "dev copy", [16])]))
        self.write("nfua-zeta/assets/slots.json", manifest("zeta", [slot("zeta.thing", "an unknown app's thing", [24])]))
        self.write("nfua-broken/assets/slots.json", "{ not json")
        self.write("nfua-noicons/README.md", "no manifest here\n")
        bindir = os.path.join(self.base, "bin")
        os.makedirs(bindir, exist_ok=True)
        self.shell_log = os.path.join(self.base, "shell-calls.txt")
        sh = os.path.join(bindir, "nfua-shell")
        with open(sh, "w") as f:
            f.write('#!/bin/sh\necho "$@" >> "%s"\n' % self.shell_log)
        os.chmod(sh, 0o755)
        os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")

    STANDIN_KEYS = {
        "taskbar": '{"edge": cli.Word("bottom", ("bottom", "top", "left", "right")), '
                   '"size": cli.Word("normal", ("small", "normal", "large")), "height": cli.Int(40, 24, 200), '
                   '"tasks.gap": cli.Int(2, 0, 100), "accent": cli.Bool(False), ' +
                   ", ".join('"colors.%s": cli.Custom(None, colour_or_null)' % c for c in (
                       "background", "edge", "hover", "pressed", "running", "running_line", "active",
                       "active_line", "text", "accent", "flyout")) + '}',
        "frames": '{"title_height": cli.Int(60, 40, 120), "border": cli.Int(2, 1, 8), '
                  '"border_color": cli.Text("#4c4e51"), "title_active": cli.Text("#000000"), '
                  '"title_inactive": cli.Text("#2a2a2a"), "text_active": cli.Text("#ffffff"), '
                  '"text_inactive": cli.Text("#aaaaaa"), "close_hover": cli.Text("#c42b1c"), '
                  '"close_pressed": cli.Text("#b93427"), '
                  '"title_alignment": cli.Word("left", ("left", "center", "right")), '
                  '"accent_border": cli.Bool(False), "accent_color": cli.Text("#0078d7"), '
                  '"button_style": cli.Word("current", ("current", "flat", "outline")), '
                  '"corner_radius": cli.Int(0, 0, 12), "title_font": cli.Text("role:ui"), '
                  '"title_font_size": cli.Int(9, 6, 24), "title_font_bold": cli.Bool(True)}',
        "alttab": '{"thumb_height": cli.Int(180, 48, 400)}',
        "notes": '{"panel_width": cli.Int(396, 320, 640), "tile_columns": cli.Int(4, 3, 5), '
                 '"tile_height": cli.Int(58, 44, 84), "accent_tiles": cli.Bool(True), '
                 '"toast_corner": cli.Word("auto", ("auto", "bottom-right", "top-right", "bottom-left", "top-left")), '
                 '"toast_ms": cli.Int(5000, 0, 60000)}',
        "startmenu": '{"left_theme": cli.Word("follow", ("follow", "light", "dark", "black")), '
                     '"width": cli.Int(407, 360, 1000), "right_width": cli.Int(151, 120, 320), '
                     '"height": cli.Int(443, 380, 1400), "row_height": cli.Int(30, 20, 64), '
                     '"icon_size": cli.Int(24, 16, 48), "font_px": cli.Int(13, 9, 24), '
                     '"font_role": cli.Word("ui", ("ui", "mono", "serif", "symbol"))}',
    }

    DESKTOP_KEYS = ('{"wallpaper.mode": cli.Custom("", one_of("", "picture", "color", "slideshow")), '
                    '"wallpaper.style": cli.Word("fill", ("fill", "fit", "stretch", "center", "tile", "span")), '
                    '"wallpaper.image": cli.Custom("", file_or_empty), '
                    '"wallpaper.color": cli.Custom("#000000", colour_or_null), '
                    '"icon_size": cli.Int(48, 8, 512), "label.font": cli.Text("Sans"), '
                    '"label.shadow": cli.Bool(True), "label.lines": cli.Int(2, 1, 5)}')

    def make_desktop_app(self, wallpaper=None):
        """A stand-in desktop with the real one's look hooks (--status "settings", multi-key --set,
        settings stored as {"wallpaper": {...}} like its config.json). Returns its settings file."""
        cfg = self.make_hook_app("nfua-desktop", keys=self.DESKTOP_KEYS)
        os.makedirs(os.path.dirname(cfg), exist_ok=True)
        with open(cfg, "w") as f:
            json.dump({"wallpaper": wallpaper or {"image": "", "style": "fill", "color": "#203040"}}, f)
        return cfg

    def make_desktop_standins(self, wallpaper=None):
        """Stand-ins named like the real look apps (taskbar, frames, task switcher, Start menu,
        desktop), on this test's PATH only. Returns {part: settings file}."""
        out = {}
        for part, app in (("taskbar", "nfua-taskbar"), ("frames", "nfua-frames"), ("alttab", "nfua-alttab"),
                          ("startmenu", "nfua-startmenu"), ("notes", "nfua-actioncenter")):
            out[part] = self.make_hook_app(app, keys=self.STANDIN_KEYS[part])
        out["wallpaper"] = self.make_desktop_app(wallpaper)
        out["desktop_log"] = os.path.join(self.base, "nfua-desktop-calls.txt")
        return out

    def make_hook_app(self, name, refuse_all=False, keys=None):
        """A stand-in app NAME on PATH with real nfua_common.cli hooks (no socket, a settings file in
        this HOME): height (Int 24..96), colour (Text), lock (Bool), items (ReadOnly list)."""
        bindir = os.path.join(self.base, "bin")
        cfg = os.path.join(self.home, ".config", "standins", name + ".json")
        p = os.path.join(bindir, name)
        with open(p, "w") as f:
            f.write("""#!/usr/bin/env python3
import os, sys
sys.path.insert(0, os.environ["NFUA_COMMON"])
from nfua_common import cli
def one_of(*vals):
    def parse(v):
        v = "" if v is None else str(v)
        if v not in vals:
            raise ValueError("needs one of %%s" %% ", ".join(vals))
        return v
    return parse
def file_or_empty(v):
    v = "" if v is None else str(v)
    if v and not os.path.isfile(v):
        raise ValueError("no such picture: %%s" %% v)
    return v
def colour_or_null(v):
    if v is None or str(v).strip().lower() in ("null", "none", ""):
        return None
    v = str(v).strip().lower()
    if len(v) != 7 or v[0] != "#" or any(c not in "0123456789abcdef" for c in v[1:]):
        raise ValueError("needs #rrggbb or null")
    return v
KEYS = %s
if %r:
    print("refused", file=sys.stderr); sys.exit(1)
with open(%r, "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
if sys.argv[1:2] == ["--set-json"]:
    import json
    vals = json.loads(sys.argv[2])
    word = lambda v: "on" if v is True else "off" if v is False else str(v)
    sys.argv[1:] = ["--set"] + ["%%s=%%s" %% (k, word(v)) for k, v in sorted(vals.items())]
sys.exit(cli.run_hooks(sys.argv[1:], %r, KEYS, None, %r))
""" % (keys or DEFAULT_KEYS, refuse_all, os.path.join(self.base, name + "-calls.txt"), name, cfg))
        os.chmod(p, 0o755)
        return cfg

    # ------------------------------------------------------------ pictures (Qt needed for PNG)
    def text(self, rel, data):
        p = os.path.join(self.pics, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(data)
        return p

    def png(self, rel, w, h=None, fill=None, rect=None, colours=None):
        """A PNG: transparent, with RECT (x, y, w, h) painted in one colour, or two COLOURS halves,
        or FILL over the whole picture (opaque)."""
        from PyQt6.QtCore import QRect
        from PyQt6.QtGui import QColor, QImage, QPainter
        h = h or w
        img = QImage(w, h, QImage.Format.Format_ARGB32)
        img.fill(QColor(fill) if fill else QColor(0, 0, 0, 0))
        p = QPainter(img)
        if rect:
            if colours:
                x, y, rw, rh = rect
                p.fillRect(QRect(x, y, rw // 2, rh), QColor(colours[0]))
                p.fillRect(QRect(x + rw // 2, y, rw - rw // 2, rh), QColor(colours[1]))
            else:
                p.fillRect(QRect(*rect), QColor("#303030"))
        p.end()
        out = os.path.join(self.pics, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        img.save(out, "PNG")
        return out

    def make_pictures(self):
        P = {}
        P["good.svg"] = self.text("good.svg", SVG_GOOD)
        P["colour.svg"] = self.text("colour.svg", SVG_COLOUR)
        P["script.svg"] = self.text("script.svg", SVG_SCRIPT)
        P["noview.svg"] = self.text("noview.svg", SVG_NOVIEW)
        P["entity.svg"] = self.text("entity.svg", SVG_ENTITY)
        P["broken.svg"] = self.text("broken.svg", "<svg")
        P["photo.jpg"] = self.text("photo.jpg", "not really a jpeg")
        P["wide.png"] = self.png("wide.png", 64, 32, rect=(4, 4, 56, 24))
        P["opaque.png"] = self.png("opaque.png", 96, fill="#ffffff", rect=(8, 8, 80, 80))
        P["edge.png"] = self.png("edge.png", 96, rect=(0, 0, 96, 96))
        P["empty.png"] = self.png("empty.png", 32)
        P["small.png"] = self.png("small.png", 24, rect=(2, 2, 20, 20))
        P["twocol.png"] = self.png("twocol.png", 96, rect=(6, 6, 84, 84), colours=("#e81123", "#107c10"))
        for z in (16, 20, 24, 32, 40, 48, 64, 96):
            self.png("MySet/png-full/star_%d.png" % z, z, rect=(1, 1, z - 2, z - 2))
        self.text("MySet/svg/star.svg", SVG_GOOD)
        self.text("MySet/svg-tintable/star.svg", SVG_GOOD)
        self.text("MySet/svg/moon.svg", SVG_COLOUR)
        for z in (16, 32):
            self.png("plain/dot_%d.png" % z, z, rect=(1, 1, z - 2, z - 2))
        self.text("plain/ring.svg", SVG_GOOD)
        P["set_star"] = os.path.join(self.pics, "MySet", "svg", "star.svg")
        P["plain_dot"] = os.path.join(self.pics, "plain", "dot_32.png")
        self.P = P
        return P


def is_link(p):
    try:
        return stat.S_ISLNK(os.lstat(p).st_mode)
    except OSError:
        return False
