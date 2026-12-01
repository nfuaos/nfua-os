"""Presets (stage B): one `.nfua-theme` file that holds the whole look, applied in one go with a
backup and a one-click roll back.

A preset is a set of PARTS. Each part reads and writes ONE owner's settings, only through that
owner's own way: an app's `--status` / `--set` hooks (nfua_common.cli), the library's setters
(dark / light mode), or the user icon file (icons). No other app's file or code is touched.

    presets.parts()                 the parts this system has (an app that is not installed is left out)
    presets.snapshot(ids=None)      {"format", "kind", "name", "parts": {id: values}} of the look NOW
    presets.apply(preset)           backup (a snapshot of every part it touches), then part by part;
                                    returns a Result (per part: done / refused keys / error)
    presets.roll_back()             applies the last backup again
    presets.save_file / load_file   .nfua-theme = a zip: theme.json (+ icons/ like an icon pack),
                                    or a plain JSON file without pictures

File (theme.json inside the zip):
    {"format": 1, "kind": "nfua-theme", "name": "Night", "author": "", "made": "2026-11-19",
     "parts": {"mode": {"apps": "dark", "shell": "dark"},
               "icons": {"calc.app": {"icon": "icons/calc.app/calculator"}},
               "taskbar": {"height": 40, ...}, "frames": {...}, ...}}
A part missing from a preset is left as it is when the preset is applied.
"""
import datetime
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile

from nfua_common import apps as napps
from nfua_common import config, paths

from . import SHORT, gate, packs, picture, store, userlayer
from . import apply as applymod

FORMAT = 1
KIND = "nfua-theme"
EXT = ".nfua-theme"
LIST_NAME = "theme.json"
HOOK_TIMEOUT = 20


class PartError(RuntimeError):
    pass


def _not_real_in_test(argv):
    """Inside a test harness a part never runs a program from the real user's home (the tests use
    stand-ins on a cleaned PATH; this is the second fence)."""
    if not os.environ.get("NFUA_HARNESS"):
        return argv
    import pwd
    real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    raw_home = os.environ.get("HOME") or ""
    fake_home = os.path.realpath(raw_home) if raw_home else ""
    for a in [argv[0]] + [x for x in argv[1:2] if os.path.isabs(x)]:   # the program, or the script it runs
        rp = os.path.realpath(a)
        if rp.startswith(real + os.sep + ".local") or (
                rp.startswith(real + os.sep) and (not fake_home or fake_home == real or
                                                  not rp.startswith(fake_home + os.sep))):
            raise PartError("a test never runs the real %s" % os.path.basename(a))
    return argv


