#!/usr/bin/python3 -I
"""nfua-greeter: LightDM login screen with the lock screen's look.

Started by nfua-greeter-launch (never directly by LightDM): the launcher falls back to
lightdm-gtk-greeter when this program exits with anything but 0, dies, or shows nothing within
30 s. So this program exits 0 ONLY after LightDM started (or returned to) a session, or when
LightDM itself ends the greeter (SIGTERM); every error exits non-zero.

Runs as the user `lightdm`: reads only system paths (/usr/local/share/nfua-greeter, the config
/usr/local/share/nfua-greeter/nfua-greeter.conf, AccountsService pictures) and writes only below its own HOME
(/var/lib/lightdm/.cache/nfua-greeter: fontconfig file, picture cache, last user).

    greeter.py                 the greeter (needs LIGHTDM_TO_SERVER_FD / LIGHTDM_FROM_SERVER_FD)
    greeter.py --status        installation status without a screen or LightDM (JSON)
    greeter.py --demo STATE --shot FILE   a picture without LightDM (hidden screens only)

The password: typed keys go into one bytearray, handed to liblightdm and wiped right after;
never in argv, the environment, a file or a log, and the UI state file holds only a dot count.
"""
import datetime
import json
import os
import re
import signal
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "vendor"))

EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_GUARD, EXIT_BUG = 0, 1, 2, 3, 70
APP = "nfua-greeter"


def _status_report(here=HERE):
    """Fast stdlib-only installation status (JSON) for --status; safe without DISPLAY, DBUS, or LightDM."""
    pkg_dir = "/usr/lib/nfua/nfua-greeter"
    local_dir = "/usr/local/share/nfua-greeter"
    pkg_conf = "/etc/xdg/nfua/greeter/nfua-greeter.conf"
    local_conf = os.path.join(local_dir, "nfua-greeter.conf")
    norm_here = os.path.normpath(here)
    packaged = os.path.isdir(pkg_dir) or norm_here.startswith("/usr/lib/nfua") or norm_here.endswith(pkg_dir)
    mode = "packaged" if packaged else "local"
    installed = (
        os.path.isfile(os.path.join(pkg_dir, "greeter.py"))
        or os.path.isfile(os.path.join(local_dir, "greeter.py"))
        or (norm_here.endswith(pkg_dir) and os.path.isfile(os.path.join(here, "greeter.py")))
    )
    seat_conf = next(
        (p for p in ("/etc/lightdm/lightdm.conf.d/60-nfua-greeter.conf",
                     "/usr/share/lightdm/lightdm.conf.d/60-nfua-greeter.conf") if os.path.isfile(p)),
        None,
    )
    in_harness = bool(os.environ.get("NFUA_HARNESS") or os.environ.get("NFUA_HIDDEN_DISPLAY"))
    env_conf = os.environ.get("NFUA_GREETER_CONF") if (in_harness and not os.path.realpath(__file__).startswith("/usr/")) else None
    conf_order = ([env_conf] if env_conf else []) + ([pkg_conf, local_conf] if packaged else [local_conf, pkg_conf])
    settings_conf = next((p for p in conf_order if os.path.isfile(p)), None)
    log_path = "/var/log/lightdm/seat0-greeter.log"
    return {
        "app": APP,
        "mode": mode,
        "installed": installed,
        "here": here,
        "xgreeter": os.path.isfile("/usr/share/xgreeters/nfua-greeter.desktop"),
        "seat_conf": seat_conf,
        "settings_conf": settings_conf,
        "greeter_log": log_path if os.path.isfile(log_path) else None,
    }


if __name__ == "__main__" and sys.argv[1:] == ["--status"]:
    print(json.dumps(_status_report(), indent=1))
    sys.exit(EXIT_OK)


import conf as _conf
OLD_APP = "win" + "10greeter"       # cache folder name before the rename (read fallback only)
TEST = _conf.allow_test_switches() and os.environ.get("NFUA_GREETER_TEST") == "1"
MODIFIER_KEYS = (0x01000020, 0x01000021, 0x01000023, 0x01000022)   # Shift Control Alt Meta (codes only)


def log(*a):
    print("nfua-greeter:", *a, file=sys.stderr, flush=True)


def fatal_exit(code=EXIT_BUG):
    sys.stderr.flush()
    os._exit(code)


def excepthook(t, v, tb):
    import traceback
    traceback.print_exception(t, v, tb)
    log("unexpected error: leaving so the launcher starts the fallback greeter")
    fatal_exit(EXIT_BUG)


def guard():
    """Test runs (NFUA_GREETER_TEST=1, set only by the tests' greeter entry) must be on a hidden
    screen and a private system bus: power and user calls must never reach the real ones."""
    disp = os.environ.get("DISPLAY", "")
    if TEST:
        bus = os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "")
        if not bus or "/run/dbus" in bus or "/var/run/dbus" in bus or disp.split(".")[0] in (":0", ""):
            log("test mode needs a private system bus and a hidden screen: refusing")
            sys.exit(EXIT_GUARD)


def code_stamp(d=HERE):
    """What says the installed greeter changed: install.py rewrites MANIFEST.json (and greeter.py)
    in the greeter's folder at every install."""
    out = []
    for n in ("MANIFEST.json", "greeter.py"):
        try:
            st = os.stat(os.path.join(d, n))
            out.append([n, st.st_ino, st.st_mtime_ns, st.st_size])
        except OSError:
            out.append([n, None])
    return out


def session_active():
    """True / False: is this greeter's logind session in the foreground (logind's session file,
    readable by everyone: ACTIVE=1 / 0); None when unknown (no logind session, as in test mode)."""
    sessions = "/run/systemd/sessions"
    sid = os.environ.get("XDG_SESSION_ID", "")
    if TEST:
        sessions = os.environ.get("NFUA_GREETER_SESSIONS", "")
        sid = os.environ.get("NFUA_GREETER_SESSION_ID", "")
    if not sid and not TEST:
        try:
            m = re.search(r"/session-([A-Za-z0-9]+)\.scope", open("/proc/self/cgroup").read())
            sid = m.group(1) if m else ""
        except OSError:
            sid = ""
    if not sessions or not sid or not re.fullmatch(r"[A-Za-z0-9]+", sid):
        return None
    try:
        with open(os.path.join(sessions, sid)) as f:
            for ln in f:
                if ln.startswith("ACTIVE="):
                    return ln.strip() == "ACTIVE=1"
    except OSError:
        pass
    return None


def cache_dir():
    d = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"), APP)
    os.makedirs(d, exist_ok=True)
    return d


