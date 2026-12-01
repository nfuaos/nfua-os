"""Automatic restore points. Standard library only; run as root by the helper's command modes:

    --apt-hook        apt's DPkg::Pre-Install-Pkgs (protocol version 3 on stdin): a point before dpkg changes
                      anything, at most one per rate_minutes. NEVER fails apt: it always exits 0.
    --auto-point TYPE DESCRIPTION   another NFUA helper (Device Manager, ...) asks for a point first
    --scheduled       nfua-restore-scheduled.timer (daily / weekly, only when the user chose a schedule)

Labels from the caller's environment (App Installer and the Settings Update page set them on apt-get):
NFUA_RESTORE_TYPE (Install, Update, Driver, Settings), NFUA_RESTORE_DESCRIPTION, NFUA_RESTORE_SKIP=1 (the
caller made its own point just before)."""

import json
import os
import re
import stat
import subprocess

from nfua_restore import config, engine, names

DRIVER_RE = re.compile(r"^(nvidia-|libnvidia-|linux-modules-nvidia|linux-image-|linux-modules-|"
                       r"linux-generic|linux-signed|firmware-|linux-firmware|xserver-xorg-video-|mesa-)")
PERIOD = {"daily": 86400, "weekly": 7 * 86400}


def parse_hook_input(text):
    """[(package, old, new, action)] from apt's Pre-Install-Pkgs protocol (version 2 or 3); action is
    install, upgrade, downgrade, reinstall, remove or configure."""
    lines = text.splitlines()
    out = []
    if not lines or not lines[0].startswith("VERSION "):
        for l in lines:                                      # version 1: plain .deb file names
            if l.endswith(".deb"):
                out.append((os.path.basename(l).split("_")[0], "-", "?", "install"))
        return out
    try:
        start = lines.index("") + 1
    except ValueError:
        return out
    for l in lines[start:]:
        f = l.split()
        if len(f) == 5:
            name, old, cmp_, new, act = f
        elif len(f) == 9:
            name, old, _oa, _om, cmp_, new, _na, _nm, act = f
        else:
            continue
        if act == "**CONFIGURE**":
            kind = "configure"
        elif act == "**REMOVE**":
            kind = "remove"
        elif old == "-":
            kind = "install"
        elif cmp_ == "<":
            kind = "upgrade"
        elif cmp_ == ">":
            kind = "downgrade"
        else:
            kind = "reinstall"
        out.append((name, old, new, kind))
    return out


def _names(items, n=3):
    items = sorted(set(items))
    if len(items) <= n:
        return ", ".join(items)
    return "%s and %d more" % (", ".join(items[:n]), len(items) - n)


def label(actions, env):
    """(type, description) of a point before these package actions."""
    t = env.get("NFUA_RESTORE_TYPE", "")
    d = env.get("NFUA_RESTORE_DESCRIPTION", "")
    real = [a for a in actions if a[3] != "configure"]
    if t not in names.AUTOMATIC or t in ("Undo", "Scheduled"):
        t = "Driver" if any(DRIVER_RE.match(a[0]) for a in real) else (
            "Update" if real and all(a[3] == "upgrade" for a in real) else "Install")
    if not d:
        by = {}
        for a in real:
            by.setdefault(a[3], []).append(a[0])
        parts = []
        for kind, verb in (("install", "installing"), ("upgrade", "updating"), ("downgrade", "downgrading"),
                           ("remove", "removing"), ("reinstall", "reinstalling")):
            if kind in by:
                parts.append("%s %s" % (verb, _names(by[kind])))
        d = "Before " + "; ".join(parts) if parts else "Before package changes"
    try:
        d = names.clean_description(d)
    except names.Invalid:
        d = "Before package changes"
    return t, d


def recent_automatic(eng, minutes):
    """The newest automatic point younger than `minutes`, or None."""
    if minutes <= 0:
        return None
    now = eng.ctx.now()
    for m in reversed(eng.points()):
        if m.get("type") in names.AUTOMATIC and now - m.get("time", 0) < minutes * 60:
            return m
    return None


def skip_reason(ctx, cfg, env):
    if not cfg.get("enabled"):
        return "system protection is off"
    if not cfg.get("auto_before_changes"):
        return "automatic points before changes are off"
    if env.get("NFUA_RESTORE_SKIP") == "1":
        return "the caller made its own restore point"
    if os.path.exists(os.path.join(ctx.p(names.STATE_DIR), "running.json")):
        return "a restore is running"
    return None


