"""Apps: default apps (mimeapps.list through xdg-mime), startup (list from NFUA Startup, hand-over
to its window), File Explorer options, options of Notepad / Photo Viewer / Snip / Task Manager through
their --status / --set front ends (hook round 2026-11-14), Paint included.
"""

import os

import store
from model import Page, SetError, button, choice, custom, expander, header, link, note, number, text, toggle, value, ListSpec, list_item
from pages.common import Hook, app_link, desktop_names, first_tool, hook_installed, launcher, not_installed_card, on_path, py_script, app_cmd
from pages.personalisation import NOTEPAD, TASKMGR

MIMEAPPS = lambda: store.config_home("mimeapps.list")

# What each "default app" row stands for: the first type is asked, all are set together.
KINDS = [
    ("Text editor", ["text/plain", "text/markdown"], "notepad txt text"),
    ("Photo viewer", ["image/jpeg", "image/png", "image/gif", "image/bmp", "image/webp", "image/tiff",
                      "image/svg+xml"], "picture image jpg png"),
    ("File manager", ["inode/directory"], "folders explorer"),
    ("Video player", ["video/mp4", "video/x-matroska", "video/webm", "video/x-msvideo", "video/quicktime"],
     "movie mkv mp4 mpv"),
    ("Music player", ["audio/mpeg", "audio/flac", "audio/x-wav", "audio/ogg", "audio/mp4"], "audio mp3"),
    ("Web browser", ["x-scheme-handler/http", "x-scheme-handler/https", "text/html"], "browser chrome internet"),
    ("PDF viewer", ["application/pdf"], "pdf"),
]
NEVER_DEFAULT = {n + ".desktop" for n in store.names("nfua-paint")}      # project rule: Paint is "Open with" only


def _gio(mime):
    """(default id or '', [registered ids]) from `gio mime`."""
    exe = store.which("gio")
    if not exe:
        raise store.Missing("gio is not installed")
    env = dict(os.environ, LC_ALL="C")
    rc, out = store.run([exe, "mime", mime], timeout=5, env=env)
    default, apps = "", []
    for line in out.splitlines():
        if line.startswith("Default application") and ":" in line:
            default = line.rsplit(":", 1)[1].strip()
        elif line.startswith("\t") and line.strip().endswith(".desktop"):
            a = line.strip()
            if a not in apps:
                apps.append(a)
    return default, apps


def _set_default(app, mimes):
    exe = store.which("xdg-mime")
    if not exe:
        raise SetError("xdg-mime is not installed")
    if app in NEVER_DEFAULT:
        raise SetError("Paint is never a default app (project rule)")
    store.backup_once(MIMEAPPS())
    old = _gio(mimes[0])[0]
    rc, out = store.run([exe, "default", app] + list(mimes), timeout=15)
    if rc != 0:
        raise SetError("xdg-mime default failed: %s" % out[-300:])
    store.log_change("default app " + ",".join(mimes), old, app, store.tilde(MIMEAPPS()))


def default_apps():
    items = [header("Choose default apps",
                    "Each row sets the listed file types together with xdg-mime (the standard tool the "
                    "apps' own installers use). It works for the next file you open.")]
    for label, mimes, kw in KINDS:
        try:
            cur, apps = _gio(mimes[0])
        except store.Missing:
            cur, apps = "", []
        opts = [(a, desktop_names(a)) for a in apps if a not in NEVER_DEFAULT]
        if cur and cur not in [a for a, _ in opts]:
            opts.insert(0, (cur, desktop_names(cur)))
        items.append(choice(label, opts, lambda m=mimes[0]: _gio(m)[0] or "(none)",
                            lambda app, ms=mimes: _set_default(app, ms), key="default:" + mimes[0],
                            desc="Types: " + ", ".join(mimes), keywords="default open with " + kw,
                            stored=store.tilde(MIMEAPPS()) + " → [Default Applications]",
                            reload="xdg-mime default <app> <types>"))
    items.append(note("Paint is left out on purpose: it is an \"Open with\" app only. Photo Viewer handles 67 "
                      "picture types; its own installer (install.py, --undo) sets and returns all of them."))
    items += [link("Choose default apps by file type", lambda: ("page", "defaultapps-filetype"), key="default-by-type",
                   keywords="file type extension association open with mime"),
              link("Choose default apps by protocol", lambda: ("page", "defaultapps-protocol"), key="default-by-protocol",
                   keywords="protocol url link scheme http https mailto magnet steam")]
    if store.tool("nfua-programs"):               # related-settings link; only when it is installed
        items += [header("Related settings"),
                  link("Uninstall a program", launcher("nfua-programs"), key="programs-and-features",
                       keywords="uninstall change remove program installed apps appwiz.cpl")]
    return items


