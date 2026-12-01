"""What the classic Control Panel shows, and what each entry starts (no Qt: pagelist.py and run.py
read it too). Only entries with a working target here are shown: `resolve()` turns a target into
the command line it starts, or None (the entry is then left out, never shown dead).

A target is one of
    ("page", ID)                     a Settings page:      python3 run.py --page ID
    ("run", ARG, ...)                Settings itself:      python3 run.py ARG ...   (--system, --mouse ...)
    ("tool", NAME, ARG, ...)         a program on PATH or in ~/.local/bin, with arguments
    ("first", TARGET, TARGET, ...)   the first of these targets that works here (a new app, else the old way)
    ("desktop", NAME)                the Exec line of ~/.local/share/applications/NAME.desktop
    ("script", PROJECT, FILE)        python3 <apps>/PROJECT/FILE   (<apps> = the folder holding this app)
    ("folder", PATH, ...)            the first of the folders that exists, opened in the Explorer
    ("view", WHERE)                  a place inside this window (System Tools)
    ("folder-options", TAB)          the Explorer's own Folder Options dialog on that tab
                                     (python3 <apps>/nfua-explorer/run.py --options TAB, nfua-explorer f3b599d);
                                     a run.py from before --options existed: the Settings page explorer instead
"""
import os
import shlex

import store

HERE = os.path.dirname(os.path.realpath(__file__))
PY = "/usr/bin/python3"

