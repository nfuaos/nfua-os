"""Step 2: the look (NFUA Studio presets, NFUA Start menu layout, NFUA Explorer folder style,
NFUA Settings icon style, NFUA Frames window corners).

Welcome builds one preset file for Studio parts from the choice (`mode`, `accent`,
`accent_surfaces`, `style`, `wallpaper`, or an optional CLI `preset`) and applies it with
`nfua-studio --apply-preset FILE`, so one Roll back in Studio takes those changes back.
Desktop style (`style`: classic | modern) also pairs with `nfua-startmenu --set layout=<classic|modern>`
(Classic 2-column Start menu vs Modern Grid Start menu; users can still mix & match freely in
Settings -> Personalisation -> Start).
Icon & folder style (`folder_icons`: classic | esports) is applied through BOTH
`nfua-explorer --set folder_icons=<val>` AND `nfua-settings --set icon_style=<line|sharp>`
(`classic` -> `line`, `esports` -> `sharp`), and window corners (`corner_radius`: 0 | 4 | 8 | 12)
through `nfua-frames --set corner_radius=<val>`.
"""
import json
import os
import re
import shutil
import tempfile
import zipfile

from nfua_common import paths

from . import safety

KEEP_PRESET = ""
NAME = "Welcome look"
# Accent colours offered on the page (any #rrggbb works on the command line).
ACCENTS = ("#0078d7", "#0063b1", "#8764b8", "#b146c2", "#e3008c", "#c30052", "#e81123", "#ca5010",
           "#ff8c00", "#986f0b", "#10893e", "#00b294", "#038387", "#2d7d9a", "#515c6b", "#69797e")
HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# M-11 / R36: switchable desktop look presets paired with Start menu layout (trademark-free names).
STYLES = (
    {"id": "classic", "title": "Classic Desktop", "subtitle": "Classic bar · Classic 2-column Start menu",
     "desc": "Classic left taskbar and Classic 2-column Start menu with familiar desktop shortcuts "
             "(mix & match anytime in Settings → Personalisation → Start)",
     "startmenu_layout": "classic"},
    {"id": "modern", "title": "Modern Centered", "subtitle": "Centered bar · Modern Grid Start menu",
     "desc": "Centered taskbar and Modern Grid Start menu with familiar desktop shortcuts "
             "(mix & match anytime in Settings → Personalisation → Start)",
     "startmenu_layout": "modern"},
)
STYLE_IDS = tuple(s["id"] for s in STYLES)
STYLE_TO_STARTMENU_LAYOUT = {s["id"]: s["startmenu_layout"] for s in STYLES}
STARTMENU_LAYOUT_VALUES = ("classic", "modern")
STYLE_OVERRIDES = {
    "classic": {"taskbar": {"style": "classic", "alignment": "left"},
                "frames": {"button_layout": "O|HMC", "title_alignment": "left"}},
    "modern": {"taskbar": {"style": "modern", "alignment": "center"},
               "frames": {"button_layout": "O|HMC", "title_alignment": "left"}},
}

FOLDER_STYLES = (
    {"id": "classic", "title": "Classic / Rounded", "icon_style": "line"},
    {"id": "esports", "title": "Esports", "icon_style": "sharp"},
)
FOLDER_STYLE_IDS = tuple(f["id"] for f in FOLDER_STYLES)
FOLDER_TO_ICON_STYLE = {f["id"]: f["icon_style"] for f in FOLDER_STYLES}
ICON_STYLE_VALUES = ("line", "sharp")
CORNER_RADII = (
    {"value": 0, "title": "Square (Off)"},
    {"value": 4, "title": "Small"},
    {"value": 8, "title": "Medium"},
    {"value": 12, "title": "Large"},
)
CORNER_RADIUS_VALUES = tuple(c["value"] for c in CORNER_RADII)

# M-28: 5 bundled 4K dark wallpapers from nfua-backgrounds.
BUNDLED_WALLPAPERS = (
    ("nfua-crimson-chevron-4k", "Crimson Chevron", "Ruby geometric"),
    ("nfua-midnight-silk-4k", "Midnight Silk", "Deep indigo waves"),
    ("nfua-ember-ridge-4k", "Ember Ridge", "Warm obsidian glow"),
    ("nfua-emerald-blade-4k", "Emerald Blade", "Crisp dark teal"),
    ("nfua-amethyst-eclipse-4k", "Amethyst Eclipse", "Violet horizon"),
)
DEFAULT_WALLPAPER_ID = "nfua-crimson-chevron-4k"


