"""Personalisation: desktop background + icons, taskbar, Start, colours (app modes), window frames.

Sources (see SETTINGS-MAP.md):
  nfua-desktop  ~/.config/nfua/desktop/config.json   watched live, app writes merge with the file
  nfua-taskbar  nfua-taskbar --status / --set        (hook round 2026-11-14)
  nfua-startmenu nfua-startmenu --status / --set (else python3 <its folder>/nfua-startmenu.py)
  nfua-taskmgr  nfua-taskmgr --status / --set
  nfua-notepad  nfua-notepad --status / --set        (dark theme only, the rest is under Apps; `notepad` = its short link)
  nfua-frames   nfua-frames --status / --set         (a set rebuilds the theme: behind Apply)
"""

import store
from model import Page, SetError, button, choice, custom, expander, header, link, note, number, text, toggle, value, list_item
from pages.common import Hook, JsonApp, app_launcher, app_link, as_text, desktop_names, launcher, on_path, py_script, launcher_id, app_cmd

# wallpaper.mode and wallpaper.slideshow: keys Settings defined for the Desktop's slideshow (2026-11-19); until the
# Desktop's DEFAULTS name them, these are the values in force (the Desktop keeps keys it does not know)
SLIDESHOW_DEFAULTS = {"wallpaper.slideshow.folder": "", "wallpaper.slideshow.interval_min": 30,
                      "wallpaper.slideshow.shuffle": False, "wallpaper_hue_shift": "off"}
DESKTOP = JsonApp(lambda: store.app_config("nfua-desktop", "config.json"),
                  lambda: store.project("nfua-desktop", "config.py"), fallbacks=dict(SLIDESHOW_DEFAULTS))
DESKTOP_CLI = Hook(app_cmd("nfua-desktop", "desktop.py"), eq=True, live="the desktop applies it at once")
TASKBAR = Hook(on_path("nfua-taskbar"), live="applied by the taskbar at once")
STARTMENU = Hook(app_cmd("nfua-startmenu", "nfua-startmenu.py"), prefix="start.")   # its command, else its script
TASKMGR = Hook(on_path("nfua-taskmgr"), where=None, prefix="tm.", live="applied by Task Manager at once")
NOTEPAD = Hook(on_path("nfua-notepad", "notepad"), prefix="np.", live="every open Notepad follows at once")
FRAMES = Hook(on_path("nfua-frames"), prefix="frames.")
LOCK = Hook(on_path("nfua-lockscreen"), where="settings", prefix="lock.", live="the lock screen takes it at once")
L_LIVE = "the lock screen takes it at once"

D_LIVE = "the desktop watches the file (live)"
T_LIVE = "applied by the taskbar at once"


def _d(label, *keys, **kw):
    return DESKTOP.toggle(label, *keys, reload=D_LIVE, **kw)


def _t(label, *keys, **kw):
    return TASKBAR.toggle(label, *keys, reload=T_LIVE, **kw)


def _tc(label, options, *keys, **kw):
    return TASKBAR.choice(label, options, *keys, reload=T_LIVE, **kw)


def _tn(label, minmax, *keys, **kw):
    return TASKBAR.number(label, minmax, *keys, reload=T_LIVE, **kw)


# ------------------------------------------------------------------ Background

BG_MODES = [("picture", "Picture"), ("color", "Solid colour"), ("slideshow", "Slideshow")]
HUE_SHIFT_CHOICES = [("off", "Off"), ("slow", "Slow"), ("medium", "Medium"), ("fast", "Fast")]
INTERVALS = [(1, "1 minute"), (10, "10 minutes"), (30, "30 minutes"), (60, "1 hour"), (360, "6 hours"),
             (1440, "1 day")]                      # "Change picture every"


def _hue_shift_get():
    """Current nfua-desktop wallpaper_hue_shift ('off'|'slow'|'medium'|'fast')."""
    valid = dict(HUE_SHIFT_CHOICES)
    argv = DESKTOP_CLI.cmd()
    rc, out, _err = store.run_split(argv + ["--get", "wallpaper_hue_shift"], timeout=5)
    if rc == 0:
        val = out.strip().strip('"').strip("'").lower()
        if val in valid:
            return val
    try:
        v = DESKTOP.get("wallpaper_hue_shift")
        if isinstance(v, str) and v.lower() in valid:
            return v.lower()
    except store.Missing:
        pass
    return "off"


def _hue_shift_set(v):
    """Apply ambient wallpaper hue shift via `nfua-desktop --set wallpaper_hue_shift=<val>`."""
    valid = dict(HUE_SHIFT_CHOICES)
    if v not in valid:
        raise SetError("hue shift must be one of %s" % ", ".join(valid))
    try:
        argv = DESKTOP_CLI.cmd()
    except store.Missing as e:
        raise SetError(str(e))
    try:
        old = _hue_shift_get()
    except store.Missing:
        old = "?"
    rc, out, err = store.run_split(argv + ["--set", "wallpaper_hue_shift=%s" % v], timeout=60)
    DESKTOP_CLI._at = 0.0
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise SetError(line[-1] if line else "%s refused the change (exit code %s)" % (DESKTOP_CLI.shown, rc))
    store.log_change("%s wallpaper_hue_shift" % DESKTOP_CLI.shown, old, v, "--set")


def _bg_mode():
    try:
        m = DESKTOP.get("wallpaper", "mode")
    except store.Missing:
        m = None
    if m in dict(BG_MODES):
        return m
    return "picture" if DESKTOP.get("wallpaper", "image") else "color"


def _bg_mode_set(v):
    if v not in dict(BG_MODES):
        raise SetError("one of %s" % ", ".join(dict(BG_MODES)))
    if v == "slideshow" and not DESKTOP.get("wallpaper", "slideshow", "folder"):
        DESKTOP.set(("wallpaper", "mode"), v)
        return "Choose the folder of pictures below."
    DESKTOP.set(("wallpaper", "mode"), v)


def _slide_folder_set(v):
    import os
    path = os.path.expanduser(str(v).strip())
    if path and not os.path.isdir(path):
        raise SetError("no such folder: %s" % path)
    DESKTOP.set(("wallpaper", "slideshow", "folder"), path)


def _slide_browse():
    """The shell's own Select Folder dialog through the FileChooser portal (the library's filedialog; Qt's
    dialog only when there is no portal), never Qt's bare QFileDialog (unreadable in the dark look)."""
    from PyQt6.QtWidgets import QApplication
    from nfua_common.qt import filedialog
    import os
    start = DESKTOP.get("wallpaper", "slideshow", "folder") or os.path.expanduser("~/Pictures")
    path = filedialog.folder(QApplication.activeWindow(), "Choose a folder for the slideshow", folder=start)
    if not path:
        return None
    _slide_folder_set(path)
    return ("page", "background")


