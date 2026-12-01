"""Open / Save / Select Folder through the desktop's file chooser portal (0.1.28).

Shell apps run on Qt's generic platform theme, so `QFileDialog.getOpenFileName` there is Qt's
own widget dialog and never reaches the desktop's chooser. These calls ask
`org.freedesktop.portal.FileChooser` on the session bus directly (where the shell's own Open /
Save dialog, nfua-filedialog, answers once it is installed; the GTK chooser until then) and
fall back to Qt's QFileDialog when there is no portal. Design: <apps>/nfua-filedialog/DESIGN.md
sections 1.3 and 4. **Shipped unused**: apps adopt it one by one when the coordinator says so.

    from nfua_common.qt import filedialog
    path  = filedialog.open(win, "Open", folder="~/Documents", filters="Text files (*.txt);;All files (*)")
    paths = filedialog.open(win, "Open", multiple=True)                 # a list
    path  = filedialog.save(win, "Save As", folder=d, name="report.txt", filters=[("Text", ["*.txt"])])
    path  = filedialog.folder(win, "Select Folder", folder=d)
    r = filedialog.ask("open", win, ...)    # Result: .paths .filter .choices .via ("portal" / "qt") .cancelled

Every call waits (a local event loop, like QFileDialog's static functions) and returns "" (or
[] with multiple=True) when cancelled. `filters`: Qt's "Name (*.a *.b);;Other (*)" string or a
list of (name, [glob or MIME type, ...]). The dialog is transient for `parent`'s window
("x11:<xid>"), modal. `choices`: [(id, label, [(value, label), ...] or [], default)], as the
portal has them (an empty list = a check box, "true"/"false").

Qt's fallback dialog takes the shell's look (0.2.17, `fallback_look`): the palette and style
sheet of the mode in force (dark / light, accent), so it is readable in the dark look instead
of white panels with the app's white text.

Which way: `$NFUA_COMMON_FILEDIALOG` = `auto` (default: the portal, Qt's dialog when the portal
is missing, refuses, or leaves the bus while its dialog is open (0.2.41)), `portal` (never Qt's), `qt` (never the portal). The portal call goes
through Gio (GObject introspection; runs on Qt's GLib event dispatcher, and the wait loop also
turns the GLib main context itself). Standard library + PyQt6 + gi only.
"""

import os
import re
import urllib.parse
from nfua_common import legacy

ENV = "NFUA_COMMON_FILEDIALOG"
PORTAL = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
IFACE = "org.freedesktop.portal.FileChooser"
CALL_TIMEOUT_MS = 8000              # the call itself (a cold portal start); the user's answer has no limit
_counter = [0]


class Result:
    """What the dialog returned. `paths` (local paths), `uris` (as given), `filter` (name of the
    chosen filter or None), `choices` ({id: value}), `via` ("portal" / "qt"), `cancelled`."""

    def __init__(self, paths=(), uris=(), filter=None, choices=None, via="portal", cancelled=False, error=None):
        self.paths, self.uris = list(paths), list(uris)
        self.filter, self.choices = filter, dict(choices or {})
        self.via, self.cancelled, self.error = via, cancelled, error

    def __repr__(self):
        return "filedialog.Result(paths=%r, filter=%r, via=%r, cancelled=%r)" % (self.paths, self.filter, self.via, self.cancelled)


class PortalMissing(RuntimeError):
    """No usable FileChooser portal (not on the bus, refused the call, or no answer to it)."""


# ------------------------------------------------------------------------------ filters
def parse_filters(filters):
    """[(name, [pattern, ...])] from Qt's "Name (*.a *.b);;Other (*)" string or such a list.
    A pattern with a "/" is a MIME type, anything else a glob."""
    if not filters:
        return []
    if isinstance(filters, str):
        out = []
        for part in filters.split(";;"):
            part = part.strip()
            if not part:
                continue
            m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", part)
            if m:
                out.append((m.group(1).strip() or m.group(2).strip(), m.group(2).split()))
            else:
                out.append((part, part.split()))
        return out
    return [(str(n), [str(p) for p in (pats if isinstance(pats, (list, tuple)) else [pats])]) for n, pats in filters]


def qt_filter_string(filters):
    """Qt's "Name (*.a *.b);;..." for QFileDialog (MIME types are left out of the brackets)."""
    return ";;".join("%s (%s)" % (n, " ".join(p for p in pats if "/" not in p) or "*") for n, pats in parse_filters(filters))


def _expand(folder):
    return os.path.abspath(os.path.expanduser(folder)) if folder else None


