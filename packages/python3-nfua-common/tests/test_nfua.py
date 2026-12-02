#!/usr/bin/python3
"""0.2.0: the new parts of nfua_common: legacy (old names), paths, font roles, assets, dbus, brand.
No display, no D-Bus, everything inside a throwaway folder."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__))))
from nfua_common.testing import require_harness; require_harness()  # noqa: E402,E702
import hashlib
import io
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir   # home-scan: ok (the test's own folder under ~/.cache)
BASE = os.path.join(REAL_HOME, ".cache", "nfua-common-test")
os.makedirs(BASE, exist_ok=True)
TMP = tempfile.mkdtemp(prefix="nf-", dir=BASE)
for name, sub in (("HOME", "home"), ("XDG_CONFIG_HOME", "home/.config"), ("XDG_DATA_HOME", "home/.local/share"),
                  ("XDG_CACHE_HOME", "home/.cache"), ("XDG_STATE_HOME", "home/.local/state"), ("XDG_RUNTIME_DIR", "run")):
    os.makedirs(os.path.join(TMP, sub), exist_ok=True)
    os.environ[name] = os.path.join(TMP, sub)

from nfua_common import assets, brand, dbus, fonts, legacy, paths  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

t = Checks("nfua")
CFG = os.environ["XDG_CONFIG_HOME"]


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


class Table:
    """Use TEXT as the legacy table for a block (restores the real one)."""
    def __init__(self, text):
        self.text = text

    def __enter__(self):
        self.saved = legacy._table
        legacy._table = legacy.parse(self.text)

    def __exit__(self, *a):
        legacy._table = self.saved


# ---------------------------------------------------------------------------- legacy
def test_legacy_table():
    tb = legacy.parse("# c\nenv NEW_A OLD_A OLD_A2  # x\nconfig nfua/x oldx\nbogus a b\nenv SHORT\n")
    t.eq(tb["env"], {"NEW_A": ["OLD_A", "OLD_A2"]}, "parse: rows, comments, several old names; bad kinds and short rows skipped")
    t.eq(tb["config"], {"nfua/x": ["oldx"]}, "parse: a folder row")
    files = legacy.table_files()
    t.ok(all(os.path.basename(f) == legacy.TABLE_FILE for f in files) and files[:1] == [legacy.DATA_TABLE],
         "table_files(): the library's own data/legacy-names.txt first (0.2.28), then any package folder's", files)
    with Table("env NEW_B OLD_B\nname nfua-thing old-thing\nfolder nfua-x old-x\n"):
        t.ok(legacy.active(), "active() with a table")
        t.eq((legacy.old("env", "NEW_B"), legacy.old("env", "NOPE"), legacy.new_of("name", "old-thing"), legacy.all_names("name", "nfua-thing")),
             (["OLD_B"], [], "nfua-thing", ["nfua-thing", "old-thing"]), "old() / new_of() / all_names()")
        apps = os.path.join(TMP, "apps")
        os.makedirs(os.path.join(apps, "old-x"))
        t.eq(legacy.project_folder("nfua-x", apps), os.path.join(apps, "old-x"), "project_folder: the old folder while only it exists")
        os.makedirs(os.path.join(apps, "nfua-x"))
        t.eq(legacy.project_folder("nfua-x", apps), os.path.join(apps, "nfua-x"), "...the new one once it exists")
        t.eq(legacy.project_folder("nfua-none", apps), None, "...None when neither exists")
    t.eq(legacy.apps_dir({}), os.path.dirname(ROOT), "apps_dir(): the folder the library's checkout sits in")
    t.eq(legacy.apps_dir({"NFUA_APPS_DIR": TMP}), TMP, "...$NFUA_APPS_DIR overrides it")
    with Table(""):
        t.ok(not legacy.active(), "active() without a table (after phase 4): every function is the new-name behaviour")


def test_legacy_env():
    with Table("env NFT_X OFT_X\n"):
        e = {}
        t.eq(legacy.getenv("NFT_X", "dflt", e), "dflt", "getenv: neither set = default")
        e = {"OFT_X": "o"}
        t.eq(legacy.getenv("NFT_X", None, e), "o", "getenv: only the old name = its value")
        e = {"NFT_X": "n"}
        t.eq(legacy.getenv("NFT_X", None, e), "n", "getenv: only the new name")
        e = {"NFT_X": "n", "OFT_X": "o"}
        saved = legacy._prefer_old
        try:
            legacy.prefer_old(False)
            t.eq(legacy.getenv("NFT_X", None, e), "n", "both differ, a process on the new names: the new one wins")
            legacy.prefer_old(True)
            t.eq(legacy.getenv("NFT_X", None, e), "o", "both differ, a process that imported the alias: the old one wins")
            t.ok(legacy.hasenv("NFT_X", {"OFT_X": ""}), "hasenv: an empty old value counts as set")
            legacy.prefer_old(False)
            e = {}
            legacy.setenv("NFT_X", "v", e)
            t.eq(e, {"NFT_X": "v"}, "setenv on the new names only writes the new name (no old copy for children)")
            legacy.prefer_old(True)
            e = {}
            legacy.setenv("NFT_X", "v", e)
            t.eq(e, {"NFT_X": "v", "OFT_X": "v"}, "setenv in an alias process writes both")
            legacy.setenv("NFT_X", None, e)
            t.eq(e, {}, "setenv(None) removes both")
            e = {"OFT_X": "kept"}
            t.eq(legacy.setdefault("NFT_X", "dflt", e), "kept", "setdefault keeps a value set under the old name")
            t.eq(e, {"NFT_X": "kept", "OFT_X": "kept"}, "...and gives it to both names")
            legacy.prefer_old(False)
            e = {"NFT_X": "n", "OTHER": "1"}
            legacy.mirror_env(e)
            t.eq(e, {"NFT_X": "n", "OFT_X": "n", "OTHER": "1"}, "mirror_env: old names get the new value")
            e = {"NFT_X": "harness", "OFT_X": "given"}
            legacy.mirror_env(e, explicit={"OFT_X"})
            t.eq(e, {"NFT_X": "given", "OFT_X": "given"}, "mirror_env: a name the caller gave (--env OLD=V) wins for the group")
            t.ok(not legacy.mirroring({}) and legacy.mirroring({legacy.MIRROR: "1"}), "mirroring(): only with $NFUA_LEGACY_MIRROR=1 (or in an alias process)")
        finally:
            legacy.prefer_old(saved)
    # the snapshot of harness-mirrored groups: a test may change either name alone (os.environ)
    code = ("import os, sys; sys.path.insert(0, %r)\n"
            "from nfua_common import legacy\n"
            "legacy._table = legacy.parse('env NFT_Y OFT_Y')\n"
            "legacy._mirrored = legacy._snapshot()\n"
            "a = legacy.getenv('NFT_Y')\n"
            "os.environ.pop('NFT_Y')\n"
            "b = legacy.getenv('NFT_Y')\n"
            "os.environ['NFT_Y'] = 'dark'; os.environ['OFT_Y'] = ''\n"
            "c = legacy.getenv('NFT_Y')\n"
            "print([a, b, c])" % ROOT)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                       env=dict(os.environ, NFT_Y="dark", OFT_Y="dark"))
    t.eq(r.stdout.strip(), "['dark', None, '']", "mirrored at start: removing the new name removes the value; changing the old one alone wins", r.stderr[-300:])


# ---------------------------------------------------------------------------- paths
def test_paths():
    t.eq(paths.config_dir("taskbar"), os.path.join(CFG, "nfua", "taskbar"), "config_dir: $XDG_CONFIG_HOME/nfua/<app>")
    t.eq(paths.data_dir("eventviewer", "events.db"), os.path.join(os.environ["XDG_DATA_HOME"], "nfua", "eventviewer", "events.db"),
         "data_dir with a file part")
    t.eq(paths.cache_dir("x"), os.path.join(os.environ["XDG_CACHE_HOME"], "nfua", "x"), "cache_dir")
    t.eq(paths.state_dir("x"), os.path.join(os.environ["XDG_STATE_HOME"], "nfua", "x"), "state_dir")
    t.eq(paths.runtime_dir("x"), os.path.join(os.environ["XDG_RUNTIME_DIR"], "nfua", "x"), "runtime_dir")
    t.ok(not os.path.exists(paths.config_dir("taskbar")), "nothing is made without create=True")
    d = paths.config_dir("made", create=True)
    t.eq((os.path.isdir(d), oct(os.stat(d).st_mode & 0o777)), (True, "0o700"), "create=True makes the folder 0700")
    for bad in ("", "../x", "a/b", ".", "..", "-x", None):
        t.raises(ValueError, lambda bad=bad: paths.config_dir(bad), "bad app name %r refused" % (bad,))
    t.raises(ValueError, lambda: paths.app_dir("music", "x"), "unknown kind refused")
    env = dict(os.environ, HOME="/h")
    env.pop("XDG_CONFIG_HOME")
    t.eq(paths.config_dir("a", environ=env), "/h/.config/nfua/a", "without XDG_CONFIG_HOME: HOME/.config")


def test_migrate():
    old = os.path.join(TMP, "oldcfg", "oldapp")
    w(os.path.join(old, "settings.json"), '{"a": 1}')
    w(os.path.join(old, "sub", "deep.txt"), "deep")
    os.symlink("settings.json", os.path.join(old, "link"))
    r = paths.migrate("mig", old, now=1700000000)
    new = paths.config_dir("mig")
    t.eq((r["done"], r["why"], r["new"]), (True, "copied", new), "first start: the old folder is copied")
    t.eq((open(os.path.join(new, "settings.json")).read(), open(os.path.join(new, "sub", "deep.txt")).read(),
          os.readlink(os.path.join(new, "link"))), ('{"a": 1}', "deep", "settings.json"), "...files, sub-folders and links as they were")
    t.ok(os.path.isfile(os.path.join(old, "settings.json")), "...the old copy is kept (copy, never move)")
    t.eq(paths.migrated_from("mig"), old, ".migrated-from names the old path")
    with open(os.path.join(new, paths.MARK)) as f:
        t.eq(json.load(f)["time"], 1700000000, "...and the time")
    w(os.path.join(old, "settings.json"), '{"a": 2}')
    r = paths.migrate("mig", old)
    t.eq((r["done"], r["why"], open(os.path.join(new, "settings.json")).read()), (False, "new exists", '{"a": 1}'),
         "second start: nothing copied again (the new folder wins, later old changes stay in the old one)")
    r = paths.migrate("fresh", os.path.join(TMP, "nothing-here"))
    t.eq((r["done"], r["why"], os.path.exists(paths.config_dir("fresh"))), (False, "no old", False), "no old path: nothing made")
    f = w(os.path.join(TMP, "oldfile.conf"), "x=1")
    r = paths.migrate("onefile", f)
    t.eq((r["done"], open(os.path.join(paths.config_dir("onefile"), "oldfile.conf")).read()), (True, "x=1"),
         "an old FILE is copied into the new folder under its own name")
    r = paths.migrate("mig", paths.config_dir("mig"))
    t.eq(r["why"], "same", "old = new: nothing")
    r = paths.migrate("tilde", "~/no-such-old-thing")
    t.eq(r["old"], os.path.join(os.environ["HOME"], "no-such-old-thing"), "~ in the old path is the HOME")
    # a copy that fails leaves no half folder
    bad = os.path.join(TMP, "badold")
    w(os.path.join(bad, "ok.txt"), "1")
    w(os.path.join(bad, "secret.txt"), "2")
    os.chmod(os.path.join(bad, "secret.txt"), 0)
    try:
        if os.access(os.path.join(bad, "secret.txt"), os.R_OK):
            t.ok(True, "(a failing copy cannot be made here: the file stays readable)")
        else:
            t.raises(OSError, lambda: paths.migrate("half", bad), "a failing copy raises")
            parent = os.path.dirname(paths.config_dir("half"))
            t.eq((os.path.exists(paths.config_dir("half")), [n for n in os.listdir(parent) if ".migrating-" in n]), (False, []),
                 "...and leaves neither the new folder nor its temporary copy (the next start tries again)")
    finally:
        os.chmod(os.path.join(bad, "secret.txt"), 0o600)


def test_shell_folder_rule():
    base = os.path.join(TMP, "rulecfg")
    env = dict(os.environ, XDG_CONFIG_HOME=base)
    with Table("config nfua/shell oldshell\n"):
        t.eq(paths.shell_dir("config", env), os.path.join(base, "nfua", "shell"), "move running, neither folder: the new one (0.2.41; was the old one)")
        os.makedirs(os.path.join(base, "oldshell"))
        t.eq(paths.shell_file("theme.json", "config", env), os.path.join(base, "oldshell", "theme.json"), "only the old folder: the old one")
        os.makedirs(os.path.join(base, "nfua", "shell"))
        t.eq(paths.shell_dir("config", env), os.path.join(base, "nfua", "shell"), "the new folder exists: it wins")
    with Table(""):
        t.eq(paths.shell_dir("config", env), os.path.join(base, "nfua", "shell"), "no table: always the new folder")
        shutil.rmtree(os.path.join(base, "nfua"))
        t.eq(paths.shell_dir("config", env), os.path.join(base, "nfua", "shell"), "no table, no folder: still the new one")


# ---------------------------------------------------------------------------- font roles
def test_font_roles():
    t.eq(fonts.ROLES, ("ui", "mono", "serif", "symbol"), "the four roles")
    t.eq(fonts.FREE["mono"][0], "Noto Mono", "R19: Noto Mono is the default free monospace font")
    t.eq(fonts.FREE["mono"], ("Noto Mono", "Liberation Mono"), "R19: mono free defaults are Noto Mono then Liberation Mono")
    t.raises(ValueError, lambda: fonts.resolve("bold"), "an unknown role is refused")
    rows = [l.split("#")[0] for l in open(fonts.TWINS_FILE, encoding="utf-8") if "|" in l.split("#")[0]]
    t.ok(len(rows) >= 8 and all(fonts.twins(r.split("|")[0].strip()) for r in rows), "every row of font-twins.txt parses", len(rows))
    t.eq(fonts.twins("Arial")[0], "Liberation Sans", "Arial -> Liberation Sans first")
    t.eq((fonts.twins("Times New Roman")[0], fonts.twins("Courier New")[0], fonts.twins("Consolas")[0]),
         ("Liberation Serif", "Liberation Mono", "Cascadia Mono"), "Times New Roman, Courier New, Consolas -> their twins")
    t.eq(fonts.twins("courier new")[0], "Liberation Mono", "the lookup ignores case")
    t.eq(fonts.twins("No Such Family"), [], "no row: []")
    have = fonts.installed("Liberation Sans")
    t.ok(have, "Liberation Sans is installed here (fonts-liberation; the free default of ui)")
    t.ok(not fonts.installed("Nfua Missing Family 123"), "installed(): False for a family nobody has")
    t.eq(fonts.resolve("ui", chosen="Liberation Sans")["how"], "chosen", "a chosen family that is installed is used")
    old_twins = fonts.TWINS_FILE
    fonts.TWINS_FILE = w(os.path.join(TMP, "twins.txt"), "Nfua Missing Family 123 | Nfua Also Missing, Liberation Serif\n")
    try:
        r = fonts.resolve("ui", chosen="Nfua Missing Family 123")
        t.eq((r["family"], r["how"]), ("Liberation Serif", "twin"), "a chosen family that is missing: its first INSTALLED twin")
    finally:
        fonts.TWINS_FILE = old_twins
    r = fonts.resolve("ui", chosen="Nfua Missing Family 123")
    t.eq((r["family"], r["how"]), ("Liberation Sans", "free"), "no twin installed: the role's free default")
    r = fonts.resolve("mono", chosen="Monospace")
    t.eq(r["how"], "generic", "a generic name (Monospace) asks fontconfig", r)
    # the choice: the roles file, else the desktop's xsettings XML
    os.environ.pop(fonts.ENV_ROLES_FILE, None)
    t.eq(fonts.roles_file(), paths.shell_file("font-roles.json"), "the roles file sits in the shell folder")
    xs = os.path.join(CFG, "xfce4", "xfconf", "xfce-perchannel-xml", "xsettings.xml")
    w(xs, '<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xsettings" version="1.0">\n'
          ' <property name="Gtk" type="empty">\n  <property name="FontName" type="string" value="Liberation Serif 11"/>\n'
          ' </property>\n</channel>\n')
    t.eq(fonts.desktop_font("ui"), ("Liberation Serif", 11.0), "desktop_font: family and size from xsettings /Gtk/FontName")
    t.eq(fonts.choices()["ui"], ("Liberation Serif", "desktop"), "no roles file: the desktop's font is the choice")
    rf = w(os.path.join(TMP, "roles.json"), json.dumps({"ui": "Liberation Mono", "symbol": "DejaVu Sans"}))
    os.environ[fonts.ENV_ROLES_FILE] = rf
    try:
        c = fonts.choices()
        t.eq((c["ui"], c["symbol"], c["serif"]), (("Liberation Mono", "file"), ("DejaVu Sans", "file"), (None, None)),
             "the roles file wins; a role it does not name falls back to the desktop (none for serif)")
        t.eq(fonts.family("ui"), "Liberation Mono", "family(role) = the resolved family")
        w(rf, "not json")
        t.eq(fonts.choices()["ui"], ("Liberation Serif", "desktop"), "a broken roles file counts as missing")
    finally:
        os.environ.pop(fonts.ENV_ROLES_FILE, None)
    t.eq([r["role"] for r in fonts.role_table()], list(fonts.ROLES), "role_table(): one row per role")
    os.remove(xs)


# ---------------------------------------------------------------------------- assets
def manifest(folder, slots, app="testapp"):
    return w(os.path.join(folder, "assets", "slots.json"), json.dumps({"format": 1, "app": app, "root": "..", "slots": slots}))


def slot(sid, **kw):
    s = {"id": sid, "where": "a test", "sizes": [16, 32], "current": None, "origin": "ours",
         "source": None, "fallback": None, "tint": False}
    s.update(kw)
    return s


def test_assets_schema():
    t.eq(assets.problems({"format": 1, "app": "a", "slots": [slot("a.one")]}), [], "a good manifest has no problems")
    bad = assets.problems({"format": 2, "app": "", "slots": [slot("Bad Id"), slot("a.x"), slot("a.x"),
                           slot("a.y", origin="someone"), slot("a.z", sizes=[]), slot("a.w", fallback="file.png"),
                           slot("a.v", current="glyph:E700"), dict(slot("a.u"), colour="red")]})
    for word in ("format", "app must", "id must", "id twice", "origin must", "sizes must", "fallback must",
                 "glyph:U+XXXX", "unknown fields"):
        t.ok(any(word in b for b in bad), "problems() names: %s" % word, bad)
    t.raises(assets.ManifestError, lambda: assets.Manifest({"format": 1, "app": "a", "slots": "x"}), "Manifest() refuses a bad one")
    sh = assets.shared()
    t.ok(len(sh.order) >= 30 and all(i.startswith("symbol.") for i in sh.order), "the shared manifest: symbol slots", len(sh.order))
    tinted = {i: s for i, s in sh.slots.items() if i != "symbol.admin-shield"}
    t.ok(all(s["fallback"].startswith("fluent:") and s["tint"] for s in tinted.values()), "...each tinted with a Fluent fallback")
    t.ok(all((s["origin"] == "ours" and s["current"].startswith("ui-line/") and s["source"].startswith("System UI Line/"))
             or (s["origin"] == "ours" and s["current"].startswith("tray-net/") and s["source"].startswith("Taskbar & Tray/Tray-Net/"))
             or (s["origin"] == "free" and s["current"] is None and s["source"] is None) for s in tinted.values()),
         "0.2.13: a System UI Line picture (ours; 0.2.19: two Tray-Net ones) or no picture yet (free: the Fluent stand-in)")
    adm = sh.slot("symbol.admin-shield")
    t.eq((adm["origin"], adm["tint"], adm["sizes"], adm["source"]),
         ("ours", False, [16, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256], "shield/nfua-shield"),
         "0.2.11: symbol.admin-shield: our full-colour shield, 11 sizes")
    for z in adm["sizes"]:
        r = sh.resolve("symbol.admin-shield", z)
        t.ok(r.kind == "file" and r.path.endswith("png-full/nfua-shield_%d.png" % z), "...%d px: the exact hand-made PNG" % z, r.path)
    t.ok(sh.resolve("symbol.admin-shield", 512).path.endswith("svg/nfua-shield.svg"), "...above 256: the SVG")
    t.ok("symbol.admin-shield" in sh.slot("symbol.shield")["where"], "symbol.shield's where points to the admin shield")
    shield_dir = os.path.join(ROOT, "nfua_common", "data", "shield")
    t.ok(os.path.isfile(os.path.join(shield_dir, "LICENSE")), "the shield ships with its licence note (CC0)")
    r = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--list", assets.SHARED_FILE, "--json"], capture_output=True,
                       text=True, cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT))
    t.eq(len(json.loads(r.stdout or "[]")), len(sh.order), "--list --json of the shared manifest: every slot", r.stderr[-200:])
    t.ok(assets.problems({"format": 1, "app": "a", "root": 3, "slots": []}) and
         assets.problems({"format": 1, "app": "a", "colour": 1, "slots": []}), "a bad root / an unknown top-level field is named")


def test_assets_resolve():
    app = os.path.join(TMP, "app")
    sets = os.path.join(TMP, "sets", "Power")
    for sub, name in (("svg", "restart.svg"), ("png-full", "restart_32.png"), ("png-full", "restart_16.png"),
                      ("svg-tintable", "restart.svg"), ("png-256", "restart-256.png")):
        w(os.path.join(sets, sub, name), "x")
    w(os.path.join(app, "icons", "cur.png"), "png")
    w(os.path.join(TMP, "plain", "logo.png"), "x")
    w(os.path.join(TMP, "plain", "logo_48.png"), "x")
    mf = manifest(app, [
        slot("t.src", source=os.path.join(sets, "restart"), current="icons/cur.png"),
        slot("t.tint", source=os.path.join(sets, "restart"), tint=True),
        slot("t.cur", current="icons/cur.png"),
        slot("t.missing", current="icons/none.png", fallback="theme:go-previous"),
        slot("t.glyph", current="glyph:U+E72B", fallback="fluent:arrow_left", origin="microsoft"),
        slot("t.none", current="icons/none.png"),
        slot("t.plain", source=os.path.join(TMP, "plain", "logo")),
        slot("t.badsrc", source=os.path.join(TMP, "nowhere", "x"), current="icons/cur.png"),
    ])
    m = assets.load(mf)
    r = m.resolve("t.src", 32)
    t.eq((r.kind, r.step, r.path), ("file", "source", os.path.join(sets, "png-full", "restart_32.png")),
         "source in a concept set: png-full/<name>_<size>.png first")
    r = m.resolve("t.src", 24)
    t.eq(r.path, os.path.join(sets, "svg", "restart.svg"), "no PNG of that size: the SVG")
    t.ok(r.scalable, "...which is scalable")
    t.eq(m.resolve("t.tint", 32).path, os.path.join(sets, "svg-tintable", "restart.svg"), "a tinted slot: svg-tintable first")
    t.eq((m.resolve("t.cur", 16).step, m.resolve("t.cur", 16).path), ("current", os.path.join(app, "icons", "cur.png")),
         "no source: the current file (relative to the manifest's folder)")
    r = m.resolve("t.missing", 16)
    t.eq((r.kind, r.step, r.name), ("theme", "fallback", "go-previous"), "current file gone: the fallback (theme icon)")
    t.eq(m.resolve("t.none").kind, "none", "nothing usable: kind none (the app keeps its own drawing)")
    t.eq(m.resolve("t.plain", 48).path, os.path.join(TMP, "plain", "logo_48.png"), "a plain folder: <name>_<size>.png")
    t.eq(m.resolve("t.plain", 20).path, os.path.join(TMP, "plain", "logo_48.png"), "...else the nearest larger PNG")
    t.eq(m.resolve("t.badsrc").step, "current", "a source that has no picture: on to the current one")
    t.raises(KeyError, lambda: m.resolve("t.unknown"), "an unknown slot raises KeyError")
    # glyph: only with a CHOSEN symbol font that is installed
    os.environ.pop(fonts.ENV_ROLES_FILE, None)
    real_fluent = assets.FLUENT_DIR
    assets.FLUENT_DIR = os.path.join(TMP, "no-fluent")
    assets._fluent.clear()
    r = m.resolve("t.glyph", 16)
    t.eq(r.kind, "none", "a glyph without a chosen symbol font and without the Fluent files: none")
    os.environ[fonts.ENV_ROLES_FILE] = w(os.path.join(TMP, "roles-sym.json"), json.dumps({"symbol": "DejaVu Sans"}))
    try:
        r = m.resolve("t.glyph", 16)
        t.eq((r.kind, r.step, r.family, r.codepoint, r.glyph), ("glyph", "current", "DejaVu Sans", 0xE72B, ""),
             "with a chosen, installed symbol font: the current glyph")
    finally:
        os.environ.pop(fonts.ENV_ROLES_FILE, None)
    # Fluent fallback: ONLY the library's data/fluent/ folder (here a stand-in folder in its place)
    home_copy = os.path.join(os.environ["HOME"], ".local", "share", "fonts", "fluent")
    w(os.path.join(home_copy, assets.FLUENT_FONT), "x")
    w(os.path.join(home_copy, assets.FLUENT_MAP), "{}")
    t.eq(assets.fluent_files(), (None, None), "a copy in ~/.local/share/fonts is never used (the font is never installed)")
    shutil.rmtree(home_copy)
    fl = os.path.join(TMP, "fluent-standin")
    assets.FLUENT_DIR = fl
    w(os.path.join(fl, assets.FLUENT_FONT), "not really a font")
    w(os.path.join(fl, assets.FLUENT_MAP), json.dumps({"ic_fluent_arrow_left_16_regular": 0xF100,
                                                       "ic_fluent_arrow_left_20_regular": 0xF101,
                                                       "ic_fluent_arrow_left_24_regular": 0xF102,
                                                       "ic_fluent_arrow_left_20_filled": 0xF103}))
    try:
        t.eq(assets.fluent_files(), (os.path.join(fl, assets.FLUENT_FONT), os.path.join(fl, assets.FLUENT_MAP)),
             "fluent_files(): the font and its map in the library's fluent folder")
        t.eq((assets.fluent_codepoint("arrow_left", 16), assets.fluent_codepoint("arrow_left", 22),
              assets.fluent_codepoint("arrow_left", 32), assets.fluent_codepoint("arrow_left"),
              assets.fluent_codepoint("arrow_left", 20, "filled"), assets.fluent_codepoint("ic_fluent_arrow_left_24_regular"),
              assets.fluent_codepoint("nope"), assets.fluent_codepoint("arrow")),
             (0xF100, 0xF102, 0xF102, 0xF101, 0xF103, 0xF102, None, None), "fluent_codepoint: nearest drawn size (a tie: the larger), style, full key, unknown")
        r = m.resolve("t.glyph", 16)
        t.eq((r.kind, r.step, r.family, r.codepoint, r.font_file), ("glyph", "fallback", assets.FLUENT_FAMILY, 0xF100,
                                                                    os.path.join(fl, assets.FLUENT_FONT)),
             "no chosen symbol font, Fluent present: the Fluent glyph (font file to load)")
    finally:
        shutil.rmtree(fl)
        assets.FLUENT_DIR = real_fluent
        assets._fluent.clear()
    # relative sources: looked up in the source roots, in order; the lookup never picks another icon
    r1, r2 = os.path.join(TMP, "root1"), os.path.join(TMP, "root2")
    w(os.path.join(r2, "Set A", "svg", "logo.svg"), "x")
    w(os.path.join(r2, "Set A", "svg", "other.svg"), "x")
    w(os.path.join(r1, "Set A", "png-full", "logo_32.png"), "x")
    m2 = assets.Manifest({"format": 1, "app": "r", "slots": [slot("r.logo", source="Set A/logo"), slot("r.dir", source="Set A")]},
                         os.path.join(TMP, "r.json"))
    old = os.environ.get(assets.ENV_ROOTS)
    os.environ[assets.ENV_ROOTS] = r1 + os.pathsep + r2
    try:
        t.eq(assets.source_roots()[:3], [r1, r2, paths.data_dir("assets")], "source_roots: $NFUA_ASSETS_DIR first, then ~/.local/share/nfua/assets")
        t.eq(m2.resolve("r.logo", 32).path, os.path.join(r1, "Set A", "png-full", "logo_32.png"), "a relative source: the first root that has it")
        t.eq(m2.resolve("r.logo", 16).path, os.path.join(r1, "Set A", "png-full", "logo_32.png"),
             "...a root that has the icon in another size still wins over a later root (never mixes roots by format)")
        t.eq(m2.resolve("r.dir", 16).kind, "none", "a set folder without an icon name: nothing (the lookup never picks an icon)")
        t.eq(assets.source_candidates("/abs/x"), ["/abs/x"], "an absolute source is used as it is")
    finally:
        if old is None:
            os.environ.pop(assets.ENV_ROOTS, None)
        else:
            os.environ[assets.ENV_ROOTS] = old
    from nfua_common import theme
    t.eq((assets.look_colour(), assets.look_colour("accent"), assets.look_colour("#123456")),
         (theme.named()["text"], theme.named()["accent"], "#123456"), "look_colour: text by default, a theme role, a colour as it is")
    svg = w(os.path.join(TMP, "t.svg"), '<svg><g stroke="currentColor" fill="currentColor"/></svg>')
    t.eq(assets.tinted_svg(svg, "#ff8800"), b'<svg><g stroke="#ff8800" fill="#ff8800"/></svg>', "tinted_svg writes the colour for currentColor")
    # check(): known hashes, missing files, origins
    data = open(os.path.join(app, "icons", "cur.png"), "rb").read()
    res = assets.check(mf, known={hashlib.sha256(data).hexdigest(): "known.png"})
    t.eq(res["problems"], [], "check(): no schema problems")
    t.ok(any("t.cur" in x and "known.png" in x for x in res["warnings"]), "check(): a current file with a known third-party hash is named", res["warnings"])
    t.ok(any("t.none" in x and "missing" in x for x in res["warnings"]), "check(): a missing current file is named")
    t.eq((res["counts"]["slots"], res["counts"]["ours"], res["counts"]["microsoft"], res["counts"]["source set"]), (8, 7, 1, 4),
         "check(): counts per origin and of sources set")
    r = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--resolve", mf, "t.cur", "16"], capture_output=True,
                       text=True, cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT))
    t.eq(json.loads(r.stdout or "{}").get("step"), "current", "python3 -m nfua_common.assets --resolve", r.stderr[-300:])
    r = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--check", assets.SHARED_FILE], capture_output=True,
                       text=True, cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT))
    t.eq((r.returncode, json.loads(r.stdout or "{}").get("problems")), (0, []), "--check of the shared manifest: no problems")


# ---------------------------------------------------------------------------- dbus
def test_fluent_files():
    """The approved download (2026-11-18): exactly three files, sizes and sha256 as in SOURCE.txt;
    every shared symbol slot's fallback name exists in the map."""
    d = assets.FLUENT_DIR
    t.eq(d, os.path.join(ROOT, "nfua_common", "data", "fluent"), "the Fluent folder is the library's data/fluent")
    t.eq(sorted(os.listdir(d)), sorted([assets.FLUENT_FONT, assets.FLUENT_MAP, "LICENSE", "SOURCE.txt"]),
         "the folder holds the three files and SOURCE.txt, nothing else")
    src = open(os.path.join(d, "SOURCE.txt")).read()
    for name in (assets.FLUENT_FONT, assets.FLUENT_MAP, "LICENSE"):
        data = open(os.path.join(d, name), "rb").read()
        row = [l.split() for l in src.splitlines() if l.startswith(name + " ")]
        t.ok(row and row[0][-2] == str(len(data)) and row[0][-1] == hashlib.sha256(data).hexdigest(),
             "%s: size %d and sha256 as SOURCE.txt records" % (name, len(data)), row)
    t.ok("67e6dec1ee956af3ab4c746a2b3bb6a2e5520a44" in src and "MIT" in src, "SOURCE.txt names the commit and the licence")
    t.ok(open(os.path.join(d, "LICENSE")).read().startswith("MIT License"), "LICENSE is the MIT licence")
    t.eq(assets.fluent_files(), (os.path.join(d, assets.FLUENT_FONT), os.path.join(d, assets.FLUENT_MAP)), "fluent_files() finds them")
    mp = assets.fluent_map()
    t.ok(len(mp) > 5000 and all(isinstance(v, int) for v in mp.values()), "the map: icon name -> code point (%d names)" % len(mp))
    sh = assets.shared()
    glyphs = [i for i in sh.order if i != "symbol.admin-shield"]            # 0.2.11: the full-colour shield has no glyph
    missing = [sh.slots[i]["fallback"] for i in glyphs if assets.fluent_codepoint(sh.slots[i]["fallback"][7:], 16) is None]
    t.eq(missing, [], "every fallback of the %d shared symbol slots exists in the map" % len(sh.order))
    os.environ.pop(fonts.ENV_ROLES_FILE, None)
    free = [i for i in glyphs if sh.slots[i]["origin"] == "free"]
    rs = [sh.resolve(i, 16) for i in free]
    t.ok(free and all(r.kind == "glyph" and r.step == "fallback" and r.font_file == os.path.join(d, assets.FLUENT_FONT) for r in rs),
         "0.2.13: every slot without a picture yet (%d) draws its Fluent glyph from the library's font file" % len(free))
    t.ok(not fonts.installed(assets.FLUENT_FAMILY), "the Fluent family is not installed for fontconfig (loaded per process only)")
    t.eq(fonts.resolve("symbol")["how"], "none", "the symbol ROLE stays empty: Fluent is a per-slot fallback, not a role font")


