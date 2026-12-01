"""Carry out a plan from parse.py.

    ex = Executor()                 # dry run by itself inside an automation session or a test harness
    result = ex.run(plan, catalog)  # {"ok": True, "say": "Opening Dota 2", "did": [...]}

Every program is started in its own `systemd-run --user --scope` (nfua_common.restart), so it
outlives the voice daemon (the daemon exits when idle). A window is closed the polite way
(_NET_CLOSE_WINDOW: the app may still ask to save), never killed. Desktop, taskbar, docks and
the protected shell processes (nfua_common/data/protected.txt) are never touched. Other shell
apps are started by their new name through `nfua_common.apps.command` (the old command while an
app has not moved yet).

Dry run (`Executor(dry_run=True)`, or automatically when $NFUA_VOICE_DRY_RUN=1, an agent-session
marker variable, or a test harness is present): nothing is started or sent; `did` lists what would be.
"""

import json
import os
import re
import subprocess
import time

import wire  # first: finds the library
import catalog as catalog_mod
from nfua_common import apps, automation, legacy, protected, restart, x11  # noqa: E402

BIN = os.path.join(restart.real_home(), ".local", "bin")
SKIP_TYPES = ("_NET_WM_WINDOW_TYPE_DESKTOP", "_NET_WM_WINDOW_TYPE_DOCK", "_NET_WM_WINDOW_TYPE_SPLASH",
              "_NET_WM_WINDOW_TYPE_NOTIFICATION", "_NET_WM_WINDOW_TYPE_TOOLTIP", "_NET_WM_WINDOW_TYPE_MENU",
              "_NET_WM_WINDOW_TYPE_POPUP_MENU", "_NET_WM_WINDOW_TYPE_DROPDOWN_MENU")
# The shell's own parts (window classes = their names): never closed, minimized or activated by voice.
# New names here; their old names come from the library's transition table.
SHELL_PARTS = ("nfua-desktop", "nfua-taskbar", "nfua-tray", "nfua-actioncenter", "nfua-osd", wire.APP,
               "nfua-cad", "nfua-lockscreen")
HELP_CLASS = "nfua-voice-panel"          # window class of this app's own panel (cheat sheet, history)
SHELL_CLASSES = {"taskbar.py", "desktop.py", "xfdesktop", "xfce4-panel"} | {
    n for part in SHELL_PARTS for n in apps.names(part, "folder")}


def forced_dry_run(env=None):
    e = os.environ if env is None else env
    return (e.get(wire.ENV + "DRY_RUN") == "1" or automation.in_environ(e)
            or bool(legacy.getenv("NFUA_HARNESS", environ=e)) or bool(legacy.getenv(restart.TEST, environ=e)))


def _ancestors(pid, proc="/proc"):
    """The parent pids of PID up to init (empty when PID is gone)."""
    out = set()
    for _ in range(64):
        try:
            with open(os.path.join(proc, str(pid), "stat")) as f:
                pid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
        if pid <= 1 or pid in out:
            break
        out.add(pid)
    return out


def program(new):
    """The command of a program by its new name (nfua_common.apps: the old command while the app
    has not moved yet); the plain name when none is installed (shown by a dry run)."""
    return apps.command(new) or os.path.join(BIN, new)


class Window:
    def __init__(self, xid, instance, wclass, title, pid, types):
        self.xid, self.instance, self.wclass, self.title, self.pid, self.types = \
            xid, instance, wclass, title, pid, types

    def keys(self):
        return {self.instance.lower(), self.wclass.lower()} - {""}

    def as_dict(self):
        return {"xid": hex(self.xid), "class": [self.instance, self.wclass], "title": self.title, "pid": self.pid}


def list_windows(display=None):
    """The managed top-level windows (_NET_CLIENT_LIST) the user could mean: no desktop, dock,
    shell part or protected process."""
    out = []
    with x11.Display(display) as d:
        if not d.ok:
            return out
        skip = {d.atom(t) for t in SKIP_TYPES}
        for xid in d.cardinals(d.root, "_NET_CLIENT_LIST"):
            types = d.cardinals(xid, "_NET_WM_WINDOW_TYPE")
            if any(t in skip for t in types):
                continue
            cls = (d.text(xid, "WM_CLASS").split("\0") + ["", ""])[:2]
            pid = (d.cardinals(xid, "_NET_WM_PID") or [0])[0]
            w = Window(xid, cls[0], cls[1], d.text(xid, "_NET_WM_NAME") or d.text(xid, "WM_NAME"), pid, types)
            if w.keys() & SHELL_CLASSES:
                continue
            if pid and pid != os.getpid():
                try:
                    if protected.is_protected(pid):
                        continue
                except Exception:
                    pass
            out.append(w)
    return out