def _value_text(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


class Part:
    id = ""
    title = ""
    keys = None                   # None = every setting the owner has

    def available(self):
        return True

    def read(self):
        raise NotImplementedError

    def write(self, values):
        """Write VALUES; returns {"done": [keys], "refused": {key: why}}."""
        raise NotImplementedError


class HookPart(Part):
    """An app's settings through its own `--status` / `--set` (one `--set` with every key: all or
    nothing; when that is refused, key by key, so one read-only key does not block the rest)."""

    def __init__(self, pid, title, app, keys=None, args=(), env=None, one_per_call=False, timeout=HOOK_TIMEOUT,
                 set_json=False):
        self.id, self.title, self.app, self.keys, self.args, self.env = pid, title, app, keys, tuple(args), env
        self.one_per_call, self.timeout, self.set_json = one_per_call, timeout, set_json

    def _script(self):
        """An app with no command on PATH, only its documented `run.py` (the Explorer)."""
        f = napps.folder(self.app)
        p = os.path.join(f, "run.py") if f else None
        return p if p and os.path.isfile(p) else None

    def argv(self, *more):
        a = napps.run_args(self.app, *self.args, *more, environ=self.env)
        if a is None:
            script = self._script()
            if script is None:
                raise PartError("%s is not installed" % self.app)
            import sys
            a = [sys.executable, script, *self.args, *more]
        return _not_real_in_test(a)

    def available(self):
        return napps.command(self.app, environ=self.env) is not None or self._script() is not None

    def _run(self, *more):
        try:
            p = subprocess.run(self.argv(*more), capture_output=True, text=True, timeout=self.timeout,
                               env=self.env, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise PartError("%s did not answer (%s)" % (self.app, e)) from None
        return p.returncode, p.stdout, p.stderr

    def read(self):
        rc, out, err = self._run("--status")
        try:
            st = json.loads(out)
        except ValueError:
            raise PartError("%s --status gave no JSON (%s)" % (self.app, (err or out).strip()[:200])) from None
        settings = st.get("settings") if isinstance(st, dict) else None
        if not isinstance(settings, dict):
            raise PartError("%s --status has no settings" % self.app)
        if self.keys is None:
            return dict(settings)
        return {k: settings[k] for k in self.keys if k in settings}

    def write(self, values):
        if self.keys is not None:
            values = {k: v for k, v in values.items() if k in self.keys}
        if not values:
            return {"done": [], "refused": {}}
        if self.set_json:                 # every key in one call (one rebuild); refused = nothing saved
            rc, out, err = self._run("--set-json", json.dumps(values, ensure_ascii=False, sort_keys=True))
            if rc == 0:
                return {"done": sorted(values), "refused": {}}
        elif not self.one_per_call:
            pairs = ["%s=%s" % (k, _value_text(v)) for k, v in sorted(values.items())]
            rc, out, err = self._run("--set", *pairs)
            if rc == 0:
                return {"done": sorted(values), "refused": {}}
        done, refused = [], {}
        for k in sorted(values):
            rc, out, err = self._run("--set", "%s=%s" % (k, _value_text(values[k])))
            if rc == 0:
                done.append(k)
            else:
                refused[k] = (err or out).strip().splitlines()[-1][:200] if (err or out).strip() else "refused"
        return {"done": done, "refused": refused}


class ModePart(Part):
    """Dark / light mode of the shell and of the apps (nfua_common.theme)."""
    id, title = "mode", "Dark and light mode"

    def read(self):
        from nfua_common import theme
        return {"apps": theme.mode("apps"), "shell": theme.mode("shell")}

    def write(self, values):
        from nfua_common import theme
        v = {k: values[k] for k in ("apps", "shell") if values.get(k) in ("dark", "light")}
        bad = {k: "needs dark or light" for k in values if k not in v}
        if v:
            theme.set_mode(**v)
        return {"done": sorted(v), "refused": bad}


class AccentPart(Part):
    """The shell-wide accent colour (nfua_common.theme.set_accent, library 0.2.5): "#rrggbb" or
    None = the default. Left out while the library in use has no setter."""
    id, title = "accent", "Accent colour"
    NEEDS = "library 0.2.5 (theme.accent_setting / set_accent)"

    def available(self):
        from nfua_common import theme
        return hasattr(theme, "set_accent") and hasattr(theme, "accent_setting")

    def read(self):
        from nfua_common import theme
        return {"accent": theme.accent_setting()}

    def write(self, values):
        from nfua_common import theme
        if "accent" not in values:
            return {"done": [], "refused": {k: "unknown key" for k in values}}
        try:
            theme.set_accent(values["accent"])
        except ValueError as e:
            return {"done": [], "refused": {"accent": str(e)[:200]}}
        return {"done": ["accent"], "refused": {k: "unknown key" for k in values if k != "accent"}}


class FontsPart(Part):
    """The shell's font roles (nfua_common.fonts.set_role, library 0.2.5): {role: "Family" or
    {"family", "size"} or None = the desktop's / the free default}. Only roles chosen in the roles
    file are stored (a desktop font is not the user's choice). Left out without the setter."""
    id, title = "fonts", "Fonts by role"
    NEEDS = "library 0.2.5 (fonts.set_role / size / choices)"
    ROLES = ("ui", "mono", "serif", "symbol")

    def available(self):
        from nfua_common import fonts
        return all(hasattr(fonts, n) for n in ("set_role", "choices", "size"))

    def read(self):
        from nfua_common import fonts
        ch = fonts.choices()
        out = {}
        for r in self.ROLES:
            fam, src = ch.get(r, (None, None))
            if fam and src == "file":
                size = fonts.size(r)
                out[r] = fam if size is None else {"family": fam, "size": size}
            else:
                out[r] = None
        return out

    def write(self, values):
        from nfua_common import fonts
        done, refused = [], {}
        for r, v in sorted(values.items()):
            if r not in self.ROLES:
                refused[r] = "unknown role"
                continue
            fam, size = (v.get("family"), v.get("size")) if isinstance(v, dict) else (v, None)
            try:
                fonts.set_role(r, fam, size)
                done.append(r)
            except ValueError as e:
                refused[r] = str(e)[:200]
        return {"done": done, "refused": refused}


class IconsPart(Part):
    """The user's icon choices. In a preset each entry is {"source": ...} (a file / set the
    system has) or, inside a .nfua-theme zip, {"icon": "icons/<slot>/<name>"} (bundled)."""
    id, title = "icons", "Icons"

    def read(self):
        return userlayer.user_choices()

    def write(self, values):
        now = userlayer.user_choices()
        changes = {s: None for s in now if s not in values}
        for s, e in values.items():
            if isinstance(e, dict) and isinstance(e.get("source"), str):
                changes[s] = {k: e[k] for k in ("source", "tint") if k in e}
        if changes:
            store.save(changes, "Preset icons")
        return {"done": sorted(values), "refused": {}}


class IconLookPart(Part):
    """Icon look: one variant per icon family (iconlook.py; the families are data). Slot families
    go into the user's icon file in ONE change (one backup); key families through the owning
    app's `--set` (one call per app). Read: the variant in force per family, None = mixed (the
    user's own picks; never written back)."""
    id, title = "iconlook", "Icon look"

    def __init__(self, env=None):
        self.env = env

    def available(self):
        from . import iconlook
        return bool(iconlook.load()["families"])

    def _hook(self, app):
        return HookPart("iconlook-" + app, app, app, None, env=self.env)

    def read(self):
        from . import iconlook
        data = iconlook.load()
        choices = userlayer.user_choices()
        out, settings = {}, {}
        for fid, fam in data["families"].items():
            if fam["kind"] == "slots":
                out[fid] = iconlook.current_slots(data, fid, choices)
                continue
            app = fam["app"]
            if app not in settings:
                h = self._hook(app)
                try:
                    settings[app] = h.read() if h.available() else None
                except PartError:
                    settings[app] = None
            if settings[app] is None or fam["key"] not in settings[app]:
                continue                 # the app is not here (or too old): the family is left out
            v = settings[app][fam["key"]]
            out[fid] = next((vid for vid, x in fam["variants"].items() if x["value"] == v), None)
        return out

    def write(self, values):
        from . import iconlook
        data = iconlook.load()
        done, refused, slot_changes, by_app = [], {}, {}, {}
        for fid, vid in sorted(values.items()):
            fam = data["families"].get(fid)
            if fam is None:
                refused[fid] = "no such icon family"
                continue
            if vid is None:
                continue                  # mixed: nothing to put back
            if vid not in fam["variants"]:
                refused[fid] = "no variant %r (has %s)" % (vid, ", ".join(fam["variants"]))
                continue
            if fam["kind"] == "slots":
                try:
                    ch, missing = iconlook.slot_changes(data, fid, vid)
                except ValueError as e:
                    refused[fid] = str(e)[:200]
                    continue
                slot_changes.update(ch)
                done.append(fid)
                if missing:
                    refused[fid + ".missing"] = "no picture in the set for: %s (those keep the apps' own)" % ", ".join(missing)
            else:
                by_app.setdefault(fam["app"], {})[fam["key"]] = (fid, fam["variants"][vid]["value"])
        if slot_changes:
            try:
                store.save(slot_changes, "Icon look")
            except (ValueError, OSError) as e:
                for fid in list(done):
                    if data["families"][fid]["kind"] == "slots":
                        done.remove(fid)
                        refused[fid] = str(e)[:200]
        for app, keys in sorted(by_app.items()):
            h = self._hook(app)
            if not h.available():
                for _k, (fid, _v) in keys.items():
                    refused[fid] = "%s is not installed" % app
                continue
            try:
                r = h.write({k: v for k, (_f, v) in keys.items()})
            except PartError as e:
                r = {"done": [], "refused": {k: str(e) for k in keys}}
            for k, (fid, _v) in keys.items():
                if k in r["done"]:
                    done.append(fid)
                else:
                    refused[fid] = r["refused"].get(k, "refused")
        return {"done": sorted(done), "refused": refused}


class WallpaperPart(HookPart):
    """The desktop's background: mode (picture / color / slideshow), picture, fit and plain colour,
    through the desktop's own hooks (`--status` "settings", `--set wallpaper.K=V ...`, all or
    nothing, also with no desktop running; desktop a6a1c22 / 0e8f171). The preset keys stay
    image / style / color (+ mode), so older presets and bundled pictures keep working."""
    STYLES = ("fill", "fit", "stretch", "center", "tile", "span")
    MODES = ("picture", "color", "slideshow")
    KEYS = ("mode", "image", "style", "color")

    def __init__(self, env=None):
        super().__init__("wallpaper", "Desktop background", "nfua-desktop", None, env=env)

    def read(self):
        s = super().read()
        if "wallpaper.image" not in s and "wallpaper.color" not in s:
            raise PartError("the desktop's --status has no wallpaper settings (an older desktop)")
        out = {"image": s.get("wallpaper.image") or "", "style": s.get("wallpaper.style") or "fill",
               "color": s.get("wallpaper.color") or "#000000"}
        mode = s.get("wallpaper.mode") or ""
        out["mode"] = mode if mode in self.MODES else ("picture" if out["image"] else "color")
        return out

    def write(self, values):
        refused, send = {}, {}
        for k, v in values.items():
            if k not in self.KEYS:
                refused[k] = "unknown key"
            elif k == "image" and v and not os.path.isfile(v):
                refused[k] = "the picture is not there: %s" % v
            elif k == "style" and v not in self.STYLES:
                refused[k] = "needs one of %s" % ", ".join(self.STYLES)
            elif k == "mode" and v not in self.MODES:
                refused[k] = "needs one of %s" % ", ".join(self.MODES)
            else:
                send["wallpaper." + k] = "" if v is None else v
        res = super().write(send)
        refused.update({k.split(".", 1)[1]: why for k, why in res["refused"].items()})
        return {"done": [k.split(".", 1)[1] for k in res["done"]], "refused": refused}


# (part id, title, app new name, keys or None = all its settings, options). Only LOOK keys: no
# lists of the user's own things (pinned apps, tray order) and nothing personal (the solar
# clock's place), so a preset can be shared.
HOOK_PARTS = [
    ("taskbar", "Taskbar", "nfua-taskbar", (
        "accent", "alignment", "autohide", "edge", "hard_edge", "height", "rows", "size", "small_buttons",
        "style", "vertical_width", "search.mode", "search.box_width", "search.icon_size",
        "tasks.button_width", "tasks.combine", "tasks.gap", "tasks.icon_size", "tasks.icon_scale",
        "tasks.icon_fill", "tasks.label_width", "tasks.optical_size", "tasks.progress_look",
        "tasks.running_line_px", "tasks.running_style", "tasks.badges", "tray.icon_size", "tray.padding",
        "peek.width", "start.logo_pattern", "start.logo_colours", "start.logo_gap", "start.logo_off",
        "start.logo_low_contrast", "start.width", "taskview.icon_size", "network.icon_size",
        "volume.icon_size", "actioncenter.icon_size", "clock.padding", "colors.background", "colors.edge",
        "colors.hover", "colors.pressed", "colors.running", "colors.running_line", "colors.active",
        "colors.active_line", "colors.text", "colors.accent", "colors.flyout"), {"timeout": 60}),
    ("startmenu", "Start menu", "nfua-startmenu", ("left_theme", "home_max", "hover_ms", "width", "right_width",
                                                   "height", "row_height", "icon_size", "font_px", "font_role"), {}),
    ("frames", "Window frames", "nfua-frames", (
        "title_height", "border", "border_color", "title_active", "title_inactive", "text_active",
        "text_inactive", "close_hover", "close_pressed", "title_alignment", "show_app_icon",
        "button_layout", "accent_border", "accent_color", "button_style", "corner_radius", "title_font",
        "title_font_size", "title_font_bold"), {"set_json": True, "timeout": 120}),
    ("alttab", "Task switcher", "nfua-alttab", ("thumb_height", "font_px", "scale"), {}),
    ("notes", "Notification Center", "nfua-actioncenter", ("panel_width", "tile_columns", "tile_height",
                                                            "accent_tiles", "toast_corner"), {}),
    ("desktop", "Desktop icons", "nfua-desktop", ("icon_size", "label.font", "label.size_pt", "label.smooth",
                                                  "label.shadow", "label.lines", "label.line_height",
                                                  "label.letter_spacing"), {}),
]


def parts(env=None):
    """The parts of this system, in apply order (an app that is not installed is left out)."""
    out = [ModePart()] + [p for p in (AccentPart(), FontsPart()) if p.available()] + [IconsPart()]
    il = IconLookPart(env)
    if il.available():
        out.append(il)
    for pid, title, app, keys, opts in HOOK_PARTS:
        p = HookPart(pid, title, app, keys, env=env, **opts)
        if p.available():
            out.append(p)
    wp = WallpaperPart(env)
    if wp.available():
        out.append(wp)
    return out


def part_map(env=None):
    return {p.id: p for p in parts(env)}


def snapshot(ids=None, name="Snapshot", env=None):
    """The look now. Parts that cannot be read are listed in "unreadable"."""
    data = {"format": FORMAT, "kind": KIND, "name": name, "author": "",
            "made": datetime.date.today().isoformat(), "parts": {}, "unreadable": {}}
    for p in parts(env):
        if ids is not None and p.id not in ids:
            continue
        try:
            data["parts"][p.id] = p.read()
        except (PartError, OSError, ValueError) as e:
            data["unreadable"][p.id] = str(e)
    if not data["unreadable"]:
        del data["unreadable"]
    return data


# ----------------------------------------------------------------------------- backups
def backup_dir(environ=None):
    return paths.state_dir(SHORT, "preset-backups", environ=environ)


def backups(environ=None):
    d = backup_dir(environ)
    try:
        return [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.endswith(".json")]
    except OSError:
        return []


class Result:
    def __init__(self, name, backup):
        self.name, self.backup, self.parts = name, backup, {}
        self.launchers = None             # the launcher icon refresh after it (apply.refresh_launchers)

    @property
    def ok(self):
        return all(not r.get("error") and not r.get("refused") for r in self.parts.values())

    def as_dict(self):
        return {"preset": self.name, "backup": self.backup, "ok": self.ok, "parts": self.parts,
                "launchers": self.launchers}


def check(preset):
    """Problems of a preset's data ([] = fine)."""
    out = []
    if not isinstance(preset, dict) or preset.get("kind") != KIND or preset.get("format") != FORMAT:
        return ["not a preset of format %d" % FORMAT]
    if not isinstance(preset.get("parts"), dict):
        return ["\"parts\" must be an object"]
    for pid, v in preset["parts"].items():
        if not isinstance(v, dict):
            out.append("part %s must be an object" % pid)
    return out


def apply(preset, env=None, environ=None, backup=True, what=None, backup_ids=None):
    """Apply PRESET's parts (unknown / missing parts are skipped and named). A backup of every
    part it touches is written first; `roll_back()` applies it again."""
    gate.check(environ)
    bad = check(preset)
    if bad:
        raise ValueError("; ".join(bad))
    pm = part_map(env)
    want = [pid for pid in preset["parts"] if pid in pm]
    path = None
    unreadable = {}
    if backup:
        ids = set(want) | set(backup_ids or ())
        before = snapshot(ids=ids, name="Before %s" % preset.get("name", "preset"), env=env)
        unreadable = before.pop("unreadable", None) or {}
        if before["parts"] or not (set(want) & set(unreadable)):
            d = backup_dir(environ)
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "before-%s-%d.json" % (time.strftime("%Y%m%d-%H%M%S"), os.getpid()))
            config.atomic_write(path, before)
    res = Result(preset.get("name", ""), path)
    icons_before = userlayer.user_choices() if {"icons", "iconlook"} & (set(want) - set(unreadable)) else None
    order = [p.id for p in parts(env)]
    for pid in sorted(want, key=order.index):
        if pid in unreadable:
            res.parts[pid] = {"done": [], "refused": {},
                              "error": "cannot read current settings for backup (%s); refused overwrite" % unreadable[pid]}
            continue
        try:
            res.parts[pid] = pm[pid].write(preset["parts"][pid])
        except (PartError, gate.Refused, OSError, ValueError) as e:
            res.parts[pid] = {"done": [], "refused": {}, "error": str(e)}
    for pid in preset["parts"]:
        if pid not in pm:
            res.parts[pid] = {"done": [], "refused": {}, "error": "not on this system (skipped)"}
    if icons_before is not None:          # the launcher icons follow (library 0.2.12), then the Start menu
        res.launchers = applymod.after_change(icons_before, userlayer.user_choices(), environ=environ)
    return res


def roll_back(env=None, environ=None):
    """Apply the newest backup again (and remove it only when zero parts report an error).
    Returns its Result, or None."""
    gate.check(environ)
    have = backups(environ)
    if not have:
        return None
    with open(have[-1], encoding="utf-8") as f:
        data = json.load(f)
    res = apply(data, env=env, environ=environ, backup=False)
    if any(r.get("error") for r in res.parts.values()):
        res.backup = have[-1]
    else:
        os.unlink(have[-1])
    return res


# ----------------------------------------------------------------------------- files
DEFAULT_NAME = "NFUA default"
SYSTEM_DEFAULT = os.path.join("nfua", SHORT, "default-preset.json")   # under $XDG_CONFIG_DIRS (/etc/xdg)


def fresh_parts():
    """The look of a fresh account (no file of its own, the live session's look): dark mode, the
    default accent, every font role at the desktop's / the free default, every icon at its default.
    Only the library parts this system has (accent and fonts need library 0.2.5). The apps' own
    parts (taskbar, Start menu, frames, ...) are not in it: their defaults are the apps' own."""
    out = {"mode": {"apps": "dark", "shell": "dark"}}
    if AccentPart().available():
        out["accent"] = {"accent": None}
    if FontsPart().available():
        out["fonts"] = {r: None for r in FontsPart.ROLES}
    out["icons"] = {}
    return out


def system_default_file(environ=None):
    """The distro's own fresh-user preset: the first $XDG_CONFIG_DIRS/nfua/studio/default-preset.json
    (the package ships /etc/xdg/nfua/studio/default-preset.json, a conffile), else None."""
    env = os.environ if environ is None else environ
    for d in (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":"):
        if d.startswith("/"):
            p = os.path.join(d, SYSTEM_DEFAULT)
            if os.path.isfile(p):
                return p
    return None


def builtin_default(environ=None):
    """The built-in "NFUA default" = the look of a fresh account (README 12 of the image: the live
    session's look). Its parts come from the system file (system_default_file) when that is a valid
    preset, else fresh_parts(); a broken system file is named in "notes" and not used."""
    out = {"format": FORMAT, "kind": KIND, "name": DEFAULT_NAME, "author": "NFUA OS", "builtin": True,
           "parts": fresh_parts()}
    p = system_default_file(environ)
    if p:
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            bad = check(data)
        except (OSError, ValueError) as e:
            bad = [str(e)[:200]]
        if bad:
            out["notes"] = ["%s not used: %s" % (p, "; ".join(bad))]
        else:
            out["parts"] = data["parts"]
            out["source"] = p
    return out


def builtin_looks(environ=None):
    """The named icon looks of the families file, as built-in presets (only the Icon look part)."""
    from . import iconlook
    out = []
    for name, look in sorted(iconlook.load(environ)["looks"].items()):
        if isinstance(look, dict) and look:
            out.append({"format": FORMAT, "kind": KIND, "name": name, "author": "NFUA OS", "builtin": True,
                        "parts": {"iconlook": dict(look)}})
    return out


def save_file(preset, dest, environ=None):
    """Write PRESET to DEST (.nfua-theme zip; the icons' pictures go in like an icon pack)."""
    work = tempfile.mkdtemp(prefix=".theme-", dir=os.path.dirname(os.path.abspath(dest)) or ".")
    try:
        data = json.loads(json.dumps(preset))
        icons = data.get("parts", {}).get("icons")
        if isinstance(icons, dict) and icons:
            res = packs.export_pack(os.path.join(work, "pack"), data.get("name", ""),
                                    choices={s: e for s, e in icons.items() if "source" in e}, environ=environ)
            with open(os.path.join(work, "pack", packs.LIST_NAME), encoding="utf-8") as f:
                listed = json.load(f)["slots"]
            data["parts"]["icons"] = listed
            data["missing_icons"] = res["missing"]
            os.unlink(os.path.join(work, "pack", packs.LIST_NAME))
        wp = data.get("parts", {}).get("wallpaper")
        wp_file = None
        if isinstance(wp, dict) and wp.get("image") and os.path.isfile(wp["image"]):
            wp_file = wp["image"]
            wp["image"] = "wallpaper/" + os.path.basename(wp_file)
        tmpzip = dest + ".tmp%d" % os.getpid()
        with zipfile.ZipFile(tmpzip, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(LIST_NAME, json.dumps(data, indent=1, ensure_ascii=False) + "\n")
            if wp_file:
                z.write(wp_file, wp["image"])
            pk = os.path.join(work, "pack")
            for root, _dirs, files in os.walk(pk):
                for fn in sorted(files):
                    full = os.path.join(root, fn)
                    z.write(full, os.path.relpath(full, pk))
        os.replace(tmpzip, dest)
        return dest
    finally:
        shutil.rmtree(work, ignore_errors=True)


def load_file(path, cat, environ=None):
    """Read a .nfua-theme (zip or plain JSON). Bundled icons are checked and copied into the
    Studio's store; the returned preset's icons part then holds {"source": ...} entries.
    Returns (preset, notes)."""
    notes = []
    if zipfile.is_zipfile(path):
        base = picture.store_dir(environ)
        os.makedirs(base, exist_ok=True)
        temp = tempfile.mkdtemp(prefix=".theme-", dir=base)
        try:
            root = packs._unzip_any(path, temp, LIST_NAME)
            with open(os.path.join(root, LIST_NAME), encoding="utf-8") as f:
                data = json.load(f)
            bad = check(data)
            if bad:
                raise packs.PackError("; ".join(bad))
            icons = data["parts"].get("icons")
            if isinstance(icons, dict) and icons:
                with open(os.path.join(root, packs.LIST_NAME), "w", encoding="utf-8") as f:
                    json.dump({"format": packs.FORMAT, "kind": packs.KIND, "name": data.get("name", ""),
                               "slots": icons}, f)
                plan = packs.plan_import(root, cat, environ)
                kept = packs.keep_icons(plan, environ)
                notes += ["%s: %s" % (r["slot"], "; ".join(r["messages"])) for r in plan.rows
                          if r["level"] == "error" or not r["known"]]
                data["parts"]["icons"] = kept
            wp = data["parts"].get("wallpaper")
            if isinstance(wp, dict) and isinstance(wp.get("image"), str) and wp["image"].startswith("wallpaper/"):
                src = os.path.normpath(os.path.join(root, wp["image"]))
                if not packs._inside(src, root) or not os.path.isfile(src) or os.path.islink(src):
                    notes.append("wallpaper: the picture is missing from the preset")
                    wp["image"] = ""
                else:
                    d = paths.data_dir(SHORT, "wallpapers", environ=environ)
                    os.makedirs(d, exist_ok=True)
                    dest = os.path.join(d, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), os.path.basename(src)))
                    shutil.copyfile(src, dest)
                    wp["image"] = dest
        except (ValueError, OSError, zipfile.BadZipFile) as e:
            raise packs.PackError("not a preset that can be read (%s)" % e) from None
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        return data, notes
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise packs.PackError("not a preset that can be read (%s)" % e) from None
    bad = check(data)
    if bad:
        raise packs.PackError("; ".join(bad))
    return data, notes


