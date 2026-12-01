#!/usr/bin/env python3
"""Desktop for Xfce (replaces xfdesktop): wallpaper + icons of ~/Desktop.

    desktop.py                     run the desktop (one per X display; `launch` keeps it running)
    desktop.py --status            what it shows right now, as JSON; also when none is running
                                   ({"running": false, ...}); the exit code is 0 either way
    desktop.py --reload            read the settings and the folder again
    desktop.py --restart           start the program afresh in place (after editing its files)
    desktop.py --quit              stop it          (--force: even while files are being copied)
    desktop.py --toggle-icons      Alt+C: show / hide the icons      (--icons on|off)
    desktop.py --set-wallpaper FILE [--style fill|fit|stretch|center|tile|span]
    desktop.py --color '#rrggbb'   plain colour background
    desktop.py --arrange [name|size|type|date]     line the icons up (Sort by)
    desktop.py --import-xfdesktop  put the icons where xfdesktop had them
    desktop.py --personalize       open the Personalize window
    desktop.py --get KEY | --set KEY VALUE | --set KEY=VALUE ...
                                   look keys (deskhooks.py): wallpaper.image / .color / .mode /
                                   .style / .slideshow.folder / .interval_min / .shuffle,
                                   icon_size, label.*, margin (several in one go: all or nothing)
    desktop.py --keys [--json]     the table of those keys (README form; --json for editors);
                                   needs no running desktop and no screen
    desktop.py --next-background   slideshow: the next picture now
"""
import json
import os
import signal
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire                               # noqa: E402  (finds nfua_common)
wire.setup()
from wire import instance, server_path   # noqa: E402
from nfua_common import cli              # noqa: E402
COMMANDS = {"--status": "status", "--reload": "reload", "--restart": "restart", "--quit": "quit",
            "--toggle-icons": "icons toggle", "--refresh": "refresh", "--import-xfdesktop": "import",
            "--personalize": "personalize", "--next-background": "nextbg"}


def ask(message, timeout=6.0):
    """One command line to the running desktop -> its one-line answer; None when none runs,
    "" when one took the line and did not answer in time."""
    return wire.ask(message, timeout=timeout)


def client(argv):
    a = argv[0]
    if a in ("-h", "--help"):
        print(__doc__)
        return 0
    if a == "--status":                   # the shell-wide form (nfua_common.cli): JSON, exit 0
        try:
            sys.stdout.reconfigure(errors="replace")     # a file name that is not valid UTF-8
        except (AttributeError, ValueError):
            pass
        def stopped():                    # no desktop runs: the look it would show (key "apps")
            from nfua_common import theme
            return theme.status_fields("apps", has_light=True)
        import deskhooks as HK
        return cli.run_hooks(["--status"], wire.APP, HK.KEYS, wire.live_path(), HK.file_settings, stopped=stopped)
    if a in ("--get", "--set", "--keys"):  # the look keys (deskhooks.py): Settings' Personalisation page;
                                          # --keys [--json] = the key table, no desktop or screen needed
        import deskhooks as HK
        return cli.run_hooks(argv, wire.APP, HK.KEYS, wire.live_path(), HK.file_settings,
                             write_many=HK.write_many, write=lambda k, v: HK.write_many({k: v}))
    if a in COMMANDS:
        msg = COMMANDS[a]
        if a == "--quit" and "--force" in argv:
            msg += " force"
        if a == "--restart" and "--force" in argv:
            msg += " force"
    elif a == "--icons" and len(argv) > 1 and argv[1] in ("on", "off", "toggle"):
        msg = "icons " + argv[1]
    elif a == "--set-wallpaper" and len(argv) > 1:
        style = argv[argv.index("--style") + 1] if "--style" in argv and argv.index("--style") + 1 < len(argv) else ""
        msg = "wallpaper " + json.dumps({"image": os.path.abspath(os.path.expanduser(argv[1])), "style": style})
    elif a == "--color" and len(argv) > 1:
        msg = "wallpaper " + json.dumps({"image": "", "color": argv[1]})
    elif a == "--arrange":
        msg = "arrange " + (argv[1] if len(argv) > 1 else "")
    elif a == "--select" and len(argv) > 1:
        msg = "select " + json.dumps(argv[1:])
    else:
        print("unknown option %s (see --help)" % a, file=sys.stderr)
        return 2
    reply = ask(msg)
    if reply is None:
        print("nfua-desktop is not running", file=sys.stderr)
        return 1
    if reply == "":
        print("nfua-desktop is running but did not answer", file=sys.stderr)
        return 1
    reply = reply.strip()
    if reply:
        print(reply)
    return 0 if not reply.startswith("error") else 3