def _by(kind):
    def page():
        def widget(win):
            import defaultsby
            return defaultsby.ByWidget(kind, lambda app, mime: _set_default(app, [mime]), NEVER_DEFAULT)
        what = "file name extension" if kind == "type" else "protocol"
        return [custom("Choose default apps by %s" % ("file type" if kind == "type" else "protocol"), widget,
                       key="default-by-" + ("type" if kind == "type" else "protocol"),
                       desc="Every %s this PC knows and the program that opens it. Click the program to choose "
                            "another (the programs registered for it, or \"Look for an app…\"). Written with "
                            "xdg-mime default; Paint is never offered." % what,
                       keywords="default apps %s open with association" % what)]
    return page


# ------------------------------------------------------------------ Apps & features

def apps_features():
    items = [header("Get apps", "Programs are found, installed and updated in App Installer."),
             app_link("Browse apps", "nfua-install", "--page", "browse", title="App Installer", key="apps.browse",
                      desc="Featured apps by category and the whole package catalog.",
                      keywords="get apps browse store install program software catalog app installer"),
             app_link("Optional features (Components & Extras)", "nfua-install", "--page", "extras", title="App Installer",
                      key="apps.extras", desc="Codecs, drivers, fonts and other parts of the system, with what each one installs.",
                      keywords="optional features components extras codecs drivers bundles add a feature"),
             header("Installed apps")]
    if store.tool("nfua-programs"):
        items.append(link("Uninstall a program", launcher("nfua-programs"), key="apps.programs",
                          desc="Every installed program: size, date, uninstall.",
                          keywords="uninstall change remove program installed apps appwiz.cpl"))
    else:
        items.append(link("Uninstall a program", launcher("nfua-programs"), key="apps.programs",
                          readonly="Uninstall a program is not installed", keywords="uninstall installed programs"))
    return items


# ------------------------------------------------------------------ Startup

AUTORUNS = Hook(app_cmd("nfua-startup", "run.py"), where=None, status=("--status", "--json"))


def startup():
    def login_items():
        items = AUTORUNS.status().get("items") or []
        out, group = [], None
        for it in items:
            if it.get("group") != group:
                group = it.get("group")
                out.append("%s%s:" % ("\n" if out else "", group))
            out.append("    %s   %s%s" % ("On " if it.get("on") else "Off", it.get("name", it.get("id")),
                                         "   (running)" if it.get("running") else ""))
        return out or ["(none)"]

    return [
        header("Startup apps", "Login items are managed by NFUA Startup: it knows what each one is, what "
                               "switching it off means, and keeps your choices when installers re-create files."),
        button("Turn login items on or off", "Open NFUA Startup", launcher("nfua-startup"),
               keywords="startup autostart login autoruns"),
        value("Login items, services and timers", login_items, key="startup.items",
              stored="nfua-startup --status --json (read-only list)",
              readonly="switched in NFUA Startup's window: it asks before the risky ones and explains what "
                       "off means, which a plain switch here could not", keywords="autostart"),
        link("Startup impact in Task Manager", launcher("nfua-taskmgr", "--show", "startup")),
    ]


# ------------------------------------------------------------------ File Explorer options

