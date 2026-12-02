"""The Steam library, read only: installed games, play time, last played, launch options, the
compatibility tool (Proton) chosen and last used, the prefix, the cover pictures, and the
user's non-Steam shortcuts. Never writes, locks or touches a file of Steam's.

Where (first that exists): $NFUA_GAMES_STEAM_ROOT (tests: a stand-in tree), ~/.steam/steam,
~/.steam/root, ~/.local/share/Steam, the Flatpak's folder.
"""
import glob
import os
import re

from . import vdf

ACCOUNT_BASE = 76561197960265728          # steamid64 - this = the userdata folder number

# Steam's own runtimes and tools: installed like games, never shown as games
TOOL_IDS = {"228980", "1070560", "1391110", "1628350", "4183110", "1493710", "4628710", "3086180",
            "1826330", "1580130", "1887720", "2180100", "2348590", "2805730", "961940", "1054830",
            "1113280", "1245040", "1420170", "858280", "930400", "996510", "250820", "1161040"}
TOOL_NAME = re.compile(r"^(Proton\b|Steam Linux Runtime|Steamworks Common|SteamVR|Steam Audio)", re.I)

COVER_NAMES = {   # kind: file names in Steam's cache, best first
    "portrait": ("library_600x900_2x.jpg", "library_600x900.jpg", "library_capsule_2x.jpg", "library_capsule.jpg"),
    "header": ("library_header_2x.jpg", "library_header.jpg", "header.jpg"),
    "hero": ("library_hero_2x.jpg", "library_hero.jpg"),
    "logo": ("logo_2x.png", "logo.png"),
}
GRID_SUFFIX = {"portrait": ("p",), "header": ("",), "hero": ("_hero",), "logo": ("_logo",)}


STEAM_ROOTS = (
    ".steam/steam",
    ".steam/root",
    ".steam/debian-installation",
    ".local/share/Steam",
    ".var/app/com.valvesoftware.Steam/.local/share/Steam",
)


def roots(environ=None):
    env = os.environ if environ is None else environ
    given = env.get("NFUA_GAMES_STEAM_ROOT")
    if given is not None:
        return [os.path.realpath(p) for p in given.split(os.pathsep) if p and os.path.isdir(p)]
    home = env.get("HOME") or os.path.expanduser("~")
    out = []
    for p in STEAM_ROOTS:
        d = os.path.join(home, p)
        if os.path.isfile(os.path.join(d, "steamapps", "libraryfolders.vdf")) or \
                os.path.isdir(os.path.join(d, "steamapps")):
            r = os.path.realpath(d)
            if r not in out:
                out.append(r)
    return out


def root(environ=None):
    r = roots(environ)
    return r[0] if r else None


def libraries(sroot):
    """[{path, label, available, apps: [ids listed for it]}]; Steam's own folder first."""
    data = vdf.load(os.path.join(sroot, "steamapps", "libraryfolders.vdf"))
    lf = vdf.get(data, "libraryfolders", default={}) or {}
    out = []
    seen = set()
    for k in sorted((k for k in lf if isinstance(lf[k], dict)), key=lambda x: (not x.isdigit(), int(x) if x.isdigit() else 0)):
        e = lf[k]
        p = e.get("path")
        if not p:
            continue
        rp = os.path.realpath(p)
        if rp in seen:
            continue
        seen.add(rp)
        apps = vdf.get(e, "apps", default={}) or {}
        out.append({"path": p, "label": e.get("label", ""), "available": os.path.isdir(os.path.join(p, "steamapps")),
                    "apps": sorted(apps.keys(), key=lambda x: int(x) if x.isdigit() else 0)})
    rs = os.path.realpath(sroot)
    if rs not in seen:
        out.insert(0, {"path": sroot, "label": "", "available": True, "apps": []})
    return out


def is_tool(appid, name):
    return str(appid) in TOOL_IDS or bool(TOOL_NAME.match(name or ""))