def background():
    def picture():
        p = DESKTOP.get("wallpaper", "image")
        return store.tilde(p) if p else "(none: plain colour)"

    def folder():
        p = DESKTOP.get("wallpaper", "slideshow", "folder")
        return store.tilde(p) if p else ""

    def mode_is(*modes):
        def cond():
            try:
                return _bg_mode() in modes
            except store.Missing:
                return True
        return cond

    def when(modes, item):
        item.shown_if = mode_is(*modes)
        item.follows = tuple(item.follows) + ("wallpaper.mode",)
        return item

    slide, pic = ("slideshow",), ("picture",)
    return [
        choice("Background", BG_MODES, _bg_mode, _bg_mode_set, key="wallpaper.mode",
               stored=DESKTOP.stored("wallpaper", "mode"), reload=D_LIVE,
               keywords="background wallpaper picture solid colour color slideshow"),
        when(pic, value("Picture", picture, stored=DESKTOP.shown + " → wallpaper.image",
                        keywords="wallpaper background image")),
        when(pic, choice("Choose a fit", [("fill", "Fill"), ("fit", "Fit"), ("stretch", "Stretch"), ("tile", "Tile"),
                                          ("center", "Centre"), ("span", "Span")],
                         DESKTOP.getter("wallpaper", "style"), DESKTOP.setter("wallpaper", "style"),
                         stored=DESKTOP.shown + " → wallpaper.style", reload=D_LIVE, keywords="wallpaper fit style")),
        when(("color",), value("Background colour", DESKTOP.getter("wallpaper", "color"),
                               stored=DESKTOP.shown + " → wallpaper.color", keywords="colour color")),
        button("Picture and colour", "Open Personalise", launcher("nfua-desktop", "--personalize"),
               desc="Choose the picture or the colour in the desktop's own Personalise window.",
               keywords="wallpaper choose browse picture colour"),
        when(slide, text("Choose albums for your slideshow", folder, _slide_folder_set, key="wallpaper.slideshow.folder",
                         norm=lambda v: store.tilde(__import__("os").path.expanduser(v.strip())),
                         stored=DESKTOP.stored("wallpaper", "slideshow", "folder"), reload=D_LIVE,
                         keywords="slideshow folder album pictures wallpaper")),
        when(slide, button("Folder of pictures", "Browse", _slide_browse, key="wallpaper.slideshow.browse",
                           keywords="slideshow folder browse")),
        when(slide, choice("Change picture every", INTERVALS,
                           lambda: int(DESKTOP.get("wallpaper", "slideshow", "interval_min")),
                           DESKTOP.setter("wallpaper", "slideshow", "interval_min", cast=int),
                           key="wallpaper.slideshow.interval_min",
                           stored=DESKTOP.stored("wallpaper", "slideshow", "interval_min"), reload=D_LIVE,
                           keywords="slideshow interval minutes hour day")),
        when(slide, DESKTOP.toggle("Shuffle", "wallpaper", "slideshow", "shuffle", reload=D_LIVE,
                                   keywords="slideshow shuffle random order")),
        when(pic, value("Recent pictures", lambda: [store.tilde(p) for p in DESKTOP.get("wallpaper_history")] or ["(none)"],
                        stored=DESKTOP.shown + " → wallpaper_history")),
        choice("Ambient wallpaper hue shift", HUE_SHIFT_CHOICES, _hue_shift_get, _hue_shift_set,
               key="wallpaper_hue_shift", stored=DESKTOP_CLI.stored("wallpaper_hue_shift"), reload=DESKTOP_CLI.live,
               desc="Subtle zero-compositor colour cycle; auto-pauses in games & fullscreen",
               keywords="ambient wallpaper hue shift colour color cycle off slow medium fast"),
        header("Related settings"),
        link("Colours: Light or Dark mode", lambda: ("page", "colours"), key="background.colours",
             keywords="light dark mode theme colours colors"),
        link("Window frames: title bar colours, styles and rounded corners", lambda: ("page", "window-frames"),
             key="background.frames", keywords="title bar colour style rounded corners frame"),
        link("Change icons… (NFUA Studio)", app_launcher("nfua-studio", "--page", "icons"), key="background.icons",
             desc="Every icon of the system in one place: change, reset, icon packs.",
             keywords="icons change icon pack studio nfua"),
    ]


# ------------------------------------------------------------------ Desktop icons

def desktop_icons():
    sizes = [(32, "Small icons (32)"), (48, "Medium icons (48)"), (64, "64"), (96, "Large icons (96)"),
             (128, "128"), (256, "Extra large icons (256)")]

    def sort():
        s = DESKTOP.get("sort")
        return "%s, %s" % (s[0], "descending" if s[1] else "ascending")

    def font():
        return "%s, %s pt, %s, %s lines" % (
            DESKTOP.get("label", "font"), DESKTOP.get("label", "size_pt"),
            "smooth" if DESKTOP.get("label", "smooth") else "hard pixels", DESKTOP.get("label", "lines"))

    return [
        _d("Show desktop icons", "show_icons", desc="Same switch as Alt+C and View > Show desktop icons.",
           keywords="hide icons"),
        choice("Icon size", sizes, lambda: int(DESKTOP.get("icon_size")),
               lambda v: DESKTOP.set(("icon_size",), int(v)),
               stored=DESKTOP.shown + " → icon_size", reload=D_LIVE, keywords="large small medium"),
        _d("Auto arrange icons", "auto_arrange"),
        _d("Align icons to grid", "align_to_grid"),
        header("Desktop icon settings"),
        _d("This PC", "special", "pc", key="special.pc", keywords="computer built-in icon"),
        _d("User's Files", "special", "home", key="special.home", keywords="home folder built-in icon"),
        _d("Recycle Bin", "special", "trash", key="special.trash", keywords="trash built-in icon"),
        _d("Network", "special", "network", key="special.network", keywords="built-in icon"),
        _d("Hide launchers that repeat a built-in icon", "hide_duplicates"),
        header("Behaviour"),
        _d("Single-click to open an item", "single_click"),
        _d("Show thumbnails instead of icons", "thumbnails", keywords="pictures preview"),
        _d("Show the shortcut arrow on launchers and links", "shortcut_arrow"),
        _d("Text dropped on the desktop becomes a file", "drop_text"),
        expander("Advanced", "desktop.advanced"),
    ] + [_padv("desktop.advanced", it) for it in (
        value("Sort by", sort, stored=DESKTOP.shown + " → sort", desc="Right-click the desktop > Sort by to sort."),
        value("Icon names", font, stored=DESKTOP.shown + " → label", desc="Tuned with the shell's fonts.",
              keywords="font label text"),
        value("Desktop status", _status("nfua-desktop"), key="desktop.status"),
    )]


def _padv(key, item):
    item.under = key
    return item


def _status(cmd):
    """config_error reported by `<app> --status` (both the desktop and the taskbar have it)."""
    def get():
        exe = store.tool(cmd)
        if not exe:
            raise store.Missing("%s is not installed" % cmd)
        rc, out = store.run([exe, "--status"], timeout=4)
        if rc != 0:
            return "Not running"
        try:
            import json
            err = json.loads(out).get("config_error")
        except ValueError:
            return "Running"
        return "Running. CONFIG ERROR: %s" % err if err else "Running, settings file is valid"
    return get


# ------------------------------------------------------------------ Taskbar

SYSTEM_PARTS = [("volume", "Volume"), ("layout", "Input indicator"), ("clock", "Clock"),
                ("solarclock", "Solar clock"), ("actioncenter", "Notification Center"), ("peek", "Show desktop strip")]


TB_LOCATION_KEYS = ("edge", "vertical_width")   # stage 2: shown only when every app follows the bar
TB_LOCATION_READY = False                       # the coordinator says when (taskbar-geometry-adoption.md)
TB_ADVANCED = "taskbar.advanced"                # the key of the Advanced expander


def _tray_known():
    """Every notification area icon the taskbar knows: its saved order, then what it shows and hides now."""
    s = TASKBAR.settings()
    live = TASKBAR.status().get("tray") or {}
    names = []
    for src in (s.get("tray.order"), live.get("shown"), live.get("hidden"), s.get("tray.shown")):
        for n in src if isinstance(src, list) else []:
            if isinstance(n, str) and n and n not in names:
                names.append(n)
    return names


def _tray_shown():
    """The icons kept on the bar: the setting, or (null = not chosen yet) what the taskbar shows now."""
    v = TASKBAR.get("tray.shown")
    if v is None:
        v = (TASKBAR.status().get("tray") or {}).get("shown") or []
    return [n for n in v if isinstance(n, str)]


def _tray_set(name, on):
    """One switch: the whole list written through `--set tray.shown`, in the known order."""
    shown = _tray_shown()
    want = set(shown) | {name} if on else set(shown) - {name}
    order = _tray_known()
    TASKBAR.set("tray.shown", [n for n in order if n in want] + [n for n in shown if n in want and n not in order])


def _tray_not_all():
    """The per-icon switches matter only while "Always show all icons" is off."""
    try:
        return not TASKBAR.get("tray", "show_all")
    except store.Missing:
        return True


def _tray_items():
    try:
        names = _tray_known()
    except store.Missing as e:
        return [note("The notification area icons cannot be read: %s." % e, key="tray.icons-missing")]
    if not names:
        return [note("The taskbar knows no notification area icons yet (an icon is known once its program "
                     "has shown it).", key="tray.icons-none")]
    out = []
    for n in names:
        out.append(toggle(desktop_names(n), lambda n=n: n in _tray_shown(), lambda v, n=n: _tray_set(n, bool(v)),
                          key="tray.icon." + n, stored=TASKBAR.stored("tray.shown"), reload=T_LIVE,
                          keywords="notification area tray icon show hide overflow %s" % n.lower(),
                          compact=True, follows=("tray.show_all",), shown_if=_tray_not_all,
                          desc="On: on the taskbar. Off: behind the ^ arrow." if n == names[0] else ""))
    return out


def _tb_current(key):
    import taskbarspec
    try:
        return taskbarspec.canon(key, TASKBAR.get(key))
    except store.Missing:
        return None