def font_config(c):
    """Own fontconfig file: the system's fonts (+ the font-dir folder when one is set and exists; only this
    program sees it), smooth like the lock screen or hard pixels."""
    smooth = c["smooth-text"]
    path = os.path.join(cache_dir(), "fonts-%s.conf" % ("smooth" if smooth else "hard"))
    fontdir = c["font-dir"] if c["font-dir"] and os.path.isdir(c["font-dir"]) else ""
    text = ("<?xml version='1.0'?>\n<!DOCTYPE fontconfig SYSTEM 'fonts.dtd'>\n<fontconfig>\n"
            "  <include ignore_missing='yes'>/etc/fonts/fonts.conf</include>\n"
            + ("  <dir>%s</dir>\n" % fontdir.replace("&", "&amp;").replace("<", "&lt;") if fontdir else "") +
            "  <match target='font'>\n"
            "    <edit name='antialias' mode='assign'><bool>%s</bool></edit>\n"
            "    <edit name='hinting' mode='assign'><bool>true</bool></edit>\n"
            "    <edit name='hintstyle' mode='assign'><const>%s</const></edit>\n"
            "    <edit name='rgba' mode='assign'><const>none</const></edit>\n"
            "  </match>\n</fontconfig>\n" % ("true" if smooth else "false", "hintslight" if smooth else "hintfull"))
    try:
        with open(path) as f:
            if f.read() == text:
                return path
    except OSError:
        pass
    with open(path + ".tmp", "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)
    return path


def screen_scale(c, x):
    """The configured scale, or for "auto" the PRIMARY output's (screens.py: its pixels and physical
    DPI; the whole root is no measure with two monitors or an ultrawide)."""
    if c["scale"] != "auto":
        return float(c["scale"]), "configured"
    import screens
    return screens.primary_scale(x)


def write_scale(scale):
    """For the launcher: the fallback greeter (GTK) then runs at this scale too."""
    p = os.environ.get("NFUA_GREETER_READY")
    if p:
        try:
            with open(p + ".scale", "w") as f:
                f.write("%g\n" % scale)
        except OSError as e:
            log("cannot write the scale for the launcher: %s" % e)


def early_env(c):
    """Before Qt starts: draw 1:1 in device pixels (the lock screen's model B), the fonts (system + font-dir),
    the cursor theme at the screen's scale, no portal / platform theme / accessibility bus."""
    from x11 import X
    x = X()
    scale, how = screen_scale(c, x)
    log("scale %g (%s)" % (scale, how))
    write_scale(scale)
    for k in ("QT_SCALE_FACTOR", "QT_SCREEN_SCALE_FACTORS", "QT_AUTO_SCREEN_SCALE_FACTOR", "QT_QPA_PLATFORMTHEME",
              "QT_STYLE_OVERRIDE", "QT_FONT_DPI", "QT_SCALE_FACTOR_ROUNDING_POLICY",
              "XDG_CURRENT_DESKTOP", "DESKTOP_SESSION", "XDG_SESSION_DESKTOP", "KDE_FULL_SESSION",
              "GNOME_DESKTOP_SESSION_ID"):          # Qt's generic look: no desktop theme plugin
        os.environ.pop(k, None)
    size = c["cursor-size"] if c["cursor-size"] != "auto" else int(round(30 * scale))
    os.environ.update(QT_ENABLE_HIGHDPI_SCALING="0", QT_QPA_PLATFORM="xcb", QT_NO_XDG_DESKTOP_PORTAL="1",
                      NO_AT_BRIDGE="1", QT_LINUX_ACCESSIBILITY_ALWAYS_ON="0",
                      FONTCONFIG_FILE=font_config(c), XCURSOR_PATH=":".join(cursor_path()), XCURSOR_SIZE=str(size))
    theme = c["cursor-theme"]
    found = cursor_theme_dir(theme)
    if found:
        os.environ["XCURSOR_THEME"] = theme
        log("cursor theme %s from %s" % (theme, os.path.dirname(found)))
    else:                                           # never a half-found theme: the system's default cursor
        os.environ.pop("XCURSOR_THEME", None)
        log("cursor theme %s not found (%s): the system default cursor" % (theme, ":".join(cursor_path())))
    return x, scale


CURSOR_DIRS = ["/usr/local/share/icons", "/usr/share/icons", "/usr/share/pixmaps"]


def cursor_path():
    """Where the greeter looks for X cursor themes: its own folder's cursors/ first (install.py copies the
    desktop's theme there when the system folders have none of that name: the user lightdm cannot read
    the user's home, where a theme installed for one user lives), then the system folders."""
    return [os.path.join(HERE, "cursors")] + CURSOR_DIRS


def cursor_theme_dir(name, dirs=None):
    """The folder of cursor theme NAME (one with a cursors/ subfolder) on the cursor path, or None."""
    if not name:
        return None
    for d in cursor_path() if dirs is None else dirs:
        if os.path.isdir(os.path.join(d, name, "cursors")):
            return os.path.join(d, name)
    return None


# ---------------------------------------------------------------- the controller

def choose_user(names, select_hint, autologin_user, autologin_timeout, login_times, cached, signed_in):
    """The user the sign-in view starts on: (name, why). In this order: LightDM's select-user hint
    (a Switch user / lock for one user); the autologin user while its timer runs; on a machine with
    more than one user (Wave A 2026-11-27; before, the alphabetical first after the greeter's own
    cache) the user who signed in last by AccountsService's LoginTime (also an autologin or a sign-in
    through another greeter), then this greeter's last user, then the autologin user (timeout 0:
    the one this machine signs in by itself), then a user with an open session, then the first.
    ("", "none") with no users."""
    if not names:
        return "", "none"
    for want, why in ((select_hint, "LightDM select-user hint"),
                      (autologin_user if autologin_timeout > 0 else "", "autologin timer")):
        if want in names:
            return want, why
    if len(names) > 1:
        known = [(t, n) for n, t in (login_times or {}).items() if n in names and t]
        if known:
            return max(known)[1], "last sign-in (AccountsService)"
    if cached in names:
        return cached, "this greeter's last user"
    if autologin_user in names:
        return autologin_user, "autologin user"
    for n in signed_in or ():
        if n in names:
            return n, "open session"
    return names[0], "first in the list"

class Controller:
    """Owns the LightDM connection, the password buffer and every decision; the views draw."""

    def __init__(self, app, c, scale, x, g, ldm):
        from PyQt6.QtCore import QTimer
        from PyQt6.QtGui import QGuiApplication
        import conf as C
        import xkb
        from view import GreeterView, set_font_family
        set_font_family(c["font-family"])
        self.app, self.c, self.scale, self.x, self.g, self.ldm = app, c, scale, x, g, ldm
        self.xkb = xkb
        self.cfg = C.lockview_cfg(c)
        self.pw = bytearray()               # the secret being typed; wiped after every use
        self.pw_lens = []                   # bytes per typed character (Backspace)
        self.waiting_prompt = True
        self.pending_submit = False
        self.said_before = ""               # PAM's lines at the prompt, kept for a failed answer
        self.in_signin_auth = False
        self.autologin_cancelled = False
        self.mods = set()
        self.chord_dirty = False
        self.chord_armed = False
        self.starting = False
        self.idled = False                  # LightDM idled this greeter (resettable); cleared at the next lift / reset
        self.stamp = code_stamp()           # the installed copy this process runs (see watch_code)
        self.watch = QTimer()
        self.watch.timeout.connect(self.watch_code)
        self.told_changed = False
        self.layout_codes = xkb.layouts(x)
        self.GreeterView = GreeterView
        self.shown = False
        self.views = []
        self.v = self.new_view(secondary=False)         # the sign-in view: always on the primary screen
        self.views = [self.v]
        self.v.anim.valueChanged.connect(self.follow_slide)
        self.sync_screens()
        app = QGuiApplication.instance()                # RandR hotplug: monitors added / removed /
        app.screenAdded.connect(self.screens_changed)   # moved, another primary
        app.screenRemoved.connect(self.screens_changed)
        app.primaryScreenChanged.connect(self.screens_changed)
        self.sync_timer = QTimer()
        self.sync_timer.setSingleShot(True)
        self.sync_timer.timeout.connect(self.sync_screens)
        self.watch_screens()
        self.v.power_items = self.power_items()
        self.v.layout_items = [(self.label(code), xkb.layout_name(code)) for code in self.layout_codes]
        self.idle = QTimer()
        self.idle.setSingleShot(True)
        self.idle.timeout.connect(self.idle_timeout)
        self.kbd_timer = QTimer()
        self.kbd_timer.timeout.connect(self.refresh_kbd)
        self.kbd_timer.start(250)
        self.state_file = os.environ.get("NFUA_GREETER_UI_STATE") if TEST else None
        self.last_dump = None
        if self.state_file:
            self.dump_timer = QTimer()
            self.dump_timer.timeout.connect(self.dump_state)
            self.dump_timer.start(100)

    @staticmethod
    def _qt():
        from PyQt6.QtCore import Qt
        return Qt

    # ---------------------------------------------------------------- screens
    def new_view(self, secondary):
        v = self.GreeterView(self.scale, self.cfg, secondary=secondary)
        v.handler = self
        v.setWindowFlag(self._qt().WindowType.FramelessWindowHint)
        fixed = os.environ.get("NFUA_GREETER_FIXED_TIME") if TEST else None
        if fixed:
            v.now = datetime.datetime.strptime(fixed, "%Y-%m-%d %H:%M")
            v.clock.stop()
        return v

    def watch_screens(self):
        """geometryChanged of every screen (a new mode or position) leads to a sync too."""
        screens = self._screens()
        self._watched = [s for s in getattr(self, "_watched", []) if any(s is n for n in screens)]
        for scr in screens:
            if not any(scr is w for w in self._watched):
                scr.geometryChanged.connect(self.screens_changed)
                self._watched.append(scr)

    def screens_changed(self, *_):
        """A RandR change (monitor plugged in / out, another primary, a new mode): sync once the burst
        of signals is over."""
        self.watch_screens()
        self.sync_timer.start(150)

    @staticmethod
    def _screens():
        from PyQt6.QtGui import QGuiApplication
        return QGuiApplication.screens()

    def sync_screens(self):
        """One view per screen: the sign-in view on the primary screen, a picture-only view on every
        other one, each the size of its screen and at the sign-in view's slide. Views of screens that
        are gone are closed. (Before 2026-11-27 the views were made once at the start: a monitor
        plugged in later stayed empty, and when the primary monitor went away the sign-in view stayed
        where no monitor shows it.)"""
        from PyQt6.QtGui import QGuiApplication
        primary = QGuiApplication.primaryScreen()
        if primary is None:                             # no screen at all for a moment: wait for one
            return
        old = {}
        for v in self.views:
            if v is not self.v:
                old.setdefault(getattr(v, "screen_name", None), []).append(v)
        self.v.screen_name = primary.name()
        if self.v.geometry() != primary.geometry():
            self.v.setGeometry(primary.geometry())
        views = [self.v]
        for scr in self._screens():
            if scr.name() == primary.name():
                continue
            kept = old.get(scr.name())
            v = kept.pop(0) if kept else self.new_view(secondary=True)
            v.screen_name = scr.name()
            if v.geometry() != scr.geometry():
                v.setGeometry(scr.geometry())
            v.anim.stop()
            v.slide = self.v.slide
            if self.shown and not v.isVisible():
                v.layers()
                v.show()
            v.update()
            views.append(v)
        for rest in old.values():
            for v in rest:
                v.hide()
                v.deleteLater()
        before = len(self.views)
        self.views = views
        if self.shown:
            self.v.raise_()
            self.v.activateWindow()
            self.v.setFocus()
        self.v.update()
        if before != len(views) or self.shown:
            log("screens: sign-in on %s %s, %d other(s)" % (
                primary.name(), "%dx%d+%d+%d" % (primary.geometry().width(), primary.geometry().height(),
                                                 primary.geometry().x(), primary.geometry().y()), len(views) - 1))

    def follow_slide(self, val):
        for v in self.views:
            if v is not self.v:
                v._slide_step(val)

    def sync_slide(self):
        """Every other screen at the sign-in view's slide now (no animation)."""
        for v in self.views:
            if v is not self.v:
                v.anim.stop()
                v.slide = self.v.slide
                v.update()

    # ---------------------------------------------------------------- users
    def load_users(self):
        g = self.g
        users = []
        if not g.hide_users:
            for u in self.ldm.users():
                users.append({"name": u["name"], "display": u["display_name"] or u["name"],
                              "image": u["image"], "logged_in": u["logged_in"], "session": u["session"]})
        self.users = users
        self.v.users = [{k: u[k] for k in ("name", "display", "image", "logged_in")} for u in users]
        self.v.manual = g.hide_users or g.show_manual_login or not users
        self.v.show_users = self.c["show-users"]
        names = [u["name"] for u in users]
        times = self.ldm.login_times(names) if len(users) > 1 else {}   # single user: nothing to choose
        name, why = choose_user(names, g.select_user, g.autologin_user, g.autologin_timeout, times,
                                self.last_user(), [u["name"] for u in users if u["logged_in"]])
        self.v.sel = names.index(name) if name in names else -1
        if len(users) > 1:
            log("pre-selected %s (%s)" % (name, why))

    def last_user(self):
        """The last user from this greeter's cache; the cache under the name before the rename
        (OLD_APP) as a read fallback, so the first start after the rename selects the same user."""
        for d in (cache_dir(), os.path.join(os.path.dirname(cache_dir()), OLD_APP)):
            try:
                with open(os.path.join(d, "state.json")) as f:
                    name = str(json.load(f).get("last_user") or "")
            except (OSError, ValueError, AttributeError):
                continue
            if name:
                return name
        return ""

    def save_last_user(self, name):
        try:
            p = os.path.join(cache_dir(), "state.json")
            with open(p + ".tmp", "w") as f:
                json.dump({"last_user": name}, f)
            os.replace(p + ".tmp", p)
        except OSError:
            pass

    def selected_name(self):
        v = self.v
        return self.users[v.sel]["name"] if 0 <= v.sel < len(self.users) else None

    # ---------------------------------------------------------------- LightDM
    def connect(self):
        g = self.g
        g.on_prompt, g.on_message, g.on_complete = self.on_prompt, self.on_message, self.on_complete
        g.on_autologin, g.on_idle, g.on_reset = self.on_autologin, self.on_idle, self.on_reset
        g.on_fatal = lambda: fatal_exit(EXIT_BUG)
        if self.c["resettable"]:
            g.set_resettable(True)          # liblightdm sends it WITH the connect message: before connect()
        g.connect()
        log("connected (default session %r, lock %s, select %r, autologin %r/%d, resettable %s)" % (
            g.default_session, g.lock_hint, g.select_user, g.autologin_user, g.autologin_timeout,
            "yes" if self.c["resettable"] else "no"))
        self.load_users()

    def start_auth(self):
        """Ask LightDM for the selected user's prompts (or for a user name: Other user)."""
        g, v = self.g, self.v
        self.wipe()
        v.text, v.message, v.dots = "", "", 0
        self.said_before = ""               # PAM's lines before the last answer of this attempt
        v.prompt, v.secret = ("Password", True) if v.sel >= 0 else ("User name", False)
        self.waiting_prompt, self.pending_submit = True, False
        try:
            if g.in_authentication:
                g.cancel()
            name = self.selected_name()
            log("authenticate %s" % (name or "(user name asked)"))
            g.authenticate(name)
            self.in_signin_auth = True
        except self.ldm.LightDMError as e:
            self.notice("Couldn't start signing in.\n%s" % e)

    def cancel_auth(self):
        self.wipe()
        self.pending_submit = False
        self.in_signin_auth = False
        try:
            self.g.cancel()
        except self.ldm.LightDMError as e:
            log("cancel: %s" % e)

    @staticmethod
    def placeholder(text, secret):
        t = text.strip().rstrip(":").strip()
        low = t.lower()
        if secret and low in ("password", "пароль", ""):
            return "Password"
        if not secret and low in ("login", "username", "user name", ""):
            return "User name"
        return t

    def on_prompt(self, text, secret):
        v = self.v
        log("prompt %r (%s)" % (text, "secret" if secret else "question"))
        first = self.waiting_prompt
        self.waiting_prompt = False
        new = self.placeholder(text, secret)
        if not first or (new, secret) != (v.prompt, v.secret):
            if not (first and secret and v.secret):             # keep early typing for the first password prompt
                self.wipe()
                v.dots, v.text = 0, ""
        v.prompt, v.secret = new, secret
        if v.state == "busy":
            v.state = "signin"
        if self.pending_submit:
            self.pending_submit = False
            self.submit()
        v.update()

    def on_message(self, text, error):
        """PAM's info / error text. Kept (up to 4 lines) until the next answer or attempt: shown under
        the box, and if the attempt then fails, instead of "The password is incorrect" (a lockout:
        "The account is locked ..."; before 2026-11-27 only the last line was kept and a failed attempt
        hid it behind the plain wrong-password text)."""
        log("message %r%s" % (text, " (error)" if error else ""))
        text = "".join(ch for ch in (text or "") if ch.isprintable() or ch == "\n").strip()
        lines = [l.strip()[:200] for l in text.splitlines() if l.strip()]
        if not lines:
            return
        have = self.v.message.splitlines() if self.v.message else []
        self.v.message = "\n".join((have + lines)[-4:])
        self.v.update()

    def on_complete(self):
        g, v = self.g, self.v
        self.in_signin_auth = False
        if g.is_authenticated:
            user = g.authentication_user
            log("authenticated %s" % user)
            v.state = "welcome"
            v.update()
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(60, lambda: self.start_session(user))
            return
        said = v.message or getattr(self, "said_before", "")
        log("authentication failed%s" % (" (PAM said: %s)" % said.replace("\n", " / ") if said else ""))
        self.wipe()
        v.dots, v.text = 0, ""
        default = "The password is incorrect. Try again." if v.sel >= 0 else \
            "The user name or password is incorrect. Try again."
        if v.message:                               # PAM said why after the answer, or with no prompt at all
            text = v.message
        elif getattr(self, "said_before", ""):      # said at the prompt (a lockout PAM still asked through)
            text = default + "\n" + self.said_before
        else:
            text = ""
        self.said_before = ""
        if v.sel >= 0:
            v.state, v.message = "wrong", text      # the view shows PAM's words instead of the plain text
        else:
            v.notice, v.state = text or default, "notice"
        v.update()

    def session_for(self, user):
        keys = {s["key"] for s in self.ldm.sessions()}
        for cand in (self.c["session"],
                     next((u.get("session") for u in self.users if u["name"] == user), ""),
                     self.g.default_session):
            if cand and cand in keys:
                return cand
        return None

    def start_session(self, user):
        if self.starting:
            return
        self.starting = True
        session = self.session_for(user)
        log("start session %r for %s" % (session, user))
        try:
            self.g.start_session(session)
        except self.ldm.LightDMError as e:
            self.starting = False
            log("start session failed: %s" % e)
            self.notice("Couldn't start the session.\n%s" % e)
            return
        self.save_last_user(user)
        self.dump_state(force=True)
        if self.c["resettable"]:
            # LightDM keeps a resettable greeter: the session gets its own X server, the greeter is
            # idled once the session is active and shown again later (see on_idle / on_reset).
            log("session started: waiting for LightDM (idle / reset)")
            return
        log("session started: leaving")
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(100, lambda: fatal_exit(EXIT_OK))

    def on_autologin(self):
        log("autologin timer expired")
        try:
            self.g.authenticate_autologin()
        except self.ldm.LightDMError as e:
            log("autologin: %s" % e)

    def cancel_autologin(self):
        if not self.autologin_cancelled and self.g.autologin_timeout > 0:
            self.autologin_cancelled = True
            self.g.cancel_autologin()

    def forget_attempt(self):
        """Nothing of the last sign-in left: secret wiped, LightDM's authentication cancelled (if any),
        the flags of a started session cleared, so the next sign-in starts its session again."""
        if self.in_signin_auth or self.g.in_authentication:
            self.cancel_auth()
        self.wipe()
        self.idle.stop()
        self.starting = False
        self.in_signin_auth = self.pending_submit = False
        self.waiting_prompt = True
        self.autologin_cancelled = False
        self.said_before = ""
        self.mods = set()
        self.chord_dirty = self.chord_armed = False

    def to_clock(self):
        v = self.v
        v.anim.stop()
        v.state, v.power_menu, v.layout_menu = "lock", False, False
        v.dots, v.text, v.message, v.notice, v.hover, v.pressed = 0, "", "", "", None, None
        v.slide = 0.0

    def on_idle(self):
        """LightDM no longer shows this greeter: a session is active (only a resettable greeter gets
        this). LightDM 1.32 shows an idle greeter again in two ways: with a reset (Lock, switch to a
        named user / guest: on_reset) or WITHOUT any message (Switch user = switch-to-greeter, and
        after a Sign out). So the greeter must be ready for the next sign-in right here: attempt
        forgotten, session-start flags cleared, every screen on the clock, users read again."""
        log("LightDM: idle")
        self.forget_attempt()
        self.to_clock()
        self.sync_slide()
        self.idled = True                           # the next lift reads users / power again
        self.refresh_users()
        w = getattr(self, "watch", None)
        if w is not None:
            ms = os.environ.get("NFUA_GREETER_WATCH_MS", "") if TEST else ""
            w.start(int(ms) if ms.isdigit() else 30000)
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(3000, self.refresh_users)     # LightDM's user list learns of the new session late
        self.v.update()
        self.dump_state(force=True)

    def stop_watch(self):
        w = getattr(self, "watch", None)
        if w is not None:
            w.stop()

    def watch_code(self):
        """While idle: a resettable greeter lives until LightDM ends (the next boot), so a refreshed
        install (install.py) would never run. When the installed copy changed AND logind says this
        greeter is not on the screen, leave: LightDM drops an idle greeter that is not the active
        display without starting another, and starts the new copy at the next sign-in screen.
        Never while it might be on the screen (ACTIVE=1 or unknown)."""
        if code_stamp() == self.stamp:
            return
        active = session_active()
        if active is False:
            log("the installed greeter changed while idle and not on the screen: leaving "
                "(LightDM starts the new copy at the next sign-in screen)")
            self.wipe()
            fatal_exit(EXIT_OK)
        if not self.told_changed:
            self.told_changed = True
            log("the installed greeter changed; staying (on the screen or unknown: %s)" % active)

    def refresh_users(self):
        """Users (who is signed in) and the power items again, only while the clock is up."""
        if self.v.state != "lock":
            return
        self.load_users()
        self.v.power_items = self.power_items()
        self.v.update()

    def on_reset(self):
        """LightDM shows this idle greeter again with new hints (Lock: lock-screen; switch to a user:
        select-user; guest: select-guest): back to the clock on EVERY screen, nothing left of the last
        attempt or session start, the users and hints read again, and the views matched to the
        screens again (monitors may have changed while it was idle)."""
        g = self.g
        log("LightDM: reset (lock %s, select %r)" % (g.lock_hint, g.select_user))
        self.stop_watch()
        self.forget_attempt()
        self.to_clock()
        self.idled = False
        self.load_users()
        self.sync_screens()
        self.sync_slide()
        v = self.v
        v.power_items = self.power_items()          # who is signed in changes what Shut down says
        if self.shown:
            self.refresh_kbd()
            v.activateWindow()
            v.setFocus()
        v.update()
        self.dump_state(force=True)

    # ---------------------------------------------------------------- views and actions
    def notice(self, text):
        self.wipe()
        self.v.notice, self.v.state = text, "notice"
        self.v.update()

    def lift(self):
        """Clock view -> sign-in view (and ask LightDM for the prompt)."""
        self.cancel_autologin()
        v = self.v
        if getattr(self, "idled", False) and v.state == "lock":   # shown again without a reset (see on_idle)
            self.idled = False
            self.stop_watch()
            self.refresh_users()
        if v.state == "lock":
            v.state = "signin"
        v.to_signin()
        if not self.in_signin_auth and v.state in ("signin",):
            self.start_auth()
        self.touch()

    def back_to_clock(self):
        self.cancel_auth()
        self.idle.stop()
        self.v.to_lock()

    def touch(self):
        if self.v.state != "lock":
            self.idle.start(self.c["idle-seconds"] * 1000)

    def idle_timeout(self):
        if self.v.state in ("signin", "wrong", "notice"):
            log("idle: back to the clock")
            self.back_to_clock()

    def wipe(self):
        for i in range(len(self.pw)):
            self.pw[i] = 0
        del self.pw[:]
        self.pw_lens = []

    def submit(self):
        v = self.v
        if v.state != "signin":
            return
        if self.waiting_prompt:
            self.pending_submit = True
            v.state = "busy"
            v.update()
            return
        v.state = "busy"
        if v.message:                       # said at the prompt; what comes now is about this answer
            self.said_before = v.message
        v.message = ""
        v.update()
        try:
            if v.secret:
                self.g.respond(self.pw)
            else:
                self.g.respond(v.text)
        except self.ldm.LightDMError as e:
            self.notice("Couldn't sign in.\n%s" % e)
        finally:
            self.wipe()
            v.dots, v.text = 0, ""

    def ok(self):
        v = self.v
        v.state = "signin"
        v.notice = ""
        self.start_auth()
        v.update()

    def power_items(self):
        ldm = self.ldm
        items = []
        if ldm.can("suspend"):
            items.append("Sleep")
        if ldm.can("shutdown"):
            items.append("Shut down")
        if ldm.can("restart"):
            items.append("Restart")
        return items

    def power(self, what):
        action = {"Sleep": "suspend", "Shut down": "shutdown", "Restart": "restart"}[what]
        v = self.v
        log("power: %s" % action)
        if action != "suspend":
            self.cancel_auth()
            v.state, v.bye_text = "bye", "Shutting down" if action == "shutdown" else "Restarting"
            v.repaint()
        try:
            self.ldm.power(action)
        except self.ldm.LightDMError as e:
            name = getattr(e, "name", "")
            log("power %s refused: %s %s" % (action, name, e))
            verb = {"suspend": "sleep", "shutdown": "shut down", "restart": "restart"}[action]
            v.state = "signin"
            if name.endswith(("InteractiveAuthorizationRequired", "AccessDenied")):
                why = self.open_sessions_text(verb)
            else:
                why = str(e)
            self.notice("Couldn't %s.\n%s" % (verb, why))
            return
        if action == "suspend":
            self.back_to_clock()

    def open_sessions_text(self, verb):
        """What to do when logind refuses because sessions are open: name who is signed in."""
        try:
            names = [u["display_name"] or u["name"] for u in self.ldm.users() if u["logged_in"]]
        except Exception:  # noqa: BLE001
            names = [u["display"] for u in self.users if u.get("logged_in")]
        if not names:
            return "A session is still open on this PC.\nSign it out first, or %s from its desktop." % verb
        if len(names) == 1:
            return "%s is still signed in to this PC.\nSign out of %s first, or %s from its desktop." % (
                names[0], names[0], verb)
        who = ", ".join(names[:-1]) + " and " + names[-1]
        return "%s are still signed in to this PC.\nSign out of them first, or %s from their desktops." % (who, verb)

    # -- keyboard layout
    def label(self, code):
        from lockscreen import settings as S
        return self.xkb.layout_label(code, S.LAYOUT_LABELS)

    def refresh_kbd(self):
        try:
            group, caps = self.x.kbd()
        except OSError:
            return
        codes = self.layout_codes
        label = self.label(codes[group] if 0 <= group < len(codes) else codes[0])
        v = self.v
        if (label, caps, group) != (v.layout, v.caps, v.layout_index):
            v.layout, v.caps, v.layout_index = label, caps, group
            v.update()

    def set_layout(self, group):
        if 0 <= group < len(self.layout_codes):
            self.x.lock_group(group)
            log("layout %s" % self.layout_codes[group])
            self.refresh_kbd()

    def next_layout(self):
        if len(self.layout_codes) > 1:
            g, _ = self.x.kbd()
            self.set_layout((g + 1) % len(self.layout_codes))

    # ---------------------------------------------------------------- input
    def key_press(self, e):
        Qt = self._qt()
        k = e.key()
        self.cancel_autologin()
        if TEST and k in MODIFIER_KEYS:
            log("test: modifier down 0x%x repeat=%s" % (k, e.isAutoRepeat()))
        if k in (Qt.Key.Key_Control, Qt.Key.Key_Shift):
            if not e.isAutoRepeat():
                if not self.mods:
                    self.chord_dirty = False          # a new chord starts clean
                self.mods.add(k)
                if self.mods >= {Qt.Key.Key_Control, Qt.Key.Key_Shift} and not self.chord_dirty:
                    self.chord_armed = True
            return
        if k in (Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R, Qt.Key.Key_AltGr,
                 Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock, Qt.Key.Key_Menu):
            self.chord_dirty = True
            self.chord_armed = False
            self.refresh_soon()
            return
        self.chord_dirty = True
        self.chord_armed = False
        v = self.v
        text = e.text()
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier) and not bool(mods & Qt.KeyboardModifier.AltModifier)
        if v.state in ("busy", "welcome", "bye") or self.starting:
            return
        if v.state == "lock":
            self.lift()
            if text and text.isprintable() and text != " " and not ctrl:
                self.type_text(text)
            return
        self.touch()
        if v.power_menu or v.layout_menu:
            if k == Qt.Key.Key_Escape:
                v.power_menu = v.layout_menu = False
                v.update()
                return
            v.power_menu = v.layout_menu = False
        if v.state in ("wrong", "notice"):
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape, Qt.Key.Key_Space):
                self.ok()
            return
        if k == Qt.Key.Key_Escape:
            self.back_to_clock()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submit()
        elif k == Qt.Key.Key_Backspace:
            if ctrl:
                self.clear_text()
            else:
                self.backspace()
        elif ctrl and k == Qt.Key.Key_U:
            self.clear_text()
        elif ctrl:
            return
        elif text and text.isprintable():
            self.type_text(text)
        v.update()

    def key_release(self, e):
        Qt = self._qt()
        k = e.key()
        if TEST and k in MODIFIER_KEYS:
            log("test: modifier up 0x%x repeat=%s armed=%s dirty=%s" % (k, e.isAutoRepeat(), self.chord_armed,
                                                                      self.chord_dirty))
        if e.isAutoRepeat():
            return
        if k in (Qt.Key.Key_Control, Qt.Key.Key_Shift):
            if self.chord_armed and not self.chord_dirty:
                self.next_layout()          # Ctrl+Shift switches on release, as ctrl-shift-layout
            self.chord_armed = False
            self.mods.discard(k)
            if not self.mods:
                self.chord_dirty = False
        self.refresh_kbd()

    def type_text(self, text):
        v = self.v
        if v.state != "signin":
            return
        if v.secret:
            for ch in text:
                if len(self.pw_lens) >= 512:
                    break
                b = ch.encode("utf-8")
                self.pw.extend(b)
                self.pw_lens.append(len(b))
            v.dots = len(self.pw_lens)
        else:
            v.text = (v.text + text)[:256]
        v.update()

    def backspace(self):
        v = self.v
        if v.secret:
            if self.pw_lens:
                n = self.pw_lens.pop()
                for i in range(len(self.pw) - n, len(self.pw)):
                    self.pw[i] = 0
                del self.pw[len(self.pw) - n:]
            v.dots = len(self.pw_lens)
        else:
            v.text = v.text[:-1]

    def clear_text(self):
        self.wipe()
        self.v.dots, self.v.text = 0, ""

    def vpos(self, view, pos):
        from PyQt6.QtCore import QPointF
        return QPointF(pos.x(), pos.y())

    def mouse_move(self, view, pos):
        if view is not self.v or self.v.slide <= 0:
            return
        h = self.v.hit(self.vpos(view, pos))
        if h != self.v.hover:
            self.v.hover = h
            self.v.update()

    def mouse_press(self, view, pos, button):
        self.cancel_autologin()
        v = self.v
        if v.state == "lock":
            self.lift()
            return
        if view is not v:
            return
        self.touch()
        v.pressed = v.hit(self.vpos(view, pos))
        v.update()

    def mouse_release(self, view, pos, button):
        v = self.v
        if view is not v or v.state == "lock":
            return
        h = v.hit(self.vpos(view, pos))
        if v.pressed is not None and h == v.pressed:
            self.activate(h)
        elif (v.power_menu or v.layout_menu) and h is None:
            v.power_menu = v.layout_menu = False
        v.pressed = None
        v.update()

    def wheel(self, view):
        self.cancel_autologin()
        if self.v.state == "lock":
            self.lift()

    def activate(self, name):
        v = self.v
        if v.state in ("busy", "welcome", "bye"):
            return
        if name not in ("power", "layout") and not (name or "").startswith(("menu", "lmenu")):
            v.power_menu = v.layout_menu = False
        if name == "arrow" and v.state == "signin":
            self.submit()
        elif name == "ok" and v.state in ("wrong", "notice"):
            self.ok()
        elif name == "power":
            v.power_menu, v.layout_menu = not v.power_menu, False
        elif name == "layout":
            v.layout_menu, v.power_menu = (not v.layout_menu) and len(self.layout_codes) > 1, False
        elif name and name.startswith("menu:"):
            v.power_menu = False
            self.power(name[5:])
        elif name and name.startswith("lmenu:"):
            v.layout_menu = False
            self.set_layout(int(name[6:]))
        elif name and name.startswith("user:"):
            idx = -1 if name == "user:other" else int(name[5:])
            if idx != v.sel or v.state != "signin":
                v.sel = idx
                v.state = "signin"
                self.start_auth()
        v.update()

    # ---------------------------------------------------------------- test hooks (no secrets)
    def dump_state(self, force=False):
        if not self.state_file:
            return
        v = self.v
        d = {"pid": os.getpid(), "state": v.state, "slide": round(v.slide, 2), "dots": v.dots,
             "text": v.text if not v.secret else "", "prompt": v.prompt, "secret": v.secret,
             "message": v.message, "notice": v.notice, "layout": v.layout, "caps": v.caps,
             "power_menu": v.power_menu, "layout_menu": v.layout_menu, "power_items": v.power_items,
             "users": [u["name"] for u in v.users], "sel": v.sel, "manual": v.manual,
             "signed_in": [u["name"] for u in v.users if u.get("logged_in")],
             "hover": v.hover, "scale": self.scale, "starting": self.starting,
             "screens": len(self.views), "numlock": self.numlock_on(), "display": os.environ.get("DISPLAY", ""),
             "views": [[getattr(w, "screen_name", ""), w.x(), w.y(), w.width(), w.height(), round(w.slide, 2),
                        w.isVisible()] for w in self.views],
             "rects": {k: [round(r.x() + v.x()), round(r.y() + v.y()), round(r.width()), round(r.height())]
                       for k, r in v.rects.items()}}
        if d != self.last_dump or force:
            self.last_dump = d
            try:
                with open(self.state_file + ".tmp", "w") as f:
                    json.dump(d, f)
                os.replace(self.state_file + ".tmp", self.state_file)
            except OSError:
                pass

    def numlock_on(self):
        try:
            m = self.xkb.numlock_mask(self.x)
            import ctypes
            from x11 import XkbState, _x as X11
            st = XkbState()
            X11.XkbGetState(self.x.d, 0x100, ctypes.byref(st))
            return bool(m and st.locked_mods & m)
        except Exception:  # noqa: BLE001
            return None

    def refresh_soon(self):
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(30, self.refresh_kbd)

    def show(self):
        self.shown = True
        for v in self.views:
            v.layers()                       # pictures ready before the first frame
            v.show()
        self.v.activateWindow()
        self.v.setFocus()
        self.refresh_kbd()