def current_user(sroot):
    """The userdata folder of the account that signed in last (loginusers.vdf MostRecent),
    else the one whose localconfig.vdf changed last; None when there is none."""
    ud = os.path.join(sroot, "userdata")
    users = vdf.get(vdf.load(os.path.join(sroot, "config", "loginusers.vdf")), "users", default={}) or {}
    best = None
    for sid, info in users.items():
        if not (isinstance(info, dict) and sid.isdigit()):
            continue
        acc = str(int(sid) - ACCOUNT_BASE)
        if not os.path.isdir(os.path.join(ud, acc)):
            continue
        rank = (vdf.get(info, "MostRecent") == "1", int(vdf.get(info, "Timestamp", default="0") or 0))
        if best is None or rank > best[0]:
            best = (rank, acc)
    if best:
        return os.path.join(ud, best[1])
    cands = []
    for d in glob.glob(os.path.join(ud, "*")):
        f = os.path.join(d, "config", "localconfig.vdf")
        if os.path.basename(d).isdigit() and os.path.basename(d) != "0" and os.path.isfile(f):
            cands.append((os.path.getmtime(f), d))
    return max(cands)[1] if cands else None


def user_apps(userdir):
    """{appid: {"playtime": minutes, "playtime_2wks": minutes, "last_played": unix, "launch_options": str}}
    from the user's localconfig.vdf. Only these fields are kept; the rest of the file (sign-in
    tickets and the like) is dropped at once and never logged."""
    if not userdir:
        return {}
    data = vdf.load(os.path.join(userdir, "config", "localconfig.vdf"))
    apps = vdf.get(data, "UserLocalConfigStore", "Software", "Valve", "Steam", "apps", default={}) or {}
    out = {}
    for aid, a in apps.items():
        if not isinstance(a, dict):
            continue
        out[aid] = {"playtime": _int(vdf.get(a, "Playtime")), "playtime_2wks": _int(vdf.get(a, "Playtime2wks")),
                    "last_played": _int(vdf.get(a, "LastPlayed")),
                    "launch_options": vdf.get(a, "LaunchOptions", default="") or ""}
    del data
    return out


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def compat_mapping(sroot):
    """{appid or "0": tool folder name}; "0" = the tool for every other title that needs Proton."""
    data = vdf.load(os.path.join(sroot, "config", "config.vdf"))
    m = vdf.get(data, "InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping", default={}) or {}
    out = {}
    for aid, e in m.items():
        if isinstance(e, dict) and vdf.get(e, "name"):
            out[aid] = vdf.get(e, "name")
    return out


def compat_tools(sroot, libs=None):
    """{internal name: {"name": shown name, "path": folder, "kind": "custom" | "steam"}}: the
    Proton builds in compatibilitytools.d (GE-Proton ...) and Steam's own Proton installs."""
    out = {}
    dirs = [os.path.join(sroot, "compatibilitytools.d")]
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(d, "*", "compatibilitytool.vdf"))):
            folder = os.path.dirname(f)
            ct = vdf.get(vdf.load(f), "compatibilitytools", "compat_tools", default={}) or {}
            for internal, e in ct.items():
                if isinstance(e, dict):
                    shown = vdf.get(e, "display_name", default=internal) or internal
                    out[internal] = {"name": re.sub(r"-x86_64$", "", shown),
                                     "path": folder, "kind": "custom"}
    for lib in libs or libraries(sroot):
        for p in sorted(glob.glob(os.path.join(lib["path"], "steamapps", "common", "Proton*"))):
            if os.path.isfile(os.path.join(p, "proton")):
                name = os.path.basename(p)
                internal = _steam_tool_id(name)
                out.setdefault(internal, {"name": name, "path": p, "kind": "steam"})
    return out


def _steam_tool_id(folder_name):
    """Steam's internal names of its own Proton builds ("Proton 11.0" -> proton_11,
    "Proton - Experimental" -> proton_experimental)."""
    n = folder_name.lower()
    if "experimental" in n:
        return "proton_experimental"
    m = re.match(r"proton (\d+)(?:\.(\d+))?", n)
    if m:
        major, minor = int(m.group(1)), int(m.group(2) or 0)
        return "proton_%d" % major if major >= 7 or minor == 0 else "proton_%d%d" % (major, minor)
    return n.replace(" ", "_")