def _tb_shown_if(entry):
    """The row's condition (`depends` of the taskbar's key list), read live."""
    dep = entry.get("depends")
    if not dep or not dep.get("key"):
        return None
    import taskbarspec
    return lambda: taskbarspec.matches(dep.get("is") or [], dep["key"], _tb_current(dep["key"]))


def _logo_swatches(entry):
    """A small picture per Start-logo colour preset, from the taskbar's own colour table when it can be read."""
    try:
        import importlib.util
        path = store.project("nfua-taskbar", "startlogo.py")
        spec = importlib.util.spec_from_file_location("_nfua_startlogo_read", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return {name: [mod.COLOURS.get(c) for c in squares] for name, squares in mod.PRESETS.items()}
    except Exception:
        import taskbarspec
        return dict(taskbarspec.LOGO_SWATCHES)


def _tb_row(e, **kw):
    """One tidy row from a key-list entry: dropdown for a fixed choice, switch, number with its unit and an
    Automatic box, text / colour / JSON box. The storage line goes into the label's tooltip."""
    import json
    import taskbarspec
    key = e["key"]
    keys = key.split(".")
    kw.setdefault("desc", e.get("help") or "")
    kw.setdefault("keywords", "%s %s" % (e.get("label", ""), key.replace(".", " ").replace("_", " ")))
    kw.setdefault("compact", True)
    kw.setdefault("tip", "Default: %s" % json.dumps(e.get("default"), ensure_ascii=False)
                  if "default" in e else "")
    cond = _tb_shown_if(e)
    if cond is not None:
        kw.setdefault("shown_if", cond)
        kw.setdefault("follows", (e["depends"]["key"],))
    label = e.get("label") or key
    t = e.get("type")
    if t == "toggle":
        return _t(label, *keys, **kw)
    if t == "choice":
        opts = list(zip(e.get("values") or [], e.get("labels") or []))
        if key == "start.logo_colours":
            kw.setdefault("swatches", _logo_swatches(e))

        def get(k=key, vals=[v for v, _ in opts]):
            v = TASKBAR.get(*k.split("."))
            if v not in vals:                       # an old name of a renamed value
                for old, new in taskbarspec.VALUE_ALIASES.get(k, {}).items():
                    if v == old and new in vals:
                        return new
                    if v == new and old in vals:
                        return old
            return v
        return choice(label, opts, get, lambda v, k=keys: TASKBAR.set(k, v), key=key, stored=TASKBAR.stored(*keys),
                      reload=T_LIVE, **kw)
    if t == "number":
        unit = e.get("unit") or ""
        auto = e.get("auto")
        kw.setdefault("suffix", unit)
        if auto:
            kw.setdefault("auto", auto)
        lo, hi = int(e.get("min", 0)), int(e.get("max", 100000))

        def setn(v, k=keys, auto=auto):
            TASKBAR.set(k, v if (auto and v == auto) else int(v))
        if unit == "%" and hi - lo <= 200 and not auto:
            kw.setdefault("slider", True)
        return number(label, lambda k=keys: TASKBAR.get(*k), setn, minmax=(lo, hi, 1), key=key,
                      stored=TASKBAR.stored(*keys), reload=T_LIVE, **kw)
    if t in ("text", "colour", "float"):
        nullable = e.get("nullable") or t == "float"

        def gett(k=keys):
            v = TASKBAR.get(*k)
            return "" if v is None else str(v)

        def sett(v, k=keys, t=t, nullable=nullable):
            v = v.strip()
            if v == "" and nullable:
                return TASKBAR.set(k, None)
            if t == "float":
                try:
                    v = float(v)
                except ValueError:
                    raise SetError("Type a number, or leave it empty.")
            TASKBAR.set(k, v)
        kw.setdefault("placeholder", "Automatic" if nullable else ("#rrggbb" if t == "colour" else ""))
        return text(label, gett, sett, key=key, stored=TASKBAR.stored(*keys), reload=T_LIVE,
                    norm=lambda v, t=t: (str(float(v)) if t == "float" and v.strip() else v.strip()), **kw)
    # json
    def getj(k=keys):
        return json.dumps(TASKBAR.get(*k), ensure_ascii=False)

    def setj(v, k=keys):
        try:
            TASKBAR.set(k, json.loads(v))
        except ValueError as err:
            raise SetError("Not valid JSON: %s" % err)
    return text(label, getj, setj, key=key, stored=TASKBAR.stored(*keys), reload=T_LIVE,
                norm=lambda v: json.dumps(json.loads(v), ensure_ascii=False), **kw)


TB_ORDER = (               # the rows' order inside their sections (keys not named here follow in the taskbar's order)
    "style", "alignment", "size", "edge", "locked", "autohide", "accent", "tasks.combine", "tasks.badges",
    "peek.use_peek", "search.mode", "taskview.shown", "system_icons.clock", "system_icons.volume",
    "system_icons.network", "system_icons.power", "system_icons.layout", "system_icons.location",
    "system_icons.actioncenter", "system_icons.microphone", "tray.show_all", "tray.new_icons", "tray.xembed",
    "tray.hide_passive", "start.logo_effects", "start.logo_privacy", "start.logo_colours", "start.logo_pattern", "start.hover_effect", "start.glow_colour",
    "start.glow_strength", "start.glow_pulse", "start.logo_clock", "start.logo_camera", "start.logo_camera_colour",
    "tasks.group_click", "tasks.hover_list", "tasks.previews", "tasks.middle_click", "tasks.super_number_keys",
    "tasks.running_style", "tasks.progress", "tasks.progress_look", "tasks.drop_files", "tasks.this_workspace_only",
    "clock.seconds", "clock.time", "clock.date", "clock.week_start", "volume.media_keys", "volume.osd", "volume.step",
    "volume.max", "volume.device_entries", "layout.click", "drives.enabled", "drives.autoplay")

TB_SECTIONS = (            # (section title, groups) of the normal view, in order
    ("Taskbar", ("taskbar",)), ("Taskbar items", ("items",)), ("Notification area", ("tray",)),
    ("Start button", ("start",)), ("App buttons", ("apps",)), ("Clock and calendar", ("clock",)),
    ("Volume", ("volume",)), ("Input indicator", ("input",)), ("AutoPlay and drives", ("drives",)))
TB_ADV_SECTIONS = (("Taskbar", ("taskbar", "layout")), ("Taskbar items", ("items",)),
                   ("Notification area", ("tray",)), ("Start button", ("start",)), ("App buttons", ("apps",)),
                   ("Clock and calendar", ("clock",)), ("Volume", ("volume",)), ("Input indicator", ("input",)),
                   ("AutoPlay and drives", ("drives",)), ("Colours", ("colours",)))


def taskbar():
    """The Taskbar page (2026-11-20 rework): a few sections, the common settings first, the rest under one
    Advanced expander. Built from the taskbar's key list (`--keys --json`; the old `--keys` table with Settings'
    own labels until then, taskbarspec.py). Read with --status, written with --set; tidy rows (where a setting is
    stored: the label's tooltip)."""
    import taskbarspec
    try:
        spec, _source = taskbarspec.load()
    except store.Missing as e:
        return [note("The taskbar's settings cannot be read: %s." % e),
                value("Taskbar status", _status("nfua-taskbar"), key="taskbar.status")]
    entries = [e for e in spec if not e.get("hidden")
               and (TB_LOCATION_READY or e["key"] not in TB_LOCATION_KEYS)]
    known = {g for _t_, gs in TB_ADV_SECTIONS for g in gs}
    for e in entries:                               # a group the page does not know yet: under Taskbar
        if e.get("group") not in known:
            e["group"] = "layout" if e.get("advanced") else "taskbar"

    first = {k: i for i, k in enumerate(TB_ORDER)}
    entries = [e for _i, e in sorted(enumerate(entries), key=lambda ie: (first.get(ie[1]["key"], len(first)), ie[0]))]

    def rows(groups, advanced):
        return [e for e in entries if e.get("group") in groups and bool(e.get("advanced")) == advanced]

    items = []
    for title, groups in TB_SECTIONS:
        mine = rows(groups, False)
        extra = []
        if title == "Notification area":
            extra = [header("Notification area", "Icons next to the clock; each icon that is off waits behind the "
                                                 "^ arrow.")]
            show_all = [e for e in mine if e["key"] == "tray.show_all"]
            extra += [_tb_row(e) for e in show_all]
            extra += _tray_items()
            extra += [_tb_row(e) for e in mine if e["key"] != "tray.show_all"]
            extra.append(link("Arrange the notification area icons", launcher("nfua-tray"), key="tray.classic",
                              keywords="tray icons overflow notification area order"))
            items += extra
            continue
        if not mine and title != "App buttons":
            continue
        items.append(header(title))
        if title == "Taskbar items":
            sys_rows = [e for e in mine if e["key"].startswith("system_icons.")]
            items += [_tb_row(e) for e in mine if not e["key"].startswith("system_icons.")]
            if sys_rows:
                items.append(header("System icons"))
                items += [_tb_row(e, keywords="system icons %s on off" % e["label"].lower()) for e in sys_rows]
            continue
        if title == "App buttons":
            pinned = TASKBAR.list_spec(
                "tasks.pinned", free=True, label=desktop_names, make=lambda s: launcher_id(s, suffix=False),
                add_hint="Add a launcher by its name, e.g. firefox", empty="Nothing is pinned.")
            pinned.compact = True
            items.append(list_item("Pinned apps", pinned, "taskbar.pinned", keywords="pin pinned apps taskbar order unpin",
                                   desc="In their order on the taskbar. Pinning is also in an app button's right-click "
                                        "menu."))
        items += [_tb_row(e) for e in mine]
        if title == "Start button":
            items.append(link("Customize the Start button…", app_launcher("nfua-presets", "--configure", "start"),
                              key="taskbar.start-configure",
                              keywords="start button logo effects patterns glow customize presets wheel"))
    adv = [x for x in TB_ADV_SECTIONS if rows(x[1], True)]
    if adv:
        items.append(expander("Advanced", TB_ADVANCED, "Sizes, spacing, timings, colours and the rest."))
        for title, groups in adv:
            items.append(_under(header(title)))
            items += [_under(_tb_row(e)) for e in rows(groups, True)]
        status = value("Taskbar status", _status("nfua-taskbar"), key="taskbar.status", compact=True,
                       tip="Colours and fonts of the bar can also be set in the taskbar's style.css (watched live).")
        items.append(_under(status))
    return items


def _under(item):
    item.under = TB_ADVANCED
    return item


# ------------------------------------------------------------------ Start

THEMES = [("follow", "Follow the shell"), ("light", "Light"), ("dark", "Dark"), ("black", "Black")]
# the Start menu's power_button key (its own words for the actions; the arrow next to the button lists the other four)
POWER_BUTTON = [("shutdown", "Shut down"), ("restart", "Restart"), ("sleep", "Sleep"), ("lock", "Lock"),
                ("logoff", "Log off")]
START_SIZE_PRESETS = (
    ("compact", "Compact"),
    ("normal", "Normal"),
    ("large", "Large"),
)
START_LAYOUTS = (
    ("classic", "Classic 2-column"),
    ("modern", "Modern grid"),
)
START_LAYOUT_SUMMARY = {
    "classic": "Classic two-column layout: pinned & most-used programs on the left, folders & power on the right.",
    "modern": "Modern pinned app grid with folders and an optional Recent row.",
}
START_PRESET_DIMS = {
    "compact": (407, 443, 28, 22, 12),
    "normal": (407, 490, 32, 24, 13),
    "large": (470, 560, 38, 30, 15),
}
START_SIZE_KEYS = ("start.width", "start.right_width", "start.height", "start.row_height",
                   "start.icon_size", "start.font_px", "start.home_max")
FOLLOW = "Follow the shell"


def _start_size_preset_get():
    """Current nfua-startmenu size_preset ('compact'|'normal'|'large'), defaulting to 'normal'."""
    valid = {k for k, _ in START_SIZE_PRESETS}
    try:
        v = STARTMENU.get("size_preset")
        if v in valid:
            return v
    except store.Missing:
        pass
    try:
        argv = STARTMENU.cmd()
        rc, out, _err = store.run_split(argv + ["--get", "size_preset"], timeout=5)
        if rc == 0:
            val = out.strip().strip('"').strip("'").lower()
            if val in valid:
                return val
    except store.Missing:
        pass
    return "normal"


def _start_size_preset_set(val):
    """Apply a Start menu size preset via `nfua-startmenu --set size_preset=<val>`."""
    valid = {k for k, _ in START_SIZE_PRESETS}
    if val not in valid:
        raise SetError("size preset must be one of %s" % ", ".join(k for k, _ in START_SIZE_PRESETS))
    try:
        argv = STARTMENU.cmd()
    except store.Missing as e:
        raise SetError(str(e))
    old = _start_size_preset_get()
    rc, out, err = store.run_split(argv + ["--set", "size_preset=%s" % val], timeout=60)
    STARTMENU._at = 0.0
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise SetError(line[-1] if line else "%s refused the change (exit code %s)" % (STARTMENU.shown, rc))
    store.log_change("%s size_preset" % STARTMENU.shown, old, val, "--set")


def _start_size_summary(preset):
    """Human-readable readout of current Start menu dimensions."""
    try:
        st = STARTMENU.settings()
    except store.Missing:
        st = {}
    fallback = START_PRESET_DIMS.get(preset, START_PRESET_DIMS["normal"])
    w = st.get("width", fallback[0])
    h = st.get("height", fallback[1])
    rh = st.get("row_height", fallback[2])
    ic = st.get("icon_size", fallback[3])
    fp = st.get("font_px", fallback[4])
    return "%s × %s px  ·  rows %s px  ·  icons %s px  ·  text %s px" % (w, h, rh, ic, fp)


def _start_size_preset_widget(win):
    """3 1-click Start menu size preset buttons (Compact / Normal / Large) bound to size_preset."""
    import contextlib
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
    import controls
    import look

    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 8, 0, 10)
    lay.setSpacing(6)

    title = QLabel("Start menu size")
    title.setWordWrap(True)
    lay.addWidget(title)

    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    btn_style = (
        "QPushButton#startSizePreset { background:%(s_control)s; border:2px solid %(s_control)s; "
        "color:%(s_text)s; padding:4px 16px; min-height:22px; }"
        "QPushButton#startSizePreset:hover { border-color:%(s_button_hover)s; }"
        "QPushButton#startSizePreset:checked { background:%(s_sel)s; border-color:%(s_sel)s; "
        "color:%(s_sel_text)s; }"
        "QPushButton#startSizePreset:disabled { color:%(s_disabled)s; }"
    )
    box.buttons = {}
    box.current = "normal"

    summary = QLabel("")
    summary.setObjectName("dim")
    summary.setWordWrap(True)
    box.summary = summary

    msg = QLabel("")
    msg.setObjectName("err")
    msg.setWordWrap(True)
    msg.hide()
    box.msg = msg

    def _refresh():
        cur = _start_size_preset_get()
        box.current = cur
        for key, b in box.buttons.items():
            b.blockSignals(True)
            b.setChecked(key == cur)
            b.blockSignals(False)
        summary.setText(_start_size_summary(cur))

    def _sync_page_controls():
        if win is None or not controls.alive(win):
            return
        for k in START_SIZE_KEYS:
            iw = win.widget_for(k)
            if iw is not None and controls.alive(iw):
                iw.reshow()

    def _pick(val):
        ctx = win.writing() if (win is not None and hasattr(win, "writing")) else contextlib.nullcontext()
        with ctx:
            try:
                _start_size_preset_set(val)
                msg.hide()
            except SetError as e:
                msg.setText(str(e))
                msg.show()
            _refresh()
            _sync_page_controls()

    for key, label in START_SIZE_PRESETS:
        b = QPushButton(label)
        b.setObjectName("startSizePreset")
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        look.styled(b, btn_style)
        b.clicked.connect(lambda _checked=False, k=key: _pick(k))
        row.addWidget(b)
        box.buttons[key] = b
    row.addStretch(1)
    lay.addLayout(row)
    lay.addWidget(summary)
    lay.addWidget(msg)
    box.refresh = _refresh
    _refresh()
    return box