def peek_file(path, cat=None):
    """Read a .nfua-theme WITHOUT keeping anything (for --plan; an automation session may run it): the
    zip is opened in a temporary folder that is removed again, bundled icons are only checked
    (their entries stay as in the file), nothing goes to the Studio's store. Returns (preset, notes)."""
    if not zipfile.is_zipfile(path):
        return load_file(path, cat)                 # plain JSON: reading keeps nothing either
    notes = []
    temp = tempfile.mkdtemp(prefix="nfua-studio-peek-")
    try:
        root = packs._unzip_any(path, temp, LIST_NAME)
        with open(os.path.join(root, LIST_NAME), encoding="utf-8") as f:
            data = json.load(f)
        bad = check(data)
        if bad:
            raise packs.PackError("; ".join(bad))
        icons = data["parts"].get("icons")
        if isinstance(icons, dict) and icons:
            if cat is None:
                from . import catalog
                cat = catalog.Catalog()
            with open(os.path.join(root, packs.LIST_NAME), "w", encoding="utf-8") as f:
                json.dump({"format": packs.FORMAT, "kind": packs.KIND, "name": data.get("name", ""),
                           "slots": icons}, f)
            plan = packs.plan_import(root, cat)
            notes += ["%s: %s" % (r["slot"], "; ".join(r["messages"])) for r in plan.rows
                      if r["level"] == "error" or not r["known"]]
            plan.close()
        return data, notes
    except (ValueError, OSError, zipfile.BadZipFile) as e:
        raise packs.PackError("not a preset that can be read (%s)" % e) from None
    finally:
        shutil.rmtree(temp, ignore_errors=True)