# id, title, icon (assets/cpicons/<icon>-<px>.png, else cpicons/), category, target, tasks [(text, target)], extra words, .cpl / Run names
ITEMS = [
    ("backup", "Backup and Restore", "backup", "system", ("first", ("app", "nfua-backup"), ("page", "storage")),
     [("Back up or restore your files", ("app", "nfua-backup")), ("View the state of the backups", ("page", "storage"))],
     "backup restore snapshot nightly google drive versions file history", ["sdclt"]),
    ("datetime", "Date and Time", "datetime", "clock", ("page", "dateandtime"),
     [("Set the time and date", ("page", "dateandtime")), ("Change the time zone", ("page", "dateandtime"))],
     "clock time zone date", ["timedate.cpl"]),
    ("defaults", "Default Programs", "defaults", "programs", ("page", "defaultapps"),
     [("Set your default programs", ("page", "defaultapps")),
      ("Associate a file type or protocol with a program", ("tool", "xfce4-mime-settings"))],
     "default apps file type association open with", []),
    ("devmgr", "Device Manager", "devmgr", "hardware", ("tool", "nfua-devmgr"),
     [("View hardware and devices", ("tool", "nfua-devmgr"))], "devices hardware drivers", ["devmgmt.msc", "hdwwiz.cpl"]),
    ("ease", "Ease of Access Center", "ease", "ease", ("tool", "xfce4-accessibility-settings"),
     [("Optimize visual display", ("tool", "xfce4-accessibility-settings")),
      ("Make the keyboard easier to use", ("tool", "xfce4-accessibility-settings")),
      ("Make the mouse easier to use", ("tool", "xfce4-accessibility-settings"))],
     "accessibility sticky keys slow keys bounce keys mouse keys", ["access.cpl"]),
    ("explorer", "File Explorer Options", "explorer", "appearance", ("folder-options", "general"),
     [("Show hidden files and folders", ("folder-options", "view")), ("Show or hide file extensions", ("folder-options", "view")),
      ("Change search options for files and folders", ("folder-options", "search"))],
     "folder options hidden files extensions view search", ["folders"]),
    ("firewall", "NFUA Firewall", "firewall", "system", ("tool", "nfua-firewall"),
     [("Allow an app through the firewall", ("tool", "nfua-firewall", "--page", "apps")),
      ("Advanced settings", ("tool", "nfua-firewall", "--page", "advanced"))],
     "firewall ufw allow app ports inbound outbound rules", ["firewall.cpl"]),
    ("fonts", "Fonts", "fonts", "appearance", ("first", ("tool", "nfua-fontmgr"), ("folder", "~/.local/share/fonts", "/usr/share/fonts")),
     [("Preview, delete, or show and hide fonts", ("first", ("tool", "nfua-fontmgr"), ("folder", "~/.local/share/fonts", "/usr/share/fonts"))),
      ("Adjust text smoothing", ("page", "fonts"))],
     "font typeface cleartype smoothing", ["fonts"]),
    ("indexing", "Indexing Options", "indexing", "system", ("script", "nfua-search", "settings.py"),
     [("Change how Search indexes", ("script", "nfua-search", "settings.py"))],
     "index search locations excluded folders", ["srchadmin.dll"]),
    ("keyboard", "Keyboard", "keyboard", "hardware", ("page", "typing"),
     [("Change keyboard settings", ("page", "typing")),
      ("Change the keyboard repeat rate and delay", ("tool", "xfce4-keyboard-settings")),
      ("View and change keyboard shortcuts", ("page", "keyboard-shortcuts"))],
     "keyboard repeat delay typing layout shortcuts hotkeys", []),
    ("mouse", "Mouse", "mouse", "hardware", ("run", "--mouse"),
     [("Change mouse pointer display or speed", ("run", "--mouse", "--tab", "options")),
      ("Change how the mouse pointer looks", ("run", "--mouse", "--tab", "pointers")),
      ("Change mouse wheel settings", ("run", "--mouse", "--tab", "wheel")),
      ("Change mouse click settings", ("run", "--mouse", "--tab", "buttons"))],
     "mouse pointer cursor double-click wheel", ["main.cpl"]),
    ("network", "Network and Sharing Center", "network", "network",
     ("first", ("app", "nfua-network", "--page", "status"), ("page", "network")),
     [("View network status and tasks", ("first", ("app", "nfua-network", "--page", "status"), ("page", "network"))),
      ("View network connections", ("app", "nfua-network", "--page", "adapters")),
      ("Change advanced sharing settings", ("tool", "nfua-sharing", "--advanced"))],
     "network internet ethernet connection sharing share samba smb network discovery password protected sharing public folder", []),
    ("netconn", "Network Connections", "netconn", "network", ("app", "nfua-network", "--page", "adapters"),
     [("View network connections", ("app", "nfua-network", "--page", "adapters"))],
     "network connections adapters ethernet wi-fi enable disable rename properties", ["ncpa.cpl"]),
    ("users", "User Accounts", "users", "users", ("first", ("tool", "nfua-accounts"), ("page", "signin")),
     [("Change account type", ("tool", "nfua-accounts", "--page", "manage")),
      ("Remove user accounts", ("tool", "nfua-accounts", "--page", "manage")),
      ("Change sign-in options", ("page", "signin")), ("Turn automatic sign-in on or off", ("page", "signin"))],
     "user accounts sign in automatic login autologin password netplwiz", ["netplwiz", "userpasswords2", "nusrmgr.cpl"]),
    ("tray", "Notification Area Icons", "tray", "appearance", ("tool", "nfua-tray"),
     [("Customize the notification area icons", ("tool", "nfua-tray")),
      ("Show or hide system icons on the taskbar", ("tool", "nfua-tray"))],
     "tray notification area icons system icons", []),
    ("power", "Power Options", "power", "hardware", ("first", ("tool", "nfua-power"), ("tool", "xfce4-power-manager-settings")),
     [("Change what the power buttons do", ("first", ("tool", "nfua-power", "--page", "buttons"), ("tool", "xfce4-power-manager-settings"))),
      ("Change when the computer sleeps", ("first", ("tool", "nfua-power", "--page", "edit"), ("tool", "xfce4-power-manager-settings"))),
      ("Choose a power plan", ("first", ("tool", "nfua-power", "--page", "plans"), ("tool", "xfce4-power-manager-settings")))],
     "power sleep plan buttons display turn off powercfg blanking", ["powercfg.cpl"]),
    ("perfinfo", "Performance Information and Tools", "system", "system",
     ("first", ("tool", "nfua-bench"), ("page", "performance")),
     [("Run NFUA Performance Index", ("tool", "nfua-bench")),
      ("Adjust performance settings", ("page", "performance"))],
     "performance index benchmark score memory zram cpu mitigations", []),
    ("welcome", "Getting Started", "welcome", "system", ("app", "nfua-welcome"),
     [("Run the setup again", ("app", "nfua-welcome"))],
     "getting started welcome setup wizard run the setup again first sign in get started", []),
    ("installer", "App Installer", "programs", "programs", ("app", "nfua-install"),
     [("Get programs", ("app", "nfua-install", "--page", "browse")), ("Check for updates", ("app", "nfua-install", "--page", "updates")),
      ("Turn optional features on or off", ("app", "nfua-install", "--page", "extras"))],
     "app installer get programs install software store updates optional features components extras deb appimage", []),
    ("programs", "Uninstall a program", "uninstall", "programs", ("tool", "nfua-programs"),
     [("Uninstall a program", ("tool", "nfua-programs")), ("View installed programs", ("tool", "nfua-programs"))],
     "uninstall programs features installed", ["appwiz.cpl"]),
    ("region", "Region", "region", "clock", ("page", "region"),
     [("Change date, time, or number formats", ("page", "region"))], "region format number date locale", ["intl.cpl"]),
    ("sound", "Sound", "sound", "hardware", ("tool", "nfua-sound"),
     [("Manage audio devices", ("tool", "nfua-sound")), ("Adjust system volume", ("page", "sound")),
      ("Change system sounds", ("tool", "nfua-sound", "--tab", "sounds")),
      ("Manage recording devices", ("tool", "nfua-sound", "--tab", "recording"))],
     "sound audio volume speakers microphone playback recording", ["mmsys.cpl"]),
    ("system", "System", "system", "system", ("run", "--system"),
     [("View amount of RAM and processor speed", ("run", "--system")),
      ("See the name of this computer", ("run", "--system")),
      ("Show which operating system your computer is running", ("run", "--system"))],
     "system ram processor computer name edition", ["sysdm.cpl"]),
    ("taskbar", "Taskbar and Navigation", "taskbar", "appearance", ("page", "taskbar"),
     [("Customize the taskbar", ("page", "taskbar")), ("Change the Start menu", ("page", "start"))],
     "taskbar start menu navigation", []),
    ("security", "NFUA Security", "launcher:nfua-security", "system", ("app", "nfua-security"),
     [("Review your computer's status", ("app", "nfua-security")),
      ("Check firewall status", ("app", "nfua-security", "--page", "firewall")),
      ("Check backup status", ("app", "nfua-security", "--page", "backup")),
      ("Check for virus protection", ("app", "nfua-security", "--page", "antivirus"))],
     "security maintenance status protection firewall updates restore points backup encryption secure boot account "
     "firmware virus antivirus", []),
    ("tools", "System Tools", "tools", "system", ("view", "tools"),
     [("Schedule tasks", ("tool", "nfua-tasksched")), ("View event logs", ("desktop", "nfua-eventviewer"))],
     "administrative tools admin windows tools", ["admintools"]),
]