def _start_layout_get():
    """Current nfua-startmenu layout ('classic'|'modern'), defaulting to 'classic'."""
    valid = {k for k, _ in START_LAYOUTS}
    try:
        argv = STARTMENU.cmd()
        rc, out, _err = store.run_split(argv + ["--get", "layout"], timeout=5)
        if rc == 0:
            val = out.strip().strip('"').strip("'").lower()
            if val in valid:
                return val
    except store.Missing:
        pass
    try:
        v = STARTMENU.get("layout")
        if v in valid:
            return v
    except store.Missing:
        pass
    return "classic"


def _start_layout_set(val):
    """Apply a Start menu layout via `nfua-startmenu --set layout=<classic|modern>`."""
    valid = {k for k, _ in START_LAYOUTS}
    if val not in valid:
        raise SetError("layout must be one of %s" % ", ".join(k for k, _ in START_LAYOUTS))
    try:
        argv = STARTMENU.cmd()
    except store.Missing as e:
        raise SetError(str(e))
    old = _start_layout_get()
    rc, out, err = store.run_split(argv + ["--set", "layout=%s" % val], timeout=60)
    STARTMENU._at = 0.0
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise SetError(line[-1] if line else "%s refused the change (exit code %s)" % (STARTMENU.shown, rc))
    store.log_change("%s layout" % STARTMENU.shown, old, val, "--set")