# ----------------------------------------------------------------------------- the user's presets
def library_dir(environ=None):
    return paths.data_dir(SHORT, "presets", environ=environ)


def user_presets(environ=None):
    """[(path, preset)] of the presets the user made or imported."""
    d = library_dir(environ)
    out = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json"):
            continue
        try:
            with open(os.path.join(d, n), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if not check(data):
            out.append((os.path.join(d, n), data))
    return out


def store_preset(preset, environ=None, path=None):
    """Keep a preset in the user's list (a JSON file; icons as {"source"} entries)."""
    gate.check(environ)
    d = library_dir(environ)
    os.makedirs(d, exist_ok=True)
    if path is None:
        safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in preset.get("name", "preset").lower())[:40] or "preset"
        path = os.path.join(d, "%s.json" % safe)
        n = 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(d, "%s-%d.json" % (safe, n))
    config.atomic_write(path, preset)
    return path


def delete_preset(path, environ=None):
    gate.check(environ)
    if os.path.dirname(os.path.abspath(path)) != os.path.abspath(library_dir(environ)):
        raise ValueError("only presets in the user's list can be deleted")
    os.unlink(path)


# ----------------------------------------------------------------------------- plan and lookup
def plan(preset, env=None):
    """What applying PRESET would change, nothing written: {"parts": {id: {key: [now, new]}},
    "skipped": {id: why}}. Icons compare the whole choice per slot."""
    bad = check(preset)
    if bad:
        raise ValueError("; ".join(bad))
    pm = part_map(env)
    out = {"preset": preset.get("name", ""), "parts": {}, "skipped": {}}
    for pid, want in preset["parts"].items():
        p = pm.get(pid)
        if p is None:
            out["skipped"][pid] = "not on this system"
            continue
        try:
            now = p.read()
        except (PartError, OSError, ValueError) as e:
            out["skipped"][pid] = str(e)
            continue
        if pid == "icons":
            keys = set(now) | set(want)
            diff = {k: [now.get(k), want.get(k)] for k in sorted(keys) if now.get(k) != want.get(k)}
        else:
            if p.keys is not None:
                want = {k: v for k, v in want.items() if k in p.keys}
            diff = {k: [now.get(k), v] for k, v in sorted(want.items()) if now.get(k) != v}
        out["parts"][pid] = diff
    lp = launcher_plan(preset, pm)
    if lp:
        out["launchers"] = lp
    return out


