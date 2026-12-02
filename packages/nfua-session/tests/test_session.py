"""nfua-session tests (run through tests/all.sh). Every check prints PASS / FAIL; the last line is
"N passed, M failed". Temporary folders only; the real HOME, /usr and /etc are checked unchanged."""
import configparser
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
import xml.etree.ElementTree as ET

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APPS = os.path.dirname(REPO)                    # the folder next to this repo (sibling app repos)
INSTALL = os.path.join(REPO, "install.py")
XFCONF_DIR = "etc/xdg/xdg-nfua/xfce4/xfconf/xfce-perchannel-xml"
STARTER = "usr/libexec/nfua/nfua-session-start"
FRAGMENT = "etc/X11/Xsession.d/70nfua-session-start"
HELPERS_FRAGMENT = "etc/X11/Xsession.d/10nfua-xsession-helpers"
MPV_SHARE = "usr/share/nfua-session/etc/mpv/mpv.conf"
DIVERTED = "/usr/lib/nfua-session/diverted/etc/mpv/mpv.conf"
EXPECTED = sorted([
    "etc/environment.d/50-nfua-editor.conf",
    "etc/fonts/conf.d/55-nfua-monospace.conf",
    HELPERS_FRAGMENT,
    FRAGMENT,
    XFCONF_DIR + "/accessibility.xml",
    XFCONF_DIR + "/keyboards.xml",
    XFCONF_DIR + "/xfce4-keyboard-shortcuts.xml",
    XFCONF_DIR + "/xfce4-session.xml",
    XFCONF_DIR + "/xfwm4.xml",
    XFCONF_DIR + "/xsettings.xml",
    "etc/xdg/xdg-nfua/gtk-3.0/settings.ini",
    "etc/xdg/xdg-nfua/qt6ct/qt6ct.conf",
    "etc/xdg/xdg-nfua/xfce4/helpers.rc",
    STARTER,
    "usr/share/applications/nfua-mimeapps.list",
    MPV_SHARE,
    "usr/share/X11/xorg.conf.d/41-nfua-touchpad.conf",
    "usr/share/xdg-desktop-portal/nfua-portals.conf",
    "usr/share/xsessions/nfua.desktop",
])
LOW_KB = 4718592                               # 4.5 GiB in kB
XFCONFD = "/usr/lib/x86_64-linux-gnu/xfce4/xfconf/xfconfd"
BASE_XFCONF = "/etc/xdg/xfce4/xfconf/xfce-perchannel-xml"

RESULTS = {"pass": 0, "fail": 0}
TMP = tempfile.mkdtemp(prefix="nfua-session-test-")
HOME = os.path.join(TMP, "home")
os.makedirs(HOME)


def check(name, ok, detail=""):
    if ok:
        RESULTS["pass"] += 1
        print("PASS %s" % name, flush=True)
    else:
        RESULTS["fail"] += 1
        print("FAIL %s%s" % (name, (": " + detail) if detail else ""), flush=True)
    return ok


def env(**extra):
    e = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": HOME,
         "XDG_CONFIG_HOME": os.path.join(HOME, ".config"), "XDG_STATE_HOME": os.path.join(HOME, ".local/state"),
         "XDG_DATA_HOME": os.path.join(HOME, ".local/share"), "XDG_CACHE_HOME": os.path.join(HOME, ".cache")}
    e.update(extra)
    return e


def run(argv, **kw):
    kw.setdefault("env", env())
    kw.setdefault("cwd", TMP)
    return subprocess.run(argv, capture_output=True, text=True, timeout=kw.pop("timeout", 120), **kw)


def stage(dest, hotkeys=None):
    argv = [sys.executable, "-I", "-B", INSTALL, "--system", "--destdir", dest]
    if hotkeys is not None:
        hk = os.path.join(TMP, "hk-%d.json" % time.monotonic_ns())
        with open(hk, "w") as f:
            json.dump(hotkeys, f) if not isinstance(hotkeys, str) else f.write(hotkeys)
        argv += ["--hotkeys", hk]
    return run(argv)


def files_under(d):
    out = []
    for root, _dirs, files in os.walk(d):
        for f in files:
            out.append(os.path.relpath(os.path.join(root, f), d))
    return sorted(out)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def sha(p):
    try:
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


# ------------------------------------------------------------------ the real system, before
REAL_HOME = os.path.expanduser("~")
REAL_WATCH = [
    "/usr/share/xsessions/nfua.desktop", "/etc/xdg/xdg-nfua", "/usr/libexec/nfua/nfua-session-start",
    "/usr/share/applications/nfua-mimeapps.list", "/usr/share/xdg-desktop-portal/nfua-portals.conf",
    "/usr/share/nfua-session", "/usr/lib/nfua-session", "/etc/X11/Xsession.d/70nfua-session-start",
    "/var/lib/nfua-session", "/var/backups/nfua-session", "/etc/mpv/mpv.conf", "/var/lib/dpkg/diversions",
    "/etc/fonts/conf.d/55-nfua-monospace.conf",
    os.path.join(REAL_HOME, ".config/qt6ct/qt6ct.conf"),
    os.path.join(REAL_HOME, ".config/xfce4/helpers.rc"),
    os.path.join(REAL_HOME, ".local/state/nfua/session"),
    os.path.join(REAL_HOME, ".local/share/keyrings"),
] + [os.path.join(REAL_HOME, ".config/xfce4/xfconf/xfce-perchannel-xml", c + ".xml")
     for c in ("accessibility", "keyboards", "xfce4-session", "xfwm4", "xsettings", "xfce4-keyboard-shortcuts")]


def fingerprint():
    out = {}
    for p in REAL_WATCH:
        if os.path.isdir(p):
            out[p] = ("dir", sorted(os.listdir(p)))
        else:
            out[p] = (os.path.lexists(p), sha(p))
    return out


BEFORE = fingerprint()


# ------------------------------------------------------------------ xfconf XML helpers
def xfconf_props(path):
    """{"/a/b": (type, value or [values])} of an xfconf channel file (every node, "empty" too)."""
    root = ET.parse(path).getroot()
    out = {}

    def walk(node, prefix):
        for p in node.findall("property"):
            full = prefix + "/" + p.get("name")
            if p.get("type") == "array":
                out[full] = ("array", [v.get("value") for v in p.findall("value")])
            else:
                out[full] = (p.get("type"), p.get("value"))
            walk(p, full)
    walk(root, "")
    return root.get("name"), out


def value(props, key):
    t = props.get(key)
    return None if t is None else t[1]


# ================================================================== 1. staging, layout, isolation
def t_stage():
    d = os.path.join(TMP, "stage")
    r = stage(d)
    check("stage: install.py -I -B --system --destdir exits 0", r.returncode == 0, r.stderr)
    got = files_under(d)
    check("stage: exactly the package's files", got == EXPECTED, "extra %s missing %s" % (
        sorted(set(got) - set(EXPECTED)), sorted(set(EXPECTED) - set(got))))
    check("stage: everything under usr/ or etc/, nothing in /usr/local",
          all(f.startswith(("usr/", "etc/")) and not f.startswith("usr/local/") for f in got))
    modes = {f: os.stat(os.path.join(d, f)).st_mode & 0o7777 for f in got}
    check("stage: the sign-in step is 0755, every other file 0644",
          all(m == (0o755 if f == STARTER else 0o644) for f, m in modes.items()), str(modes))
    dmodes = {os.path.relpath(r_, d): os.stat(r_).st_mode & 0o7777 for r_, _ds, _fs in os.walk(d) if r_ != d}
    check("stage: folders 0755", all(m == 0o755 for m in dmodes.values()), str(dmodes))
    check("stage: nothing written in the (fake) home folder", files_under(HOME) == [], str(files_under(HOME)))
    check("stage: no autostart entry in plain /etc/xdg/autostart", not any(f.startswith("etc/xdg/autostart/") for f in got))
    d2 = os.path.join(TMP, "stage2")
    stage(d2)
    check("stage: two stages are byte-identical", all(sha(os.path.join(d, f)) == sha(os.path.join(d2, f)) for f in got))
    import getpass
    import socket
    words = [re.escape(w) for w in {getpass.getuser(), socket.gethostname(), REAL_HOME} if w and len(w) > 2]
    personal = re.compile("|".join(words + [r"/home/", r"\b(10|172|192)\.\d+\.\d+\.\d+\b",
                                            r"@[a-z0-9-]+\.(com|net|org)"]), re.I)
    hits = [f for f in got if personal.search(read(os.path.join(d, f)))]
    check("stage: no home path, this computer's user or host name, no address in any staged file", not hits, str(hits))
    return d


def t_usage():
    for argv, why in (([], "no arguments"), (["--destdir", TMP + "/u1"], "no --system"),
                      (["--system"], "no --destdir"), (["--system", "--destdir", "/"], "--destdir /"),
                      (["--system", "--destdir", ""], "empty --destdir"),
                      (["--system", "--destdir", TMP + "/u2", "--bogus"], "unknown argument"),
                      (["--system", "--destdir", TMP + "/u3", "--destdir", TMP + "/u4"], "repeated --destdir")):
        r = run([sys.executable, "-I", "-B", INSTALL] + argv)
        check("usage: %s -> exit 2" % why, r.returncode == 2, "rc %d %s" % (r.returncode, r.stdout + r.stderr))
    check("usage: nothing staged by a refused call", not any(os.path.exists(TMP + "/u%d" % i) for i in range(1, 5)))
    r = run([sys.executable, "-I", "-B", INSTALL, "--help"])
    check("usage: --help exits 0 and names --hotkeys", r.returncode == 0 and "--hotkeys" in r.stdout)


# ================================================================== 2. every file and key
def t_session_file(d):
    p = os.path.join(d, "usr/share/xsessions/nfua.desktop")
    cp = configparser.ConfigParser(interpolation=None)
    cp.optionxform = str
    cp.read(p)
    e = cp["Desktop Entry"]
    check("session file: Name NFUA OS, Exec/TryExec startxfce4, Type Application",
          e.get("Name") == "NFUA OS" and e.get("Exec") == "startxfce4" and e.get("TryExec") == "startxfce4"
          and e.get("Type") == "Application")
    check("session file: DesktopNames=NFUA;XFCE (XDG_CURRENT_DESKTOP=NFUA:XFCE)", e.get("DesktopNames") == "NFUA;XFCE")
    check("session file: named nfua.desktop (DESKTOP_SESSION=nfua -> /etc/xdg/xdg-nfua)", os.path.basename(p) == "nfua.desktop")
    dfv = shutil.which("desktop-file-validate")
    if dfv:
        r = run([dfv, p])
        lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
        # the same single complaint as the archive's own xfce.desktop: the validator does not know
        # the session key DesktopNames (display managers read it)
        bad = [l for l in lines if 'key "DesktopNames"' not in l]
        check("session file: desktop-file-validate clean except the session key DesktopNames", not bad, "\n".join(bad))
    else:
        print("SKIP desktop-file-validate not installed")


def t_xfconf_files(d):
    for f in sorted(os.listdir(os.path.join(d, XFCONF_DIR))):
        p = os.path.join(d, XFCONF_DIR, f)
        try:
            name, _props = xfconf_props(p)
            ok, why = name == f[:-4], "channel %r in %s" % (name, f)
        except ET.ParseError as e:
            ok, why = False, str(e)
        check("xfconf: %s parses (ElementTree), channel name = file name" % f, ok, why)
        if shutil.which("xmllint"):
            r = run(["xmllint", "--noout", p])
            check("xfconf: %s xmllint clean" % f, r.returncode == 0 and not r.stderr.strip(), r.stderr)


def t_session_keys(d):
    _n, p = xfconf_props(os.path.join(d, XFCONF_DIR, "xfce4-session.xml"))
    check("xfce4-session: LockCommand = nfua-lockscreen --lock", value(p, "/general/LockCommand") == "nfua-lockscreen --lock")
    check("xfce4-session: Failsafe Count = 2, IsFailsafe", value(p, "/sessions/Failsafe/Count") == "2"
          and value(p, "/sessions/Failsafe/IsFailsafe") == "true")
    check("xfce4-session: failsafe clients = xfwm4, xfsettingsd",
          value(p, "/sessions/Failsafe/Client0_Command") == ["xfwm4"]
          and value(p, "/sessions/Failsafe/Client1_Command") == ["xfsettingsd"])
    masked = all(p.get("/sessions/Failsafe/Client%d_%s" % (i, k)) == ("empty", None)
                 for i in (2, 3, 4) for k in ("Command", "Priority", "PerScreen"))
    check("xfce4-session: the base file's clients 2-4 hidden (type empty)", masked)
    check("xfce4-session: no session saving (residents start from autostart only)",
          value(p, "/general/SaveOnExit") == "false" and value(p, "/general/AutoSave") == "false")
    _n, w = xfconf_props(os.path.join(d, XFCONF_DIR, "xfwm4.xml"))
    check("xfwm4: theme NFUA-100 (the 100 % drawing of the NFUA theme)", value(w, "/general/theme") == "NFUA-100")
    check("xfwm4: title font = the UI role's free face, bold", value(w, "/general/title_font") == "Liberation Sans Bold 9")
    check("xfwm4: edge snapping on (wrap_windows off, tile_on_move on)",
          value(w, "/general/wrap_windows") == "false" and value(w, "/general/tile_on_move") == "true")
    check("xfwm4: compositor off by default (use_compositing false)",
          value(w, "/general/use_compositing") == "false")
    check("xfwm4: centered new windows by default (placement_mode center, placement_ratio 100 int)",
          w.get("/general/placement_mode") == ("string", "center")
          and w.get("/general/placement_ratio") == ("int", "100"), str(w))
    _n, a = xfconf_props(os.path.join(d, XFCONF_DIR, "accessibility.xml"))
    a11y_keys = ("/AccessXKeys", "/StickyKeys", "/SlowKeys", "/BounceKeys", "/MouseEmulation", "/MouseKeys")
    check("accessibility: AccessX / Sticky / Slow / Bounce / Mouse keys all bool false by default",
          all(a.get(k) == ("bool", "false") for k in a11y_keys), str(a))
    _n, kb = xfconf_props(os.path.join(d, XFCONF_DIR, "keyboards.xml"))
    check("keyboards (R32): /Default/Numlock and /Default/RestoreNumlock both bool true by default",
          kb.get("/Default/Numlock") == ("bool", "true")
          and kb.get("/Default/RestoreNumlock") == ("bool", "true"), str(kb))
    _n, x = xfconf_props(os.path.join(d, XFCONF_DIR, "xsettings.xml"))
    check("xsettings: GTK theme Arc-Dark (N-08)", value(x, "/Net/ThemeName") == "Arc-Dark")
    check("xsettings: cursor NFUA-Cursors, 32 px", value(x, "/Gtk/CursorThemeName") == "NFUA-Cursors"
          and value(x, "/Gtk/CursorThemeSize") == "32")
    check("xsettings: icon theme Adwaita (the image's icon theme)", value(x, "/Net/IconThemeName") == "Adwaita")
    check("xsettings (R19): UI font Liberation Sans 10, monospace Noto Mono 10",
          value(x, "/Gtk/FontName") == "Liberation Sans 10" and value(x, "/Gtk/MonospaceFontName") == "Noto Mono 10")
    check("xsettings (R28): /Gtk/EnablePrimaryPaste is bool false by default",
          x.get("/Gtk/EnablePrimaryPaste") == ("bool", "false"), str(x))
    check("xsettings: smoothing on, hintslight", value(x, "/Xft/Antialias") == "1" and value(x, "/Xft/Hinting") == "1"
          and value(x, "/Xft/HintStyle") == "hintslight")
    gtk3 = ini(os.path.join(d, "etc/xdg/xdg-nfua/gtk-3.0/settings.ini"))
    gs = gtk3["Settings"] if gtk3.has_section("Settings") else {}
    check("gtk-3.0/settings.ini: matches Arc-Dark / Adwaita / Liberation Sans 10 / NFUA-Cursors 32 / primary-paste 0",
          gs.get("gtk-theme-name") == "Arc-Dark" and gs.get("gtk-icon-theme-name") == "Adwaita"
          and gs.get("gtk-font-name") == "Liberation Sans 10"
          and gs.get("gtk-cursor-theme-name") == "NFUA-Cursors" and gs.get("gtk-cursor-theme-size") == "32"
          and gs.get("gtk-enable-primary-paste") == "0",
          str(dict(gs)))


def shortcut_props(d):
    return xfconf_props(os.path.join(d, XFCONF_DIR, "xfce4-keyboard-shortcuts.xml"))[1]


def t_shortcuts_empty(d):
    p = shortcut_props(d)
    sys.path.insert(0, REPO)
    import install                                   # noqa: E402  (the tables, read-only)
    sys.path.pop(0)
    custom = {k: v for k, v in p.items() if k.startswith("/commands/custom/")}
    check("shortcuts (no --hotkeys): no program keys, override = true",
          custom == {"/commands/custom/override": ("bool", "true")}, str(custom))
    base_hidden = all(p.get("/commands/default/" + k) == ("empty", None) for k in install.BASE_COMMAND_KEYS)
    sn_hidden = all(p.get("/commands/default/%s/startup-notify" % k) == ("empty", None)
                    for k, has in install.BASE_COMMAND_KEYS.items() if has)
    check("shortcuts: every base program key hidden in /commands/default (and its startup-notify)", base_hidden and sn_hidden)
    expected_wm = {k: a for k, a in install.XFWM4_KEYS if a not in install.XFWM4_CLEARED}
    expected_wm.update(dict(install.NFUA_XFWM4_KEYS))
    for branch in ("default", "custom"):
        wm = {k.split("/", 3)[3]: v[1] for k, v in p.items() if k.startswith("/xfwm4/%s/" % branch) and v[0] == "string"}
        check("shortcuts: /xfwm4/%s has no window cycling key" % branch,
              not set(wm.values()) & {"cycle_windows_key", "cycle_reverse_windows_key", "switch_window_key"}, str(wm))
        check("shortcuts: /xfwm4/%s keeps base + NFUA window manager keys (%d)" % (branch, len(expected_wm)),
              wm == expected_wm)
        check("shortcuts: /xfwm4/%s includes Super desktop/tiling shortcuts (N-03)" % branch,
              wm.get("<Super>d") == "show_desktop_key" and wm.get("<Super>Left") == "tile_left_key"
              and wm.get("<Super>Right") == "tile_right_key" and wm.get("<Super>Up") == "tile_up_key"
              and wm.get("<Super>Down") == "tile_down_key"
              and wm.get("<Super>Page_Up") == "maximize_window_key"
              and wm.get("<Super>Page_Down") == "hide_window_key", str(wm))
    check("shortcuts: Alt+Tab / Alt+Shift+Tab / Super+Tab hidden in /xfwm4/default",
          all(p.get("/xfwm4/default/" + k) == ("empty", None) for k in ("<Alt>Tab", "<Alt><Shift>Tab", "<Super>Tab")))
    check("shortcuts: /xfwm4/custom/override = true", p.get("/xfwm4/custom/override") == ("bool", "true"))


ROWS = [{"package": "nfua-run", "key": "<Super>r", "command": "nfua-run", "startup_notify": False},
        {"package": "nfua-snip", "key": "Print", "command": "nfua-snip", "startup_notify": True},
        {"package": "nfua-cad", "key": "<Primary><Alt>Delete", "command": "nfua-cad --show"},
        {"package": "nfua-alttab", "key": "<Primary><Super>d", "command": "nfua-alttab --desktop new",
         "startup_notify": False}]