EXPLORER = Hook(py_script("nfua-explorer", "run.py"), prefix="ex.", live="applied by the Explorer at once "
                "(open windows and the desktop follow)")
COPY = Hook(py_script("nfua-explorer", "copydialog.py"), where=None, status=("status",), setw=("set",),
            live="read when the next copy starts")
SORT_COLS = ("name", "date", "type", "size")


SEPARATOR = "---"                    # a separator line in the Explorer's Quick access list


def _pin_text(v):
    return "────────────   separator line" if v == SEPARATOR else store.tilde(str(v))


def _pin(text):
    return SEPARATOR if text.strip() == SEPARATOR else _folder_path(text)


def _folder_path(text):
    """An absolute folder path from what was typed (~ allowed); the folder need not exist."""
    import os
    path = os.path.expanduser(text.strip())
    if not path or not os.path.isabs(path):
        raise SetError("Type a full folder path, e.g. /home/you/Pictures or ~/Pictures.")
    return os.path.normpath(path)


def explorer():
    E = EXPLORER
    if not hook_installed(E):
        return [
            header("File Explorer"),
            not_installed_card("File Explorer", "nfua-explorer", key="ex.not_installed"),
        ]

    def sort_get():
        col, desc = E.get("sort")
        return "%s,%s" % (SORT_COLS[int(col)], "desc" if desc else "asc")

    def double_click_up_get():
        try:
            return bool(E.get("double_click_up"))
        except store.Missing:
            return True

    sorts = [("%s,%s" % (c, d), "%s, %s" % (c.capitalize(), "descending" if d == "desc" else "ascending"))
             for c in SORT_COLS for d in ("asc", "desc")]
    return [
        header("View"),
        E.toggle("Show hidden items", "show_hidden", keywords="hidden files"),
        E.toggle("Show file name extensions", "show_ext"),
        E.choice("Default view", [("xlarge", "Extra large icons"), ("large", "Large icons"),
                                  ("medium", "Medium icons"), ("small", "Small icons"), ("list", "List"),
                                  ("details", "Details")], "view",
                 desc="For folders that have no view of their own."),
        choice("Default sort order", sorts, sort_get, lambda v: E.set("sort", v), key="ex.sort",
               stored=E.stored("sort"), reload=E.live, desc="For folders that have no order of their own."),
        E.toggle("Folders first", "folders_first"),
        E.choice("Folder icons", [("classic", "Classic"), ("esports", "Esports")], "folder_icons",
                 desc="The folder picture set, in every window and on the desktop.",
                 keywords="folder icon set look classic esports"),
        E.toggle("Folder previews on folder icons", "folder_previews"),
        E.toggle("Show the navigation pane", "nav_visible"),
        E.toggle("Ask before moving to the Recycle Bin", "confirm_trash", keywords="delete confirmation"),
        toggle("Double-click empty space in Explorer folder to go up (..)", double_click_up_get,
               lambda v: E.set("double_click_up", bool(v)), key="ex.double_click_up",
               stored=E.stored("double_click_up"), reload=E.live,
               keywords="double click empty space go up parent folder back"),
        list_item("Quick access", E.list_spec(
            "pins", free=True, limit=200, label=_pin_text, make=_pin, repeats=lambda v: v == SEPARATOR,
            add_hint="Add a folder path, or %s for a separator line" % SEPARATOR, empty="Nothing is pinned."), "ex.pins",
            keywords="quick access pins pinned folders navigation pane separator",
            desc="The pinned folders of the navigation pane, in their order; a separator line is a row of its own "
                 "and can be moved and removed like a folder. Pinning is also in a folder's right-click menu."),
        note("The desktop follows the same switches."),
        header("Copy and move window"),
        COPY.toggle("Use the classic copy window instead of the modern one", "classic",
                    keywords="copy dialog progress"),
        COPY.toggle("Open the copy window with More details", "more_details"),
        COPY.toggle("Run several copies at the same time", "parallel", desc="Off: one after another.",
                    keywords="queue"),
    ] + _adv("ex.advanced", [
        E.toggle("Search with the index", "index_search", desc="Off: look through the folder itself."),
        E.toggle("Middle-click autoscroll", "autoscroll"),
        E.toggle("Show \"Edit this menu\" and \"Arrange this menu...\" in right-click menus", "menu_tools",
                 desc="Shift+right-click always shows them.", keywords="context menu edit arrange"),
        COPY.choice("Write step for big files", [(64, "64 MB"), (128, "128 MB"), (256, "256 MB"), (512, "512 MB"),
                                                 (1024, "1 GB"), (0, "RAM cache"), (-1, "Plain copier")],
                    "write_step"),
        COPY.number("Write steps in flight", (1, 8, 1), "write_depth"),
        COPY.toggle("Moves wait until the data is on the disk", "flush_moves"),
        value("File Explorer", E.state(), key="ex.status"),
    ])