# System Tools: the shell's own admin apps; id, title, launcher name (its icon), target
TOOLS = [
    ("autoruns", "NFUA Startup", "nfua-startup", ("tool", "nfua-startup")),
    ("bench", "Performance Index", "nfua-bench", ("tool", "nfua-bench")),
    ("cleanup", "Disk Cleanup", "nfua-cleanup", ("tool", "nfua-cleanup")),
    ("compmgmt", "Computer Management", "nfua-compmgmt", ("tool", "nfua-compmgmt")),
    ("devmgr", "Device Manager", "nfua-devmgr", ("tool", "nfua-devmgr")),
    ("diskmgmt", "Disk Management", "nfua-diskmgmt", ("tool", "nfua-diskmgmt")),
    ("eventviewer", "Event Viewer", "nfua-eventviewer", ("desktop", "nfua-eventviewer")),
    ("firewall", "NFUA Firewall", "nfua-firewall", ("tool", "nfua-firewall")),
    ("regedit", "Registry Editor", "nfua-regedit", ("tool", "nfua-regedit")),
    ("resmon", "Resource Monitor", "nfua-resmon", ("tool", "nfua-resmon")),
    ("restore", "System Restore", "nfua-restore", ("tool", "nfua-restore")),
    ("services", "Services", "nfua-services", ("tool", "nfua-services")),
    ("sysinfo", "System Information", "nfua-msinfo", ("first", ("tool", "nfua-msinfo"), ("run", "--system"))),
    ("tasksched", "Task Scheduler", "nfua-tasksched", ("tool", "nfua-tasksched")),
    ("taskmgr", "Task Manager", "nfua-taskmgr", ("tool", "nfua-taskmgr")),
]