def t_shortcuts_rows():
    d = os.path.join(TMP, "stage-hk")
    r = stage(d, ROWS)
    check("hotkeys: 4 rows staged, exit 0", r.returncode == 0 and "4 program key" in r.stdout, r.stdout + r.stderr)
    p = shortcut_props(d)
    for b in ("default", "custom"):
        ok = all(value(p, "/commands/%s/%s" % (b, row["key"])) == row["command"]
                 and value(p, "/commands/%s/%s/startup-notify" % (b, row["key"])) ==
                 ("true" if row.get("startup_notify") else "false") for row in ROWS)
        check("hotkeys: every row in /commands/%s with its startup-notify" % b, ok)
    check("hotkeys: a row's key replaces the base key's hiding entry (<Super>r = nfua-run, startup-notify false)",
          p.get("/commands/default/<Super>r") == ("string", "nfua-run")
          and p.get("/commands/default/<Super>r/startup-notify") == ("bool", "false"))
    check("hotkeys: base keys the rows do not use stay hidden", p.get("/commands/default/<Super>e") == ("empty", None))
    r2 = stage(os.path.join(TMP, "stage-hk2"), list(reversed(ROWS)))
    check("hotkeys: the file does not depend on the row order",
          r2.returncode == 0 and sha(os.path.join(d, XFCONF_DIR, "xfce4-keyboard-shortcuts.xml")) ==
          sha(os.path.join(TMP, "stage-hk2", XFCONF_DIR, "xfce4-keyboard-shortcuts.xml")))
    r3 = stage(os.path.join(TMP, "stage-hk3"), [{"package": "nfua-alttab", "key": "<Alt>Tab", "command": "nfua-alttab"}])
    check("hotkeys: a cleared window manager key (<Alt>Tab) may be taken by a package", r3.returncode == 0, r3.stderr)
    r4 = stage(os.path.join(TMP, "stage-hk4"), [])
    check("hotkeys: an empty list = the table without program keys", r4.returncode == 0 and sha(
        os.path.join(TMP, "stage-hk4", XFCONF_DIR, "xfce4-keyboard-shortcuts.xml")) ==
        sha(os.path.join(TMP, "stage", XFCONF_DIR, "xfce4-keyboard-shortcuts.xml")))
    dropped_rows = ROWS + [
        {"package": "nfua-osd", "key": "XF86MonBrightnessUp", "command": "nfua-osd brightness up"},
        {"package": "nfua-osd", "key": "XF86MonBrightnessDown", "command": "nfua-osd brightness down"},
        {"package": "nfua-voice", "key": "Menu", "command": "nfua-voice"},
        {"package": "nfua-voice", "key": "<Super>C", "command": "nfua-voice"},
        {"package": "nfua-dictate", "key": "Scroll_Lock", "command": "nfua-dictate"},
        {"package": "nfua-dictate", "key": "<Super>h", "command": "nfua-dictate"},
    ]
    r5 = stage(os.path.join(TMP, "stage-hk5"), dropped_rows)
    p5 = shortcut_props(os.path.join(TMP, "stage-hk5")) if r5.returncode == 0 else {}
    ignored = ("XF86MonBrightnessUp", "XF86MonBrightnessDown", "Menu", "Scroll_Lock", "<Super>h", "<Super>c", "<Super>C")
    check("hotkeys (N-20/N-16): brightness and speech default hotkeys are excluded cleanly",
          r5.returncode == 0 and "4 program key" in r5.stdout
          and not any(("/commands/%s/%s" % (b, k)) in p5 for b in ("default", "custom") for k in ignored),
          r5.stdout + r5.stderr)


def t_shortcuts_refused():
    cases = [
        ("duplicate key", [ROWS[0], {"package": "nfua-search", "key": "<Super>r", "command": "nfua-search"}],
         ("nfua-run", "nfua-search")),
        ("same key, other modifier spelling and letter case",
         [{"package": "pkg-a", "key": "<Control><Alt>X", "command": "a"},
          {"package": "pkg-b", "key": "<Alt><Primary>x", "command": "b"}], ("pkg-a", "pkg-b")),
        ("a kept window manager key", [{"package": "pkg-c", "key": "<Alt>F4", "command": "c"}],
         ("pkg-c", "close_window_key")),
        ("an NFUA window manager key (Super+d)", [{"package": "pkg-d", "key": "<Super>d", "command": "d"}],
         ("pkg-d", "show_desktop_key")),
        ("an NFUA tiling key (Super+Left)", [{"package": "pkg-e", "key": "<Super>Left", "command": "e"}],
         ("pkg-e", "tile_left_key")),
        ("not a list", {"package": "x"}, ()),
        ("unknown field", [{"package": "x", "key": "<Super>q", "command": "x", "when": "always"}], ("when",)),
        ("missing command", [{"package": "x", "key": "<Super>q"}], ("command",)),
        ("bad accelerator", [{"package": "x", "key": "Super+q", "command": "x"}], ("accelerator",)),
        ("unknown modifier", [{"package": "x", "key": "<Win>q", "command": "x"}], ("modifier",)),
        ("startup_notify not a bool", [{"package": "x", "key": "<Super>q", "command": "x", "startup_notify": "yes"}],
         ("startup_notify",)),
        ("not JSON", "[{", ()),
    ]
    for i, (why, rows, words) in enumerate(cases):
        d = os.path.join(TMP, "refused-%d" % i)
        r = stage(d, rows)
        check("hotkeys refused (%s): exit 2%s" % (why, ", names " + " + ".join(words) if words else ""),
              r.returncode == 2 and all(w in r.stderr for w in words), "rc %d %s" % (r.returncode, r.stderr))
        check("hotkeys refused (%s): nothing staged" % why, not os.path.exists(d))


def ini(path):
    cp = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    cp.optionxform = str
    cp.read(path)
    return cp


def mime_entries(path):
    out, group = {}, None
    for line in read(path).splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("["):
            group = s
            continue
        k, v = s.split("=", 1)
        out.setdefault(group, {})[k] = [x for x in v.split(";") if x]
    return out


MIME_SOURCES = {    # id -> (repo, committed file, text that proves the id)
    "nfua-photoviewer.desktop": ("nfua-photoviewer", "install.py", 'APP = "nfua-photoviewer"'),
    "nfua-notepad.desktop": ("nfua-notepad", "install.py", 'APP = "nfua-notepad"'),
    "nfua-install.desktop": ("nfua-install", "nfua_install/opener.py", 'DESKTOP_ID = "nfua-install.desktop"'),
    "nfua-games.desktop": ("nfua-games", "nfua_games/__init__.py", 'APP = "nfua-games"'),
    "nfua-fontview.desktop": ("nfua-fontmgr", "install.py", 'VIEWER = "nfua-fontview"'),
    "nfua-explorer.desktop": ("nfua-explorer", "launcher/nfua-explorer.desktop", "[Desktop Entry]"),
}


def git_show(repo, rel):
    d = os.path.join(APPS, repo)
    if not os.path.isdir(d):
        return None
    r = run(["git", "-C", d, "show", "HEAD:" + rel])
    return r.stdout if r.returncode == 0 else None


def staged_entry(repo, app):
    """{key: value} of APP as REPO's own K1 stage writes it (install.py --system --destdir into a temp
    folder, fake HOME), None when the repo is not here or cannot stage."""
    src = os.path.join(APPS, repo, "install.py")
    if not os.path.isfile(src):
        return None
    dest = tempfile.mkdtemp(prefix="stage-%s-" % repo, dir=TMP)
    home = tempfile.mkdtemp(prefix="home-", dir=TMP)
    r = run([sys.executable, "-I", "-B", src, "--system", "--destdir", os.path.join(dest, "out")],
            env=env(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                    XDG_STATE_HOME=os.path.join(home, ".local/state"), XDG_DATA_HOME=os.path.join(home, ".local/share")),
            timeout=180)
    check("mimeapps: %s's stage wrote nothing in its (fake) home" % repo, files_under(home) == [], str(files_under(home)))
    p = os.path.join(dest, "out/usr/share/applications", app)
    if r.returncode != 0 or not os.path.isfile(p):
        return None
    return dict(l.split("=", 1) for l in read(p).splitlines() if "=" in l and not l.startswith("#"))


def t_mimeapps(d):
    p = os.path.join(d, "usr/share/applications/nfua-mimeapps.list")
    m = mime_entries(p)
    check("mimeapps: one group [Default Applications]", list(m) == ["[Default Applications]"])
    dflt = m.get("[Default Applications]", {})
    ids = {v[0] for v in dflt.values()}
    check("mimeapps: one program per type, only the NFUA programs and the media player",
          all(len(v) == 1 for v in dflt.values()) and ids == set(MIME_SOURCES) | {"mpv.desktop"}, str(sorted(ids)))
    for t, app in (("image/png", "nfua-photoviewer.desktop"), ("text/plain", "nfua-notepad.desktop"),
                   ("text/x-python", "nfua-notepad.desktop"), ("text/x-python3", "nfua-notepad.desktop"),
                   ("video/mp4", "mpv.desktop"), ("audio/flac", "mpv.desktop"), ("inode/directory", "nfua-explorer.desktop"),
                   ("application/vnd.debian.binary-package", "nfua-install.desktop"), ("font/ttf", "nfua-fontview.desktop"),
                   ("application/x-msdownload", "nfua-games.desktop"), ("application/zip", "nfua-explorer.desktop")):
        check("mimeapps: %s -> %s" % (t, app), dflt.get(t) == [app])
    image = os.path.join(APPS, "nfua-iso/config/files/common/etc/skel/.config/mimeapps.list")
    if os.path.exists(image):
        check("mimeapps: the same defaults as the image's new-account file (M-27)", mime_entries(image) == m)
    else:
        print("SKIP the image repo is not next to this one")
    seen = 0
    for app, (repo, rel, needle) in MIME_SOURCES.items():
        text = git_show(repo, rel)
        if text is None:
            continue
        seen += 1
        check("mimeapps: %s is the app's real id (%s %s)" % (app, repo, rel), needle in text)
    if not seen:
        print("SKIP the app repos are not next to this one")
    for repo, app in (("nfua-fontmgr", "nfua-fontview.desktop"), ("nfua-install", "nfua-install.desktop")):
        staged = staged_entry(repo, app)
        if staged is None:
            print("SKIP %s cannot be staged here" % repo)
            continue
        claimed = [t for t in staged.get("MimeType", "").split(";") if t]
        ours = sorted(t for t, v in dflt.items() if v == [app])
        check("mimeapps: %s's staged %s exists and lists its types" % (repo, app), len(claimed) >= 5, str(claimed))
        check("mimeapps: every type %s's staged entry lists opens with %s" % (repo, app),
              all(dflt.get(t) == [app] for t in claimed), str([t for t in claimed if dflt.get(t) != [app]]))
        check("mimeapps: every type given to %s is one its staged entry lists" % app,
              set(ours) <= set(claimed), str(sorted(set(ours) - set(claimed))))
    if os.path.exists("/usr/share/applications/mpv.desktop"):
        check("mimeapps: mpv.desktop is the archive package's entry name", True)


def t_portal(d):
    p = os.path.join(d, "usr/share/xdg-desktop-portal/nfua-portals.conf")
    c = ini(p)
    pref = c["preferred"] if c.has_section("preferred") else {}
    check("portal: named nfua-portals.conf (first desktop name of NFUA:XFCE)", os.path.basename(p) == "nfua-portals.conf")
    check("portal: FileChooser = nfua;gtk; default = gtk;",
          pref.get("org.freedesktop.impl.portal.FileChooser") == "nfua;gtk;" and pref.get("default") == "gtk;")
    xfce = "/usr/share/xdg-desktop-portal/xfce-portals.conf"
    if os.path.exists(xfce):
        base = ini(xfce)["preferred"]
        same = all(pref.get(k) == v for k, v in base.items() if k != "org.freedesktop.impl.portal.FileChooser")
        check("portal: every other Xfce choice repeated (this file replaces xfce-portals.conf in the session)", same)


