"""Flatpak, opt-in. Off until the user turns it on: installing the `flatpak` package is an apt job through the
root helper (the usual plan and password); Flathub is added only on the user's click (`--user`, its own
signed .flatpakrepo address shown first) or preconfigured at `--system` scope. Queries check both `--user`
and `--system` remotes/installs so apps work regardless of remote scope. Before Install the app's sandbox
permissions are shown. Nothing updates by itself: "Check for updates" and "Update" run only on a click
(flatpak has no timer of its own here).

Programs installed this way appear in the menu after the next sign-in (flatpak adds its folder to
XDG_DATA_DIRS at sign-in)."""

import configparser
import os
import re
import subprocess

FLATHUB = "flathub"
FLATHUB_URL = "https://dl.flathub.org/repo/flathub.flatpakrepo"
_APPID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+){2,}$")


class Problem(Exception):
    pass


def valid_appid(a):
    return isinstance(a, str) and len(a) < 256 and bool(_APPID.match(a))


def _env():
    try:
        from nfua_common import scale
        e = scale.child_env()
    except Exception:
        from nfua_common import automation
        e = {k: v for k, v in os.environ.items() if not automation.is_marker(k)}
    e["LC_ALL"] = "C"
    return e


def _run(args, timeout=300):
    try:
        r = subprocess.run(["flatpak"] + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, timeout=timeout, env=_env())
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", "flatpak is not installed"
    except subprocess.TimeoutExpired:
        return 124, "", "flatpak did not answer in time"


def available():
    """True when the flatpak command works."""
    return _run(["--version"], timeout=20)[0] == 0


def _rows(text, n):
    out = []
    for line in text.splitlines():
        parts = line.split("\t")
        if len(parts) >= n and parts[0]:
            out.append([p.strip() for p in parts[:n]])
    return out


def _remotes_for(scope):
    rc, out, _e = _run(["remotes", "--" + scope, "--columns=name,url"])
    return [{"name": n, "url": u} for n, u in _rows(out, 2)] if rc == 0 else []


def remotes(scope=None):
    """[{"name", "url"}] of the user's and system's remotes."""
    if scope in ("user", "system"):
        return _remotes_for(scope)
    out, seen = [], set()
    for sc in ("user", "system"):
        for r in _remotes_for(sc):
            key = (r["name"], r["url"])
            if key not in seen:
                seen.add(key)
                out.append(r)
    return out


def has_flathub(rems=None):
    rems = remotes() if rems is None else rems
    return any(r["name"] == FLATHUB or "flathub.org" in r.get("url", "") for r in rems)


def _remote_scope(remote=FLATHUB):
    """Prefer --user when `remote` is configured there, else --system if configured there."""
    for sc in ("user", "system"):
        if any(r["name"] == remote for r in _remotes_for(sc)):
            return sc
    return "user"


def add_flathub():
    """The user's click: Flathub as a --user remote (flatpak checks the signing key in the .flatpakrepo)."""
    rc, out, err = _run(["remote-add", "--user", "--if-not-exists", FLATHUB, FLATHUB_URL], timeout=120)
    if rc != 0:
        raise Problem((err or out).strip() or "flatpak remote-add ended with code %d" % rc)
    return True


def _installed_for(scope):
    rc, out, _e = _run(["list", "--" + scope, "--app", "--columns=application,name,version,origin"])
    return [{"id": a, "name": n, "version": v, "origin": o} for a, n, v, o in _rows(out, 4)] if rc == 0 else []


def installed(scope=None):
    """[{"id", "name", "version", "origin"}] of installed apps (both --user and --system)."""
    if scope in ("user", "system"):
        return _installed_for(scope)
    out, seen = [], set()
    for sc in ("user", "system"):
        for r in _installed_for(sc):
            if r["id"] not in seen:
                seen.add(r["id"])
                out.append(r)
    return out


def _installed_scope(appid):
    for sc in ("user", "system"):
        if any(r["id"] == appid for r in _installed_for(sc)):
            return sc
    return "user"


def search(text):
    """[{"id", "name", "summary", "version", "remote"}] (from --user and --system remotes; empty text: nothing)."""
    words = text.strip()
    if not words:
        return []
    out, seen = [], set()
    for sc in ("user", "system"):
        rc, raw, _e = _run(["search", "--" + sc, "--columns=application,name,description,version,remotes", "--", words])
        if rc != 0:
            continue
        for a, n, d, v, r in _rows(raw, 5):
            if valid_appid(a) and a not in seen:
                seen.add(a)
                out.append({"id": a, "name": n, "summary": d, "version": v, "remote": r})
    return out