def write_ready():
    p = os.environ.get("NFUA_GREETER_READY")
    if p:
        try:
            with open(p, "w") as f:
                f.write("ready %d\n" % os.getpid())
        except OSError as e:
            log("cannot write the ready mark: %s" % e)


# ---------------------------------------------------------------- self-check (install.py runs it as lightdm)
def self_check(c):
    """Everything the greeter needs, without a screen or LightDM. JSON on stdout; exit 0 / 1."""
    import subprocess
    out, errors = {"python": sys.version.split()[0], "config": None}, []
    import conf as C
    out["config"] = C.path() if os.path.exists(C.path()) else "(missing: defaults)"
    try:
        from PyQt6.QtCore import PYQT_VERSION_STR
        import PyQt6.QtGui  # noqa: F401
        import PyQt6.QtWidgets  # noqa: F401
        out["pyqt"] = PYQT_VERSION_STR
    except Exception as e:  # noqa: BLE001
        errors.append("PyQt6: %s" % e)
    try:
        import ldm
        out["liblightdm"] = ldm.LIBRARY
    except Exception as e:  # noqa: BLE001
        errors.append("liblightdm: %s" % e)
    try:
        import view
        out["lockui"] = os.path.relpath(view.lockui.__file__, HERE)
        with open(os.path.join(HERE, "vendor", "VENDOR.json")) as f:
            out["lockscreen_commit"] = json.load(f).get("commit")
    except Exception as e:  # noqa: BLE001
        errors.append("look (vendor/lockui.py): %s" % e)
    fd = c["font-dir"]
    faces = sorted(n for n in (os.listdir(fd) if os.path.isdir(fd) else []) if n.lower().endswith(".ttf")
                   and os.access(os.path.join(fd, n), os.R_OK))
    out["fonts"] = faces
    try:
        env = dict(os.environ, FONTCONFIG_FILE=font_config(c))
        fam = c["font-family"]
        r = subprocess.run(["fc-match", "-f", "%{family[0]}|%{file}", fam], env=env,
                           capture_output=True, text=True, timeout=60)
        out["font_family"], out["font"] = fam, r.stdout.strip()
        if r.returncode != 0 or "|" not in r.stdout or not r.stdout.split("|", 1)[1].strip():
            errors.append("fontconfig finds no font for %s" % fam)
    except (OSError, subprocess.SubprocessError) as e:
        errors.append("fc-match: %s" % e)
    pic = c["picture"]
    if pic == C.DISTRO_PICTURE and not os.path.lexists(pic):
        out["notes"] = ["picture %s is not installed (package nfua-backgrounds): the built-in blue" % pic]
        pic = ""                          # the package's own default: an expected fallback, no error
    elif pic and not os.access(pic, os.R_OK):
        errors.append("picture %s is not readable (the built-in blue is used)" % pic)
    out["picture"] = pic or "(built-in blue)"
    out["cursor_theme"] = c["cursor-theme"]                  # not found = the system default cursor (no error)
    out["cursor_dir"] = cursor_theme_dir(c["cursor-theme"])
    out["ok"], out["errors"] = not errors, errors
    print(json.dumps(out, indent=1))
    return EXIT_OK if not errors else EXIT_FAIL