def startmenu_layout_for_style(style_id):
    """Return Start menu `layout` ('classic' | 'modern') paired with a desktop style."""
    return STYLE_TO_STARTMENU_LAYOUT.get(style_id)


def icon_style_for_folder_style(folder_style):
    """Return Settings `icon_style` ('line' | 'sharp') paired with a folder style."""
    return FOLDER_TO_ICON_STYLE.get(folder_style)


def wallpaper_dirs():
    dirs = []
    env_dir = paths.test_env("NFUA_WELCOME_BACKGROUNDS")
    if env_dir:
        dirs.append(env_dir)
    dirs.append("/usr/share/backgrounds/nfua")
    try:
        from nfua_common import apps
        bg_repo = apps.folder("nfua-backgrounds")
        if bg_repo:
            dirs.append(os.path.join(bg_repo, "artwork"))
    except Exception:
        pass
    return [d for d in dirs if d and os.path.isdir(d)]


def wallpapers():
    """Return available bundled 4K wallpapers: [{"id", "title", "subtitle", "path"}]."""
    dirs = wallpaper_dirs()
    out = []
    for wid, title, sub in BUNDLED_WALLPAPERS:
        found = None
        for d in dirs:
            for ext in (".jpg", ".jpeg", ".png"):
                cand = os.path.join(d, wid + ext)
                if os.path.isfile(cand):
                    found = cand
                    break
            if found:
                break
        if found:
            out.append({"id": wid, "title": title, "subtitle": sub, "path": found})
    return out


def default_wallpaper_path():
    for w in wallpapers():
        if w["id"] == DEFAULT_WALLPAPER_ID:
            return w["path"]
    ws = wallpapers()
    return ws[0]["path"] if ws else None


def resolve_wallpaper(val):
    """Resolve wallpaper id or file path to an existing path (or None)."""
    if not val:
        return None
    val = str(val).strip()
    if os.path.isfile(os.path.expanduser(val)):
        return os.path.expanduser(val)
    for w in wallpapers():
        if w["id"] == val:
            return w["path"]
    return None


def command():
    from nfua_common import apps
    return apps.command("nfua-studio")


def startmenu_command():
    from nfua_common import apps
    return apps.command("nfua-startmenu")


def explorer_command():
    from nfua_common import apps
    return apps.command("nfua-explorer")


def settings_command():
    from nfua_common import apps
    return apps.command("nfua-settings")


def frames_command():
    from nfua_common import apps
    return apps.command("nfua-frames")


def _json(argv):
    rc, out, err = safety.run(argv, read_only=True, timeout=60)
    if rc != 0:
        raise RuntimeError((err.strip() or out.strip() or "exit %d" % rc)[:300])
    try:
        return json.loads(out)
    except ValueError:
        raise RuntimeError("NFUA Studio gave no readable answer")


def current_startmenu_layout():
    """Return (available: bool, value: 'classic'|'modern'). Read-only."""
    cmd = startmenu_command()
    if not cmd:
        return False, "classic"
    rc, out, _err = safety.run([cmd, "--get", "layout"], read_only=True, timeout=20)
    if rc == 0:
        try:
            val = json.loads(out)
        except ValueError:
            val = out.strip().strip('"').strip("'")
        if isinstance(val, str) and val.strip().lower() in STARTMENU_LAYOUT_VALUES:
            return True, val.strip().lower()
    return True, "classic"


def current_folder_icons():
    """Return (available: bool, value: 'classic'|'esports'). Read-only."""
    cmd = explorer_command()
    if not cmd:
        return False, "classic"
    rc, out, _err = safety.run([cmd, "--get", "folder_icons"], read_only=True, timeout=20)
    if rc == 0:
        try:
            val = json.loads(out)
        except ValueError:
            val = out.strip().strip('"').strip("'")
        if isinstance(val, str) and val.strip().lower() in FOLDER_STYLE_IDS:
            return True, val.strip().lower()
    return True, "classic"


