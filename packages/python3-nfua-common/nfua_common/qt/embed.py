"""Embedding a shell app's main window in a host window (Computer Management): the APP's half.

Since 0.1.26 (standard library + PyQt6 only, X11 only; the command-line half without Qt is
`nfua_common/embed.py`). Proposed, spiked and tested by the Computer Management chat
(<apps>/nfua-compmgmt: DESIGN.md, spike/RESULTS.txt, tests/); reviewed and tested on hidden
screens here (tests/hidden_embed.py). Nothing here looks at agent-session markers (`nfua_common.automation`)
or writes a file: the host passes the session's environment
and each app's own gate decides.

The host starts the app as

    <app> [its usual arguments] --embed-into SLOT --embed-top TOP

SLOT is a native window of the host: the app's main window is created INSIDE it (Qt then treats
the window as an XEmbed client). TOP is the host's top-level window: the app's dialogs are made
transient for it, so the window manager keeps them above Computer Management and centres them.

In the app, four places:

    spec = nfua_common.embed.parse(sys.argv)   # run.py, first thing; None when not embedded
    # when spec is set: no single-instance lock, no hand-over, no socket server
    #                   (an embedded copy lives next to a normal window of the same app)
    embed.attach(win, spec, command=command, quit=quit_now,
                 tree=win.nav, toolbar=win.toolbar, pane=win.pane_widget)   # instead of win.show()
    if not embed.is_embedded(win): save the window's place / splitter / pane visibility
                                     # (closeEvent: an embedded window's place is the host's)

`command(line, pid)` is the app's own socket dispatcher (SHOW, SELECT<TAB>x, STATUS, GET, SET, DO
...); its answers go back to the host. `quit` is the app's own way out (it may call app.quit(): the
loop is ended with QCoreApplication.exit() afterwards in any case, because app.quit() does not end
it for an embedded window, see below). `tree` (optional) is the app's navigation QTreeWidget: it
is hidden and its items appear in the host's console tree; `toolbar` (optional): hidden, its
buttons appear in the host's toolbar (MMC's own buttons Back, Forward, Console Tree, Action Pane, Help are tagged
"std" and the host uses its own); the menu bar is always hidden and its menus appear in the
host's menus. `pane` (optional) is the app's own Actions pane widget: the host then shows none,
and @PANE shows or hides it WITHOUT touching the app's saved setting.

Wire (UTF-8 lines; stdin = from the host, stdout = to the host; stdin closed = quit at once).
attach() keeps the wire for itself: the protocol writes go to a copy of file descriptor 1 and
fd 1 itself is pointed at stderr, so a stray print() of the app (or of a library) cannot
corrupt the wire; it lands in the host's log with the rest of stderr (0.1.26 review).

  host -> app   any line `command` understands             -> "R <its answer>"   (in order)
                @MENUS [N]       -> "MENUS <json>"   menus of the hidden menu bar, icons N px
                @TOOLBAR [N]     -> "TOOLBAR <json>"
                @TREE [N]        -> "TREE <json>"
                @TRIGGER <id>    -> "R OK" | "R ERR <reason>"   (a menu or toolbar action)
                @TREESEL <path>  -> "R OK" | "R ERR <reason>"   path = child indexes, "0/2/1"
                @FOCUS first|last -> "R OK"   the first / last widget in the Tab chain takes focus
                @KEYS k1 k2 ...  (no answer) keys that belong to the HOST's menus ("alt+a", "F10"):
                                 pressed in the app they are not handled here but sent back as
                                 "KEY <k>" (the menu bar they used to open is hidden)
                @PANE 0|1        -> "R OK"   hide / show the app's Actions pane (not saved)
                @QUIT            -> the app's quit
  app -> host   "EMBED <json>" once, when shown: {"proto": 1, "wid", "pid", "app", "pane", "tree",
                "toolbar"}
                "MENUS <json>" / "TOOLBAR <json>" / "TREE <json>" again whenever they change
                (coalesced, 150 ms), "TREESEL <path>" when the app's own selection moves,
                "KEY <k>" for a key named by @KEYS.
  JSON: menus [{"title", "items": [item...]}]; item {"id", "text", "on", "chk", "checked",
        "key", "icon", "sub": [item...] (submenu, no id), "sep": 1}; tree {"t", "i", "x"
        (expanded), "on", "p" (path), "k": [children]}; "icon" = base64 PNG (N x N device px)
        or null.

Findings this follows (spike, Qt 6.10.2 / PyQt 6.10.2 / xfwm4 4.20, hidden screens):
  * the window must be created inside SLOT (`windowHandle().setParent(QWindow.fromWinId(SLOT))`
    before show): wrapping an already shown top-level flashes it as a window of its own first;
  * an embedded QWindow is not a top-level for Qt: closing it does not end the event loop
    (quitOnLastWindowClosed), and app.quit() does not either (Qt tries to close every top-level
    QWindow first, and the two foreign host windows count as top-levels); only
    QCoreApplication.exit() ends it;
  * dialogs get WM_TRANSIENT_FOR = the embedded window (not a top-level): the window manager
    then does not keep them above the host; set the host's TOP as their transient parent;
  * a write to a closed stdout must never raise inside the stdin handler (BrokenPipe after the
    host died made the handler fire forever: stdin stays readable at EOF);
  * the keyboard needs the HOST's half (XEMBED_REQUEST_FOCUS, a focus proxy): nothing to do here.
Added in the library review (0.1.26): a line whose handling raises answers "R ERR <what>"
instead of reaching PyQt's excepthook (which aborts the process); a spurious wake-up of the
stdin notifier (EAGAIN) is not taken for EOF; the loop ends through leave.quit_loop(), the
same call the rest of the library uses; attach() refuses any platform but xcb (RuntimeError,
the host then falls back to the app's own window). 0.1.27: a write that fails (host gone) marks
the wire dead quietly: no "Exception ignored ... BrokenPipeError" on stderr (Event Viewer chat).
"""