# ---------------------------------------------------------------- demo pictures (no LightDM)
DEMOS = {
    "clock":       dict(state="lock"),
    "signin":      dict(state="signin", slide=1.0),
    "typing":      dict(state="signin", slide=1.0, dots=9, hover="arrow"),
    "busy":        dict(state="busy", slide=1.0, dots=9),
    "caps":        dict(state="signin", slide=1.0, dots=3, caps=True),
    "wrong":       dict(state="wrong", slide=1.0, hover="ok"),
    "power":       dict(state="signin", slide=1.0, power_menu=True, hover="menu:Shut down"),
    "layout":      dict(state="signin", slide=1.0, layout_menu=True, hover="lmenu:1"),
    "layout-ua":   dict(state="signin", slide=1.0, dots=4, layout="УКР", layout_index=1),
    "users":       dict(state="signin", slide=1.0, users=2),
    "other-user":  dict(state="signin", slide=1.0, users=2, sel=-1, prompt="User name", secret=False,
                        text="maria"),
    "new-password": dict(state="signin", slide=1.0, prompt="New password", message="You are required to change your password immediately (administrator enforced)."),
    "notice":      dict(state="notice", slide=1.0, notice="Couldn't shut down.\nalex is still signed in to this PC.\n"
                                                              "Sign out of alex first, or shut down from its desktop."),
    "welcome":     dict(state="welcome", slide=1.0),
}