def window_id(parent):
    """"x11:<hex xid>" of parent's top-level window on X11, else ""."""
    if parent is None:
        return ""
    try:
        from PyQt6.QtGui import QGuiApplication
        if QGuiApplication.platformName() != "xcb":
            return ""
        w = parent.window()
        if not w.isVisible():
            return ""
        return "x11:%x" % int(w.winId())
    except (RuntimeError, AttributeError):
        return ""


def uri_to_path(uri):
    if uri.startswith("file://"):
        return urllib.parse.unquote(urllib.parse.urlsplit(uri).path)
    return uri


# ------------------------------------------------------------------------------ the portal
def _options(mode, filters, current_filter, folder, name, multiple, accept_label, choices, token, modal=True):
    from gi.repository import GLib
    o = {"handle_token": GLib.Variant("s", token), "modal": GLib.Variant("b", bool(modal))}
    fl = parse_filters(filters)
    if fl:
        def one(n, pats):
            return (n, [(1 if "/" in p else 0, p) for p in pats])
        o["filters"] = GLib.Variant("a(sa(us))", [one(n, p) for n, p in fl])
        cur = None
        if current_filter is not None:
            cur = next((f for f in fl if f[0] == current_filter), None)
        o["current_filter"] = GLib.Variant("(sa(us))", one(*(cur or fl[0])))
    d = _expand(folder)
    if d:
        o["current_folder"] = GLib.Variant("ay", os.fsencode(d) + b"\0")
    if mode == "save" and name:
        o["current_name"] = GLib.Variant("s", name)
    if mode == "open" and multiple:
        o["multiple"] = GLib.Variant("b", True)
    if mode == "folder":
        o["directory"] = GLib.Variant("b", True)
    if accept_label:
        o["accept_label"] = GLib.Variant("s", accept_label.replace("&&", "\0").replace("&", "_").replace("\0", "&"))
    if choices:
        o["choices"] = GLib.Variant("a(ssa(ss)s)", [(str(i), str(lab), [(str(v), str(vl)) for v, vl in opts], str(dflt))
                                                    for i, lab, opts, dflt in choices])
    return o


def _pump(done, timeout_ms=None, gone=None):
    """Wait for done[0] while Qt and the GLib main context both run. False when the time ran out,
    when gone[0] was set (the portal left the bus, 0.2.41) or when the application is going away
    (QCoreApplication.closingDown(), or no application any more): never an endless wait."""
    import time
    from gi.repository import GLib
    from PyQt6.QtCore import QCoreApplication, QEventLoop
    had_app = QCoreApplication.instance() is not None
    ctx = GLib.MainContext.default()
    end = None if timeout_ms is None else time.monotonic() + timeout_ms / 1000.0
    while not done[0]:
        app = QCoreApplication.instance()
        if had_app and (app is None or QCoreApplication.closingDown()):
            return False
        if app is not None:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
        while ctx.pending():
            ctx.iteration(False)
        if done[0]:
            break
        if gone is not None and gone[0]:
            return False
        if end is not None and time.monotonic() > end:
            return False
        time.sleep(0.005)
    return True


def _closing():
    try:
        from PyQt6.QtCore import QCoreApplication
        return QCoreApplication.closingDown()
    except (ImportError, RuntimeError):
        return False