def test_brand_names():
    t.eq((brand.OS_NAME, brand.OS_LONG_NAME, brand.EDITIONS), ("NFUA OS", "NoobFromUA OS", ("NFUA OS", "NFUA OS Pro", "NFUA OS Esports")),
         "the names of the branding guide")


def test_dbus():
    t.eq((dbus.bus_name("Firewall"), dbus.bus_name("DevMgr", 2), dbus.object_path("Firewall"),
          dbus.interface("Firewall"), dbus.interface("Firewall", "Rules"), dbus.polkit_action("SysProp", "set-env")),
         ("io.github.nfuaos.Firewall1", "io.github.nfuaos.DevMgr2", "/io/github/nfuaos/Firewall1",
          "io.github.nfuaos.Firewall1", "io.github.nfuaos.Firewall1.Rules", "io.github.nfuaos.sysprop.set-env"),
         "bus name, version, object path, interface, polkit action")
    for bad in ("firewall", "Fire-wall", "Fire.wall", "", "1Abc"):
        t.raises(ValueError, lambda bad=bad: dbus.bus_name(bad), "bad name %r refused" % bad)
    t.raises(ValueError, lambda: dbus.bus_name("Firewall", 0), "version 0 refused")
    t.raises(ValueError, lambda: dbus.polkit_action("Firewall", "Set Rule"), "a polkit action with capitals / spaces refused")
    t.raises(ValueError, lambda: dbus.interface("Firewall", "bad-part"), "a bad interface part refused")
    t.ok(dbus.valid_bus_name("a.b") and not dbus.valid_bus_name("ab") and not dbus.valid_bus_name(":1.5")
         and not dbus.valid_bus_name("a." + "b" * 300), "valid_bus_name rules")
    with Table("name io.github.nfuaos old.prefix\n"):
        t.eq(dbus.all_bus_names("Firewall"), ["io.github.nfuaos.Firewall1", "old.prefix.Firewall1"],
             "all_bus_names: the new name and the old one while the move runs")
        t.eq(dbus.all_object_paths("Firewall"), ["/io/github/nfuaos/Firewall1", "/old/prefix/Firewall1"], "all_object_paths")
    with Table(""):
        t.eq(dbus.all_bus_names("Firewall"), ["io.github.nfuaos.Firewall1"], "...only the new one after the move")