def windows_of(app, windows):
    """The windows that belong to `app`: WM_CLASS against the app's keys; Chrome / Electron app
    windows (instance crx_*) only for the app that names that instance; for a launcher without
    a window class of its own, a window titled with the app's name."""
    keys = app.wm_keys()
    hits = []
    for w in windows:
        wk = w.keys()
        if w.instance.lower().startswith("crx_") and w.instance.lower() not in keys:
            continue
        if wk & keys:
            hits.append(w)
    if hits or app.wm_class or app.steam_id:
        return hits
    names = {catalog_mod.norm(n) for n in [app.label] + app.aliases}
    names = {n for n in names if len(n) >= 5}
    for w in windows:
        title = catalog_mod.norm(w.title)
        if any(title == n or title.endswith(" " + n) for n in names):
            hits.append(w)
    return hits


class Executor:
    def __init__(self, dry_run=None, display=None, runner=None):
        self.dry_run = forced_dry_run() if dry_run is None else (dry_run or forced_dry_run())
        self.display = display
        self.runner = runner                 # tests: runner(kind, argv) instead of starting anything
        self.did = []
        self._env = None
        # tests on a private hidden screen may send the window-manager requests for real
        disp = display or os.environ.get("DISPLAY", "")
        self.real_x = not self.dry_run or (wire.env("TEST_REAL_X") == "1" and bool(disp)
                                           and disp not in restart.REAL_DISPLAYS and disp != ":")

    # ----------------------------------------------------------------- low-level steps --

    def env(self):
        if self._env is None:
            env, _ = restart.session_env(drop_prefixes=(wire.ENV,))
            self._env = env or restart.clean_env(drop_prefixes=(wire.ENV,))
        return self._env

    def _record(self, kind, **what):
        entry = dict(kind=kind, **what)
        self.did.append(entry)
        return entry

    def start(self, argv, name="app"):
        """A program the user asked for, in its own scope unit (outlives the daemon)."""
        self._record("start", argv=list(argv))
        if self.runner:
            return self.runner("start", list(argv))
        if self.dry_run:
            return True
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-").lower()[:30] or "app"
        ok, detail = restart.start_unit(list(argv), "%s-%s-%d" % (wire.APP, slug, os.getpid()), env=self.env(),
                                        fixed=False, scope=True)
        return ok

    def call(self, argv, timeout=10):
        """A short helper command (pactl, gdbus, loginctl); returns its stdout or None."""
        self._record("call", argv=list(argv))
        if self.runner:
            return self.runner("call", list(argv))
        if self.dry_run:
            return ""
        try:
            r = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, env=self.env())
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def query(self, argv, timeout=10):
        """A READ-ONLY helper command (setxkbmap -query, pactl list): it runs in a dry run too, so
        the dry run can tell what would happen; tests answer through the runner."""
        if self.runner:
            return self.runner("query", list(argv))
        try:
            r = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, env=self.env())
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def x_message(self, name, xid, values, what):
        """An EWMH request to the window manager."""
        self._record("x11", message=name, window=hex(xid), what=what)
        if self.runner:
            return self.runner("x11", [name, xid] + list(values))
        if not self.real_x:
            return True
        with x11.Display(self.display) as d:
            if not d.ok:
                return False
            vals = [d.atom(v) if isinstance(v, str) else v for v in values]
            d.root_message(name, xid or d.root, vals)
            x11._x().XSync(d.d, 0)
        return True

    def windows(self):
        return list_windows(self.display)

    def active(self):
        with x11.Display(self.display) as d:
            v = d.cardinals(d.root, "_NET_ACTIVE_WINDOW") if d.ok else []
        xid = v[0] if v else 0
        for w in self.windows():
            if w.xid == xid:
                return w
        return None

    # -------------------------------------------------------------------------- actions --

    def run(self, plan, cat):
        """Run every action of the plan; returns {"ok", "say", "did"}."""
        if not plan.get("ok"):
            return {"ok": False, "say": plan.get("say") or "Not a command", "did": []}
        say = plan.get("say", "")
        ok = True
        for act in plan.get("actions", []):
            fn = getattr(self, "do_" + act["do"], None)
            if fn is None:
                return {"ok": False, "say": "Unknown action %s" % act["do"], "did": self.did}
            res = fn(act, cat)
            if isinstance(res, str):                      # a message replaces the plan's text
                ok, say = False, res
            elif isinstance(res, dict) and res.get("say"):  # a better text for a done action
                say = res["say"]
        return {"ok": ok, "say": say, "did": self.did, "dry_run": self.dry_run}

    def do_launch(self, act, cat):
        app = cat.by_id.get(act["app"])
        if app is None:
            return "%s is gone" % act["name"]
        if not self.start(app.launch_argv(), app.name):
            return "Could not start %s" % app.label

    def do_url(self, act, cat):
        if not self.start(["xdg-open", act["url"]], "browser"):
            return "Could not open %s" % act["url"]

    def do_folder(self, act, cat):
        if not self.start(["xdg-open", act["path"]], "folder"):
            return "Could not open %s" % act["path"]

    def do_file_search(self, act, cat):
        self.start([program("nfua-search"), "--query", act["query"]], "search")

    def do_close(self, act, cat):
        app = cat.by_id.get(act["app"])
        wins = windows_of(app, self.windows()) if app else []
        if not wins:
            return "%s isn't open" % act["name"]
        for w in wins:
            self.x_message("_NET_CLOSE_WINDOW", w.xid, [0, 2], "close %s" % w.title)

    def do_minimize(self, act, cat):
        app = cat.by_id.get(act["app"])
        wins = windows_of(app, self.windows()) if app else []
        if not wins:
            return "%s isn't open" % act["name"]
        for w in wins:
            self.x_message("WM_CHANGE_STATE", w.xid, [3], "minimize %s" % w.title)     # IconicState

    def do_focus(self, act, cat):
        app = cat.by_id.get(act["app"])
        wins = windows_of(app, self.windows()) if app else []
        if not wins:
            return self.do_launch(act, cat)
        self._record("x11", message="_NET_ACTIVE_WINDOW", window=hex(wins[-1].xid), what="activate %s" % wins[-1].title)
        if self.runner:
            return self.runner("x11", ["_NET_ACTIVE_WINDOW", wins[-1].xid])
        if self.real_x:
            x11.activate(wins[-1].xid, display=self.display)

    def do_window(self, act, cat):
        op = act["op"]
        if op == "show_desktop":
            self.x_message("_NET_SHOWING_DESKTOP", 0, [1], "show desktop")
            return
        w = self.active()
        if w is None:
            return "No window is active"
        if op == "close":
            self.x_message("_NET_CLOSE_WINDOW", w.xid, [0, 2], "close %s" % w.title)
        elif op == "minimize":
            self.x_message("WM_CHANGE_STATE", w.xid, [3], "minimize %s" % w.title)
        elif op == "snap":
            self.snap(w, act["side"])
        elif op in ("maximize", "restore"):
            self.x_message("_NET_WM_STATE", w.xid,
                           [1 if op == "maximize" else 0, "_NET_WM_STATE_MAXIMIZED_VERT",
                            "_NET_WM_STATE_MAXIMIZED_HORZ", 2], "%s %s" % (op, w.title))

    def volume_now(self):
        """The default speaker's level in percent (first channel), None when unknown."""
        out = self.call(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
        m = re.search(r"(\d+)%", out) if isinstance(out, str) else None
        return int(m.group(1)) if m else None

    def do_volume(self, act, cat):
        """up / down: exactly `by` percent (default 10) from the current level, kept in 0..100
        (pactl directly: the volume keys of the shell's indicator round to multiples of their step).
        up unmutes."""
        op = act["op"]
        sink = "@DEFAULT_SINK@"
        if op in ("up", "down"):
            by = int(act.get("by") or 10)
            cur = self.volume_now()
            if cur is None:
                if self.dry_run or self.runner:
                    self.call(["pactl", "set-sink-volume", sink, "%s%d%%" % ("+" if op == "up" else "-", by)])
                    return None
                return "Could not read the volume"
            new = max(0, min(100, cur + by if op == "up" else cur - by))
            if op == "up":
                self.call(["pactl", "set-sink-mute", sink, "0"])
            self.call(["pactl", "set-sink-volume", sink, "%d%%" % new])
            self.show_volume()
            return {"say": "Volume %d%% (was %d%%)" % (new, cur)}
        if op == "mute":
            self.call(["pactl", "set-sink-mute", sink, "1"])
        elif op == "unmute":
            self.call(["pactl", "set-sink-mute", sink, "0"])
        elif op == "set":
            self.call(["pactl", "set-sink-mute", sink, "0"])
            self.call(["pactl", "set-sink-volume", sink, "%d%%" % act["value"]])
        self.show_volume()

    # ---------------------------------------------------------------- one app's sound --

    def sink_inputs(self):
        """The sound streams now (pactl's JSON list), [] when unknown."""
        out = self.query(["pactl", "-f", "json", "list", "sink-inputs"])
        try:
            data = json.loads(out) if isinstance(out, str) and out.strip() else []
        except ValueError:
            return []
        return data if isinstance(data, list) else []

    def app_streams(self, app):
        """The streams of APP: a stream from one of its windows' processes (or their children,
        e.g. a browser's audio helper), or one whose application name / program is the app's."""
        pids = {w.pid for w in windows_of(app, self.windows()) if w.pid}
        names = {catalog_mod.norm(n) for n in [app.name, app.label] + app.aliases} - {""}
        keys = app.wm_keys()
        out = []
        for si in self.sink_inputs():
            props = si.get("properties") or {}
            try:
                pid = int(props.get("application.process.id") or 0)
            except ValueError:
                pid = 0
            name = catalog_mod.norm(props.get("application.name") or "")
            binary = (props.get("application.process.binary") or "").lower()
            if (pid and pids and (pid in pids or _ancestors(pid) & pids)) or name in names or binary in keys:
                out.append(si)
        return out

    @staticmethod
    def _stream_percent(si):
        vol = si.get("volume") or {}
        for ch in vol.values():
            m = re.search(r"(\d+)%", str((ch or {}).get("value_percent", "")))
            if m:
                return int(m.group(1))
        return None

    def do_app_volume(self, act, cat):
        app = cat.by_id.get(act["app"])
        streams = self.app_streams(app) if app else []
        if not streams:
            return "%s is not playing any sound" % act["name"]
        op = act["op"]
        for si in streams:
            idx = str(si.get("index"))
            if op == "mute":
                self.call(["pactl", "set-sink-input-mute", idx, "1"])
            elif op == "unmute":
                self.call(["pactl", "set-sink-input-mute", idx, "0"])
            elif op == "set":
                self.call(["pactl", "set-sink-input-mute", idx, "0"])
                self.call(["pactl", "set-sink-input-volume", idx, "%d%%" % int(act["value"])])
            else:
                cur = self._stream_percent(si)
                by = int(act.get("by") or 10)
                if cur is None:
                    self.call(["pactl", "set-sink-input-volume", idx, "%s%d%%" % ("+" if op == "up" else "-", by)])
                else:
                    new = max(0, min(100, cur + by if op == "up" else cur - by))
                    self.call(["pactl", "set-sink-input-volume", idx, "%d%%" % new])

    # ----------------------------------------------------------- desktops, Game Mode --

    def desktop_count(self):
        """How many virtual desktops the window manager has (None when unknown)."""
        if not self.real_x:
            return None
        with x11.Display(self.display) as d:
            v = d.cardinals(d.root, "_NET_NUMBER_OF_DESKTOPS") if d.ok else []
        return v[0] if v else None

    def do_desktop(self, act, cat):
        op = act.get("op", "go")
        if op in ("next", "previous", "new"):              # the shell's own desktop commands (names, Task View)
            word = {"next": "right", "previous": "left", "new": "new"}[op]
            if self.call([program("nfua-alttab"), "--desktop", word]) is None:
                return "The desktops did not answer"
            return None
        n = int(act["n"])
        count = self.desktop_count()
        if count is not None and n > count:
            return "There is no desktop %d (%d in all)" % (n, count)
        if op == "move":
            w = self.active()
            if w is None:
                return "No window is active"
            self.x_message("_NET_WM_DESKTOP", w.xid, [n - 1, 2], "move %s to desktop %d" % (w.title, n))
            return None
        self.x_message("_NET_CURRENT_DESKTOP", 0, [n - 1, 0], "go to desktop %d" % n)

    def do_taskview(self, act, cat):
        if self.call([program("nfua-alttab"), "--taskview"]) is None:
            return "Task View did not answer"

    def workarea(self):
        """(x, y, width, height) of the current desktop's work area (without the taskbar), None
        when unknown."""
        if not self.real_x:
            return None
        with x11.Display(self.display) as d:
            if not d.ok:
                return None
            area = d.cardinals(d.root, "_NET_WORKAREA")
            cur = (d.cardinals(d.root, "_NET_CURRENT_DESKTOP") or [0])[0]
        if len(area) >= 4 * (cur + 1):
            return tuple(area[4 * cur:4 * cur + 4])
        return tuple(area[:4]) if len(area) >= 4 else None

    def frame_extents(self, xid):
        if not self.real_x:
            return (0, 0, 0, 0)
        with x11.Display(self.display) as d:
            v = d.cardinals(xid, "_NET_FRAME_EXTENTS") if d.ok else []
        return tuple(v[:4]) if len(v) >= 4 else (0, 0, 0, 0)

    def snap(self, w, side):
        """The window on the left / right half of the work area (unmaximized first)."""
        self.x_message("_NET_WM_STATE", w.xid, [0, "_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ", 2],
                       "unmaximize %s" % w.title)
        area = self.workarea()
        if area is None:
            self._record("x11", message="_NET_MOVERESIZE_WINDOW", window=hex(w.xid), what="snap %s %s" % (side, w.title))
            return True
        x, y, width, height = area
        left, right, top, bottom = self.frame_extents(w.xid)
        half = width // 2
        fx = x if side == "left" else x + width - half
        flags = (1 << 8) | (1 << 9) | (1 << 10) | (1 << 11) | (2 << 12) | 1      # x y w h, from a pager, NorthWest
        return self.x_message("_NET_MOVERESIZE_WINDOW", w.xid,
                              [flags, fx, y, max(1, half - left - right), max(1, height - top - bottom)],
                              "snap %s %s" % (side, w.title))

    def do_dnd(self, act, cat):
        """Do not disturb = the Notification Center's focus assist (its own --set)."""
        value = "off" if act["op"] == "off" else ("+%d" % act["minutes"] if act.get("minutes") else "on")
        if self.call([program("nfua-actioncenter"), "--set", "focus_assist=" + value]) is None:
            return "The Notification Center did not answer"

    def do_timer(self, act, cat):
        """A transient user timer (it outlives this daemon) that shows a notification."""
        title = "Reminder" if act.get("text") else "Timer"
        body = act["text"] if act.get("text") else "%s are up" % act.get("human", "%d s" % act["seconds"])
        unit = "%s-timer-%d-%d" % (wire.APP, int(time.time()), os.getpid())
        argv = ["systemd-run", "--user", "--collect", "--quiet", "--unit=" + unit,
                "--on-active=%ds" % int(act["seconds"]), "--timer-property=AccuracySec=1s",
                "--description=Voice Commands " + title.lower(),
                "notify-send", "--app-name=Voice Commands", "--urgency=critical", title, body]
        if self.call(argv) is None:
            return "Could not set the timer"

    # ------------------------------------------------------------------------ the Clock --

    def clock_list(self):
        """nfua-clock --list --json (read only), {} when the Clock is not there or does not answer."""
        argv = apps.run_args("nfua-clock", "--list", "--json")
        out = self.query(argv) if argv else None
        try:
            data = json.loads(out) if isinstance(out, str) and out.strip() else {}
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def live_timers(self):
        """The Clock's running and paused timers, the soonest end first."""
        ts = [x for x in self.clock_list().get("timers") or [] if x.get("state") in ("running", "paused")]
        return sorted(ts, key=lambda x: (x.get("state") != "running", x.get("left") or 0))

    def do_clock(self, act, cat):
        """A Clock command (nfua-clock, through nfua_common.apps); a timer falls back to this app's
        own notification timer when the Clock is not installed."""
        args = list(act["args"])
        if apps.command("nfua-clock") is None:
            fb = act.get("fallback")
            if fb:
                return getattr(self, "do_" + fb["do"])(fb, cat)
            return "The Clock is not installed"
        if act.get("need_label"):                       # "pause the timer": the one that ends first
            ts = self.live_timers()
            if ts:
                args.insert(1, ts[0]["label"])
            elif not (self.dry_run or self.runner):
                return "No timer is running"
        rc, out = self.run_cmd(apps.run_args("nfua-clock", *args))
        if rc != 0:
            try:
                why = json.loads(out).get("why")
            except (ValueError, AttributeError, TypeError):
                why = None
            return "Clock: %s" % (why or "refused")
        return None

    def do_clock_left(self, act, cat):
        ts = self.live_timers()
        if act.get("label"):
            want = catalog_mod.norm(act["label"])
            ts = [x for x in ts if catalog_mod.norm(x.get("label", "")) == want] or ts
        if not ts:
            return "No timer is running"
        parts = []
        for x in ts[:3]:
            m, sec = divmod(int(round(x.get("left") or 0)), 60)
            h, m = divmod(m, 60)
            left = ("%d:%02d:%02d" % (h, m, sec)) if h else ("%d:%02d" % (m, sec))
            parts.append("%s %s left%s" % (x.get("label") or "Timer", left, " (paused)" if x.get("state") == "paused" else ""))
        return {"say": "; ".join(parts)}

    def run_cmd(self, argv, timeout=10):
        """A command that changes something, with its exit code and output: (rc, stdout).
        Dry run / tests: recorded, (0, "") / the runner's answer."""
        self._record("call", argv=list(argv))
        if self.runner:
            r = self.runner("call", list(argv))
            return (0, r if isinstance(r, str) else "")
        if self.dry_run:
            return 0, ""
        try:
            r = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, env=self.env())
            return r.returncode, r.stdout
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, json.dumps({"why": str(exc)})

    def do_timer_cancel(self, act, cat):
        self.call(["systemctl", "--user", "stop", "%s-timer-*.timer" % wire.APP])

    LAYOUT_NAMES = {"english": "us", "american": "us", "us": "us", "usa": "us", "british": "gb", "uk": "gb",
                    "ukrainian": "ua", "ua": "ua", "russian": "ru", "german": "de", "polish": "pl", "french": "fr",
                    "spanish": "es", "italian": "it", "czech": "cz"}

    def layouts(self):
        out = self.query(["setxkbmap", "-query"])
        m = re.search(r"^layout:\s*(\S+)", out if isinstance(out, str) else "", re.M)
        return m.group(1).split(",") if m else []

    def do_layout(self, act, cat):
        names = self.layouts()
        if len(names) < 2:
            return "There is only one keyboard layout"
        if act.get("to"):
            code = self.LAYOUT_NAMES.get(act["to"].lower(), act["to"].lower())
            if code not in names:
                return "No %s keyboard layout (%s)" % (act["to"].title(), ", ".join(names) or "none")
            group = names.index(code)
        else:
            group = None
        self._record("x11", message="XkbLockGroup", what="layout %s" % (act.get("to") or "next"))
        if self.runner:
            return self.runner("x11", ["XkbLockGroup", group])
        if not self.real_x:
            return None
        with x11.Display(self.display) as d:
            if not d.ok:
                return "No display"
            if group is None:                               # wire.xkb(): argument types declared
                group = (wire.xkb_group(d.d) + 1) % max(1, len(names))
            wire.xkb().XkbLockGroup(d.d, 0x100, group)        # XkbUseCoreKbd
            x11._x().XSync(d.d, 0)
        return None

    def do_type(self, act, cat):
        """The words go to the active window as text, pasted by Dictation (nfua-dictate --type)."""
        if self.call([program("nfua-dictate"), "--type", act["text"]], timeout=15) is None:
            return "Could not type the text"

    def do_settings(self, act, cat):
        self.start([program("nfua-settings"), "--page", act["page"]], "settings")

    def do_gamemode(self, act, cat):
        flag = {"on": "--on", "off": "--off", "toggle": "--toggle"}[act["op"]]
        if self.call([program("nfua-gamemode"), flag], timeout=15) is None:
            return "Game Mode did not answer"

    def do_help(self, act, cat):
        """The panel (cheat sheet / recent commands): brought to the front when it is open."""
        for w in self.windows():
            if w.keys() & {HELP_CLASS}:
                self._record("x11", message="_NET_ACTIVE_WINDOW", window=hex(w.xid), what="activate the panel")
                if self.runner:
                    return self.runner("x11", ["_NET_ACTIVE_WINDOW", w.xid])
                if self.real_x:
                    x11.activate(w.xid, display=self.display)
                return None
        self.start(["/usr/bin/python3", os.path.join(wire.HERE, "panel.py"), "--tab", act.get("tab", "commands")],
                   "panel")

    def show_volume(self):
        """The shell's volume indicator at the new level (nfua-osd; changes nothing)."""
        self.call([program("nfua-osd"), "volume", "show"], timeout=5)

    def do_brightness(self, act, cat):
        """The PC's own brightness command when it has one (it shows the indicator itself), else the
        shell's indicator, which knows the devices and ranks them (laptop panel first, the same pick
        as the Action Center slider): `nfua-osd --get-brightness --json` names the default device,
        `nfua-osd brightness N --device ID` sets it and shows the level. A PC without a panel asks
        again with `--ddc` (DDC/CI monitors, ~1 s) and takes the first monitor."""
        n = int(act["value"])
        own = apps.command("brightness-toggle")
        if own:
            self.start([own, str(n)], "brightness")
            return None
        osd = apps.command("nfua-osd")
        if not osd:
            return "Brightness needs the volume and brightness indicator (nfua-osd)"
        device = self._brightness_device(osd, ddc=False) or self._brightness_device(osd, ddc=True)
        if not device:
            return "This PC has no brightness control"
        if self.call([osd, "brightness", str(n), "--device", device], timeout=15) is None:
            return "Could not change the brightness"
        return None

    def _brightness_device(self, osd, ddc):
        """The indicator's default device (its ranking), else its first DDC/CI monitor; None."""
        out = self.query([osd, "--get-brightness", "--json"] + (["--ddc"] if ddc else []), timeout=20 if ddc else 10)
        try:
            data = json.loads(out) if isinstance(out, str) and out.strip() else {}
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        if data.get("default"):
            return str(data["default"])
        if ddc:
            return next((str(d["id"]) for d in data.get("devices") or []
                         if isinstance(d, dict) and d.get("id") and d.get("type") == "ddc"), None)
        return None

    def do_screenshot(self, act, cat):
        self.start([program("snip")], "snip")

    def do_lock(self, act, cat):
        self.call(["loginctl", "lock-session"])

    def do_media(self, act, cat):
        out = self.call(["gdbus", "call", "--session", "--dest", "org.freedesktop.DBus", "--object-path",
                         "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.ListNames"])
        players = re.findall(r"'(org\.mpris\.MediaPlayer2\.[^']+)'", out if isinstance(out, str) else "")
        if self.dry_run and not players:
            players = ["org.mpris.MediaPlayer2.(player)"]
        if not players:
            return "No media player is running"
        target = players[0]
        if act["op"] in ("Pause", "Next", "Previous"):
            for p in players:                            # the one that is playing, when there is one
                st = self.call(["gdbus", "call", "--session", "--dest", p, "--object-path", "/org/mpris/MediaPlayer2",
                                "--method", "org.freedesktop.DBus.Properties.Get", "org.mpris.MediaPlayer2.Player",
                                "PlaybackStatus"])
                if isinstance(st, str) and "Playing" in st:
                    target = p
                    break
        self.call(["gdbus", "call", "--session", "--dest", target, "--object-path", "/org/mpris/MediaPlayer2",
                   "--method", "org.mpris.MediaPlayer2.Player." + act["op"]])


def run_text(text, cat=None, dry_run=None, display=None, context=None):
    """parse + execute one sentence (the --say path and the daemon's path). CONTEXT "clock" = said
    into the Clock's microphone button (its grammar first)."""
    import parse
    cat = cat or catalog_mod.Catalog.load()
    p = parse.plan(text, cat, context=context)
    ex = Executor(dry_run=dry_run, display=display)
    t0 = time.monotonic()
    res = ex.run(p, cat)
    res["heard"] = p.get("heard", "")
    res["text"] = text
    for key in ("fixed", "suggest"):
        if p.get(key):
            res[key] = p[key]
    res["ms"] = int((time.monotonic() - t0) * 1000)
    return res
