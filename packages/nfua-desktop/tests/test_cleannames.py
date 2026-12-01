"""Clean names on the desktop (audit H-39, 2026-11-26): the application font and the
Personalization heading come from the shell's "ui" font role (nfua_common.fonts), never from a
family named in the code; the look keys' help is in our own words; the graphics settings slot has
a brand-free id and a choice saved under the old id moves to the new one.  Offscreen, private
HOME, own font-roles and icons files; nothing real is touched.     python3 tests/test_cleannames.py"""
import io, json, os, re, shutil, subprocess, sys, tempfile, tokenize
SB = tempfile.mkdtemp(prefix="nfd-cleannames-", dir=os.path.expanduser("~/.cache"))
H = SB + "/home"
for d in (".local/share", ".config", ".cache", "Desktop"):
    os.makedirs(H + "/" + d)
for k in ("DISPLAY", "QT_SCREEN_SCALE_FACTORS", "SESSION_MANAGER"):
    os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROLES, ICONS = SB + "/font-roles.json", SB + "/icons.json"
os.environ.update(HOME=H, XDG_DATA_HOME=H + "/.local/share", XDG_CONFIG_HOME=H + "/.config",
                  XDG_CACHE_HOME=H + "/.cache", XDG_RUNTIME_DIR=SB, QT_QPA_PLATFORM="offscreen",
                  NFUA_EXPLORER_CONFIG=SB + "/cfg.json", NFUA_EXPLORER_SERVER=SB + "/ex.sock", NFUA_DESKTOP_FENCE=H,
                  NFUA_SHELL_FONT_ROLES_FILE=ROLES, NFUA_ICONS_FILE=ICONS)
sys.path.insert(0, ROOT)
import wire  # noqa: E402
wire.setup()
json.dump({}, open(SB + "/cfg.json", "w"))
import bridge  # noqa: E402
from nfua_common import assets, fonts  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402
app = QApplication([])
fails, count = [], [0]


def check(name, cond, extra=""):
    count[0] += 1
    if not cond or os.environ.get("V"):
        print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  " + repr(extra)[:500]), flush=True)
    if not cond:
        fails.append(name)


# ---- the font by role
fams = sorted({f.split(",")[0].strip() for f in subprocess.run(["fc-list", ":", "family"], capture_output=True,
                                                                text=True).stdout.splitlines() if f.strip()})
plain = fonts.family("ui")
pick = next((f for f in fams if f != plain and "'" not in f and fonts.installed(f)), None)
check("a second installed family to choose for the ui role", pick, fams[:10])
json.dump({"ui": pick}, open(ROLES, "w")); fonts.refresh()
check("bridge.ui_family() is the ui role", bridge.ui_family() == pick == fonts.family("ui"), bridge.ui_family())
bridge.setup(app)
check("bridge.setup: the application font is the ui role at 9 pt",
      app.font().family() == pick and app.font().pointSizeF() == 9, (app.font().family(), app.font().pointSizeF()))
src = open(os.path.join(ROOT, "personalize.py"), encoding="utf-8").read()
check("the Personalization heading takes the ui role's family (light weight), no family named",
      re.search(r"font-family:'%s';font-weight:300;font-size:18pt;\}\"\s*#[^\n]*\n\s*% ui_family\(\)", src)
      and "from bridge import" in src and "ui_family" in src.split("from bridge import", 1)[1].split("\n", 1)[0], src[:0])


def literals(path):
    out, prev = [], None
    for t in tokenize.generate_tokens(io.StringIO(open(path, encoding="utf-8").read()).readline):
        if t.type == tokenize.STRING or t.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
            doc = prev in (tokenize.INDENT, tokenize.NEWLINE, tokenize.DEDENT, None) and \
                t.string.lstrip("rbuRBUf").startswith(('"""', "'''"))
            if not doc:
                out.append((t.start[0], t.string))
        if t.type not in (tokenize.COMMENT, tokenize.NL):
            prev = t.type
    return out