# ---------------------------------------------------------------------------- brand
def test_brand_rules():
    rules = brand.load()
    t.ok({"win10", "win7", "windows", "microsoft", "msft", "segoe", "mdl2", "cortana", "defender", "w10"} <= set(rules.banned),
         "the banned list has the brief's words", rules.banned)
    t.ok(len(rules.sha256) >= 17 and "segmdl2.ttf" in rules.sha256.values(), "the hash list has the known files", len(rules.sha256))
    t.eq(brand.parts("WIN10SHELL_THEME windowState topLevelWindows x2"),
         ["WIN10SHELL", "THEME", "window", "State", "top", "Level", "Windows", "x2"], "parts(): words, camelCase")
    hits = lambda s: sorted({term for term, _p in brand.terms_in(s, rules)})  # noqa: E731
    cases = [
        ("WIN10SHELL_THEME", ["win10"]), ("from win10common import x", ["win10"]), ("w10_hidden", ["w10"]),
        ("Windows 10 look", ["windows"]), ("Windows10-Look", ["windows"]), ("win10-look", ["win10"]), ("WINDOWS", ["windows"]),
        ("Segoe UI", ["segoe"]), ("segmdl2.ttf", ["mdl2"]), ("Microsoft Word", ["microsoft"]), ("Win7Menu", ["win7"]),
        ("all windows close", []), ("close_windows()", []), ("app.topLevelWindows()", []), ("window.windowState()", []),
        ("_NET_WM_WINDOW_TYPE", []), ("/Gdk/WindowScalingFactor", []), ("application/x-ms-dos-executable", []),
        ("type: Microsoft basic data", []), ("mount -o windows_names", []), ("Restart to Windows", []),
        ('"origin": "microsoft"', []), ("Microsoft partner", ["microsoft"]), ("twin_commander", []),
        ('"vscode.download.prss.microsoft.com",', []), ('"https://vscode.download.prss.microsoft.com/dbazure"', []),
        ("vscode.download.prss.microsoft.com", ["microsoft"]), ('"download.microsoft.com"', ["microsoft"]),
        ('"vscode.download.prss.microsoft.com.evil"', ["microsoft"]),
    ]
    for text, want in cases:
        t.eq(hits(text), want, "terms_in(%r)" % text)
    t.eq(sorted({x for x, _ in brand.terms_in("Segoe UI", rules, allowed={"segoe"})}), [], "a term allowed for the file is not a hit")


def test_brand_scan():
    repo = os.path.join(TMP, "repo")
    w(os.path.join(repo, "win10x", "run.py"), "print('fine')\n")
    w(os.path.join(repo, "ok.py"), "x = 1\nlabel = 'Windows Explorer'\n")
    w(os.path.join(repo, "data", "twins.txt"), "Segoe UI | Selawik\n")
    w(os.path.join(repo, "skipme.txt"), "microsoft everywhere\n")
    with open(os.path.join(repo, "font.bin"), "wb") as f:
        f.write(b"\0binary microsoft")
    rules = brand.parse("[banned]\nwin10\nwindows\nsegoe\nmicrosoft\n[allow-file]\ndata/*.txt segoe # family names\n"
                        "[skip]\nskipme.txt # stand-in\n[sha256]\n%s stand-in.bin # test\n"
                        % hashlib.sha256(b"\0binary microsoft").hexdigest())
    rep = brand.scan_repo(repo, rules)
    got = sorted((h["file"], h["line"], h["where"], h["term"]) for h in rep["hits"])
    t.eq(got, [("font.bin", 0, "hash", "sha256:stand-in.bin"), ("ok.py", 2, "text", "windows"),
               ("win10x/run.py", 0, "name", "win10")],
         "scan_repo: a file name, a text line, a known hash; allow-file and skip respected; binary text not read")
    t.eq((rep["files"], rep["clean"], rep["counts"]), (5, False, {"sha256:stand-in.bin": 1, "win10": 1, "windows": 1}),
         "...counts per term")
    t.eq(len(brand.scan_repo(repo, rules, under="data")["hits"]), 0, "under=: only that folder")
    r = subprocess.run([sys.executable, "-m", "nfua_common.brand", "--json", repo], capture_output=True, text=True,
                       cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT))
    t.eq((r.returncode, len(json.loads(r.stdout or "[{}]")[0].get("hits", []))), (1, 4),
         "python3 -m nfua_common.brand: exit 1 with hits (library rules: no skip / allow-file for these, stand-in hash unknown)", r.stderr[-200:])
    r = subprocess.run([sys.executable, "-m", "nfua_common.brand"], capture_output=True, text=True, cwd=ROOT,
                       env=dict(os.environ, PYTHONPATH=ROOT))
    t.eq(r.returncode, 2, "no folder: usage, exit 2")


def test_brand_personal():
    """The personal part: real rules on values taken from the rules themselves (this file never
    names the real user, host or addresses), then a stand-in repo with a made-up user."""
    import pwd
    import socket
    pw = pwd.getpwuid(os.getuid())
    user, home, host = pw.pw_name, pw.pw_dir.rstrip("/"), socket.gethostname().split(".")[0]
    rules = brand.load(local=False)
    mine = [lab for lab, _rx in brand.machine_rules()]
    t.eq(rules.labels(), mine + ["lan", "devpath", "coords"], "personal labels: the machine's (home, host, user) then the data file's", rules.labels())
    t.eq([lab for lab, _ in brand.machine_rules("alice", "/home/alice", "alice-laptop")], ["home", "host", "user"],
         "machine_rules(): home, host, user")
    t.eq([lab for lab, _ in brand.machine_rules("user", "/home/user", "localhost")], [],
         "...a generic user / home / host is left out")
    with open(brand.RULES_FILE, encoding="utf-8") as f:
        data = f.read()
    t.eq(brand.EMAIL.findall(data), [], "the data file holds no e-mail address in plain text")
    t.ok(all(re.search(r"(?m)^(home|host|user|email)\b", data) is None for _ in [0]),
         "...and no machine rule or e-mail hash: those come from the machine and the local file")
    bare = brand.Rules(personal=brand.machine_rules())          # this machine's rules alone: no allow rule at all
    t.eq([lab for lab, _m in brand.personal_in(data, bare)], [],
         "...nor this machine's home, host or user name on any line, [personal-allow] and [allow-file] included (0.2.39)")
    local = os.path.join(TMP, "brand-personal.txt")
    w(local, "[personal]\nha-host (?<![A-Za-z0-9.-])ha\\.example\\.lan(?![A-Za-z0-9-])\nsecond-pc (?<![A-Za-z0-9])box2(?![A-Za-z0-9])\n"
             "email %s # stand-in\n" % brand.email_hash("jane.doe@example.org"))
    t.eq(brand.personal_file({"NFUA_BRAND_PERSONAL": local}), local, "personal_file(): $NFUA_BRAND_PERSONAL")
    t.ok(brand.personal_file({}).endswith(os.sep + brand.PERSONAL_FILE), "...else brand-personal.txt in the shell's config folder",
         brand.personal_file({}))
    rules = brand.load(environ={"NFUA_BRAND_PERSONAL": local})
    t.eq(rules.labels(), mine + ["lan", "devpath", "coords", "ha-host", "second-pc", "email"], "load(): the local file's labels come last")
    ha, pc2 = "ha.example.lan", "box2"
    got = lambda s: [lab for lab, _m in brand.personal_in(s, rules)]  # noqa: E731
    cases = [
        ("http://192.168.7.9:80", ["lan"]), ("startswith('192.168.')", ["lan"]), ("192.168.0.0/16", []),
        ("192.0.2.10", []), ("10.0.0.5", []), (ha + ":80", ["ha-host"]), ("ssh " + pc2, ["second-pc"]),
        (pc2 + "0", []), ("someone@example.com", []), ("mail Jane.Doe@Example.org", ["email"]),
    ]
    if "home" in mine:
        cases += [("%s/Projects/x" % home, ["home"]), ("%sy/x" % home, [])]
    if "host" in mine:
        cases += [("ping %s" % host, ["host"])]
    if "user" in mine:
        cases += [("sudo -u %s true" % user, ["user"]), ("%sed" % user, [])]
    if "host" in mine and "user" in mine:
        cases += [("%s@%s" % (user, host), ["host", "user"])]
    got = lambda s: [lab for lab, _m in brand.personal_in(s, rules)]  # noqa: E731
    hide = lambda s: s.replace(home or "\0", "<home>").replace(host or "\0", "<host>").replace(user or "\0", "<user>")  # noqa: E731
    for text, want in cases:
        t.eq(got(text), want, "personal_in(%r)" % hide(text))
    if "home" in mine and "user" in mine and home.endswith("/" + user):
        t.eq(got("%s/x" % home), ["home"], "a home path is one hit, not also a user hit")
    stand = brand.parse("[personal]\nuser (?<![A-Za-z0-9])jdoe(?![A-Za-z0-9])\n")
    t.ok(brand.personal_in("jdoe", stand, allowed={"*"}) != [], "TERM * never covers personal details")

    fake = "jane.doe@example.org"
    rf = os.path.join(TMP, "personal-rules.txt")
    w(rf, "[banned]\nwindows\n[personal]\nhome /home/jdoe(?![A-Za-z0-9_-])\nhost (?<![A-Za-z0-9_-])jdoe-pc(?![A-Za-z0-9_-])\n"
          "user (?<![A-Za-z0-9])jdoe(?![A-Za-z0-9])\nemail %s # stand-in\n[personal-allow]\n\\bJDoe-Theme\\b\n"
          "[allow-file]\nfixtures/* user # a fixture that needs the user name\n" % brand.email_hash(fake.upper()))
    srules = brand.load(rf, machine=False, local=False)
    repo = os.path.join(TMP, "personal-repo")
    w(os.path.join(repo, "notes.md"), "path /home/jdoe/x\nssh jdoe@jdoe-pc\nmail Jane.Doe@Example.org or other@example.org\n"
                                       "theme JDoe-Theme\nWindows here\n")
    w(os.path.join(repo, "jdoe-pc.cfg"), "x = 1\n")
    w(os.path.join(repo, "fixtures", "id.txt"), "jdoe\n")
    rep = brand.scan_repo(repo, srules)
    t.eq(sorted((h["file"], h["line"], h["label"], h["where"]) for h in rep["personal"]),
         [("jdoe-pc.cfg", 0, "host", "name"), ("notes.md", 1, "home", "text"), ("notes.md", 2, "host", "text"),
          ("notes.md", 2, "user", "text"), ("notes.md", 3, "email", "text")],
         "scan: home, host, user, e-mail (case-blind hash), file names; personal-allow and allow-file labels respected")
    t.eq((rep["personal_counts"], rep["personal_clean"], rep["counts"], rep["clean"]),
         ({"home": 1, "host": 2, "user": 1, "email": 1}, False, {"windows": 1}, False), "personal counted apart from brand words")
    blob = json.dumps(rep) + brand.report_text(rep)
    t.ok(fake.lower() not in blob.lower() and "<e-mail> or other@example.org" in blob,
         "a listed address never shows in a report; an unlisted one stays", blob[-300:])
    env = dict(os.environ, PYTHONPATH=ROOT)
    runs = {}
    for only in (None, "brand", "personal"):
        r = subprocess.run([sys.executable, "-m", "nfua_common.brand", "--rules", rf] + (["--only", only] if only else []) + [repo],
                           capture_output=True, text=True, cwd=ROOT, env=env)
        runs[only] = (r.returncode, "personal:" in r.stdout, "brand:" in r.stdout, fake.lower() in r.stdout.lower())
    t.eq(runs, {None: (1, True, True, False), "brand": (1, False, True, False), "personal": (1, True, False, False)},
         "CLI: both blocks by default, --only picks one; the address never printed")
    os.remove(os.path.join(repo, "notes.md"))
    os.remove(os.path.join(repo, "jdoe-pc.cfg"))
    r = subprocess.run([sys.executable, "-m", "nfua_common.brand", "--rules", rf, "--only", "personal", repo],
                       capture_output=True, text=True, cwd=ROOT, env=env)
    t.eq(r.returncode, 0, "CLI: exit 0 once clean", r.stdout[-200:])