def t_mpv(d):
    p = os.path.join(d, MPV_SHARE)
    text = read(p)
    opts = dict(l.split("=", 1) for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#"))
    check("mpv: vo=gpu-next, gpu-api=opengl, hwdec=auto-safe and nothing else",
          opts == {"vo": "gpu-next", "gpu-api": "opengl", "hwdec": "auto-safe"}, str(opts))
    check("mpv: the file says why (Vulkan tearing on X11, GPUs without Vulkan)",
          "Vulkan" in text and "tear" in text and "OpenGL" in text)
    mpv = shutil.which("mpv")
    if mpv:
        ok = True
        for opt, want in (("--vo=help", "gpu-next"), ("--gpu-api=help", "opengl"), ("--hwdec=help", "auto-safe")):
            r = run([mpv, "--no-config", opt], env=env(), timeout=60)
            ok = ok and want in r.stdout
        check("mpv: the installed mpv knows every value (--vo / --gpu-api / --hwdec help)", ok)
        r = run([mpv, "--no-config", "--include=" + p, "--vo=null", "--ao=null", "--frames=1",
                 "av://lavfi:color=size=16x16:duration=0.1"], env=env(), timeout=60)
        check("mpv: the installed mpv reads the file without an option error", r.returncode == 0 and
              "Error parsing" not in r.stderr + r.stdout, (r.stdout + r.stderr)[-400:])
    else:
        print("SKIP mpv not installed")


# ================================================================== 3. the sign-in step
STANDIN = r'''#!/usr/bin/python3 -I
import json, os, sys
st = os.environ["STANDIN_STATE"]
with open(st) as f:
    cfg = json.load(f)
with open(st + ".log", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
a = sys.argv[1:]
if a == ["--profile", "status", "--json"]:
    print(json.dumps({"current": cfg.get("current", "full"), "applied": cfg.get("applied"),
                      "recommended": "low-ram", "reasons": [], "undo": None, "backups": cfg.get("backups", 0),
                      "outdated": None}))
    sys.exit(0)
if a == ["--profile", "apply", "low-ram", "--yes"]:
    if cfg.get("apply_rc"):
        print("not changed", file=sys.stderr)
        sys.exit(cfg["apply_rc"])
    if cfg.get("record", True):
        cfg.update(applied="low-ram", current="low-ram", backups=cfg.get("backups", 0) + 1)
        with open(st, "w") as f:
            json.dump(cfg, f)
    print("profile Low-RAM: startmenu: off (takes effect at the next login)")
    sys.exit(0)
sys.exit(2)
'''


def starter_case(name, d, kb, cfg=None, standin=True, args=(), runs=1):
    """Run the staged sign-in step with a fake /proc/meminfo, a fake home and a stand-in NFUA Startup.
    Returns (results, calls, state)."""
    case = os.path.join(TMP, "starter-" + name)
    home = os.path.join(case, "home")
    root = os.path.join(case, "root")
    os.makedirs(os.path.join(root, "proc"))
    os.makedirs(home)
    with open(os.path.join(root, "proc/meminfo"), "w") as f:
        f.write("MemTotal:       %d kB\nMemFree:         100000 kB\n" % kb if kb is not None else "garbage\n")
    bindir = os.path.join(case, "bin")
    os.makedirs(bindir)
    st = os.path.join(case, "standin.json")
    with open(st, "w") as f:
        json.dump(cfg or {}, f)
    if standin:
        p = os.path.join(bindir, "nfua-startup")
        with open(p, "w") as f:
            f.write(STANDIN)
        os.chmod(p, 0o755)
    e = {"PATH": bindir + ":/usr/bin:/bin", "HOME": home, "NFUA_SYSROOT": root, "STANDIN_STATE": st, "LANG": "C.UTF-8"}
    res = [subprocess.run([os.path.join(d, STARTER)] + list(args), capture_output=True, text=True, env=e, timeout=60)
           for _ in range(runs)]
    calls = []
    if os.path.exists(st + ".log"):
        calls = [json.loads(l) for l in read(st + ".log").splitlines()]
    sf = os.path.join(home, ".local/state/nfua/session/low-ram.json")
    state = json.loads(read(sf)) if os.path.exists(sf) else None
    other = [f for f in files_under(home) if f != ".local/state/nfua/session/low-ram.json"]
    return res, calls, state, other


APPLY = ["--profile", "apply", "low-ram", "--yes"]
STATUS = ["--profile", "status", "--json"]


def t_starter(d):
    res, calls, state, other = starter_case("big", d, 64 * 1024 * 1024)
    check("sign-in step: 64 GiB -> nothing called, nothing written, silent",
          res[0].returncode == 0 and calls == [] and state is None and not other and not res[0].stderr, res[0].stderr)
    res, calls, state, other = starter_case("small", d, 4 * 1024 * 1024, runs=2)
    check("sign-in step: 4 GiB, never chosen -> status, apply low-ram --yes, status", calls[:3] == [STATUS, APPLY, STATUS], str(calls))
    check("sign-in step: decision recorded as applied", (state or {}).get("decided") == "applied"
          and state.get("profile") == "low-ram", str(state))
    check("sign-in step: the second sign-in calls nothing", len(calls) == 3, str(calls))
    check("sign-in step: exit 0, says what it did once", all(r.returncode == 0 for r in res)
          and "applied" in res[0].stderr and not res[1].stderr, res[0].stderr + res[1].stderr)
    check("sign-in step: writes nothing else in the home folder", not other, str(other))
    res, calls, state, _o = starter_case("edge", d, LOW_KB)
    check("sign-in step: exactly 4.5 GiB counts as small", APPLY in calls, str(calls))
    res, calls, state, _o = starter_case("edge1", d, LOW_KB + 1)
    check("sign-in step: 4.5 GiB + 1 kB counts as big", calls == [] and state is None, str(calls))
    res, calls, state, _o = starter_case("chosen", d, 3 * 1024 * 1024, {"applied": "full", "current": "full", "backups": 1})
    check("sign-in step: a profile chosen before is kept (no apply, recorded as user-choice)",
          APPLY not in calls and (state or {}).get("decided") == "user-choice", "%s %s" % (calls, state))
    res, calls, state, _o = starter_case("custom", d, 3 * 1024 * 1024, {"current": "custom"})
    check("sign-in step: items switched by hand (current custom) are kept",
          APPLY not in calls and (state or {}).get("decided") == "user-choice", "%s %s" % (calls, state))
    res, calls, state, _o = starter_case("norecord", d, 3 * 1024 * 1024, {"record": False}, runs=2)
    check("sign-in step: an apply that NFUA Startup does not record writes no decision and is tried again",
          state is None and calls.count(APPLY) == 2 and all(r.returncode == 0 for r in res), "%s %s" % (calls, state))
    res, calls, state, _o = starter_case("fails", d, 3 * 1024 * 1024, {"apply_rc": 3})
    check("sign-in step: a failed apply -> exit 0 (never stops a sign-in), no decision, says why",
          res[0].returncode == 0 and state is None and "failed" in res[0].stderr, res[0].stderr)
    res, calls, state, _o = starter_case("missing", d, 3 * 1024 * 1024, standin=False)
    check("sign-in step: without NFUA Startup -> nothing, exit 0, silent",
          res[0].returncode == 0 and state is None and not res[0].stderr, res[0].stderr)
    res, calls, state, _o = starter_case("unreadable", d, None)
    check("sign-in step: unreadable meminfo -> full start set, nothing called", calls == [] and res[0].returncode == 0)
    res, calls, state, _o = starter_case("dry", d, 3 * 1024 * 1024, args=["--dry-run"])
    check("sign-in step: --dry-run applies nothing and records nothing, prints the plan",
          APPLY not in calls and state is None and "would run nfua-startup --profile apply low-ram --yes" in res[0].stderr,
          res[0].stderr)
    res, calls, state, _o = starter_case("usage", d, 3 * 1024 * 1024, args=["--bogus"])
    check("sign-in step: unknown argument -> exit 2, nothing called", res[0].returncode == 2 and calls == [])
    # this computer's real (read-only) memory size: a big desktop, so the step leaves it alone
    home = os.path.join(TMP, "starter-real-home")
    os.makedirs(home)
    r = subprocess.run([os.path.join(d, STARTER), "--dry-run"], capture_output=True, text=True,
                       env={"PATH": "/nonexistent", "HOME": home, "LANG": "C.UTF-8"}, timeout=60)
    kb = int(re.search(r"MemTotal:\s+(\d+)", read("/proc/meminfo")).group(1))
    want = "full start set" if kb > LOW_KB else ""
    check("sign-in step: on this computer (real /proc/meminfo, read-only) -> %s" % (want or "small"),
          r.returncode == 0 and want in r.stderr and files_under(home) == [], r.stderr)


def t_fragment(d):
    src = read(os.path.join(d, FRAGMENT))
    name = os.path.basename(FRAGMENT)
    check("Xsession.d: the name passes the session wrapper's file name rule", re.fullmatch(r"[A-Za-z0-9_-]+", name) is not None)
    order = sorted(["55xfce4-session", "60x11-common_xdg_path", name, "75dbus_dbus-launch", "99x11-common_start"])
    check("Xsession.d: sorts after 60x11-common_xdg_path (XDG_CONFIG_DIRS set) and before the session start",
          order.index("60x11-common_xdg_path") < order.index(name) < order.index("99x11-common_start"))
    check("Xsession.d: sh -n", run(["sh", "-n", os.path.join(d, FRAGMENT)]).returncode == 0)
    check("Xsession.d: never exits the sourcing script", not re.search(r"^\s*exit\b", src, re.M))
    signin_path, start_path = "/usr/bin/nfua-filedialog-signin", "/usr/libexec/nfua/nfua-session-start"
    check("Xsession.d: runs the file dialog's sign-in step and the Low-RAM step, each under a time limit",
          re.search(r"timeout \d+ " + re.escape(signin_path), src) is not None
          and re.search(r"timeout \d+ " + re.escape(start_path), src) is not None)
    check("Xsession.d: order = scale step, file dialog step, Low-RAM step",
          src.index(SCALE_STEP) < src.index(signin_path) < src.index(start_path))
    check("Xsession.d: never calls nfua-sysprop-signin (nfua-sysprop's own 45nfua-sysprop-signin does)",
          SYSPROP_STEP not in src and "sysprop-signin --sh" not in src)
    case = os.path.join(TMP, "fragment")
    os.makedirs(case)
    stubs = {"signin": os.path.join(case, "signin"), "start": os.path.join(case, "start")}
    frag = frag_copy(src, case, {signin_path: stubs["signin"], start_path: stubs["start"]})

    def setup(rcs):
        for k, p in stubs.items():
            if os.path.exists(p):
                os.remove(p)
            if rcs.get(k) is not None:
                with open(p, "w") as f:
                    f.write("#!/bin/sh\necho %s >> %s/ran\necho noise-from-%s\nexit %d\n" % (k, case, k, rcs[k]))
                os.chmod(p, 0o755)
        if os.path.exists(case + "/ran"):
            os.remove(case + "/ran")

    def ran():
        return read(case + "/ran").split() if os.path.exists(case + "/ran") else []

    for rcs, sess, want, why in (
            ({"signin": 0, "start": 0}, "nfua", ["signin", "start"], "both steps run, in order"),
            ({"signin": 1, "start": 1}, "nfua", ["signin", "start"], "failing steps: both run, sourcing goes on"),
            ({"signin": None, "start": 0}, "nfua", ["start"], "no file dialog package: its step skipped"),
            ({"signin": 0, "start": None}, "nfua", ["signin"], "no sign-in program: skipped"),
            ({"signin": 0, "start": 0}, "xfce", [], "plain Xfce session: nothing runs"),
            ({"signin": 0, "start": 0}, "", [], "no session name: nothing runs")):
        setup(rcs)
        r = run(["sh", "-c", 'set -e; DESKTOP_SESSION="$1"; . "$2"; echo after', "sh", sess, frag], env=frag_env(case))
        check("Xsession.d: DESKTOP_SESSION=%r, %s" % (sess, why),
              ran() == want and r.stdout.strip().endswith("after"), "%s %r" % (ran(), r.stdout + r.stderr))
    setup({"signin": 0, "start": 0})
    r = run(["sh", "-c", 'DESKTOP_SESSION=nfua; . "$1"', "sh", frag], env=frag_env(case))
    check("Xsession.d: the file dialog step's output stays out of the session log",
          "noise-from-signin" not in r.stdout + r.stderr, r.stdout + r.stderr)


SCALE_STEP, SYSPROP_STEP = "/usr/bin/nfua-scale-signin", "/usr/bin/nfua-sysprop-signin"
FRAG_PROGRAMS = (SCALE_STEP, SYSPROP_STEP, "/usr/bin/nfua-filedialog-signin", "/usr/libexec/nfua/nfua-session-start")


def frag_copy(src, case, mapping):
    """A copy of the hook whose four programs are MAPPING's stand-ins (the rest: a missing path), so a
    test never runs a program of this computer."""
    for prog in FRAG_PROGRAMS:
        src = src.replace(prog, mapping.get(prog, os.path.join(case, "absent" + prog.replace("/", "-"))))
    p = os.path.join(case, "frag-%d" % time.monotonic_ns())
    with open(p, "w") as f:
        f.write(src)
    return p


def frag_env(case, **extra):
    """The environment for sourcing a hook copy: a stand-in dbus-update-activation-environment first on
    PATH (it records its arguments; the real one never sees a test), no session bus."""
    b = os.path.join(case, "bin")
    if not os.path.isdir(b):
        os.makedirs(b)
        with open(os.path.join(b, "dbus-update-activation-environment"), "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s/activation"\n' % case)
        os.chmod(os.path.join(b, "dbus-update-activation-environment"), 0o755)
    return env(PATH=b + ":/usr/bin:/bin", DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent/bus", **extra)


SIGNIN_LOOK_CASES = (
    # (name, stand-in body for the scale step, a sysprop stand-in that must NOT run, want exported / absent)
    ("a missing scale step", None, None, {}),
    ("a working scale step", 'echo "export QT_SCREEN_SCALE_FACTORS=\'2;2\' XCURSOR_SIZE=64 WINIT_X11_SCALE_FACTOR=2"',
     'echo "export SYS=1"', {"QT_SCREEN_SCALE_FACTORS": "2;2", "XCURSOR_SIZE": "64",
                             "WINIT_X11_SCALE_FACTOR": "2", "SYS": None}),
    ("a failing scale step", 'echo "export BROKEN=1"; exit 1', None, {"BROKEN": None}),
    ("a scale step printing text that does not parse", 'echo "export ("; echo "export HALF=1"', None,
     {"HALF": None}),
    ("a hanging scale step (time limit)", 'sleep 60; echo "export LATE=1"', None, {"LATE": None}),
)


def t_signin_look(d):
    """The look and scale steps of the hook with stand-ins: what ends up exported, and that nothing
    stops the sign-in (dash and bash: the session wrapper is bash, Xsession(5) is sh)."""
    src = read(os.path.join(d, FRAGMENT))
    check("Xsession.d: XCURSOR_THEME=NFUA-Cursors, QT_QPA_PLATFORMTHEME=qt6ct, EDITOR=micro, VISUAL=micro exported in NFUA session",
          re.search(r"^\s*XCURSOR_THEME=NFUA-Cursors\s*$", src, re.M) is not None
          and "QT_QPA_PLATFORMTHEME:=qt6ct" in src
          and 'EDITOR="${EDITOR:-micro}"' in src
          and 'VISUAL="${VISUAL:-micro}"' in src
          and "export XCURSOR_THEME QT_QPA_PLATFORMTHEME EDITOR VISUAL" in src)
    for i, (why, scale_body, sys_body, want) in enumerate(SIGNIN_LOOK_CASES):
        case = os.path.join(TMP, "look-%d" % i)
        os.makedirs(case)
        mapping = {}
        for prog, body in ((SCALE_STEP, scale_body), (SYSPROP_STEP, sys_body)):
            if body is not None:
                p = os.path.join(case, os.path.basename(prog))
                with open(p, "w") as f:
                    f.write('#!/bin/sh\n[ "$1" = --sh ] || exit 2\n%s\n' % body)
                os.chmod(p, 0o755)
                mapping[prog] = p
        frag = frag_copy(src, case, mapping)
        for shell in ("sh", "bash"):
            t0 = time.monotonic()
            r = run([shell, "-c", 'set -e; DESKTOP_SESSION=nfua; . "$1"; echo "after"; env', shell, frag],
                    env=frag_env(case), timeout=60)
            got = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
            ok = (r.stdout.splitlines()[:1] == ["after"] and got.get("XCURSOR_THEME") == "NFUA-Cursors"
                  and got.get("QT_QPA_PLATFORMTHEME") == "qt6ct"
                  and got.get("EDITOR") == "micro" and got.get("VISUAL") == "micro"
                  and all(got.get(k) == v for k, v in want.items()))
            check("Xsession.d look step (%s, %s): sign-in goes on, XCURSOR_THEME + QT_QPA_PLATFORMTHEME + EDITOR/VISUAL set%s" % (
                why, shell, "" if not want else ", " + ", ".join("%s %s" % (k, "absent" if v is None else "=" + v)
                                                              for k, v in want.items())),
                  ok and time.monotonic() - t0 < 30, "%r %r" % (r.stdout[:300], r.stderr[-300:]))
    case = os.path.join(TMP, "look-preset")
    os.makedirs(case)
    frag = frag_copy(src, case, {})
    for shell in ("sh", "bash"):
        r = run([shell, "-c", 'set -e; DESKTOP_SESSION=nfua; . "$1"; env', shell, frag],
                env=frag_env(case, QT_QPA_PLATFORMTHEME="custom", EDITOR="nano", VISUAL="vim"))
        got = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
        check("Xsession.d look step (%s): pre-set QT_QPA_PLATFORMTHEME, EDITOR, and VISUAL are preserved" % shell,
              r.returncode == 0 and got.get("QT_QPA_PLATFORMTHEME") == "custom"
              and got.get("EDITOR") == "nano" and got.get("VISUAL") == "vim", r.stdout[-200:] + r.stderr)
    case = os.path.join(TMP, "look-other")
    os.makedirs(case)
    frag = frag_copy(src, case, {})
    r = run(["sh", "-c", 'DESKTOP_SESSION=xfce; . "$1"; env', "sh", frag], env=frag_env(case))
    check("Xsession.d look step: the plain Xfce session gets no XCURSOR_THEME, QT_QPA_PLATFORMTHEME, EDITOR/VISUAL or activation update",
          "XCURSOR_THEME=" not in r.stdout and "QT_QPA_PLATFORMTHEME=" not in r.stdout
          and "EDITOR=" not in r.stdout and "VISUAL=" not in r.stdout
          and not os.path.exists(os.path.join(case, "activation")))
    case = os.path.join(TMP, "look-activation")
    os.makedirs(case)
    frag = frag_copy(src, case, {})
    run(["sh", "-c", 'DESKTOP_SESSION=nfua; . "$1"', "sh", frag], env=frag_env(case))
    act = read(os.path.join(case, "activation")).split() if os.path.exists(os.path.join(case, "activation")) else []
    check("Xsession.d look step: the activation environment gets XDG_CONFIG_DIRS / XDG_DATA_DIRS / QT_QPA_PLATFORMTHEME / EDITOR / VISUAL (systemd too)",
          {"--systemd", "XDG_CONFIG_DIRS", "XDG_DATA_DIRS", "XDG_CURRENT_DESKTOP",
           "XCURSOR_THEME", "QT_QPA_PLATFORMTHEME", "EDITOR", "VISUAL"} <= set(act), str(act))
    for sess, disp, fail_xp, want_xp, why in (
            ("nfua", ":100", False, ["-root", "-f", "_DT_SAVE_MODE", "8s", "-set", "_DT_SAVE_MODE", "xfce4"],
             "NFUA with DISPLAY sets _DT_SAVE_MODE=xfce4"),
            ("nfua", ":100", True, ["-root", "-f", "_DT_SAVE_MODE", "8s", "-set", "_DT_SAVE_MODE", "xfce4"],
             "failing xprop does not stop sign-in"),
            ("nfua", "", False, None, "no DISPLAY skips xprop"),
            ("xfce", ":100", False, None, "plain Xfce session skips xprop")):
        xc = os.path.join(TMP, "look-xprop-%s-%s-%s" % (sess, "d" if disp else "n", int(fail_xp)))
        os.makedirs(os.path.join(xc, "bin"))
        xp_log = os.path.join(xc, "xprop.log")
        xp_bin = os.path.join(xc, "bin/xprop")
        with open(xp_bin, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s"\nexit %d\n' % (xp_log, 1 if fail_xp else 0))
        os.chmod(xp_bin, 0o755)
        xf = frag_copy(src, xc, {})
        xe = frag_env(xc)
        if disp:
            xe["DISPLAY"] = disp
        r = run(["sh", "-c", 'set -e; DESKTOP_SESSION="$1"; . "$2"; echo after', "sh", sess, xf], env=xe, timeout=30)
        got_xp = read(xp_log).strip().split() if os.path.exists(xp_log) else None
        check("Xsession.d _DT_SAVE_MODE (%s)" % why,
              r.returncode == 0 and r.stdout.strip() == "after" and got_xp == want_xp,
              "%d %r %r" % (r.returncode, r.stdout, got_xp))
    check("Xsession.d (R14): no xkbset dependency (AccessX handled directly via libX11 in nfua-session-start)",
          "xkbset" not in src)
    case_sc = os.path.join(TMP, "look-activation-scale")
    os.makedirs(case_sc)
    sc_bin = os.path.join(case_sc, "nfua-scale-signin")
    with open(sc_bin, "w") as f:
        f.write('#!/bin/sh\necho "export QT_SCREEN_SCALE_FACTORS=\'1.5;1.5\' XCURSOR_SIZE=48 WINIT_X11_SCALE_FACTOR=1.5 QT_FONT_DPI=96"\n')
    os.chmod(sc_bin, 0o755)
    frag_sc = frag_copy(src, case_sc, {SCALE_STEP: sc_bin})
    run(["sh", "-c", 'DESKTOP_SESSION=nfua; . "$1"', "sh", frag_sc], env=frag_env(case_sc))
    act_lines = read(os.path.join(case_sc, "activation")).splitlines() if os.path.exists(os.path.join(case_sc, "activation")) else []
    act_tokens = set(" ".join(act_lines).split())
    check("Xsession.d (R20): dbus-update-activation-environment receives WINIT_X11_SCALE_FACTOR + scale vars (--systemd)",
          len(act_lines) >= 2
          and {"--systemd", "QT_SCREEN_SCALE_FACTORS", "XCURSOR_SIZE",
               "WINIT_X11_SCALE_FACTOR", "QT_FONT_DPI"} <= set(act_lines[-1].split())
          and "WINIT_X11_SCALE_FACTOR" in act_tokens, str(act_lines))


def signin_library():
    """The library whose real signin module the scale test runs: the -dev worktree, else main."""
    for name in ("nfua-common-dev", "nfua-common"):
        lib = os.path.join(APPS, name)
        if os.path.isfile(os.path.join(lib, "nfua_common", "signin.py")):
            return lib
    return None


SCALE_INNER = r"""
set -u
export XDG_CONFIG_DIRS="$NFUA_T_STAGE/etc/xdg/xdg-nfua:/etc/xdg"   # what 60x11-common_xdg_path set
export XDG_DATA_DIRS="$NFUA_T_DATA:/usr/share" DESKTOP_SESSION=nfua XDG_CURRENT_DESKTOP=NFUA:XFCE
. "$NFUA_T_FRAG"
echo "after"
for v in XCURSOR_THEME XCURSOR_SIZE QT_SCREEN_SCALE_FACTORS WINIT_X11_SCALE_FACTOR QT_FONT_DPI; do
    eval "echo ENV $v=\${$v-<unset>}"
done
dbus-send --session --dest=org.nfua.TestEnvProbe --print-reply / org.freedesktop.DBus.Peer.Ping >/dev/null 2>&1 || true
for q in "xsettings /Xft/DPI" "xsettings /Gdk/WindowScalingFactor" "xsettings /Gtk/CursorThemeSize" \
         "xsettings /Gtk/CursorThemeName" "xfwm4 /general/theme"; do
    set -- $q
    echo "XF $1:$2=$(timeout 10 xfconf-query -c "$1" -p "$2" 2>/dev/null || echo '<none>')"
done
[ -f "$NFUA_T_CASE/xfconfd.pid" ] && kill "$(cat "$NFUA_T_CASE/xfconfd.pid")" 2>/dev/null
exit 0
"""


def t_signin_scale(d):
    """The real scale step (the library's signin module) sourced through the hook, on a private bus
    whose xfconfd is D-Bus activated: the bus starts WITHOUT the NFUA folders in its activation
    environment, as the user's bus at sign-in, so this also proves the hook hands them over first."""
    lib = signin_library()
    if lib is None:
        print("SKIP the library is not next to this repo")
        return
    if not (os.access(XFCONFD, os.X_OK) and shutil.which("xfconf-query") and shutil.which("dbus-run-session")
            and shutil.which("dbus-update-activation-environment") and os.path.isdir(BASE_XFCONF)):
        print("SKIP xfconfd / xfconf-query / dbus tools / the base xfconf files not installed")
        return
    src = read(os.path.join(d, FRAGMENT))
    for scale_v, shell, want in (
            (1.5, "sh", {"factors": ";".join(["1.5"] * 8), "cursor": "48", "winit": "1.5", "fontdpi": "96", "dpi": "144",
                         "wsf": "1", "theme": "NFUA-150"}),
            (2.0, "bash", {"factors": ";".join(["2"] * 8), "cursor": "64", "winit": "2", "fontdpi": "<unset>", "dpi": "96",
                           "wsf": "2", "theme": "NFUA"})):
        case = tempfile.mkdtemp(prefix="scale-", dir=TMP)
        home = os.path.join(case, "home")
        os.makedirs(os.path.join(home, ".config/nfua/shell"))
        with open(os.path.join(home, ".config/nfua/shell/scale.json"), "w") as f:
            json.dump({"scale": scale_v}, f)
        data = os.path.join(case, "data")
        for t in ("NFUA", "NFUA-100", "NFUA-125", "NFUA-150", "NFUA-175"):
            os.makedirs(os.path.join(data, "themes", t, "xfwm4"))
            open(os.path.join(data, "themes", t, "xfwm4", "themerc"), "w").close()
        os.makedirs(os.path.join(case, "icons"))            # no readable cursor theme: 32 x the scale exactly
        bindir = os.path.join(case, "bin")
        os.makedirs(bindir)
        scale_cmd = os.path.join(bindir, "nfua-scale-signin")
        with open(scale_cmd, "w") as f:                      # as the library's /usr/bin wrapper runs it
            f.write('#!/bin/sh\nexec env PYTHONPATH=%s /usr/bin/python3 -B -m nfua_common.signin "$@"\n' % lib)
        os.chmod(scale_cmd, 0o755)
        svc = os.path.join(case, "services")
        os.makedirs(svc)
        wrap = os.path.join(case, "xfconfd-wrap")
        with open(wrap, "w") as f:                           # records the environment activation gave it
            f.write('#!/bin/sh\necho $$ > "%s/xfconfd.pid"\nenv > "%s/xfconfd.env"\nexec %s\n' % (case, case, XFCONFD))
        os.chmod(wrap, 0o755)
        with open(os.path.join(svc, "org.xfce.Xfconf.service"), "w") as f:
            f.write("[D-BUS Service]\nName=org.xfce.Xfconf\nExec=%s\n" % wrap)
        probe_wrap = os.path.join(case, "probe-wrap")
        with open(probe_wrap, "w") as f:
            f.write('#!/bin/sh\nenv > "%s/probe.env"\nexit 0\n' % case)
        os.chmod(probe_wrap, 0o755)
        with open(os.path.join(svc, "org.nfua.TestEnvProbe.service"), "w") as f:
            f.write("[D-BUS Service]\nName=org.nfua.TestEnvProbe\nExec=%s\n" % probe_wrap)
        run_dir = tempfile.mkdtemp(prefix="nfs-", dir="/tmp")
        os.chmod(run_dir, 0o700)
        conf = os.path.join(case, "bus.conf")
        with open(conf, "w") as f:
            f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
                    '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n<busconfig><type>session</type>'
                    '<listen>unix:dir=%s</listen><servicedir>%s</servicedir><policy context="default">'
                    '<allow send_destination="*"/><allow receive_sender="*"/><allow own="*"/></policy></busconfig>\n'
                    % (run_dir, svc))
        frag = frag_copy(src, case, {SCALE_STEP: scale_cmd})
        inner = os.path.join(case, "inner.sh")
        with open(inner, "w") as f:
            f.write(SCALE_INNER)
        e = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
             "XDG_STATE_HOME": os.path.join(home, ".local/state"), "XDG_DATA_HOME": os.path.join(home, ".local/share"),
             "XDG_RUNTIME_DIR": run_dir, "XCURSOR_PATH": os.path.join(case, "icons"),
             "NFUA_T_STAGE": d, "NFUA_T_DATA": data, "NFUA_T_FRAG": frag, "NFUA_T_CASE": case}
        proc = subprocess.Popen(["dbus-run-session", "--config-file=" + conf, "--", shell, inner], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=e, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)               # our own process group only
            out, err = proc.communicate()
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)
        got = {}
        for line in out.splitlines():
            if line.startswith(("ENV ", "XF ")):
                k, _, v = line[line.index(" ") + 1:].partition("=")
                got[k] = v
        tag = "scale %g, %s" % (scale_v, shell)
        detail = "%r %r" % (got, err[-300:])
        check("scale step (%s): the hook sources the library's real step, the sign-in goes on" % tag,
              out.splitlines()[:1] == ["after"], (out + err)[-400:])
        check("scale step (%s): exports QT_SCREEN_SCALE_FACTORS=%s, XCURSOR_SIZE=%s, WINIT_X11_SCALE_FACTOR=%s, QT_FONT_DPI %s" % (
            tag, want["factors"], want["cursor"], want["winit"], want["fontdpi"]),
              got.get("QT_SCREEN_SCALE_FACTORS") == want["factors"] and got.get("XCURSOR_SIZE") == want["cursor"]
              and got.get("WINIT_X11_SCALE_FACTOR") == want["winit"]
              and got.get("QT_FONT_DPI") == want["fontdpi"], detail)
        penv = {}
        if os.path.exists(os.path.join(case, "probe.env")):
            penv = dict(l.split("=", 1) for l in read(os.path.join(case, "probe.env")).splitlines() if "=" in l)
        check("scale step (%s, R20): D-Bus activated service receives WINIT_X11_SCALE_FACTOR=%s + QT_SCREEN_SCALE_FACTORS + XCURSOR_SIZE" % (
            tag, want["winit"]),
              penv.get("WINIT_X11_SCALE_FACTOR") == want["winit"]
              and penv.get("QT_SCREEN_SCALE_FACTORS") == want["factors"]
              and penv.get("XCURSOR_SIZE") == want["cursor"]
              and (want["fontdpi"] == "<unset>" or penv.get("QT_FONT_DPI") == want["fontdpi"]),
              str({k: penv.get(k) for k in ("WINIT_X11_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "XCURSOR_SIZE", "QT_FONT_DPI")}))
        check("scale step (%s): XCURSOR_THEME=NFUA-Cursors exported" % tag, got.get("XCURSOR_THEME") == "NFUA-Cursors", detail)
        check("scale step (%s): xsettings /Xft/DPI %s, WindowScalingFactor %s, CursorThemeSize %s" % (
            tag, want["dpi"], want["wsf"], want["cursor"]),
              got.get("xsettings:/Xft/DPI") == want["dpi"] and got.get("xsettings:/Gdk/WindowScalingFactor") == want["wsf"]
              and got.get("xsettings:/Gtk/CursorThemeSize") == want["cursor"], detail)
        check("scale step (%s): the frame theme for the scale (%s)" % (tag, want["theme"]),
              got.get("xfwm4:/general/theme") == want["theme"], detail)
        xenv = {}
        if os.path.exists(os.path.join(case, "xfconfd.env")):
            xenv = dict(l.split("=", 1) for l in read(os.path.join(case, "xfconfd.env")).splitlines() if "=" in l)
        check("scale step (%s): the activated xfconfd got the NFUA folders (the session's defaults: cursor NFUA-Cursors)" % tag,
              xenv.get("XDG_CONFIG_DIRS", "").startswith(os.path.join(d, "etc/xdg/xdg-nfua"))
              and got.get("xsettings:/Gtk/CursorThemeName") == "NFUA-Cursors",
              "%r %r" % (xenv.get("XDG_CONFIG_DIRS"), got.get("xsettings:/Gtk/CursorThemeName")))


def _staged_helper_text(repo, desktop_rel):
    """Read a staged helper .desktop from installed /usr/share/xfce4/helpers, or stage REPO(-dev)
    into a throwaway destdir (never touching the real system or HOME)."""
    sys_path = os.path.join("/", desktop_rel)
    if os.path.isfile(sys_path):
        return read(sys_path), sys_path
    for cand in (repo + "-dev", repo):
        src = os.path.join(APPS, cand, "install.py")
        if not os.path.isfile(src):
            continue
        dest = tempfile.mkdtemp(prefix="stage-helper-%s-" % cand, dir=TMP)
        home = tempfile.mkdtemp(prefix="home-helper-", dir=TMP)
        e = env(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                XDG_STATE_HOME=os.path.join(home, ".local/state"), XDG_DATA_HOME=os.path.join(home, ".local/share"))
        lib = signin_library()
        if lib:
            e["NFUA_COMMON"] = lib
        r = run([sys.executable, "-I", "-B", src, "--system", "--destdir", os.path.join(dest, "out")],
                env=e, timeout=180)
        p = os.path.join(dest, "out", desktop_rel)
        if r.returncode == 0 and os.path.isfile(p):
            return read(p), cand
    return None, None


def t_helpers(d, with_x):
    p = os.path.join(d, "etc/xdg/xdg-nfua/xfce4/helpers.rc")
    keys = dict(l.split("=", 1) for l in read(p).splitlines() if l.strip() and not l.startswith("#"))
    check("helpers.rc: FileManager=nfua-explorer and TerminalEmulator=nfua-terminal (the base file's other choices stay)",
          keys == {"FileManager": "nfua-explorer", "TerminalEmulator": "nfua-terminal"}, str(keys))
    text = git_show("nfua-explorer", "install.py")
    if text is None:
        print("SKIP the Explorer repo is not next to this one")
        return
    import ast
    helper = None
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "HELPER":
            helper = ast.literal_eval(node.value)
    check("helpers.rc: the Explorer package stages the helper id nfua-explorer (/usr/share/xfce4/helpers/nfua-explorer.desktop)",
          '"/usr/share/xfce4/helpers/nfua-explorer.desktop"' in text and helper is not None)
    hk = dict(l.split("=", 1) for l in (helper or "").splitlines() if "=" in l)
    check("helpers.rc: that helper is a FileManager helper running nfua-explorer",
          hk.get("Type") == "X-XFCE-Helper" and hk.get("X-XFCE-Category") == "FileManager"
          and hk.get("X-XFCE-Commands") == "nfua-explorer", str(hk))
    term_helper, term_src = _staged_helper_text("nfua-terminal", "usr/share/xfce4/helpers/nfua-terminal.desktop")
    if term_helper is None:
        print("SKIP the Terminal helper (/usr/share/xfce4/helpers/nfua-terminal.desktop or nfua-terminal(-dev)) is not present")
        return
    thk = dict(l.split("=", 1) for l in term_helper.splitlines() if "=" in l)
    check("helpers.rc: NFUA Terminal stages /usr/share/xfce4/helpers/nfua-terminal.desktop (%s)" % term_src,
          thk.get("Type") == "X-XFCE-Helper" and thk.get("X-XFCE-Category") == "TerminalEmulator"
          and thk.get("X-XFCE-Commands") in ("/usr/bin/nfua-terminal", "nfua-terminal")
          and thk.get("X-XFCE-CommandsWithParameter") in ('/usr/bin/nfua-terminal -e "%s"', 'nfua-terminal -e "%s"')
          and thk.get("Icon") == "nfua-terminal", str(thk))
    if not with_x:
        print("SKIP helpers.rc end-to-end launch (needs a hidden X server: tests/all.sh --with-x)")
        return
    tool = shutil.which("xfce4-mime-helper")
    if not (tool and shutil.which("Xvfb") and os.path.exists("/etc/xdg/xfce4/helpers.rc")):
        print("SKIP xfce4-mime-helper / Xvfb / the base helpers.rc not installed")
        return
    case = os.path.join(TMP, "helpers-x")
    for sub in ("data/xfce4/helpers", "home/.config", "bin", "run"):
        os.makedirs(os.path.join(case, sub))
    os.chmod(os.path.join(case, "run"), 0o700)
    with open(os.path.join(case, "data/xfce4/helpers/nfua-explorer.desktop"), "w") as f:
        f.write(helper)
    stub = os.path.join(case, "bin/nfua-explorer")
    with open(stub, "w") as f:
        f.write('#!/bin/sh\necho "$@" > %s/ran\n' % case)
    os.chmod(stub, 0o755)
    term_stub = os.path.join(case, "bin/nfua-terminal")
    with open(term_stub, "w") as f:
        f.write('#!/bin/sh\necho "$@" > %s/ran-term\n' % case)
    os.chmod(term_stub, 0o755)
    with open(os.path.join(case, "data/xfce4/helpers/nfua-terminal.desktop"), "w") as f:
        f.write(term_helper.replace("/usr/bin/nfua-terminal", term_stub))
    xv, disp = hidden_x()
    if xv is None:
        check("helpers.rc end-to-end: a hidden X server (:100 and up) started", False, disp)
        return
    try:
        e = {"PATH": os.path.join(case, "bin") + ":/usr/bin:/bin", "DISPLAY": disp, "LANG": "C.UTF-8",
             "HOME": os.path.join(case, "home"), "XDG_CONFIG_HOME": os.path.join(case, "home/.config"),
             "XDG_CONFIG_DIRS": os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
             "XDG_DATA_DIRS": os.path.join(case, "data") + ":/usr/share", "XDG_RUNTIME_DIR": os.path.join(case, "run"),
             "NO_AT_BRIDGE": "1", "GTK_A11Y": "none"}
        r = subprocess.run([tool, "--launch", "FileManager", "/tmp"], capture_output=True, text=True, env=e, timeout=30)
        for _ in range(50):
            if os.path.exists(case + "/ran"):
                break
            time.sleep(0.1)
        got = read(case + "/ran").strip() if os.path.exists(case + "/ran") else None
        check("helpers.rc end-to-end: the Xfce FileManager helper over the real base helpers.rc opens nfua-explorer",
              r.returncode == 0 and got == "/tmp", "rc %d out %r ran %r" % (r.returncode, r.stderr[-300:], got))
        rt = subprocess.run([tool, "--launch", "TerminalEmulator", "echo ok"], capture_output=True, text=True, env=e, timeout=30)
        for _ in range(50):
            if os.path.exists(case + "/ran-term"):
                break
            time.sleep(0.1)
        got_t = read(case + "/ran-term").strip() if os.path.exists(case + "/ran-term") else None
        check("helpers.rc end-to-end: the Xfce TerminalEmulator helper over the real base helpers.rc opens nfua-terminal",
              rt.returncode == 0 and got_t == "-e echo ok", "rc %d out %r ran %r" % (rt.returncode, rt.stderr[-300:], got_t))
        check("helpers.rc end-to-end: nothing written in the account", files_under(os.path.join(case, "home")) == [],
              str(files_under(os.path.join(case, "home"))))
    finally:
        xv.kill()
        xv.wait()


def t_xdg_dispatch(d, with_x):
    """End-to-end xdg-open / xdg-mime dispatch under XDG_CURRENT_DESKTOP=NFUA:XFCE on a hidden
    screen: without _DT_SAVE_MODE, xdg-open misses xfce and enters open_generic; sourcing
    70nfua-session-start sets _DT_SAVE_MODE=xfce4 so xdg-open dispatches via open_xfce."""
    if not with_x:
        print("SKIP xdg-open dispatch (needs a hidden X server: tests/all.sh --with-x)")
        return
    reqs = (shutil.which("xdg-open"), shutil.which("xdg-mime"), shutil.which("xprop"),
            shutil.which("exo-open"), shutil.which("update-desktop-database"), shutil.which("Xvfb"))
    if not all(reqs):
        print("SKIP xdg-open / xdg-mime / xprop / exo-open / update-desktop-database / Xvfb not installed")
        return
    case = os.path.join(TMP, "xdg-x")
    for sub in ("data/applications", "data/xfce4/helpers", "home/.config", "home/.local/share",
                "exobin", "appbin", "run", "files/sub"):
        os.makedirs(os.path.join(case, sub))
    os.chmod(os.path.join(case, "run"), 0o700)
    txt = os.path.join(case, "files/hello.txt")
    with open(txt, "w") as f:
        f.write("hello nfua\n")
    folder = os.path.join(case, "files/sub")
    # stand-in exo-open logs calls so we can prove which xdg-open branch ran
    exo_log = os.path.join(case, "exo.log")
    exo_stub = os.path.join(case, "exobin/exo-open")
    with open(exo_stub, "w") as f:
        f.write('#!/bin/sh\necho "$*" >> "%s"\n' % exo_log)
    os.chmod(exo_stub, 0o755)
    # stand-in desktop apps matching nfua-mimeapps.list and helpers.rc
    app_log = os.path.join(case, "app.log")
    for app_id, name, mimes in (
            ("nfua-notepad.desktop", "Notepad", "text/plain;"),
            ("nfua-explorer.desktop", "File Explorer", "inode/directory;")):
        launcher = os.path.join(case, "appbin", app_id[:-8])
        with open(launcher, "w") as f:
            f.write('#!/bin/sh\nprintf "%s %%s\\n" "$*" >> "%s"\n' % (app_id[:-8], app_log))
        os.chmod(launcher, 0o755)
        with open(os.path.join(case, "data/applications", app_id), "w") as f:
            f.write("[Desktop Entry]\nType=Application\nName=%s\nExec=%s %%f\nMimeType=%s\n"
                    % (name, launcher, mimes))
    with open(os.path.join(case, "data/xfce4/helpers/nfua-explorer.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=X-XFCE-Helper\nName=File Explorer\n"
                "X-XFCE-Category=FileManager\nX-XFCE-Commands=nfua-explorer\n"
                "X-XFCE-CommandsWithParameter=nfua-explorer \"%s\"\n")
    subprocess.run(["update-desktop-database", os.path.join(case, "data/applications")], check=True)
    xv, disp = hidden_x(noreset=True)
    if xv is None:
        check("xdg dispatch: a hidden X server (:100 and up) started", False, disp)
        return
    try:
        conf = os.path.join(case, "bus.conf")
        run_dir = os.path.join(case, "run")
        with open(conf, "w") as f:
            f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
                    '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n<busconfig><type>session</type>'
                    '<listen>unix:dir=%s</listen><policy context="default"><allow send_destination="*"/>'
                    '<allow receive_sender="*"/><allow own="*"/></policy></busconfig>\n' % run_dir)
        base_env = {
            "DISPLAY": disp, "LANG": "C.UTF-8", "HOME": os.path.join(case, "home"),
            "XDG_CONFIG_HOME": os.path.join(case, "home/.config"),
            "XDG_DATA_HOME": os.path.join(case, "home/.local/share"),
            "XDG_CONFIG_DIRS": os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
            "XDG_DATA_DIRS": os.path.join(d, "usr/share") + ":" + os.path.join(case, "data") + ":/usr/share",
            "XDG_RUNTIME_DIR": run_dir,
            "XDG_CURRENT_DESKTOP": "NFUA:XFCE", "DESKTOP_SESSION": "nfua",
            "NO_AT_BRIDGE": "1", "GTK_A11Y": "none",
        }
        def in_bus(cmd, env_d):
            return subprocess.run(["dbus-run-session", "--config-file=" + conf, "--"] + cmd,
                                  env=env_d, capture_output=True, text=True, timeout=30)
        # 1. Without _DT_SAVE_MODE, xdg-open fails to detect xfce and bypasses exo-open
        env_stub = dict(base_env, PATH=os.path.join(case, "exobin") + ":" + os.path.join(case, "appbin") + ":/usr/bin:/bin",
                        BROWSER="/bin/true")
        in_bus(["xdg-open", txt], env_stub)
        check("xdg dispatch: without _DT_SAVE_MODE, xdg-open misses xfce (does not reach exo-open)",
              not os.path.exists(exo_log), read(exo_log) if os.path.exists(exo_log) else "")
        if os.path.exists(app_log):
            os.remove(app_log)
        # 2. Source 70nfua-session-start (stand-ins for nfua-* steps, real xprop)
        frag = frag_copy(read(os.path.join(d, FRAGMENT)), case, {})
        r_src = subprocess.run(["sh", "-c", '. "$1"', "sh", frag],
                               env=dict(base_env, PATH="/usr/bin:/bin",
                                        DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent/bus"),
                               capture_output=True, text=True, timeout=30)
        r_xp = subprocess.run(["xprop", "-root", "_DT_SAVE_MODE"], env=dict(base_env, PATH="/usr/bin:/bin"),
                              capture_output=True, text=True, timeout=15)
        check("xdg dispatch: 70nfua-session-start sets _DT_SAVE_MODE = xfce4 on root",
              r_src.returncode == 0 and r_xp.stdout.strip() == '_DT_SAVE_MODE(STRING) = "xfce4"',
              "%r %r" % (r_xp.stdout, r_src.stderr))
        # 3. With _DT_SAVE_MODE set, xdg-open detects xfce and calls open_xfce -> exo-open
        r_exo = in_bus(["xdg-open", txt], env_stub)
        got_exo = read(exo_log).splitlines() if os.path.exists(exo_log) else []
        check("xdg dispatch: with _DT_SAVE_MODE, xdg-open under NFUA:XFCE takes open_xfce (exo-open)",
              r_exo.returncode == 0 and got_exo == ["--help", txt],
              "rc %d exo %r err %r" % (r_exo.returncode, got_exo, r_exo.stderr))
        # 4. Real exo-open / xdg-mime / nfua-mimeapps.list / helpers.rc dispatch end-to-end
        if os.path.exists(app_log):
            os.remove(app_log)
        env_real = dict(base_env, PATH=os.path.join(case, "appbin") + ":/usr/bin:/bin")
        r_ft = in_bus(["xdg-mime", "query", "filetype", txt], env_real)
        r_dm_txt = in_bus(["xdg-mime", "query", "default", "text/plain"], env_real)
        r_dm_dir = in_bus(["xdg-mime", "query", "default", "inode/directory"], env_real)
        check("xdg-mime: query filetype and NFUA defaults work under XDG_CURRENT_DESKTOP=NFUA:XFCE",
              r_ft.returncode == 0 and r_ft.stdout.strip() == "text/plain"
              and r_dm_txt.stdout.strip() == "nfua-notepad.desktop"
              and r_dm_dir.stdout.strip() == "nfua-explorer.desktop",
              "%r %r %r" % (r_ft.stdout, r_dm_txt.stdout, r_dm_dir.stdout))
        r_open_txt = in_bus(["xdg-open", txt], env_real)
        r_open_dir = in_bus(["xdg-open", folder], env_real)
        for _ in range(50):
            if os.path.exists(app_log) and len(read(app_log).splitlines()) >= 2:
                break
            time.sleep(0.1)
        launched = read(app_log).splitlines() if os.path.exists(app_log) else []
        check("xdg-open: real open_xfce launches nfua-notepad for text/plain and nfua-explorer for folders",
              r_open_txt.returncode == 0 and r_open_dir.returncode == 0
              and len(launched) == 2 and launched[0] == "nfua-notepad " + txt
              and launched[1] in ("nfua-explorer " + folder, "nfua-explorer file://" + folder),
              "rcs=(%d,%d) launched=%r err=%r" % (r_open_txt.returncode, r_open_dir.returncode,
                                                  launched, r_open_txt.stderr + r_open_dir.stderr))
        check("xdg dispatch: nothing written in the account",
              files_under(os.path.join(case, "home")) == [], str(files_under(os.path.join(case, "home"))))
    finally:
        xv.kill()
        xv.wait()


def hidden_x(noreset=False):
    """A private Xvfb on the first free display from :100 to :119 (never :0-:99 or :120+). (Popen, ":N") or (None, why)."""
    for n in range(100, 120):
        if os.path.exists("/tmp/.X11-unix/X%d" % n) or os.path.exists("/tmp/.X%d-lock" % n):
            continue
        rfd, wfd = os.pipe()
        cmd = ["Xvfb", ":%d" % n, "-screen", "0", "640x480x24", "-nolisten", "tcp", "-displayfd", str(wfd)]
        if noreset:
            cmd.append("-noreset")
        xv = subprocess.Popen(cmd, pass_fds=(wfd,), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"})
        os.close(wfd)
        with os.fdopen(rfd) as f:
            got = f.read().strip()
        if got == str(n):
            return xv, ":%d" % n
        xv.kill()
        xv.wait()
    return None, "no free display from :100 to :119"


# ================================================================== 4. maintainer scripts (fake dpkg root)
MPV_ORIG = "hwdec=vaapi\n"


class FakeRoot:
    def __init__(self, d, name, with_mpv=True):
        self.root = os.path.join(TMP, "dpkg-" + name)
        os.makedirs(os.path.join(self.root, "var/lib/dpkg/info"))
        open(os.path.join(self.root, "var/lib/dpkg/diversions"), "w").close()
        open(os.path.join(self.root, "var/lib/dpkg/status"), "w").close()
        if with_mpv:
            self.put("/etc/mpv/mpv.conf", MPV_ORIG)
            with open(os.path.join(self.root, "var/lib/dpkg/info/mpv.list"), "w") as f:
                f.write("/etc/mpv\n/etc/mpv/mpv.conf\n")
        self.stage = d
        self.scripts = {}
        for s in ("preinst", "postinst", "postrm"):
            frag = read(os.path.join(REPO, "packaging", s))
            p = os.path.join(self.root + "-" + s)
            with open(p, "w") as f:         # what the pipeline's wrapper does with a fragment
                f.write("#!/bin/sh\nset -e\n" + frag + "\nexit 0\n")
            self.scripts[s] = p

    def path(self, p):
        return os.path.join(self.root, p.lstrip("/"))

    def put(self, p, text):
        q = self.path(p)
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "w") as f:
            f.write(text)

    def get(self, p):
        q = self.path(p)
        return read(q) if os.path.isfile(q) else None

    def script(self, name, *args):
        e = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "DPKG_ROOT": self.root,
             "DPKG_ADMINDIR": self.path("/var/lib/dpkg"), "DPKG_MAINTSCRIPT_PACKAGE": "nfua-session"}
        return subprocess.run(["sh", self.scripts[name]] + list(args), env=e, capture_output=True, text=True, timeout=60)

    def unpack(self):
        for f in files_under(self.stage):
            dst = self.path(f)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(self.stage, f), dst)

    def remove_files(self):
        for f in files_under(self.stage):
            if os.path.exists(self.path(f)):
                os.remove(self.path(f))

    def diversions(self):
        r = subprocess.run(["dpkg-divert", "--list"], capture_output=True, text=True,
                           env={"PATH": "/usr/sbin:/usr/bin:/bin", "DPKG_ROOT": self.root,
                                "DPKG_ADMINDIR": self.path("/var/lib/dpkg")})
        return r.stdout.strip()


def t_maintainer(d):
    for s in ("preinst", "postinst", "postrm"):
        text = read(os.path.join(REPO, "packaging", s))
        check("packaging/%s: a fragment (no #!, no exit: the pipeline wraps it), sh -n" % s,
              not text.startswith("#!") and not re.search(r"^\s*exit\b", text, re.M)
              and run(["sh", "-n", os.path.join(REPO, "packaging", s)]).returncode == 0)
    if not shutil.which("dpkg-divert"):
        print("SKIP dpkg-divert not installed")
        return
    ours = read(os.path.join(d, MPV_SHARE))
    fr = FakeRoot(d, "install")
    r = fr.script("preinst", "install")
    check("dpkg: preinst install exit 0", r.returncode == 0, r.stderr)
    check("dpkg: the media player's mpv.conf moved aside (diverted, renamed)",
          fr.get("/etc/mpv/mpv.conf") is None and fr.get(DIVERTED) == MPV_ORIG
          and "nfua-session" in fr.diversions() and DIVERTED in fr.diversions(), fr.diversions())
    fr.unpack()
    r = fr.script("postinst", "configure")
    check("dpkg: postinst configure puts the NFUA mpv.conf in place (0644) and records it",
          r.returncode == 0 and fr.get("/etc/mpv/mpv.conf") == ours
          and os.stat(fr.path("/etc/mpv/mpv.conf")).st_mode & 0o777 == 0o644
          and fr.get("/var/lib/nfua-session/etc_mpv_mpv.conf.sha256") is not None, r.stderr)
    r1 = fr.script("preinst", "upgrade", "0.1.0")
    fr.unpack()
    r2 = fr.script("postinst", "configure", "0.1.0")
    check("dpkg: an upgrade keeps one diversion and refreshes our copy",
          r1.returncode == 0 and r2.returncode == 0 and len(fr.diversions().splitlines()) == 1
          and fr.get("/etc/mpv/mpv.conf") == ours, fr.diversions() + r1.stderr + r2.stderr)
    fr.put("/etc/mpv/mpv.conf", ours + "volume=50\n")
    r = fr.script("postinst", "configure", "0.1.0")
    check("dpkg: a copy changed by hand is left as it is (and said so)",
          r.returncode == 0 and (fr.get("/etc/mpv/mpv.conf") or "").endswith("volume=50\n") and "by hand" in r.stderr, r.stderr)
    fr.put(DIVERTED, "hwdec=vaapi\n# newer package copy\n")      # the media player updated while diverted
    fr.remove_files()
    r = fr.script("postrm", "remove")
    check("dpkg: postrm remove keeps the hand-changed copy in /var/backups and gives mpv its own file back",
          r.returncode == 0 and (fr.get("/var/backups/nfua-session/etc/mpv/mpv.conf") or "").endswith("volume=50\n")
          and fr.get("/etc/mpv/mpv.conf") == "hwdec=vaapi\n# newer package copy\n" and fr.diversions() == "",
          r.stderr + fr.diversions())
    check("dpkg: postrm leaves no empty folders of ours",
          not os.path.exists(fr.path("/usr/lib/nfua-session")) and not os.path.exists(fr.path("/var/lib/nfua-session")))
    r = fr.script("postrm", "purge")
    check("dpkg: postrm purge exit 0", r.returncode == 0, r.stderr)

    fr = FakeRoot(d, "clean-remove")
    fr.script("preinst", "install")
    fr.unpack()
    fr.script("postinst", "configure")
    fr.remove_files()
    r = fr.script("postrm", "remove")
    check("dpkg: removing an untouched install restores the original file exactly, no backup",
          r.returncode == 0 and fr.get("/etc/mpv/mpv.conf") == MPV_ORIG and fr.diversions() == ""
          and not os.path.exists(fr.path("/var/backups/nfua-session")), r.stderr)

    fr = FakeRoot(d, "no-mpv", with_mpv=False)
    r1 = fr.script("preinst", "install")
    fr.unpack()
    r2 = fr.script("postinst", "configure")
    check("dpkg: without the media player installed: diversion registered, our file in place",
          r1.returncode == 0 and r2.returncode == 0 and fr.get("/etc/mpv/mpv.conf") == ours and DIVERTED in fr.diversions(),
          r1.stderr + r2.stderr)
    fr.remove_files()
    r = fr.script("postrm", "remove")
    check("dpkg: ... and its removal leaves /etc/mpv/mpv.conf absent", r.returncode == 0
          and fr.get("/etc/mpv/mpv.conf") is None and fr.diversions() == "", r.stderr)
    fr = FakeRoot(d, "abort")
    fr.script("preinst", "install")
    r = fr.script("postrm", "abort-install")
    check("dpkg: abort-install right after preinst puts the original back",
          r.returncode == 0 and fr.get("/etc/mpv/mpv.conf") == MPV_ORIG and fr.diversions() == "", r.stderr)


# ================================================================== 5. package.toml (K2)
K2_KEYS = {"name", "summary", "description", "section", "architecture", "depends", "recommends", "suggests",
           "conflicts", "replaces", "provides", "version"}


def t_no_gtk_portal(d):
    """Coordinator decision (2026-11-28): GTK_USE_PORTAL is not set for M3 (the portal back end is new)."""
    hits = [f for f in files_under(d) if "GTK_USE_PORTAL" in read(os.path.join(d, f))]
    check("GTK_USE_PORTAL: not set anywhere in the package (M3 decision)", not hits, str(hits))
    check("GTK_USE_PORTAL: the README records it as a later option", "GTK_USE_PORTAL" in read(os.path.join(REPO, "README.md")))


def t_package_toml():
    with open(os.path.join(REPO, "packaging/package.toml"), "rb") as f:
        doc = tomllib.load(f)
    pkg = doc.get("package", {})
    check("package.toml: only K2 tables ([package], [[hotkey]])", set(doc) <= {"package", "hotkey"}, str(set(doc)))
    check("package.toml: only K2 keys", set(pkg) <= K2_KEYS, str(set(pkg) - K2_KEYS))
    check("package.toml: name nfua-session, architecture all, version auto (VERSION file)",
          pkg.get("name") == "nfua-session" and pkg.get("architecture") == "all" and pkg.get("version") == "auto"
          and re.fullmatch(r"\d+\.\d+\.\d+", read(os.path.join(REPO, "VERSION")).strip()) is not None)
    check("package.toml: one-line summary, a description",
          "\n" not in pkg.get("summary", "\n") and len(pkg.get("description", "")) > 40)
    names = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
    lists = [x for k in ("depends", "recommends", "suggests", "conflicts", "replaces", "provides") for x in pkg.get(k, [])]
    check("package.toml: relation lists hold Debian package names", all(names.match(x) for x in lists), str(lists))
    check("package.toml: depends on the session's base parts",
          {"xfce4-session", "xfwm4", "xfconf", "xfce4-settings", "python3",
           "x11-utils", "xdg-utils", "libglib2.0-bin"} <= set(pkg.get("depends", [])))
    check("package.toml: recommends arc-theme alongside adwaita-icon-theme",
          {"arc-theme", "adwaita-icon-theme"} <= set(pkg.get("recommends", [])))
    check("package.toml (R19): recommends fonts-noto-mono (not fonts-cascadia-code)",
          "fonts-noto-mono" in pkg.get("recommends", [])
          and "fonts-cascadia-code" not in pkg.get("recommends", []), str(pkg.get("recommends", [])))
    check("package.toml (R32): recommends numlockx",
          "numlockx" in pkg.get("recommends", []), str(pkg.get("recommends", [])))


# ================================================================== 6. xfconf merge on a private bus
def private_xfconf(config_dirs, channels, user_files=None):
    """{channel: {prop: value}} as a private xfconfd answers with XDG_CONFIG_DIRS=config_dirs and an
    empty (or USER_FILES-seeded) account folder: own session bus in a short private runtime folder."""
    run_dir = tempfile.mkdtemp(prefix="nfs-", dir="/tmp")
    os.chmod(run_dir, 0o700)
    case = tempfile.mkdtemp(prefix="xfconf-", dir=TMP)
    home = os.path.join(case, "home")
    xml_dir = os.path.join(home, ".config/xfce4/xfconf/xfce-perchannel-xml")
    os.makedirs(xml_dir)
    for name, body in (user_files or {}).items():
        with open(os.path.join(xml_dir, name), "w") as f:
            f.write(body)
    conf = os.path.join(case, "bus.conf")
    with open(conf, "w") as f:
        f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
                '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n<busconfig><type>session</type>'
                '<listen>unix:dir=%s</listen><policy context="default"><allow send_destination="*"/>'
                '<allow receive_sender="*"/><allow own="*"/></policy></busconfig>\n' % run_dir)
    script = os.path.join(case, "probe.sh")
    with open(script, "w") as f:
        f.write('%s & XP=$!\nfor i in $(seq 50); do timeout 2 xfconf-query -c %s -l >/dev/null 2>&1 && break; sleep 0.1; done\n'
                'for c in %s; do echo "== $c"; timeout 10 xfconf-query -c "$c" -l -v; done\nkill $XP; wait $XP 2>/dev/null\n'
                % (XFCONFD, channels[0], " ".join(channels)))
    e = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
         "XDG_CONFIG_DIRS": config_dirs, "XDG_DATA_DIRS": "/nonexistent", "XDG_RUNTIME_DIR": run_dir, "LANG": "C"}
    proc = subprocess.Popen(["dbus-run-session", "--config-file=" + conf, "--", "bash", script],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=e, start_new_session=True)
    try:
        out, _err = proc.communicate(timeout=90)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)        # our own process group only (bus + xfconfd)
        out, _err = proc.communicate()
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)
    res, cur = {}, None
    for line in out.splitlines():
        if line.startswith("== "):
            cur = res.setdefault(line[3:], {})
        elif cur is not None and line.startswith("/"):
            k, _, v = line.partition(" ")
            cur[k] = v.strip()
    written = files_under(home)
    return res, written