sources = [os.path.join(ROOT, f) for f in os.listdir(ROOT) if f.endswith(".py")]
FONT_NAMES = "Seg" + "oe"          # the banned names in pieces: this file stays clean for the brand check
seg = [(os.path.basename(p), n) for p in sources for n, s in literals(p) if FONT_NAMES in s]
check("no source names the interface font by family", not seg, seg)
brand = re.compile(r"\b(" + "|".join(("Win" + "dows", "Micro" + "soft", FONT_NAMES, "Win ?" + "10", "Win ?" + "7")) + r")\b")
hits = [(os.path.basename(p), n, s) for p in sources for n, s in literals(p) if brand.search(s)]
check("no user-visible text names another vendor's system or product as ours", not hits, hits)
import deskhooks  # noqa: E402
check("label.shadow help in our own words", deskhooks.KEYS["label.shadow"].help == "Icon names with a soft shadow",
      deskhooks.KEYS["label.shadow"].help)

# ---- the graphics settings slot: brand-free id, picture kept, old choice migrated
man = json.load(open(os.path.join(ROOT, "assets", "slots.json")))
ids = {s["id"]: s for s in man["slots"]}
check("manifest: desktop.gpu_settings, no desktop.nvidia_settings",
      "desktop.gpu_settings" in ids and "desktop.nvidia_settings" not in ids, sorted(ids))
check("... the slot keeps its picture (the program's own theme icon) and sizes",
      ids.get("desktop.gpu_settings", {}).get("current") == "theme:nvidia-settings"
      and ids["desktop.gpu_settings"]["sizes"] == [16, 24, 32], ids.get("desktop.gpu_settings"))
check("menus.py draws the entry from the new slot",
      'icon_of_slot("desktop.gpu_settings")' in open(os.path.join(ROOT, "menus.py"), encoding="utf-8").read())
_chk = assets.check(os.path.join(ROOT, "assets", "slots.json"))
check("assets.check: no problems", not _chk.get("problems"), _chk)
json.dump({"format": 1, "slots": {"desktop.nvidia_settings": {"source": SB + "/p", "tint": True},
                                  "desktop.menu.display": {"source": SB + "/d"}}}, open(ICONS, "w"))
ch = bridge.migrate_slot_choices()
data = json.load(open(ICONS))
check("a choice under the old id moves to the new id (source and tint kept), others stay",
      data["slots"] == {"desktop.gpu_settings": {"source": SB + "/p", "tint": True},
                        "desktop.menu.display": {"source": SB + "/d"}}, data)
check("... and the change list says so", ch == {"desktop.gpu_settings": {"source": SB + "/p", "tint": True},
                                               "desktop.nvidia_settings": None}, ch)
m1 = os.stat(ICONS).st_mtime_ns
check("a second start writes nothing", bridge.migrate_slot_choices() == {} and os.stat(ICONS).st_mtime_ns == m1)
json.dump({"format": 1, "slots": {"desktop.nvidia_settings": {"source": "old"},
                                  "desktop.gpu_settings": {"source": "new"}}}, open(ICONS, "w"))
bridge.migrate_slot_choices()
check("a choice already under the new id wins", json.load(open(ICONS))["slots"] == {"desktop.gpu_settings": {"source": "new"}})
check("bridge.setup migrates at start", "migrate_slot_choices()" in open(os.path.join(ROOT, "bridge.py")).read().split("def setup", 1)[1][:600])

# ---- wave B2 (X2): the icon names' font too: "" = the "ui" role by default, no family named anywhere
import config as C  # noqa: E402
check("label.font default is \"\" (the shell's interface font role)", C.DEFAULTS["label"]["font"] == "", C.DEFAULTS["label"])
import deskhooks  # noqa: E402
check("label.font key: default \"\", empty allowed", deskhooks.KEYS["label.font"].default == ""
      and deskhooks.KEYS["label.font"].parse("") == "")
fam_lit = re.compile(r"""["']Ari""" + r"""al["']""")
named = [(f, i + 1) for f in sorted(os.listdir(ROOT)) if f.endswith(".py") or f == "launch"
         for i, ln in enumerate(open(os.path.join(ROOT, f), encoding="utf-8", errors="replace")) if fam_lit.search(ln)]
check("no desktop source names a font family in a string", not named, named)
check("the icon names use the role when label.font is \"\"",
      'lab.get("font") or bridge.ui_family()' in open(os.path.join(ROOT, "view.py")).read())

shutil.rmtree(SB, ignore_errors=True)
print("test_cleannames: %d checks, %d failed%s" % (count[0], len(fails), (": " + "; ".join(fails)) if fails else ""), flush=True)
os._exit(1 if fails else 0)