import base64
import json
import os
import sys

from nfua_common.embed import OPTIONS, Spec, parse  # noqa: F401  (one import for apps that want both)
from nfua_common.qt import leave

from PyQt6.QtCore import QBuffer, QByteArray, QCoreApplication, QEvent, QIODevice, QObject, QSize, \
    QSocketNotifier, Qt, QTimer
from PyQt6.QtGui import QGuiApplication, QKeySequence, QWindow
from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget

PROTO = 1
STD = {"back": "back", "forward": "forward", "up one level": "up",
       "show/hide console tree": "tree", "show/hide action pane": "pane", "console tree": "tree",
       "action pane": "pane", "help": "help",
       "help topics": "help", "properties": "properties", "refresh": "refresh"}


def _plain(text):
    return (text or "").replace("&&", "\0").replace("&", "").replace("\0", "&").split("\t")[0].strip()


def _png(icon, n):
    if icon is None or icon.isNull():
        return None
    pm = icon.pixmap(QSize(n, n), 1.0)
    if pm.isNull():
        return None
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return base64.b64encode(bytes(ba)).decode("ascii")


class _Dialogs(QObject):
    """Every new top-level of the app whose transient parent is the embedded window (or none)
    becomes transient for the host's top-level, before the window manager sees it."""

    def __init__(self, win, top):
        super().__init__(win)
        self.win = win
        self.top = QWindow.fromWinId(top) if top else None

    def eventFilter(self, obj, ev):
        if self.top is not None and ev.type() == QEvent.Type.Show and isinstance(obj, QWindow) \
                and obj.parent() is None and obj is not self.top:
            try:
                mine = self.win.windowHandle()
                if mine is not None and int(obj.winId()) != int(mine.winId()):
                    tp = obj.transientParent()
                    if tp is None or int(tp.winId()) == int(mine.winId()):
                        if not (obj.flags() & Qt.WindowType.ToolTip) == Qt.WindowType.ToolTip:
                            obj.setTransientParent(self.top)
            except RuntimeError:                      # a window going away meanwhile
                pass
        return False


