"""Every icon slot of the shell: the apps' manifests (`<apps>/<app>/assets/slots.json`) plus the
library's shared slots, grouped by area, with what each one draws now.

Apps are found by folder under <apps> (`nfua_common.legacy.apps_dir()`, `$NFUA_APPS_DIR` in
tests); a folder counts once, under its new name, through `nfua_common.apps.folder` (during the
rename both an old and a new folder may exist: the one `apps.folder` picks wins). Worktrees
(`*-dev`) are left out: they are unfinished copies of the same app.
"""
import os

from nfua_common import apps as napps
from nfua_common import assets, legacy

from . import userlayer

SHARED_APP = "shared"
THIRD_PARTY = assets.ORIGINS[1]          # the manifests' origin word for an old picture to replace
# area order as shown; the apps of each area (manifest "app" names, "nfua-" left off)
AREAS = (
    ("taskbar", "Taskbar & tray", ("taskbar", "tray", "clock", "osd", "network", "notifications",
                                   "actioncenter", "clipboard", "alttab", "dictate", "voice")),
    ("start", "Start menu & search", ("startmenu", "search", "run", "keybinder")),
    ("explorer", "Explorer & desktop", ("explorer", "desktop", "filedialog", "commander", "fontmgr")),
    ("control", "Control Panel", ("power", "sound", "firewall", "sharing", "accounts", "sysprop",
                                  "devices", "programs", "cleanup")),
    ("settings", "Settings", ("settings", "studio")),
    ("frames", "Window frames & sign-in", ("frames", "cad", "lockscreen", "greeter", "edge-grab")),
    ("admin", "Administrative tools", ("services", "eventviewer", "tasksched", "compmgmt", "diskmgmt",
                                       "devmgr", "msinfo", "regedit", "resmon", "taskmgr", "startup")),
    ("apps", "Apps", ("calc", "notepad", "paint", "photoviewer", "gamemode")),
    ("other", "Other apps", ()),
    ("shared", "Shared symbols", (SHARED_APP,)),
)
AREA_TITLE = {k: t for k, t, _ in AREAS}
AREA_ORDER = [k for k, _, _ in AREAS]
APP_TITLE = {
    "taskbar": "Taskbar", "tray": "Tray", "clock": "Clock", "osd": "Volume and brightness indicator",
    "network": "Network", "actioncenter": "Notification Center", "notifications": "Notification Center",
    "clipboard": "Clipboard history", "alttab": "Task switcher", "dictate": "Dictation", "voice": "Voice commands",
    "startmenu": "Start menu", "search": "Search", "run": "Run box", "keybinder": "Keyboard shortcuts",
    "explorer": "Explorer", "desktop": "Desktop", "filedialog": "Open and Save dialog", "commander": "NFUA Commander",
    "fontmgr": "Fonts", "power": "Power Options", "sound": "Sound", "firewall": "NFUA Firewall",
    "sharing": "Folder sharing", "accounts": "User Accounts", "sysprop": "System Properties", "devices": "Devices",
    "programs": "Installed Programs", "cleanup": "Disk Cleanup", "settings": "Settings", "studio": "NFUA Studio",
    "frames": "Window frames", "cad": "Security screen", "lockscreen": "Lock screen", "greeter": "Sign-in screen",
    "services": "Services", "eventviewer": "Event Viewer", "tasksched": "Task Scheduler",
    "compmgmt": "Computer Management", "diskmgmt": "Disk Management", "devmgr": "Device Manager",
    "msinfo": "System Information", "regedit": "Registry Editor", "resmon": "Resource Monitor",
    "taskmgr": "Task Manager", "startup": "NFUA Startup", "calc": "Calculator", "notepad": "Notepad",
    "paint": "Paint", "photoviewer": "Photo Viewer", "gamemode": "Game Mode", SHARED_APP: "Shared symbols",
}