def test_power_stand_ins():
    """The hidden harness finds the user's own power helpers by name instead of naming them."""
    from nfua_common.testing import hidden
    d = os.path.join(TMP, "powerbin")
    for n, mode in (("reboot-other", 0o755), ("shutdown-later", 0o755), ("reboot-notes.txt", 0o644), ("rebooted", 0o755)):
        w(os.path.join(d, n), "#!/bin/sh\n")
        os.chmod(os.path.join(d, n), mode)
    got = hidden.power_commands([d])
    t.ok(set(hidden.POWER_COMMANDS) <= set(got), "power_commands(): the generic commands always", got)
    t.eq(sorted(set(got) - set(hidden.POWER_COMMANDS)), ["reboot-other", "shutdown-later"],
         "...plus executables named reboot-* / shutdown-* (not a plain file, not 'rebooted')")


def test_package_is_clean():
    """Task 7 of the rename: nfua_common itself passes its own brand check."""
    pkg = os.path.join(ROOT, "nfua_common")
    rels = []
    for d, dirs, names in os.walk(pkg):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        rels += [os.path.relpath(os.path.join(d, n), ROOT) for n in names if not n.endswith(".pyc")]
    rep = brand.scan_paths(ROOT, rels)
    t.eq([(h["file"], h["line"], h["term"]) for h in rep["hits"]], [], "nfua_common passes the brand check (%d files)" % rep["files"])
    t.eq([(h["file"], h["line"], h["label"]) for h in rep["personal"]], [], "...and holds no personal details")
    t.ok(rep["files"] >= 50, "...every file of the package was looked at", rep["files"])


def test_apps():
    """0.2.1: apps.folder / command / run_args over a fake <apps> folder and a fake PATH."""
    from nfua_common import apps
    base = os.path.join(TMP, "apps-fake")
    shell = os.path.join(base, "nfua-shell")
    w(os.path.join(shell, "legacy-names.txt"),
      "# KIND NEW OLD\nfolder nfua-both old-both\nfolder nfua-old old-only old-older\n"
      "folder nfua-new old-gone\nfolder nfua-none old-none\nfolder nfua-cmd old-cmdfolder\n"
      "command nfua-cmd old-cmd\nbogus nfua-x y\n")
    for d in ("nfua-both", "old-both", "old-older", "nfua-new", "nfua-native"):
        os.makedirs(os.path.join(base, d), exist_ok=True)
    tb = apps.table(base)
    t.eq(tb["folder"]["nfua-old"], ["old-only", "old-older"], "table(): the shell's folder rows, in order")
    t.eq(tb["command"], {"nfua-cmd": ["old-cmd"]}, "...its command rows (other kinds skipped)")
    t.ok(all(n in tb["folder"] for n in legacy.table()["folder"]), "...plus the library's own folder rows", tb["folder"])
    j = lambda n: os.path.join(base, n)  # noqa: E731
    t.eq(apps.folder("nfua-both", base), j("nfua-both"), "folder: both exist -> the new one")
    t.eq(apps.folder("nfua-old", base), j("old-older"), "folder: only an old one exists -> the first old one that exists")
    t.eq(apps.folder("nfua-new", base), j("nfua-new"), "folder: only the new one -> it")
    t.eq(apps.folder("nfua-none", base), None, "folder: neither -> None")
    t.eq(apps.folder("old-both", base), j("nfua-both"), "folder: an old name given resolves like the new one")
    t.eq(apps.folder("nfua-native", base), j("nfua-native"), "folder: born NFUA (no row) -> the new folder")
    t.eq(apps.folder("nfua-unborn", base), None, "...None when it is not there")
    w(os.path.join(base, "old-file"), "")
    t.eq(apps.folder("old-file", base), None, "folder: a plain file of that name is no folder")
    # the shell's table found under its old folder name too (before the live switch)
    oldshell = legacy.old("folder", "nfua-shell")
    if oldshell:
        b2 = os.path.join(TMP, "apps-fake2")
        w(os.path.join(b2, oldshell[0], "legacy-names.txt"), "folder nfua-a old-a\n")
        os.makedirs(os.path.join(b2, "old-a"))
        t.eq(apps.folder("nfua-a", b2), os.path.join(b2, "old-a"), "the shell's table is read from its old folder as well")
    t.eq(apps.folder("nfua-a", os.path.join(TMP, "apps-empty")), None, "no shell folder: no rows, only the new name")

    binp, local = os.path.join(TMP, "bin-path"), os.path.join(TMP, "home-fake", ".local", "bin")

    def exe(d, n, mode=0o755):
        w(os.path.join(d, n), "#!/bin/sh\n")
        os.chmod(os.path.join(d, n), mode)
    exe(binp, "nfua-both"); exe(binp, "old-both")
    exe(binp, "old-only")
    exe(local, "nfua-new")
    exe(binp, "old-cmd"); exe(binp, "old-cmdfolder")
    exe(binp, "nfua-native")
    exe(binp, "old-none", 0o644)
    env = {"PATH": binp, "HOME": os.path.join(TMP, "home-fake")}
    c = lambda n: apps.command(n, env, base)  # noqa: E731
    t.eq(c("nfua-both"), os.path.join(binp, "nfua-both"), "command: both installed -> the new one")
    t.eq(c("nfua-old"), os.path.join(binp, "old-only"), "command: only the old one -> it (old names of the folder row)")
    t.eq(c("nfua-new"), os.path.join(local, "nfua-new"), "command: only the new one, in ~/.local/bin off PATH -> found there")
    t.eq(c("nfua-none"), None, "command: neither (a file without the x bit does not count) -> None")
    t.eq(c("nfua-cmd"), os.path.join(binp, "old-cmd"), "command: a command row wins over the folder row's old names")
    t.eq(c("old-only"), os.path.join(binp, "old-only"), "command: an old name given resolves like the new one")
    t.eq(c("nfua-native"), os.path.join(binp, "nfua-native"), "command: born NFUA -> the new one")
    t.eq(c("nfua-unborn"), None, "...None when it is not installed")
    t.eq(apps.run_args("nfua-old", "--status", 2, environ=env, apps_dir=base), [os.path.join(binp, "old-only"), "--status", "2"],
         "run_args: [command, *args] (args as text)")
    t.eq(apps.run_args("nfua-none", "--x", environ=env, apps_dir=base), None, "run_args: None when not installed")
    t.eq(apps.names("nfua-cmd", "command", base), ["nfua-cmd", "old-cmd"], "names(): the order tried")

    # the real <apps> folder (read only): the shell's rows are seen and agree with the library's own
    real = apps.table()
    if apps.shell_table_file():
        t.ok(len(real["folder"]) >= 40, "real table: the shell's app rows are read (%d)" % len(real["folder"]))
        t.ok(all(set(o) <= set(real["folder"][n]) for n, o in legacy.table()["folder"].items()),
             "...the library's own rows agree with the shell's")
        t.ok(all(apps.folder(n) for n in real["folder"] if n != "nfua-common"),
             "...every app folder of the table is found today (new or old)",
             [n for n in real["folder"] if not apps.folder(n)])


def test_keys_guard():
    """0.2.2: nfua_common.keys refuses before any connection; the recorder sends nothing."""
    from nfua_common import keys
    t.raises(keys.Refused, lambda: keys.check(env={"DISPLAY": ":0", "CLAUDECODE": "1"}), "keys.check: a Claude session is refused")
    t.raises(keys.Refused, lambda: keys.check(env={"DISPLAY": ":0", "CLAUDE_X": ""}), "...any CLAUDE* variable counts")
    t.raises(keys.Refused, lambda: keys.check(env={"DISPLAY": ":0", "ANTIGRAVITY_AGENT": "1"}), "keys.check: ANTIGRAVITY_* is refused")
    t.raises(keys.Refused, lambda: keys.check(env={"DISPLAY": ":0", "AGY_SESSION": "1"}), "keys.check: AGY_* is refused")
    t.raises(keys.Refused, lambda: keys.check(env={"DISPLAY": ":0", "NFUA_HARNESS": "noscreen"}), "...a test run never reaches :0")
    t.raises(keys.Refused, lambda: keys.check(env={"DISPLAY": ":7", "NFUA_HIDDEN_DISPLAY": ":7"}),
             "...nor a display that is not an Xvfb of this harness")
    t.raises(keys.Refused, lambda: keys.check(env={}), "...no display at all is refused")
    t.eq(keys.check(env={"DISPLAY": ":0"}), ":0", "the user's own session (no CLAUDE*, no harness) is accepted")
    t.ok(keys.in_test_run({"W10_HIDDEN_DISPLAY": ":105"}), "an old harness variable also marks a test run")
    rec = os.path.join(TMP, "keys-rec.jsonl")
    saved = {k: os.environ.get(k) for k in ("DISPLAY", keys.RECORD_ENV)}
    os.environ.update({"DISPLAY": ":0", keys.RECORD_ENV: rec})
    try:
        out = (keys.paste(), keys.type_text("Привіт\n"), keys.activate(0x1234567, 0.1), keys.repair())
        t.raises(ValueError, lambda: keys.type_text("a\x1bb"), "recorder on: a control character is still refused")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    t.eq(out, (True, 7, True, []), "recorder: every call reports success with the guard and no display in the way")
    t.eq(keys.recorded(rec), [{"op": "paste"}, {"op": "type", "text": "Привіт\n"}, {"op": "activate", "window": 0x1234567, "timeout": 0.1},
                              {"op": "repair"}], "...and is written down as one JSON line each")
    t.eq(keys.recorded(os.path.join(TMP, "none.jsonl")), [], "recorded(): [] for a file that does not exist")


