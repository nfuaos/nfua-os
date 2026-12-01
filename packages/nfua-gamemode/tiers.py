"""What Game Mode does with each app: Freeze, Lower priority or Leave alone (standard library).

  freeze  the app stops (0 % CPU) and continues where it was afterwards. When the app runs alone
          in its own systemd user unit (app-<name>-N.scope ...), the unit's cgroup freezer is
          used (`systemctl --user freeze`: atomic, children made later are frozen too, the
          processes do not see a stop signal); otherwise SIGSTOP on its process tree.
  lower   the app keeps running, away from the game: its threads are limited to the last two
          CPUs of the "rest" half, and an app with its own unit gets CPUWeight=idle. Both are put
          back exactly. (nice / SCHED_IDLE are not used: without root they cannot be undone.)
  leave   untouched.

The default for an app comes from what it is: voice chat, calls, music and video players,
recorders and streaming, and downloads (desktop file Categories, else a few well-known names)
are left alone; everything else is lowered. The user's choice per app is kept in
the settings (`tiers`).
"""

import json
import os
import subprocess

FREEZE, LOWER, LEAVE = "freeze", "lower", "leave"
TIERS = (FREEZE, LOWER, LEAVE)
LABEL = {FREEZE: "Freeze", LOWER: "Lower priority", LEAVE: "Leave alone"}

# desktop file Categories meaning "this app must keep running while a game runs"
LEAVE_CATEGORIES = {
    "InstantMessaging": "voice chat / messages", "Chat": "voice chat / messages",
    "Telephony": "calls", "VideoConference": "calls",
    "Audio": "sound / music", "Music": "sound / music", "Player": "media player",
    "Recorder": "recording", "FileTransfer": "downloads", "P2P": "downloads",
}
# names (app key, WM_CLASS, desktop file id; lower case) for apps without such a desktop file
LEAVE_NAMES = {
    "discord": "voice chat / messages", "vesktop": "voice chat / messages", "webcord": "voice chat / messages",
    "teamspeak": "voice chat / messages", "ts3client": "voice chat / messages", "mumble": "voice chat / messages",
    "telegram-desktop": "voice chat / messages", "signal-desktop": "voice chat / messages",
    "zoom": "calls", "skypeforlinux": "calls",
    "spotify": "sound / music", "rhythmbox": "sound / music", "strawberry": "sound / music",
    "audacious": "sound / music", "clementine": "sound / music", "lollypop": "sound / music",
    "vlc": "media player", "mpv": "media player", "smplayer": "media player", "celluloid": "media player",
    "obs": "recording", "com.obsproject.studio": "recording", "simplescreenrecorder": "recording",
    "qbittorrent": "downloads", "transmission-gtk": "downloads", "transmission-qt": "downloads",
    "deluge": "downloads", "ktorrent": "downloads", "fragments": "downloads",
}


# ------------------------------------------------------------------ desktop files
_INDEX = {}


def _app_dirs():
    dirs = [os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "applications")]
    for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"):
        if d:
            dirs.append(os.path.join(d, "applications"))
    dirs.append("/var/lib/flatpak/exports/share/applications")
    dirs.append(os.path.expanduser("~/.local/share/flatpak/exports/share/applications"))
    return dirs


def _parse_desktop(text):
    keys = {"categories": "", "startupwmclass": "", "exec": "", "name": "", "icon": "", "nodisplay": "", "hidden": ""}
    in_main = False
    for line in text.splitlines():
        if line.startswith("["):
            in_main = line.strip() == "[Desktop Entry]"
            continue
        if in_main and "=" in line:
            k, v = line.split("=", 1)
            kl = k.strip().lower()
            if kl in keys and not keys[kl]:
                keys[kl] = v.strip()
    return keys