def current_icon_style():
    """Return (available: bool, value: 'line'|'sharp'). Read-only."""
    cmd = settings_command()
    if not cmd:
        return False, "line"
    rc, out, _err = safety.run([cmd, "--get", "icon_style"], read_only=True, timeout=20)
    if rc == 0:
        try:
            val = json.loads(out)
        except ValueError:
            val = out.strip().strip('"').strip("'")
        if isinstance(val, str) and val.strip().lower() in ICON_STYLE_VALUES:
            return True, val.strip().lower()
    return True, "line"


def current_corner_radius():
    """Return (available: bool, value: int). Read-only."""
    cmd = frames_command()
    if not cmd:
        return False, 0
    rc, out, _err = safety.run([cmd, "--get", "corner_radius"], read_only=True, timeout=20)
    if rc == 0:
        try:
            val = int(str(out).strip())
            if 0 <= val <= 12:
                return True, val
        except (TypeError, ValueError):
            pass
    return True, 0


def now():
    """{"available", "presets": [names], "mode", "accent", "accent_surfaces", "style",
    "startmenu_layout_available", "startmenu_layout",
    "folder_icons_available", "folder_icons", "icon_style_available", "icon_style",
    "corner_radius_available", "corner_radius", "error"?}."""
    cmd = command()
    sm_avail, sm_val = current_startmenu_layout()
    fi_avail, fi_val = current_folder_icons()
    is_avail, is_val = current_icon_style()
    cr_avail, cr_val = current_corner_radius()
    d = {"available": bool(cmd), "presets": [], "mode": "", "accent": "", "accent_surfaces": False,
         "style": sm_val if sm_avail else "classic",
         "startmenu_layout_available": sm_avail, "startmenu_layout": sm_val,
         "folder_icons_available": fi_avail, "folder_icons": fi_val,
         "icon_style_available": is_avail, "icon_style": is_val,
         "corner_radius_available": cr_avail, "corner_radius": cr_val}
    if not cmd:
        d["error"] = "NFUA Studio is not installed."
        return d
    try:
        d["presets"] = [p["name"] for p in _json([cmd, "--presets", "--json"]).get("presets", []) if p.get("name")]
        snap = _json([cmd, "--snapshot", "--json"])
        parts = snap.get("parts", snap)
        d["mode"] = (parts.get("mode") or {}).get("apps", "")
        fr = parts.get("frames") or {}
        tb = parts.get("taskbar") or {}
        d["accent"] = fr.get("accent_color", "")
        d["accent_surfaces"] = bool(fr.get("accent_border")) or bool(tb.get("accent"))
        tb_style = str(tb.get("style") or "").strip().lower()
        tb_align = str(tb.get("alignment") or "").strip().lower()
        if tb_style in STYLE_IDS:
            d["style"] = tb_style
        elif tb_align == "center":
            d["style"] = "modern"
        else:
            d["style"] = "classic"
    except (RuntimeError, AttributeError, TypeError) as e:
        d["error"] = str(e)
    return d


def normal(choice):
    """{"preset": name or "", "mode": "light" | "dark" | None, "accent": "#rrggbb" | None,
    "accent_surfaces": bool | None, "style": "classic" | "modern" | None,
    "wallpaper": path | id | None, "folder_icons": "classic" | "esports" | None,
    "corner_radius": 0 | 4 | 8 | 12 | None}. None = leave as it is."""
    if not isinstance(choice, dict):
        raise ValueError("look choice must be an object")
    c = {"preset": str(choice.get("preset") or ""), "mode": choice.get("mode"), "accent": choice.get("accent"),
         "accent_surfaces": choice.get("accent_surfaces"), "style": choice.get("style"),
         "wallpaper": choice.get("wallpaper"), "folder_icons": choice.get("folder_icons"),
         "corner_radius": choice.get("corner_radius")}
    if c["mode"] not in (None, "light", "dark"):
        raise ValueError("mode must be light or dark")
    if c["accent"] is not None:
        if not HEX.match(str(c["accent"])):
            raise ValueError("accent must be #rrggbb")
        c["accent"] = c["accent"].lower()
    if c["accent_surfaces"] is not None:
        c["accent_surfaces"] = bool(c["accent_surfaces"])
    if c["style"] is not None:
        c["style"] = str(c["style"]).strip().lower()
        if c["style"] not in STYLE_IDS:
            raise ValueError("style must be one of: %s" % ", ".join(STYLE_IDS))
    if c["wallpaper"] is not None:
        wp = resolve_wallpaper(c["wallpaper"])
        if not wp:
            raise ValueError("wallpaper not found: %r" % c["wallpaper"])
        c["wallpaper"] = wp
    if c["folder_icons"] is not None:
        c["folder_icons"] = str(c["folder_icons"]).strip().lower()
        if c["folder_icons"] not in FOLDER_STYLE_IDS:
            raise ValueError("folder_icons must be one of: %s" % ", ".join(FOLDER_STYLE_IDS))
    if c["corner_radius"] is not None:
        if isinstance(c["corner_radius"], bool):
            raise ValueError("corner_radius must be one of: %s" % ", ".join(str(x) for x in CORNER_RADIUS_VALUES))
        try:
            cr = int(str(c["corner_radius"]).strip())
        except (TypeError, ValueError):
            raise ValueError("corner_radius must be one of: %s" % ", ".join(str(x) for x in CORNER_RADIUS_VALUES))
        if cr not in CORNER_RADIUS_VALUES:
            raise ValueError("corner_radius must be one of: %s" % ", ".join(str(x) for x in CORNER_RADIUS_VALUES))
        c["corner_radius"] = cr
    return c