def test_safety_022():
    """0.2.2 safety: the sandboxes cover XDG_STATE_HOME / XDG_BIN_HOME; paths refuses the real home
    inside a test; homescan reports code that takes the home from the password database."""
    real = os.path.realpath(REAL_HOME)
    code = ("import sys, os, json; sys.path.insert(0, %r)\nfrom nfua_common.testing import offscreen\n"
            "offscreen.setup(app='nfua-common')\nprint(json.dumps({k: os.environ.get(k) for k in "
            "('HOME', 'XDG_STATE_HOME', 'XDG_BIN_HOME', 'XDG_CONFIG_HOME')}))" % ROOT)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    try:
        e = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        e = {}
    t.ok(e.get("HOME") and e.get("XDG_STATE_HOME") == os.path.join(e["HOME"], ".local/state")
         and e.get("XDG_BIN_HOME") == os.path.join(e["HOME"], ".local/bin") and e["HOME"] != REAL_HOME,
         "offscreen.setup: XDG_STATE_HOME and XDG_BIN_HOME inside its throwaway HOME", (e, r.stderr[-300:]))

    mark = {"NFUA_HARNESS": "noscreen"}
    t.ok(paths.in_test(), "in_test(): this suite runs under a harness marker")
    t.raises(paths.RealHome, lambda: paths.state_dir("nfua-never-made-x", create=True, environ=dict(mark, HOME=REAL_HOME)),
             "state_dir(create=True) of a NEW folder with the real HOME inside a test: RealHome (the Game Mode case)")
    t.eq(paths.config_dir("x", environ=dict(mark, HOME=REAL_HOME)), os.path.join(REAL_HOME, ".config", "nfua", "x"),
         "a harness that keeps the real HOME: paths are given for reading")
    have = sorted(d for d in (os.listdir(os.path.join(REAL_HOME, ".config", "nfua")) if os.path.isdir(os.path.join(REAL_HOME, ".config", "nfua")) else [])
                  if paths._NAME.match(d) and os.path.isdir(os.path.join(REAL_HOME, ".config", "nfua", d)))
    if have:
        t.eq(paths.config_dir(have[0], create=True, environ=dict(mark, HOME=REAL_HOME, XDG_CONFIG_HOME=os.path.join(REAL_HOME, ".config"))),
             os.path.join(REAL_HOME, ".config", "nfua", have[0]), "...create=True of a folder that is there already too (makes nothing)")
    t.raises(paths.RealHome, lambda: paths.migrate("x", os.path.join(TMP, "nothing"), environ=dict(mark, HOME=REAL_HOME)),
             "...but migrate (it writes) raises")
    sbx = os.path.join(TMP, "sbx")
    t.raises(paths.RealHome, lambda: paths.state_dir("gamemode", environ=dict(mark, HOME=sbx, XDG_STATE_HOME=os.path.join(real, ".local", "state"))),
             "a sandbox HOME with XDG_STATE_HOME left at the real one: RealHome, even for reading")
    t.raises(paths.RealHome, lambda: paths.shell_file("theme.json", environ=dict(mark, HOME=sbx, XDG_CONFIG_HOME=os.path.join(real, ".config"))),
             "...shell_file too")
    sand = os.path.join(TMP, "sandhome")
    t.eq(paths.state_dir("gamemode", environ=dict(mark, HOME=sand)), os.path.join(sand, ".local/state/nfua/gamemode"),
         "a sandbox HOME: its folders are given")
    t.eq(paths.cache_dir("x", environ=dict(mark, HOME=REAL_HOME, XDG_CACHE_HOME=os.path.join(real, ".cache", "x-tests"))),
         os.path.join(real, ".cache", "x-tests", "nfua", "x"), "a ~/.cache/*test* folder of a test is allowed")
    work = os.path.join(real, "some-work")
    t.eq(paths.config_dir("x", environ=dict(mark, HOME=REAL_HOME, W=work, XDG_CONFIG_HOME=os.path.join(work, "c"))),
         os.path.join(work, "c", "nfua", "x"), "...and the hidden harness's $W")
    t.eq(paths.config_dir("x", environ=dict(mark, HOME="/tmp/elsewhere")), "/tmp/elsewhere/.config/nfua/x",
         "a path outside the real home is never refused")
    ro = dict(mark, HOME=REAL_HOME, NFUA_TEST_REAL_HOME="1")
    t.eq(paths.config_dir("x", environ=ro), os.path.join(REAL_HOME, ".config", "nfua", "x"),
         "--real-home (NFUA_TEST_REAL_HOME=1): the real path is given for reading")
    t.raises(paths.RealHome, lambda: paths.config_dir("x-never-made", create=True, environ=ro), "...but never with create=True")
    t.ok(not os.path.exists(os.path.join(REAL_HOME, ".config", "nfua", "x-never-made")), "(nothing was made in the real home)")
    t.raises(paths.RealHome, lambda: paths.config_dir("x", create=True, environ=dict(mark, HOME=os.path.dirname(real), XDG_CONFIG_HOME=os.path.join(real, ".config"))),
             "a HOME above the real one does not count as a sandbox (create=True raises)")
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("NFUA_HARNESS", "NFUA_HIDDEN", "W10_HARNESS", "W10_HIDDEN"))}
    clean.update(HOME=REAL_HOME)
    clean.pop("XDG_CONFIG_HOME", None)
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r)\nfrom nfua_common import paths\n"
                        "print(paths.config_dir('x'))" % ROOT], capture_output=True, text=True, timeout=60, env=clean)
    t.eq(r.stdout.strip(), os.path.join(REAL_HOME, ".config", "nfua", "x"), "outside a test (no marker): the real home as always", r.stderr[-200:])

    # Shared test-switch packaging guard (Fable X-4)
    t.eq(paths.is_packaged_entry(""), False, "is_packaged_entry('') is False")
    t.eq(paths.is_packaged_entry(__file__), False, "is_packaged_entry(test file) is False")
    t.eq(paths.is_packaged_entry("/usr/bin/nfua-taskbar"), True, "is_packaged_entry('/usr/bin/...') is True")
    t.eq(paths.is_packaged_entry("/usr/lib/nfua/nfua-desktop/desktop.py"), True, "is_packaged_entry('/usr/lib/...') is True")
    t.eq(paths.is_packaged_entry("/usr/libexec/nfua/helper"), True, "is_packaged_entry('/usr/libexec/...') is True")
    sym_pkg = os.path.join(TMP, "pkg-link")
    os.symlink("/usr/bin/python3", sym_pkg)
    t.eq(paths.is_packaged_entry(sym_pkg), True, "is_packaged_entry resolves symlinks into /usr/")
    os.unlink(sym_pkg)

    t.eq(paths.allow_test_switches(environ=dict(mark), entry=__file__), True,
         "allow_test_switches True in harness for non-packaged entry")
    t.eq(paths.allow_test_switches(environ=dict(mark), entry="/usr/bin/nfua-taskbar"), False,
         "allow_test_switches False for packaged /usr/bin entry even in harness")
    t.eq(paths.allow_test_switches(environ=dict(mark), entry="/usr/lib/nfua/nfua-desktop/desktop.py"), False,
         "allow_test_switches False for packaged /usr/lib entry even in harness")
    t.eq(paths.test_env("NFUA_SAMPLE_SW", "fallback", environ=dict(mark, NFUA_SAMPLE_SW="val"), entry=__file__),
         "val", "test_env returns test value in harness for non-packaged entry")
    t.eq(paths.test_env("NFUA_SAMPLE_SW", "fallback", environ=dict(mark, NFUA_SAMPLE_SW="val"), entry="/usr/bin/nfua-taskbar"),
         "fallback", "test_env returns default for packaged /usr/bin entry even with markers set")

    # Simulate sys.argv[0] = /usr/bin/... and non-test subprocess
    orig_argv0 = sys.argv[0]
    try:
        sys.argv[0] = "/usr/bin/nfua-packaged"
        t.eq(paths.is_packaged_entry(), True, "is_packaged_entry() inspects sys.argv[0]")
        t.eq(paths.allow_test_switches(environ=dict(mark)), False, "allow_test_switches() blocks when sys.argv[0] under /usr/")
        t.eq(paths.test_env("NFUA_SAMPLE_SW", "def", environ=dict(mark, NFUA_SAMPLE_SW="1")), "def",
             "test_env() returns default when sys.argv[0] under /usr/")
    finally:
        sys.argv[0] = orig_argv0

    clean_sw = dict(clean, NFUA_SAMPLE_SW="should_ignore")
    r_sw = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, %r); from nfua_common import paths; "
         "print(paths.in_test(), paths.allow_test_switches(), paths.test_env('NFUA_SAMPLE_SW', 'def'))" % ROOT],
        capture_output=True, text=True, timeout=60, env=clean_sw,
    )
    t.eq(r_sw.stdout.strip(), "False False def", "outside test harness: allow_test_switches=False and test_env=default", r_sw.stderr[-200:])

    # Clean subprocess WITH NFUA_HARNESS but sys.argv[0] set to /usr/lib/...
    r_pkg = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, %r); sys.argv[0] = '/usr/lib/nfua/app.py'; "
         "from nfua_common import paths; "
         "print(paths.in_test(), paths.is_packaged_entry(), paths.allow_test_switches(), paths.test_env('NFUA_SAMPLE_SW', 'def'))" % ROOT],
        capture_output=True, text=True, timeout=60, env=dict(clean_sw, NFUA_HARNESS="noscreen"),
    )
    t.eq(r_pkg.stdout.strip(), "True True False def",
         "in_test() stays True, packaged entry forces allow_test_switches=False and test_env=default", r_pkg.stderr[-200:])

    from nfua_common import homescan
    lines = ["home = pwd.getpwuid(os.getuid()).pw_dir",
             "home = os.environ.get('HOME') or pwd.getpwuid(os.getuid()).pw_dir",
             "x = pwd.getpwuid(0).pw_dir   # home-scan: ok (a guard)",
             "sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.path.join(pwd.getpwuid(os.getuid()).pw_dir, 'Claude', 'nfua-common'))",
             'R=$(getent passwd "$(id -u)" | cut -d: -f6)',
             "p = os.path.expanduser('~someone/.config')",
             "cp a ~someone/b",
             "p = os.path.expanduser('~/.config')",
             "h = pwd.getpwnam('x')[5]"]
    got = [(n, k) for n, k, _l in homescan.scan_text("\n".join(lines))]
    t.eq(got, [(1, "pwd"), (5, "getent"), (6, "fixed name"), (7, "fixed name"), (9, "pwd")],
         "homescan.scan_text: pwd, getent and fixed names; $HOME honoured, 'home-scan: ok', the library lines and ~/ skipped", got)
    proj = os.path.join(TMP, "scanproj")
    w(os.path.join(proj, "tests", "t.py"), lines[0] + "\n")
    w(os.path.join(proj, "tool"), "#!/bin/bash\n" + lines[4] + "\n")
    w(os.path.join(proj, "notes.txt"), lines[0] + "\n")
    rep = homescan.scan([proj])
    t.eq(sorted((h["file"], h["kind"], h["test"]) for h in rep["hits"]), [("tests/t.py", "pwd", True), ("tool", "getent", False)],
         "homescan.scan: code files only (a shebang counts), tests marked")
    clean_proj = os.path.join(TMP, "cleanproj")
    w(os.path.join(clean_proj, "a.py"), lines[1] + "\n")
    rc = [subprocess.run([sys.executable, "-m", "nfua_common.homescan", d], capture_output=True, text=True, timeout=60,
                         cwd=ROOT).returncode for d in (proj, clean_proj)]
    t.eq(rc, [1, 0], "python3 -m nfua_common.homescan DIR: exit 1 with hits, 0 without")


def test_assets_user():
    """0.2.4: the user's icon choices (NFUA Studio): file, resolve step "user", write, on_change."""
    uf = os.path.join(TMP, "icons-user", "icons.json")
    saved = os.environ.get(assets.USER_ENV)
    os.environ[assets.USER_ENV] = uf
    try:
        t.eq(assets.user_file(), uf, "user_file(): $NFUA_ICONS_FILE")
        t.eq(assets.user_file({"HOME": "/h", "NFUA_HARNESS": ""}), paths.shell_file("icons.json", environ={"HOME": "/h", "NFUA_HARNESS": ""}),
             "...else paths.shell_file('icons.json')")
        t.eq((assets.user_choices(), assets.user_problems()), ({}, []), "no file: nothing chosen, no problem")
        app = os.path.join(TMP, "uapp")
        sets = os.path.join(TMP, "usets")
        w(os.path.join(sets, "Mine", "svg", "star.svg"), "x")
        w(os.path.join(sets, "Mine", "svg-tintable", "star.svg"), "x")
        w(os.path.join(sets, "Theirs", "svg", "logo.svg"), "x")
        w(os.path.join(app, "icons", "cur.png"), "png")
        m = assets.load(manifest(app, [slot("u.src", source=os.path.join(sets, "Theirs", "logo"), current="icons/cur.png"),
                                       slot("u.cur", current="icons/cur.png"), slot("u.fb", fallback="theme:go-up"),
                                       slot("u.tint", current="icons/cur.png", tint=True)], app="uapp"))
        w(uf, "{not json")
        t.eq(assets.user_choices(), {}, "a broken file reads as nothing chosen")
        t.ok(assets.user_problems() and "not readable as JSON" in assets.user_problems()[0], "...and user_problems() says why")
        t.raises(ValueError, lambda: assets.set_user_choice("u.src", "x"), "a broken file is never overwritten by a write")
        t.eq(open(uf).read(), "{not json", "...it is left as it was")
        w(uf, json.dumps({"format": 2, "slots": {}}))
        t.ok(assets.user_choices() == {} and "format" in assets.user_problems()[0], "another format: nothing chosen, said so")
        os.remove(uf)
        mine = os.path.join(sets, "Mine", "star")
        new = assets.write_user_choices({"u.src": {"source": mine}, "u.cur": {"source": mine}, "u.fb": {"source": mine},
                                         "u.tint": {"source": mine, "tint": False}})
        t.eq(sorted(new), ["u.cur", "u.fb", "u.src", "u.tint"], "write_user_choices: creates the file and folder, returns the choices")
        for sid in ("u.src", "u.cur", "u.fb"):
            r = m.resolve(sid, 16)
            t.eq((r.kind, r.step, r.path), ("file", "user", os.path.join(sets, "Mine", "svg", "star.svg")),
                 "the user's choice wins over the manifest (%s)" % sid)
        r = m.resolve("u.tint", 16)
        t.eq((r.step, r.tint, r.path), ("user", False, os.path.join(sets, "Mine", "svg", "star.svg")),
             "the user's tint=false overrides a tinted slot (no svg-tintable picture)")
        r = m.resolve("u.tint", 16, tint=True)
        t.eq((r.tint, r.path), (True, os.path.join(sets, "Mine", "svg-tintable", "star.svg")), "resolve(tint=) still wins over both")
        t.eq([r["user"] for r in m.rows()], [mine] * 4, "rows(): the user column")
        t.ok("user" in assets.table_text(m).splitlines()[0] and mine in assets.table_text(m), "--list text: a user column")
        assets.set_user_choice("u.cur", os.path.join(sets, "Gone", "nothing"))
        r = m.resolve("u.cur", 16)
        t.eq((r.step, r.path), ("current", os.path.join(app, "icons", "cur.png")), "a user picture that is not there: the old order")
        raw = json.load(open(uf))
        raw["note"] = "kept"
        raw["slots"]["u.src"]["extra"] = 1
        w(uf, json.dumps(raw))
        t.raises(ValueError, lambda: assets.write_user_choices({"u.fb": None, "u.x": {"source": ""}, "u.y": {"source": "a", "tint": "no"}}),
                 "write: a bad entry refuses the whole change")
        t.ok("u.fb" in assets.user_choices(), "...nothing of it was written (all or nothing)")
        assets.write_user_choices({"u.fb": None, "u.src": {"source": mine, "tint": True}})
        raw = json.load(open(uf))
        t.eq((raw.get("note"), raw["slots"]["u.src"], "u.fb" in raw["slots"]), ("kept", {"source": mine, "tint": True, "extra": 1}, False),
             "write merges: unknown fields kept, None removes a slot")
        assets.write_user_choices({"u.src": {"source": mine}})
        t.eq(json.load(open(uf))["slots"]["u.src"], {"source": mine, "extra": 1}, "an entry written without tint follows the slot again")
        assets.clear_user_choice("u.src")
        t.ok("u.src" not in assets.user_choices(), "clear_user_choice")
        assets.clear_user_choices()
        t.eq((assets.user_choices(), json.load(open(uf)).get("note")), ({}, "kept"), "clear_user_choices: all back, the file's other fields kept")
        r = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--list", m.path, "--json"], capture_output=True, text=True,
                           timeout=60, cwd=ROOT, env=dict(os.environ))
        t.ok(r.returncode == 0 and all("user" in row for row in json.loads(r.stdout)), "--list --json: a user field per slot", r.stderr[-200:])
        try:
            import gi
            gi.require_version("GLib", "2.0")
            from gi.repository import GLib
        except (ImportError, ValueError):
            GLib = None
        if GLib is not None:
            calls = []
            off = assets.on_change(lambda: calls.append(sorted(assets.user_choices())))
            loop = GLib.MainLoop()
            GLib.timeout_add(100, lambda: assets.set_user_choice("u.cur", mine) and False)
            GLib.timeout_add(900, loop.quit)
            loop.run()
            t.eq(calls, [["u.cur"]], "on_change: called once after a write (GLib loop)")
            off()
            t.ok(assets._user_watch["impl"] is None, "...the watcher is gone with the last callback")
    finally:
        if saved is None:
            os.environ.pop(assets.USER_ENV, None)
        else:
            os.environ[assets.USER_ENV] = saved


