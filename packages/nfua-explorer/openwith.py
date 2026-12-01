"""Open with: "How do you want to open this file?" dialog, and the app lookups behind
it (README "Open with and default apps").

The default and the registered programs of a file type come from `gio mime` (the same answer
`xdg-open` / `gio open` use).  Names and icons are read from the desktop entries
(~/.local/share/applications, then $XDG_DATA_DIRS).  "Always use this app" sets the default the
standard way, `xdg-mime default <app>.desktop <mime>`, which writes ~/.config/mimeapps.list;
Settings' Default apps page and Twin Commander read and write the same file.  Paint is never
made a default (project rule, Settings' NEVER_DEFAULT): the box greys "Always use" for it.

Used by the Open with submenu ("Choose another app"), a double-click on a file with no
default program, and Properties > General "Opens with: … Change…" (shared with the Desktop)."""

import os
import subprocess

from PyQt6.QtCore import QMimeDatabase, QSize, Qt
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)

import core
import look

def _ids(app):
    """APP's launcher ids, the new one first (nfua_common.apps: its old ids while they exist)."""
    try:
        import exwire                                          # noqa: F401  (the library path lines)
        from nfua_common import apps
        return {n + ".desktop" for n in apps.names(app, "folder")}
    except Exception:
        return {app + ".desktop"}


NEVER_DEFAULT = _ids("nfua-paint")      # Paint stays "Open with" only (same set as Settings)
PAINT_TIP = "Paint can't be the default app. It stays in Open with."
USERAPP_PREFIX = "nfua-explorer-userapp-"   # desktop entries made for "Look for another app on this PC"


# ------------------------------------------------------------------ lookups (no window)

def mime_of(path):
    return QMimeDatabase().mimeTypeForFile(path).name()


def mime_comment(mime):
    return QMimeDatabase().mimeTypeForName(mime).comment() or mime


def app_dirs():
    """The folders desktop entries are read from, first wins (the XDG order)."""
    home = os.environ.get("XDG_DATA_HOME") or os.path.join(core.HOME, ".local", "share")
    dirs = [home] + [d for d in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    return [os.path.join(d, "applications") for d in dirs]


class App:
    """One desktop entry: id (file name), path, name, icon name, exec line, shown in lists."""

    def __init__(self, app_id, path, keys):
        self.id, self.path = app_id, path
        self.name = keys.get("Name") or app_id[:-8]
        self.icon_name = keys.get("Icon", "")
        self.exec = keys.get("Exec", "")
        self.mimes = [m for m in keys.get("MimeType", "").split(";") if m]
        self.shown = keys.get("NoDisplay", "false").lower() != "true"

    def icon(self):
        n = self.icon_name
        ic = QIcon(n) if n.startswith("/") and os.path.isfile(n) else (QIcon.fromTheme(n) if n else QIcon())
        return ic if not ic.isNull() else core.icon("file_exe")

    def __repr__(self):
        return "App(%r)" % self.id


def read_entry(path):
    """{key: value} of the [Desktop Entry] group (unlocalised keys), or None for anything that is
    not a usable application (hidden, not an application, no Exec, TryExec missing)."""
    keys, group = {}, None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    group = line
                    continue
                if group == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    keys.setdefault(k.strip(), v.strip())
    except OSError:
        return None
    if keys.get("Type") != "Application" or not keys.get("Exec") or keys.get("Hidden", "").lower() == "true":
        return None
    t = keys.get("TryExec")
    if t and not (os.path.isfile(t) if t.startswith("/") else _which(t)):
        return None
    return keys


def _which(name):
    return any(os.access(os.path.join(d, name), os.X_OK) for d in os.environ.get("PATH", "").split(":") if d)


def app_by_id(app_id):
    for d in app_dirs():
        p = os.path.join(d, app_id)
        if os.path.isfile(p):
            keys = read_entry(p)
            return App(app_id, p, keys) if keys is not None else None
    return None


def all_apps():
    """Every installed application that menus show, by name."""
    seen, out = set(), []
    for d in app_dirs():
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop") or n in seen:
                continue
            seen.add(n)                       # the first folder wins, also for a hidden entry
            keys = read_entry(os.path.join(d, n))
            if keys is not None:
                a = App(n, os.path.join(d, n), keys)
                if a.shown:
                    out.append(a)
    return sorted(out, key=lambda a: a.name.casefold())


def _gio_mime(mime):
    """`gio mime` output in English (its messages are parsed), or None when it could not be run."""
    env = dict(os.environ, LC_ALL="C")
    try:
        return subprocess.run(["gio", "mime", mime], capture_output=True, text=True, timeout=5,
                              stdin=subprocess.DEVNULL, env=env).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def query(mime):
    """(default app id or None, [registered app ids]) as `gio mime` reports them."""
    out = _gio_mime(mime)
    if out is None:
        return None, []
    default, registered, part = None, [], None
    for line in out.splitlines():
        if line.startswith("Default application"):
            default = line.rsplit(":", 1)[-1].strip() or None
        elif line.startswith("Registered applications"):
            part = registered
        elif line.startswith("Recommended applications"):
            part = None
        elif line.startswith("\t") and part is not None and line.strip().endswith(".desktop"):
            if line.strip() not in part:
                part.append(line.strip())
    return default, registered


def no_program(mime):
    """True only when gio says plainly that nothing opens this type: then a double-click asks with
    the box.  No answer, or one that cannot be read, is not that: the file goes to xdg-open as
    before (a stand-in or broken `gio` must never turn every double-click into a question)."""
    out = _gio_mime(mime)
    return bool(out) and "No default applications for" in out and "Registered applications" not in out


def default_app(mime):
    """The App that opens this type now, or None (then a double-click asks with the box)."""
    d, _r = query(mime)
    return app_by_id(d) if d else None


def has_explicit_default(mime):
    """True when MIME has an explicit default application (not merely inherited from text/plain)."""
    app = default_app(mime)
    if app is None:
        return False
    if mime in app.mimes:
        return True
    for base in (os.environ.get("XDG_CONFIG_HOME") or os.path.join(core.HOME, ".config"),
                 os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(core.HOME, ".local", "share"),
                              "applications")):
        p = os.path.join(base, "mimeapps.list")
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                section = ""
                for line in f:
                    s = line.strip()
                    if s.startswith("["):
                        section = s
                    elif section == "[Default Applications]" and s.startswith(mime + "="):
                        if s.split("=", 1)[1].strip().strip(";"):
                            return True
        except OSError:
            pass
    if app.id not in _ids("nfua-notepad"):
        plain = default_app("text/plain")
        if plain is None or app.id != plain.id:
            return True
    return False