def _modern_show_recent_get():
    """Current nfua-startmenu modern_show_recent (bool), defaulting to True."""
    argv = STARTMENU.cmd()
    rc, out, _err = store.run_split(argv + ["--get", "modern_show_recent"], timeout=5)
    if rc == 0:
        t = out.strip().strip('"').strip("'").lower()
        if t in ("true", "1", "on", "yes"):
            return True
        if t in ("false", "0", "off", "no"):
            return False
    try:
        return bool(STARTMENU.get("modern_show_recent"))
    except store.Missing:
        return True


def _modern_show_recent_set(val):
    """Apply nfua-startmenu modern_show_recent via `nfua-startmenu --set modern_show_recent=<true|false>`."""
    want = bool(val)
    try:
        argv = STARTMENU.cmd()
    except store.Missing as e:
        raise SetError(str(e))
    try:
        old = "true" if _modern_show_recent_get() else "false"
    except store.Missing:
        old = "?"
    text_val = "true" if want else "false"
    rc, out, err = store.run_split(argv + ["--set", "modern_show_recent=%s" % text_val], timeout=60)
    STARTMENU._at = 0.0
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise SetError(line[-1] if line else "%s refused the change (exit code %s)" % (STARTMENU.shown, rc))
    store.log_change("%s modern_show_recent" % STARTMENU.shown, old, text_val, "--set")


def _start_layout_widget(win):
    """1-click Start menu layout selector (Classic 2-column / Modern grid) bound to layout."""
    import contextlib
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
    import controls
    import look

    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(0, 8, 0, 10)
    lay.setSpacing(6)

    title = QLabel("Start menu layout")
    title.setWordWrap(True)
    lay.addWidget(title)

    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    btn_style = (
        "QPushButton#startLayoutPreset { background:%(s_control)s; border:2px solid %(s_control)s; "
        "color:%(s_text)s; padding:4px 16px; min-height:22px; }"
        "QPushButton#startLayoutPreset:hover { border-color:%(s_button_hover)s; }"
        "QPushButton#startLayoutPreset:checked { background:%(s_sel)s; border-color:%(s_sel)s; "
        "color:%(s_sel_text)s; }"
        "QPushButton#startLayoutPreset:disabled { color:%(s_disabled)s; }"
    )
    box.buttons = {}
    box.current = "classic"

    summary = QLabel("")
    summary.setObjectName("dim")
    summary.setWordWrap(True)
    box.summary = summary

    msg = QLabel("")
    msg.setObjectName("err")
    msg.setWordWrap(True)
    msg.hide()
    box.msg = msg

    def _refresh():
        cur = _start_layout_get()
        box.current = cur
        for key, b in box.buttons.items():
            b.blockSignals(True)
            b.setChecked(key == cur)
            b.blockSignals(False)
        summary.setText(START_LAYOUT_SUMMARY.get(cur, ""))

    def _pick(val):
        ctx = win.writing() if (win is not None and hasattr(win, "writing")) else contextlib.nullcontext()
        with ctx:
            try:
                _start_layout_set(val)
                msg.hide()
            except SetError as e:
                msg.setText(str(e))
                msg.show()
            _refresh()
            if win is not None and controls.alive(win):
                iw = win.widget_for("start.modern_show_recent")
                if iw is not None and controls.alive(iw):
                    iw.reshow()

    for key, label in START_LAYOUTS:
        b = QPushButton(label)
        b.setObjectName("startLayoutPreset")
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        look.styled(b, btn_style)
        b.clicked.connect(lambda _checked=False, k=key: _pick(k))
        row.addWidget(b)
        box.buttons[key] = b
    row.addStretch(1)
    lay.addLayout(row)
    lay.addWidget(summary)
    lay.addWidget(msg)
    box.refresh = _refresh
    _refresh()
    return box


def start():
    S = STARTMENU

    def unhide():
        S.set("hidden", [])
        return "The most-used list shows every program again."

    return [
        header("Look", "The menu blinks once to show a change here."),
        custom("Start menu layout", _start_layout_widget, key="start.layout",
               keywords="start menu layout classic 2-column modern grid full-grid"),
        toggle("Show Recent row in Modern grid", _modern_show_recent_get, _modern_show_recent_set,
               key="start.modern_show_recent", stored=S.stored("modern_show_recent"), reload=S.live,
               desc="Applies in Modern grid layout. Turn off for full-grid mode (Pinned apps fill 100% of the card).",
               keywords="start menu layout modern grid recent row full-grid full grid pinned"),
        custom("Start menu size", _start_size_preset_widget, key="start.size_preset",
               keywords="start menu size preset compact normal large width height icon row font"),
        S.choice("Left pane colour", THEMES, "left_theme", keywords="theme dark light black follow"),
        S.choice("All Programs category icons", [("multi", "Multi-colour"), ("nfua", "One-colour NFUA set")],
                 "category_icons", keywords="all programs category icons multi nfua colour"),
        S.number("Programs shown on the first page", (1, 11, 1), "home_max", keywords="pinned most used"),
        header("Power button", "The button at the bottom of the menu's right column. Its arrow lists the other actions."),
        S.choice("Power button", POWER_BUTTON, "power_button",
                 desc="What the main button does. Shut down, Restart and Log off ask first.",
                 keywords="power button shut down shutdown restart sleep lock log off logoff sign out"),
        header("Programs"),
        list_item("Pinned programs", S.list_spec(
            "pinned", free=True, label=desktop_names, make=launcher_id, add_hint="Add a launcher by its name, e.g. firefox",
            empty="Nothing is pinned."), "start.pinned", keywords="pin pinned start menu order unpin",
            desc="At the top of the first page, in this order. Pinning is also in a program's right-click menu."),
        list_item("Hidden from the most-used list", S.list_spec(
            "hidden", free=True, order=False, label=desktop_names, make=launcher_id, defaults=[],
            add_hint="Hide a launcher by its name", empty="No program is hidden."), "start.hidden",
            keywords="hidden most used remove from this list"),
        button("Show every program in the most-used list again", "Un-hide all", unhide, key="start.unhide",
               stored=S.stored("hidden") + " []"),
        list_item("All Programs order", S.list_spec(
            "all_order", label=lambda v: desktop_names(v[4:]) if str(v).startswith("app:") else str(v).split(":", 1)[-1].strip("/"),
            defaults=[], empty="The default order (folders first, then programs, by name)."), "start.all_order",
            keywords="all programs folder order sort",
            desc="Your own order of the folders and programs of All Programs (made by dragging in the menu). "
                 "Restore defaults goes back to the order by name."),
        expander("Advanced", "start.advanced"),
        _padv("start.advanced", S.number("Menu width", (360, 1000, 1), "width", suffix="px")),
        _padv("start.advanced", S.number("Right column width", (120, 320, 1), "right_width", suffix="px")),
        _padv("start.advanced", S.number("Menu height", (380, 1400, 1), "height", suffix="px")),
        _padv("start.advanced", S.number("Program row height", (20, 64, 1), "row_height", suffix="px")),
        _padv("start.advanced", S.number("Program icon size", (16, 48, 1), "icon_size", suffix="px")),
        _padv("start.advanced", S.number("Text size", (9, 24, 1), "font_px", suffix="px")),
        _padv("start.advanced", S.number("Hover delay for All Programs, Back and submenus", (0, 1000, 10), "hover_ms",
                                         suffix="ms")),
        _padv("start.advanced", value("Start menu", S.state(), key="start.status")),
    ]


# ------------------------------------------------------------------ Colours (app modes)

