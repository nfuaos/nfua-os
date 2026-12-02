#!/usr/bin/env python3
"""A fresh account's defaults (NFUA OS M3 W-DEFAULTS), offscreen, own HOME, nothing real changed:

  picture        no wallpaper.image in config.json: the distro picture
                 (/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg, package nfua-backgrounds)
                 while the file is there; without it today's look (image "", black)
  middle click   default `nfua-presets --wheel`; a config.json that names the key keeps its value
  first start    xfdesktop with nothing set no longer writes a black background over the default;
                 one with a picture or a colour is still taken over; the App Installer launcher
                 (nfua-install.desktop from the menu folders) is copied onto the Desktop once, kept
                 out when the user deletes it, an existing file is never replaced
  (end to end: tests/test_first_start.py on the hidden test screen)
  this PC        DEFAULTS differ from the stored ones of 629fe68 (tests/data, no git at run time) only
                 in middle_click; this PC's own config.json (read only) gives the same settings under
                 the old and the new defaults, with the distro picture there or not; it already has a
                 config.json, so no first start runs here

Last line: "N checks, M failed"."""
import copy
import json
import os
import pwd
import shutil
import sys
import tempfile

for k in ("DISPLAY", "WAYLAND_DISPLAY", "SESSION_MANAGER", "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR"):
    os.environ.pop(k, None)
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
SB = tempfile.mkdtemp(prefix="nfd-def-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
for d in (".local/share/Trash/files", ".local/share/Trash/info", ".config", ".cache", "Desktop"):
    os.makedirs(H + "/" + d)
os.makedirs(SB + "/run")
os.chmod(SB + "/run", 0o700)
CFG_DIR = SB + "/dcfg"
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB + "/run", QT_QPA_PLATFORM="offscreen",
                  QT_NO_XDG_DESKTOP_PORTAL="1", NFUA_DESKTOP_CONFIG_DIR=CFG_DIR, NFUA_DESKTOP_FENCE=H,
                  NFUA_DESKTOP_DEFAULT_PICTURE=SB + "/absent.jpg", XDG_DATA_DIRS=SB + "/nodata")
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
count = fails = 0


def check(name, ok, detail=""):
    global count, fails
    count += 1
    fails += not ok
    print("%s  %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   " + repr(detail)[:500]), flush=True)
    return ok


def finish():
    shutil.rmtree(SB, ignore_errors=True)
    print("%d checks, %d failed" % (count, fails), flush=True)
    sys.exit(1 if fails else 0)


import config as C       # noqa: E402
import deskhooks as HK   # noqa: E402
import launchers         # noqa: E402

PIC = SB + "/pictures/nfua-crimson-chevron-4k.jpg"
os.makedirs(os.path.dirname(PIC))
with open(PIC, "wb") as f:
    f.write(b"\xff\xd8\xff\xd9")      # only its being there counts here


def write_user(data):
    os.makedirs(CFG_DIR, exist_ok=True)
    with open(C.CONFIG, "w") as f:
        json.dump(data, f)


def drop_user():
    for p in (C.CONFIG, C.FIRST_START_STATE):
        if os.path.exists(p):
            os.remove(p)


# ------------------------------------------------------------------ picture + middle click
check("the distro picture is nfua-backgrounds' crimson chevron",
      C.DEFAULT_PICTURE == "/usr/share/backgrounds/nfua/nfua-crimson-chevron-4k.jpg", C.DEFAULT_PICTURE)
check("DEFAULTS keep image \"\" (the picture is filled in only while it is installed)",
      C.DEFAULTS["wallpaper"]["image"] == "")
s, err = C.load()
check("fresh account, picture not installed: today's look (no picture, black)",
      err is None and s["wallpaper"]["image"] == "" and s["wallpaper"]["color"] == "#000000"
      and s["wallpaper"]["mode"] == "", (err, s["wallpaper"]))
os.environ["NFUA_DESKTOP_DEFAULT_PICTURE"] = PIC
s, err = C.load()
check("fresh account, picture installed: it is the background", err is None and s["wallpaper"]["image"] == PIC,
      (err, s["wallpaper"]))