def t_xfconf_merge(d):
    if not (os.access(XFCONFD, os.X_OK) and shutil.which("xfconf-query") and shutil.which("dbus-run-session")):
        print("SKIP xfconfd / xfconf-query / dbus-run-session not installed")
        return
    # (a) the rule itself, on throwaway channels: per-property merge, first folder wins, "empty" hides
    a, b = os.path.join(TMP, "merge-a"), os.path.join(TMP, "merge-b")
    for root, body in ((a, '<property name="both" type="string" value="from-a"/><property name="hide" type="empty"/>'
                           '<property name="g" type="empty"><property name="only_a" type="string" value="A"/></property>'),
                       (b, '<property name="both" type="string" value="from-b"/><property name="hide" type="string" value="B"/>'
                           '<property name="g" type="empty"><property name="only_b" type="string" value="B"/></property>')):
        os.makedirs(os.path.join(root, "xfce4/xfconf/xfce-perchannel-xml"))
        with open(os.path.join(root, "xfce4/xfconf/xfce-perchannel-xml/probe.xml"), "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?>\n<channel name="probe" version="1.0">%s</channel>\n' % body)
    res, written = private_xfconf(a + ":" + b, ["probe"])
    p = res.get("probe", {})
    check("xfconf merge rule: both folders' properties are merged", p.get("/g/only_a") == "A" and p.get("/g/only_b") == "B", str(p))
    check("xfconf merge rule: the first folder wins per property", p.get("/both") == "from-a", str(p))
    check("xfconf merge rule: type empty in the first folder hides the second folder's value", "/hide" not in p, str(p))
    check("xfconf merge rule: the private xfconfd wrote nothing", written == [], str(written))
    # (b) the staged defaults over this computer's real base files (read-only), as in the NFUA session
    if not os.path.isdir(BASE_XFCONF):
        print("SKIP no base xfconf files in /etc/xdg")
        return
    chans = ["accessibility", "keyboards", "xfce4-session", "xfwm4", "xsettings", "xfce4-keyboard-shortcuts"]
    res, written = private_xfconf(os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg", chans)
    a, kb, s, w, x, k = (res.get(c, {}) for c in chans)
    check("NFUA session view: accessibility defaults false (AccessX, Sticky, Slow, Bounce, Mouse)",
          all(a.get(p) == "false" for p in ("/AccessXKeys", "/StickyKeys", "/SlowKeys",
                                            "/BounceKeys", "/MouseEmulation", "/MouseKeys")), str(a))
    check("NFUA session view (R32): keyboards /Default/Numlock and /Default/RestoreNumlock default true",
          kb.get("/Default/Numlock") == "true" and kb.get("/Default/RestoreNumlock") == "true", str(kb))
    check("NFUA session view: Failsafe = xfwm4 + xfsettingsd only, Count 2",
          s.get("/sessions/Failsafe/Count") == "2" and s.get("/sessions/Failsafe/Client0_Command") == "[xfwm4]"
          and s.get("/sessions/Failsafe/Client1_Command") == "[xfsettingsd]"
          and not [q for q in s if re.match(r"/sessions/Failsafe/Client[2-9]", q)], str(s))
    check("NFUA session view: LockCommand = nfua-lockscreen --lock", s.get("/general/LockCommand") == "nfua-lockscreen --lock")
    check("NFUA session view: xfwm4 theme NFUA-100, title font Liberation Sans Bold 9",
          w.get("/general/theme") == "NFUA-100" and w.get("/general/title_font") == "Liberation Sans Bold 9", str(w))
    check("NFUA session view: xfwm4 compositor off (use_compositing false)",
          w.get("/general/use_compositing") == "false", str(w))
    check("NFUA session view: xfwm4 centered new windows (placement_mode center, placement_ratio 100)",
          w.get("/general/placement_mode") == "center" and w.get("/general/placement_ratio") == "100", str(w))
    check("NFUA session view: theme Arc-Dark, cursor NFUA-Cursors 32, icons Adwaita, fonts Liberation Sans / Noto Mono, primary paste off, smoothing on",
          x.get("/Net/ThemeName") == "Arc-Dark"
          and x.get("/Gtk/CursorThemeName") == "NFUA-Cursors" and x.get("/Gtk/CursorThemeSize") == "32"
          and x.get("/Net/IconThemeName") == "Adwaita" and x.get("/Gtk/FontName") == "Liberation Sans 10"
          and x.get("/Gtk/MonospaceFontName") == "Noto Mono 10"
          and x.get("/Gtk/EnablePrimaryPaste") == "false"
          and x.get("/Xft/Antialias") == "1" and x.get("/Xft/HintStyle") == "hintslight", str(x))
    leaked = [q for q in k if q.startswith("/commands/") and q != "/commands/custom/override"]
    check("NFUA session view: no base program key left (panel menu, app finder, file manager ...)", not leaked, str(leaked))
    cyc = [q for q, v in k.items() if v in ("cycle_windows_key", "cycle_reverse_windows_key", "switch_window_key")]
    check("NFUA session view: no xfwm4 window cycling key", not cyc, str(cyc))
    check("NFUA session view: xfwm4 keeps close / maximize / workspaces and NFUA Super shortcuts",
          k.get("/xfwm4/custom/<Alt>F4") == "close_window_key"
          and k.get("/xfwm4/custom/<Super>d") == "show_desktop_key"
          and k.get("/xfwm4/custom/<Super>Left") == "tile_left_key"
          and k.get("/xfwm4/custom/<Super>Right") == "tile_right_key"
          and k.get("/xfwm4/custom/<Super>Up") == "tile_up_key"
          and k.get("/xfwm4/custom/<Super>Down") == "tile_down_key"
          and k.get("/xfwm4/custom/override") == "true")
    check("NFUA session view: the private xfconfd wrote nothing", written == [], str(written))
    # (c) user opt-in in ~/.config overrides the NFUA accessibility defaults cleanly
    opt_in = ('<?xml version="1.0" encoding="UTF-8"?>\n<channel name="accessibility" version="1.0">\n'
              '  <property name="AccessXKeys" type="bool" value="true"/>\n'
              '  <property name="StickyKeys" type="bool" value="true"/>\n</channel>\n')
    res_u, _wu = private_xfconf(os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg", ["accessibility"],
                                user_files={"accessibility.xml": opt_in})
    au = res_u.get("accessibility", {})
    check("NFUA session view: user opt-in in ~/.config overrides accessibility defaults",
          au.get("/AccessXKeys") == "true" and au.get("/StickyKeys") == "true"
          and au.get("/SlowKeys") == "false", str(au))
    # (d) the plain Xfce session (no xdg-nfua folder) still sees the base files untouched
    res, _w = private_xfconf("/etc/xdg", ["xfce4-session"])
    check("plain Xfce view: its own failsafe session is unchanged",
          res.get("xfce4-session", {}).get("/sessions/Failsafe/Count") == value(
              xfconf_props(os.path.join(BASE_XFCONF, "xfce4-session.xml"))[1], "/sessions/Failsafe/Count"))


def t_base_drift():
    """The hiding entries are only as good as the base file they were made from: compare with this
    computer's base files (the same release as the image)."""
    p = os.path.join(BASE_XFCONF, "xfce4-keyboard-shortcuts.xml")
    if not os.path.exists(p):
        print("SKIP no base shortcuts file")
        return
    sys.path.insert(0, REPO)
    import install                                   # noqa: E402
    sys.path.pop(0)
    _n, b = xfconf_props(p)
    cmds = {q.split("/", 3)[3]: v for q, v in b.items() if q.startswith("/commands/default/") and q.count("/") == 3}
    sn = {q.split("/")[3] for q in b if q.startswith("/commands/default/") and q.endswith("/startup-notify")}
    check("base drift: every base program key is in the hiding table, with its startup-notify",
          set(cmds) == set(install.BASE_COMMAND_KEYS) and sn == {k for k, v in install.BASE_COMMAND_KEYS.items() if v},
          "base %s table %s" % (sorted(set(cmds) ^ set(install.BASE_COMMAND_KEYS)), sorted(sn)))
    wm = {q.split("/", 3)[3]: v[1] for q, v in b.items() if q.startswith("/xfwm4/default/")}
    check("base drift: the window manager table = the base file's", wm == dict(install.XFWM4_KEYS),
          str(sorted(set(wm.items()) ^ set(install.XFWM4_KEYS))))
    check("base drift: the base has no /commands/custom or /xfwm4/custom of its own",
          not [q for q in b if "/custom" in q])
    _n, s = xfconf_props(os.path.join(BASE_XFCONF, "xfce4-session.xml"))
    clients = {int(m.group(1)) for q in s for m in [re.match(r"/sessions/Failsafe/Client(\d+)_", q)] if m}
    check("base drift: the base failsafe session has no client past 4 (2-4 are hidden)", clients <= set(range(5)), str(clients))


def t_library():
    """The defaults follow the library (nfua_common on main next to this repo, read-only)."""
    lib = os.path.join(APPS, "nfua-common")
    if not os.path.isdir(os.path.join(lib, "nfua_common")):
        print("SKIP the library is not next to this repo")
        return
    code = ("import sys, json; sys.path.insert(0, %r)\nfrom nfua_common import fonts, signin\n"
            "print(json.dumps({'ui': fonts.FREE['ui'], 'mono': fonts.FREE['mono'], 'default': fonts.DEFAULT,"
            " 'on': fonts.WANT['on']['xsettings'], 'theme1': signin.theme_for(1.0), 'cursor': signin.CURSOR_BASE,"
            " 'ourtheme': signin.OUR_THEME}))" % lib)
    r = run([sys.executable, "-I", "-B", "-c", code], timeout=60)
    try:
        v = json.loads(r.stdout)
    except ValueError:
        check("library: read its defaults", False, r.stderr[-400:])
        return
    check("library: Liberation Sans is the UI role's free face (Q5: no Selawik package in M3)", "Liberation Sans" in v["ui"])
    check("library (R19): Noto Mono is the monospace role's first free face",
          v["mono"][0] == "Noto Mono" and "Liberation Mono" in v["mono"], str(v["mono"]))
    check("library: smoothing default on = Antialias 1 / hintslight", v["default"] == "on"
          and v["on"] == {"Antialias": "1", "HintStyle": "hintslight"})
    check("library: the 100 % theme is NFUA-100, cursor 32 x scale", v["theme1"] == "NFUA-100" and v["cursor"] == 32
          and v["ourtheme"] == "NFUA")


def t_qt6ct(d):
    p = os.path.join(d, "etc/xdg/xdg-nfua/qt6ct/qt6ct.conf")
    c = ini(p)
    check("qt6ct.conf: dialog_buttons_have_icons=false in [Interface]",
          c.has_section("Interface") and c.get("Interface", "dialog_buttons_have_icons", fallback=None) == "false")
    check("qt6ct.conf: double_click_interval=400 and wheel_scroll_lines=3",
          c.get("Interface", "double_click_interval", fallback=None) == "400"
          and c.get("Interface", "wheel_scroll_lines", fallback=None) == "3")
    check("qt6ct.conf: Appearance style=Fusion, icon_theme=Adwaita, standard_dialogs=xdgdesktopportal",
          c.has_section("Appearance")
          and c.get("Appearance", "style", fallback=None) == "Fusion"
          and c.get("Appearance", "icon_theme", fallback=None) == "Adwaita"
          and c.get("Appearance", "standard_dialogs", fallback=None) == "xdgdesktopportal")
    check("qt6ct.conf (R19): Fonts use Liberation Sans and Noto Mono",
          "Liberation Sans" in c.get("Fonts", "general", fallback="")
          and c.get("Fonts", "fixed", fallback="") == '"Noto Mono,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"',
          str(dict(c["Fonts"]) if c.has_section("Fonts") else {}))
    has_qt6ct = os.path.exists("/usr/lib/x86_64-linux-gnu/qt6/plugins/platformthemes/libqt6ct.so")
    if has_qt6ct:
        case = tempfile.mkdtemp(prefix="qt6ct-", dir=TMP)
        home = os.path.join(case, "home")
        os.makedirs(home)
        code = ("from PyQt6.QtWidgets import QApplication, QMessageBox, QStyle\n"
                "app = QApplication([])\n"
                "hint = app.style().styleHint(QStyle.StyleHint.SH_DialogButtonBox_ButtonsHaveIcons)\n"
                "mb = QMessageBox(QMessageBox.Icon.Question, 'T', 'M', "
                "QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)\n"
                "mb.ensurePolished()\n"
                "print(hint, all(b.icon().isNull() for b in mb.buttons()))\n")
        e = env(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"),
                XDG_CONFIG_DIRS=os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
                QT_QPA_PLATFORM="offscreen", QT_QPA_PLATFORMTHEME="qt6ct")
        r = run([sys.executable, "-I", "-B", "-c", code], env=e, timeout=60)
        check("qt6ct.conf: live qt6ct plugin disables dialog button icons via XDG_CONFIG_DIRS",
              r.returncode == 0 and r.stdout.strip() == "0 True", r.stdout + r.stderr)
    else:
        print("SKIP qt6ct platform plugin not installed")


def t_touchpad(dest):
    p = os.path.join(dest, "usr/share/X11/xorg.conf.d/41-nfua-touchpad.conf")
    text = open(p, encoding="utf-8").read() if os.path.isfile(p) else ""
    want = ('MatchIsTouchpad "on"', 'Driver "libinput"', 'Option "Tapping" "on"',
            'Option "TappingButtonMap" "lrm"', 'Option "DisableWhileTyping" "on"')
    check("touchpad defaults staged cleanly in 41-nfua-touchpad.conf", all(w in text for w in want), text)


def t_xsession_helpers(d):
    """G-16: 10nfua-xsession-helpers defines has_option() for lightdm-session before 30x11-common_xresources."""
    p = os.path.join(d, HELPERS_FRAGMENT)
    src = read(p)
    name = os.path.basename(HELPERS_FRAGMENT)
    check("Xsession.d helpers: file name matches lightdm-session's ^[[:alnum:]_-]+$ rule",
          re.fullmatch(r"[A-Za-z0-9_-]+", name) is not None)
    order = sorted([name, "20x11-common_process-args", "30x11-common_xresources",
                    "75dbus_dbus-launch", "90x11-common_ssh-agent"])
    check("Xsession.d helpers: sorts before 20x11-common_process-args and 30x11-common_xresources",
          order.index(name) == 0)
    check("Xsession.d helpers: sh -n and no exit",
          run(["sh", "-n", p]).returncode == 0 and not re.search(r"^\s*exit\b", src, re.M))
    case = os.path.join(TMP, "xsession-helpers")
    opt_dir = os.path.join(case, "Xsession.options.d")
    os.makedirs(opt_dir)
    opt_file = os.path.join(case, "Xsession.options")
    with open(opt_file, "w") as f:
        f.write("allow-failsafe\nallow-user-resources\nuse-ssh-agent\nuse-session-dbus\n")
    with open(os.path.join(opt_dir, "99-override.conf"), "w") as f:
        f.write("no-use-ssh-agent\n")
    xres_stub = os.path.join(case, "30x11-common_xresources")
    with open(xres_stub, "w") as f:
        f.write("if has_option allow-user-resources; then echo xres-ok; fi\n")
    for shell in ("sh", "bash"):
        script = (
            'set -e; OPTIONFILE="$1"; . "$2"; . "$3"; '
            'has_option allow-failsafe && echo failsafe-yes; '
            'has_option use-session-dbus && echo dbus-yes; '
            'if has_option use-ssh-agent; then echo ssh-yes; else echo ssh-no; fi; '
            'if has_option nonexistent; then echo missing-yes; else echo missing-no; fi'
        )
        r = run([shell, "-c", script, shell, opt_file, p, xres_stub], timeout=15)
        lines = r.stdout.splitlines()
        check("Xsession.d helpers (%s): defines has_option before 30x11-common_xresources without errors" % shell,
              r.returncode == 0 and not r.stderr.strip()
              and lines == ["xres-ok", "failsafe-yes", "dbus-yes", "ssh-no", "missing-no"],
              "%d %r %r" % (r.returncode, lines, r.stderr))
    r_keep = run(["sh", "-c", 'has_option() { echo kept-"$1"; return 0; }; . "$1"; has_option test', "sh", p],
                 timeout=15)
    check("Xsession.d helpers: preserves an already-defined has_option (/etc/X11/Xsession)",
          r_keep.returncode == 0 and r_keep.stdout.strip() == "kept-test", r_keep.stdout + r_keep.stderr)


def t_environment_d(d):
    """M-194: 50-nfua-editor.conf sets EDITOR/VISUAL=micro without overriding existing values."""
    p = os.path.join(d, "etc/environment.d/50-nfua-editor.conf")
    lines = [l.strip() for l in read(p).splitlines() if l.strip() and not l.lstrip().startswith("#")]
    check("environment.d: 50-nfua-editor.conf defines EDITOR and VISUAL with :-micro default",
          lines == ["EDITOR=${EDITOR:-micro}", "VISUAL=${VISUAL:-micro}"], str(lines))
    gen = "/usr/lib/systemd/user-environment-generators/30-systemd-environment-d-generator"
    if not os.access(gen, os.X_OK):
        print("SKIP systemd environment-d generator not installed")
        return
    for why, extra, extra_files, want in (
            ("unset -> micro", {}, {}, ("micro", "micro")),
            ("existing env preserved", {"EDITOR": "nano", "VISUAL": "vim"}, {}, ("nano", "vim")),
            ("later user file overrides", {}, {"99-user.conf": "EDITOR=joe\nVISUAL=joe\n"}, ("joe", "joe"))):
        case = tempfile.mkdtemp(prefix="envd-", dir=TMP)
        ed = os.path.join(case, "cfg/environment.d")
        os.makedirs(ed)
        shutil.copy2(p, os.path.join(ed, "50-nfua-editor.conf"))
        for name, body in extra_files.items():
            with open(os.path.join(ed, name), "w") as f:
                f.write(body)
        r = run([gen], env=env(XDG_CONFIG_HOME=os.path.join(case, "cfg"), **extra), timeout=20)
        got = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l)
        check("environment.d generator (%s)" % why,
              r.returncode == 0 and (got.get("EDITOR"), got.get("VISUAL")) == want,
              "%d %r %r" % (r.returncode, (got.get("EDITOR"), got.get("VISUAL")), r.stderr))


def t_autologin_keyring(d):
    """B5: autologin keyring pre-initialization, existing-keyring preservation, harness gating, and PAM check."""
    import pwd
    me = pwd.getpwuid(os.getuid()).pw_name
    starter = os.path.join(d, STARTER)

    def run_kr(name, lightdm_files=None, acct_body=None, pre_files=None, args=(), extra_env=None, big_ram=True):
        case = tempfile.mkdtemp(prefix="kr-%s-" % name, dir=TMP)
        home = os.path.join(case, "home")
        root = os.path.join(case, "root")
        os.makedirs(os.path.join(root, "proc"))
        os.makedirs(home)
        kb = 16 * 1024 * 1024 if big_ram else 3 * 1024 * 1024
        with open(os.path.join(root, "proc/meminfo"), "w") as f:
            f.write("MemTotal:       %d kB\nMemFree:         100000 kB\n" % kb)
        for rel, body in (lightdm_files or {}).items():
            p = os.path.join(root, rel.lstrip("/"))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(body)
        if acct_body is not None:
            p = os.path.join(root, "var/lib/AccountsService/users", me)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(acct_body)
        kr = os.path.join(home, ".local/share/keyrings")
        if pre_files:
            os.makedirs(kr, mode=0o700, exist_ok=True)
            for fname, body in pre_files.items():
                p = os.path.join(kr, fname)
                with open(p, "w") as f:
                    f.write(body)
                os.chmod(p, 0o600)
        e = {"PATH": "/usr/bin:/bin", "HOME": home, "XDG_DATA_HOME": os.path.join(home, ".local/share"),
             "NFUA_SYSROOT": root, "LANG": "C.UTF-8"}
        if extra_env:
            e.update(extra_env)
        r = subprocess.run([starter] + list(args), capture_output=True, text=True, env=e, timeout=60)
        return r, home, kr, root, e

    # 1. Active autologin via lightdm.conf creates 0700 dir + 0600 passwordless login.keyring + default
    r, home, kr, _root, e1 = run_kr(
        "active",
        lightdm_files={"etc/lightdm/lightdm.conf": "[LightDM]\n[Seat:*]\nautologin-user=%s\n" % me},
    )
    lp, dp = os.path.join(kr, "login.keyring"), os.path.join(kr, "default")
    check("keyring (autologin active, 16 GiB): exit 0 and initialized login.keyring + default",
          r.returncode == 0 and os.path.isfile(lp) and os.path.isfile(dp)
          and (os.stat(kr).st_mode & 0o777) == 0o700
          and (os.stat(lp).st_mode & 0o777) == 0o600
          and (os.stat(dp).st_mode & 0o777) == 0o600
          and read(dp).strip() == "login",
          "%d %r %r" % (r.returncode, r.stderr, files_under(home)))
    lt = read(lp)
    check("keyring: login.keyring is unlocked passwordless format (display-name=login, lock-on-idle=false)",
          "[keyring]" in lt and "display-name=login" in lt and "lock-on-idle=false" in lt and "lock-after=false" in lt,
          lt)

    # 2. Idempotent second run leaves existing login.keyring untouched and silent
    h_before = sha(lp)
    r2 = subprocess.run([starter], capture_output=True, text=True, env=e1, timeout=60)
    check("keyring: second run keeps existing login.keyring unchanged and silent",
          r2.returncode == 0 and sha(lp) == h_before and not r2.stderr, "%r %r" % (r2.stderr, sha(lp)))

    # 3. Overridden/cleared autologin in lightdm.conf wins over conf.d -> no keyring created
    r_clr, h_clr, _, _, _ = run_kr(
        "cleared",
        lightdm_files={
            "etc/lightdm/lightdm.conf.d/10-auto.conf": "[Seat:*]\nautologin-user=%s\n" % me,
            "etc/lightdm/lightdm.conf": "[Seat:*]\nautologin-user=\n",
        },
    )
    check("keyring: autologin-user= in lightdm.conf clears conf.d -> nothing created",
          r_clr.returncode == 0 and files_under(h_clr) == [] and not r_clr.stderr,
          "%r %r" % (files_under(h_clr), r_clr.stderr))

    # 4. Autologin for a different user -> nothing created
    r_oth, h_oth, _, _, _ = run_kr(
        "other-user",
        lightdm_files={"etc/lightdm/lightdm.conf": "[Seat:*]\nautologin-user=%s_other\n" % me},
    )
    check("keyring: autologin for another user -> nothing created",
          r_oth.returncode == 0 and files_under(h_oth) == [] and not r_oth.stderr,
          str(files_under(h_oth)))

    # 5. Non-autologin (commented out) -> nothing created
    r_off, h_off, _, _, _ = run_kr(
        "off",
        lightdm_files={"etc/lightdm/lightdm.conf": "[Seat:*]\n#autologin-user=%s\n" % me},
    )
    check("keyring: commented autologin-user (password login) -> nothing created",
          r_off.returncode == 0 and files_under(h_off) == [], str(files_under(h_off)))

    # 6. AccountsService AutomaticLoginEnable=true fallback when lightdm.conf sets no autologin-user
    r_as, h_as, kr_as, _, _ = run_kr(
        "acct",
        lightdm_files={"etc/lightdm/lightdm.conf": "[LightDM]\n[Seat:*]\nuser-session=nfua\n"},
        acct_body="[User]\nAutomaticLoginEnable=true\n",
    )
    check("keyring: AccountsService fallback initializes keyring when LightDM has no autologin-user",
          r_as.returncode == 0 and os.path.isfile(os.path.join(kr_as, "login.keyring"))
          and read(os.path.join(kr_as, "default")).strip() == "login", r_as.stderr)

    # 7. Existing login.keyring or custom default keyring is NEVER altered
    sentinel = "[keyring]\ndisplay-name=login\ncustom-encrypted=1\n"
    r_ex, _, kr_ex, _, _ = run_kr(
        "existing",
        lightdm_files={"etc/lightdm/lightdm.conf": "[Seat:*]\nautologin-user=%s\n" % me},
        pre_files={"login.keyring": sentinel},
    )
    check("keyring: existing login.keyring is never modified (even without default file)",
          r_ex.returncode == 0 and read(os.path.join(kr_ex, "login.keyring")) == sentinel
          and not os.path.exists(os.path.join(kr_ex, "default")), r_ex.stderr)

    r_cust, _, kr_cust, _, _ = run_kr(
        "custom-default",
        lightdm_files={"etc/lightdm/lightdm.conf": "[Seat:*]\nautologin-user=%s\n" % me},
        pre_files={"default": "work", "work.keyring": "[keyring]\ndisplay-name=work\n"},
    )
    check("keyring: existing custom default keyring is never altered",
          r_cust.returncode == 0 and not os.path.exists(os.path.join(kr_cust, "login.keyring"))
          and read(os.path.join(kr_cust, "default")) == "work", r_cust.stderr)

    # 8. user.keystore alone (no *.keyring) still allows creating login.keyring + default
    r_ks, _, kr_ks, _, _ = run_kr(
        "keystore",
        lightdm_files={"etc/lightdm/lightdm.conf": "[Seat:*]\nautologin-user=%s\n" % me},
        pre_files={"user.keystore": "trust-data"},
    )
    check("keyring: user.keystore alone does not block login.keyring creation",
          r_ks.returncode == 0 and os.path.isfile(os.path.join(kr_ks, "login.keyring"))
          and read(os.path.join(kr_ks, "user.keystore")) == "trust-data", r_ks.stderr)

    # 9. --dry-run writes nothing
    r_dry, h_dry, _, _, _ = run_kr(
        "dry",
        lightdm_files={"etc/lightdm/lightdm.conf": "[Seat:*]\nautologin-user=%s\n" % me},
        args=["--dry-run"],
    )
    check("keyring: --dry-run prints plan and writes nothing",
          r_dry.returncode == 0 and "would initialize unlocked default keyring" in r_dry.stderr
          and files_under(h_dry) == [], "%r %r" % (r_dry.stderr, files_under(h_dry)))

    # 10. Test harness / automation gating: missing NFUA_SYSROOT or real home target is blocked
    case_g = tempfile.mkdtemp(prefix="kr-gate-", dir=TMP)
    home_g = os.path.join(case_g, "home")
    os.makedirs(home_g)
    for gvar in ({"NFUA_HARNESS": "1"}, {"QT_QPA_PLATFORM": "offscreen"}):
        eg = {"PATH": "/usr/bin:/bin", "HOME": home_g, "XDG_DATA_HOME": os.path.join(home_g, ".local/share"),
              "LANG": "C.UTF-8", **gvar}
        rg = subprocess.run([starter], capture_output=True, text=True, env=eg, timeout=60)
        check("keyring gate (%s without NFUA_SYSROOT): skipped, writes nothing" % next(iter(gvar)),
              rg.returncode == 0 and files_under(home_g) == [], "%r %r" % (files_under(home_g), rg.stderr))
    # Also test real-home guard via direct import of _keyring_gate (never touching real HOME)
    gate_code = (
        "import importlib.machinery, importlib.util, os\n"
        "loader = importlib.machinery.SourceFileLoader('sess', %r)\n"
        "spec = importlib.util.spec_from_loader('sess', loader)\n"
        "m = importlib.util.module_from_spec(spec); loader.exec_module(m)\n"
        "os.environ['NFUA_HARNESS'] = '1'\n"
        "os.environ['NFUA_SYSROOT'] = '/tmp/fake-sysroot'\n"
        "print('REAL:', bool(m._keyring_gate(os.path.join(%r, '.local/share/keyrings'))))\n"
        "print('FAKE:', m._keyring_gate(%r))\n"
    ) % (starter, REAL_HOME, os.path.join(home_g, ".local/share/keyrings"))
    rg2 = run([sys.executable, "-I", "-B", "-c", gate_code])
    check("keyring gate: blocks real-home target even when NFUA_SYSROOT is set, allows fake home",
          rg2.returncode == 0 and "REAL: True" in rg2.stdout and "FAKE: None" in rg2.stdout,
          rg2.stdout + rg2.stderr)
    lib = signin_library()
    if lib is not None:
        r_keys = run([sys.executable, "-I", "-B", "-c",
                      "import sys, json; sys.path.insert(0, %r); from nfua_common import automation; "
                      "print(json.dumps({'keys': automation.keys(), 'tree': automation.agent_in_tree()}))" % lib])
        info = json.loads(r_keys.stdout) if r_keys.returncode == 0 and r_keys.stdout.strip() else {}
        akeys = info.get("keys", [])
        ea = {"PATH": "/usr/bin:/bin", "HOME": home_g, "XDG_DATA_HOME": os.path.join(home_g, ".local/share"),
              "LANG": "C.UTF-8", "PYTHONPATH": lib}
        ea.update({k: os.environ[k] for k in akeys if k in os.environ})
        ra = subprocess.run([sys.executable, "-B", starter], capture_output=True, text=True, env=ea, timeout=60)
        check("keyring gate (automation env without NFUA_SYSROOT): skipped, writes nothing",
              ra.returncode == 0 and files_under(home_g) == [], "%r %r" % (files_under(home_g), ra.stderr))

        # Run WITHOUT agent env vars and WITH PYTHONPATH=nfua-common so _in_automation() exercises agent_in_tree()
        case_lib = tempfile.mkdtemp(prefix="kr-lib-", dir=TMP)
        home_lib = os.path.join(case_lib, "home")
        root_lib = os.path.join(case_lib, "root")
        os.makedirs(os.path.join(root_lib, "proc"))
        os.makedirs(os.path.join(root_lib, "etc/lightdm"))
        os.makedirs(home_lib)
        with open(os.path.join(root_lib, "proc/meminfo"), "w") as f:
            f.write("MemTotal:       16777216 kB\nMemFree:         100000 kB\n")
        with open(os.path.join(root_lib, "etc/lightdm/lightdm.conf"), "w") as f:
            f.write("[Seat:*]\nautologin-user=%s\n" % me)
        e_notree_env = {"PATH": "/usr/bin:/bin", "HOME": home_lib,
                        "XDG_DATA_HOME": os.path.join(home_lib, ".local/share"),
                        "NFUA_SYSROOT": root_lib, "LANG": "C.UTF-8", "PYTHONPATH": lib}
        rl = subprocess.run([sys.executable, "-B", starter], capture_output=True, text=True, env=e_notree_env, timeout=60)
        check("keyring (with nfua_common, no agent env vars, isolated NFUA_SYSROOT + fake HOME): agent_in_tree() works cleanly",
              rl.returncode == 0 and "TypeError" not in rl.stderr
              and os.path.isfile(os.path.join(home_lib, ".local/share/keyrings/login.keyring"))
              and os.path.isfile(os.path.join(home_lib, ".local/share/keyrings/default")),
              "%d %r" % (rl.returncode, rl.stderr))
        if info.get("tree") is not None:
            home_g2 = os.path.join(case_lib, "home-no-sysroot")
            os.makedirs(home_g2)
            e_nosys = {"PATH": "/usr/bin:/bin", "HOME": home_g2,
                       "XDG_DATA_HOME": os.path.join(home_g2, ".local/share"),
                       "LANG": "C.UTF-8", "PYTHONPATH": lib}
            rns = subprocess.run([sys.executable, "-B", starter], capture_output=True, text=True, env=e_nosys, timeout=60)
            check("keyring gate (agent_in_tree active, no agent env vars, no NFUA_SYSROOT): skipped, writes nothing",
                  rns.returncode == 0 and "TypeError" not in rns.stderr and files_under(home_g2) == [],
                  "%r %r" % (files_under(home_g2), rns.stderr))

    # 11. End-to-end Secret Service test in isolated dbus-run-session (no gcr-prompter popup!)
    if all(shutil.which(cmd) for cmd in ("dbus-run-session", "gdbus", "secret-tool", "gnome-keyring-daemon")):
        r_e2e, h_e2e, _kr_e2e, _root_e2e, _e_e2e = run_kr(
            "e2e",
            lightdm_files={"etc/lightdm/lightdm.conf": "[Seat:*]\nautologin-user=%s\n" % me},
        )
        run_dir = tempfile.mkdtemp(prefix="nfkr-", dir="/tmp")
        os.chmod(run_dir, 0o700)
        try:
            e_bus = {
                "PATH": "/usr/bin:/bin", "HOME": h_e2e,
                "XDG_DATA_HOME": os.path.join(h_e2e, ".local/share"),
                "XDG_CONFIG_HOME": os.path.join(h_e2e, ".config"),
                "XDG_RUNTIME_DIR": run_dir, "LANG": "C.UTF-8",
            }
            script = (
                "set -e\n"
                "gdbus call --session --dest org.freedesktop.secrets --object-path /org/freedesktop/secrets "
                "--method org.freedesktop.Secret.Service.ReadAlias default\n"
                "gdbus call --session --dest org.freedesktop.secrets --object-path /org/freedesktop/secrets "
                "--method org.freedesktop.Secret.Service.Unlock \"[objectpath '/org/freedesktop/secrets/collection/login']\"\n"
                "gdbus call --session --dest org.freedesktop.secrets --object-path /org/freedesktop/secrets/collection/login "
                "--method org.freedesktop.DBus.Properties.Get org.freedesktop.Secret.Collection Locked\n"
                "printf 'browser-secret' | secret-tool store --label='Browser Safe Storage' application browser_test\n"
                "echo GOT=$(secret-tool lookup application browser_test)\n"
            )
            rb = subprocess.run(["dbus-run-session", "--", "sh", "-c", script],
                                env=e_bus, capture_output=True, text=True, timeout=30)
            check("keyring e2e (dbus-run-session + secret-tool): unlocks without prompt and stores/reads secrets",
                  r_e2e.returncode == 0 and rb.returncode == 0
                  and "/org/freedesktop/secrets/collection/login" in rb.stdout
                  and "(<false>,)" in rb.stdout and "GOT=browser-secret" in rb.stdout,
                  "%s\n%s" % (rb.stdout, rb.stderr))
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)
    else:
        print("SKIP keyring e2e (dbus-run-session / gdbus / secret-tool / gnome-keyring-daemon not installed)")

    # 12. PAM verification on host (read-only): /etc/pam.d/lightdm unlocks password logins
    pam_lightdm = "/etc/pam.d/lightdm"
    if os.path.isfile(pam_lightdm):
        pam_txt = read(pam_lightdm)
        has_auth = re.search(r"^\s*-?auth\s+.*\bpam_gnome_keyring\.so\b", pam_txt, re.M) is not None
        has_sess = re.search(r"^\s*-?session\s+.*\bpam_gnome_keyring\.so\b.*\bauto_start\b", pam_txt, re.M) is not None
        check("PAM (/etc/pam.d/lightdm, read-only): auth + session pam_gnome_keyring.so auto_start present",
              has_auth and has_sess, pam_txt)
    else:
        print("SKIP /etc/pam.d/lightdm not present")