# =============================================================================================
def take_lock():
    """The lifetime lock of this display's desktop -> fd, or None when another copy holds it.
    A restart in place (`--restart`: the same process starts the program afresh) hands its
    lock to the new program image, so no other start can slip in between."""
    path = wire.lock_file()
    handed = wire.pop_env("LOCK_FD")
    if handed.isdigit():
        try:
            a, b = os.fstat(int(handed)), os.stat(path)
            if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino):
                os.set_inheritable(int(handed), False)
                return int(handed)
        except OSError:
            pass
    # app= only names us in the library's display gate line ("nfua-desktop: no X display ..., exit 75"):
    # the lock waits for X at the first Qt GUI import (run) and exits 75 when it never answers
    return instance.lock(app=wire.APP, path=path)


def message_handler_installed():
    """True when a Python Qt message handler is in force (it must not be: see run)."""
    from PyQt6.QtCore import qInstallMessageHandler
    prev = qInstallMessageHandler(None)
    if prev is not None:
        qInstallMessageHandler(prev)
    return prev is not None


_EXCLUDED_COVER_CLASSES = frozenset({"nfua-desktop", "xfdesktop", "nfua-taskbar", "xfce4-panel"})


def desktop_obscured(view):
    """True when the desktop window is hidden, minimized, zero-sized,
    or covered by the active X11 client window (maximized single-monitor or covering ::trash)."""
    if view is None:
        return True
    if not view.isVisible() or view.isMinimized():
        return True
    if view.width() <= 0 or view.height() <= 0:
        return True
    try:
        from nfua_common import x11
        if not x11.platform_is_x11():
            return False
        xw = x11.cached_wins()
        if xw is None or not xw.ok:
            return False
        wid = xw.active_window()
        if not wid or wid < x11.MIN_CLIENT_XID:
            return False
        wtypes = xw.cardinals(wid, "_NET_WM_WINDOW_TYPE")
        if wtypes and (xw.atom("_NET_WM_WINDOW_TYPE_DESKTOP") in wtypes
                       or xw.atom("_NET_WM_WINDOW_TYPE_DOCK") in wtypes):
            return False
        res_name, res_class = xw.wm_class(wid)
        if res_name.lower() in _EXCLUDED_COVER_CLASSES or res_class.lower() in _EXCLUDED_COVER_CLASSES:
            return False
        geom = xw.window_geometry(wid)
        if geom is None:
            return False
        wx, wy, ww, wh, viewable = geom
        if not viewable or ww <= 0 or wh <= 0:
            return False
        if len(xw.monitors()) <= 1:
            states = xw.cardinals(wid, "_NET_WM_STATE")
            if states and xw.atom("_NET_WM_STATE_MAXIMIZED_HORZ") in states \
                    and xw.atom("_NET_WM_STATE_MAXIMIZED_VERT") in states:
                return True
        if getattr(view, "lay", None) is not None and "::trash" in getattr(view, "items", {}) \
                and "::trash" in view.lay.pos:
            dpr = float(view.devicePixelRatioF() or 1.0)
            origin = view.geometry().topLeft()
            rc = view.cell_rect("::trash")
            tx1 = int(round((rc.x() + origin.x()) * dpr))
            ty1 = int(round((rc.y() + origin.y()) * dpr))
            tx2 = int(round((rc.x() + rc.width() + origin.x()) * dpr))
            ty2 = int(round((rc.y() + rc.height() + origin.y()) * dpr))
            if wx <= tx1 and wy <= ty1 and (wx + ww) >= tx2 and (wy + wh) >= ty2:
                return True
    except Exception:
        return False
    return False


def should_poll_trash(view, game_active_fn=None):
    """Gate for the periodic Recycle Bin poll (Perf P1-16): skip when desktop icons are hidden,
    when the Recycle Bin icon is disabled, when Game Mode / fullscreen is active, or when obscured."""
    if view is None or not view.shown():
        return False
    if not view.cfg.get("special", {}).get("trash", True):
        return False
    if desktop_obscured(view):
        return False
    if game_active_fn is None:
        from nfua_common import gameactive
        game_active_fn = gameactive.is_game_in_front
    try:
        if game_active_fn():
            return False
    except Exception:
        pass
    return True


