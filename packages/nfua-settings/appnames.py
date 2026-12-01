"""The names people see for the shell's programs (brief part 3, 2026-11-20): a message, help line or lock line
that names a command (nfua-osd, ~/apps/nfua-search/searchd.py, nfua-startmenu ...) shows the program's display name
instead. Only for visible prose: the technical tooltip ("Show technical details") keeps the real commands and
paths.

    plain(text)   the text with every command / project path replaced by its display name
"""
import re

DISPLAY = {
    "nfua-accounts": "User Accounts", "nfua-actioncenter": "Notification Center", "nfua-alttab": "Alt+Tab switcher",
    "nfua-cad": "Ctrl+Alt+Del screen", "nfua-calc": "Calculator", "nfua-clipboard": "Clipboard history",
    "nfua-compmgmt": "Computer Management", "nfua-desktop": "Desktop", "nfua-devmgr": "Device Manager",
    "nfua-dictate": "Dictation", "nfua-diskmgmt": "Disk Management", "nfua-eventviewer": "Event Viewer",
    "nfua-explorer": "File Explorer", "nfua-filedialog": "Open / Save dialog", "nfua-firewall": "Firewall",
    "nfua-fontmgr": "Fonts folder", "nfua-fonts": "Font smoothing", "nfua-frames": "Window frames",
    "nfua-gamemode": "Game Mode", "nfua-greeter": "Sign-in screen", "nfua-msinfo": "System Information",
    "nfua-notepad": "Notepad", "nfua-osd": "On-screen display", "nfua-paint": "Paint",
    "nfua-photoviewer": "Photo Viewer", "nfua-power": "Power Options", "nfua-programs": "Uninstall a program",
    "nfua-regedit": "Registry Editor", "nfua-run": "Run box", "nfua-search": "Search", "nfua-services": "Services",
    "nfua-settings": "Settings", "nfua-sharing": "Folder sharing", "nfua-shell": "the shell", "nfua-sound": "Sound",
    "nfua-snip": "Snip",
    "nfua-sysprop": "System Properties", "nfua-taskbar": "Taskbar", "nfua-taskmgr": "Task Manager",
    "nfua-tasksched": "Task Scheduler", "nfua-tray": "Notification area icons", "nfua-voice": "Voice commands",
    "nfua-startmenu": "Start menu", "nfua-common": "the shared library", "nfua-sysprop-signin": "System Properties",
    "nfua-settings-lang": "Settings",
    "nfua-keys": "Start key helper", "nfua-keys-watch": "Start key helper", "nfua-scroll": "Wheel scrolling",
    "nfua-scroll-watch": "Wheel scrolling", "nfua-lockscreen": "Lock screen",
}


def _old_to_new():
    out = {}
    try:
        import wire  # noqa: F401
        from nfua_common import apps, legacy
        for kind_map in apps.table().values():
            for new, olds in kind_map.items():
                if new in DISPLAY:
                    for o in olds:
                        out[o] = new
        for new, olds in legacy.table().get("name", {}).items():
            if new in DISPLAY:
                for o in olds:
                    out[o] = new
    except Exception:
        pass
    return out


_OLD = _old_to_new()
# a project path (~/apps/nfua-search/searchd.py, <apps>/nfua-x/run.py, nfua-frames/install.sh) or a bare command
_ALL = sorted(set(DISPLAY) | set(_OLD), key=len, reverse=True)
_RX = re.compile(r"(?:(?:~|<apps>|/[\w.-]+)*/)?(?:apps/)?\b((?:%s)[\w-]*)\b"
                 r"(?:/[\w./-]*)?" % "|".join(map(re.escape, _ALL)))


def name(cmd):
    cmd = _OLD.get(cmd, cmd)
    if cmd in DISPLAY:
        return DISPLAY[cmd]
    if cmd.startswith("nfua-"):
        parts = cmd.split("-")
        for n in range(len(parts) - 1, 1, -1):
            if "-".join(parts[:n]) in DISPLAY:
                return DISPLAY["-".join(parts[:n])]
        return "a shell program"
    return "a shell program"


def plain(text):
    if not text or not isinstance(text, str):
        return text
    out = _RX.sub(lambda m: name(m.group(1)), text)
    out = re.sub(r"(\b[\w+ /]+?) \(\1\)", r"\1", out)                  # "Lock screen (Lock screen)" -> once
    return out