def t_fontconfig(d):
    """R19: 55-nfua-monospace.conf prefers Noto Mono (fallback Liberation Mono) for monospace without
    overriding explicit app font picks or user fontconfig overrides."""
    p = os.path.join(d, "etc/fonts/conf.d/55-nfua-monospace.conf")
    try:
        root = ET.parse(p).getroot()
        ok_xml, why_xml = root.tag == "fontconfig", root.tag
    except ET.ParseError as e:
        root, ok_xml, why_xml = None, False, str(e)
    check("fontconfig (R19): 55-nfua-monospace.conf parses cleanly (ElementTree)", ok_xml, why_xml)
    if shutil.which("xmllint"):
        r = run(["xmllint", "--noout", p])
        check("fontconfig (R19): 55-nfua-monospace.conf xmllint clean", r.returncode == 0 and not r.stderr.strip(), r.stderr)
    prefers = []
    if root is not None:
        for alias in root.findall("alias"):
            fam = alias.find("family")
            pref = alias.find("prefer")
            if fam is not None and (fam.text or "").strip() == "monospace" and pref is not None:
                prefers = [(c.text or "").strip() for c in pref.findall("family")]
    check("fontconfig (R19): prefers Noto Mono then Liberation Mono for monospace",
          prefers == ["Noto Mono", "Liberation Mono"], str(prefers))
    if not (shutil.which("fc-match") and shutil.which("fc-list") and os.path.isdir("/etc/fonts/conf.d")):
        print("SKIP fc-match / fc-list / /etc/fonts/conf.d not available")
        return
    r_have = run(["fc-list", ":family=Noto Mono", "family"])
    if "Noto Mono" not in r_have.stdout:
        print("SKIP Noto Mono font not installed on this machine")
        return
    case = tempfile.mkdtemp(prefix="fc-mono-", dir=TMP)
    conf_d = os.path.join(case, "conf.d")
    os.makedirs(conf_d)
    for fname in os.listdir("/etc/fonts/conf.d"):
        if fname.endswith(".conf") and fname != "50-user.conf":
            os.symlink(os.path.join("/etc/fonts/conf.d", fname), os.path.join(conf_d, fname))
    shutil.copy2(p, os.path.join(conf_d, "55-nfua-monospace.conf"))
    fc_file = os.path.join(case, "fonts.conf")
    with open(fc_file, "w") as f:
        f.write('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
                '<fontconfig><dir>/usr/share/fonts</dir><include ignore_missing="yes">%s</include></fontconfig>\n'
                % conf_d)
    e_fc = env(FONTCONFIG_FILE=fc_file)
    r_mono = run(["fc-match", "-f", "%{family[0]}", "monospace"], env=e_fc)
    r_djv = run(["fc-match", "-f", "%{family[0]}", "DejaVu Sans Mono"], env=e_fc)
    r_lib = run(["fc-match", "-f", "%{family[0]}", "Liberation Mono"], env=e_fc)
    check("fontconfig (R19): live fc-match resolves generic monospace -> Noto Mono",
          r_mono.returncode == 0 and r_mono.stdout.strip() == "Noto Mono",
          "%d %r %r" % (r_mono.returncode, r_mono.stdout, r_mono.stderr))
    check("fontconfig (R19): explicit font picks (DejaVu Sans Mono, Liberation Mono) still win",
          r_djv.stdout.strip() == "DejaVu Sans Mono" and r_lib.stdout.strip() == "Liberation Mono",
          "%r %r" % (r_djv.stdout, r_lib.stdout))
    # User preference in 50-user.conf still beats 55-nfua-monospace.conf
    with open(os.path.join(conf_d, "50-user.conf"), "w") as f:
        f.write('<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
                '<fontconfig><alias><family>monospace</family><prefer><family>Liberation Mono</family></prefer></alias></fontconfig>\n')
    r_user = run(["fc-match", "-f", "%{family[0]}", "monospace"], env=e_fc)
    check("fontconfig (R19): user 50-user.conf override beats 55-nfua-monospace.conf",
          r_user.returncode == 0 and r_user.stdout.strip() == "Liberation Mono", r_user.stdout)