# what a slot draws now, from the lookup's step (and the manifest's origin)
STATES = ("user", "assigned", "current", "thirdparty", "fallback", "none")
STATE_TEXT = {
    "user": "Chosen by you",
    "assigned": "Assigned in the app",
    "current": "The app's own picture",
    "thirdparty": "Old third-party picture (to replace)",
    "fallback": "Free stand-in (not assigned yet)",
    "none": "Nothing drawn (not assigned yet)",
}
FILTERS = ("all", "unassigned", "fallback", "user", "thirdparty")
FILTER_TEXT = {"all": "All icons", "unassigned": "Not assigned yet", "fallback": "Using a stand-in",
               "user": "Chosen by you", "thirdparty": "Old third-party pictures"}


def short_name(app):
    a = str(app or "")
    return a[5:] if a.startswith("nfua-") else a


def area_of(app):
    a = short_name(app)
    for key, _t, members in AREAS:
        if a in members:
            return key
    return "other"


def app_title(app):
    a = short_name(app)
    return APP_TITLE.get(a) or a.replace("-", " ").replace("_", " ").capitalize()


class Source:
    """One manifest: an app's (`folder`, `new` = the app's new folder name) or the shared one."""

    def __init__(self, manifest, folder=None, new=None):
        self.manifest, self.folder, self.new = manifest, folder, new
        self.app = SHARED_APP if folder is None else short_name(manifest.app)
        self.area = area_of(self.app)
        self.title = app_title(self.app)


class Slot:
    def __init__(self, src, sid):
        self.src, self.id = src, sid
        self.data = src.manifest.slot(sid)
        self._drawn = None

    # manifest fields
    @property
    def where(self):
        return self.data.get("where") or ""

    @property
    def sizes(self):
        return sorted(set(int(z) for z in self.data.get("sizes") or [16]))

    @property
    def tint(self):
        return bool(self.data.get("tint"))

    @property
    def origin(self):
        return self.data.get("origin")

    @property
    def app(self):
        return self.src.app

    @property
    def area(self):
        return self.src.area

    def resolve(self, size=None, tint=None, environ=None):
        return userlayer.resolve(self.src.manifest, self.id, size or max(self.sizes), tint, environ)

    def choice(self, choices=None):
        choices = userlayer.user_choices() if choices is None else choices
        return choices.get(self.id)

    def drawn(self):
        """The lookup at the largest size, kept until Catalog.refresh()."""
        if self._drawn is None:
            self._drawn = self.resolve()
        return self._drawn

    def state(self, choices=None, resolved=None):
        """One of STATES for the largest size."""
        r = resolved or self.drawn()
        if r.step == "user":
            return "user"
        if r.step == "source":
            return "assigned"
        if r.step == "current":
            return "thirdparty" if self.origin == THIRD_PARTY else "current"
        if r.step == "fallback":
            return "fallback"
        return "none"

    @property
    def friendly_name(self):
        """Human-friendly label for public UI (no raw dot-slugs)."""
        tail = self.id.split(".", 1)[1] if "." in self.id else self.id
        if tail == "app":
            return self.src.title
        w = (self.where or "").split(",")[0].split("(")[0].strip()
        if w and len(w) <= 32:
            return w[0].upper() + w[1:]
        return tail.replace("-", " ").replace("_", " ").capitalize()

    def matches(self, text):
        if not text:
            return True
        hay = " ".join((self.id, self.where, self.src.title, AREA_TITLE.get(self.area, ""))).lower()
        return all(w in hay for w in text.lower().split())

    def as_dict(self, choices=None):
        r = self.drawn()
        ch = self.choice(choices)
        return {"id": self.id, "app": self.app, "app_title": self.src.title, "area": self.area,
                "area_title": AREA_TITLE[self.area], "where": self.where, "sizes": self.sizes,
                "device_sizes_200": [z * 2 for z in self.sizes], "tint": self.tint, "origin": self.origin,
                "current": self.data.get("current"), "source": self.data.get("source"),
                "fallback": self.data.get("fallback"), "user": ch, "state": self.state(resolved=r),
                "draws": {"step": r.step, "kind": r.kind, "path": r.path, "name": r.name}}


def wanted(state, flt):
    if flt in (None, "", "all"):
        return True
    if flt == "unassigned":
        return state in ("current", "thirdparty", "fallback", "none")
    if flt == "fallback":
        return state in ("fallback", "none")
    return state == flt