def run_demo(a, c):
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtWidgets import QApplication
    import conf as C
    from view import GreeterView
    import xkb
    app = QApplication(sys.argv[:1])
    scr = QGuiApplication.primaryScreen().geometry()
    v = GreeterView(SCALE_HOLDER[0], C.lockview_cfg(c))
    d = dict(DEMOS[a.demo])
    nusers = d.pop("users", 1)
    me = {"name": "alex", "display": "alex", "image": a.avatar or "", "logged_in": a.demo != "clock"}
    v.users = [me] + ([{"name": "maria", "display": "Maria", "image": "", "logged_in": False}] if nusers > 1 else [])
    v.manual = nusers > 1
    v.power_items = ["Shut down", "Restart"]
    v.layout_items = [("ENG", xkb.NAMES["us"]), ("УКР", xkb.NAMES["ua"])]
    v.layout = "ENG"
    for k, val in d.items():
        setattr(v, k, val)
    v.now = datetime.datetime.strptime(a.time, "%Y-%m-%d %H:%M")
    v.clock.stop()
    v.setGeometry(scr)
    from PyQt6.QtCore import Qt
    v.setWindowFlag(Qt.WindowType.FramelessWindowHint)
    v.show()

    def shoot():
        v.layers()
        v.repaint()
        QApplication.processEvents()
        QTimer.singleShot(300, lambda: (QGuiApplication.primaryScreen().grabWindow(0).save(a.shot),
                                        print("shot", a.shot), app.quit()))
    QTimer.singleShot(300, shoot)
    app.exec()
    fatal_exit(0)