def has_studio_parts(c):
    return bool(c["preset"] or c["mode"] is not None or c["accent"] is not None
                or c["accent_surfaces"] is not None or c["style"] is not None or c["wallpaper"] is not None)


def empty(c):
    return not has_studio_parts(c) and c["folder_icons"] is None and c["corner_radius"] is None


def _overlay(parts, c):
    if c["mode"]:
        parts["mode"] = {"apps": c["mode"], "shell": c["mode"]}
    if c.get("style") in STYLE_OVERRIDES:
        ov = STYLE_OVERRIDES[c["style"]]
        tb = dict(parts.get("taskbar") or {})
        tb.update(ov["taskbar"])
        parts["taskbar"] = tb
        fr = dict(parts.get("frames") or {})
        fr.update(ov["frames"])
        parts["frames"] = fr
    if c["accent"] is not None or c["accent_surfaces"] is not None:
        fr = dict(parts.get("frames") or {})
        if c["accent"] is not None:
            fr["accent_color"] = c["accent"]
        if c["accent_surfaces"] is not None:
            fr["accent_border"] = c["accent_surfaces"]
            tb = dict(parts.get("taskbar") or {})
            tb["accent"] = c["accent_surfaces"]
            parts["taskbar"] = tb
        parts["frames"] = fr
    if c.get("wallpaper"):
        parts["wallpaper"] = {"mode": "picture", "image": c["wallpaper"], "style": "fill"}
    return parts


def build(choice, folder):
    """Write the preset file of `choice` into `folder`; returns its path (None: no Studio parts)."""
    c = normal(choice)
    if not has_studio_parts(c):
        return None
    cmd = command()
    if not cmd:
        raise RuntimeError("NFUA Studio is not installed.")
    os.makedirs(folder, exist_ok=True)
    if c["preset"]:
        base = os.path.join(folder, "base.nfua-theme")
        safety.check_write(base)
        rc, _out, err = safety.run([cmd, "--export-preset", c["preset"], base], read_only=True, timeout=60)
        if rc != 0 or not os.path.isfile(base):
            raise RuntimeError("NFUA Studio could not give the preset %r: %s" % (c["preset"], err.strip()[:200]))
        dest = os.path.join(folder, "welcome.nfua-theme")
        safety.check_write(dest)
        with zipfile.ZipFile(base) as zin, zipfile.ZipFile(dest + ".part", "w", zipfile.ZIP_DEFLATED) as zout:
            names = zin.namelist()
            if "theme.json" not in names:
                raise RuntimeError("the exported preset has no theme.json")
            theme = json.loads(zin.read("theme.json").decode("utf-8"))
            theme["parts"] = _overlay(dict(theme.get("parts") or {}), c)
            theme["name"] = "%s (%s)" % (NAME, c["preset"])
            for n in names:
                if n != "theme.json":
                    zout.writestr(zin.getinfo(n), zin.read(n))
            zout.writestr("theme.json", json.dumps(theme, indent=1))
        os.replace(dest + ".part", dest)
        os.remove(base)
        return dest
    dest = os.path.join(folder, "welcome-look.json")
    safety.check_write(dest)
    theme = {"format": 1, "kind": "nfua-theme", "name": NAME, "author": "", "parts": _overlay({}, c)}
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(theme, f, indent=1)
    return dest