def manifest_folders(apps_dir=None):
    """[(folder, new name)] of every app folder under <apps> with an assets/slots.json."""
    base = apps_dir or legacy.apps_dir()
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    out, seen, seen_app = [], set(), set()
    for n in names:
        d = os.path.join(base, n)
        if n.startswith(".") or n.endswith("-dev") or not os.path.isfile(os.path.join(d, "assets", "slots.json")):
            continue
        if os.path.isfile(os.path.join(d, ".git")):
            continue                       # git worktrees (e.g. *-h12) are unfinished side copies
        new = napps.new_name(n, apps_dir=base)
        picked = napps.folder(new, apps_dir=base)
        if picked and os.path.realpath(picked) != os.path.realpath(d):
            continue                       # an old and a new folder: apps.folder decides
        if new in seen:
            continue
        try:
            import json
            with open(os.path.join(d, "assets", "slots.json"), encoding="utf-8") as fh:
                app_id = short_name(json.load(fh).get("app") or new)
        except (OSError, ValueError):
            app_id = short_name(new)
        if app_id in seen_app:
            continue
        seen.add(new)
        seen_app.add(app_id)
        out.append((d, new))
    return out


class Catalog:
    """All slots. `problems` = manifests that could not be read (shown, never fatal)."""

    def __init__(self, apps_dir=None, shared=True):
        self.sources, self.problems = [], []
        for folder, new in manifest_folders(apps_dir):
            p = os.path.join(folder, "assets", "slots.json")
            try:
                m = assets.load(p)
            except (OSError, assets.ManifestError) as e:
                self.problems.append("%s: %s" % (new, str(e).replace(p, "assets/slots.json")))
                continue
            self.sources.append(Source(m, folder, new))
        if shared:
            try:
                self.sources.append(Source(assets.shared()))
            except (OSError, assets.ManifestError) as e:
                self.problems.append("shared slots: %s" % e)
        self.slots, self.by_id = [], {}
        for src in self.sources:
            for sid in src.manifest.order:
                if sid in self.by_id:
                    if src.folder is not None:
                        self.problems.append("%s: slot id also in %s (first one kept)" % (sid, self.by_id[sid].src.title))
                    continue
                s = Slot(src, sid)
                self.slots.append(s)
                self.by_id[sid] = s
        order = {k: i for i, k in enumerate(AREA_ORDER)}
        self.slots.sort(key=lambda s: (order[s.area], s.src.title.lower(), s.src.manifest.order.index(s.id)))

    def refresh(self):
        """Forget what each slot draws (after the user's choices changed)."""
        for s in self.slots:
            s._drawn = None

    def __len__(self):
        return len(self.slots)

    def get(self, sid):
        return self.by_id.get(sid)

    def areas(self):
        """[(area key, title, [Source...])] in order, only areas that have slots."""
        out = []
        for key, title, _m in AREAS:
            srcs = sorted((s for s in self.sources if s.area == key and s.manifest.order), key=lambda s: s.title.lower())
            if srcs:
                out.append((key, title, srcs))
        return out

    def select(self, text="", flt="all", area=None, app=None, choices=None):
        out = []
        for s in self.slots:
            if area and s.area != area:
                continue
            if app and s.app != app:
                continue
            if not s.matches(text):
                continue
            if flt not in (None, "", "all") and not wanted(s.state(choices), flt):
                continue
            out.append(s)
        return out

    def chosen_in(self, area=None, app=None, choices=None):
        """Ids of the slots of AREA (or APP) the user chose an icon for."""
        choices = userlayer.user_choices() if choices is None else choices
        return [s.id for s in self.select(area=area, app=app) if s.id in choices]

    def counts(self, choices=None):
        c = {k: 0 for k in STATES}
        for s in self.slots:
            c[s.state(choices)] += 1
        c["slots"] = len(self.slots)
        c["manifests"] = len(self.sources)
        return c

    def listing(self, flt="all", app=None):
        choices = userlayer.user_choices()
        rows = [s.as_dict(choices) for s in self.select(flt=flt, app=app, choices=choices)]
        return {"file": userlayer.user_file(), "library_reads_it": userlayer.library_has_layer(),
                "problems": self.problems + userlayer.user_problems(), "counts": self.counts(choices),
                "slots": rows}
