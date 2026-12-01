"""The restore point console: what the boot menu entry "NFUA OS: restore points" starts on the first text
screen (nfua-restore-console.target), for when the desktop does not start. Standard library only (root).

It lists the points, schedules one for the next start (typed "yes"; the boot step then makes an undo point
and restores), can cancel a scheduled restore, and starts the desktop, restarts or powers off. It never
restores under a running system and never offers a shell. When one or more unlocked administrator accounts
exist, PAM authentication is required before listing points or scheduling/cancelling a restore."""

import ctypes
import ctypes.util
import errno
import getpass
import os
import time

from nfua_restore import boot, engine, names, packages

TITLE = "NFUA OS: restore points"
PAM_SUCCESS = 0
PAM_PROMPT_ECHO_OFF = 1
PAM_PROMPT_ECHO_ON = 2
PAM_CONV_ERR = 19
ADMIN_GROUPS = ("sudo", "wheel")
BAD_SHELLS = ("nologin", "false")
MAX_AUTH_ATTEMPTS = 3


def when(m):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(m.get("time", 0))) if m.get("time") else m.get("id", "")


def _read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(), None
    except OSError as e:
        return None, e.errno


def unlocked_admins(ctx):
    """Active administrator usernames (members of sudo/wheel or uid 0, active shell, uid >= 1000 or 0,
    and an unlocked password in /etc/shadow). Fails closed if /etc/shadow is unreadable (non-ENOENT)."""
    group_text, _ = _read_text(ctx.p("/etc/group"))
    passwd_text, _ = _read_text(ctx.p("/etc/passwd"))
    admin_gids = set()
    members = []
    if group_text:
        for line in group_text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(":")
            if len(parts) < 4 or parts[0] not in ADMIN_GROUPS:
                continue
            try:
                admin_gids.add(int(parts[2]))
            except ValueError:
                pass
            for name in parts[3].split(","):
                name = name.strip()
                if name and name not in members:
                    members.append(name)
    users = {}
    if passwd_text:
        for line in passwd_text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(":")
            if len(parts) < 7:
                continue
            try:
                uid, gid = int(parts[2]), int(parts[3])
            except ValueError:
                continue
            users[parts[0]] = (uid, gid, parts[6].strip())
    raw_candidates = list(members)
    for name, (uid, gid, _shell) in users.items():
        if (uid == 0 or gid in admin_gids) and name not in raw_candidates:
            raw_candidates.append(name)
    candidates = []
    for name in raw_candidates:
        info = users.get(name)
        if info is None:
            continue
        uid, _gid, shell = info
        if uid != 0 and uid < 1000:
            continue
        if not shell or os.path.basename(shell) in BAD_SHELLS:
            continue
        candidates.append(name)
    if not candidates:
        return []
    shadow_text, err = _read_text(ctx.p("/etc/shadow"))
    if shadow_text is None:
        return [] if err == errno.ENOENT else candidates
    hashes = {}
    for line in shadow_text.splitlines():
        parts = line.split(":")
        if len(parts) >= 2 and parts[0]:
            hashes[parts[0]] = parts[1]
    return [u for u in candidates if (pw := hashes.get(u, "")) and not pw.startswith(("!", "*"))]


class _PamMessage(ctypes.Structure):
    _fields_ = [("msg_style", ctypes.c_int), ("msg", ctypes.c_char_p)]


class _PamResponse(ctypes.Structure):
    _fields_ = [("resp", ctypes.c_void_p), ("resp_retcode", ctypes.c_int)]


_CONV_FUNC = ctypes.CFUNCTYPE(
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.POINTER(_PamMessage)),
    ctypes.POINTER(ctypes.POINTER(_PamResponse)),
    ctypes.c_void_p,
)


class _PamConv(ctypes.Structure):
    _fields_ = [("conv", _CONV_FUNC), ("appdata_ptr", ctypes.c_void_p)]