def _tempdir():
    base = paths.test_env("NFUA_WELCOME_FENCE") or None if safety.in_harness() else None
    return tempfile.mkdtemp(prefix="nfua-welcome-look-", dir=base)


def plan(choice):
    """Dry run of Look & Style: Studio parts (`--apply-preset --plan`), startmenu_layout,
    folder_icons, icon_style, corner_radius."""
    c = normal(choice)
    if empty(c):
        return {"nothing": True, "changes": {}, "notes": [], "choice": c}
    changes, skipped, notes = {}, {}, []
    err = None
    if has_studio_parts(c):
        tmp = _tempdir()
        try:
            f = build(c, tmp)
            cmd = command()
            res = _json([cmd, "--apply-preset", f, "--plan"])
            changes = {k: v for k, v in (res.get("parts") or {}).items() if v}
            skipped = res.get("skipped") or {}
            notes.extend(res.get("notes") or [])
        except (RuntimeError, OSError, ValueError, zipfile.BadZipFile) as e:
            err = str(e)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    sm_plan = None
    if c["style"] is not None:
        want_sm = startmenu_layout_for_style(c["style"])
        if want_sm is not None:
            sm_avail, sm_cur = current_startmenu_layout()
            if sm_avail:
                sm_plan = {"value": want_sm, "current": sm_cur, "available": True,
                           "command": ["nfua-startmenu", "--set", "layout=%s" % want_sm]}
            else:
                sm_plan = {"value": want_sm, "available": False,
                           "skipped": "NFUA Start menu is not installed"}
                notes.append("NFUA Start menu is not installed; Start menu layout (%s) will be skipped." % want_sm)
    fi_plan = None
    is_plan = None
    if c["folder_icons"] is not None:
        avail, cur = current_folder_icons()
        if avail:
            fi_plan = {"value": c["folder_icons"], "current": cur, "available": True,
                       "command": ["nfua-explorer", "--set", "folder_icons=%s" % c["folder_icons"]]}
        else:
            fi_plan = {"value": c["folder_icons"], "available": False,
                       "skipped": "NFUA Explorer is not installed"}
            notes.append("NFUA Explorer is not installed; folder style (%s) will be skipped." % c["folder_icons"])
        want_is = icon_style_for_folder_style(c["folder_icons"])
        if want_is is not None:
            is_avail, is_cur = current_icon_style()
            if is_avail:
                is_plan = {"value": want_is, "current": is_cur, "available": True,
                           "command": ["nfua-settings", "--set", "icon_style=%s" % want_is]}
            else:
                is_plan = {"value": want_is, "available": False,
                           "skipped": "NFUA Settings is not installed"}
                notes.append("NFUA Settings is not installed; Settings icon style (%s) will be skipped." % want_is)
    cr_plan = None
    if c["corner_radius"] is not None:
        avail, cur = current_corner_radius()
        if avail:
            cr_plan = {"value": c["corner_radius"], "current": cur, "available": True,
                       "command": ["nfua-frames", "--set", "corner_radius=%d" % c["corner_radius"]]}
        else:
            cr_plan = {"value": c["corner_radius"], "available": False,
                       "skipped": "NFUA Frames is not installed"}
            notes.append("NFUA Frames is not installed; window corners (%d px) will be skipped." % c["corner_radius"])
    nothing = ((not err) and (not changes) and (sm_plan is None)
               and (fi_plan is None) and (is_plan is None) and (cr_plan is None))
    out = {"nothing": nothing, "changes": changes, "skipped": skipped, "notes": notes, "choice": c}
    if sm_plan is not None:
        out["startmenu_layout"] = sm_plan
    if fi_plan is not None:
        out["folder_icons"] = fi_plan
    if is_plan is not None:
        out["icon_style"] = is_plan
    if cr_plan is not None:
        out["corner_radius"] = cr_plan
    if err:
        out["error"] = err
    return out


def state_folder():
    from nfua_common import paths
    from . import CFG_APP
    return os.path.join(paths.state_dir(CFG_APP), "look")