def launcher_plan(preset, pm=None):
    """The launcher icon step of applying PRESET: the apps whose launcher slot would change, then
    the Start menu reload when files change (None when nothing / no renderer in the library)."""
    if not applymod.library_renders_launchers():
        return None
    now = userlayer.user_choices()
    target = dict(now)
    icons = preset["parts"].get("icons")
    if isinstance(icons, dict):
        target = {s: e for s, e in icons.items() if isinstance(e, dict) and "source" in e}
    look = preset["parts"].get("iconlook")
    if isinstance(look, dict):
        from . import iconlook
        data = iconlook.load()
        for fid, vid in look.items():
            fam = data["families"].get(fid)
            if fam and fam["kind"] == "slots" and vid in fam["variants"]:
                try:
                    ch, _missing = iconlook.slot_changes(data, fid, vid)
                except ValueError:
                    continue
                for sid, e in ch.items():
                    if e is None:
                        target.pop(sid, None)
                    else:
                        target[sid] = e
    apps = applymod.launcher_apps(now, target)
    if not apps:
        return None
    back = [a for a in apps if (a + ".app") not in target]
    return {"apps": apps, "back_to_installed": back,
            "then": "the library renders their launcher icons%s; %s when a file changed" % (
                " (the installed ones come back for %s)" % ", ".join(back) if back else "", applymod.MENU_RELOAD)}