def registered_apps(mime):
    out = []
    for i in query(mime)[1]:
        a = app_by_id(i)
        if a is not None:
            out.append(a)
    return out


class SetError(Exception):
    pass


def set_default(app, mime):
    """`xdg-mime default <app>.desktop <mime>` (writes ~/.config/mimeapps.list).  SetError says why not."""
    if app.id in NEVER_DEFAULT:
        raise SetError(PAINT_TIP)
    try:
        r = subprocess.run(["xdg-mime", "default", app.id, mime], capture_output=True, text=True, timeout=10,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise SetError("xdg-mime could not be run: %s" % e)
    if r.returncode != 0:
        raise SetError("xdg-mime default failed: %s" % (r.stderr or r.stdout).strip()[-300:])


def user_app(program, mime):
    """An App for a program picked with "Look for another app on this PC": a desktop entry picked
    from the apps folders is used as it is; any other one, or a plain program, gets a hidden entry
    ~/.local/share/applications/nfua-explorer-userapp-<name>.desktop (what xdg-mime needs)."""
    if program.endswith(".desktop"):
        keys = read_entry(program)
        if keys is None:
            raise SetError("%s is not an application launcher." % os.path.basename(program))
        if os.path.dirname(os.path.realpath(program)) in [os.path.realpath(d) for d in app_dirs()]:
            return App(os.path.basename(program), program, keys)
        name, exe, icon = keys.get("Name") or os.path.basename(program)[:-8], keys["Exec"], keys.get("Icon", "")
    else:
        if not (os.path.isfile(program) and os.access(program, os.X_OK)):
            raise SetError("%s is not a program." % os.path.basename(program))
        name, exe, icon = os.path.basename(program), _quote(program) + " %f", ""
    base = "".join(c if c.isalnum() or c in "-_" else "-" for c in name.lower()).strip("-") or "app"
    folder = app_dirs()[0]
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, USERAPP_PREFIX + base + ".desktop")
    text = ("[Desktop Entry]\nType=Application\nName=%s\nExec=%s\n%sNoDisplay=true\nMimeType=%s;\n"
            % (name, exe, ("Icon=%s\n" % icon) if icon else "", mime))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    try:                                       # gio finds apps for a type through mimeinfo.cache
        subprocess.run(["update-desktop-database", folder], capture_output=True, timeout=20,
                       stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass
    return App(os.path.basename(path), path, read_entry(path))


def _quote(p):
    p = p.replace("%", "%%")
    if any(c in p for c in ' \t\n"\'\\$`><~|&;*?#()'):
        for ch in ('\\', '"', '$', '`'):
            p = p.replace(ch, '\\' + ch)
        return '"%s"' % p
    return p


def launch(app, paths):
    """Open the files with this app (gio launch, which reads the entry's Exec line)."""
    return core._spawn(["gio", "launch", app.path, "--"] + list(paths))


# ------------------------------------------------------------------ the box

ROLE = Qt.ItemDataRole.UserRole
TEXT = Qt.ItemDataRole.UserRole + 1


class ChooseAppDialog(QDialog):
    """"How do you want to open this file?" (mode "open": choose, OK opens the file; "Always use
    this app" sets the default) or "How do you want to open .ext files from now on?" (mode
    "change", from Properties: OK only sets the default).  self.result_app / self.always after OK."""

    def __init__(self, path, mode="open", always=False, parent=None):
        super().__init__(parent)
        self.path, self.mode = path, mode
        self.mime = mime_of(path)
        self.ext = core.ext_of(os.path.basename(path))
        self.result_app, self.always = None, False
        self.setWindowTitle(" ")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setMinimumWidth(380)
        self.default = default_app(self.mime)
        self.registered = [a for a in registered_apps(self.mime) if not self.default or a.id != self.default.id]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(10)
        what = (".%s files" % self.ext) if self.ext else "files of this type"
        head = QLabel("How do you want to open %s from now on?" % what if mode == "change"
                      else "How do you want to open this file?")
        head.setWordWrap(True)
        f = QFont(head.font())
        f.setPointSizeF(15)
        head.setFont(f)
        look.styled(head, "color:%(text)s; font-size:15pt;")
        lay.addWidget(head)
        self.list = QListWidget()
        self.list.setIconSize(QSize(32, 32))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        # no `color` here: it would override the link colour of "More apps" (item foregrounds)
        look.styled(self.list, "QListWidget { background:%(dialog)s; border:none; outline:0; }"
                               "QListWidget::item { border:1px solid transparent; padding:0 4px; }"
                               "QListWidget::item:hover { background:%(hover)s; }"
                               "QListWidget::item:selected { background:%(selfocus)s; color:%(text)s; }")
        look.on_restyle(self.list, self._recolour)      # app rows follow a Dark <-> Light switch
        self.list.itemClicked.connect(self._clicked)
        self.list.itemDoubleClicked.connect(self._double)
        self.list.currentItemChanged.connect(lambda *_: self._picked())
        lay.addWidget(self.list, 1)
        self.always_box = QCheckBox("Always use this app to open %s" % (("." + self.ext.replace("&", "&&") + " files")
                                                                       if self.ext else "files of this type"))
        self.always_box.setToolTip("%s%s" % (("." + self.ext + "  ") if self.ext else "", self.mime))
        self.always_box.setChecked(bool(always))
        self._wanted_always = bool(always)
        self.always_box.toggled.connect(lambda on: setattr(self, "_wanted_always", on)
                                        if self.always_box.isEnabled() else None)
        self.always_box.setVisible(mode != "change")
        lay.addWidget(self.always_box)
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.setMinimumWidth(110)
        self.ok.clicked.connect(self._ok)
        row.addWidget(self.ok)
        lay.addLayout(row)
        self.resize(400, 10)
        self._fill()

    # ---- the list
    def _caption(self, text, link=False, kind=None):
        """A heading row, or a link row ("More apps", "Look for another app"): a label in the row,
        because the application sheet's item colour would override an item's own colour."""
        it = QListWidgetItem("" if link else text)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled if link else Qt.ItemFlag.NoItemFlags)
        it.setData(ROLE, kind)
        it.setData(TEXT, text)
        it.setSizeHint(QSize(0, 30 if link else 26))
        self.list.addItem(it)
        if link:
            lab = QLabel(text)
            lab.setCursor(Qt.CursorShape.PointingHandCursor)
            look.styled(lab, "color:%(link)s; background:transparent; padding-left:6px;")
            self.list.setItemWidget(it, lab)
        return it

    def row_texts(self):
        """The rows as they read on screen (tests)."""
        return [self.list.item(i).data(TEXT) or self.list.item(i).text() for i in range(self.list.count())]

    def _recolour(self, _w=None):
        """App rows carry the text colour of the look in force (set when a row is made, so a
        live Dark <-> Light switch repaints them here; wave B2 X4)."""
        for i in range(self.list.count()):
            it = self.list.item(i)
            if isinstance(it.data(ROLE), App):
                it.setForeground(look.K.text)

    def _app_item(self, app):
        it = QListWidgetItem(app.icon(), app.name)
        it.setData(ROLE, app)
        it.setSizeHint(QSize(0, 44))
        it.setForeground(look.K.text)
        it.setToolTip(app.id)
        if self.mode == "change" and app.id in NEVER_DEFAULT:
            it.setFlags(Qt.ItemFlag.NoItemFlags)       # cannot be a default at all
            it.setToolTip(PAINT_TIP)
        self.list.addItem(it)
        return it

    def _fill(self):
        first = None
        if self.default is not None:
            self._caption("Keep using this app")
            first = self._app_item(self.default)
        if self.registered:
            self._caption("Other options")
            for a in self.registered:
                it = self._app_item(a)
                if first is None and it.flags() & Qt.ItemFlag.ItemIsSelectable:
                    first = it
        self.more_item = self._caption("More apps ↓", link=True, kind="more")
        if first is None:                    # nothing registered: show every app at once
            self._more()
        else:
            self.list.setCurrentItem(first)
            self._fit()
        self._picked()

    def shown_apps(self):
        return [self.list.item(i).data(ROLE) for i in range(self.list.count())
                if isinstance(self.list.item(i).data(ROLE), App)]

    def _more(self):
        if self.more_item is not None:
            self.list.takeItem(self.list.row(self.more_item))
            self.more_item = None
        listed = {a.id for a in self.shown_apps()}
        first = None
        for a in all_apps():
            if a.id not in listed:
                it = self._app_item(a)
                first = first or it
        self.look_item = self._caption("Look for another app on this PC", link=True, kind="look")
        if self.list.currentItem() is None and first is not None:
            self.list.setCurrentItem(first)
        self._fit()

    MAX_LIST = 420

    def _fit(self):
        """The list as tall as its rows, up to MAX_LIST (then it scrolls), and the box around it."""
        h = sum(self.list.item(i).sizeHint().height() for i in range(self.list.count())) + 4
        self.list.setFixedHeight(min(h, self.MAX_LIST))
        self.adjustSize()

    def _clicked(self, it):
        kind = it.data(ROLE)
        if kind == "more":
            self._more()
        elif kind == "look":
            self._look()

    def _double(self, it):
        if isinstance(it.data(ROLE), App) and it.flags() & Qt.ItemFlag.ItemIsSelectable:
            self._ok()

    def chosen(self):
        it = self.list.currentItem()
        app = it.data(ROLE) if it is not None else None
        return app if isinstance(app, App) and it.flags() & Qt.ItemFlag.ItemIsSelectable else None

    def _picked(self):
        app = self.chosen()
        self.ok.setEnabled(app is not None)
        paint = app is not None and app.id in NEVER_DEFAULT
        self.always_box.blockSignals(True)
        self.always_box.setEnabled(not paint)
        self.always_box.setChecked(False if paint else self._wanted_always)
        self.always_box.blockSignals(False)
        tip = "%s%s" % (("." + self.ext + "  ") if self.ext else "", self.mime)
        self.always_box.setToolTip(PAINT_TIP if paint else tip)

    def _look(self):
        """Pick a program or a .desktop file (the system's file dialog, user decision 2026-11-15)."""
        start = next((d for d in ("/usr/bin", core.HOME) if os.path.isdir(d)), core.HOME)
        prog = core.pick_file(self, "Open with...", start, "Programs (*.desktop *);;All files (*)")
        if prog:
            self.pick_program(prog)

    def pick_program(self, prog):
        """A program from outside the lists: used immediately."""
        try:
            app = user_app(prog, self.mime)
        except (SetError, OSError) as e:
            self._error(str(e))
            return
        it = self._app_item(app)
        self.list.setCurrentItem(it)
        self._fit()
        self._ok()

    def _error(self, text):
        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.warning(self, "Open with", text)

    def _ok(self):
        app = self.chosen()
        if app is None:
            return
        always = self.mode == "change" or (self.always_box.isEnabled() and self.always_box.isChecked())
        if always:
            try:
                set_default(app, self.mime)
            except SetError as e:
                self._error("Could not make %s the default app for %s.\n\n%s" % (app.name, self.mime, e))
                return
        self.result_app, self.always = app, always
        self.accept()


def choose(path, parent=None, mode="open", always=False):
    """Show the box; in mode "open" the file is opened with the chosen app.  The App or None."""
    d = ChooseAppDialog(path, mode, always, parent)
    if not d.exec() or d.result_app is None:
        return None
    if mode == "open":
        if not launch(d.result_app, [path]):
            d._error("Could not start %s." % d.result_app.name)
        else:
            core.record_recent_file(path)
    return d.result_app