def make(ctx, ptype, description, env=None, log=print, progress=None, rate=True):
    """One automatic point now (lock, protection, rate limit). Returns (meta or None, why)."""
    env = ctx.env if env is None else env
    cfg = config.load(ctx.root)
    why = skip_reason(ctx, cfg, env)
    if why:
        return None, why
    eng = engine.engine_for(ctx, cfg)
    try:
        with engine.Lock(ctx):
            r = recent_automatic(eng, int(cfg["rate_minutes"])) if rate else None
            if r:
                return None, "a restore point was made %d minutes ago (%s)" % (
                    (ctx.now() - r["time"]) // 60, r["id"])
            meta = eng.create(description, ptype, progress=progress, log=log)
            return meta, None
    except engine.Failure as e:
        return None, "%s: %s" % (e.kind, e.message)


def apt_hook(ctx, stdin_text, log=print):
    actions = parse_hook_input(stdin_text)
    if not [a for a in actions if a[3] != "configure"]:
        return None, "nothing is installed, updated or removed"
    why = skip_reason(ctx, config.load(ctx.root), ctx.env)
    if why:
        return None, why                                  # silent: protection off is the normal case
    t, d = label(actions, ctx.env)
    log("NFUA OS: making a restore point (%s) before the package changes. This can take a few minutes..." % t)
    meta, why = make(ctx, t, d, log=log)
    if meta:
        log("NFUA OS: restore point %s made: %s" % (meta["id"], d))
    else:
        log("NFUA OS: no restore point made: %s" % why)
    return meta, why


def scheduled(ctx, log=print):
    cfg = config.load(ctx.root)
    if cfg.get("schedule") not in PERIOD:
        return None, "no schedule chosen"
    if not cfg.get("enabled"):
        return None, "system protection is off"
    if gamemode_on(ctx):
        return None, "Game Mode is on"
    eng = engine.engine_for(ctx, cfg)
    pts = eng.points()
    if pts and ctx.now() - pts[-1].get("time", 0) < PERIOD[cfg["schedule"]] * 0.9:
        return None, "the newest point is recent enough (%s)" % pts[-1]["id"]
    try:
        with engine.Lock(ctx):
            return eng.create("Scheduled restore point", "Scheduled", log=log), None
    except engine.Failure as e:
        return None, "%s: %s" % (e.kind, e.message)


STATE_MAX = 4096                     # Game Mode's state.json is a few hundred bytes


def active_seat_uid(ctx):
    """The uid of the active session on seat0 (logind, through loginctl), or None (no seat, no logind,
    no answer within 5 s)."""
    def ask(args):
        try:
            r = ctx.run(["loginctl"] + args + ["--value"], capture_output=True, text=True, timeout=5,
                        stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            return ""
        return r.stdout.strip() if r.returncode == 0 else ""
    session = ask(["show-seat", "seat0", "--property=ActiveSession"])
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", session):
        return None
    uid = ask(["show-session", session, "--property=User"])
    return int(uid) if re.fullmatch(r"\d{1,10}", uid) else None


def read_user_state(ctx, uid, rel=("nfua", "gamemode", "state.json"), limit=STATE_MAX):
    """The parsed JSON at /run/user/<uid>/<rel>, read as root without trusting the user's folder (H-13):
    every step is opened with O_NOFOLLOW (no symlink anywhere below /run/user/<uid>), the file with
    O_NONBLOCK (a FIFO cannot hang the timer) and must be a regular file owned by `uid` and at most `limit`
    bytes (no /dev/zero, no huge file). None when anything is off."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    fds = []
    try:
        fd = os.open(ctx.p("/run/user/%d" % uid), flags | os.O_DIRECTORY)
        fds.append(fd)
        if os.fstat(fd).st_uid != uid:
            return None
        for name in rel[:-1]:
            fd = os.open(name, flags | os.O_DIRECTORY, dir_fd=fd)
            fds.append(fd)
        fd = os.open(rel[-1], flags | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=fd)
        fds.append(fd)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or st.st_size > limit:
            return None
        data = os.read(fd, limit + 1)
        if len(data) > limit:
            return None
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        for f in fds:
            os.close(f)


def gamemode_on(ctx):
    """True when the user of the active session on seat0 has Game Mode on. Only that user counts: another
    local user (a second log-in, ssh) cannot hold back the scheduled points; no seat = no suppression."""
    uid = active_seat_uid(ctx)
    if uid is None:
        return False
    st = read_user_state(ctx, uid)
    return isinstance(st, dict) and st.get("on") is True