def key_name(ev):
    """'alt+a', 'F10', 'ctrl+shift+x' for a QKeyEvent (letters lower case), '' for a bare modifier."""
    k = ev.key()
    if k in (Qt.Key.Key_Alt, Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Meta, Qt.Key.Key_AltGr):
        return ""
    mods = ev.modifiers()
    parts = [n for f, n in ((Qt.KeyboardModifier.ControlModifier, "ctrl"), (Qt.KeyboardModifier.AltModifier, "alt"),
                            (Qt.KeyboardModifier.ShiftModifier, "shift"), (Qt.KeyboardModifier.MetaModifier, "super"))
             if mods & f]
    name = QKeySequence(k).toString(QKeySequence.SequenceFormat.PortableText)
    if len(name) == 1:
        name = name.lower()
    return "+".join(parts + [name])


class _Keys(QObject):
    """Keys of the host's menus, pressed inside the app: handed back to the host."""

    def __init__(self, emb):
        super().__init__(emb)
        self.emb = emb
        self.names = set()

    def eventFilter(self, obj, ev):
        t = ev.type()
        if not self.names or t not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        fw = QApplication.focusWidget()
        if obj is not (fw if fw is not None else self.emb.win):      # each key once, at its target
            return False
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            return False                                         # a dialog or menu of the app has it
        n = key_name(ev)
        if not n or n not in self.names:
            return False
        if t == QEvent.Type.KeyPress:
            self.emb.send("KEY " + n)
        ev.accept()
        return True