def _pam_service():
    for name in ("nfua-restore", "sudo", "common-auth", "login"):
        if os.path.exists(os.path.join("/etc/pam.d", name)):
            return name
    return "nfua-restore"


def pam_authenticate(username, password, service=None, pam_lib="libpam.so.0"):
    """Authenticate `username` + `password` via libpam.so.0. Fails closed on any error."""
    if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
        return False
    if "\x00" in username or "\x00" in password:
        return False
    try:
        user_b = username.encode("utf-8")
        pw_b = password.encode("utf-8")
        svc_b = (service or _pam_service()).encode("utf-8")
    except UnicodeEncodeError:
        return False
    try:
        libpam = ctypes.CDLL(pam_lib)
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6")
        libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
        libc.calloc.restype = ctypes.c_void_p
        libc.strdup.argtypes = [ctypes.c_char_p]
        libc.strdup.restype = ctypes.c_void_p
        libc.free.argtypes = [ctypes.c_void_p]
        libc.free.restype = None
        libpam.pam_start.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                     ctypes.POINTER(_PamConv), ctypes.POINTER(ctypes.c_void_p)]
        libpam.pam_start.restype = ctypes.c_int
        libpam.pam_authenticate.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libpam.pam_authenticate.restype = ctypes.c_int
        libpam.pam_acct_mgmt.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libpam.pam_acct_mgmt.restype = ctypes.c_int
        libpam.pam_end.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libpam.pam_end.restype = ctypes.c_int
    except (OSError, AttributeError):
        return False

    def conv(num_msg, msg, resp, _appdata):
        if num_msg <= 0:
            return PAM_CONV_ERR
        arr_ptr = libc.calloc(num_msg, ctypes.sizeof(_PamResponse))
        if not arr_ptr:
            return PAM_CONV_ERR
        arr = ctypes.cast(arr_ptr, ctypes.POINTER(_PamResponse))
        for i in range(num_msg):
            style = msg[i].contents.msg_style
            if style in (PAM_PROMPT_ECHO_OFF, PAM_PROMPT_ECHO_ON):
                dup = libc.strdup(pw_b)
                if not dup:
                    for j in range(i):
                        if arr[j].resp:
                            libc.free(arr[j].resp)
                    libc.free(arr_ptr)
                    return PAM_CONV_ERR
                arr[i].resp = dup
                arr[i].resp_retcode = 0
        resp[0] = arr
        return PAM_SUCCESS

    cfunc = _CONV_FUNC(conv)
    pc = _PamConv(cfunc, None)
    pamh = ctypes.c_void_p()
    rc = libpam.pam_start(svc_b, user_b, ctypes.byref(pc), ctypes.byref(pamh))
    if rc != PAM_SUCCESS:
        return False
    try:
        rc = libpam.pam_authenticate(pamh, 0)
        if rc != PAM_SUCCESS:
            return False
        rc = libpam.pam_acct_mgmt(pamh, 0)
        return rc == PAM_SUCCESS
    finally:
        if pamh.value:
            libpam.pam_end(pamh, rc)


def _authenticate(admins, inp, out, pw_inp, auth_fn):
    out("")
    out(TITLE)
    out("=" * len(TITLE))
    out("Administrator sign-in is required to restore or cancel.")
    auth = auth_fn or pam_authenticate
    get_pw = pw_inp or getpass.getpass
    default = admins[0] if len(admins) == 1 else ""
    prompt = "Username [%s]: " % default if default else "Username: "
    for _ in range(MAX_AUTH_ATTEMPTS):
        try:
            raw_user = inp(prompt)
            user = raw_user.strip() or default
            password = get_pw("Password: ")
        except EOFError:
            return "eof"
        if user in admins and bool(password) and bool(auth(user, password)):
            return True
        out("Authentication failed.")
    out("Too many failed attempts. Only desktop, restart, and power off are available.")
    return False