def test_presets_025():
    """0.2.5: the accent colour, the font-role writer, `--keys`."""
    from nfua_common import cli, theme
    tf = os.path.join(TMP, "accent", "theme.json")
    saved = {k: os.environ.get(k) for k in ("NFUA_SHELL_THEME_FILE", theme.ENV_ACCENT, "NFUA_SHELL_FONT_ROLES_FILE")}
    os.environ["NFUA_SHELL_THEME_FILE"] = tf
    os.environ.pop(theme.ENV_ACCENT, None)
    try:
        t.eq((theme.accent(), theme.accent_setting()), (theme.DEFAULT_ACCENT, None), "no file: the default accent")
        t.ok(theme.table_for("dark") is theme.DARK and theme.table_for("light") is theme.LIGHT, "...and the tables as they were")
        w(tf, json.dumps({"apps": "light", "shell": "dark"}))
        t.eq(theme.set_accent("#C42B1C"), "#c42b1c", "set_accent: written (lower case), returned")
        d = json.load(open(tf))
        t.eq((d["apps"], d["shell"], d["accent"]), ("light", "dark", "#c42b1c"), "...the other keys of theme.json kept")
        for mode in ("dark", "light"):
            tb = theme.table_for(mode)
            t.ok(all(tb[k] == "#c42b1c" for k in theme.ACCENT_KEYS[mode]), "%s table: every accent key in the new colour" % mode)
            t.ok(theme.contrast(tb["accent_text_bg"], "#ffffff") >= 4.5, "...white accent text on its fill: 4.5:1 or more (%s)" % mode)
            t.ok(tb["accent_hover"] != tb["accent"] != tb["accent_pressed"], "...hover and pressed derived")
        t.eq(theme.named("light")["accent"], "#c42b1c", "named() gives it")
        t.eq(theme.colours(light=True)["accent"], "#c42b1c", "...and colours()")
        t.eq(theme.DARK["accent"], theme.DEFAULT_ACCENT, "the DARK / LIGHT constants stay as they are")
        t.raises(ValueError, lambda: theme.set_accent("red"), "set_accent: only #rrggbb")
        t.raises(ValueError, lambda: theme.set_accent("#12345g"), "...hex digits")
        os.environ[theme.ENV_ACCENT] = "#107c10"
        t.eq(theme.accent(), "#107c10", "$NFUA_SHELL_ACCENT pins it (tests)")
        os.environ.pop(theme.ENV_ACCENT)
        theme.set_accent(None)
        t.ok(theme.accent() == theme.DEFAULT_ACCENT and "accent" not in json.load(open(tf)) and json.load(open(tf))["apps"] == "light",
             "set_accent(None): the key removed, the default back, the rest kept")
        mine = dict(theme.DARK, accent="#111111", extra="#222222")
        t.eq(theme.with_accent(mine, "dark", "#c42b1c")["extra"], "#222222", "with_accent: an app's own table, other keys untouched")
        try:
            import gi
            gi.require_version("GLib", "2.0")
            from gi.repository import GLib
        except (ImportError, ValueError):
            GLib = None
        if GLib is not None:
            calls = []
            off = theme.on_change(lambda: calls.append(theme.accent()))
            loop = GLib.MainLoop()
            GLib.timeout_add(100, lambda: theme.set_accent("#8764b8") and False)
            GLib.timeout_add(900, loop.quit)
            loop.run()
            t.eq(calls, ["#8764b8"], "theme.on_change: called once after the accent changed (GLib loop)")
            off()
            theme.set_accent(None)

        rf = os.path.join(TMP, "roles", "font-roles.json")
        os.environ["NFUA_SHELL_FONT_ROLES_FILE"] = rf
        w(rf, json.dumps({"ui": "Old Sans", "note": "kept"}))
        fonts.set_role("mono", "DejaVu Sans Mono")
        fonts.set_role("serif", "DejaVu Serif", 11)
        d = json.load(open(rf))
        t.eq((d["ui"], d["mono"], d["serif"], d["note"]), ("Old Sans", "DejaVu Sans Mono", {"family": "DejaVu Serif", "size": 11}, "kept"),
             "set_role: plain family, family + size; other roles and unknown keys kept")
        t.eq((fonts.choices()["serif"], fonts.size("serif"), fonts.size("mono")), (("DejaVu Serif", "file"), 11, None),
             "choices() reads both forms; size(role)")
        fonts.set_role("ui", None)
        t.ok("ui" not in json.load(open(rf)) and fonts.choices()["ui"][1] != "file", "set_role(role, None): back to the desktop / default")
        for bad in (("bold", "X"), ("ui", ""), ("ui", "X", 0), ("ui", "X", True), ("ui", 5)):
            t.raises(ValueError, lambda b=bad: fonts.set_role(*b), "set_role refuses %r" % (bad,))
        fonts.reset_roles()
        t.eq(json.load(open(rf)), {"note": "kept"}, "reset_roles: every role gone, other keys kept")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    keys = {"size": cli.Int(25, 1, 500, "items kept", also=(0,)), "on": cli.Bool(True, "keep"),
            "where": cli.Word("tray", ("tray", "screen"), "where"), "name": cli.Text("", "a name", max=40),
            "ro": cli.ReadOnly(1, "derived", "a state"), "clear": cli.Action("forget all")}
    out, err = io.StringIO(), io.StringIO()
    rc = cli.run_hooks(["--keys"], "x", keys, None, None, out=out, err=err)
    t.eq((rc, out.getvalue().strip()), (0, cli.markdown_table(keys)), "--keys: the README table (as the apps that had it printed)")
    out = io.StringIO()
    rc = cli.run_hooks(["--keys", "--json"], "x", keys, None, None, out=out, err=err)
    d = json.loads(out.getvalue())
    t.eq(rc, 0, "--keys --json: exit 0 without the running app")
    t.eq(list(d), list(keys), "...every key, in the table's order")
    t.eq((d["size"]["kind"], d["size"]["min"], d["size"]["max"], d["size"]["also"], d["size"]["default"]), ("int", 1, 500, [0], 25),
         "...an Int: kind, min, max, also, default")
    t.eq(d["where"]["choices"], ["tray", "screen"], "...a Word: its choices")
    t.eq((d["name"]["max_length"], d["ro"].get("read_only"), d["clear"].get("action"), d["on"]["help"]), (40, True, True, "keep"),
         "...Text length, read-only and action flags, the help text")
    t.eq(cli.run_hooks(["--keys", "--x"], "x", keys, None, None, out=io.StringIO(), err=io.StringIO()), 2, "--keys with a wrong word: usage, 2")
    t.ok("--keys" in cli.HOOKS and cli.wants_hook(["--keys"]), "--keys is a hook word")


def test_brand_personal_029():
    """0.2.9: precise coordinates (tracked generic rule); the user's own values (monitor model, old
    handle, own program build, city) as LOCAL labels, tested on neutral stand-ins; a legacy alias
    file allowed by label; a legitimate use allowed by [personal-allow]."""
    rules = brand.load(machine=False, local=False)
    got = lambda s, r=rules: [lab for lab, _m in brand.personal_in(s, r)]  # noqa: E731
    for text, want in (('"lat": 12.345678', ["coords"]), ("longitude = -98.765432", ["coords"]),
                       ("lon: 1.23456", ["coords"]), ('"lng":"-12.3456789"', ["coords"]),
                       ('"lat": 12.3457', []), ("version 12.345678", []), ("plateau = 12.345678", []),
                       ("latency: 0.123456", [])):
        t.eq(got(text), want, "coords: %r" % text)
    local = os.path.join(TMP, "brand-personal-029.txt")
    w(local, "[personal]\nmonitor (?<![A-Za-z0-9])(?:ACME\\s+)?ZX99Q(?![A-Za-z0-9])\n"
             "old-handle (?<![A-Za-z0-9])Fizzle(?![A-Za-z])\nown-build (?<![A-Za-z0-9])supervlc(?![A-Za-z0-9])\n"
             "city (?<![\\w])(?:Springfield|Спрінгфілд)(?![\\w])\ncpu (?<![A-Za-z0-9])9999X(?![A-Za-z0-9])\n"
             "[personal-allow]\n\\b9999X as an example\\b\n"
             "[allow-file]\naliases.txt old-handle # the legacy alias file\n")
    lr = brand.load(machine=False, environ={"NFUA_BRAND_PERSONAL": local})        # the data file + the local file
    for text, want in (("monitor ACME ZX99Q at 160 Hz", ["monitor"]), ("zx99q", ["monitor"]), ('theme "NFUA-Fizzle"', ["old-handle"]),
                       ("Fizzle-Theme-150", ["old-handle"]), ("~/supervlc/build", ["own-build"]), ("in Springfield today", ["city"]),
                       ("Спрінгфілд", ["city"]), ("Fizzlesticks", []), ("a 9999X as an example of 16 cores", []),
                       ("my 9999X", ["cpu"])):
        t.eq(got(text, lr), want, "local labels on stand-ins: %r" % text)
    repo = os.path.join(TMP, "repo-029")
    w(os.path.join(repo, "aliases.txt"), "name NFUA NFUA-Fizzle\n")
    w(os.path.join(repo, "app.py"), 'THEME = "NFUA-Fizzle"\nPOS = {"lat": 12.345678}\n')
    rep = brand.scan_repo(repo, lr)
    t.eq(sorted((h["file"], h["line"], h["label"]) for h in rep["personal"]), [("app.py", 1, "old-handle"), ("app.py", 2, "coords")],
         "scan: the alias file is allowed by its label, the same name in code is a hit; coords from the tracked rules")
    holder = brand.OS_LONG_NAME.split()[0]
    t.eq([rx.pattern for rx in brand.load(machine=False, local=False).personal_allow if "Copyright" in rx.pattern], [],
         "0.2.39: no tracked Copyright allow rule (the holder's rule is a LOCAL rule now)")
    hold = brand.parse("[personal]\nuser (?<![A-Za-z0-9])Fizzlewick(?![A-Za-z0-9])\n[personal-allow]\n"
                       + r"""(?:^|(?<=\s))(?:Copyright:\s*|COPYRIGHT\s*=\s*["'])(?:\d{4}(?:-\d{4})?,?\s+)?Fizzlewick\b""" + "\n", "local")
    t.eq((hold.problems, len(hold.personal_allow)), ([], 1), "the local copyright holder rule (stand-in holder) parses")
    for text, want in (('COPYRIGHT = "2026 Fizzlewick"', []), ("Copyright: 2026 Fizzlewick", []), ("Copyright: 2025-2026, Fizzlewick", []),
                       ("Copyright: Fizzlewick", []), ("made by Fizzlewick", ["user"]), ('AUTHOR = "Fizzlewick"', ["user"])):
        t.eq(got(text, hold), want, "copyright holder allow rule: %r" % text)
    data = open(brand.RULES_FILE, encoding="utf-8").read()
    t.ok("old-handle" not in data and not re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(holder), data, re.I)
         and not [rx.pattern for rx in brand.load(machine=False, local=False).personal_allow if "NFUA-" in rx.pattern],
         "0.2.39: the tracked data names neither the local label old-handle nor the holder; old theme names not allowed everywhere")


def _private_rules():
    """The private patterns of the 0.2.39 check, never written in this repo: this machine's home,
    host and user (taken from the machine at run time) plus the [personal] rules of a list kept
    OUTSIDE the repo when $NFUA_BRAND_PRIVATE_LIST names one (e.g. the user's local rules file)."""
    rules = brand.Rules(personal=brand.machine_rules())
    extra = os.environ.get("NFUA_BRAND_PRIVATE_LIST")
    if extra and os.path.isfile(extra):
        with open(extra, encoding="utf-8", errors="replace") as f:
            rules.personal += brand.parse(f.read(), "local").personal
    return rules