# ------------------------------------------------------------------ Notepad, Photo Viewer, Snip, Task Manager, Paint

PHOTO = Hook(py_script("nfua-photoviewer", "run.py"), eq=True, prefix="pv.",
             live="applied by the Photo Viewer at once (saved for the next start when it is not loaded)")
def _snip_cmd():
    exe = first_tool("nfua-snip", "snip")
    if not exe and not store.harness() and not os.environ.get("NFUA_SETTINGS_CALLS"):
        if os.access("/usr/bin/nfua-snip", os.X_OK):
            exe = "/usr/bin/nfua-snip"
    if not exe:
        raise store.Missing("nfua-snip is not installed")
    return [exe]


_snip_cmd.shown = "nfua-snip"
SNIP = Hook(_snip_cmd, prefix="snip.", live="applied by Snip at once")


PA = Hook(py_script("nfua-paint", "paint.py"), prefix="paint.", live="open Paint windows follow at once")
SHAPE = [("outline", "Outline"), ("both", "Outline and fill"), ("fill", "Fill")]


def _adv(key, items):
    """Rows under one app's Advanced expander (`key`)."""
    for it in items:
        it.under = key
    return [expander("Advanced", key)] + items


def _ui_font():
    """The family the ui font role gives on this computer (nfua_common.fonts through look.font; never a name written
    here: Wave B2 M-40)."""
    import look
    return look.font("ui")