def portal_ask(mode, parent=None, title="", folder=None, filters=None, current_filter=None, name=None,
               multiple=False, accept_label=None, choices=None, bus=None):
    """Ask the portal; Result, or PortalMissing when there is no usable portal."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib
    try:
        conn = bus or Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error as e:
        raise PortalMissing("no session bus: %s" % e.message)
    unique = conn.get_unique_name() if conn is not None else None
    if not unique:                              # 0.2.41: a peer / closed connection has none (was a TypeError)
        raise PortalMissing("the session bus connection has no unique name")
    _counter[0] += 1
    token = "nfuafd%d_%d" % (os.getpid(), _counter[0])
    sender = unique[1:].replace(".", "_")
    handle = "%s/request/%s/%s" % (PATH, sender, token)
    state = {"done": [False], "code": None, "results": None}
    gone = [False]

    def on_response(_c, _s, _p, _i, _sig, params):
        state["code"], state["results"] = params.unpack()
        state["done"][0] = True

    def on_owner(_c, _s, _p, _i, _sig, params):
        _name, old, new = params.unpack()
        if old and old != new:                  # the portal that took the call is gone (crash, restart)
            gone[0] = True
    sub = conn.signal_subscribe(PORTAL, "org.freedesktop.portal.Request", "Response", handle, None,
                                Gio.DBusSignalFlags.NONE, on_response)
    # 0.2.41: a portal that dies mid-dialog never answers: its name leaving the bus ends the wait
    owner_sub = conn.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                      "/org/freedesktop/DBus", PORTAL, Gio.DBusSignalFlags.NONE, on_owner)
    try:
        opts = _options(mode, filters, current_filter, folder, name, multiple, accept_label, choices, token)
        method = "SaveFile" if mode == "save" else "OpenFile"
        reply = {"done": [False], "value": None, "error": None}

        def on_reply(c, res):
            try:
                reply["value"] = c.call_finish(res)
            except GLib.Error as e:
                reply["error"] = e
            reply["done"][0] = True
        conn.call(PORTAL, PATH, IFACE, method, GLib.Variant("(ssa{sv})", (window_id(parent), title or "", opts)),
                  GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, CALL_TIMEOUT_MS, None, on_reply)
        if not _pump(reply["done"], CALL_TIMEOUT_MS + 1000) or reply["error"] is not None:
            if _closing():
                return Result(via="portal", cancelled=True, error="the application is closing")
            raise PortalMissing("the portal did not take the call: %s" % (getattr(reply["error"], "message", "no answer")))
        got = reply["value"].unpack()[0]
        if got != handle:                       # an old portal without handle_token: follow its path
            conn.signal_unsubscribe(sub)
            sub = conn.signal_subscribe(PORTAL, "org.freedesktop.portal.Request", "Response", got, None,
                                        Gio.DBusSignalFlags.NONE, on_response)
        if not _pump(state["done"], None, gone):  # the user's answer: no time limit, but not past the portal's end
            if gone[0]:
                raise PortalMissing("the portal left the bus during the dialog")
            return Result(via="portal", cancelled=True, error="the application is closing")
    finally:
        conn.signal_unsubscribe(sub)
        conn.signal_unsubscribe(owner_sub)
    code, res = state["code"], state["results"] or {}
    if code != 0:
        return Result(via="portal", cancelled=True, error=None if code == 1 else "portal response %s" % code)
    uris = [str(u) for u in res.get("uris", [])]
    cf = res.get("current_filter")
    ch = {str(k): str(v) for k, v in res.get("choices", [])}
    return Result(paths=[uri_to_path(u) for u in uris], uris=uris, filter=cf[0] if cf else None, choices=ch, via="portal")


# ------------------------------------------------------------------------------ Qt's own dialog
def look_palette(c):
    """A full QPalette of a theme table (DARK / LIGHT with the accent): every group, disabled text."""
    from PyQt6.QtGui import QColor, QPalette
    p = QPalette()
    R = QPalette.ColorRole
    for role, key in ((R.Window, "dialog"), (R.Base, "list"), (R.AlternateBase, "bar"), (R.Button, "button"),
                      (R.ToolTipBase, "bar"), (R.Highlight, "selected"), (R.Light, "button_hover"),
                      (R.Midlight, "button_border"), (R.Mid, "border"), (R.Dark, "border"), (R.Shadow, "line")):
        p.setColor(role, QColor(c[key]))
    for role in (R.WindowText, R.Text, R.ButtonText, R.ToolTipText, R.HighlightedText, R.BrightText):
        p.setColor(role, QColor(c["text"]))
    p.setColor(R.Link, QColor(c["link"]))
    p.setColor(R.PlaceholderText, QColor(c["text_dim"]))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["text_disabled"]))
    p.setColor(QPalette.ColorGroup.Inactive, R.Highlight, QColor(c["selected_inactive"]))
    return p


def fallback_sheet(c, light=False):
    """The style sheet of the fallback dialog: the shell's buttons, menus, scroll bars, plus its
    views, fields and header in the look's colours (rules scoped to QFileDialog)."""
    from nfua_common import theme
    base = theme.style_sheet(light=light, tooltips=False)
    own = """
QFileDialog { background: %(dialog)s; color: %(text)s; }
QFileDialog QWidget { color: %(text)s; }
QFileDialog QListView, QFileDialog QTreeView {
  background: %(list)s; color: %(text)s; alternate-background-color: %(bar)s;
  selection-background-color: %(selected)s; selection-color: %(text)s; border: 1px solid %(list_border)s; }
QFileDialog QLineEdit, QFileDialog QComboBox {
  background: %(field)s; color: %(field_text)s; border: 1px solid %(field_border)s; padding: 1px 3px; }
QFileDialog QComboBox QAbstractItemView { background: %(list)s; color: %(text)s;
  selection-background-color: %(selected)s; }
QFileDialog QHeaderView::section { background: %(pane)s; color: %(text)s; border: none;
  border-right: 1px solid %(line)s; padding: 2px 4px; }
QFileDialog QToolButton { background: transparent; color: %(text)s; border: 1px solid transparent; }
QFileDialog QToolButton:hover { background: %(hover)s; border-color: %(border)s; }
QFileDialog QLabel { background: transparent; }
""" % c
    return base + own