def test_brand_local_0239():
    """0.2.39: no personal string in the repo tree; the local rules file is read next to the
    tracked list and merged after it; missing = fine (said in the report); a bad line is reported,
    not fatal; the file's folder follows XDG_CONFIG_HOME (also an ENVIRON's)."""
    priv = _private_rules()
    own = brand.Rules(personal_allow=[brand.OWN_NAME_ALLOW])
    own.personal = priv.personal
    found = []
    for rel in brand.repo_files(ROOT):
        path = os.path.join(ROOT, rel)
        if os.path.islink(path) or not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            raw = f.read()
        found += ["%s name %s" % (rel, lab) for lab, _m in brand.personal_in(rel, own)]
        if b"\0" in raw[:8192]:
            continue
        for n, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
            found += ["%s:%d %s" % (rel, n, lab) for lab, _m in brand.personal_in(line, own)]
    t.eq(found, [], "no file of the repo tree (data file, code, tests, docs, fixtures) holds a private pattern "
                    "(%d rules: this machine's + $NFUA_BRAND_PRIVATE_LIST)" % len(priv.personal))
    with open(brand.RULES_FILE, encoding="utf-8") as f:
        t.eq(brand.parse(f.read()).problems, [], "the tracked data file has no bad line")

    holder = brand.OS_LONG_NAME.split()[0]                 # a stand-in account sharing the OS long name's word
    acct = brand.load(machine=False, local=False)
    acct.personal.insert(0, ("user", re.compile(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(holder), re.I)))
    t.eq(([lab for lab, _m in brand.personal_in("the %s ships" % brand.OS_LONG_NAME, acct)],
          [lab for lab, _m in brand.personal_in("ssh %s@box" % holder.lower(), acct)]), ([], ["user"]),
         "the OS's long name is built in as a product name; the same word alone still counts")

    d = os.path.join(TMP, "local-0239")
    good = w(os.path.join(d, "good.txt"),
             "# a stand-in local list\n[personal]\nsecond-pc (?<![A-Za-z0-9])boxtwo(?![A-Za-z0-9])\nold-handle (?<![A-Za-z0-9])Quibble(?![A-Za-z])\n"
             "[personal-allow]\n\\bboxtwo-docs\\b\n[allow-file]\naliases.txt old-handle # the alias table\n[banned]\nzorbware\n")
    lr = brand.load(machine=False, environ={"NFUA_BRAND_PERSONAL": good})
    t.eq((lr.local["state"], lr.local["lines"], lr.problems), ("loaded", 5, []), "a local file: loaded, its rule lines counted (no comments, no headers)", lr.local)
    t.ok(lr.labels()[-2:] == ["second-pc", "old-handle"] and "zorbware" in lr.banned and "win10" in lr.banned,
         "merged AFTER the tracked list (labels last, banned words added)", lr.labels())
    repo = os.path.join(TMP, "repo-0239")
    w(os.path.join(repo, "aliases.txt"), "name NFUA NFUA-Quibble\n")
    w(os.path.join(repo, "app.py"), "HOST = 'boxtwo'\nDOC = 'boxtwo-docs'\nTHEME = 'Quibble'\nx = 'zorbware'\n")
    rep = brand.scan_repo(repo, lr)
    t.eq((sorted((h["file"], h["line"], h["label"]) for h in rep["personal"]), [h["term"] for h in rep["hits"]]),
         ([("app.py", 1, "second-pc"), ("app.py", 3, "old-handle")], ["zorbware"]),
         "scan with the merged lists: local labels, local personal-allow and allow-file, local banned word")
    t.eq(rep["local_rules"]["state"], "loaded", "the report carries the local file's state")

    early = w(os.path.join(d, "early.txt"), "secret-host (?<![a-z])quux(?![a-z])\n[personal]\ncity (?<![A-Za-z])Gotham(?![A-Za-z])\n")
    er = brand.load(machine=False, environ={"NFUA_BRAND_PERSONAL": early})
    t.ok([p["line"] for p in er.problems] == [1] and er.problems[0]["source"] == "local" and "secret-host" not in er.sha256.values()
         and "city" in er.labels(), "a rule before any section in the local file is reported, never glued to the tracked list's last section",
         er.problems)

    missing = os.path.join(d, "none.txt")
    mr = brand.load(machine=False, environ={"NFUA_BRAND_PERSONAL": missing})
    t.eq((mr.local["state"], mr.problems, mr.labels()), ("absent", [], ["lan", "devpath", "coords"]), "a missing local file is fine: the tracked list alone")
    clean = os.path.join(TMP, "repo-0239-clean")
    w(os.path.join(clean, "ok.txt"), "plain text\n")
    crep = brand.scan_repo(clean, mr)
    txt = brand.report_text(crep)
    t.ok(crep["personal_clean"] and crep["local_rules"]["state"] == "absent" and txt.splitlines()[1].startswith("  local rules: ")
         and "absent" in txt.splitlines()[1], "...the report header says the local list is absent", txt)
    env = dict(os.environ, PYTHONPATH=ROOT, NFUA_BRAND_PERSONAL=missing)
    r = subprocess.run([sys.executable, "-m", "nfua_common.brand", "--json", "--only", "personal", clean], capture_output=True,
                       text=True, cwd=ROOT, env=env)
    js = json.loads(r.stdout or "[{}]")[0]
    t.eq((r.returncode, (js.get("local_rules") or {}).get("state")), (0, "absent"), "CLI --json: local_rules absent, exit 0 (not a failure)",
         r.stderr[-300:])

    badf = w(os.path.join(d, "bad.txt"), "[personal]\nbroken (unclosed\nBad_Label x\nemail 1234\nlonely\n[nonsense]\nwhatever\n"
                                         "[sha256]\nnothex name\n[personal-allow]\n[bad\n[personal]\nok-label (?<![a-z])fine(?![a-z])\n")
    br = brand.load(machine=False, environ={"NFUA_BRAND_PERSONAL": badf})
    t.eq(sorted(p["line"] for p in br.problems), [2, 3, 4, 5, 6, 9, 11], "every bad line is reported with its number", br.problems)
    t.ok(all(p["source"] == "local" for p in br.problems) and br.local["state"] == "loaded" and "ok-label" in br.labels(),
         "...as a local problem; the good lines still count")
    brep = brand.scan_repo(clean, br)
    btxt = brand.report_text(brep)
    t.ok(len(brep["rule_problems"]) == 7 and brep["personal_clean"] and btxt.count("bad rule line") == 7,
         "the report lists the bad lines; the scan itself runs", btxt[:500])
    r = subprocess.run([sys.executable, "-m", "nfua_common.brand", "--only", "personal", clean], capture_output=True, text=True,
                       cwd=ROOT, env=dict(env, NFUA_BRAND_PERSONAL=badf))
    t.eq((r.returncode, r.stdout.count("bad rule line")), (0, 7), "CLI: bad local lines are reported, not fatal (exit 0 on a clean repo)",
         r.stdout[-400:] + r.stderr[-300:])

    xdg = os.path.join(TMP, "xdg-0239")
    want = w(os.path.join(xdg, "nfua", "shell", brand.PERSONAL_FILE), "[personal]\nxdg-label (?<![a-z])plover(?![a-z])\n")
    envx = {"XDG_CONFIG_HOME": xdg, "HOME": os.environ["HOME"]}
    t.eq(brand.personal_file(envx), want, "personal_file(ENVIRON): $XDG_CONFIG_HOME/nfua/shell/brand-personal.txt of that ENVIRON")
    xr = brand.load(machine=False, environ=envx)
    t.ok(xr.local["state"] == "loaded" and "xdg-label" in xr.labels(), "load(environ=): reads the file under that XDG_CONFIG_HOME", xr.local)
    h2 = os.path.join(TMP, "h2")
    os.makedirs(os.path.join(h2, ".config", "nfua", "shell"), exist_ok=True)
    t.eq(brand.personal_file({"HOME": h2}), os.path.join(h2, ".config", "nfua", "shell", brand.PERSONAL_FILE),
         "no XDG_CONFIG_HOME: ~/.config/nfua/shell of that HOME")
    real = brand.load(machine=False, environ=dict(os.environ, XDG_CONFIG_HOME=os.path.join(REAL_HOME, ".config")))
    t.eq(real.local["state"], "refused", "inside a test the real home's file is refused by the guard (never read), not a crash", real.local)


def test_ui_line_0213():
    """0.2.13: the System UI Line set in the library, the shared slots, the code point table, the gate."""
    d = os.path.join(ROOT, "nfua_common", "data", "ui-line")
    files = sorted(n for n in os.listdir(d) if n.endswith(".svg"))
    t.eq(len(files), 57, "the 57 one-colour icons are carried")
    src = open(os.path.join(d, "SOURCE.txt"), encoding="utf-8").read()
    rows = dict(line.split()[::-1] for line in src.splitlines() if re.match(r"^[0-9a-f]{64}  ", line))
    t.eq({n: rows.get(n) for n in files}, {n: hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest() for n in files},
         "SOURCE.txt records every file's sha256")
    t.ok("CC0" in open(os.path.join(d, "LICENSE")).read(), "the set ships with its CC0 note")
    t.ok(all('"currentColor"' in open(os.path.join(d, n)).read() and "Gradient" not in open(os.path.join(d, n)).read()
             for n in files), "one colour (currentColor), no gradient files (the user picked tinted)")
    sh = assets.shared()
    used = {}
    for i in sh.order:
        cur = sh.slots[i]["current"] or ""
        if cur.startswith("ui-line/"):
            used.setdefault(cur[8:], []).append(i)
    t.eq(sorted(used), files, "every set icon is a shared slot")
    t.eq([k for k, v in used.items() if len(v) > 1], [], "...each in exactly one slot")
    t.eq((sh.slot("symbol.pane-open")["current"], sh.slot("symbol.pane-close")["current"]),
         ("ui-line/nav-pane-open.svg", "ui-line/nav-pane-close.svg"), "the pane pair by its drawing (expand / collapse)")
    gaps = ["back", "brightness", "chevron-up", "diagnostic", "document", "folder", "globe", "monitor", "moon", "power", "search", "settings"]
    t.ok(all(sh.slots["symbol." + g]["origin"] == "free" and sh.slots["symbol." + g]["current"] is None for g in gaps),
         "the 12 old slots without a set icon keep only their Fluent stand-in (nothing picked)")
    for n in ("unpin", "open-external", "grip", "volume-3", "tile-ventilation", "wifi", "keyboard", "chevron-left", "event-log"):
        t.ok("symbol." + n in sh, "new shared slot symbol.%s" % n)
    r = sh.resolve("symbol.chevron-down", 8)
    t.ok(r.kind == "file" and r.tint and r.path.endswith("nav-chevron-down.svg"), "symbol.chevron-down resolves to the set's SVG, tinted", r)
    cp = assets.codepoints()
    t.eq([v for v in cp.values() if v not in sh], [], "every code point maps to a shared slot (%d code points)" % len(cp))
    t.eq((assets.slot_for_code(0xE70D), assets.slot_for_code("U+E8A0"), assets.slot_for_code(chr(0xE72B)),
          assets.slot_for_code(0xE70E), assets.slot_for_code(0x41)),
         ("symbol.chevron-down", "symbol.pane-close", "symbol.back", "symbol.chevron-up", None),
         "slot_for_code: int, U+ text, the character; E70E = chevron up; unknown -> None")
    # the release gate: set sources found under a stand-in root, free slots pass on the carried Fluent files
    roots = os.path.join(TMP, "uiline-roots")
    os.makedirs(os.path.join(roots, "System UI Line"), exist_ok=True)
    if not os.path.lexists(os.path.join(roots, "System UI Line", "svg-tintable")):
        os.symlink(d, os.path.join(roots, "System UI Line", "svg-tintable"))
        os.symlink(os.path.join(ROOT, "nfua_common", "data", "shield"), os.path.join(roots, "shield"))
        os.makedirs(os.path.join(roots, "Taskbar & Tray", "Tray-Net"), exist_ok=True)
        os.symlink(os.path.join(ROOT, "nfua_common", "data", "tray-net"), os.path.join(roots, "Taskbar & Tray", "Tray-Net", "svg-tintable"))
    res = assets.release_check(assets.SHARED_FILE, known={}, environ={"NFUA_ASSETS_DIR": roots, "HOME": TMP})
    t.ok(res["ok"] and res["counts"]["free"] == 33, "release gate: the shared slots pass (set sources found, 33 free)", res["problems"][:3])
    res = assets.release_check(assets.SHARED_FILE, known={}, environ={"NFUA_ASSETS_DIR": os.path.join(TMP, "none"), "HOME": TMP})
    t.ok(not res["ok"] and all("not under any source root" in p for p in res["problems"]),
         "...without the set under a root, only the set slots fail (free ones still pass)")
    base = os.path.join(TMP, "free-0213")
    def man(slots):
        p = os.path.join(base, "m%d.json" % len(os.listdir(base)) if os.path.isdir(base) else os.path.join(base, "m0.json"))
        os.makedirs(base, exist_ok=True)
        w(p, json.dumps({"format": 1, "app": "a", "slots": slots}))
        return p
    one = {"id": "a.x", "where": "x", "sizes": [16], "current": None, "origin": "free", "source": None, "fallback": "fluent:copy", "tint": True}
    t.ok(assets.release_check(man([one]), known={})["ok"], "a Fluent-only slot (origin free) passes the gate")
    t.ok(not assets.release_check(man([dict(one, fallback="fluent:no_such_icon")]), known={})["ok"], "...not with a name missing in the map")
    t.ok(any("origin free" in p for p in assets.problems({"format": 1, "app": "a", "slots": [dict(one, current="x.svg")]})),
         "schema: free means no current picture")
    sets = os.path.join(base, "icons", "app")                 # check(): a "<folder>/<name>" current (0.2.13)
    w(os.path.join(sets, "seal_16.png"), "a")
    w(os.path.join(base, "icons", "svgonly", "mark.svg"), "<svg/>")
    mf = os.path.join(base, "named.json")
    w(mf, json.dumps({"format": 1, "app": "a", "slots": [
        dict(one, id="a.sized", origin="ours", current="icons/app/seal", fallback=None),
        dict(one, id="a.svg", origin="ours", current="icons/svgonly/mark", fallback=None),
        dict(one, id="a.gone", origin="ours", current="icons/app/nothing", fallback=None)]}))
    warn = assets.check(mf, known={})["warnings"]
    t.eq([x.split(":")[0] for x in warn if "missing" in x], ["a.gone"],
         "check(): a <folder>/<name> current is fine with one size file or the SVG; only a name with no file warns")
    t.eq([x for x in assets.check(assets.SHARED_FILE, known={})["warnings"] if "missing" in x], [],
         "check(): the shared manifest has no missing current picture (the admin shield's set form included)")
    rep = brand.scan_paths(ROOT, ["nfua_common/data/codepoints.txt", "nfua_common/data/ui-line/SOURCE.txt", "nfua_common/data/ui-line/LICENSE"])
    t.eq([(h["file"], h["line"], h["term"]) for h in rep["hits"]], [], "the new data files hold no brand words")


def test_tray_net_0219():
    """0.2.19: symbol.ethernet / symbol.wifi draw the user's Tray-Net pictures (the user's pick)."""
    d = os.path.join(ROOT, "nfua_common", "data", "tray-net")
    files = sorted(n for n in os.listdir(d) if n.endswith(".svg"))
    t.eq(files, ["disconnected.svg", "wifi-4.svg", "wired-warn.svg", "wired.svg"], "the four pictures are carried (0.2.20: + wired-warn, disconnected)")
    src = open(os.path.join(d, "SOURCE.txt"), encoding="utf-8").read()
    rows = dict(line.split()[::-1] for line in src.splitlines() if re.match(r"^[0-9a-f]{64}  ", line))
    t.eq({n: rows.get(n) for n in files}, {n: hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest() for n in files},
         "SOURCE.txt records their sha256")
    t.ok("CC0" in open(os.path.join(d, "LICENSE")).read(), "with the CC0 note")
    sh = assets.shared()
    for sid, f, srcname in (("symbol.ethernet", "wired.svg", "Taskbar & Tray/Tray-Net/wired"),
                            ("symbol.wifi", "wifi-4.svg", "Taskbar & Tray/Tray-Net/wifi-4"),
                            ("symbol.ethernet-warn", "wired-warn.svg", "Taskbar & Tray/Tray-Net/wired-warn"),
                            ("symbol.network-disconnected", "disconnected.svg", "Taskbar & Tray/Tray-Net/disconnected")):
        s = sh.slot(sid)
        r = sh.resolve(sid, 16)
        t.ok(s["origin"] == "ours" and s["source"] == srcname and s["tint"] and r.kind == "file" and r.path.endswith(f) and r.tint,
             "%s: the Tray-Net %s, tinted, origin ours" % (sid, f), r)
    t.eq((sh.slot("symbol.network")["origin"], sh.slot("symbol.globe")["origin"]), ("free", "free"),
         "symbol.network / symbol.globe stay on their stand-ins")
    t.eq((assets.slot_for_code(0xE839), assets.slot_for_code(0xE701)), ("symbol.ethernet", "symbol.wifi"), "the old code points map to them")
    warn = assets.tinted_svg(sh.resolve("symbol.ethernet-warn", 16).path, "#123456").decode()
    t.ok("#123456" in warn and "#f59e0b" in warn.lower() and "currentColor" not in warn,
         "0.2.20: tinting changes the line art only; the warning badge keeps its own colours")