def last_tool(compat_dir):
    """The tool a game's prefix was last run with, from Proton's config_info (its second line is
    a path inside the tool: .../compatibilitytools.d/<tool>/files/... or .../common/<tool>/files/...)."""
    try:
        with open(os.path.join(compat_dir, "config_info"), encoding="utf-8", errors="replace") as f:
            lines = f.read(4096).splitlines()
    except OSError:
        return None
    version = lines[0].strip() if lines else ""
    folder = None
    for line in lines[1:]:
        m = re.search(r"/(?:compatibilitytools\.d|common)/([^/]+)/files/", line)
        if m:
            folder = m.group(1)
            break
    return {"version": version, "folder": folder}


def covers(sroot, appid, userdir=None):
    """{kind: path} for portrait / header / hero / logo / icon: the user's own Steam grid
    pictures first, then Steam's picture cache (new layout with hashed subfolders and the old
    flat one)."""
    out = {}
    if userdir:
        grid = os.path.join(userdir, "config", "grid")
        for kind, sufs in GRID_SUFFIX.items():
            for suf in sufs:
                for ext in ("png", "jpg", "jpeg", "webp"):
                    p = os.path.join(grid, "%s%s.%s" % (appid, suf, ext))
                    if os.path.isfile(p):
                        out.setdefault(kind, p)
    cache = os.path.join(sroot, "appcache", "librarycache")
    d = os.path.join(cache, str(appid))
    found = {}
    if os.path.isdir(d):
        for dirpath, _dirs, files in os.walk(d):
            for f in files:
                found.setdefault(f, os.path.join(dirpath, f))
            if dirpath.count(os.sep) - d.count(os.sep) >= 2:
                _dirs[:] = []
    for kind, names in COVER_NAMES.items():
        if kind in out:
            continue
        for n in names:
            if n in found:
                out[kind] = found[n]
                break
            flat = os.path.join(cache, "%s_%s" % (appid, n))
            if os.path.isfile(flat):
                out[kind] = flat
                break
    icons = sorted(p for f, p in found.items() if re.fullmatch(r"[0-9a-f]{40}\.jpg", f) and os.path.dirname(p) == d)
    if icons:
        out["icon"] = icons[0]
    elif os.path.isfile(os.path.join(cache, "%s_icon.jpg" % appid)):
        out["icon"] = os.path.join(cache, "%s_icon.jpg" % appid)
    return out


def manifests(lib_path):
    """[AppState dicts] of one library folder."""
    out = []
    for f in sorted(glob.glob(os.path.join(lib_path, "steamapps", "appmanifest_*.acf"))):
        st = vdf.get(vdf.load(f), "AppState")
        if isinstance(st, dict) and st.get("appid"):
            out.append(st)
    return out


def games(environ=None):
    """Every installed Steam game (tools left out), as plain dicts (see library.GAME_FIELDS)."""
    sroot = root(environ)
    if not sroot:
        return []
    libs = libraries(sroot)
    user = current_user(sroot)
    uapps = user_apps(user)
    mapping = compat_mapping(sroot)
    tools = compat_tools(sroot, libs)
    out = []
    seen = set()
    for lib in libs:
        if not lib["available"]:
            for aid in lib["apps"]:
                if aid in seen or aid in TOOL_IDS:
                    continue
                seen.add(aid)
                u = uapps.get(aid, {})
                out.append(_game(sroot, user, lib, {"appid": aid, "name": "", "installdir": ""}, u, mapping, tools,
                                 offline=True))
            continue
        for st in manifests(lib["path"]):
            aid = str(st.get("appid"))
            if aid in seen or is_tool(aid, st.get("name", "")):
                continue
            seen.add(aid)
            out.append(_game(sroot, user, lib, st, uapps.get(aid, {}), mapping, tools))
    for g in shortcuts(sroot, user):
        out.append(g)
    info = appinfo_apps(sroot)
    for g in out:
        a = info.get(g.get("appid") or "")
        if a:
            g["oslist"] = a["oslist"]
            g["exes"] = a.get("exes") or []
            if g["name"].startswith("Steam game ") and a["name"]:
                g["name"], g["sort_name"] = a["name"], _sort_name(a["name"])
    local = owned_local(sroot, user, uapps, mapping, tools, info, seen)
    out += local
    out += owned_web(sroot, user, uapps, mapping, tools, info, seen | {g["appid"] for g in local}, local)
    for g in out:
        if g.get("installed") is False and not g["covers"].get("portrait"):
            from . import webapi
            c = webapi.cover_path(g["appid"])
            if os.path.isfile(c):
                g["covers"]["portrait"] = c
    return out