# Control Panel home (View by: Category): id, title, icon, [(link text, item id or target)]
CATEGORIES = [
    ("system", "System and Security", "cat-system",
     [("View amount of RAM and processor speed", "system"), ("Check firewall status", "firewall"),
      ("Performance Information and Tools", "perfinfo"),
      ("Backup and Restore", "backup"), ("System Tools", "tools")]),
    ("network", "Network and Internet", "cat-network", [("View network status and tasks", "network"),
                                                        ("View network connections", "netconn")]),
    ("hardware", "Hardware and Sound", "cat-hardware",
     [("Sound", "sound"), ("Mouse", "mouse"), ("Device Manager", "devmgr")]),
    ("programs", "Programs", "cat-programs", [("Uninstall a program", "programs"), ("Get programs", "installer"),
                                              ("Default Programs", "defaults")]),
    ("users", "User Accounts", "users", [("Change account type", "users"), ("Remove user accounts", "users")]),
    ("appearance", "Appearance and Personalization", "cat-appearance",
     [("Taskbar and Navigation", "taskbar"), ("File Explorer Options", "explorer"), ("Fonts", "fonts")]),
    ("clock", "Clock and Region", "cat-clock",
     [("Change date, time, or number formats", "region"), ("Date and Time", "datetime")]),
    ("ease", "Ease of Access", "cat-ease", [("Optimize visual display", "ease")]),
]

# classic Control Panel items with nothing behind them here: left out (never drawn), with the reason (the report
# lists them); named in plain words, never by another vendor's product name (H-39)
LEFT_OUT = [
    ("AutoPlay", "nothing here starts programs when a disc or a USB drive is inserted"),
    ("Drive encryption", "no drive encryption tool"),
    ("Color Management", "no colour-profile tool installed"),
    ("Credential Manager", "no keyring window installed (Seahorse is not installed)"),
    ("Devices and Printers", "no printer tool installed"),
    ("File History", "the backups are shown under Backup and Restore"),
    ("Internet Options", "no system-wide browser options"),
    ("Phone and Modem", "no modem"),
    ("Media player add-on", "not installed"),
    ("Sound card manager", "a sound card maker's own tool for another operating system; Sound covers its settings here"),
    ("Recovery", "no recovery tool (other systems are booted from the GRUB menu)"),
    ("RemoteApp and Desktop Connections", "no remote desktop"),
    ("Speech Recognition", "no speech recognition"),
    ("Storage Spaces", "no storage pools"),
    ("Sync Center", "no offline files"),
    ("Troubleshooting", "no troubleshooters"),
    ("Firewall status", "its status (ufw) needs root to read"),
    ("Work Folders", "no work folders"),
]


def item(item_id):
    for it in ITEMS:
        if it[0] == item_id:
            return it
    return None


def tool_entry(tool_id):
    for t in TOOLS:
        if t[0] == tool_id:
            return t
    return None