def test_launcher_id_0225():
    """0.2.25: apps.launcher_id maps the Explorer's launcher ids (phase 2b) by what is installed."""
    from nfua_common import apps
    base = os.path.join(TMP, "launcher-ids")
    user, system = os.path.join(base, "home", ".local", "share"), os.path.join(base, "usr", "share")
    for d in (user, system):
        os.makedirs(os.path.join(d, "applications"), exist_ok=True)
    env = {"HOME": os.path.join(base, "home"), "XDG_DATA_HOME": user, "XDG_DATA_DIRS": system}

    def put(where, launcher):
        w(os.path.join(where, "applications", launcher + ".desktop"), "[Desktop Entry]\nType=Application\n")

    def drop(where, launcher):
        p = os.path.join(where, "applications", launcher + ".desktop")
        if os.path.exists(p):
            os.remove(p)

    L = lambda n: apps.launcher_id(n, environ=env)  # noqa: E731
    t.ok("win10explorer" in apps.table()["launcher"].get("nfua-explorer", []) and
         "win10explorer-this-pc" in apps.table()["launcher"].get("nfua-explorer-this-pc", []),
         "the launcher rows: nfua-explorer <- win10explorer, nfua-explorer-this-pc <- win10explorer-this-pc")
    put(user, "win10explorer")
    put(user, "win10explorer-this-pc")
    t.eq((L("win10explorer"), L("win10explorer.desktop"), L("nfua-explorer"), L("nfua-explorer-this-pc.desktop")),
         ("win10explorer", "win10explorer.desktop", "win10explorer", "win10explorer-this-pc.desktop"),
         "before the Explorer's step: the new id is not installed, so old ids stay and new ones map back")
    put(user, "nfua-explorer")
    t.eq((L("win10explorer"), L("win10explorer.desktop"), L("nfua-explorer")),
         ("nfua-explorer", "nfua-explorer.desktop", "nfua-explorer"),
         "the new launcher installed (user folder): old -> new, the suffix kept as given")
    t.eq(L("win10explorer-this-pc"), "win10explorer-this-pc", "...a row whose new id is not installed keeps the old id")
    drop(user, "nfua-explorer")
    put(system, "nfua-explorer")
    t.eq(L("win10explorer"), "nfua-explorer", "a new launcher in a system folder counts too")
    drop(user, "win10explorer")
    drop(system, "nfua-explorer")
    t.eq(L("nfua-explorer"), "nfua-explorer", "neither installed: the id as given")
    t.eq((L("firefox.desktop"), L("org.gnome.Calculator"), L(""), L(None)), ("firefox.desktop", "org.gnome.Calculator", "", None),
         "ids not in the table come back as given")


def test_assets_release_0210():
    """0.2.10: the release gate (phase 4b): origin, source present under the roots, known hashes."""
    base = os.path.join(TMP, "release")
    roots = os.path.join(base, "roots")
    w(os.path.join(roots, "Set", "one", "png-full", "one_32.png"), "picture one")
    w(os.path.join(base, "app", "cur.png"), "a current picture")
    w(os.path.join(base, "app", "bad.png"), "pretend third-party bytes")
    known = {hashlib.sha256(b"pretend third-party bytes").hexdigest(): "stand-in.png"}

    def man(slots):
        p = os.path.join(base, "app", "slots-%d.json" % len(os.listdir(os.path.join(base, "app"))))
        w(p, json.dumps({"format": 1, "app": "a", "slots": slots}))
        return p
    good = man([dict(slot("a.one"), source="Set/one", current="cur.png")])
    saved = os.environ.get(assets.ENV_ROOTS)
    os.environ[assets.ENV_ROOTS] = roots
    try:
        r = assets.release_check(good, known)
        t.eq((r["ok"], r["problems"], r["counts"]), (True, [], {"slots": 1, "ok": 1}), "a slot of ours with its source found: ok")
        bad = man([dict(slot("a.ms"), origin="microsoft", source="Set/one"), dict(slot("a.unk"), origin="unknown", source="Set/one"),
                   slot("a.nosrc"), dict(slot("a.gone"), source="Set/missing"), dict(slot("a.hash"), source="Set/one", current="bad.png")])
        r = assets.release_check(bad, known)
        t.eq(r["ok"], False, "release gate fails")
        for sid, word in (("a.ms", "origin 'microsoft'"), ("a.unk", "origin 'unknown'"), ("a.nosrc", "no source"),
                          ("a.gone", "not under any source root"), ("a.hash", "known third-party file stand-in.png")):
            t.ok(any(p.startswith(sid + ":") and word in p for p in r["problems"]), "...%s: %s" % (sid, word), r["problems"])
        t.eq(assets.check(bad, known)["problems"], [], "plain check() stays report only (no problems for the same file)")
        env = dict(os.environ, PYTHONPATH=ROOT)
        rc = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--check", bad, "--release"], capture_output=True, text=True, env=env)
        rc2 = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--check", bad], capture_output=True, text=True, env=env)
        rc3 = subprocess.run([sys.executable, "-m", "nfua_common.assets", "--check", good, "--release"], capture_output=True, text=True, env=env)
        t.eq((rc.returncode, rc2.returncode, rc3.returncode), (1, 0, 0), "CLI: --release exits 1 on problems; plain --check 0; a clean one 0")
    finally:
        os.environ.pop(assets.ENV_ROOTS, None) if saved is None else os.environ.__setitem__(assets.ENV_ROOTS, saved)


def test_fresh_user_0241():
    """0.2.41: a brand-new user (neither the new nor any old folder) gets the NEW folders; an old
    folder that exists is still the one used (it holds the user's settings until the move). A fake
    HOME and XDG folders inside the test folder; the library's real table."""
    home = os.path.join(TMP, "fresh-home")
    os.makedirs(home)
    env = {"HOME": home, "XDG_RUNTIME_DIR": os.path.join(TMP, "fresh-run")}
    os.makedirs(env["XDG_RUNTIME_DIR"])
    rows = [("config", "nfua/shell", ".config"), ("state", "nfua/shell", ".local/state"),
            ("cache", "nfua/common", ".cache"), ("runtime", "nfua/taskbar", None)]
    t.ok(all(legacy.old(kind, rel) for kind, rel, _b in rows), "the library's table has old names for these four folders")

    def base(kind, sub):
        return env["XDG_RUNTIME_DIR"] if sub is None else os.path.join(home, sub)
    got = [legacy.xdg_dir(kind, rel, env) for kind, rel, _b in rows]
    t.eq(got, [os.path.join(base(k, b), r) for k, r, b in rows],
         "fresh user, XDG defaults under HOME: the new folders for config, state, cache and runtime (until 0.2.40: the old names)", got)
    t.eq(paths.shell_dir("config", env), os.path.join(home, ".config", "nfua", "shell"), "paths.shell_dir: the new shell folder")
    t.eq(os.listdir(home), [], "...and nothing was made")
    xdg = dict(env, XDG_CONFIG_HOME=os.path.join(TMP, "fresh-cfg"), XDG_STATE_HOME=os.path.join(TMP, "fresh-state"),
               XDG_CACHE_HOME=os.path.join(TMP, "fresh-cache"))
    t.eq(legacy.xdg_dir("config", "nfua/shell", xdg), os.path.join(xdg["XDG_CONFIG_HOME"], "nfua", "shell"),
         "fresh user with XDG_CONFIG_HOME set: the new folder there")
    for kind, rel, sub in rows:                  # an old folder that exists is still used (the move copies it later)
        o = os.path.join(base(kind, sub), legacy.old(kind, rel)[0])
        os.makedirs(o)
        t.eq(legacy.xdg_dir(kind, rel, env), o, "%s: only the old folder exists: the old one (kept)" % kind)
        os.makedirs(os.path.join(base(kind, sub), rel))
        t.eq(legacy.xdg_dir(kind, rel, env), os.path.join(base(kind, sub), rel), "%s: both exist: the new one wins" % kind)


def test_desktop_font_0241():
    """0.2.41: fonts.desktop_font drops the style words at the end of the desktop's font name."""
    P = fonts.parse_font_name
    cases = [("Liberation Sans 10", ("Liberation Sans", 10.0)), ("Liberation Sans Regular 9", ("Liberation Sans", 9.0)),
             ("Test Face Medium 10", ("Test Face", 10.0)), ("Test Face Bold Italic 11", ("Test Face", 11.0)),
             ("Test Face Semi-Bold 10.5", ("Test Face", 10.5)), ("Sans Ultra-Condensed Light 8", ("Sans", 8.0)),
             ("Liberation Sans Narrow 9", ("Liberation Sans Narrow", 9.0)), ("Regular 9", ("Regular", 9.0)),
             ("Family Name Bold, 9", ("Family Name Bold", 9.0)), ("Family A, Family B, Medium 9", ("Family A", 9.0)),
             ("Liberation Sans Regular", ("Liberation Sans", None)), ("Liberation Sans", ("Liberation Sans", None)),
             ("", (None, None)), ("  ", (None, None)), ("Sans 12px", ("Sans", None))]
    for text, want in cases:
        t.eq(P(text), want, "parse_font_name(%r)" % text)
    xs = os.path.join(CFG, "xfce4", "xfconf", "xfce-perchannel-xml", "xsettings.xml")
    w(xs, '<?xml version="1.0" encoding="UTF-8"?>\n<channel name="xsettings" version="1.0">\n'
          ' <property name="Gtk" type="empty">\n  <property name="FontName" type="string" value="Liberation Sans Regular 9"/>\n'
          '  <property name="MonospaceFontName" type="string" value="Liberation Mono Bold 10"/>\n </property>\n</channel>\n')
    try:
        os.environ.pop(fonts.ENV_ROLES_FILE, None)
        t.eq((fonts.desktop_font("ui"), fonts.desktop_font("mono")), (("Liberation Sans", 9.0), ("Liberation Mono", 10.0)),
             "desktop_font: 'Liberation Sans Regular 9' = Liberation Sans 9 (until 0.2.40 the family 'Liberation Sans Regular')")
        r = fonts.resolve("ui")
        t.eq((r["chosen"], r["how"]), ("Liberation Sans", "chosen"), "...so the desktop's own family is used, not a stand-in", r)
    finally:
        os.remove(xs)


def test_brand_self_0249():
    """0.2.49 (N-02 / N-18): agent words banned, devpath detected, nfua-common itself ships 0 hits."""
    rules = brand.load(machine=False, local=False)
    t.ok({"claude", "anthropic", "antigravity", "gemini"} <= set(rules.banned),
         "brand-banned.txt bans agent names")
    for w_bad in ("Claude session", "Anthropic API", "Antigravity runner", "Gemini prompt"):
        t.ok(bool(brand.terms_in(w_bad, rules)), "terms_in flags %r" % w_bad)
    t.eq([lab for lab, _m in brand.personal_in("~/" + "Claude/nfua-common", rules)], ["devpath"],
         "personal_in flags dev-workspace paths as devpath")
    rels = [r for r in brand.repo_files(ROOT) if not r.startswith(("tests/", "docs/", "packaging/")) and not r.endswith(".md")]
    rep = brand.scan_paths(ROOT, rels, rules)
    t.eq((rep["hits"], rep["personal"]), ([], []), "nfua-common shipped files + install-library.py have 0 brand and 0 personal hits",
         (rep["hits"][:5], rep["personal"][:5]))


def test_brand_email_allow_and_rules_fallback_0251():
    """0.2.51: public contact e-mail is allow-listed in brand-banned.txt; brand.load() falls back
    to nfua-shell-dev or raises FileNotFoundError mentioning nfua-shell-dev when missing."""
    local_part = "hinoob" + "fromua"
    addr = local_part + "@gmail.com"
    rules = brand.load(machine=False, local=False)
    t.eq(brand.personal_in("Contact: " + addr, rules), [], "allow-listed public address produces no personal hit")

    # Even if a local rule hashes that address + flags its local-part, allow-list spares it while flagging others
    extra = brand.parse(
        "[personal]\nemail %s\nemail %s\nuser (?<![A-Za-z0-9])%s(?![A-Za-z0-9])\n"
        % (brand.email_hash(addr), brand.email_hash("private.user@example.org"), local_part),
        "local",
    )
    rules.merge(extra)
    t.eq(brand.personal_in("Author: " + addr, rules), [], "allow-listed address spared even with matching personal rules")
    t.eq(brand.personal_in("Private: private.user@example.org", rules), [("email", "<e-mail>")],
         "non-allow-listed hashed email still flagged")

    orig_dev, orig_shell, orig_rules = brand._DEV_RULES, brand._SHELL_DEV_RULES, brand.RULES_FILE
    try:
        missing = os.path.join(TMP, "no-such-rules.txt")
        shell_rules = w(os.path.join(TMP, "shell-dev-brand-banned.txt"), "[banned]\nzorb\n")
        brand._DEV_RULES = missing
        brand._SHELL_DEV_RULES = shell_rules
        brand.RULES_FILE = missing
        t.eq(brand.default_rules_file(), shell_rules, "default_rules_file falls back to _SHELL_DEV_RULES")
        loaded = brand.load(machine=False, local=False)
        t.eq(loaded.banned, ["zorb"], "brand.load() loads from _SHELL_DEV_RULES when dev copy is absent")

        brand._SHELL_DEV_RULES = os.path.join(TMP, "missing-shell-dev-rules.txt")
        err_msg = ""
        try:
            brand.load(machine=False, local=False)
        except FileNotFoundError as e:
            err_msg = str(e)
        t.ok("nfua-shell-dev" in err_msg, "missing rules raises FileNotFoundError mentioning nfua-shell-dev", err_msg)
    finally:
        brand._DEV_RULES, brand._SHELL_DEV_RULES, brand.RULES_FILE = orig_dev, orig_shell, orig_rules


for fn in (test_legacy_table, test_legacy_env, test_paths, test_migrate, test_shell_folder_rule, test_font_roles,
           test_assets_schema, test_assets_resolve, test_assets_user, test_assets_release_0210, test_launcher_id_0225, test_ui_line_0213, test_tray_net_0219, test_fluent_files, test_brand_names, test_dbus, test_brand_rules, test_brand_scan, test_brand_personal, test_brand_personal_029, test_brand_local_0239,
           test_power_stand_ins, test_apps, test_keys_guard, test_safety_022, test_presets_025, test_package_is_clean,
           test_fresh_user_0241, test_desktop_font_0241, test_brand_self_0249, test_brand_email_allow_and_rules_fallback_0251):
    t.section(fn)

rc = t.finish()
if rc == 0 and os.path.realpath(TMP).startswith(os.path.realpath(BASE) + os.sep):
    shutil.rmtree(TMP, ignore_errors=True)
else:
    print("kept:", TMP)
sys.exit(rc)
