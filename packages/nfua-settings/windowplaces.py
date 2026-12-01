"""System > Multitasking > "Remembered window places", for any user (brief settings-region-page.md, also queued
2026-11-20). nfua-window-memory keeps one small file per window name in ~/.local/state/nfua/window-memory/spots/<name>
(before Wave B2: ~/.local/state/window-memory/<name>, now a link there; read when only the old folder exists)
(frame x, frame y, width, height, borders); a `window-memory track <name>` process rewrites it while that window is
open. This page lists the places by the app's own name and icon (its launcher, else the stored name), the size and
place only in a tooltip, and forgets them: one (Forget) or all (Forget all, Undo for 10 s). A place whose window is
open now is not touched ("Forget after the window closes"). Only plain files in that folder are ever removed.

    places()            [Place]     (empty when window-memory is not used)
    forget(name)        remove one place (refused while its window is tracked)
    forget_all()        -> Batch: the files moved aside (undo() puts them back; drop() deletes them)
"""
import os
import re
import shutil
import time

import store

NAME_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,80}$")


TRACKERS = ("nfua-window-memory", "window-memory")      # the launcher and its old name (a link to it)


def folder():
    """nfua-window-memory's spots folder; the old one only while it is the only one there (not migrated yet)."""
    state = os.environ.get("XDG_STATE_HOME") or store.home(".local", "state")
    new, old = os.path.join(state, "nfua", "window-memory", "spots"), os.path.join(state, "window-memory")
    return old if os.path.isdir(old) and not os.path.isdir(new) else new


class Place:
    def __init__(self, name, values):
        self.name = name
        v = (values + [0, 0, 0, 0])[:4]
        self.x, self.y, self.w, self.h = v
        self.title, self.icon = _launcher(name)

    def where(self):
        return "%d × %d, at %d, %d from the top left of the screen" % (self.w, self.h, self.x, self.y)


def _launcher(name):
    """(Name=, Icon=) of a launcher with this id or whose StartupWMClass is this name; else (the name, None)."""
    dirs = (store.data_home("applications"), "/usr/local/share/applications", "/usr/share/applications",
            "/var/lib/flatpak/exports/share/applications")
    want = name.lower()
    for d in dirs:
        try:
            files = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in files:
            if not fn.endswith(".desktop"):
                continue
            fields = _entry(os.path.join(d, fn))
            if fn[:-8].lower() == want or fields.get("StartupWMClass", "").lower() == want:
                return fields.get("Name") or name, fields.get("Icon")
    return name, None