def _build_desktop_index():
    """Build cached Categories map and rich metadata map from all .desktop files."""
    if "map" in _INDEX and "meta" in _INDEX:
        return
    cat_map = {}
    meta_map = {}
    for d in _app_dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop"):
                continue
            try:
                with open(os.path.join(d, n), encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            keys = _parse_desktop(text)
            if keys["hidden"].lower() == "true":
                continue
            cats = {c for c in keys["categories"].split(";") if c}
            stem = n[:-8].lower()
            ids = [stem]
            if keys["startupwmclass"]:
                ids.append(keys["startupwmclass"].lower())
            prog = keys["exec"].split()[0] if keys["exec"].split() else ""
            if prog and "=" not in prog:
                bn = os.path.basename(prog).strip('"').lower()
                if bn and bn not in ("env", "sh", "bash", "python", "python3", "flatpak"):
                    ids.append(bn)
            if cats:
                for i in ids:
                    cat_map.setdefault(i, set()).update(cats)
            no_disp = keys["nodisplay"].lower() == "true"
            is_local_alias = stem.startswith("net.local.")
            score = (0 if not no_disp else 2) + (1 if is_local_alias else 0)
            info = {
                "name": keys["name"],
                "icon": keys["icon"],
                "desktop_id": n[:-8],
                "categories": cats,
                "_score": score,
            }
            if info["name"] or info["icon"]:
                for idx_pos, i in enumerate(ids):
                    # Exact stem / StartupWMClass beats Exec basename
                    prio = (score, 0 if idx_pos < 2 else 1)
                    prev = meta_map.get(i)
                    if prev is None or prio < prev["_prio"]:
                        meta_map[i] = dict(info, _prio=prio)
    _INDEX["map"] = cat_map
    _INDEX["meta"] = meta_map


def desktop_index():
    """{lower-case name: set of Categories} by StartupWMClass, file id and Exec program."""
    _build_desktop_index()
    return _INDEX["map"]


def desktop_meta():
    """{lower-case name: {"name", "icon", "desktop_id", "categories"}} from .desktop files."""
    _build_desktop_index()
    return _INDEX["meta"]


def app_meta(names):
    """Best matching {"name", "icon", "desktop_id"} across candidate identifiers."""
    meta = desktop_meta()
    for n in names:
        if not n:
            continue
        m = meta.get(n.lower())
        if m:
            return {"name": m["name"], "icon": m["icon"], "desktop_id": m["desktop_id"]}
    return {"name": "", "icon": "", "desktop_id": ""}


def category(names):
    """Why an app should be left alone ("voice chat / messages" ...), "" when it may be lowered."""
    names = [n.lower() for n in names if n]
    for n in names:
        if n in LEAVE_NAMES:
            return LEAVE_NAMES[n]
    idx = desktop_index()
    for n in names:
        for c in sorted(idx.get(n, ())):
            if c in LEAVE_CATEGORIES:
                return LEAVE_CATEGORIES[c]
    return ""


def default_tier(names):
    return LEAVE if category(names) else LOWER


def chosen_tier(app, settings):
    t = (settings.get("tiers") or {}).get(app["key"])
    return t if t in TIERS else app.get("default_tier", LOWER)


# ------------------------------------------------------------------ units (cgroups)
def _fake_cgroups():
    """Tests only: {pid: cgroup path} from $NFUA_GAMEMODE_FAKE_CGROUPS. With a test root and
    no such file there are no units at all."""
    if not os.environ.get("NFUA_GAMEMODE_TEST_ROOT"):
        return None
    path = os.environ.get("NFUA_GAMEMODE_FAKE_CGROUPS")
    if not path:
        return {}                 # a test never sees (and so never freezes) a real unit
    try:
        with open(path) as f:
            return {int(k): v for k, v in json.load(f).items()}
    except (OSError, ValueError):
        return {}


def cgroup_of(pid):
    fake = _fake_cgroups()
    if fake is not None:
        return fake.get(pid, "")
    try:
        with open("/proc/%d/cgroup" % pid) as f:
            for line in f:
                if line.startswith("0::"):
                    return line[3:].strip()
    except OSError:
        pass
    return ""


def unit_of(pid, uid=None):
    """The user unit (app-x-1.scope / x.service) a process runs in under the user's own
    manager, or "" (session scope, the manager itself, another place)."""
    uid = os.getuid() if uid is None else uid
    cg = cgroup_of(pid)
    mark = "/user@%d.service/" % uid
    if mark not in cg:
        return ""
    last = cg.rstrip("/").rsplit("/", 1)[-1]
    if not last.endswith((".scope", ".service")) or last in ("init.scope",):
        return ""
    if "/app.slice/" not in cg and "/background.slice/" not in cg:
        return ""
    return last


def own_unit(app_pids, all_pids):
    """The unit holding exactly this app: every app pid in one unit, and nothing else of the
    user in it. "" otherwise (then only SIGSTOP / affinity are used)."""
    units = {unit_of(p) for p in app_pids}
    if len(units) != 1:
        return ""
    unit = units.pop()
    if not unit:
        return ""
    if any(unit_of(p) == unit for p in all_pids if p not in app_pids):
        return ""
    return unit


def systemctl(*args):
    try:
        r = subprocess.run(["systemctl", "--user"] + list(args), capture_output=True, text=True, timeout=15)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def freeze_unit(unit):
    return systemctl("freeze", unit)[0] == 0


def thaw_unit(unit):
    return systemctl("thaw", unit)[0] == 0


def weight_of(unit):
    rc, out = systemctl("show", "-p", "CPUWeight", "--value", unit)
    return out if rc == 0 else None


def set_weight(unit, value):
    """CPUWeight for this boot only (--runtime); "" = back to "not set"."""
    return systemctl("set-property", "--runtime", unit, "CPUWeight=" + (value or ""))[0] == 0
