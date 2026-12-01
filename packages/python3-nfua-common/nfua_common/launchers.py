"""Launcher icons that follow the user's icon choices (0.2.12).

Window icons and in-app slots follow icons.json (assets.resolve, user layer first), but the
launcher icons are hicolor files each app's install.py wrote once: menus, taskbar pins and
.desktop files read those. This module renders an app's launcher slot (`<app>.app`, resolved
exactly like the app resolves it) into those files, so a look applied in NFUA Studio reaches
the Start menu and the pins.

    from nfua_common import assets
    assets.install_launcher_icon("calc", "nfua-calc")         # one app: its slot -> hicolor files
    assets.refresh_launcher_icons()                           # every app found (see "Which apps")
    assets.undo_launcher_icons()                              # the files as they were before

    python3 -m nfua_common.assets --refresh-launchers [APP...] [--plan] [--json]
    python3 -m nfua_common.assets --undo-launchers [APP...] [--plan] [--json]

Every call returns {"changed": N, ...} and the CLI prints "changed: N": callers reload what
caches QIcons (the Start menu's reload command) only when N > 0. There is no watcher: callers
call it after an icon deploy or after a look is applied.

Rules:
  * User space only: $XDG_DATA_HOME/icons/hicolor (~/.local/share/icons/hicolor). Never /usr, /etc.
  * It never picks a picture: it renders what `Manifest.resolve(slot, size)` gives (the user's
    icons.json, else the manifest's source / current). A slot that resolves to no picture FILE
    (a glyph or theme fallback, nothing found, a tinted picture) is named and skipped; the
    installed file stays. Nothing is drawn blank.
  * Sizes: the sizes the app installed (the NxN, NxN@2 folders that hold its name now; @2 =
    2N pixels); `install_launcher_icon(..., sizes=)` for a first install. An exact-size PNG is
    copied byte for byte; another size is scaled (Qt, offscreen, no screen needed).
  * scalable/apps/<name>.svg: written when the resolved picture is an SVG, and kept in step
    (the same picture's SVG beside its sized PNGs) where the app installed one. An installed
    SVG when the picture has no SVG is removed (backed up): it would win over the new PNGs at
    sizes without a PNG.
  * A sized picture (name_256.png) is used at each size through its own size file beside it
    (name_48.png, or the set's png-full/), as the apps install them: the format of that one
    icon, never another icon.
  * A file is written only when its bytes change. The first time a file is replaced or
    removed, what was there is kept in the state folder ($XDG_STATE_HOME/nfua/launcher-icons:
    state.json + backup/), and `undo` puts it back while the file is still the one written
    here. The app's own installer record (<config>/<app>/install-state.json) is kept in step,
    so the app's own --undo still removes its icons.
  * The icon cache is refreshed (gtk-update-icon-cache) only when something changed.

Which apps (refresh without names): every project folder under <apps> (legacy.apps_dir())
with an assets/slots.json that has the slot "<app>.app", and for it the icon names that are
installed in hicolor now among: the names an install_launcher_icon call recorded, else the
folder name, its new name and old names (the shell's legacy table), nfua-<app>, <app>. A name not installed is left alone
(the app's install.py puts it there first). Worktrees ("-dev" folders) are not apps.
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys

HICOLOR_DIR = re.compile(r"^(\d+)x\1(@2)?$")
APP_SUFFIX = ".app"
STATE_FORMAT = 1


# ----------------------------------------------------------------------------- places
def _home():
    return os.path.expanduser("~")


def data_home():
    return os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local", "share")


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(_home(), ".config")


def hicolor():
    return os.path.join(data_home(), "icons", "hicolor")


def state_folder():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(_home(), ".local", "state")
    return os.path.join(base, "nfua", "launcher-icons")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def png_size(data):
    """(width, height) of PNG bytes, or None."""
    if not data or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def _pixels(folder):
    m = HICOLOR_DIR.match(folder)
    return int(m.group(1)) * (2 if m.group(2) else 1) if m else None


def installed(name):
    """{hicolor folder: path} of the files that hold icon NAME now (NxN, NxN@2, scalable)."""
    root, out = hicolor(), {}
    try:
        folders = sorted(os.listdir(root))
    except OSError:
        return out
    for d in folders:
        if _pixels(d):
            p = os.path.join(root, d, "apps", name + ".png")
        elif d == "scalable":
            p = os.path.join(root, d, "apps", name + ".svg")
        else:
            continue
        if os.path.isfile(p):
            out[d] = p
    return out


# ----------------------------------------------------------------------------- state (undo)
def _state_file():
    return os.path.join(state_folder(), "state.json")


def load_state():
    try:
        with open(_state_file(), encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict) and st.get("format") == STATE_FORMAT:
            st.setdefault("files", {})
            st.setdefault("names", {})
            return st
    except (OSError, ValueError):
        pass
    return {"format": STATE_FORMAT, "files": {}, "names": {}}


def _atomic(path, data, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.islink(path):
        os.unlink(path)
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def save_state(st):
    _atomic(_state_file(), json.dumps(st, indent=1, sort_keys=True).encode("utf-8"))


def _remember(st, path, old):
    """Keep what is at PATH (bytes OLD or None) the first time this module touches it."""
    if path in st["files"]:
        return
    if old is None:
        st["files"][path] = {"before": {"kind": "absent"}}
        return
    sha = _sha(old)
    keep = os.path.join(state_folder(), "backup", sha + os.path.splitext(path)[1])
    if not os.path.isfile(keep):
        _atomic(keep, old)
    st["files"][path] = {"before": {"kind": "file", "sha": sha, "backup": keep}}


def _retag(path, old, new):
    """Keep an app installer's record of PATH in step: where it named OLD's bytes as its own, it
    now names NEW's (None = the file is gone). Only records that owned the old bytes change."""
    if old is None:
        return
    root = config_home()
    try:
        apps = sorted(os.listdir(root))
    except OSError:
        return
    want = _sha(old)
    for a in apps:
        sf = os.path.join(root, a, "install-state.json")
        try:
            with open(sf, encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        files = rec.get("files") if isinstance(rec, dict) else None
        if not isinstance(files, dict) or not isinstance(files.get(path), dict) or files[path].get("ours") != want:
            continue
        if new is None:
            files[path]["ours"] = "removed-by:nfua_common.launchers"
        else:
            files[path]["ours"] = _sha(new)
        _atomic(sf, json.dumps(rec, indent=1).encode("utf-8"))


# ----------------------------------------------------------------------------- rendering
_app = None


def _qt():
    global _app
    from PyQt6.QtGui import QGuiApplication
    if QGuiApplication.instance() is None:
        _app = QGuiApplication(["nfua-launchers", "-platform", "offscreen"])


_SIZED = re.compile(r"^(.+?)[_-](\d+)\.png$")


def sized(path, px):
    """The same picture's own PX file when PATH is one size of a sized set (name_256.png ->
    name_48.png beside it, or the set's png-full/ layout): the format of that one icon only."""
    m = _SIZED.match(os.path.basename(path))
    if not m or int(m.group(2)) == px:
        return path
    from nfua_common import assets
    folder, name = os.path.dirname(path), m.group(1)
    for c in (os.path.join(folder, "%s_%d.png" % (name, px)), os.path.join(folder, "%s-%d.png" % (name, px))):
        if os.path.isfile(c):
            return c
    if os.path.basename(folder) in ("png-full", "png-256", "png-32"):
        hit = assets.find_in_source(os.path.join(os.path.dirname(folder), name), px)
        if hit and png_size(_read(hit)) == (px, px):
            return hit
    return path


def svg_of(path):
    """The same picture's SVG beside a sized PNG (name_256.png -> name.svg, or the set's svg/)."""
    if path.endswith(".svg"):
        return path
    m = _SIZED.match(os.path.basename(path))
    if not m:
        return None
    folder, name = os.path.dirname(path), m.group(1)
    for c in (os.path.join(folder, name + ".svg"), os.path.join(os.path.dirname(folder), "svg", name + ".svg")):
        if os.path.isfile(c):
            return c
    return None


def render(path, px):
    """PNG bytes of the picture at PATH, PX x PX: an exact-size PNG as it is, else scaled
    (aspect kept, centred, transparent around). None when it cannot be read."""
    data = _read(path)
    if data is None:
        return None
    if png_size(data) == (px, px):
        return data
    _qt()
    from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt
    from PyQt6.QtGui import QImage, QImageReader, QPainter
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf, b"svg" if path.endswith(".svg") else b"")
    nat = reader.size()
    if nat.isValid() and nat.width() > 0 and nat.height() > 0:
        k = min(px / nat.width(), px / nat.height())
        reader.setScaledSize(QSize(max(1, round(nat.width() * k)), max(1, round(nat.height() * k))))
    img = reader.read()
    if img.isNull():
        return None
    if img.width() > px or img.height() > px or (img.width() != px and img.height() != px):
        img = img.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out = QImage(px, px, QImage.Format.Format_ARGB32)
    out.fill(0)
    p = QPainter(out)
    p.drawImage((px - img.width()) // 2, (px - img.height()) // 2, img)
    p.end()
    ob = QBuffer()
    ob.open(QIODevice.OpenModeFlag.WriteOnly)
    out.save(ob, "PNG")
    return bytes(ob.data())


# ----------------------------------------------------------------------------- which apps
def _apps_dir():
    from nfua_common import legacy
    return legacy.apps_dir()


def manifests():
    """[(folder, Manifest)] of the project folders that have a launcher slot "<app>.app"."""
    from nfua_common import assets
    root, out = _apps_dir(), []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for n in names:
        if n.endswith("-dev") or n.startswith("."):
            continue
        p = os.path.join(root, n, "assets", "slots.json")
        if not os.path.isfile(p):
            continue
        try:
            m = assets.load(p)
        except (OSError, ValueError):
            continue
        if m.app + APP_SUFFIX in m:
            out.append((os.path.join(root, n), m))
    return out


def candidates(folder, m):
    """Icon names an app's launcher may carry (see the module text), in order."""
    from nfua_common import apps
    base = os.path.basename(folder)
    new = apps.new_name(base)
    out = []
    for n in [base] + apps.names(new, "folder") + apps.names(new, "command") + ["nfua-" + m.app, m.app]:
        if n and n not in out:
            out.append(n)
    return out


def _find(app, found):
    """(folder, Manifest) for APP: its app name, slot, folder name, or an icon name."""
    a = app[:-len(APP_SUFFIX)] if app.endswith(APP_SUFFIX) else app
    for folder, m in found:
        if a in (m.app, os.path.basename(folder)) or a in candidates(folder, m):
            return folder, m
    return None


def targets(apps=None):
    """[(icon name, slot, Manifest)] to refresh, and [problems]."""
    found, st = manifests(), load_state()
    from nfua_common import assets
    out, bad, seen = [], [], set()
    for name, rec in sorted(st["names"].items()):        # recorded by install_launcher_icon
        try:
            m = assets.load(rec["manifest"])
        except (OSError, ValueError, KeyError):
            bad.append("%s: its manifest %s is gone: left as installed" % (name, rec.get("manifest")))
            continue
        out.append((name, rec["slot"], m, os.path.dirname(os.path.dirname(rec["manifest"]))))
        seen.add(name)
    for folder, m in found:
        for name in candidates(folder, m):
            if name not in seen and installed(name):
                out.append((name, m.app + APP_SUFFIX, m, folder))
                seen.add(name)
    if apps:
        want, keep = list(apps), []
        for app in want:
            hit = _find(app, found)
            sel = [t for t in out if t[0] == app or (hit and t[3] == hit[0])]
            if not sel:
                bad.append("%s: no installed launcher icon of that app found" % app)
            keep += [t for t in sel if t not in keep]
        out = keep
    return [t[:3] for t in out], bad


# ----------------------------------------------------------------------------- plan / apply
def plan_icon(name, slot, m, sizes=None):
    """{"write": [(path, bytes)], "remove": [path], "skip": [(where, why)]} for icon NAME."""
    now = installed(name)
    folders = [d for d in now if d != "scalable"]
    if sizes:
        folders = sorted(set(folders) | {"%dx%d" % (z, z) for z in sizes}, key=lambda d: (_pixels(d) or 0, d))
    res = {"write": [], "remove": [], "skip": []}
    if not folders:
        res["skip"].append((name, "no installed sizes and none given"))
        return res
    root, svg, picked_svg = hicolor(), None, False
    for d in folders:
        px = _pixels(d)
        r = m.resolve(slot, px)
        path = os.path.join(root, d, "apps", name + ".png")
        if r.kind != "file":
            res["skip"].append((path, "%s resolves to %s (%s): no picture file" % (slot, r.kind, r.step or "nothing")))
            continue
        if r.tint:
            res["skip"].append((path, "%s is a tinted picture (recoloured at paint time)" % slot))
            continue
        pic = sized(r.path, px)
        data = render(pic, px)
        if data is None:
            res["skip"].append((path, "%s: picture %s could not be read" % (slot, pic)))
            continue
        res["write"].append((path, data))
        svg = svg_of(r.path) or svg
        picked_svg = picked_svg or r.path.endswith(".svg")
    sp = os.path.join(root, "scalable", "apps", name + ".svg")
    if svg and ("scalable" in now or picked_svg):      # the app installed one, or the picture IS an SVG
        res["write"].append((sp, _read(svg)))
    elif "scalable" in now and res["write"]:
        res["remove"].append(sp)
    return res


def _refresh_cache():
    try:
        subprocess.run(["gtk-update-icon-cache", "-f", "-t", "-q", hicolor()], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def apply(plans, plan_only=False):
    """Write / remove what PLANS ([(name, plan)]) say; only changed bytes. Returns the result."""
    st = load_state()
    res = {"changed": 0, "written": [], "removed": [], "unchanged": 0, "skipped": [], "plan": plan_only}
    for name, p in plans:
        res["skipped"] += [{"icon": name, "where": w, "why": y} for w, y in p["skip"]]
        for path, data in p["write"]:
            old = _read(path)
            if old == data:
                res["unchanged"] += 1
                continue
            res["changed"] += 1
            res["written"].append(path)
            if plan_only:
                continue
            _remember(st, path, old)
            _atomic(path, data)
            st["files"][path]["ours"] = _sha(data)
            _retag(path, old, data)
        for path in p["remove"]:
            old = _read(path)
            if old is None:
                continue
            res["changed"] += 1
            res["removed"].append(path)
            if plan_only:
                continue
            _remember(st, path, old)
            os.unlink(path)
            st["files"][path]["ours"] = "absent"
            _retag(path, old, None)
    if res["changed"] and not plan_only:
        save_state(st)
        _refresh_cache()
    return res


def install_launcher_icon(app_or_slot, icon_name, manifest=None, sizes=None, plan=False):
    """Render APP's launcher slot into hicolor as ICON_NAME (at the installed sizes plus SIZES)
    and remember the pair for later refreshes. APP: "taskmgr", "taskmgr.app" or the folder
    name; MANIFEST: a slots.json path when the app is not under <apps>."""
    from nfua_common import assets
    if manifest:
        m = assets.load(manifest)
        mpath = m.path
    else:
        hit = _find(app_or_slot, manifests())
        if not hit:
            return {"changed": 0, "written": [], "removed": [], "unchanged": 0, "plan": plan,
                    "skipped": [{"icon": icon_name, "where": app_or_slot, "why": "no app with a launcher slot of that name"}]}
        m, mpath = hit[1], hit[1].path
    slot = app_or_slot if app_or_slot in m else m.app + APP_SUFFIX
    res = apply([(icon_name, plan_icon(icon_name, slot, m, sizes))], plan)
    if not plan:
        st = load_state()
        if st["names"].get(icon_name) != {"slot": slot, "manifest": mpath}:
            st["names"][icon_name] = {"slot": slot, "manifest": mpath}
            save_state(st)
    res["icons"] = [icon_name]
    return res


def refresh_launcher_icons(apps=None, plan=False):
    """Every found app's launcher icons (or only APPS) brought in line with icons.json."""
    tg, bad = targets(apps)
    res = apply([(name, plan_icon(name, slot, m)) for name, slot, m in tg], plan)
    res["icons"] = [t[0] for t in tg]
    res["problems"] = bad
    return res


def undo_launcher_icons(apps=None, plan=False):
    """Put back what was there before this module first wrote (only files still as written here)."""
    st = load_state()
    res = {"changed": 0, "restored": [], "left": [], "plan": plan}
    names = None
    if apps:
        names = set(apps)
        found = manifests()
        for a in apps:
            hit = _find(a, found)
            if hit:
                names.update(candidates(*hit))
    for path, rec in sorted(st["files"].items()):
        name = os.path.splitext(os.path.basename(path))[0]
        if names is not None and name not in names:
            continue
        cur = _read(path)
        ours = rec.get("ours")
        if not ((ours == "absent" and cur is None) or (cur is not None and _sha(cur) == ours)):
            res["left"].append({"path": path, "why": "changed since it was written here: left as it is"})
            continue
        before = rec["before"]
        res["changed"] += 1
        res["restored"].append(path)
        if plan:
            continue
        if before["kind"] == "file":
            data = _read(before["backup"])
            if data is None or _sha(data) != before["sha"]:
                res["changed"] -= 1
                res["restored"].pop()
                res["left"].append({"path": path, "why": "its backup is missing: left as it is"})
                continue
            _atomic(path, data)
            if cur is not None:
                _retag(path, cur, data)
        elif cur is not None:
            os.unlink(path)
            _retag(path, cur, None)
        del st["files"][path]
    if not plan and res["changed"]:
        if names is None:
            st["names"] = {}
        save_state(st)
        _refresh_cache()
    return res


def main(argv):
    """CLI: --refresh-launchers / --undo-launchers [APP...] [--plan] [--json]."""
    flags = {a for a in argv if a.startswith("--")}
    apps = [a for a in argv if not a.startswith("--")] or None
    plan, as_json = "--plan" in flags, "--json" in flags
    if "--undo-launchers" in flags:
        res = undo_launcher_icons(apps, plan)
    else:
        res = refresh_launcher_icons(apps, plan)
    if as_json:
        print(json.dumps(res, indent=1))
    else:
        verb = "would change" if plan else "changed"
        for key, word in (("written", "write"), ("removed", "remove"), ("restored", "restore")):
            for p in res.get(key, []):
                print("%s %s" % ("would " + word if plan else key, p))
        for s in res.get("skipped", []):
            print("skipped %s: %s" % (s["where"], s["why"]))
        for s in res.get("left", []):
            print("left %s: %s" % (s["path"], s["why"]))
        for s in res.get("problems", []):
            print("problem: %s" % s, file=sys.stderr)
        print("%s: %d" % (verb, res["changed"]))
    return 1 if res.get("problems") and not res["changed"] and not res.get("icons") else 0