def _entry(path):
    out, main = {}, False
    try:
        with open(path, errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    main = line == "[Desktop Entry]"
                elif main and "=" in line:
                    k, v = line.split("=", 1)
                    out.setdefault(k.strip(), v.strip())
    except OSError:
        pass
    return out


def places():
    d = folder()
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    out = []
    for n in names:
        p = os.path.join(d, n)
        if not NAME_RX.match(n) or n.endswith(".lock") or n.endswith(".log") or not os.path.isfile(p) or os.path.islink(p):
            continue
        try:
            with open(p) as f:
                vals = [int(float(x)) for x in f.read().split()[:4]]
        except (OSError, ValueError):
            continue
        if len(vals) == 4:
            out.append(Place(n, vals))
    return sorted(out, key=lambda pl: pl.title.lower())


def tracked():
    """Names whose window-memory recorder runs now (it would write the file again)."""
    out = set()
    proc = os.environ.get("WINDOWPLACES_PROC", "/proc")
    for pid in os.listdir(proc) if os.path.isdir(proc) else []:
        if not pid.isdigit():
            continue
        try:
            with open(os.path.join(proc, pid, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        for i, a in enumerate(argv):
            if os.path.basename(a) in TRACKERS and i + 2 < len(argv) and argv[i + 1] == "track":
                out.add(argv[i + 2])
    return out


def _path(name):
    if not NAME_RX.match(name or ""):
        raise ValueError("not a remembered place: %r" % (name,))
    p = os.path.join(folder(), name)
    if os.path.islink(p) or not os.path.isfile(p) or os.path.dirname(os.path.realpath(p)) != os.path.realpath(folder()):
        raise ValueError("not a remembered place: %r" % (name,))
    return p


def forget(name):
    if name in tracked():
        raise ValueError("its window is open: forget it after the window closes")
    os.remove(_path(name))
    store.log_change("window place forgotten", name, None, store.tilde(folder()))


class Batch:
    """Places moved aside by Forget all: undo() puts them back, drop() deletes them for good."""

    def __init__(self, names, aside):
        self.names, self.aside = names, aside

    def undo(self):
        for n in self.names:
            src, dst = os.path.join(self.aside, n), os.path.join(folder(), n)
            if os.path.isfile(src) and not os.path.exists(dst):
                os.replace(src, dst)
        self.drop()

    def drop(self):
        if self.aside and os.path.basename(self.aside).startswith(".forgotten-") and os.path.isdir(self.aside):
            shutil.rmtree(self.aside, ignore_errors=True)
        self.aside = None


def forget_all():
    """Move every place whose window is not open into a hidden folder beside them; returns (Batch, skipped names)."""
    busy = tracked()
    aside = os.path.join(folder(), ".forgotten-%d" % int(time.time() * 1000))
    moved, skipped = [], []
    for pl in places():
        if pl.name in busy:
            skipped.append(pl.name)
            continue
        os.makedirs(aside, exist_ok=True)
        os.replace(_path(pl.name), os.path.join(aside, pl.name))
        moved.append(pl.name)
    if moved:
        store.log_change("window places forgotten", moved, None, store.tilde(folder()))
    return Batch(moved, aside if moved else None), skipped


# ------------------------------------------------------------------ the widget
def widget(win):
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

    class Places(QWidget):
        UNDO_MS = 10000

        def __init__(self):
            super().__init__()
            self.lay = QVBoxLayout(self)
            self.lay.setContentsMargins(0, 0, 0, 0)
            self.lay.setSpacing(6)
            self.rows = QVBoxLayout()
            self.lay.addLayout(self.rows)
            bar = QHBoxLayout()
            self.all = QPushButton("Forget all")
            self.all.clicked.connect(self.do_all)
            self.undo = QPushButton("Undo")
            self.undo.clicked.connect(self.do_undo)
            self.undo.hide()
            bar.addWidget(self.all)
            bar.addWidget(self.undo)
            bar.addStretch(1)
            self.lay.addLayout(bar)
            self.msg = QLabel("")
            self.msg.setObjectName("dim")
            self.msg.setWordWrap(True)
            self.lay.addWidget(self.msg)
            self.batch = None
            self.timer = QTimer(self)
            self.timer.setSingleShot(True)
            self.timer.setInterval(self.UNDO_MS)
            self.timer.timeout.connect(self._undo_gone)
            self.fill()

        def fill(self):
            while self.rows.count():
                it = self.rows.takeAt(0)
                if it.widget():
                    it.widget().deleteLater()
            pls, busy = places(), tracked()
            self.buttons = {}
            if not pls:
                empty = QLabel("No app windows are remembered yet.")
                empty.setObjectName("dim")
                self.rows.addWidget(empty)
            for pl in pls:
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(10)
                ic = QLabel()
                icon = QIcon.fromTheme(pl.icon) if pl.icon and not os.path.isabs(pl.icon) else (
                    QIcon(pl.icon) if pl.icon else QIcon())
                if not icon.isNull():
                    ic.setPixmap(icon.pixmap(24, 24))
                ic.setFixedSize(26, 26)
                rl.addWidget(ic)
                name = QLabel(pl.title)
                name.setToolTip(pl.where())
                rl.addWidget(name, 1)
                b = QPushButton("Forget after the window closes" if pl.name in busy else "Forget")
                b.setEnabled(pl.name not in busy)
                b.clicked.connect(lambda _c=False, n=pl.name: self.do_one(n))
                rl.addWidget(b)
                self.buttons[pl.name] = b
                self.rows.addWidget(row)
            self.all.setVisible(bool(pls))

        def say(self, text, ok=True):
            self.msg.setObjectName("dim" if ok else "err")
            self.msg.setText(text)
            self.msg.style().unpolish(self.msg)
            self.msg.style().polish(self.msg)

        def do_one(self, name):
            try:
                forget(name)
            except (ValueError, OSError) as e:
                self.say("Not forgotten: %s." % e, False)
                return
            self.say("Forgotten. The window opens in its usual place next time.")
            self.fill()

        def do_all(self):
            if self.batch:
                self.batch.drop()
            self.batch, skipped = forget_all()
            text = "Forgotten." if self.batch.names else "Nothing to forget."
            if skipped:
                text += " %d still open: forget %s after %s closes." % (
                    len(skipped), "it" if len(skipped) == 1 else "them", "it" if len(skipped) == 1 else "each")
            self.say(text)
            self.undo.setVisible(bool(self.batch.names))
            if self.batch.names:
                self.timer.start()
            self.fill()

        def do_undo(self):
            if self.batch:
                self.batch.undo()
                self.batch = None
            self._undo_gone()
            self.say("The places are back.")
            self.fill()

        def _undo_gone(self):
            self.undo.hide()
            if self.batch:
                self.batch.drop()
                self.batch = None

    _ = Qt
    return Places()