def desktop_exec(name):
    """The command of an installed launcher (.desktop in user or system applications), or shutil.which()."""
    return store.desktop_exec(name)


def desktop_icon(name):
    """The Icon= of an installed launcher (a file path or a theme name), or None."""
    try:
        with open(store.launcher_file(name), encoding="utf-8") as f:
            for line in f:
                if line.startswith("Icon="):
                    return line[5:].strip() or None
    except OSError:
        pass
    return None


THEME_PREFIX = "nfua-settings-cp-"        # an item's own picture in the icon theme (install.py puts it there)
CP_ICONS = os.path.join(HERE, "assets", "cpicons")


def theme_icon(icon):
    """The icon theme name of an item's picture (protocol P2, `--list-pages`): "launcher:NAME" = that app's own
    icon (its launcher's Icon= when that is a theme name, else NAME), else the Control Panel's own picture as
    install.py puts it in hicolor (nfua-settings-cp-<icon>)."""
    if icon.startswith("launcher:"):
        name = icon[len("launcher:"):]
        own = desktop_icon(name)
        return own if own and not os.path.isabs(own) else name
    return THEME_PREFIX + icon


def _hicolor_icon_file(theme_name, px=48):
    """Resolve THEME_NAME in hicolor/apps: exact px first, then larger sizes, scalable SVG, smaller sizes."""
    if not theme_name or os.path.isabs(theme_name):
        return None
    data_dirs = [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(os.pathsep) if d]
    roots = [os.path.join(store.data_home(), "icons", "hicolor")] + [
        os.path.join(d, "icons", "hicolor") for d in data_dirs
    ]
    for root in roots:
        if not os.path.isdir(root):
            continue
        sized = []
        try:
            entries = os.listdir(root)
        except OSError:
            continue
        for entry in entries:
            if "x" in entry:
                w, _, h = entry.partition("x")
                if w.isdigit() and w == h:
                    sized.append((int(w), entry))
        bigger = [entry for z, entry in sorted(sized) if z >= px]
        smaller = [entry for z, entry in sorted(sized, reverse=True) if z < px]
        for folder in bigger + (["scalable"] if "scalable" in entries else []) + smaller:
            for ext in ("png", "svg"):
                p = os.path.join(root, folder, "apps", "%s.%s" % (theme_name, ext))
                if os.path.isfile(p):
                    return p
    return None


def icon_file(icon, px=48):
    """A picture file of the item at px (for readers that cannot find the theme name yet), or None."""
    if icon.startswith("launcher:"):
        name = icon[len("launcher:"):]
        own = desktop_icon(name)
        if own and os.path.isabs(own):
            return own if os.path.isfile(own) else None
        return _hicolor_icon_file(own or name, px=px)
    f = os.path.join(CP_ICONS, "%s-%d.png" % (icon, px))
    return f if os.path.isfile(f) else None


def theme_icons():
    """{theme name: {px: file}} of every Control Panel picture install.py puts in hicolor (the items' own; the
    apps' own icons are their installers')."""
    out = {}
    for it in ITEMS:
        icon = it[2]
        if icon.startswith("launcher:"):
            continue
        files = {}
        for f in os.listdir(CP_ICONS) if os.path.isdir(CP_ICONS) else ():
            m = f[len(icon) + 1:-4] if f.startswith(icon + "-") and f.endswith(".png") else ""
            if m.isdigit():
                files[int(m)] = os.path.join(CP_ICONS, f)
        if files:
            out[THEME_PREFIX + icon] = files
    return out


def explorer():
    """The File Explorer's launcher: its new id first (nfua-explorer, rebrand phase 2b), then the old one
    (store.launcher_file tries both)."""
    return desktop_exec("nfua-explorer")