def colours():
    T = TASKMGR
    def mode_widget(win):
        import colourspage
        return colourspage.ColourModeWidget(win)

    return [
        custom("Choose your colour", mode_widget, key="colour-mode",
               keywords="choose your color colour light dark custom theme mode default windows mode default app "
                        "mode dark mode light mode night"),
        custom("Choose your accent colour", lambda win: __import__("accentpage").AccentWidget(win), key="colours.accent",
               keywords="accent colour color highlight blue custom reset default lines icons"),
        header("Apps with a switch of their own",
               "Each follows the choice above unless a look is pinned for it here (or in its own menu)."),
        T.choice("Task Manager", [("follow", FOLLOW), ("dark", "Dark"), ("white", "White")], "themeMode",
                 keywords="dark white light mode theme follow"),
        NOTEPAD.choice("Notepad", [("follow", FOLLOW), ("dark", "Dark"), ("light", "Light")], "theme",
                       keywords="dark white light mode theme follow"),
        STARTMENU.choice("Start menu left pane", THEMES, "left_theme", key="colours.start",
                         desc="Follow the shell keeps the white pane in both modes."),
        note("Always dark: the Alt+Tab switcher, Snip's selection overlay and the Photo Viewer's full-screen "
             "backdrop. Title bar colours are under Window frames."),
        header("Settings app"),
        choice("Settings' icons", list(__import__("iconlook").STYLES), lambda: __import__("iconlook").style(),
               lambda v: __import__("iconlook").set_style(v), key="settings.icon_style",
               stored="Settings' config.json → icon_style (--set icon_style=line|sharp)",
               reload="at once", desc="Line: rounded lines. Sharp: square corners. Both are drawn in the accent colour.",
               keywords="icon style line sharp look settings icons"),
        choice("Settings' Home page", list(__import__("iconlook").LAYOUTS), lambda: __import__("iconlook").home_layout(),
               lambda v: __import__("iconlook").set_home_layout(v), key="settings.home_layout",
               stored="Settings' config.json → home_layout (--set home_layout=side|stacked)", reload="at once",
               desc="Beside: a row per category with its icon on the left. Above: big icons with the name under them.",
               keywords="home page layout tiles icons stacked side big icons"),
        toggle("Show technical details", lambda: __import__("tidy").details(),
               lambda v: __import__("tidy").set_details(bool(v)), key="settings.show_details",
               stored="Settings' config.json → show_details (--set show_details=true|false)", reload="at once",
               desc="Under every setting: the file or command it is stored in and how the app picks a change up.",
               keywords="technical details stored in applied by file path developer advanced"),
        expander("Advanced", "colours.advanced"),
        _padv("colours.advanced", header("Task Manager text")),
        _padv("colours.advanced", T.text("Font", "font", desc="An installed font family; Task Manager refuses a name it "
                                                                 "cannot find.")),
        _padv("colours.advanced", T.choice("Text size", [(9, "9 pt"), (10.5, "10.5 pt"), (12, "12 pt")], "textSize")),
    ]


# ------------------------------------------------------------------ Window frames

_STAGED = {}        # frames.* edits waiting for the 200 ms debounce timer (or flushed with immediate controls)
_FRAME_TIMER = None
_FRAME_WIN = None
FRAMES_DEBOUNCE_MS = 200


def _fget(key):
    def get_():
        if key in _STAGED:
            return _STAGED[key]
        if "button_side" in _STAGED:
            side = _STAGED["button_side"]
            if key == "button_layout":
                return "O|HMC" if side == "right" else "CHM|"
            if key == "title_alignment":
                return "left" if side == "right" else "center"
        return FRAMES.get(key)
    return get_


def _frames_set_many(pairs):
    """Apply all (key, value) pairs in one single-call `nfua-frames --set ...` invocation."""
    if not pairs:
        return
    try:
        argv = FRAMES.cmd()
    except store.Missing as e:
        raise SetError(str(e))
    cmd = list(argv) + ["--set"]
    for k, v in pairs:
        cmd.extend([k, as_text(v)])
    rc, out, err = store.run_split(cmd, timeout=60)
    FRAMES._at = 0.0
    if rc != 0:
        line = (err or out).strip().splitlines()
        raise SetError(line[-1] if line else "%s refused the change (exit code %s)" % (FRAMES.shown, rc))
    for k, v in pairs:
        store.log_change("%s %s" % (FRAMES.shown, k), "?", as_text(v), "--set")


def frames_flush(from_timer=False):
    """Send staged Window frames changes in one `nfua-frames --set ...` call."""
    global _FRAME_TIMER
    if _FRAME_TIMER is not None:
        _FRAME_TIMER.stop()
    if not _STAGED:
        return "Nothing to apply."
    pairs = list(_STAGED.items())
    _STAGED.clear()
    side = dict(pairs).get("button_side")
    try:
        _frames_set_many(pairs)
    except SetError as e:
        FRAMES._at = 0.0
        if not from_timer:
            raise
        win = _FRAME_WIN
        import controls
        if controls.alive(win) and getattr(win, "current", None) and win.current.id == "window-frames":
            for k, _v in pairs:
                iw = win.widget_for("frames." + k) or (win.widget_for("frames.corners") if k == "corner_radius" else None)
                if iw is not None and controls.alive(iw):
                    iw.reshow()
                    iw.say(str(e))
        return None
    if side in ("right", "left"):
        _sync_button_layers(side)
    return "Applied: %s. Open windows show the new frame at once." % ", ".join(k for k, _v in pairs)


frames_apply = frames_flush


def _schedule_frames_flush():
    global _FRAME_TIMER
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance()
    if app is None:
        frames_flush()
        return
    if _FRAME_TIMER is None:
        _FRAME_TIMER = QTimer(app)
        _FRAME_TIMER.setSingleShot(True)
        _FRAME_TIMER.timeout.connect(lambda: frames_flush(from_timer=True))
    _FRAME_TIMER.start(FRAMES_DEBOUNCE_MS)


def _fset(key, cast=None, immediate=False):
    def set_(v):
        v = cast(v) if cast else v
        if key == "button_layout" and v not in ("O|HMC", "CHM|"):
            _STAGED.pop("button_side", None)
        if not immediate and v == FRAMES.get(key) and key not in _STAGED:
            return None
        _STAGED[key] = v
        if immediate:
            frames_flush()
        else:
            _schedule_frames_flush()
        return None
    return set_


def _sync_button_layers(side):
    """M-10: mirror Right / Left window button side across xfwm4, xsettings (/Gtk/DecorationLayout), and gsettings."""
    if side not in ("right", "left"):
        return
    import netedit
    xf_exe = store.tool("xfconf-query")
    gs_exe = store.tool("gsettings")
    if netedit.session_gate("window button layout", sandbox=netedit.sandboxed(*(x for x in (xf_exe, gs_exe) if x))):
        return
    xf_lay = "O|HMC" if side == "right" else "CHM|"
    gtk_lay = "menu:minimize,maximize,close" if side == "right" else "close,maximize,minimize:menu"
    g_lay = "appmenu:minimize,maximize,close" if side == "right" else "close,maximize,minimize:appmenu"
    if xf_exe:
        store.run_split([xf_exe, "-c", "xfwm4", "-p", "/general/button_layout", "-n", "-t", "string", "-s", xf_lay],
                        timeout=5)
        store.run_split([xf_exe, "-c", "xsettings", "-p", "/Gtk/DecorationLayout", "-n", "-t", "string", "-s", gtk_lay],
                        timeout=5)
    if gs_exe:
        store.run_split([gs_exe, "set", "org.gnome.desktop.wm.preferences", "button-layout", g_lay], timeout=5)


STYLE_KEYS = ("button_style", "corner_radius", "accent_border", "accent_color")
CORNERS = [(0, "Off"), (4, "Small"), (8, "Medium"), (12, "Large")]      # logical px (user, 2026-11-20)
FRAMES_ADVANCED = "frames.advanced"


def _corner_options():
    """Off / Small / Medium / Large, and "Custom (N px)" for any other value in force or waiting."""
    try:
        cur = int(_fget("corner_radius")())
    except (store.Missing, TypeError, ValueError):
        return list(CORNERS)
    return list(CORNERS) + ([] if cur in dict(CORNERS) else [(cur, "Custom (%d px)" % cur)])


