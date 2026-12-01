"""Paint's settings from outside: `paint.py --status | --get KEY | --set KEY=VALUE | --keys [--json]`, and the
merge-on-save the running windows use so nobody writes an old value back.  No Qt in here
(the command line front end must answer in well under a second)."""
import json
import os
import re
import sys

import wire  # noqa: E402,F401  (puts the library on sys.path)
from nfua_common import apps, cli as wcli  # noqa: E402
from nfua_common import config as wconfig  # noqa: E402
from nfua_common import paths  # noqa: E402

CONFIG = os.environ.get("NFUA_PAINT_CONFIG") or paths.config_dir("paint", "config.json")
RUN_DIR = os.environ.get("NFUA_PAINT_RUN") or paths.cache_dir("paint", "run")


def _old_config_dir():
    """Former settings folder from the shell's transition table (empty once retired)."""
    try:
        olds = apps.names("nfua-paint", "folder")[1:]
    except Exception:
        return ""
    return os.path.join(paths.base("config"), olds[0]) if olds else ""


def migrate():
    """Once at start: the old settings folder is copied to the new place (never moved). Skipped
    when a test names its own file or when the transition table is gone."""
    if os.environ.get("NFUA_PAINT_CONFIG"):
        return None
    old = _old_config_dir()
    if not old:
        return None
    try:
        return paths.migrate("paint", old)
    except OSError as e:
        print("paint: settings copy failed (%s); starting with the defaults" % e, file=sys.stderr)
        return None


DEFAULTS = {
    "geometry": None, "maximized": True, "tool": "brush", "color1": "#ff0000", "color2": "#ffffff",
    "custom_colors": [], "palette": [], "jpeg_quality": 92, "webp_quality": 90, "last_dir": "", "grid": False,
    "statusbar": True, "recent": [], "new_size": [1600, 900],
    "opts": {
        "pencil": {"size": 1}, "brush": {"size": 10}, "highlighter": {"size": 18}, "eraser": {"size": 16},
        "line": {"size": 3, "smooth": True}, "arrow": {"size": 5, "smooth": True},
        "rect": {"size": 3, "mode": "outline", "smooth": True},
        "ellipse": {"size": 3, "mode": "outline", "smooth": True},
        "text": {"size": 32, "bold": False, "italic": False, "smooth": True, "opaque": False},
        "fill": {"tol": 10}, "blur": {"size": 10}, "pixelate": {"size": 12},
        "crop": {"aspect": "Free", "custom": "5:4", "portrait": False, "snap": True, "tol": 8},
    },
}
TOOL_NAMES = ["select", "free", "crop", "pencil", "brush", "highlighter", "eraser", "fill", "text", "picker",
              "line", "arrow", "rect", "ellipse", "blur", "pixelate"]


# ------------------------------------------------------------------ the settings file
flatten = wconfig.leaves        # {"opts": {"brush": {"size": 10}}} -> {"opts.brush.size": 10}


def load(path=None):
    """The settings as the app sees them: defaults, then what the file says (known keys only)."""
    d = json.loads(json.dumps(DEFAULTS))
    data = wconfig.read(path or CONFIG)
    opts = data.pop("opts", {})
    d.update({k: v for k, v in data.items() if k in DEFAULTS})
    if isinstance(opts, dict):
        for k, v in opts.items():
            if k in d["opts"] and isinstance(v, dict):
                d["opts"][k].update(v)
    return d


def merge_write(changes, path=None):
    """Write `changes` (dotted key -> value) into the file, keeping every other key as the file
    has it now (locked, atomic).  A broken file is replaced (Paint's policy; the broken text is
    kept as <file>.broken)."""
    return wconfig.merge_write(path or CONFIG, changes, replace_broken=True)


# ------------------------------------------------------------------ settable keys
def _size(v):
    if isinstance(v, (list, tuple)):
        parts = list(v)
    else:
        s = str(v).strip()
        if s.startswith("["):
            try:
                parts = json.loads(s)
            except ValueError:
                raise ValueError("expected WxH, for example 1600x900") from None
        else:
            parts = re.split(r"[x,*\s]+", s.lower())
    if len(parts) != 2:
        raise ValueError("expected WxH, for example 1600x900")
    return [wcli.Int(0, 1, 16000).parse(p) for p in parts]


def _colour(v):
    s = str(v).strip().lower()
    m = re.fullmatch(r"#([0-9a-f]{6}|[0-9a-f]{8})", s)
    if not m:
        raise ValueError("expected #rrggbb or #aarrggbb")
    return "#" + ("ff" + m.group(1) if len(m.group(1)) == 6 else m.group(1))