class Embedded(QObject):
    """The running embedding (kept on the window as `win._embed`)."""

    def __init__(self, win, spec, command=None, quit=None, tree=None, toolbar=None, pane=False,
                 out=None, inp=0):
        super().__init__(win)
        self.win = win
        self.spec = spec
        self.command = command
        self.quit_fn = quit
        self.tree = tree
        self.toolbar = toolbar
        self.pane = pane if isinstance(pane, QWidget) else None
        self.has_pane = bool(pane)
        self.out = out                # None: attach() takes fd 1 for the wire in start()
        self.own_out = False          # True once start() took fd 1 (wire_dead may then close it)
        self.dead_out = None
        self.fd = inp
        self.buf = b""
        self.size = 32
        self.ids = {}                 # id -> QAction
        self.next_id = 1
        self.quitting = False
        self.dirty = set()
        self.selecting = False
        self.push_timer = QTimer(self)
        self.push_timer.setSingleShot(True)
        self.push_timer.setInterval(150)
        self.push_timer.timeout.connect(self._push)

    # ------------------------------------------------------------------ output
    def send(self, line):
        if self.out is None:
            return
        try:
            self.out.write(line.replace("\n", " ") + "\n")
            self.out.flush()
        except (BrokenPipeError, OSError, ValueError):
            self.wire_dead()           # the host is gone: stdin EOF ends us in a moment; no more writes

    def wire_dead(self):
        """Stop writing for good, quietly (0.1.27). The stream still holds the line that failed;
        dropping it would flush again in its finaliser and print "Exception ignored ...
        BrokenPipeError" on stderr. So a wire of our own is pointed at /dev/null first and then
        closed (its last flush goes nowhere); a stream the caller passed is only let go."""
        dead, self.out = self.out, None
        if dead is None:
            return
        if self.own_out:
            try:
                null = os.open(os.devnull, os.O_WRONLY)
                try:
                    os.dup2(null, dead.fileno())
                finally:
                    os.close(null)
            except (OSError, ValueError):
                pass
            try:
                dead.close()
            except (OSError, ValueError):
                pass
        else:
            self.dead_out = dead       # kept alive: never finalised while we run

    @staticmethod
    def take_stdout():
        """The wire: a text stream on a copy of fd 1; fd 1 itself then goes to stderr (a stray
        print() cannot reach the host as a protocol line)."""
        try:
            sys.stdout.flush()
        except (OSError, ValueError, AttributeError):
            pass
        wire = os.fdopen(os.dup(1), "w", encoding="utf-8", errors="replace", buffering=1)
        os.dup2(2, 1)
        return wire

    # ------------------------------------------------------------------ menus / toolbar
    def _aid(self, a):
        v = a.property("_embed_id")
        if not v:
            v = self.next_id
            self.next_id += 1
            a.setProperty("_embed_id", v)
            self.ids[v] = a
            a.changed.connect(lambda: self.mark("menus"))
        return int(v)

    def _item(self, a):
        if a.isSeparator():
            return {"sep": 1}
        it = {"text": a.text(), "on": a.isEnabled(), "icon": _png(a.icon(), self.size)}
        m = a.menu()
        if m is not None:
            it["sub"] = self._menu(m)
            return it
        it.update({"id": self._aid(a), "chk": a.isCheckable(), "checked": a.isChecked(),
                   "key": a.shortcut().toString(QKeySequence.SequenceFormat.PortableText)})
        return it

    def _menu(self, menu):
        try:
            menu.aboutToShow.emit()        # menus the app fills or updates when they open
        except Exception:                  # an app's handler must not stop the export
            pass
        return [self._item(a) for a in menu.actions() if a.isVisible()]

    def menus(self):
        mb = self.win.menuBar() if isinstance(self.win, QMainWindow) else None
        out = []
        for a in (mb.actions() if mb is not None else []):
            if a.menu() is not None and a.isVisible():
                out.append({"title": a.text(), "items": self._menu(a.menu())})
        return out

    def toolbar_items(self):
        if self.toolbar is None:
            return []
        out = []
        for a in self.toolbar.actions():
            if not a.isVisible():
                continue
            if a.isSeparator():
                out.append({"sep": 1})
                continue
            w = self.toolbar.widgetForAction(a)
            if w is not None and not hasattr(w, "defaultAction"):
                continue                   # a widget (combo box, field) cannot travel
            out.append({"id": self._aid(a), "text": a.text(), "tip": a.toolTip(), "on": a.isEnabled(),
                        "chk": a.isCheckable(), "checked": a.isChecked(), "icon": _png(a.icon(), self.size),
                        "std": STD.get(_plain(a.text()).lower()) or STD.get(_plain(a.toolTip()).lower())})
        return out

    # ------------------------------------------------------------------ tree
    def _node(self, item, path):
        kids = []
        for i in range(item.childCount()):
            c = item.child(i)
            if not c.isHidden():
                kids.append(self._node(c, path + [i]))
        return {"t": item.text(0), "i": _png(item.icon(0), self.size), "x": item.isExpanded(),
                "on": not item.isDisabled(), "p": "/".join(map(str, path)), "k": kids}

    def tree_json(self):
        t = self.tree
        if t is None:
            return []
        return [self._node(t.topLevelItem(i), [i]) for i in range(t.topLevelItemCount())
                if not t.topLevelItem(i).isHidden()]

    def _path_of(self, item):
        path = []
        while item is not None:
            parent = item.parent()
            path.append(parent.indexOfChild(item) if parent is not None else self.tree.indexOfTopLevelItem(item))
            item = parent
        return "/".join(map(str, reversed(path)))

    def _item_at(self, path):
        item = None
        for part in path.split("/"):
            i = int(part)
            if item is None:
                if not 0 <= i < self.tree.topLevelItemCount():
                    return None
                item = self.tree.topLevelItem(i)
            else:
                if not 0 <= i < item.childCount():
                    return None
                item = item.child(i)
        return item

    def _current_changed(self, cur, _prev):
        if cur is not None and not self.selecting:
            self.send("TREESEL " + self._path_of(cur))

    # ------------------------------------------------------------------ pushes
    def mark(self, what):
        self.dirty.add(what)
        if not self.push_timer.isActive():
            self.push_timer.start()

    def _push(self):
        what, self.dirty = self.dirty, set()
        if "menus" in what:
            self.send("MENUS " + json.dumps(self.menus()))
            if self.toolbar is not None:
                self.send("TOOLBAR " + json.dumps(self.toolbar_items()))
        if "tree" in what and self.tree is not None:
            self.send("TREE " + json.dumps(self.tree_json()))

    # ------------------------------------------------------------------ input
    def _readable(self):
        try:
            data = os.read(self.fd, 65536)
        except (BlockingIOError, InterruptedError):
            return                                   # a spurious wake-up, not EOF
        except OSError:
            data = b""
        if not data:
            self.notifier.setEnabled(False)          # first: EOF stays readable for ever
            self.quit()
            return
        self.buf += data
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            line = raw.decode("utf-8", "replace").rstrip("\r")
            if line:
                self.handle_safely(line)

    def handle_safely(self, line):
        """handle(), but an exception becomes "R ERR <what>": it must never reach PyQt's
        excepthook, which aborts the process from inside a slot."""
        try:
            self.handle(line)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.send("R ERR %s: %s" % (type(e).__name__, e))

    def handle(self, line):
        if line.startswith("@"):
            verb, _, arg = line[1:].partition(" ")
            arg = arg.strip()
            if verb in ("MENUS", "TOOLBAR", "TREE"):
                if arg.isdigit():
                    self.size = max(8, min(256, int(arg)))
                body = {"MENUS": self.menus, "TOOLBAR": self.toolbar_items, "TREE": self.tree_json}[verb]()
                self.send(verb + " " + json.dumps(body))
            elif verb == "TRIGGER":
                a = self.ids.get(int(arg)) if arg.isdigit() else None
                if a is None:
                    self.send("R ERR unknown action %s" % arg)
                elif not a.isEnabled():
                    self.send("R ERR action is greyed")
                else:
                    self.send("R OK")
                    QTimer.singleShot(0, a.trigger)   # a dialog's own loop must not block the answer
            elif verb == "TREESEL":
                item = self._item_at(arg) if self.tree is not None and arg else None
                if item is None:
                    self.send("R ERR no such tree item %s" % arg)
                else:
                    self.selecting = True
                    try:
                        self.tree.setCurrentItem(item)
                        self.tree.scrollToItem(item)
                    finally:
                        self.selecting = False
                    self.send("R OK")
            elif verb == "PANE":
                if self.pane is not None:
                    self.pane.setVisible(arg not in ("0", "false", "off"))
                    self.send("R OK")
                else:
                    self.send("R ERR no pane widget")
            elif verb == "KEYS":
                self.keys.names = {k if len(k.split("+")[-1]) > 1 else k.lower() for k in arg.split()}
            elif verb == "FOCUS":
                self.win.activateWindow()
                w = self.win.nextInFocusChain() if arg != "last" else self.win.previousInFocusChain()
                while w is not None and w is not self.win and (not w.isVisible() or
                                                               w.focusPolicy() == Qt.FocusPolicy.NoFocus):
                    w = w.nextInFocusChain() if arg != "last" else w.previousInFocusChain()
                if w is not None and w is not self.win:
                    w.setFocus(Qt.FocusReason.TabFocusReason if arg != "last" else Qt.FocusReason.BacktabFocusReason)
                self.send("R OK")
            elif verb == "QUIT":
                self.send("R OK")
                QTimer.singleShot(0, self.quit)
            else:
                self.send("R ERR unknown embed command %s" % verb)
            return
        if self.command is None:
            self.send("R ERR no commands")
            return
        try:
            r = self.command(line, os.getpid())
        except Exception as e:                       # one bad line must not end the app
            self.send("R ERR %s" % e)
            return
        follow = None
        if isinstance(r, tuple):                     # ("OK", fn): answer first, then fn
            r, follow = r[0], r[1] if len(r) > 1 else None
        self.send("R " + (r if isinstance(r, str) else json.dumps(r)))
        if follow is not None:
            if follow == getattr(self.win, "close", None) or line == "QUIT":
                QTimer.singleShot(0, self.quit)
            else:
                QTimer.singleShot(0, follow)

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        try:
            self.notifier.setEnabled(False)
        except Exception:
            pass
        try:
            if self.quit_fn is not None:
                self.quit_fn()
            else:
                self.win.close()
        except Exception:                            # the app's quit failed: the loop still ends
            import traceback
            traceback.print_exc()
        finally:
            leave.quit_loop(0)                       # app.quit() would not end it (module text)

    # ------------------------------------------------------------------ start
    def start(self):
        win = self.win
        app = QApplication.instance()
        if QGuiApplication.platformName() != "xcb":
            raise RuntimeError("embed: X11 only (platform %r): show the app's own window" % QGuiApplication.platformName())
        if self.out is None:
            self.out = self.take_stdout()
            self.own_out = True
        mb = win.menuBar() if isinstance(win, QMainWindow) else None
        if mb is not None:
            def walk(menu):
                for a in menu.actions():
                    if a.menu() is not None:
                        walk(a.menu())
                    elif not a.shortcut().isEmpty() and a not in win.actions():
                        win.addAction(a)                # shortcuts live on without the menu bar
            for a in mb.actions():
                if a.menu() is not None:
                    walk(a.menu())
            mb.hide()
        if self.toolbar is not None:
            for a in self.toolbar.actions():
                if not a.shortcut().isEmpty() and a not in win.actions():
                    win.addAction(a)
            self.toolbar.hide()
        if self.tree is not None:
            self.tree.hide()
            m = self.tree.model()
            for sig in (m.rowsInserted, m.rowsRemoved, m.dataChanged, m.modelReset, m.layoutChanged):
                sig.connect(lambda *_: self.mark("tree"))
            self.tree.itemExpanded.connect(lambda *_: self.mark("tree"))
            self.tree.itemCollapsed.connect(lambda *_: self.mark("tree"))
            self.tree.currentItemChanged.connect(self._current_changed)
        win.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        win.winId()
        self.slot = QWindow.fromWinId(self.spec.slot)
        win.windowHandle().setParent(self.slot)
        g = self.slot.geometry()
        win.setGeometry(0, 0, max(g.width(), 50), max(g.height(), 50))
        self.dialogs = _Dialogs(win, self.spec.top)
        app.installEventFilter(self.dialogs)
        self.keys = _Keys(self)
        app.installEventFilter(self.keys)
        self.notifier = QSocketNotifier(self.fd, QSocketNotifier.Type.Read, self)
        self.notifier.activated.connect(self._readable)
        win.show()
        self.send("EMBED " + json.dumps({"proto": PROTO, "wid": int(win.winId()), "pid": os.getpid(),
                                         "app": QCoreApplication.applicationName(), "pane": self.has_pane,
                                         "tree": self.tree is not None, "toolbar": self.toolbar is not None}))
        return self


def attach(win, spec, command=None, quit=None, tree=None, toolbar=None, pane=None, out=None, inp=0):
    """Show `win` inside the host named by `spec` (see the module text). Returns the Embedded.
    RuntimeError on any platform but X11 (the app then shows its own window). `out` / `inp`:
    the wire (default: fd 1 taken over as described above, and fd 0)."""
    e = Embedded(win, spec, command=command, quit=quit, tree=tree, toolbar=toolbar, pane=pane, out=out, inp=inp)
    win._embed = e
    try:
        return e.start()
    except Exception:
        win._embed = None             # not embedded after all: the app saves its window as usual
        raise


def is_embedded(win):
    """True for a window shown by attach(): skip saving its place, size, splitter and pane
    visibility (they are the host's, not the user's choice for the app's own window)."""
    return getattr(win, "_embed", None) is not None