def _xkb_probe_lib():
    import ctypes

    class XkbModsRec(ctypes.Structure):
        _fields_ = [("mask", ctypes.c_ubyte), ("real_mods", ctypes.c_ubyte), ("vmods", ctypes.c_ushort)]

    class XkbControlsRec(ctypes.Structure):
        _fields_ = [
            ("mk_dflt_btn", ctypes.c_ubyte), ("num_groups", ctypes.c_ubyte), ("groups_wrap", ctypes.c_ubyte),
            ("internal", XkbModsRec), ("ignore_lock", XkbModsRec), ("enabled_ctrls", ctypes.c_uint),
        ]

    class XkbDescRec(ctypes.Structure):
        _fields_ = [
            ("dpy", ctypes.c_void_p), ("flags", ctypes.c_ushort), ("device_spec", ctypes.c_ushort),
            ("min_key_code", ctypes.c_ubyte), ("max_key_code", ctypes.c_ubyte),
            ("ctrls", ctypes.POINTER(XkbControlsRec)),
        ]

    class XkbStateRec(ctypes.Structure):
        _fields_ = [
            ("group", ctypes.c_ubyte), ("locked_group", ctypes.c_ubyte),
            ("base_group", ctypes.c_ushort), ("latched_group", ctypes.c_ushort),
            ("mods", ctypes.c_ubyte), ("base_mods", ctypes.c_ubyte),
            ("latched_mods", ctypes.c_ubyte), ("locked_mods", ctypes.c_ubyte),
            ("compat_state", ctypes.c_ubyte), ("grab_mods", ctypes.c_ubyte),
            ("compat_grab_mods", ctypes.c_ubyte), ("lookup_mods", ctypes.c_ubyte),
            ("compat_lookup_mods", ctypes.c_ubyte), ("ptr_buttons", ctypes.c_ushort),
        ]

    x11 = ctypes.CDLL("libX11.so.6")
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XkbAllocKeyboard.argtypes = []
    x11.XkbAllocKeyboard.restype = ctypes.POINTER(XkbDescRec)
    x11.XkbFreeKeyboard.argtypes = [ctypes.POINTER(XkbDescRec), ctypes.c_uint, ctypes.c_int]
    x11.XkbGetControls.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(XkbDescRec)]
    x11.XkbGetControls.restype = ctypes.c_int
    x11.XkbChangeEnabledControls.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]
    x11.XkbChangeEnabledControls.restype = ctypes.c_int
    x11.XkbKeysymToModifiers.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XkbKeysymToModifiers.restype = ctypes.c_uint
    x11.XkbLockModifiers.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]
    x11.XkbLockModifiers.restype = ctypes.c_int
    x11.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(XkbStateRec)]
    x11.XkbGetState.restype = ctypes.c_int
    return ctypes, x11, XkbStateRec