def make_trash_poll_handler(view, host, game_active_fn=None):
    """Return the gated local-only callback for the periodic Recycle Bin timer."""
    def poll_trash():
        if not should_poll_trash(view, game_active_fn=game_active_fn):
            return False
        return host.refresh_trash_icon(local_only=True)
    return poll_trash


def run():
    if not os.environ.get("DISPLAY"):
        print("no DISPLAY", file=sys.stderr)
        return 0

    import config as C
    log_path = C.LOG

    def refuse(text):
        """Never a second desktop on one display: say why and end.  Exit code 0, so the
        launcher neither starts it again nor starts xfdesktop beside the one that is there."""
        print("nfua-desktop: " + text)
        if log_path != "-":
            try:
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(time.strftime("%F %T ") + "not started: " + text + "\n")
            except OSError:
                pass
        return 0

    lock = take_lock()
    if lock is None:
        return refuse("already running on this display")
    held = ask(instance.PING, 1.5)
    if held is not None:                   # nobody has the lock, yet the socket is taken
        return refuse("a desktop holds this display's socket and %s; not starting a second one"
                      % ("answers (a copy from before the lock existed)" if held else
                         "does not answer (hung or stopped). End it first by its process number: "
                         "pgrep -af nfua-desktop/desktop.py shows it, then kill <that number>"))
    if log_path != "-":
        try:
            os.makedirs(os.path.dirname(log_path), exist_ok=True)
            if os.path.exists(log_path) and os.path.getsize(log_path) > 1024 * 1024:
                os.replace(log_path, log_path + ".old")
            f = open(log_path, "a", buffering=1, encoding="utf-8", errors="replace")
            sys.stdout = sys.stderr = f
        except OSError:
            pass

    def log(msg):
        sys.stdout.write(time.strftime("%F %T ") + msg.rstrip("\n") + "\n")
        sys.stdout.flush()

    def excepthook(etype, value, tb):
        import traceback
        log("ERROR " + "".join(traceback.format_exception(etype, value, tb)))
    sys.excepthook = excepthook
    import threading
    threading.excepthook = lambda args: excepthook(args.exc_type, args.exc_value, args.exc_traceback)
    t0 = time.time()

    from PyQt6.QtCore import QFileSystemWatcher, QLoggingCategory, QStandardPaths, QTimer
    from nfua_common.qt.instance import QtLineServer
    from PyQt6.QtWidgets import QApplication, QToolTip

    # No Python Qt message handler (2026-11-20): Qt calls it on the thread that warns, a picture
    # decode thread too, and running any Python there needs the GIL while the GUI thread may hold
    # it inside a Qt call that waits for that thread: a freeze with 0 CPU (found in Photo Viewer).
    # Qt's own handler (C++, thread-safe) writes to stderr = the journal; the portal noise goes off
    # by category here.
    QLoggingCategory.setFilterRules("qt.qpa.services.warning=false\nqt.qpa.services.debug=false")
    QApplication.setDesktopFileName("nfua-desktop")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("nfua-desktop")
    app.setApplicationDisplayName("")
    app.setQuitOnLastWindowClosed(False)

    import bridge
    bridge.log = log
    import deskhooks as HK
    import fswatch
    import layout as L
    import menus
    import wallpaper as WP
    from bridge import core, XT
    from view import DesktopView

    ex_cfg = bridge.setup(app)
    settings, error = C.load()
    if error:
        log("settings: " + error)
    first_start = not os.path.exists(C.CONFIG) and not os.path.exists(C.POSITIONS)
    if first_start:                                   # take over xfdesktop's wallpaper once
        prim = app.primaryScreen()
        wp = WP.xfdesktop_background(prim.name() if prim is not None else None)
        if wp is None:                                # nothing of xfdesktop's: the default stays
            log("first start: xfdesktop had no background, the default stays (%s)"
                % (settings["wallpaper"].get("image") or settings["wallpaper"].get("color")))
        else:
            try:
                C.set_keys({"wallpaper": wp})
                settings["wallpaper"].update(wp)
                log("took over xfdesktop's background: %s" % json.dumps(wp))
            except OSError as ex:
                log("could not write %s: %s" % (C.CONFIG, ex))

    desk_dir = os.path.expanduser(settings.get("desktop_dir") or "") or \
        QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation) or \
        os.path.join(core.HOME, "Desktop")
    desk_dir = os.path.abspath(desk_dir)
    try:
        os.makedirs(desk_dir, exist_ok=True)
    except OSError as ex:
        log("desktop folder %s: %s" % (desk_dir, ex))
    if first_start:                                   # a fresh account: App Installer on its Desktop
        import launchers
        put = launchers.first_start_shortcuts(desk_dir, C.FIRST_START_SHORTCUTS, C.FIRST_START_STATE)
        if put:
            log("first start: shortcuts put on the desktop: %s" % ", ".join(put))

    host = bridge.Host(ex_cfg, desk_dir)
    import snapshots
    recovered = snapshots.recover(C.POSITIONS, C.CONFIG_DIR)     # a damaged positions.json: the newest snapshot
    store = L.Store(C.POSITIONS)
    view = DesktopView(host, settings, store)
    if recovered is not None:
        log("positions.json was damaged: icon positions restored from %s" % snapshots.describe(recovered))
        QTimer.singleShot(3000, lambda: view.notify("The icon positions file was damaged. Restored the layout from "
                                                    + snapshots.describe(recovered) + "."))
    view.error = error
    host.menu_hooks.append(lambda m: menus.item_hook(view, m))
    scr = app.primaryScreen()
    if scr is not None:                               # dialogs of the hidden window open mid-screen
        g = scr.availableGeometry()
        host.resize(900, 600)
        host.move(g.x() + (g.width() - 900) // 2, g.y() + (g.height() - 600) // 2)

    # ------------------------------------------------------------------ what is watched
    reload_cfg = QTimer(singleShot=True, interval=250)
    follow_ex = QTimer(singleShot=True, interval=400)
    trash_timer = QTimer(singleShot=True, interval=300)
    watcher = QFileSystemWatcher()
    state = {"cfg_sig": None, "quitting": False}

    def sig(path):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def watch_paths():
        want = [C.CONFIG_DIR, os.path.dirname(str(core.CFG_PATH))]
        for d in bridge.local_trash_dirs():
            files = os.path.join(d, "files")
            want.append(files if os.path.isdir(files) else d)
        os.makedirs(C.CONFIG_DIR, exist_ok=True)
        have = set(watcher.directories())
        for p in want:
            if p not in have and os.path.isdir(p):
                watcher.addPath(p)

    def dir_changed(path):
        if path == C.CONFIG_DIR:
            if sig(C.CONFIG) != state["cfg_sig"]:
                reload_cfg.start()
        elif path == os.path.dirname(str(core.CFG_PATH)):
            follow_ex.start()
        else:
            trash_timer.start()
            watch_paths()

    def do_reload_cfg():
        if sig(C.CONFIG) == state["cfg_sig"]:
            return                               # our own write (view.change), already applied
        new, err = C.load()
        state["cfg_sig"] = sig(C.CONFIG)
        view.error = err
        if err:
            log("settings: " + err)
        if new != dict(settings):
            settings.clear()
            settings.update(new)
            view.apply_settings()
            log("settings reloaded")

    def do_follow_ex():
        s = sig(str(core.CFG_PATH))
        if s == state.get("ex_sig"):
            return
        state["ex_sig"] = s
        host.follow_explorer_cfg()
        view.apply_settings()

    state["cfg_sig"] = sig(C.CONFIG)
    state["ex_sig"] = sig(str(core.CFG_PATH))
    reload_cfg.timeout.connect(do_reload_cfg)
    follow_ex.timeout.connect(do_follow_ex)
    trash_timer.timeout.connect(lambda: host.refresh_trash_icon(local_only=True))
    # network shares' bins (audit H-10): Explorer announces changes via on_trash_full_change;
    # the periodic desktop poll is strictly gated (icons visible, not fullscreen/Game Mode,
    # not obscured) and local-only (Perf P1-16: never stats or probes network mounts on a timer).
    if hasattr(XT, "on_trash_full_change"):
        XT.on_trash_full_change(host.refresh_trash_icon)
        trash_poll = QTimer(interval=int(getattr(XT, "NET_FULL_TTL", 30) * 1000))
        trash_poll.timeout.connect(make_trash_poll_handler(view, host))
        trash_poll.start()
    watcher.directoryChanged.connect(dir_changed)
    watch_paths()
    orig_change = view.change

    def change(changes):                 # our own writes of config.json are not "the file changed"
        orig_change(changes)
        state["cfg_sig"] = sig(C.CONFIG)
    view.change = change

    # settings files: inotify also sees a file rewritten in place (an editor's plain Save), which
    # the folder watcher above does not
    watches = []
    for folder, fname, timer in ((C.CONFIG_DIR, os.path.basename(C.CONFIG), reload_cfg),
                                 (os.path.dirname(str(core.CFG_PATH)), os.path.basename(str(core.CFG_PATH)), follow_ex)):
        if os.path.isdir(folder):
            w = fswatch.Watch(folder)
            if w.ok():
                w.changed.connect(lambda name, fname=fname, timer=timer: timer.start() if name == fname else None)
                watches.append(w)

    fs = fswatch.Watch(desk_dir)
    if fs.ok():
        fs.renamed.connect(view.note_rename)
        fs.changed.connect(lambda _name: host.reload_timer.start(350))
        fs.gone.connect(lambda: host.reload_timer.start(1000))
    else:
        log("inotify not available: thumbnails of files changed in place update on Refresh only")

    # ------------------------------------------------------------------ commands
    def health():
        out = {"pid": os.getpid(), "uptime_s": int(time.time() - t0)}
        try:
            with open("/proc/self/status") as f:
                for ln in f:
                    if ln.startswith("VmRSS:"):
                        out["rss_mb"] = int(ln.split()[1]) // 1024
                    elif ln.startswith("Threads:"):
                        out["threads"] = int(ln.split()[1])
            out["fds"] = len(os.listdir("/proc/self/fd"))
        except (OSError, ValueError):
            pass
        return out

    def busy():
        return len(bridge.EX.JOBS)

    def windows():
        """Menus and dialogs open right now, with where their entries / buttons are on screen
        (screen pixels).  Lets `--status` show what the desktop is asking, and tests click it."""
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QAbstractButton, QDialog, QLabel, QMenu, QMessageBox
        dpr = view.devicePixelRatioF()

        def rect(w, r=None):
            r = w.rect() if r is None else r
            tl = w.mapToGlobal(r.topLeft())
            return [int(round(tl.x() * dpr)), int(round(tl.y() * dpr)),
                    int(round(r.width() * dpr)), int(round(r.height() * dpr))]
        menus_open, dialogs, tips = [], [], []
        for w in app.topLevelWidgets():
            if not w.isVisible() or w is view:
                continue
            if w.windowType() == Qt.WindowType.ToolTip:
                if isinstance(w, QLabel):
                    tips.append(w.text())
            elif isinstance(w, QMenu):
                menus_open.append({"_w": w, "rect": rect(w), "entries": [
                    {"text": a.text(), "rect": rect(w, w.actionGeometry(a)), "enabled": a.isEnabled(),
                     "checked": a.isChecked() if a.isCheckable() else None, "submenu": a.menu() is not None,
                     "icon": not a.icon().isNull()}
                    for a in w.actions() if not a.isSeparator()]})
            elif isinstance(w, QDialog) or w.isWindow():
                d = {"title": w.windowTitle(), "class": type(w).__name__, "rect": rect(w)}
                if isinstance(w, QMessageBox):
                    d["text"] = w.text()
                d["buttons"] = [{"text": b.text(), "rect": rect(b)} for b in w.findChildren(QAbstractButton)
                                if b.isVisible() and b.text()]
                d["labels"] = [lb.text() for lb in w.findChildren(QLabel) if lb.isVisible() and lb.text()][:20]
                dialogs.append(d)
        top = app.activePopupWidget()            # the innermost open (sub)menu comes last
        menus_open.sort(key=lambda m: m.pop("_w") is top)
        return {"menus": menus_open, "dialogs": dialogs, "tooltip": tips[0] if tips else None}

    def restart():
        log("restarting in place")
        view._save_positions()
        server.close()
        sys.stdout.flush()
        os.set_inheritable(lock, True)            # the new program image keeps the lock
        os.environ["NFUA_DESKTOP_LOCK_FD"] = str(lock)
        os.execv(sys.executable, [sys.executable, os.path.join(HERE, "desktop.py")])

    def status_fields():
        st = view.status()
        st.update(desktop_dir=desk_dir, config=C.CONFIG, config_error=view.error, log=log_path,
                  jobs=busy(), health=health(), explorer=bridge.EXPLORER_DIR,
                  window=int(view.winId()), inotify=fs.ok(), socket=server_path())
        st.update(windows())
        st.update(bridge.theme_fields())      # the look of the menus and dialogs (key "apps")
        st["python_message_handler"] = message_handler_installed()
        st["layout_snapshots"] = len(view.snapshots())
        st["undo_arrange"] = view.can_undo_arrange()
        st["folder_icons"] = getattr(core, "folder_icons", lambda: None)()   # the Explorer's set, followed
        return st

    def handle(line):
        cmd, _, arg = line.strip().partition(" ")
        if cmd == "ping":
            return "ok"
        if cmd == "status":
            return cli.serve_hook("STATUS", HK.KEYS, settings=lambda: settings, apply=None,
                                  state=status_fields)
        if cmd == "reload":
            state["cfg_sig"] = None
            do_reload_cfg()
            host.follow_explorer_cfg()
            view.apply_settings()
            view.refresh()
            return "ok"
        if cmd == "refresh":
            view.refresh()
            return "ok"
        if cmd in ("quit", "restart"):
            if busy() and "force" not in arg:
                return "error: %d file operation(s) still running; wait, or add --force" % busy()
            state["quitting"] = True               # the answer goes out first, then it happens
            return "ok", (lambda: QTimer.singleShot(50, restart if cmd == "restart" else (lambda: app.exit(0))))
        if cmd == "icons":
            on = (not view.shown()) if arg == "toggle" else arg == "on"
            view.set_icons_shown(on)
            return "shown" if view.shown() else "hidden"
        if cmd == "wallpaper":
            try:
                data = json.loads(arg)
            except ValueError:
                return "error: bad arguments"
            new = {}
            if "image" in data:
                if data["image"] and not os.path.isfile(data["image"]):
                    return "error: no such file: %s" % data["image"]
                if data["image"] and WP.read_image(data["image"]) is None:
                    return "error: not a picture: %s" % data["image"]
                new["image"] = data["image"]
            if data.get("style"):
                if data["style"] not in dict(WP.STYLES):
                    return "error: style is one of " + ", ".join(k for k, _t in WP.STYLES)
                new["style"] = data["style"]
            if data.get("color"):
                from PyQt6.QtGui import QColor
                if not QColor(data["color"]).isValid():
                    return "error: not a colour: %s" % data["color"]
                new["color"] = QColor(data["color"]).name()
            changes = {"wallpaper": new}
            if new.get("image"):
                hist = [new["image"]] + [p for p in settings.get("wallpaper_history", []) if p != new["image"]]
                changes["wallpaper_history"] = hist[:5]
            view.change(changes)
            return "ok"
        if cmd == "arrange":
            if arg and arg not in ("name", "size", "type", "date"):
                return "error: name, size, type or date"
            view.arrange(arg or None, False if arg else None)
            return "ok"
        if cmd == "import":
            return "%d positions taken over" % view.import_xfdesktop()
        if cmd == "personalize":
            menus.personalize(view)
            return "ok"
        if cmd == "nextbg":
            return "ok" if view.next_background() else "error: no slideshow running"
        if cmd == "select":
            try:
                names = json.loads(arg)
            except ValueError:
                return "error: bad arguments"
            view.select_ids([n for n in names if n in view.items], "set")
            if names and names[0] in view.items:
                view.set_current(names[0])
            return "ok"
        return "error: unknown command"

    def command(line, _pid):
        """One line in, one line out (nfua_common.instance).  STATUS is the shell-wide status
        hook, PING is answered by the server itself, everything else is the desktop's own."""
        try:
            reply = cli.serve_hook(line, HK.KEYS, settings=lambda: settings,
                                   apply=lambda k, v: view.change(HK.changes_of({k: v}, settings)),
                                   apply_many=lambda values: view.change(HK.changes_of(values, settings)),
                                   state=status_fields)
            if reply is not None or line == instance.PING:
                return reply
            return handle(line)
        except Exception as ex:
            excepthook(type(ex), ex, ex.__traceback__)
            return "error: %r" % (ex,)

    server = QtLineServer(server_path(), command, parent=app)
    if not server.listen():                  # someone answers there after all: never two desktops
        log("another desktop answers on %s: not starting a second one" % server_path())
        sys.stdout.flush()
        os._exit(0)

    # ------------------------------------------------------------------ signals, start
    def on_signal(signum, _frame):
        QTimer.singleShot(0, lambda s=signum: (log("signal %d: quitting" % s), app.exit(0)))
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGHUP, lambda *_: QTimer.singleShot(0, lambda: (log("signal 1: reloading"),
                                                                          handle("reload"))))
    # Python runs a signal handler only when its own code runs, and Qt waits in C.  So a signal
    # also writes a byte to a socket Qt watches, which wakes the loop at once; nothing ticks
    # while the desktop is idle (a once-a-second timer did this before).
    import socket as _socket
    from PyQt6.QtCore import QSocketNotifier
    sig_r, sig_w = _socket.socketpair()
    sig_r.setblocking(False)
    sig_w.setblocking(False)
    signal.set_wakeup_fd(sig_w.fileno(), warn_on_full_buffer=False)
    sig_note = QSocketNotifier(sig_r.fileno(), QSocketNotifier.Type.Read, app)

    def sig_woke(*_a):
        try:
            while sig_r.recv(64):
                pass
        except OSError:
            pass
    sig_note.activated.connect(sig_woke)

    def formats_changed():
        """The Region page of Settings changed how numbers and dates are written: the notes
        shown on icons (size, date) and the Host's rows are made again at once."""
        try:
            bridge.EX.refresh_formats()
        except Exception as ex:
            log("refresh_formats: %r" % (ex,))
        QToolTip.hideText()
        view.viewport().update()
        log("regional format changed")
    fmt = getattr(bridge.core, "FMT", None)
    if fmt is not None and hasattr(fmt, "on_change") and hasattr(bridge.EX, "refresh_formats"):
        try:
            fmt.on_change(formats_changed)
        except Exception as ex:
            log("format changes are not followed: %r" % (ex,))

    def retire_xfdesktop():
        """Two desktops must never run at once.  If xfdesktop is (again) running on this display
        (something put it back into the login start list), it is asked to quit."""
        import subprocess
        mine = (os.environ.get("DISPLAY") or "").split(".")[0]
        found = []
        try:
            out = subprocess.run(["pgrep", "-u", str(os.getuid()), "-x", "xfdesktop"],
                                 capture_output=True, text=True, timeout=3).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return
        for p in out:
            try:
                with open("/proc/%s/environ" % p, "rb") as f:
                    env = dict(e.split(b"=", 1) for e in f.read().split(b"\0") if b"=" in e)
            except OSError:
                continue
            if env.get(b"DISPLAY", b"").decode().split(".")[0] == mine:
                found.append(int(p))
        if not found:
            return
        log("xfdesktop is running too (pid %s): asking it to quit. If it is in the login start list "
            "again, run install.py to take it out." % ", ".join(map(str, found)))
        try:
            subprocess.Popen(["xfdesktop", "--quit"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass

        def make_sure():
            for pid in found:
                try:
                    with open("/proc/%d/comm" % pid) as f:
                        if f.read().strip() == "xfdesktop":
                            os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
        QTimer.singleShot(4000, make_sure)

    view.show()
    QTimer.singleShot(1000, view.ensure_mapped_geometry)
    QTimer.singleShot(3000, view.ensure_mapped_geometry)
    QTimer.singleShot(300, retire_xfdesktop)
    QTimer.singleShot(6000, retire_xfdesktop)
    log("started in %d ms: %s, %d x %d cells, explorer %s" % (
        (time.time() - t0) * 1000, desk_dir, view.lay.cols, view.lay.rows, bridge.EXPLORER_DIR))
    app.exec()
    view._save_positions()
    server.close()
    try:
        from nfua_common import x11
        x11.close_cached_wins()
    except Exception:
        pass
    log("stopped")
    sys.stdout.flush()
    # leave at once: a worker stuck on a dead network share must not keep the process alive
    os._exit(0)


if __name__ == "__main__":
    args = sys.argv[1:]
    sys.exit(client(args) if args else run())
