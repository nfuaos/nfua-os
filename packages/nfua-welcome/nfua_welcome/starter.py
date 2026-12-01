"""Step 3 curated Starter Packs, Browser Picker, and Essentials synced with nfua-install.

All catalog IDs match `/usr/lib/nfua/nfua-install` (`catalog/programs.json`, `catalog/featured.json`,
and `catalog/extras.json`) 1:1. Welcome never installs packages directly: on Finish it launches
App Installer (`nfua-install --page browse --entry <id>`) and, when requested for an already
installed browser, sets the default web handler (`xdg-mime`) and pins it (`nfua-taskbar --pin`).
"""
import json
import os
import shutil

from nfua_common import paths

from . import safety

BROWSE_FLAGS = ("--page", "browse", "--entry")

BROWSERS = (
    {
        "id": "firefox",
        "title": "Firefox",
        "summary": "Mozilla's web browser (default on NFUA OS)",
        "source": "Flathub / Archive",
        "package": "firefox",
        "flatpak": "org.mozilla.firefox",
        "desktops": ("firefox.desktop", "org.mozilla.firefox.desktop"),
    },
    {
        "id": "chrome",
        "title": "Google Chrome",
        "summary": "Google's web browser",
        "source": "Official .deb",
        "package": "google-chrome-stable",
        "desktops": ("google-chrome.desktop",),
    },
    {
        "id": "brave",
        "title": "Brave",
        "summary": "Web browser that blocks ads and trackers",
        "source": "Flathub",
        "flatpak": "com.brave.Browser",
        "desktops": ("com.brave.Browser.desktop", "brave-browser.desktop"),
    },
    {
        "id": "chromium",
        "title": "Chromium",
        "summary": "Open-source browser Chrome is built on",
        "source": "Flathub",
        "flatpak": "org.chromium.Chromium",
        "desktops": ("org.chromium.Chromium.desktop", "chromium.desktop"),
    },
    {
        "id": "ungoogled-chromium",
        "title": "Ungoogled Chromium",
        "summary": "Chromium without background tracking",
        "source": "Flathub",
        "flatpak": "io.github.ungoogled_software.ungoogled_chromium",
        "desktops": ("io.github.ungoogled_software.ungoogled_chromium.desktop",),
    },
)

STARTER_PACKS = (
    {
        "id": "gamer-pack",
        "title": "Gamer Starter Pack",
        "subtitle": "Steam, Discord, Classic Web Fonts (+ Heroic / GE-Proton optional below)",
        "apps": ("steam", "discord", "classic-web-fonts"),
    },
    {
        "id": "streamer-pack",
        "title": "Streamer / Creator Pack",
        "subtitle": "OBS Studio, VLC media player, GIMP, Classic Web Fonts",
        "apps": ("obs", "vlc", "gimp", "classic-web-fonts"),
    },
)