SCALE_HOLDER = [2.0]


def main():
    import argparse
    sys.excepthook = excepthook
    ap = argparse.ArgumentParser(description="NFUA login screen for LightDM")
    ap.add_argument("--demo", choices=sorted(DEMOS))
    ap.add_argument("--shot")
    ap.add_argument("--time", default="2026-11-16 10:24")
    ap.add_argument("--avatar", default="")
    ap.add_argument("--check", action="store_true", help="self-check without a screen (JSON)")
    ap.add_argument("--status", action="store_true", help="installation status without a screen (JSON)")
    a = ap.parse_args()
    if a.status:
        print(json.dumps(_status_report(), indent=1))
        return EXIT_OK
    import conf as C
    c = C.load()
    if a.check:
        return self_check(c)
    if a.demo:
        disp = os.environ.get("DISPLAY", "")
        if disp.split(".")[0] in (":0", "") or not a.shot:
            log("--demo draws only on a hidden screen, with --shot FILE")
            return EXIT_USAGE
        x, scale = early_env(c)
        SCALE_HOLDER[0] = scale
        run_demo(a, c)
        return EXIT_OK
    guard()
    if not (os.environ.get("LIGHTDM_TO_SERVER_FD") and os.environ.get("LIGHTDM_FROM_SERVER_FD")):
        log("not started by LightDM (no LIGHTDM_*_FD)")
        return EXIT_USAGE
    t0 = time.monotonic()
    x, scale = early_env(c)
    import ldm
    from PyQt6.QtCore import QAbstractEventDispatcher, QTimer
    from PyQt6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    disp = QAbstractEventDispatcher.instance().metaObject().className()
    if "Glib" not in disp:                          # LightDM's replies come through GLib
        pump = QTimer()
        pump.timeout.connect(ldm.pump)
        pump.start(20)
        log("event dispatcher %s: pumping GLib" % disp)
    if c["numlock"]:
        try:
            import xkb
            ok, how = xkb.enable_numlock(x)
            log("numlock: %s (%s)" % ("on" if ok else "not set", how))
        except Exception as e:  # noqa: BLE001
            log("numlock: skipped (%s)" % e)
    g = ldm.Greeter()
    ctl = Controller(app, c, scale, x, g, ldm)
    ctl.connect()
    crash = os.environ.get("NFUA_GREETER_CRASH", "") if TEST else ""
    if crash == "hang":                            # tests: the launcher's 30 s watchdog
        log("test: hanging before the first picture")
        time.sleep(3600)
    ctl.show()
    if crash == "after-connect":                   # tests: a hard crash after talking to LightDM
        QTimer.singleShot(400, lambda: (log("test: crashing"), os.kill(os.getpid(), signal.SIGKILL)))

    def bye(signum, _frame):
        log("signal %d: leaving" % signum)
        ctl.wipe()
        fatal_exit(EXIT_OK)
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, bye)
    keep = QTimer()
    keep.timeout.connect(lambda: None)             # lets Python run its signal handlers
    keep.start(200)

    def ready():
        write_ready()
        from PyQt6.QtGui import QFont, QFontInfo
        log("font %s -> %s" % (c["font-family"], QFontInfo(QFont(c["font-family"])).family()))
        log("ready in %d ms (scale %g, %d screen(s), layouts %s) at %s" % (
            (time.monotonic() - t0) * 1000, scale, len(ctl.views), ",".join(ctl.layout_codes),
            datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        ctl.dump_state(force=True)
    QTimer.singleShot(0, ready)
    app.exec()
    log("event loop ended without a session")
    return EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