def owned_web(sroot, user, uapps, mapping, tools, info, known, local):
    """Games from the cached Web API list (only when the user connected the Steam library) that
    this PC does not know: added as not installed; the local ones get the API's play time."""
    from . import webapi
    cached = webapi.cached_owned()
    if not cached:
        return []
    by_id = {g["appid"]: g for g in local}
    out = []
    for x in cached["games"]:
        aid = x.get("appid")
        if not aid:
            continue
        if aid in by_id:
            g = by_id[aid]
            g["playtime"] = max(g["playtime"], x.get("playtime", 0))
            g["last_played"] = max(g["last_played"], x.get("last_played", 0))
            continue
        if aid in known or is_tool(aid, x.get("name", "")):
            continue
        a = info.get(aid) or {}                 # Steam's own owned-games list: every entry is shown
        name = x.get("name") or a.get("name") or ("Steam game %s" % aid)
        g = _not_installed(sroot, user, aid, name, dict((uapps or {}).get(aid) or {}, playtime=x.get("playtime", 0),
                                                        last_played=x.get("last_played", 0)), mapping, tools)
        g["oslist"] = a.get("oslist", "")
        g["origin"] = "web"
        g["assets"] = a.get("assets") or {}
        out.append(g)
    return out


def appinfo_apps(sroot):
    from . import appinfo
    return appinfo.load(os.path.join(sroot, "appcache", "appinfo.vdf"))


GAME_TYPES = ("game",)


def owned_local(sroot, user, uapps, mapping, tools, info, installed_ids):
    """Steam games this PC knows that are not installed: the account's apps (localconfig.vdf) that
    Steam's app cache (appinfo.vdf) names as a game. No network."""
    out = []
    for aid, u in sorted(uapps.items()):
        a = info.get(aid)
        if not a or a["type"] not in GAME_TYPES or aid in installed_ids or is_tool(aid, a["name"]) or not a["name"]:
            continue
        g = _not_installed(sroot, user, aid, a["name"], u, mapping, tools)
        g["oslist"] = a["oslist"]
        g["origin"] = "local"
        g["assets"] = a.get("assets") or {}
        out.append(g)
    return out


def _not_installed(sroot, user, aid, name, u, mapping, tools):
    chosen = mapping.get(aid)
    return {
        "id": "steam:" + aid, "source": "steam", "appid": aid, "name": name, "sort_name": _sort_name(name),
        "folder": "", "library": "", "library_label": "", "available": False, "installed": False,
        "installing": False, "progress": None, "updating": False, "size": 0, "updated": 0,
        "playtime": (u or {}).get("playtime", 0), "playtime_2wks": (u or {}).get("playtime_2wks", 0),
        "last_played": (u or {}).get("last_played", 0), "launch_options": (u or {}).get("launch_options", ""),
        "tool": _tool_label(chosen, tools) if chosen else "", "tool_why": "chosen for this game" if chosen else "",
        "tool_internal": chosen or "", "tool_last": "", "tool_last_version": "", "compat": "", "prefix": "",
        "covers": covers(sroot, aid, user), "launch": ["steam", "steam://rungameid/%s" % aid],
        "sandboxed": False, "fixes": [], "owned": True,
    }


def _tool_label(internal, tools):
    t = tools.get(internal)
    return t["name"] if t else internal