def permissions(appid, remote=FLATHUB):
    """The app's sandbox permissions in plain words, from its metadata (nothing is installed)."""
    if not valid_appid(appid):
        raise Problem("not an application id")
    sc = _remote_scope(remote)
    rc, out, err = _run(["remote-info", "--" + sc, "--show-metadata", remote, appid], timeout=120)
    if rc != 0 and sc == "user" and any(r["name"] == remote for r in _remotes_for("system")):
        rc, out, err = _run(["remote-info", "--system", "--show-metadata", remote, appid], timeout=120)
    if rc != 0:
        raise Problem((err or out).strip() or "flatpak remote-info ended with code %d" % rc)
    meta = out[out.find("["):] if "[" in out else ""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read_string(meta)
    except configparser.Error:
        return []
    words = []
    if cp.has_section("Context"):
        c = cp["Context"]
        shared = c.get("shared", "")
        if "network" in shared:
            words.append("Internet and local network")
        sockets = c.get("sockets", "")
        if "x11" in sockets or "wayland" in sockets:
            words.append("shows windows")
        if "pulseaudio" in sockets:
            words.append("sound and microphone")
        if "system-bus" in sockets or "session-bus" in sockets:
            words.append("talks to every program on the bus (weak sandbox)")
        devices = c.get("devices", "")
        if "all" in devices:
            words.append("every device (cameras, game pads, USB)")
        elif "dri" in devices:
            words.append("the graphics card")
        for f in [x for x in c.get("filesystems", "").split(";") if x]:
            words.append({"home": "your whole home folder", "host": "every file on this PC",
                          "host-os": "the system's own files", "xdg-download": "your Downloads folder",
                          "xdg-documents": "your Documents folder", "xdg-pictures": "your Pictures folder",
                          "xdg-videos": "your Videos folder", "xdg-music": "your Music folder"}.get(
                f.rstrip(":rwo").rstrip(":"), "files: " + f))
    return words or ["no extra permissions (it only sees its own sandbox)"]


def _job(args, on_line=None, timeout=7200):
    p = subprocess.Popen(["flatpak"] + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=_env())
    tail = []
    for line in p.stdout:
        line = line.rstrip("\n")
        tail.append(line)
        del tail[:-60]
        if on_line:
            on_line(line)
    try:
        rc = p.wait(timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = 124
    return {"ok": rc == 0, "rc": rc, "tail": tail}


def install(appid, remote=FLATHUB, on_line=None):
    if not valid_appid(appid):
        raise Problem("not an application id")
    return _job(["install", "--" + _remote_scope(remote), "--noninteractive", "-y", remote, appid], on_line)


def remove(appid, on_line=None):
    if not valid_appid(appid):
        raise Problem("not an application id")
    return _job(["uninstall", "--" + _installed_scope(appid), "--noninteractive", "-y", appid], on_line)


def updates():
    """[{"id", "version"}] that an update would change (asks --user and --system remotes; nothing is installed)."""
    out, seen = [], set()
    for sc in ("user", "system"):
        rc, raw, _e = _run(["remote-ls", "--" + sc, "--updates", "--app", "--columns=application,version"])
        if rc != 0:
            continue
        for a, v in _rows(raw, 2):
            if a not in seen:
                seen.add(a)
                out.append({"id": a, "version": v})
    return out


def update(appid=None, on_line=None):
    if appid is not None:
        if not valid_appid(appid):
            raise Problem("not an application id")
        return _job(["update", "--" + _installed_scope(appid), "--noninteractive", "-y", appid], on_line)
    scopes = [sc for sc in ("user", "system") if _installed_for(sc)] or ["user"]
    tail = []
    ok = True
    last_rc = 0
    for sc in scopes:
        res = _job(["update", "--" + sc, "--noninteractive", "-y"], on_line)
        tail.extend(res.get("tail") or ())
        if not res["ok"]:
            ok = False
            last_rc = res["rc"]
    return {"ok": ok, "rc": 0 if ok else last_rc, "tail": tail[-60:]}