def apply(choice):
    """Apply through Studio, Start menu, Explorer, Settings, and Frames (gated)."""
    safety.require()
    c = normal(choice)
    if empty(c):
        return {"ok": True, "done": False}
    ok = True
    done = False
    out = {"ok": True, "done": False}
    errors = []
    notes = []
    if has_studio_parts(c):
        try:
            f = build(c, state_folder())
        except (RuntimeError, OSError, ValueError, zipfile.BadZipFile) as e:
            ok = False
            errors.append(str(e))
        else:
            out["file"] = f
            rc, stdout, err = safety.run([command(), "--apply-preset", f], timeout=180)
            if rc != 0:
                ok = False
                errors.append((err.strip() or stdout.strip() or "exit %d" % rc)[:300])
            else:
                done = True
    if c["style"] is not None:
        want_sm = startmenu_layout_for_style(c["style"])
        if want_sm is not None:
            sm_cmd = startmenu_command()
            if not sm_cmd:
                msg = "NFUA Start menu is not installed; Start menu layout skipped."
                notes.append(msg)
                out["startmenu_layout"] = {"ok": True, "done": False, "skipped": True, "note": msg,
                                           "value": want_sm}
            else:
                rc, stdout, err = safety.run([sm_cmd, "--set", "layout=%s" % want_sm], timeout=60)
                if rc != 0:
                    ok = False
                    msg = (err.strip() or stdout.strip() or "exit %d" % rc)[:300]
                    errors.append("Start menu layout: %s" % msg)
                    out["startmenu_layout"] = {"ok": False, "done": False, "error": msg, "value": want_sm}
                else:
                    done = True
                    out["startmenu_layout"] = {"ok": True, "done": True, "value": want_sm}
    if c["folder_icons"] is not None:
        exp_cmd = explorer_command()
        if not exp_cmd:
            msg = "NFUA Explorer is not installed; folder style skipped."
            notes.append(msg)
            out["folder_icons"] = {"ok": True, "done": False, "skipped": True, "note": msg,
                                   "value": c["folder_icons"]}
        else:
            rc, stdout, err = safety.run([exp_cmd, "--set", "folder_icons=%s" % c["folder_icons"]], timeout=60)
            if rc != 0:
                ok = False
                msg = (err.strip() or stdout.strip() or "exit %d" % rc)[:300]
                errors.append("Folder style: %s" % msg)
                out["folder_icons"] = {"ok": False, "done": False, "error": msg, "value": c["folder_icons"]}
            else:
                done = True
                out["folder_icons"] = {"ok": True, "done": True, "value": c["folder_icons"]}
        want_is = icon_style_for_folder_style(c["folder_icons"])
        if want_is is not None:
            set_cmd = settings_command()
            if not set_cmd:
                msg = "NFUA Settings is not installed; Settings icon style skipped."
                notes.append(msg)
                out["icon_style"] = {"ok": True, "done": False, "skipped": True, "note": msg,
                                     "value": want_is}
            else:
                rc, stdout, err = safety.run([set_cmd, "--set", "icon_style=%s" % want_is], timeout=60)
                if rc != 0:
                    ok = False
                    msg = (err.strip() or stdout.strip() or "exit %d" % rc)[:300]
                    errors.append("Settings icon style: %s" % msg)
                    out["icon_style"] = {"ok": False, "done": False, "error": msg, "value": want_is}
                else:
                    done = True
                    out["icon_style"] = {"ok": True, "done": True, "value": want_is}
    if c["corner_radius"] is not None:
        frm_cmd = frames_command()
        if not frm_cmd:
            msg = "NFUA Frames is not installed; window corners skipped."
            notes.append(msg)
            out["corner_radius"] = {"ok": True, "done": False, "skipped": True, "note": msg,
                                    "value": c["corner_radius"]}
        else:
            rc, stdout, err = safety.run([frm_cmd, "--set", "corner_radius=%d" % c["corner_radius"]], timeout=120)
            if rc != 0:
                ok = False
                msg = (err.strip() or stdout.strip() or "exit %d" % rc)[:300]
                errors.append("Window corners: %s" % msg)
                out["corner_radius"] = {"ok": False, "done": False, "error": msg, "value": c["corner_radius"]}
            else:
                done = True
                out["corner_radius"] = {"ok": True, "done": True, "value": c["corner_radius"]}
    out["ok"] = ok
    out["done"] = done
    if notes:
        out["notes"] = notes
    if errors:
        out["error"] = "; ".join(errors)
    return out