def t_xkb_live(d):
    """R14 (direct libX11 AccessX disable), R28 (live GTK primary-paste via xfsettingsd), and
    R32 (NumLock ON) verified on a private hidden Xvfb (:100..:119) + private dbus-run-session."""
    starter = os.path.join(d, STARTER)
    # 1. Safety gate & fail-open unit checks (no X server needed)
    case_u = tempfile.mkdtemp(prefix="xkb-unit-", dir=TMP)
    home_u = os.path.join(case_u, "home")
    os.makedirs(home_u)
    r_gate = subprocess.run([starter, "--xkb-only", "--dry-run"], capture_output=True, text=True,
                            env={"PATH": "/usr/bin:/bin", "HOME": home_u, "DISPLAY": ":0",
                                 "NFUA_HARNESS": "1", "LANG": "C.UTF-8"}, timeout=20)
    check("XKB gate: refuses non-hidden display :0 inside test harness",
          r_gate.returncode == 0 and "non-hidden display :0" in r_gate.stderr, r_gate.stderr)
    r_bad = subprocess.run([starter, "--xkb-only"], capture_output=True, text=True,
                           env={"PATH": "/usr/bin:/bin", "HOME": home_u, "DISPLAY": ":999",
                                "LANG": "C.UTF-8"}, timeout=20)
    check("XKB fail-open: unreachable display exits 0 (never stops sign-in)",
          r_bad.returncode == 0, "rc=%d err=%r" % (r_bad.returncode, r_bad.stderr))

    if not shutil.which("Xvfb"):
        print("SKIP Xvfb not installed (live XKB / xfsettingsd checks skipped)")
        return
    ctypes, x11, XkbStateRec = _xkb_probe_lib()
    ax_mask = (1 << 6) | (1 << 3) | (1 << 1) | (1 << 2)   # AccessX | Sticky | Slow | Bounce = 0x4E
    ax_key_mask = 1 << 6

    def xkb_read(disp):
        dpy = x11.XOpenDisplay(disp.encode("utf-8"))
        if not dpy:
            return None, 0, 0
        try:
            xkb = x11.XkbAllocKeyboard()
            x11.XkbGetControls(dpy, 0xF8001FFF, xkb)
            ctrls = xkb.contents.ctrls.contents.enabled_ctrls
            x11.XkbFreeKeyboard(xkb, 0x7F, 1)
            nl_mask = x11.XkbKeysymToModifiers(dpy, 0xFF7F)
            st = XkbStateRec()
            x11.XkbGetState(dpy, 0x0100, ctypes.byref(st))
            return ctrls, nl_mask, st.locked_mods
        finally:
            x11.XCloseDisplay(dpy)

    def xkb_seed(disp, ax_bits, numlock_on):
        dpy = x11.XOpenDisplay(disp.encode("utf-8"))
        assert dpy
        try:
            x11.XkbChangeEnabledControls(dpy, 0x0100, ax_mask, ax_bits)
            nl_mask = x11.XkbKeysymToModifiers(dpy, 0xFF7F)
            if nl_mask:
                x11.XkbLockModifiers(dpy, 0x0100, nl_mask, nl_mask if numlock_on else 0)
            x11.XSync(dpy, 0)
        finally:
            x11.XCloseDisplay(dpy)

    xv, disp = hidden_x(noreset=True)
    if xv is None:
        check("XKB live: hidden Xvfb (:100..:119) started", False, disp)
        return
    try:
        # 2. Pure libX11 path (NO xkbset, NO numlockx, NO xfconf-query on PATH)
        case_lib = tempfile.mkdtemp(prefix="xkb-lib-", dir=TMP)
        home_l = os.path.join(case_lib, "home")
        empty_bin = os.path.join(case_lib, "emptybin")
        os.makedirs(home_l)
        os.makedirs(empty_bin)
        xkb_seed(disp, ax_mask, False)
        c0, nl_mask, l0 = xkb_read(disp)
        check("XKB live precondition: AccessX bits (0x4E) set ON and NumLock OFF on %s" % disp,
              c0 is not None and (c0 & ax_mask) == ax_mask and nl_mask != 0 and (l0 & nl_mask) == 0,
              "c0=%s nl=0x%x l0=0x%x" % (hex(c0 or 0), nl_mask, l0))
        r1 = subprocess.run([starter, "--xkb-only"], capture_output=True, text=True,
                            env={"PATH": empty_bin, "HOME": home_l, "DISPLAY": disp,
                                 "XDG_CONFIG_HOME": os.path.join(home_l, ".config"),
                                 "XDG_CONFIG_DIRS": os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
                                 "LANG": "C.UTF-8"}, timeout=20)
        c1, _, l1 = xkb_read(disp)
        check("R14 live (pure libX11, zero xkbset): clears AccessX|Sticky|Slow|Bounce (enabled_ctrls & 0x4E == 0)",
              r1.returncode == 0 and c1 is not None and (c1 & ax_mask) == 0,
              "rc=%d ctrls=0x%x err=%r" % (r1.returncode, c1 or 0, r1.stderr))
        check("R32 live (libX11 fallback, no numlockx): enables NumLock on hidden Xvfb",
              r1.returncode == 0 and (l1 & nl_mask) == nl_mask,
              "rc=%d locked=0x%x mask=0x%x err=%r" % (r1.returncode, l1, nl_mask, r1.stderr))

        # 3. NFUA_NO_NUMLOCK=1 opt-out keeps NumLock OFF
        xkb_seed(disp, 0, False)
        r_no = subprocess.run([starter, "--xkb-only"], capture_output=True, text=True,
                              env={"PATH": empty_bin, "HOME": home_l, "DISPLAY": disp,
                                   "NFUA_NO_NUMLOCK": "1",
                                   "XDG_CONFIG_HOME": os.path.join(home_l, ".config"),
                                   "XDG_CONFIG_DIRS": os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
                                   "LANG": "C.UTF-8"}, timeout=20)
        _, _, l_no = xkb_read(disp)
        check("R32 live: NFUA_NO_NUMLOCK=1 leaves NumLock OFF",
              r_no.returncode == 0 and (l_no & nl_mask) == 0, "locked=0x%x err=%r" % (l_no, r_no.stderr))

        # 4. numlockx preferred when present, and libX11 fallback when numlockx fails
        nlx_bin = os.path.join(case_lib, "nlxbin")
        os.makedirs(nlx_bin)
        nlx_log = os.path.join(case_lib, "nlx.log")
        nlx_exe = os.path.join(nlx_bin, "numlockx")
        with open(nlx_exe, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "%s"\nexit 0\n' % nlx_log)
        os.chmod(nlx_exe, 0o755)
        xkb_seed(disp, 0, False)
        r_nlx = subprocess.run([starter, "--xkb-only"], capture_output=True, text=True,
                               env={"PATH": nlx_bin, "HOME": home_l, "DISPLAY": disp,
                                    "XDG_CONFIG_HOME": os.path.join(home_l, ".config"),
                                    "XDG_CONFIG_DIRS": os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
                                    "LANG": "C.UTF-8"}, timeout=20)
        check("R32 live: prefers numlockx on when numlockx is on PATH",
              r_nlx.returncode == 0 and os.path.exists(nlx_log) and read(nlx_log).strip() == "on",
              "%d %r %r" % (r_nlx.returncode, read(nlx_log) if os.path.exists(nlx_log) else None, r_nlx.stderr))
        with open(nlx_exe, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(nlx_exe, 0o755)
        xkb_seed(disp, 0, False)
        r_fb = subprocess.run([starter, "--xkb-only"], capture_output=True, text=True,
                              env={"PATH": nlx_bin, "HOME": home_l, "DISPLAY": disp,
                                   "XDG_CONFIG_HOME": os.path.join(home_l, ".config"),
                                   "XDG_CONFIG_DIRS": os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
                                   "LANG": "C.UTF-8"}, timeout=20)
        _, _, l_fb = xkb_read(disp)
        check("R32 live: failing numlockx falls back to libX11 and enables NumLock",
              r_fb.returncode == 0 and (l_fb & nl_mask) == nl_mask,
              "rc=%d locked=0x%x err=%r" % (r_fb.returncode, l_fb, r_fb.stderr))

        # 5. Live xfconfd + xfsettingsd on private dbus-run-session (default NFUA config AND user opt-in/opt-out)
        if not (os.access(XFCONFD, os.X_OK) and shutil.which("xfsettingsd")
                and shutil.which("xfconf-query") and shutil.which("dbus-run-session")):
            print("SKIP xfconfd / xfsettingsd / xfconf-query / dbus-run-session not installed")
            return

        def run_with_xfsettingsd(tag, user_xmls, use_fragment):
            case = tempfile.mkdtemp(prefix="xkb-xfs-%s-" % tag, dir=TMP)
            home = os.path.join(case, "home")
            xml_dir = os.path.join(home, ".config/xfce4/xfconf/xfce-perchannel-xml")
            os.makedirs(xml_dir)
            for fname, body in (user_xmls or {}).items():
                with open(os.path.join(xml_dir, fname), "w") as f:
                    f.write(body)
            run_dir = tempfile.mkdtemp(prefix="nfxfs-", dir="/tmp")
            os.chmod(run_dir, 0o700)
            conf = os.path.join(case, "bus.conf")
            with open(conf, "w") as f:
                f.write('<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" '
                        '"http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n<busconfig><type>session</type>'
                        '<listen>unix:dir=%s</listen><policy context="default"><allow send_destination="*"/>'
                        '<allow receive_sender="*"/><allow own="*"/></policy></busconfig>\n' % run_dir)
            probe_py = os.path.join(case, "probe.py")
            with open(probe_py, "w") as f:
                f.write(
                    "import ctypes, json, os\n"
                    "class M(ctypes.Structure): _fields_=[('a',ctypes.c_ubyte),('b',ctypes.c_ubyte),('c',ctypes.c_ushort)]\n"
                    "class C(ctypes.Structure): _fields_=[('a',ctypes.c_ubyte),('b',ctypes.c_ubyte),('c',ctypes.c_ubyte),"
                    "('i',M),('l',M),('enabled_ctrls',ctypes.c_uint)]\n"
                    "class D(ctypes.Structure): _fields_=[('d',ctypes.c_void_p),('f',ctypes.c_ushort),('s',ctypes.c_ushort),"
                    "('n',ctypes.c_ubyte),('x',ctypes.c_ubyte),('ctrls',ctypes.POINTER(C))]\n"
                    "class S(ctypes.Structure): _fields_=[('g',ctypes.c_ubyte),('lg',ctypes.c_ubyte),('bg',ctypes.c_ushort),"
                    "('ag',ctypes.c_ushort),('m',ctypes.c_ubyte),('bm',ctypes.c_ubyte),('lm',ctypes.c_ubyte),"
                    "('locked_mods',ctypes.c_ubyte),('c1',ctypes.c_ubyte),('c2',ctypes.c_ubyte),('c3',ctypes.c_ubyte),"
                    "('c4',ctypes.c_ubyte),('c5',ctypes.c_ubyte),('pb',ctypes.c_ushort)]\n"
                    "x11=ctypes.CDLL('libX11.so.6')\n"
                    "x11.XOpenDisplay.argtypes=[ctypes.c_char_p]; x11.XOpenDisplay.restype=ctypes.c_void_p\n"
                    "x11.XCloseDisplay.argtypes=[ctypes.c_void_p]\n"
                    "x11.XkbAllocKeyboard.argtypes=[]; x11.XkbAllocKeyboard.restype=ctypes.POINTER(D)\n"
                    "x11.XkbFreeKeyboard.argtypes=[ctypes.POINTER(D),ctypes.c_uint,ctypes.c_int]\n"
                    "x11.XkbGetControls.argtypes=[ctypes.c_void_p,ctypes.c_ulong,ctypes.POINTER(D)]\n"
                    "x11.XkbKeysymToModifiers.argtypes=[ctypes.c_void_p,ctypes.c_ulong]; x11.XkbKeysymToModifiers.restype=ctypes.c_uint\n"
                    "x11.XkbGetState.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.POINTER(S)]\n"
                    "dpy=x11.XOpenDisplay(os.environ['DISPLAY'].encode())\n"
                    "xkb=x11.XkbAllocKeyboard(); x11.XkbGetControls(dpy,0xF8001FFF,xkb)\n"
                    "ctrls=xkb.contents.ctrls.contents.enabled_ctrls; x11.XkbFreeKeyboard(xkb,0x7F,1)\n"
                    "nlm=x11.XkbKeysymToModifiers(dpy,0xFF7F); st=S(); x11.XkbGetState(dpy,0x0100,ctypes.byref(st))\n"
                    "x11.XCloseDisplay(dpy)\n"
                    "pp=None\n"
                    "try:\n"
                    "    import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk\n"
                    "    Gtk.init([]); pp=bool(Gtk.Settings.get_default().get_property('gtk-enable-primary-paste'))\n"
                    "except Exception:\n"
                    "    pass\n"
                    "print(json.dumps({'ctrls':ctrls,'nl_mask':nlm,'locked':st.locked_mods,'primary_paste':pp}))\n"
                )
            if use_fragment:
                frag = frag_copy(read(os.path.join(d, FRAGMENT)), case,
                                 {"/usr/libexec/nfua/nfua-session-start": starter})
                step_cmd = 'DESKTOP_SESSION=nfua . "%s"\n' % frag
            else:
                step_cmd = '"%s" --xkb-only\n' % starter
            script = os.path.join(case, "run.sh")
            with open(script, "w") as f:
                f.write(
                    '%s & XP=$!\n'
                    'for i in $(seq 50); do xfconf-query -c xsettings -l >/dev/null 2>&1 && break; sleep 0.1; done\n'
                    '%s'
                    'xfsettingsd --no-daemon --disable-wm-check >/dev/null 2>&1 & XS=$!\n'
                    'sleep 0.8\n'
                    'python3 "%s"\n'
                    'kill $XS $XP 2>/dev/null; wait $XS $XP 2>/dev/null || true\n'
                    % (XFCONFD, step_cmd, probe_py)
                )
            e_run = {
                "PATH": "/usr/bin:/bin", "DISPLAY": disp, "LANG": "C.UTF-8",
                "HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config"),
                "XDG_STATE_HOME": os.path.join(home, ".local/state"),
                "XDG_DATA_HOME": os.path.join(home, ".local/share"),
                "XDG_CONFIG_DIRS": os.path.join(d, "etc/xdg/xdg-nfua") + ":/etc/xdg",
                "XDG_RUNTIME_DIR": run_dir, "QT_NO_XDG_DESKTOP_PORTAL": "1",
                "NO_AT_BRIDGE": "1", "GTK_A11Y": "none",
            }
            proc = subprocess.Popen(["dbus-run-session", "--config-file=" + conf, "--", "bash", script],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    env=e_run, start_new_session=True)
            try:
                out, err = proc.communicate(timeout=45)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                out, err = proc.communicate()
            finally:
                shutil.rmtree(run_dir, ignore_errors=True)
            for line in reversed(out.splitlines()):
                if line.startswith("{"):
                    return json.loads(line), err
            return None, out + err

        # 5a. Default NFUA session through 70nfua-session-start + xfsettingsd
        xkb_seed(disp, ax_mask, False)
        res_def, err_def = run_with_xfsettingsd("default", None, use_fragment=True)
        check("R14 live (with xfsettingsd running): XkbGetControls enabled_ctrls & XkbAccessXKeysMask == 0",
              res_def is not None and (res_def["ctrls"] & ax_mask) == 0, "%r %r" % (res_def, err_def[-300:]))
        check("R32 live (with xfsettingsd running): NumLock stays ON via keyboards.xml + nfua-session-start",
              res_def is not None and res_def["nl_mask"] != 0
              and (res_def["locked"] & res_def["nl_mask"]) == res_def["nl_mask"], "%r" % (res_def,))
        if res_def is not None and res_def["primary_paste"] is not None:
            check("R28 live (with xfsettingsd running): GTK3 gtk-enable-primary-paste is False",
                  res_def["primary_paste"] is False, str(res_def))

        # 5b. User opt-in (/AccessXKeys=true) & opt-out (/Default/Numlock=false) with xfsettingsd running
        xkb_seed(disp, ax_mask, False)
        user_overrides = {
            "accessibility.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<channel name="accessibility" version="1.0">\n'
                '  <property name="AccessXKeys" type="bool" value="true"/>\n'
                '</channel>\n'
            ),
            "keyboards.xml": (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<channel name="keyboards" version="1.0">\n'
                '  <property name="Default" type="empty">\n'
                '    <property name="Numlock" type="bool" value="false"/>\n'
                '  </property>\n'
                '</channel>\n'
            ),
        }
        res_opt, err_opt = run_with_xfsettingsd("optin", user_overrides, use_fragment=False)
        check("R14 live (with xfsettingsd running): /AccessXKeys=true leaves XkbAccessXKeysMask enabled",
              res_opt is not None and (res_opt["ctrls"] & ax_key_mask) == ax_key_mask,
              "%r %r" % (res_opt, err_opt[-300:]))
        check("R32 live (with xfsettingsd running): /Default/Numlock=false leaves NumLock OFF",
              res_opt is not None and (res_opt["locked"] & res_opt["nl_mask"]) == 0, "%r" % (res_opt,))
    finally:
        xv.kill()
        xv.wait()


