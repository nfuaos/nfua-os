"""Flatpak, opt-in. Off until the user turns it on: installing the `flatpak` package is an apt job through the
root helper (the usual plan and password); Flathub is added only on the user's click (`--user`, its own
signed .flatpakrepo address shown first). Every app is installed for the user only (`--user`): no password,
nothing outside the home folder. Before Install the app's sandbox permissions are shown. Nothing updates by
itself: "Check for updates" and "Update" run only on a click (flatpak has no timer of its own here).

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


def remotes():
    """[{"name", "url"}] of the user's remotes."""
    rc, out, _e = _run(["remotes", "--user", "--columns=name,url"])
    return [{"name": n, "url": u} for n, u in _rows(out, 2)] if rc == 0 else []


def has_flathub():
    return any(r["name"] == FLATHUB for r in remotes())


def add_flathub():
    """The user's click: Flathub as a --user remote (flatpak checks the signing key in the .flatpakrepo)."""
    rc, out, err = _run(["remote-add", "--user", "--if-not-exists", FLATHUB, FLATHUB_URL], timeout=120)
    if rc != 0:
        raise Problem((err or out).strip() or "flatpak remote-add ended with code %d" % rc)
    return True


def installed():
    """[{"id", "name", "version", "origin"}] of the user's apps."""
    rc, out, _e = _run(["list", "--user", "--app", "--columns=application,name,version,origin"])
    return [{"id": a, "name": n, "version": v, "origin": o} for a, n, v, o in _rows(out, 4)] if rc == 0 else []


def search(text):
    """[{"id", "name", "summary", "version", "remote"}] (from the remotes' app data; empty text: nothing)."""
    words = text.strip()
    if not words:
        return []
    rc, out, _e = _run(["search", "--user", "--columns=application,name,description,version,remotes", "--", words])
    rows = [{"id": a, "name": n, "summary": d, "version": v, "remote": r} for a, n, d, v, r in _rows(out, 5)]
    return [r for r in rows if valid_appid(r["id"])]


def permissions(appid, remote=FLATHUB):
    """The app's sandbox permissions in plain words, from its metadata (nothing is installed)."""
    if not valid_appid(appid):
        raise Problem("not an application id")
    rc, out, err = _run(["remote-info", "--user", "--show-metadata", remote, appid], timeout=120)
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
    return _job(["install", "--user", "--noninteractive", "-y", remote, appid], on_line)


def remove(appid, on_line=None):
    if not valid_appid(appid):
        raise Problem("not an application id")
    return _job(["uninstall", "--user", "--noninteractive", "-y", appid], on_line)


def updates():
    """[{"id", "version"}] that an update would change (asks the remotes; nothing is installed)."""
    rc, out, _e = _run(["remote-ls", "--user", "--updates", "--app", "--columns=application,version"])
    return [{"id": a, "version": v} for a, v in _rows(out, 2)] if rc == 0 else []


def update(appid=None, on_line=None):
    if appid is not None and not valid_appid(appid):
        raise Problem("not an application id")
    return _job(["update", "--user", "--noninteractive", "-y"] + ([appid] if appid else []), on_line)