def find(name_or_path, cat=None, environ=None, peek=False):
    """A preset by the built-in name, a name in the user's list, or a file (peek=True: read only,
    see peek_file). Returns (preset, notes)."""
    for b in [builtin_default(environ)] + builtin_looks(environ):
        if name_or_path == b["name"]:
            return b, []
    for _p, data in user_presets(environ):
        if data.get("name") == name_or_path:
            return data, []
    if os.path.isfile(name_or_path):
        if cat is None:
            from . import catalog
            cat = catalog.Catalog()
        return peek_file(name_or_path, cat) if peek else load_file(name_or_path, cat, environ)
    raise ValueError("no preset named %r and no such file" % name_or_path)


def listing(env=None, environ=None):
    """For --presets --json: the built-in one, the user's, the parts this system has, backups."""
    items = [{"name": b["name"], "builtin": True, "parts": sorted(b["parts"])}
             for b in [builtin_default(environ)] + builtin_looks(environ)]
    for path, data in user_presets(environ):
        items.append({"name": data.get("name", ""), "path": path, "author": data.get("author", ""),
                      "parts": sorted(data.get("parts", {}))})
    return {"presets": items, "parts": [{"id": p.id, "title": p.title,
                                         "keys": list(p.keys) if getattr(p, "keys", None) else None}
                                        for p in parts(env)],
            "backups": len(backups(environ))}