def frames():
    """Personalisation > Window frames: live on-the-fly controls with debounced nfua-frames rebuilds and
    immediate Window buttons / Title text application."""
    def x(prop, default="(not set)"):
        return lambda: store.xfconf_get("xfwm4", prop, default)

    def kw(key, **more):
        return dict(key="frames." + key, stored=FRAMES.stored(key), reload="applied by nfua-frames at once", **more)

    def colour(label, key):
        return text(label, _fget(key), _fset(key, lambda v: v.strip().lower()), norm=lambda v: v.strip().lower(),
                    placeholder="#rrggbb", **kw(key, keywords="colour color"))

    def adv(item):
        item.under = FRAMES_ADVANCED
        return item

    try:
        have = set(FRAMES.settings())
    except store.Missing:
        have = set(STYLE_KEYS)                         # unreadable: the items say why themselves
    styled = all(k in have for k in STYLE_KEYS)
    look_rows = [
        choice("Rounded corners", _corner_options(), _fget("corner_radius"), _fset("corner_radius", int),
               desc="Top corners only; maximized windows stay square.", follows=("frames.corner_radius",),
               **kw("corner_radius", keywords="rounded corners round border radius")),
        choice("Title bar buttons", [("current", "Filled when the pointer is on them"), ("flat", "Flat: the glyph lights up"),
                                     ("outline", "Outlined")],
               _fget("button_style"), _fset("button_style"), fit=True,
               **kw("button_style", keywords="button style flat outline")),
        toggle("Show the accent colour on the active window's border", _fget("accent_border"), _fset("accent_border", bool),
               **kw("accent_border", keywords="accent border colour color")),
        colour("Accent colour of the border", "accent_color"),
    ] if styled else [
        note("Button styles, rounded corners and the accent border come with the next window-frame generator; "
             "they show here once it is installed.", key="frames.style-missing")]
    if styled:
        look_rows[0].key = "frames.corners"
        look_rows[0].other_text = lambda v: "Custom (%s px)" % v
    BUTTON_SIDES = [("right", "Right (O|HMC, title left)"), ("left", "Left (title centred)")]

    def _bside_get():
        if "button_side" in _STAGED:
            return _STAGED["button_side"]
        lay = str(_fget("button_layout")() or "").strip()
        if lay == "O|HMC":
            return "right"
        if lay == "CHM|":
            return "left"
        return "custom"

    def _bside_opts():
        try:
            cur = _bside_get()
        except store.Missing:
            return BUTTON_SIDES
        if cur in ("right", "left"):
            return BUTTON_SIDES
        return BUTTON_SIDES + [("custom", "Custom (%s)" % (_fget("button_layout")() or "?"))]

    def _bside_set(v):
        if v not in ("right", "left"):
            return "Use Button order under Advanced for custom layouts."
        _STAGED.pop("button_layout", None)
        _STAGED.pop("title_alignment", None)
        _STAGED["button_side"] = v
        frames_flush()
        return None

    def _track_win(win):
        global _FRAME_WIN
        _FRAME_WIN = win
        return __import__("framespreview").FramePreview(win, _fget)

    return [
        header("Look", "Changes apply immediately to window frames."),
    ] + look_rows + [
        header("Title bar"),
        choice("Window buttons", _bside_opts(), _bside_get, _bside_set, key="frames.button_side",
               follows=("frames.button_layout", "frames.title_alignment"),
               stored="nfua-frames + xfwm4 /general/button_layout, xsettings /Gtk/DecorationLayout, gsettings",
               reload="applied at once (syncs window frames, GTK, and Chromium/Electron button side)",
               keywords="window buttons left right close minimize maximize title bar layout"),
        choice("Title text", [("left", "Left"), ("center", "Centre"), ("right", "Right")],
               _fget("title_alignment"), _fset("title_alignment", immediate=True),
               follows=("frames.button_side", "frames.button_layout"), **kw("title_alignment")),
        toggle("Show the app icon in the title bar", _fget("show_app_icon"), _fset("show_app_icon", bool),
               **kw("show_app_icon")),
        header("Colours"),
        colour("Title bar, active window", "title_active"),
        colour("Title bar, inactive window", "title_inactive"),
        colour("Title text and buttons, active window", "text_active"),
        colour("Title text and buttons, inactive window", "text_inactive"),
        colour("Border", "border_color"),
        colour("Close button under the pointer", "close_hover"),
        colour("Close button pressed", "close_pressed"),
        header("Preview"),
        custom("Preview", _track_win, key="frames.preview", keywords="preview title bar"),
        expander("Advanced", FRAMES_ADVANCED, "Sizes, the exact corner radius, the button order."),
        adv(number("Title bar height", _fget("title_height"), _fset("title_height", int), minmax=(40, 120, 1),
                   suffix="screen px", **kw("title_height"))),
        adv(number("Border width", _fget("border"), _fset("border", int), minmax=(1, 8, 1), suffix="screen px",
                   **kw("border"))),
    ] + ([adv(number("Corner radius", _fget("corner_radius"), _fset("corner_radius", int), minmax=(0, 12, 1),
                     suffix="px", desc="0 = square.", follows=("frames.corners",),
                     **kw("corner_radius", keywords="rounded corners radius round exact")))] if styled else []) + [
        adv(text("Button order", _fget("button_layout"), _fset("button_layout", lambda v: v.strip()),
                 desc="O = icon, H = minimise, M = maximise, C = close, | = the title. Each at most once.",
                 follows=("frames.button_side",),
                 **kw("button_layout", keywords="minimise maximise close buttons"))),
        adv(value("Frame theme", x("/general/theme"), stored="xfconf channel xfwm4 → /general/theme",
                  readonly="made and selected by the Window frames installer", keywords="title bar frame border decoration")),
        adv(value("Title font", x("/general/title_font"), stored="xfconf channel xfwm4 → /general/title_font",
                  readonly="tuned with the shell's fonts; not changed here")),
        adv(note("Not settings: button width, glyph shapes, hover tints and the offsets that keep the corner resize.")),
    ]


def lock_screen():
    """Personalisation > Lock screen, through `nfua-lockscreen --status / --set` (its HANDOVER.md);
    Preview runs `nfua-lockscreen --preview` (an ordinary window: no grab, no password). While the lock screen
    is not switched on, the page says so and shows the commands as text; it never runs them."""
    def lt(label, key, **kw):
        return LOCK.toggle(label, key, reload=L_LIVE, **kw)

    def state():
        st = LOCK.status(fresh=True)
        core = st.get("core") or {}
        lines = ["Running" if st.get("running") else "Not running",
                 "core %s %s: %s" % (core.get("name", "?"), core.get("version", ""), "ready" if core.get("ok") else
                                     "NOT ready (%s)" % core.get("problem")),
                 "locked now" if st.get("locked") else "not locked",
                 "last locked %s, unlocked %s" % (st.get("last_lock") or "never", st.get("last_unlock") or "never")]
        if st.get("last_error"):
            lines.append("last error: %s" % st["last_error"])
        return lines

    def switched_on():
        """The user install's record says installed, or this is the package's copy (NFUA OS: the session runs it;
        there is no installer to try or undo, so neither the "not switched on" note nor the commands apply)."""
        try:
            st = LOCK.status()
            return bool(st.get("installed") or st.get("packaged") is True)
        except store.Missing:
            return False

    def bg_is(*values):
        def cond():
            try:
                return LOCK.get("background") in values
            except store.Missing:
                return True
        return cond

    items = []
    if not switched_on():
        items += [note("The lock screen is not switched on yet; Settings never switches it on itself.", key="lock.off")]
        if __import__("tidy").details():
            items += [note("To try it, then switch it on, in a terminal:\n"
                           "    python3 {0} --trial\n"
                           "    python3 {0}\n"
                           "Undo: python3 {0} --undo".format(store.tilde(store.project("nfua-lockscreen", "install.py"))),
                           key="lock.off-commands")]
    adv = "lock.advanced"

    def under(it):
        it.under = adv
        return it
    items += [
        LOCK.choice("Background", [("blue", "Blue (built in)"), ("wallpaper", "Desktop wallpaper"),
                                   ("picture", "Picture"), ("slideshow", "Slideshow")], "background", reload=L_LIVE,
                    keywords="lock screen background picture slideshow spotlight"),
        LOCK.text("Choose your picture", "picture", reload=L_LIVE, desc="A file path.", shown_if=bg_is("picture"),
                  follows=("lock.background",), keywords="lock screen picture browse image"),
        LOCK.text("Slideshow folder", "slideshow_folder", reload=L_LIVE, desc="A folder of pictures.",
                  shown_if=bg_is("slideshow"), follows=("lock.background",), keywords="slideshow folder album"),
        LOCK.number("Change the picture every", (1, 1440, 1), "slideshow_minutes", reload=L_LIVE, suffix="min",
                    shown_if=bg_is("slideshow"), follows=("lock.background",)),
        lt("Show the lock screen picture on the sign-in screen", "signin_picture", keywords="sign in picture"),
        button("Preview the lock screen", "Preview", launcher("nfua-lockscreen", "--preview", older=("nfua-lockscreen",)), key="lock.preview",
               desc="A window that looks like the lock screen; it asks for no password.",
               keywords="preview test lock screen"),
        header("Clock"),
        lt("Use the 24-hour clock", "clock_24h", keywords="clock 24 hour 12 hour time format"),
        lt("Show the date", "show_date"),
        header("Sign-in screen"),
        LOCK.text("Your picture", "user_picture", reload=L_LIVE, desc="A file path (default ~/.face).",
                  keywords="account picture user picture avatar face"),
        lt("Show the network icon", "show_network"),
        lt("Show the power button", "show_power", keywords="shut down restart sleep"),
        lt("Show \"Other user\" (switch user)", "show_switch_user", keywords="switch user other user"),
        header("Screen timeout"),
        LOCK.number("Lock the PC after", (0, 720, 1), "idle_minutes", reload=L_LIVE, suffix="min idle",
                    desc="0 = never.", keywords="idle timeout lock screen saver minutes"),
        note("Lock now: Win+L."),
        expander("Advanced", adv),
        under(lt("Smooth text", "smooth_text", desc="Takes effect at the next lock.", keywords="font smoothing antialias")),
        under(LOCK.number("Return to the lock screen after", (10, 600, 5), "signin_idle_seconds", reload=L_LIVE,
                          suffix="s without a key")),
        under(value("Lock screen status", state, key="lock.status", keywords="lock screen status xsecurelock")),
    ]
    return items