def t_real_untouched():
    after = fingerprint()
    diff = [p for p in REAL_WATCH if BEFORE[p] != after[p]]
    check("isolation: the real HOME, /usr, /etc and the dpkg diversions are unchanged", not diff, str(diff))
    for p in ("/etc/xdg/xdg-nfua", "/usr/share/xsessions/nfua.desktop", "/usr/libexec/nfua/nfua-session-start"):
        check("isolation: %s does not exist on this computer" % p, not os.path.lexists(p) or BEFORE[p] == after[p])


def main():
    t0 = time.monotonic()
    try:
        d = t_stage()
        t_usage()
        t_session_file(d)
        t_xfconf_files(d)
        t_session_keys(d)
        t_shortcuts_empty(d)
        t_shortcuts_rows()
        t_shortcuts_refused()
        t_mimeapps(d)
        t_portal(d)
        t_mpv(d)
        t_starter(d)
        t_fragment(d)
        t_signin_look(d)
        t_signin_scale(d)
        t_helpers(d, "--with-x" in sys.argv[1:])
        t_xdg_dispatch(d, "--with-x" in sys.argv[1:])
        t_no_gtk_portal(d)
        t_maintainer(d)
        t_package_toml()
        t_xfconf_merge(d)
        t_base_drift()
        t_library()
        t_qt6ct(d)
        t_touchpad(d)
        t_xsession_helpers(d)
        t_environment_d(d)
        t_autologin_keyring(d)
        t_fontconfig(d)
        t_xkb_live(d)
    except Exception as e:      # noqa: BLE001  (one line, no traceback: the harness counts it)
        import traceback
        tb = traceback.extract_tb(e.__traceback__)[-1]
        check("suite stopped early", False, "%s: %s (%s:%d)" % (type(e).__name__, e, os.path.basename(tb.filename), tb.lineno))
    finally:
        t_real_untouched()
        if TMP.startswith(tempfile.gettempdir() + os.sep) and os.path.basename(TMP).startswith("nfua-session-test-"):
            shutil.rmtree(TMP, ignore_errors=True)
    print("%d passed, %d failed (%.1f s)" % (RESULTS["pass"], RESULTS["fail"], time.monotonic() - t0))
    return 1 if RESULTS["fail"] else 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    sys.exit(main())