APP_CATEGORIES = (
    {
        "id": "essentials",
        "title": "Essentials & Media",
        "items": (
            {
                "id": "classic-web-fonts",
                "title": "Classic Web Fonts",
                "summary": "Classic serif and sans-serif web document fonts (recommended)",
                "source": "Recommended",
                "kind": "curated",
                "prominent": True,
                "package": "ttf-mscorefonts-installer",
            },
            {
                "id": "obs",
                "title": "OBS Studio",
                "summary": "Record and stream your screen and games",
                "source": "Archive",
                "kind": "program",
                "package": "obs-studio",
            },
            {
                "id": "vlc",
                "title": "VLC media player",
                "summary": "Plays almost every video and audio file",
                "source": "Archive",
                "kind": "program",
                "package": "vlc",
            },
        ),
    },
    {
        "id": "gaming",
        "title": "Gaming & Chat",
        "items": (
            {
                "id": "steam",
                "title": "Steam",
                "summary": "Valve's PC game store and compatibility runtime",
                "source": "Archive",
                "kind": "program",
                "package": "steam-installer",
            },
            {
                "id": "discord",
                "title": "Discord",
                "summary": "Voice, video and text chat for communities and friends",
                "source": "Official .deb",
                "kind": "program",
                "package": "discord",
            },
            {
                "id": "heroic",
                "title": "Heroic Games Launcher",
                "summary": "Plays your Epic, GOG and Amazon games",
                "source": "Flathub",
                "kind": "program",
                "flatpak": "com.heroicgameslauncher.hgl",
            },
            {
                "id": "lutris",
                "title": "Lutris",
                "summary": "Open game manager for multiple storefronts and emulators",
                "source": "Archive",
                "kind": "program",
                "package": "lutris",
            },
            {
                "id": "mangohud",
                "title": "MangoHud",
                "summary": "FPS, frame times and GPU/CPU overlay for games",
                "source": "Archive",
                "kind": "program",
                "package": "mangohud",
            },
            {
                "id": "goverlay",
                "title": "GOverlay",
                "summary": "Graphical settings window for MangoHud and vkBasalt",
                "source": "Archive",
                "kind": "program",
                "package": "goverlay",
            },
            {
                "id": "ge-proton",
                "title": "GE-Proton",
                "summary": "Custom Proton compatibility layer for Steam and games",
                "source": "Official",
                "kind": "ge-proton",
            },
            {
                "id": "sunshine",
                "title": "Sunshine",
                "summary": "Low-latency game streaming host for Moonlight",
                "source": "Flathub",
                "kind": "program",
                "flatpak": "dev.lizardbyte.app.Sunshine",
            },
            {
                "id": "moonlight",
                "title": "Moonlight",
                "summary": "Stream games from your gaming PC to this one",
                "source": "Flathub",
                "kind": "program",
                "flatpak": "com.moonlight_stream.Moonlight",
            },
        ),
    },
    {
        "id": "work",
        "title": "Work & Power Tools",
        "items": (
            {
                "id": "libreoffice",
                "title": "LibreOffice",
                "summary": "Documents, spreadsheets and presentations (.docx, .xlsx, .pptx)",
                "source": "Archive",
                "kind": "program",
                "package": "libreoffice",
            },
            {
                "id": "vscode",
                "title": "Visual Studio Code",
                "summary": "Code editor with extensions for every language",
                "source": "Official .deb",
                "kind": "program",
                "package": "code",
            },
            {
                "id": "gimp",
                "title": "GIMP",
                "summary": "Full-featured image editor for photo retouching and artwork",
                "source": "Archive",
                "kind": "featured",
                "package": "gimp",
            },
        ),
    },
)

BROWSER_MAP = {b["id"]: b for b in BROWSERS}
BROWSER_IDS = tuple(b["id"] for b in BROWSERS)
PACK_MAP = {p["id"]: p for p in STARTER_PACKS}
APP_MAP = {item["id"]: dict(item, category=cat["id"]) for cat in APP_CATEGORIES for item in cat["items"]}
ALL_ENTRY_IDS = tuple(list(APP_MAP) + list(BROWSER_MAP))
WEB_MIMES = ("x-scheme-handler/http", "x-scheme-handler/https", "text/html")


def install_command():
    from nfua_common import apps
    return apps.command("nfua-install")


def _safe_program(cmd):
    if not cmd:
        return None
    try:
        safety.check_program(cmd)
        return cmd
    except safety.Refused:
        return None


def taskbar_command():
    from nfua_common import apps
    return _safe_program(apps.command("nfua-taskbar"))


def xdg_mime_command():
    return _safe_program(shutil.which("xdg-mime"))


def app_info(app_id):
    return APP_MAP.get(app_id) or BROWSER_MAP.get(app_id)


def normal_apps(ids):
    if isinstance(ids, str):
        ids = [x for x in ids.replace(",", " ").split() if x]
    out = []
    for raw in ids or []:
        cid = str(raw).strip()
        if not cid:
            continue
        if cid not in ALL_ENTRY_IDS:
            raise ValueError("unknown catalog app id: %r" % cid)
        if cid not in out:
            out.append(cid)
    return out


def normal_browser(choice):
    if not choice:
        return None
    if isinstance(choice, str):
        choice = {"id": choice}
    if not isinstance(choice, dict):
        raise ValueError("invalid browser choice")
    bid = str(choice.get("id") or "").strip()
    if not bid:
        return None
    if bid not in BROWSER_MAP:
        raise ValueError("unknown browser id: %r" % bid)
    return {
        "id": bid,
        "set_default": bool(choice.get("set_default")),
        "pin": bool(choice.get("pin")),
    }


def _application_dirs():
    override = (paths.test_env("NFUA_WELCOME_APP_DIRS") or "").strip()
    if override:
        return [d for d in override.split(os.pathsep) if d]
    dirs = []
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    dirs.append(os.path.join(data_home, "applications"))
    dirs.append(os.path.join(data_home, "flatpak", "exports", "share", "applications"))
    if not safety.in_harness():
        data_dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
        for base in data_dirs.split(os.pathsep):
            if base:
                dirs.append(os.path.join(base, "applications"))
        dirs.append("/var/lib/flatpak/exports/share/applications")
    else:
        data_dirs = (os.environ.get("XDG_DATA_DIRS") or "").strip()
        for base in data_dirs.split(os.pathsep):
            if base:
                dirs.append(os.path.join(base, "applications"))
    return dirs