def _keys():
    d = DEFAULTS
    k = {"grid": wcli.Bool(d["grid"], "pixel grid (View menu)"),
         "statusbar": wcli.Bool(d["statusbar"], "status bar (View menu)"),
         "jpeg_quality": wcli.Int(d["jpeg_quality"], 1, 100, "default JPEG save quality"),
         "webp_quality": wcli.Int(d["webp_quality"], 1, 100, "default WebP save quality"),
         "new_size": wcli.Custom(d["new_size"], _size, "size of File > New", takes="WxH, 1..16000 each"),
         "tool": wcli.Word(d["tool"], [t for t in TOOL_NAMES if t != "crop"], "active tool"),
         "color1": wcli.Custom(d["color1"], _colour, "colour 1", takes="#rrggbb or #aarrggbb"),
         "color2": wcli.Custom(d["color2"], _colour, "colour 2", takes="#rrggbb or #aarrggbb")}
    for t, o in d["opts"].items():
        if t == "crop":
            continue   # tied to the crop tool's live fields: set it in the window
        for key, dv in o.items():
            name = f"opts.{t}.{key}"
            if key == "mode":
                k[name] = wcli.Word(dv, ("outline", "both", "fill"), f"{t} tool: shape fill style")
            elif isinstance(dv, bool):
                k[name] = wcli.Bool(dv, f"{t} tool: {key} switch")
            elif key == "tol":
                k[name] = wcli.Int(dv, 0, 100, f"{t} tool: tolerance")
            else:
                k[name] = wcli.Int(dv, 1, 500, f"{t} tool: {'block ' if t in ('blur', 'pixelate') else ''}size")
    return k


KEYS = _keys()


def check(key, value):
    """Validated value for a settable key; ValueError (wcli.Bad) with a one-line reason otherwise."""
    return wcli.parse(KEYS, key, value)


# ------------------------------------------------------------------ running windows
def register():
    try:
        os.makedirs(RUN_DIR, exist_ok=True)
        open(os.path.join(RUN_DIR, str(os.getpid())), "w").close()
    except OSError:
        pass


def unregister():
    try:
        os.unlink(os.path.join(RUN_DIR, str(os.getpid())))
    except OSError:
        pass


def running():
    pids = []
    try:
        names = os.listdir(RUN_DIR)
    except OSError:
        return pids
    for n in names:
        if not n.isdigit():
            continue
        try:
            with open(f"/proc/{n}/cmdline", "rb") as f:
                alive = b"paint" in f.read()
        except OSError:
            alive = False
        if alive:
            pids.append(int(n))
        else:
            try:
                os.unlink(os.path.join(RUN_DIR, n))     # a crashed Paint's leftover
            except OSError:
                pass
    return sorted(pids)


# ------------------------------------------------------------------ command line
def status():
    pids = running()
    from nfua_common import theme
    st = {"app": "nfua-paint", "running": bool(pids), "pids": pids, "windows": len(pids), "config": CONFIG,
          "settings": load(), "settable": sorted(KEYS)}
    st.update(theme.status_fields("apps", has_light=True))
    return st


def _value(settings, key):
    cur = flatten(settings)
    if key not in cur:
        raise KeyError(key)
    return cur[key]


def keys(rest):
    """`--keys [--json]`: the settable keys in the shell's common form (nfua_common.cli: the README
    table, or for editors kind / default / limits). Pure: no file read or written, no window."""
    if rest not in ([], ["--json"]):
        print("paint: usage: --keys [--json]", file=sys.stderr)
        return 2
    print(json.dumps(wcli.keys_json(KEYS), indent=1, ensure_ascii=False) if rest else wcli.markdown_table(KEYS))
    return 0


def cli(args):
    cmd, rest = args[0], args[1:]
    if cmd == "--keys":
        return keys(rest)
    migrate()
    try:
        if cmd == "--status":
            print(json.dumps(status(), indent=1))
            return 0
        if cmd == "--get":
            if len(rest) != 1:
                raise ValueError("usage: --get KEY")
            key = rest[0]
            try:
                print(json.dumps(_value(load(), key)))
            except KeyError:
                raise ValueError("unknown key " + key) from None
            return 0
        if cmd == "--set":
            pairs = []
            if len(rest) == 2 and "=" not in rest[0]:
                pairs = [(rest[0], rest[1])]
            else:
                for a in rest:
                    if "=" not in a:
                        raise ValueError("usage: --set KEY=VALUE  (or --set KEY VALUE)")
                    pairs.append(tuple(a.split("=", 1)))
            if not pairs:
                raise ValueError("usage: --set KEY=VALUE  (or --set KEY VALUE)")
            changes = {}
            for k, v in pairs:                                  # all valid or nothing written
                try:
                    changes[k.strip()] = check(k.strip(), v)
                except ValueError as e:
                    raise ValueError(f"{k.strip()}: {e}") from None
            merge_write(changes)
            for k, v in changes.items():
                print(f"{k}={json.dumps(v)}")
            return 0
    except ValueError as e:
        print(f"paint: {e}", file=sys.stderr)
        return 2
    return 2