def fonts():
    def widget(win):
        import fontspage
        return fontspage.FontsWidget(win)
    items = [custom("Smooth edges of screen fonts", widget, key="font-smoothing",
                    keywords="font smoothing antialias anti-aliasing cleartype hard pixels crisp sharp blurry text",
                    desc="One switch for the whole shell: fontconfig, xsettings and the Xft X resources together "
                         "(nfua-fonts, nfua-common 0.1.22).")]
    items.append(custom("Choose your fonts", lambda win: __import__("fontrolespage").FontRolesWidget(win), key="font-roles",
                        keywords="choose fonts font family typeface interface monospace documents serif size reset default"))
    items += [header("Related settings"),
              app_link("Get more fonts", "nfua-install", "--page", "browse", "--entry", "classic-web-fonts", title="App Installer",
                       key="fonts.get-more", desc="Free font packages in App Installer (the classic web fonts and more).",
                       keywords="get more fonts install download font packages")]
    if store.tool("nfua-fontmgr"):
        items.append(link("Fonts folder", launcher("nfua-fontmgr"), key="fonts-folder",
                          keywords="fonts folder install preview delete typeface"))
    return items


def visual_effects():
    import display
    import visualfx
    stored = lambda prop: "xfconf channel xfwm4 → %s" % prop
    live = "xfwm4, at once; kept across log-off"
    items = [
        header("Visual effects", "Choose the look of the windows against the speed of games, as in Performance Options."),
    ]
    comp_on = lambda: bool(display.compositor())

    def need_comp(it):
        it.shown_if = comp_on
        return it
    items.append(need_comp(header("Transparency", "0 % = solid.")))
    for which, label, words in (("move", "A window while it is moved", "moving dragging windows"),
                                ("resize", "A window while it is resized", "resizing windows"),
                                ("inactive", "Inactive windows", "inactive background unfocused"),
                                ("frame", "Window frames", "frames borders title bar")):
        items.append(need_comp(number(label, lambda w=which: visualfx.transparency(w), lambda v, w=which: visualfx.set_transparency(w, v),
                            minmax=(0, visualfx.MAX_TRANSPARENCY, 5), suffix="%", slider=True, key="vfx.%s" % which,
                            follows=("vfx.glass",) if which == "frame" else (),
                            stored=stored(visualfx.OPACITY[which]) + " (opacity = 100 − transparency)", reload=live,
                            keywords="transparency transparent opacity see-through %s" % words)))
    items += [
        header("Window contents"),
        toggle("Show window contents while dragging", lambda: visualfx.contents("move"),
               lambda v: visualfx.set_contents("move", v), key="vfx.drag", stored=stored(visualfx.BOX["move"]) + " (off = outline)",
               reload=live, keywords="show window contents while dragging moving outline box"),
        toggle("Show window contents while resizing", lambda: visualfx.contents("resize"),
               lambda v: visualfx.set_contents("resize", v), key="vfx.resize-contents",
               stored=stored(visualfx.BOX["resize"]) + " (off = outline)", reload=live,
               keywords="show window contents while resizing outline box"),
        need_comp(header("Glass")),
        need_comp(toggle("Glass window frames", visualfx.glass, visualfx.set_glass, key="vfx.glass", follows=("vfx.frame",),
                         desc="Frames %d %% see-through; off = solid. The same setting as the Window frames slider "
                              "above." % (100 - visualfx.GLASS_OPACITY),
                         stored=stored(visualfx.OPACITY["frame"]) + " (85 / 100)", reload=live,
                         keywords="glass aero translucent transparent frames")),
        note("Transparency and glass frames show here while the compositor is on.", key="vfx.glass-note",
             shown_if=lambda: not comp_on()),
        link("Window frames", lambda: ("page", "window-frames"), key="vfx.frames", keywords="title bar frames theme"),
    ]
    return items


def themes_icons():
    return [
        header("Themes & icons", "Every icon of the system in one place, with its guidelines: change, reset, import and "
                                 "export icons and icon packs. Presets and the live desktop editor come later."),
        app_link("Icons", "nfua-studio", "--page", "icons", title="NFUA Studio", key="themes.studio",
                 desc="Change the icons of every app, one by one or as a pack (NFUA Studio).",
                 keywords="themes icons icon pack studio change icons customise personalise look"),
        app_link("Presets", "nfua-studio", "--page", "presets", title="NFUA Studio", key="themes.presets",
                 desc="Ready-made looks: icons and colours together.", keywords="themes presets look"),
        app_link("Desktop editor", "nfua-studio", "--page", "desktop", title="NFUA Studio", key="themes.desktop",
                 desc="Change the look on the live desktop.", keywords="desktop editor live look"),
        link("Window frames", lambda: ("page", "window-frames"), key="themes.frames", keywords="title bar frames"),
        link("Colours and dark / light mode", lambda: ("page", "colours"), key="themes.colours", keywords="colours dark light"),
        link("Visual effects", lambda: ("page", "visual-effects"), key="themes.effects", keywords="transparency glass"),
    ]


PAGES = [
    Page("background", "Background", 0xE91B, background, "wallpaper desktop picture colour ambient wallpaper hue shift",
         aliases=("personalization-background", "wallpaper")),
    Page("desktop-icons", "Desktop icons", 0xE8FC, desktop_icons, "desktop icons this pc recycle bin",
         aliases=("desktopicons", "desktop")),
    Page("colours", "Colours", 0xE790, colours, "dark light white mode theme color colour choose your color custom default windows mode app mode",
         aliases=("colors", "personalization-colors")),
    Page("taskbar", "Taskbar", 0xE90E, taskbar, "taskbar tray pinned buttons"),
    Page("start", "Start menu", 0xECA5, start,
         "start menu pinned programs start menu size compact normal large preset start menu layout classic modern grid full-grid recent",
         aliases=("personalization-start",)),
    Page("themes-icons", "Themes & icons (NFUA Studio)", 0xE771, themes_icons,
         "themes icons icon pack nfua studio change icons personalise", aliases=("nfua-studio", "icons")),
    Page("window-frames", "Window frames", 0xE737, frames, "title bar theme xfwm4 borders",
         aliases=("themes", "frames")),
    Page("visual-effects", "Visual effects", 0xE7B3, visual_effects,
         "visual effects performance options compositor transparency transparent glass show window contents while dragging resizing",
         aliases=("visualeffects", "performance-options", "easeofaccess-visualeffects")),
    Page("lockscreen", "Lock screen", 0xEE3F, lock_screen,
         "lock screen background picture slideshow sign-in clock idle timeout preview win+l",
         aliases=("lock-screen", "personalization-lock")),
    Page("fonts", "Fonts", 0xE8D2, fonts, "fonts font smoothing cleartype antialias text crisp",
         aliases=("personalization-fonts", "cleartype", "font-smoothing")),
]