def find_desktop(desktops):
    dirs = _application_dirs()
    for name in desktops or ():
        for d in dirs:
            if os.path.isfile(os.path.join(d, name)):
                return name
    return None


def _probe_json(cmd, args, timeout=30):
    rc, out, _err = safety.run([cmd] + list(args), read_only=True, timeout=timeout)
    if rc != 0 or not out.strip():
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def _installed_from_catalog(cat_data, gaming_data, ge_data):
    inst = {}
    if isinstance(cat_data, dict):
        for e in cat_data.get("curated") or ():
            eid = e.get("id")
            if eid:
                inst[eid] = bool(e.get("installed"))
        for c in cat_data.get("categories") or ():
            for a in c.get("apps") or ():
                pid = a.get("program_id")
                name = a.get("name")
                val = bool(a.get("installed"))
                if pid:
                    inst[pid] = inst.get(pid, False) or val
                if name:
                    inst[name] = inst.get(name, False) or val
    if isinstance(gaming_data, list):
        for sec in gaming_data:
            for p in sec.get("programs") or ():
                pid = p.get("id")
                if pid:
                    inst[pid] = inst.get(pid, False) or bool(p.get("installed"))
                pkg = p.get("package")
                if pkg:
                    inst[pkg] = inst.get(pkg, False) or bool(p.get("installed"))
    if isinstance(ge_data, dict):
        inst["ge-proton"] = bool(ge_data.get("installed"))
    return inst


def _is_item_installed(item, inst_map):
    keys = [item.get("id"), item.get("package"), item.get("flatpak")]
    return any(bool(inst_map.get(k)) for k in keys if k)


def now():
    """Return Step 3 catalog state:
    {"available", "packs", "browsers", "categories", "can_set_default", "can_pin", "error"?}."""
    cmd = install_command()
    if not cmd:
        return {
            "available": False,
            "packs": [],
            "browsers": [],
            "categories": [],
            "can_set_default": False,
            "can_pin": False,
            "error": "App Installer is not installed.",
        }
    cat_data = _probe_json(cmd, ["--catalog", "--json"], timeout=30)
    gaming_data = _probe_json(cmd, ["--gaming", "--json"], timeout=30)
    ge_data = _probe_json(cmd, ["--ge-proton", "--json"], timeout=15)
    inst_map = _installed_from_catalog(cat_data, gaming_data, ge_data)

    browsers = []
    for b in BROWSERS:
        desktop = find_desktop(b.get("desktops"))
        installed = _is_item_installed(b, inst_map) or bool(desktop)
        row = dict(b, installed=installed, desktop=desktop)
        browsers.append(row)

    categories = []
    for cat in APP_CATEGORIES:
        items = []
        for item in cat["items"]:
            installed = _is_item_installed(item, inst_map)
            items.append(dict(item, installed=installed))
        categories.append({"id": cat["id"], "title": cat["title"], "items": items})

    packs = [dict(p) for p in STARTER_PACKS]
    return {
        "available": True,
        "packs": packs,
        "browsers": browsers,
        "categories": categories,
        "can_set_default": bool(xdg_mime_command()),
        "can_pin": bool(taskbar_command()),
    }


def launch_entry_argv(entry_id):
    if entry_id not in ALL_ENTRY_IDS:
        raise ValueError("unknown catalog entry id: %r" % entry_id)
    cmd = install_command()
    if not cmd:
        return None
    return [cmd, "--page", "browse", "--entry", entry_id]


def launch_entry(entry_id):
    """Open App Installer directly on `entry_id` (gated). {"ok", "argv", "entry", "error"?}."""
    safety.require()
    if entry_id not in ALL_ENTRY_IDS:
        raise ValueError("unknown catalog entry id: %r" % entry_id)
    argv = launch_entry_argv(entry_id)
    if not argv:
        return {"ok": False, "argv": None, "entry": entry_id, "error": "App Installer is not installed."}
    safety.check_program(argv[0])
    import subprocess
    try:
        from nfua_common import scale
        env = scale.child_env(drop_prefixes=("NFUA_WELCOME_",)) if not safety.in_harness() else dict(os.environ)
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=env, start_new_session=True, cwd=os.path.expanduser("~"))
    except OSError as e:
        return {"ok": False, "argv": argv, "entry": entry_id, "error": str(e)}
    return {"ok": True, "argv": argv, "entry": entry_id}