def _game(sroot, user, lib, st, u, mapping, tools, offline=False):
    aid = str(st.get("appid"))
    compat = os.path.join(lib["path"], "steamapps", "compatdata", aid)
    pfx = os.path.join(compat, "pfx")
    has_pfx = os.path.isdir(pfx)
    chosen = mapping.get(aid)
    last = last_tool(compat) if has_pfx else None
    if chosen:
        tool, tool_why = _tool_label(chosen, tools), "chosen for this game"
    elif has_pfx and mapping.get("0"):
        tool, tool_why = _tool_label(mapping["0"], tools), "Steam's default for other titles"
    elif has_pfx:
        tool, tool_why = "Proton", "Steam's default"
    elif os.path.isdir(compat):
        tool, tool_why = "", "native"
    else:
        tool, tool_why = "", "not started yet"
    flags = _int(st.get("StateFlags"))
    name = st.get("name") or ("Steam game %s" % aid)
    install = os.path.join(lib["path"], "steamapps", "common", st.get("installdir", "")) if st.get("installdir") else ""
    return {
        "id": "steam:" + aid, "source": "steam", "appid": aid, "name": name,
        "sort_name": _sort_name(name),
        "folder": install, "library": lib["path"], "library_label": lib["label"],
        "available": not offline and bool(install) and os.path.isdir(install),
        "installed": (flags & 4) == 4 or offline,
        "installing": not offline and (flags & 4) != 4 and _int(st.get("BytesToDownload")) > 0,
        "progress": (min(1.0, _int(st.get("BytesDownloaded")) / float(_int(st.get("BytesToDownload"))))
                     if _int(st.get("BytesToDownload")) > 0 and (flags & 4) != 4 else None),
        "owned": True,
        "updating": bool(flags & (2 | 1024 | 1048576)) if not offline else False,
        "size": _int(st.get("SizeOnDisk")), "updated": _int(st.get("LastUpdated")),
        "playtime": u.get("playtime", 0), "playtime_2wks": u.get("playtime_2wks", 0),
        "last_played": u.get("last_played", 0) or _int(st.get("LastPlayed")),
        "launch_options": u.get("launch_options", ""),
        "tool": tool, "tool_why": tool_why, "tool_internal": chosen or (mapping.get("0") if has_pfx else ""),
        "tool_last": (last or {}).get("folder") or "", "tool_last_version": (last or {}).get("version") or "",
        "compat": compat if os.path.isdir(compat) else "", "prefix": pfx if has_pfx else "",
        "covers": covers(sroot, aid, user),
        "launch": ["steam", "steam://rungameid/%s" % aid],
        "sandboxed": False, "fixes": [],
    }


def _sort_name(name):
    n = re.sub(r"[®™©℠]", "", name).strip().lower()
    return re.sub(r"^(the|a|an)\s+", "", n)


def shortcut_id(appid):
    """The 64-bit game id Steam's rungameid takes for a non-Steam shortcut."""
    return (int(appid) & 0xFFFFFFFF) << 32 | 0x02000000


def shortcuts(sroot, user):
    """The user's non-Steam games added to Steam (shortcuts.vdf)."""
    if not user:
        return []
    data = vdf.load_binary(os.path.join(user, "config", "shortcuts.vdf"))
    sc = vdf.get(data, "shortcuts", default={}) or {}
    out = []
    for _k, e in sorted(sc.items(), key=lambda kv: kv[0]):
        if not isinstance(e, dict):
            continue
        name = vdf.get(e, "AppName") or vdf.get(e, "appname") or ""
        exe = (vdf.get(e, "Exe") or "").strip('"')
        if not name or not exe:
            continue
        aid = vdf.get(e, "appid")
        aid = str(int(aid) & 0xFFFFFFFF) if isinstance(aid, int) else ""
        start = (vdf.get(e, "StartDir") or "").strip('"')
        cov = covers(sroot, aid, user) if aid else {}
        icon = vdf.get(e, "icon") or ""
        if icon and os.path.isfile(icon.strip('"')):
            cov.setdefault("icon", icon.strip('"'))
        out.append({
            "id": "shortcut:" + (aid or _slug(name)), "source": "shortcut", "appid": aid, "name": name,
            "sort_name": _sort_name(name), "folder": start, "library": "", "library_label": "",
            "available": os.path.exists(exe), "installed": True, "updating": False, "size": 0, "updated": 0,
            "playtime": 0, "playtime_2wks": 0, "last_played": _int(vdf.get(e, "LastPlayTime")),
            "launch_options": vdf.get(e, "LaunchOptions") or "",
            "tool": "", "tool_why": "", "tool_internal": "", "tool_last": "", "tool_last_version": "",
            "compat": "", "prefix": "", "covers": cov,
            "launch": ["steam", "steam://rungameid/%d" % shortcut_id(aid)] if aid else [exe],
            "sandboxed": False, "fixes": [],
        })
    return out


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "game"