write_user({"wallpaper": {"image": ""}})
check("a config.json with image \"\" keeps the colour", C.load()[0]["wallpaper"]["image"] == "")
write_user({"wallpaper": {"mode": "color", "color": "#102030"}})
s = C.load()[0]
check("a config.json with Background = Solid colour keeps it", s["wallpaper"]["mode"] == "color"
      and s["wallpaper"]["color"] == "#102030", s["wallpaper"])
write_user({"wallpaper": {"style": 7}})
s, err = C.load()
check("a broken config.json: the defaults incl. the picture, the error named",
      err is not None and s["wallpaper"]["image"] == PIC, (err, s["wallpaper"]))
drop_user()
check("default middle click = the Presets wheel", C.load()[0]["middle_click"] == "nfua-presets --wheel")
check("the --keys table names the same default", HK.KEYS["middle_click"].default == C.DEFAULTS["middle_click"],
      HK.KEYS["middle_click"].default)
write_user({"middle_click": ""})
check("a config.json with middle_click \"\" keeps nothing", C.load()[0]["middle_click"] == "")
drop_user()

# ------------------------------------------------------------------ xfdesktop take-over
import wallpaper as WP   # noqa: E402
check("M-180: bundled wallpaper list leads with crimson chevron",
      WP.BUNDLED_NAMES[0] == "nfua-crimson-chevron-4k", WP.BUNDLED_NAMES)

BIN = SB + "/bin"
os.makedirs(BIN)
XQ = BIN + "/xfconf-query"
with open(XQ, "w") as f:
    f.write("""#!/usr/bin/env python3
import json, os, sys
d = json.load(open(os.environ["XQ_DATA"])) if os.path.exists(os.environ["XQ_DATA"]) else {}
a = sys.argv[1:]
if "-l" in a:
    print("\\n".join(d)); sys.exit(0)
p = a[a.index("-p") + 1]
if p in d:
    print(d[p]); sys.exit(0)
sys.exit(1)
""")
os.chmod(XQ, 0o755)
os.environ["PATH"] = BIN + ":" + os.environ.get("PATH", "/usr/bin:/bin")
os.environ["XQ_DATA"] = SB + "/xq.json"
check("xfdesktop channel empty: no background to take over (the default stays)",
      WP.xfdesktop_background() is None)
check("... from_xfdesktop() still answers black as before", WP.from_xfdesktop() ==
      {"image": "", "style": "fill", "color": "#000000"}, WP.from_xfdesktop())
B = "/backdrop/screen0/monitorX/workspace0/"
json.dump({B + "image-style": "5", B + "last-image": SB + "/gone.jpg", B + "color-style": "3"},
          open(os.environ["XQ_DATA"], "w"))
check("xfdesktop: a picture that does not exist, transparent colour: nothing to take over",
      WP.xfdesktop_background() is None)
json.dump({B + "image-style": "3", B + "last-image": PIC}, open(os.environ["XQ_DATA"], "w"))
check("xfdesktop with a picture: taken over as before",
      WP.xfdesktop_background() == {"image": PIC, "style": "stretch", "color": "#000000"},
      WP.xfdesktop_background())
json.dump({B + "image-style": "0", B + "color-style": "0", B + "rgba1": "1\n0\n0\n1"},
          open(os.environ["XQ_DATA"], "w"))
check("xfdesktop with a colour: taken over as before",
      WP.xfdesktop_background() == {"image": "", "style": "fill", "color": "#ff0000"}, WP.xfdesktop_background())
os.remove(os.environ["XQ_DATA"])

# ------------------------------------------------------------------ first-start shortcut
check("the shortcut is the App Installer's menu entry id (nfua-install's staged name)",
      C.FIRST_START_SHORTCUTS == ["nfua-install.desktop"], C.FIRST_START_SHORTCUTS)
DATA = SB + "/usr-share"
os.makedirs(DATA + "/applications")
ENTRY = ("[Desktop Entry]\nType=Application\nName=App Installer\nExec=nfua-install %f\nIcon=nfua-install\n"
         "Categories=System;PackageManager;Settings;\n")
with open(DATA + "/applications/nfua-install.desktop", "w") as f:
    f.write(ENTRY)