def app_options():
    """Apps > App options (reorganised 2026-11-20): one section per app, its everyday settings first, the rest
    under that app's own Advanced."""
    N, P, S, T = NOTEPAD, PHOTO, SNIP, TASKMGR
    out = [header("Notepad")]
    if hook_installed(N):
        out += [
            N.choice("Theme", [("follow", "Follow the shell"), ("dark", "Dark"), ("light", "Light")], "theme", key="np.theme2"),
            N.toggle("Word wrap", "wrap"),
            N.toggle("Status bar", "statusbar"),
            N.text("Font", "font_family", desc="A font family, or: default (%s)." % _ui_font()),
            N.number("Font size", (1, 200, 1), "font_pt", suffix="pt"),
            N.toggle("Restore unsaved text on start", "restore_unsaved"),
            N.toggle("Keep unsaved text when closing", "keep_on_close"),
        ] + _adv("np.advanced", [
            N.text("Font style", "font_style", desc="For example Regular or Bold."),
            N.number("Zoom", (10, 500, 10), "zoom", suffix="%"),
            N.choice("Line ending of new files", [("lf", "LF (Linux, macOS)"), ("crlf", "CRLF (DOS)"), ("cr", "CR (old Mac)")],
                     "new_eol"),
            N.toggle("Super User mode", "super", desc="Notepad's own View > Super User Mode."),
        ])
    else:
        out.append(not_installed_card("Notepad", "nfua-notepad", key="np.not_installed"))

    out.append(header("Photo Viewer"))
    if hook_installed(P):
        out += [
            P.choice("Background behind transparent pictures", [("checker", "Checkerboard"), ("dark", "Dark"),
                                                                ("light", "Light")], "transparency"),
            P.toggle("Info panel", "info_panel"),
            P.toggle("Thumbnail strip", "filmstrip"),
            P.number("Slide show delay", (500, 60000, 500), "slideshow_speed", suffix="ms"),
            P.toggle("Slide show in random order", "shuffle"),
            P.toggle("Slide show starts again after the last picture", "loop"),
            list_item("Folders for Move to / Copy to", P.list_spec(
                "targets", free=True, limit=9, label=store.tilde, make=_folder_path, defaults=[],
                add_hint="Add a folder, e.g. ~/Pictures/Sorted", empty="No folder yet (the M / C keys in the viewer add them)."),
                "pv.targets", keywords="move copy target folders photo viewer",
                desc="The folders the viewer's M (move) and C (copy) keys offer, the first one on top. At most 9."),
        ] + _adv("pv.advanced", [
            P.toggle("Keep the zoom when changing pictures", "keep_zoom"),
            P.toggle("Smooth zooming", "smooth_zoom"),
            P.toggle("Show video clips of the folder", "show_videos"),
            P.toggle("Warn before a lossy re-save", "ask_lossy"),
            P.toggle("Stay loaded in the background", "resident", desc="Opens pictures at once."),
            value("Photo Viewer", P.state(), key="pv.status"),
        ])
    else:
        out.append(not_installed_card("Photo Viewer", "nfua-photoviewer", key="pv.not_installed"))

    out.append(header("Snip"))
    if hook_installed(S):
        out += [
            S.text("Folder for saved screenshots", "save_dir", desc="A folder under your home folder or on a mounted "
                   "drive.", keywords="screenshot folder"),
            S.text("File name prefix", "file_prefix", desc="1 to 32 letters, digits, _ or -."),
            S.number("Wait before every Print snip", (0, 30, 1), "default_delay", suffix="s"),
            S.choice("Marker colour the editor starts with", [(c, c.capitalize()) for c in
                                                              ("red", "yellow", "green", "blue", "black", "white")],
                     "marker_color"),
        ] + _adv("snip.advanced", [
            S.number("Long delay (key 9 in the overlay)", (1, 60, 1), "long_delay", suffix="s"),
            S.number("Marker width in the editor", (1, 20, 1), "marker_width", suffix="px"),
            S.text("Text recognition languages", "ocr_langs", desc="auto, or tesseract names such as eng+ukr."),
            S.number("PNG quality", (0, 100, 5), "png_quality", desc="80 = fast, 100 = smallest file."),
        ])
    else:
        out.append(not_installed_card("Snip", "nfua-snip", key="snip.not_installed"))

    out.append(header("Task Manager", "White mode, font and text size are under Personalisation > Colours."))
    if hook_installed(T):
        out += [
            choice("Tab shown when it opens", [(t, t.capitalize()) for t in
                                              ("last", "processes", "performance", "history", "startup", "users",
                                               "details", "services")],
                   lambda: T.get("defaultTab") or "last", lambda v: T.set("defaultTab", v), key="tm.defaultTab",
                   stored=T.stored("defaultTab"), reload=T.live),
            T.toggle("Always on top", "alwaysOnTop"),
            T.choice("Update speed", [(0, "High (0.5 s)"), (1, "Normal (1 s)"), (2, "Low (4 s)"), (3, "Paused")],
                     "updateSpeed"),
            T.toggle("Show a tray icon with a CPU graph", "trayIcon"),
            T.toggle("Keep running in the background", "keepRunning", desc="It then opens at once."),
        ] + _adv("tm.advanced", [
            T.toggle("Minimise on use (after Switch to)", "minimizeOnUse"),
            T.toggle("Hide when minimised", "hideWhenMinimized"),
            T.toggle("Record app history", "appHistory"),
            T.toggle("Always ask before ending a task", "confirmEndTask"),
            T.choice("Network units", [(0, "Automatic, bits"), (1, "Automatic, bytes"), (2, "Kbps"), (3, "Mbps"),
                                       (4, "KB/s"), (5, "MB/s")], "netUnit"),
            T.choice("Graph time span", [(60, "1 minute"), (120, "2 minutes"), (300, "5 minutes"),
                                         (900, "15 minutes")], "graphSpan"),
        ])
    else:
        out.append(not_installed_card("Task Manager", "nfua-taskmgr", key="tm.not_installed"))

    out.append(header("Paint"))
    if hook_installed(PA):
        out += [
            text("Size of a new picture", lambda: "%sx%s" % tuple(PA.get("new_size")), lambda v: PA.set("new_size", v),
                 norm=lambda v: v.lower().replace("×", "x").replace(" ", ""), key="paint.new_size",
                 stored=PA.stored("new_size"), reload=PA.live, desc="Width x height in pixels, for example 1600x900."),
            PA.toggle("Pixel grid", "grid"),
            PA.toggle("Status bar", "statusbar"),
            PA.number("JPEG save quality", (1, 100, 1), "jpeg_quality", suffix="%"),
            PA.number("WebP save quality", (1, 100, 1), "webp_quality", suffix="%"),
        ] + _adv("paint.advanced", [header("Paint tools", "Sizes and styles each tool starts with.")] + [
            PA.number(label, (1, 500, 1), "opts", t, "size", suffix=unit) for t, label, unit in (
                ("pencil", "Pencil size", "px"), ("brush", "Brush size", "px"), ("highlighter", "Highlighter size", "px"),
                ("eraser", "Eraser size", "px"), ("line", "Line width", "px"), ("arrow", "Arrow width", "px"),
                ("rect", "Rectangle outline width", "px"), ("ellipse", "Ellipse outline width", "px"),
                ("text", "Text size", "px"), ("blur", "Blur strength", "px"), ("pixelate", "Pixelate block size", "px"))
        ] + [
            PA.number("Fill tolerance", (0, 100, 1), "opts", "fill", "tol", suffix="%"),
            PA.choice("Rectangle style", SHAPE, "opts", "rect", "mode"),
            PA.choice("Ellipse style", SHAPE, "opts", "ellipse", "mode"),
        ] + [PA.toggle(label, "opts", t, k) for t, k, label in (
            ("line", "smooth", "Smooth lines"), ("arrow", "smooth", "Smooth arrows"),
            ("rect", "smooth", "Smooth rectangles"), ("ellipse", "smooth", "Smooth ellipses"),
            ("text", "smooth", "Smooth text (off = hard pixels)"), ("text", "bold", "Bold text"),
            ("text", "italic", "Italic text"), ("text", "opaque", "Text with a background"))
        ] + [note("The active tool, the colours, the palette and recent files are Paint's working state, not options.")])
    else:
        out.append(not_installed_card("Paint", "nfua-paint", key="paint.not_installed"))
    return out


PAGES = [
    Page("appsfeatures", "Apps & features", 0xE71D, apps_features,
         "apps features get apps browse install uninstall optional features components extras app installer",
         aliases=("apps-features", "optionalfeatures", "appsfeatures-app")),
    Page("defaultapps", "Default apps", 0xE7AC, default_apps, "default apps open with mime", aliases=("default-apps",)),
    Page("defaultapps-filetype", "Default apps by file type", 0xE8A5, _by("type"),
         "default apps file type extension association open with mime", aliases=("default-apps-by-file-type", "filetypes")),
    Page("defaultapps-protocol", "Default apps by protocol", 0xE71B, _by("protocol"),
         "default apps protocol url link scheme http https mailto magnet steam", aliases=("default-apps-by-protocol", "protocols")),
    Page("startupapps", "Startup", 0xE7B5, startup, "startup autostart login autoruns", aliases=("startup",)),
    Page("explorer", "File Explorer options", 0xE8B7, explorer, "explorer folder options copy window",
         aliases=("folderoptions",)),
    Page("app-options", "App options", 0xE71D, app_options, "notepad photo viewer snip screenshot task manager paint options"),
]