def running_appid_pids(appid=None, proc="/proc"):
    """{appid: [pid, ...]} of Steam games running now (or [pid, ...] when appid is given)."""
    out = {}
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return [] if appid is not None else out
    uid = os.getuid()
    marker = os.environ.get("NFUA_GAMES_APPID_MARKER", "").encode()    # tests: only their own stand-in games
    want = str(appid) if appid is not None else None
    for p in pids:
        try:
            if os.stat(os.path.join(proc, p)).st_uid != uid:
                continue
            with open(os.path.join(proc, p, "cmdline"), "rb") as f:
                cmd = f.read(8192)
        except OSError:
            continue
        if b"AppId=" not in cmd or (marker and marker not in cmd):
            continue
        for part in cmd.split(b"\0"):
            if part.startswith(b"AppId="):
                v = part[6:].decode("ascii", "replace")
                if v.isdigit() and (want is None or v == want):
                    out.setdefault(v, []).append(int(p))
    return out.get(want, []) if want is not None else out


ACTIVE_DOWNLOAD_FLAGS = 256 | 1024 | 262144 | 524288 | 1048576 | 2097152 | 4194304
UPDATE_PAUSED_FLAG = 512
UNINSTALLING_FLAG = 2048


def active_downloads(sroot=None, environ=None):
    """[(appid, name), ...] for Steam apps currently downloading, installing, or updating."""
    sroot = sroot if sroot is not None else root(environ)
    if not sroot:
        return []
    out = []
    seen = set()
    for lib in libraries(sroot):
        if not lib["available"]:
            continue
        for st in manifests(lib["path"]):
            aid = str(st.get("appid") or "")
            if not aid or aid in seen:
                continue
            flags = _int(st.get("StateFlags"))
            if flags & (UPDATE_PAUSED_FLAG | UNINSTALLING_FLAG):
                continue
            downloading = bool(flags & ACTIVE_DOWNLOAD_FLAGS)
            if not downloading and (flags & 4) != 4:
                b_tot = _int(st.get("BytesToDownload"))
                b_done = _int(st.get("BytesDownloaded"))
                if b_tot > 0 and b_done < b_tot:
                    downloading = True
            if downloading:
                seen.add(aid)
                out.append((aid, st.get("name") or ("Steam app %s" % aid)))
    return out


def running_appids(proc="/proc"):
    """App ids of Steam games running now (Steam's reaper carries `AppId=<id>` on its command line)."""
    return set(running_appid_pids(proc=proc))


def steam_pids(proc="/proc"):
    """Pids of this user's Steam client processes (comm "steam"; $NFUA_GAMES_STEAM_COMM in tests)."""
    want = os.environ.get("NFUA_GAMES_STEAM_COMM") or "steam"
    out = []
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return out
    uid = os.getuid()
    for p in pids:
        try:
            if os.stat(os.path.join(proc, p)).st_uid != uid:
                continue
            with open(os.path.join(proc, p, "comm")) as f:
                if f.read().strip() != want:
                    continue
            with open(os.path.join(proc, p, "stat")) as f:
                if f.read().rsplit(")", 1)[-1].split()[0] in ("Z", "X"):
                    continue                     # ended, not reaped yet
            out.append(int(p))
        except (OSError, IndexError):
            continue
    return out


def steam_running(proc="/proc"):
    return bool(steam_pids(proc))