env = dict(os.environ, XDG_DATA_DIRS=DATA)
D1, ST1 = SB + "/d1", SB + "/st1/first-start.json"
os.makedirs(D1)
put = launchers.first_start_shortcuts(D1, C.FIRST_START_SHORTCUTS, ST1, env)
dst = D1 + "/nfua-install.desktop"
check("first start: the App Installer launcher is put on the Desktop", put == ["nfua-install.desktop"]
      and open(dst).read() == ENTRY, put)
check("... as an executable launcher", os.access(dst, os.X_OK))
check("... it shows as App Installer", (launchers.parse(dst) or {}).get("Name") == "App Installer")
check("... the state file records it", json.load(open(ST1)).get("shortcuts") == ["nfua-install.desktop"])
os.remove(dst)
check("deleted by the user: never put back", launchers.first_start_shortcuts(D1, C.FIRST_START_SHORTCUTS, ST1, env)
      == [] and not os.path.exists(dst))
D2, ST2 = SB + "/d2", SB + "/st2/first-start.json"
os.makedirs(D2)
with open(D2 + "/nfua-install.desktop", "w") as f:
    f.write("own")
launchers.first_start_shortcuts(D2, C.FIRST_START_SHORTCUTS, ST2, env)
check("a file of that name already there is kept", open(D2 + "/nfua-install.desktop").read() == "own")
D3, ST3 = SB + "/d3", SB + "/st3/first-start.json"
os.makedirs(D3)
check("App Installer not installed: nothing on the Desktop, done once all the same",
      launchers.first_start_shortcuts(D3, C.FIRST_START_SHORTCUTS, ST3, dict(os.environ)) == []
      and os.listdir(D3) == [] and os.path.exists(ST3))
os.makedirs(H + "/.local/share/applications")
with open(H + "/.local/share/applications/nfua-install.desktop", "w") as f:
    f.write(ENTRY.replace("Exec=nfua-install", "Exec=/home/x/.local/bin/nfua-install"))
check("the user's own menu folder comes first (XDG_DATA_HOME)",
      launchers.menu_entry("nfua-install.desktop", env) == H + "/.local/share/applications/nfua-install.desktop")
os.remove(H + "/.local/share/applications/nfua-install.desktop")

# ------------------------------------------------------------------ this PC unchanged
with open(os.path.join(HERE, "data", "defaults-629fe68.json")) as f:
    BASE = json.load(f)
now = json.loads(json.dumps(C.DEFAULTS))
check("DEFAULTS differ from 629fe68's only in middle_click and wallpaper_hue_shift (default off)",
      sorted(k for k in set(BASE) | set(now) if BASE.get(k) != now.get(k)) == ["middle_click", "wallpaper_hue_shift"]
      and BASE["middle_click"] == "" and now["wallpaper_hue_shift"] == "off",
      sorted(k for k in set(BASE) | set(now) if BASE.get(k) != now.get(k)))

real = None
for name in (["nfua/desktop"] + ([wire.OLD_APP] if wire.OLD_APP else [])):
    p = os.path.join(REAL_HOME, ".config", name, "config.json")
    if os.path.isfile(p):
        real = p
        break
if real:
    with open(real, "rb") as f:
        raw = f.read()
    user = json.loads(raw)

    def settings(defaults):
        return C._valid(C.merged(defaults, user))

    old = C.merged(copy.deepcopy(BASE), user)
    os.environ["NFUA_DESKTOP_DEFAULT_PICTURE"] = SB + "/absent.jpg"
    new_absent = settings(C.defaults())
    os.environ["NFUA_DESKTOP_DEFAULT_PICTURE"] = PIC
    new_there = settings(C.defaults())
    diff = sorted({k for k in old if old[k] != new_absent.get(k)} | {k for k in old if old[k] != new_there.get(k)})
    check("this PC: its config.json gives the same settings under the old and the new defaults "
          "(picture installed or not)", diff == [] and new_absent["wallpaper_hue_shift"] == "off"
          and new_there["wallpaper_hue_shift"] == "off", (diff, new_absent.get("wallpaper_hue_shift")))
    check("this PC has its config.json, so the first-start steps (no config.json, no positions.json) never run here",
          os.path.isfile(real))
    with open(real, "rb") as f:
        check("this PC's own config.json was only read", f.read() == raw)
else:
    print("skip  this PC's own config.json: none for this user", flush=True)
finish()