def resolve(target):
    """The command line a target starts, or None when it has nothing working behind it here.
    ("view", …) resolves to itself (a place inside the window)."""
    kind, args = target[0], list(target[1:])
    if kind == "page":
        return [PY, os.path.join(HERE, "run.py"), "--page", args[0]]
    if kind == "run":
        return [PY, os.path.join(HERE, "run.py")] + args
    if kind == "tool":
        exe = store.tool(args[0])
        return [exe] + args[1:] if exe else None
    if kind == "app":                                  # another shell app by its NEW name (nfua_common.apps)
        import wire  # noqa: F401
        from nfua_common import apps
        return apps.run_args(args[0], *args[1:])
    if kind == "desktop":
        return desktop_exec(args[0])
    if kind == "script":
        path = store.project(args[0], args[1])
        return [PY, path] if os.path.isfile(path) else None
    if kind == "folder":
        ex = explorer()
        for p in args:
            p = os.path.expanduser(p)
            if ex and os.path.isdir(p):
                return ex + [p]
        return None
    if kind == "view":
        return list(target)
    if kind == "first":
        return next((c for c in (resolve(t) for t in args) if c is not None), None)
    if kind == "folder-options":
        path = store.project("nfua-explorer", "run.py")
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                has = "--options" in f.read()          # read only: an older Explorer would open a window on it
        except OSError:
            has = False
        if has:
            return [PY, path, "--options"] + ([args[0]] if args and args[0] != "general" else [])
        return resolve(("page", "explorer"))
    return None


def shown_items():
    """The items with a working target, alphabetical, each with only its tasks that work:
    [(id, title, icon, category, command, [(task text, command)], words, names)]."""
    out = []
    for iid, title, icon, cat, target, tasks, words, names in ITEMS:
        cmd = resolve(target)
        if cmd is None:
            continue
        ok_tasks = [(t, c) for t, c in ((t, resolve(tg)) for t, tg in tasks) if c is not None]
        out.append((iid, title, icon, cat, cmd, ok_tasks, words, names))
    return sorted(out, key=lambda x: x[1].lower())


def shown_tools():
    """System Tools with a working target: [(id, title, launcher, command)]."""
    out = []
    for tid, title, launcher, target in TOOLS:
        cmd = resolve(target)
        if cmd is not None:
            out.append((tid, title, launcher, cmd))
    return sorted(out, key=lambda x: x[1].lower())


def _link_command(text, it):
    """The command of a category link: the item's own task of that text when it has one (with that task's own
    arguments, e.g. User Accounts --page manage), else the item's command (Wave B2: the links honour per-task args)."""
    for t, cmd in it[5]:
        if t == text:
            return cmd
    return it[4]


def shown_categories(items=None):
    """Categories with at least one working link: [(id, title, icon, [(text, item id, command)])]."""
    have = {x[0]: x for x in (items if items is not None else shown_items())}
    out = []
    for cid, title, icon, links in CATEGORIES:
        ok = [(text, iid, _link_command(text, have[iid])) for text, iid in links if iid in have]
        if ok:
            out.append((cid, title, icon, ok))
    return out


def find(text, items=None):
    """Search: [(item, [matching tasks])] for every item whose title, words or tasks hold all the
    words typed (a task matches by its own text; an item that matches by its name lists all its tasks)."""
    ws = [w for w in (text or "").lower().split() if w]
    if not ws:
        return []
    out = []
    for it in (items if items is not None else shown_items()):
        hay = " ".join((it[1], it[6], " ".join(it[7]))).lower()
        tasks = [t for t in it[5] if all(w in t[0].lower() for w in ws)]
        if all(w in hay for w in ws):
            out.append((it, it[5]))
        elif tasks:
            out.append((it, tasks))
    return out


def by_name(name):
    """An item or tool by its title, id or Run name (control.exe-style), case-insensitive; or None."""
    n = (name or "").strip().lower()
    if n.startswith("cpl-"):
        n = n[4:]
    for it in shown_items():
        if n in (it[0], it[1].lower()) or n in it[7]:
            return it
    return None