def _safe_exit_loop(ctx, inp, out):
    while True:
        out("")
        out(TITLE)
        out("=" * len(TITLE))
        out("d = start the desktop, r = restart, p = power off")
        try:
            a = inp("> ").strip().lower()
        except EOFError:
            ctx.run(["systemctl", "--no-block", "isolate", "graphical.target"])
            return "eof"
        if a == "d":
            ctx.run(["systemctl", "--no-block", "isolate", "graphical.target"])
            return "desktop"
        if a == "r":
            ctx.run(["systemctl", "reboot"])
            return "reboot"
        if a == "p":
            ctx.run(["systemctl", "poweroff"])
            return "poweroff"
        out("Not a choice: %s" % a)


def run(ctx, inp=input, out=print, now=False, pw_inp=None, auth_fn=None):
    """The menu loop. Returns what it did: desktop, reboot, poweroff, scheduled (then reboot), eof."""
    admins = unlocked_admins(ctx)
    if admins:
        res = _authenticate(admins, inp, out, pw_inp, auth_fn)
        if res == "eof":
            ctx.run(["systemctl", "--no-block", "isolate", "graphical.target"])
            return "eof"
        if not res:
            return _safe_exit_loop(ctx, inp, out)
    eng = engine.engine_for(ctx)
    while True:
        pts = list(reversed(engine.Index(ctx).all()))
        out("")
        out(TITLE)
        out("=" * len(TITLE))
        r = boot.last_result(ctx)
        if r:
            out("Last restore: %s" % r.get("message", ""))
        p = boot.pending(ctx)
        if p:
            out("Scheduled for the next start: restore to %s (c = cancel it)" % p.get("id"))
        if not pts:
            out("There are no restore points on this computer.")
        for i, m in enumerate(pts, 1):
            out("%3d  %s  %-9s %s%s" % (i, when(m), m.get("type", ""), m.get("description", ""),
                                         "  [pinned]" if m.get("pinned") else ""))
        out("")
        out("Type the number of a restore point to restore it, or: d = start the desktop, r = restart, "
            "p = power off" + (", c = cancel the scheduled restore" if p else ""))
        try:
            a = inp("> ").strip().lower()
        except EOFError:
            ctx.run(["systemctl", "--no-block", "isolate", "graphical.target"])
            return "eof"
        if a == "d":
            ctx.run(["systemctl", "--no-block", "isolate", "graphical.target"])
            return "desktop"
        if a == "r":
            ctx.run(["systemctl", "reboot"])
            return "reboot"
        if a == "p":
            ctx.run(["systemctl", "poweroff"])
            return "poweroff"
        if a == "c" and p:
            with engine.Lock(ctx, wait=30):
                boot.cancel(ctx, eng)
            out("The scheduled restore was cancelled.")
            continue
        if not a.isdigit() or not 1 <= int(a) <= len(pts):
            out("Not a choice: %s" % a)
            continue
        m = pts[int(a) - 1]
        then = eng.index.packages(m["id"])
        now_pk = packages.read_status(ctx.tree())
        out("")
        out("Restore the system files to %s (%s)?" % (when(m), m.get("description", "")))
        if then is not None and now_pk is not None:
            d = packages.diff(now_pk, then)
            out("  %d package(s) removed, %d put back, %d changed to the point's version." % (
                len(d["removed"]), len(d["added"]), len(d["changed"])))
            for x in d["removed"][:12]:
                out("    removed: %s %s" % (x["name"], x["version"]))
        out("  Your personal files are not changed. A restore point of the current system is made first,")
        out("  so the restore can be undone. The computer restarts, restores, and restarts once more.")
        try:
            ok = inp("Type yes to restore, anything else to go back: ").strip().lower() == "yes"
        except EOFError:
            ok = False
        if not ok:
            continue
        try:
            with engine.Lock(ctx, wait=30):
                boot.schedule(ctx, eng, m["id"], 0)
        except (engine.Failure, names.Invalid) as e:
            out("Not scheduled: %s" % getattr(e, "message", e))
            continue
        out("Scheduled. Restarting to restore...")
        ctx.run(["systemctl", "reboot"])
        return "scheduled"