def fallback_look(dialog, mode=None):
    """Give Qt's QFileDialog (the fallback) the shell's look of MODE (default: theme.mode()):
    its palette and style sheet, so dark panels carry light text and the other way round."""
    from nfua_common import theme
    m = mode or theme.mode()
    c = theme.table_for(m)
    dialog.setPalette(look_palette(c))
    dialog.setStyleSheet(fallback_sheet(c, light=(m == "light")))
    return dialog


def qt_ask(mode, parent=None, title="", folder=None, filters=None, current_filter=None, name=None,
           multiple=False, accept_label=None, choices=None):
    """Qt's own QFileDialog (no portal). `choices` are not shown there (Result.choices = the defaults)."""
    from PyQt6.QtWidgets import QFileDialog
    d = QFileDialog(parent, title or "")
    d.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    fallback_look(d)                                   # 0.2.17: readable in the dark look
    start = _expand(folder)
    if start:
        d.setDirectory(start)
    if mode == "folder":
        d.setFileMode(QFileDialog.FileMode.Directory)
        d.setOption(QFileDialog.Option.ShowDirsOnly, True)
    elif mode == "save":
        d.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        d.setFileMode(QFileDialog.FileMode.AnyFile)
        if name:
            d.selectFile(name)
    else:
        d.setFileMode(QFileDialog.FileMode.ExistingFiles if multiple else QFileDialog.FileMode.ExistingFile)
    qf = qt_filter_string(filters) if filters else ""
    if qf:
        d.setNameFilters(qf.split(";;"))
        if current_filter:
            for f in qf.split(";;"):
                if f.startswith(current_filter + " ("):
                    d.selectNameFilter(f)
    if accept_label:
        d.setLabelText(QFileDialog.DialogLabel.Accept, accept_label.replace("_", "&"))
    ok = d.exec() == QFileDialog.DialogCode.Accepted
    defaults = {str(c[0]): str(c[3]) for c in (choices or [])}
    if not ok:
        return Result(via="qt", cancelled=True, choices=defaults)
    sel = d.selectedNameFilter()
    return Result(paths=d.selectedFiles(), filter=sel.split(" (")[0] if sel else None, choices=defaults, via="qt")


# ------------------------------------------------------------------------------ the calls
def ask(mode, parent=None, title="", folder=None, filters=None, current_filter=None, name=None,
        multiple=False, accept_label=None, choices=None):
    """mode "open" / "save" / "folder" -> Result. See the module text for the way it takes."""
    if mode not in ("open", "save", "folder"):
        raise ValueError("filedialog: mode is open, save or folder, not %r" % (mode,))
    way = (legacy.getenv(ENV) or "auto").strip().lower()
    kw = dict(parent=parent, title=title, folder=folder, filters=filters, current_filter=current_filter, name=name,
              multiple=multiple, accept_label=accept_label, choices=choices)
    if way != "qt":
        try:
            return portal_ask(mode, **kw)
        except _portal_errors() as e:
            if way == "portal":
                return Result(via="portal", cancelled=True, error="%s: %s" % (type(e).__name__, e))
        if _closing():                                 # no new dialog while the application goes away
            return Result(via="qt", cancelled=True, error="the application is closing")
    return qt_dialog(mode, **kw)


def _portal_errors():
    """What a portal attempt may raise and still fall back to Qt's dialog (0.2.41: also GLib.Error
    from the bus, gi's RepositoryError for a typelib that cannot be loaded, TypeError for a
    reply or connection that is not what was asked)."""
    out = [PortalMissing, ImportError, ValueError, TypeError]
    try:
        import gi
        rep = getattr(gi, "RepositoryError", None) or getattr(getattr(gi, "_gi", None), "RepositoryError", None)
        if isinstance(rep, type) and issubclass(rep, BaseException):
            out.append(rep)
        from gi.repository import GLib
        out.append(GLib.Error)
    except Exception:
        pass
    return tuple(out)


qt_dialog = qt_ask                    # tests replace this (a real QFileDialog waits for a person)


def open(parent=None, title="Open", folder=None, filters=None, multiple=False, **kw):  # noqa: A001 (the name the apps call)
    r = ask("open", parent, title, folder, filters, multiple=multiple, **kw)
    if multiple:
        return [] if r.cancelled else r.paths
    return "" if r.cancelled or not r.paths else r.paths[0]


def save(parent=None, title="Save As", folder=None, name=None, filters=None, **kw):
    r = ask("save", parent, title, folder, filters, name=name, **kw)
    return "" if r.cancelled or not r.paths else r.paths[0]


def folder(parent=None, title="Select Folder", folder=None, **kw):
    r = ask("folder", parent, title, folder, **kw)
    return "" if r.cancelled or not r.paths else r.paths[0]