def resolve_browser_desktop(browser_id, state=None):
    b = BROWSER_MAP.get(browser_id)
    if not b:
        return None
    if state:
        for row in state.get("browsers") or ():
            if row.get("id") == browser_id and row.get("desktop"):
                return row["desktop"]
    return find_desktop(b.get("desktops"))


def is_browser_installed(browser_id, state=None):
    if state:
        for row in state.get("browsers") or ():
            if row.get("id") == browser_id:
                return bool(row.get("installed"))
    b = BROWSER_MAP.get(browser_id)
    return bool(b and find_desktop(b.get("desktops")))


def plan_apps(app_ids, browser_choice=None, state=None):
    """Build read-only plan items for selected curated apps + browser."""
    st = state if state is not None else now()
    ids = normal_apps(app_ids)
    br = normal_browser(browser_choice)
    installed_set = set()
    for cat in st.get("categories") or ():
        for item in cat.get("items") or ():
            if item.get("installed"):
                installed_set.add(item["id"])
    for b in st.get("browsers") or ():
        if b.get("installed"):
            installed_set.add(b["id"])

    queued = []
    already = []
    if br:
        bid = br["id"]
        info = BROWSER_MAP[bid]
        if bid in installed_set or is_browser_installed(bid, st):
            already.append({"id": bid, "title": info["title"], "source": info["source"]})
        else:
            queued.append({
                "id": bid,
                "title": info["title"],
                "source": info["source"],
                "argv": launch_entry_argv(bid),
            })

    for cid in ids:
        if br and cid == br["id"]:
            continue
        info = app_info(cid)
        if not info:
            continue
        if cid in installed_set:
            already.append({"id": cid, "title": info["title"], "source": info["source"]})
        else:
            queued.append({
                "id": cid,
                "title": info["title"],
                "source": info["source"],
                "argv": launch_entry_argv(cid),
            })

    browser_actions = plan_browser_actions(br, st) if br else None
    return {
        "available": bool(st.get("available")),
        "queued": queued,
        "already": already,
        "browser": browser_actions,
    }


def plan_browser_actions(browser_choice, state=None):
    br = normal_browser(browser_choice)
    if not br:
        return None
    bid = br["id"]
    info = BROWSER_MAP[bid]
    installed = is_browser_installed(bid, state)
    desktop = resolve_browser_desktop(bid, state)
    actions = []
    notes = []
    if br["set_default"]:
        if installed and desktop and xdg_mime_command():
            actions.append({
                "kind": "default",
                "desktop": desktop,
                "argv": [xdg_mime_command(), "default", desktop] + list(WEB_MIMES),
            })
        elif installed and not desktop:
            notes.append("No desktop launcher found for %s to set as default." % info["title"])
        elif not installed:
            notes.append("After installing %s in App Installer, set it as default in Settings -> Default apps." % info["title"])
    if br["pin"]:
        if installed and desktop and taskbar_command():
            actions.append({
                "kind": "pin",
                "desktop": desktop,
                "argv": [taskbar_command(), "--pin", desktop],
            })
        elif installed and not taskbar_command():
            notes.append("Taskbar is not installed; pin %s later from Start." % info["title"])
        elif not installed:
            notes.append("After installing %s in App Installer, pin it to the taskbar from Start." % info["title"])
    return {
        "id": bid,
        "title": info["title"],
        "installed": installed,
        "desktop": desktop,
        "set_default": br["set_default"],
        "pin": br["pin"],
        "actions": actions,
        "notes": notes,
    }


def apply_browser_actions(browser_choice, state=None):
    """Apply default browser & taskbar pin for an installed browser (gated)."""
    safety.require()
    plan = plan_browser_actions(browser_choice, state=state)
    if not plan:
        return {"ok": True, "done": [], "failed": [], "notes": []}
    done = []
    failed = []
    for act in plan["actions"]:
        rc, _out, err = safety.run(act["argv"], read_only=False, timeout=20)
        if rc == 0:
            done.append(act["kind"])
        else:
            failed.append({"kind": act["kind"], "error": err.strip() or "exit %d" % rc})
    return {
        "ok": not failed,
        "id": plan["id"],
        "title": plan["title"],
        "installed": plan["installed"],
        "done": done,
        "failed": failed,
        "notes": list(plan["notes"]),
    }
