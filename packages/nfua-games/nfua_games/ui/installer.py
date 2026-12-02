"""The install window: one window with pages, in the Game Library's look.

  confirm   "Do you want to install this program?" in the shell's warning style: the file, its
            folder, size, publisher (from the file; "Unknown publisher" in yellow), version, where
            it came from (downloads / torrent: the sandbox is ticked). No is the default, Esc = No.
            Yes asks for the user's password first when that setting is on (polkit's own window).
  form      name, folder, compatibility tool, sandbox (+ network), quiet setup, shortcuts
  progress  step n of m, the programs' lines, Cancel (removes what was made)
  pick      which program starts the game (the new programs, best first; or another one)
  done      ready (Play / Show in the library / Close), or failed / cancelled / finished

The steps run in a child process (`nfua-games --setup FILE ... --progress`), so the window never
waits on them and Cancel is the child's own SIGTERM handling.
"""
import json
import os
import shutil
import sys
import threading

from PyQt6.QtCore import QEvent, QFileSystemWatcher, QObject, QPointF, QProcess, QProcessEnvironment, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
                             QStackedWidget, QVBoxLayout, QWidget)

from nfua_common import apps, fmt, paths, restart, scale

from .. import launch, local
from ..setup import choices, detect, job, password, pick, plan as planmod, write
from .look import C, qc

RUN_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "run.py")
ORIGIN_WORDS = {"downloads": "Downloaded (in the Downloads folder)", "torrent": "From a torrent or an unknown source",
                "local": "From a folder on this PC"}


def icon_pixmap(path, size):
    """The program's own icon at size px (None when it has none)."""
    try:
        data = write.icon_png(path) if path and path.lower().endswith(".exe") else b""
    except Exception:
        data = b""
    if not data:
        return None
    pm = QPixmap()
    if not pm.loadFromData(data):
        return None
    return pm.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


class WarnBand(QWidget):
    """The warning strip: a red band with a triangle mark and a heading (the shell's warning style)."""

    def __init__(self, lk, text, kind="danger", parent=None):
        super().__init__(parent)
        self.lk = lk
        self.text = text
        self.kind = kind
        self.setFixedHeight(lk.px(46))

    def set_text(self, text, kind=None):
        self.text = text
        if kind:
            self.kind = kind
        self.update()

    def paintEvent(self, _e):
        lk = self.lk
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = qc(self.kind if self.kind in C else "danger")
        r = QRectF(self.rect())
        p.fillRect(r, qc(self.kind, 0.16))
        p.fillRect(QRectF(0, 0, lk.px(5), r.height()), col)
        s = lk.px(22)
        x0, y0 = lk.px(18), (r.height() - s) / 2
        tri = QPainterPath()
        tri.moveTo(QPointF(x0 + s / 2, y0))
        tri.lineTo(QPointF(x0 + s, y0 + s))
        tri.lineTo(QPointF(x0, y0 + s))
        tri.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(tri)
        p.setPen(QPen(qc("window"), max(1, lk.px(2))))
        p.drawLine(QPointF(x0 + s / 2, y0 + s * 0.36), QPointF(x0 + s / 2, y0 + s * 0.68))
        p.drawPoint(QPointF(x0 + s / 2, y0 + s * 0.84))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(qc("text"))
        p.setFont(lk.heading(13, 1.5))
        box = QRectF(x0 + s + lk.px(14), 0, r.width() - x0 - s - lk.px(20), r.height())
        p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.drawn_text(box.width()))
        p.end()

    def drawn_text(self, width=None):
        """The heading as drawn: cut with "…" when it is wider than the band (a long game name on a
        small screen); the whole text is the tooltip then."""
        from PyQt6.QtGui import QFontMetrics
        lk = self.lk
        if width is None:
            width = self.width() - lk.px(18) - lk.px(22) - lk.px(20) - lk.px(14)
        fm = QFontMetrics(lk.heading(13, 1.5))
        out = fm.elidedText(self.text, Qt.TextElideMode.ElideRight, max(1, int(width)))
        self.setToolTip(self.text if out != self.text else "")
        return out


class Bridge(QObject):
    password = pyqtSignal(str, str)
    fix = pyqtSignal(dict)


def _heading(lk, text):
    lbl = QLabel(text)
    lbl.setTextFormat(Qt.TextFormat.PlainText)     # game and file names: never read as HTML
    lbl.setFont(lk.heading(15, 2))
    lbl.setWordWrap(True)
    return lbl


def _dim(text, name="dim"):
    lbl = QLabel(text)
    lbl.setTextFormat(Qt.TextFormat.PlainText)     # game and file names: never read as HTML
    lbl.setObjectName(name)
    lbl.setWordWrap(True)
    return lbl


class InstallWindow(QDialog):
    """path: a setup file or program; mode: install / add / run-once (None: by the file's kind);
    folder: an unpacked game folder (the window starts by asking which program starts it)."""
    game_ready = pyqtSignal(str)            # game id, when a game was written
    play_game = pyqtSignal(str)
    show_game = pyqtSignal(str)

    def __init__(self, lk, path=None, mode=None, folder=None, parent=None, choose=False):
        super().__init__(parent)
        self.lk = lk
        self.path = path
        self.mode = mode
        self.folder_given = folder
        self.plan = None
        self.proc = None
        self.buf = b""
        self.state = "new"
        self.outcome = {}
        self.fail_text = ""
        self.candidates = []
        self.game_id = ""
        self.lines = []
        self.sync = False                    # tests: the password check runs on the GUI thread
        self.bridge = Bridge(self)
        self.bridge.password.connect(self._password_done)
        self.bridge.fix.connect(self._fix_done)
        self.fix_matches = []
        px = lk.px
        self.setWindowTitle("Add a game")
        self.setMinimumSize(px(620), px(470))
        self.resize(px(680), px(520))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages)
        self._build_choose()
        self._build_confirm()
        self._build_form()
        self._build_progress()
        self._build_pick()
        self._build_done()
        if folder and not path:
            self.start_folder(folder)
        elif path and choose and not mode:
            remembered = choices.get(path)
            if remembered:
                self.start_file(path, None if remembered == "install" else remembered)
            else:
                self.start_choose(path)
        elif path:
            self.start_file(path, mode)

    # ------------------------------------------------------------------------------ helpers
    def _page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        inner = QVBoxLayout()
        px = self.lk.px
        inner.setContentsMargins(px(22), px(16), px(22), px(18))
        inner.setSpacing(px(10))
        v.addLayout(inner, 1)
        self.pages.addWidget(w)
        return w, v, inner

    def _buttons(self, *buttons):
        row = QHBoxLayout()
        row.addStretch(1)
        for b in buttons:
            row.addWidget(b)
        return row

    # ------------------------------------------------------------------------------- choose
    def _build_choose(self):
        """The double-click question: install it as a game, run it once, or nothing."""
        px = self.lk.px
        self.p_choose, _v, inner = self._page()
        inner.addWidget(_heading(self.lk, "WHAT DO YOU WANT TO DO?"))
        top = QHBoxLayout()
        self.h_icon = QLabel()
        self.h_icon.setFixedSize(px(48), px(48))
        top.addWidget(self.h_icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.h_file = QLabel("")
        self.h_file.setFont(self.lk.font(14, bold=True))
        self.h_file.setWordWrap(True)
        col.addWidget(self.h_file)
        self.h_info = _dim("")
        col.addWidget(self.h_info)
        top.addLayout(col, 1)
        inner.addLayout(top)
        inner.addSpacing(px(6))
        self.h_game = QPushButton("&Install as a game")
        self.h_game.setObjectName("primary")
        self.h_game.clicked.connect(lambda: self.choose("install"))
        inner.addWidget(self.h_game)
        self.h_game_text = _dim("")
        inner.addWidget(self.h_game_text)
        self.h_once = QPushButton("&Run once")
        self.h_once.clicked.connect(lambda: self.choose("run-once"))
        inner.addWidget(self.h_once)
        inner.addWidget(_dim("For tools you need one time (a driver cleaner, a converter): it runs in a temporary "
                             "prefix that is removed afterwards. Nothing is kept."))
        self.h_always = QCheckBox("&Always do this for this file")
        inner.addWidget(self.h_always)
        inner.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        inner.addLayout(self._buttons(cancel))

    def start_choose(self, path):
        self.path = path
        facts = detect.inspect(path)
        setup = facts.get("is_setup")
        self.state = "choosing"
        self.setWindowTitle("Game Library")
        pm = icon_pixmap(path, self.lk.px(48))
        self.h_icon.setPixmap(pm if pm else QPixmap())
        self.h_file.setText(os.path.basename(path))
        self.h_info.setText(" · ".join(x for x in (facts.get("kind_label"), facts.get("arch"),
                                                   fmt.size(facts.get("size") or 0)) if x))
        self.h_game.setText("&Install as a game" if setup else "&Add as a game")
        self.h_game_text.setText("Installs it into its own folder in Games and adds it to the Game Library."
                                 if setup else "Adds it to the Game Library where it is, with its own prefix.")
        self.h_always.setChecked(False)
        self.pages.setCurrentWidget(self.p_choose)
        self.h_game.setFocus()

    def choose(self, what):
        if self.h_always.isChecked():
            choices.remember(self.path, what)
        self.state = "new"
        self.start_file(self.path, None if what == "install" else what)

    # ------------------------------------------------------------------------------ confirm
    def _build_confirm(self):
        px = self.lk.px
        self.p_confirm, v, inner = self._page()
        self.band = WarnBand(self.lk, "")
        v.insertWidget(0, self.band)
        top = QHBoxLayout()
        self.c_icon = QLabel()
        self.c_icon.setFixedSize(px(48), px(48))
        top.addWidget(self.c_icon, 0, Qt.AlignmentFlag.AlignTop)
        self.c_title = QLabel("")
        self.c_title.setFont(self.lk.font(15, bold=True))     # a sentence: no spaced capitals
        self.c_title.setWordWrap(True)
        top.addWidget(self.c_title, 1)
        inner.addLayout(top)
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(14))
        grid.setVerticalSpacing(px(6))
        self.c_rows = {}
        for i, (key, label) in enumerate((("file", "Name"), ("where", "Folder"), ("size", "Size"),
                                          ("publisher", "Publisher"), ("version", "Version"), ("kind", "Type"),
                                          ("origin", "Came from"))):
            k = _dim(label + ":")
            val = QLabel("")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(k, i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(val, i, 1)
            self.c_rows[key] = val
        grid.setColumnStretch(1, 1)
        inner.addLayout(grid)
        self.c_text = _dim("")
        inner.addWidget(self.c_text)
        self.c_pass = _dim("", "note")
        inner.addWidget(self.c_pass)
        self.c_status = QLabel("")
        self.c_status.setObjectName("note")
        self.c_status.setWordWrap(True)
        inner.addWidget(self.c_status)
        self.install_proton_btn = QPushButton("Install &GE-Proton\u2026")
        self.install_proton_btn.setObjectName("primary")
        self.install_proton_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.install_proton_btn.clicked.connect(self.install_ge_proton)
        self.install_proton_btn.hide()
        self.recheck_tool_btn = QPushButton("&Check again")
        self.recheck_tool_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.recheck_tool_btn.clicked.connect(self.recheck_tool)
        self.recheck_tool_btn.hide()
        tool_row = QHBoxLayout()
        tool_row.addWidget(self.install_proton_btn)
        tool_row.addWidget(self.recheck_tool_btn)
        tool_row.addStretch(1)
        inner.addLayout(tool_row)
        self._tool_watcher = None
        self._watching_tools = False
        inner.addStretch(1)
        self.yes_btn = QPushButton("&Yes")
        self.no_btn = QPushButton("&No")
        self.yes_btn.setAutoDefault(False)
        self.no_btn.setDefault(True)
        self.no_btn.setAutoDefault(True)
        self.yes_btn.clicked.connect(self.confirm_yes)
        self.no_btn.clicked.connect(self.reject)
        inner.addLayout(self._buttons(self.yes_btn, self.no_btn))

    def start_file(self, path, mode=None):
        self.path = path
        self.plan = planmod.make(path, mode=mode)
        self.mode = self.plan["mode"]
        self._fill_confirm()
        self.pages.setCurrentWidget(self.p_confirm)
        self.no_btn.setFocus()

    def _fill_confirm(self):
        p = self.plan
        c = p["confirm"]
        run_once = self.mode == "run-once"
        verb = "run this program once" if run_once else ("install this program" if self.mode == "install"
                                                         else "add this program as a game")
        self.setWindowTitle("Run once" if run_once else "Add a game")
        self.band.set_text(("RUN THIS PROGRAM?" if run_once else "INSTALL THIS PROGRAM?") if self.mode != "add"
                           else "ADD THIS PROGRAM?", "danger" if c["origin"] == "torrent" else "note")
        self.c_title.setText("Do you want to %s?" % verb)
        pm = icon_pixmap(p["file"], self.lk.px(48))
        self.c_icon.setPixmap(pm if pm else QPixmap())
        self.c_rows["file"].setText(c["file"] or "")
        self.c_rows["where"].setText(c["where"] or "")
        self.c_rows["size"].setText(fmt.size(c["size"] or 0) if hasattr(fmt, "size") else "%d bytes" % (c["size"] or 0))
        pub = self.c_rows["publisher"]
        if c["publisher"]:
            pub.setText("%s  (named inside the file, not verified)" % c["publisher"])
            pub.setStyleSheet("")
        else:
            pub.setText("Unknown publisher")
            pub.setStyleSheet("color:%s; font-weight:bold;" % C["note"])
        self.c_rows["version"].setText(c["version"] or "-")
        self.c_rows["kind"].setText("%s%s" % (p["kind_label"] or "-", (" · %s" % c["arch"]) if c["arch"] else ""))
        org = self.c_rows["origin"]
        org.setText(ORIGIN_WORDS.get(c["origin"], "") + (" (%s)" % c["origin_why"] if c["origin_why"] else ""))
        org.setStyleSheet("color:%s;" % C["danger"] if c["origin"] == "torrent" else "")
        lines = ["Only %s programs from sources you trust." % ("run" if run_once else "install")]
        if p["sandbox"]["on"]:
            lines.append("It will run in a sandbox: it cannot see your home folder or the network.")
        else:
            lines.append("It can read your files while it runs, like any program you start.")
        self.c_text.setText(" ".join(lines))
        st = password.state()
        if st["active"]:
            self.c_pass.setText("Your password is asked next (Settings: “Ask for my password”).")
        elif st["on"]:
            self.c_pass.setText("Password check: on, but it needs one system file that is not installed yet, so only "
                                "this confirmation is asked (Game Library settings).")
        else:
            self.c_pass.setText("")
        self.c_pass.setVisible(bool(self.c_pass.text()))
        missing_tool = bool(p.get("missing_tool"))
        other_probs = [x for x in p["problems"] if not x.startswith("no compatibility tool found")]
        if missing_tool:
            msg = "No compatibility tool (GE-Proton or Proton) is installed yet. Install GE-Proton to run this program."
            if other_probs:
                msg += " " + "; ".join(other_probs)
            self.c_status.setText(msg)
        else:
            self.c_status.setText("; ".join(p["problems"]) if p["problems"] else "")
        self.install_proton_btn.setVisible(missing_tool)
        self.recheck_tool_btn.setVisible(missing_tool)
        if missing_tool:
            for b in (self.install_proton_btn, self.recheck_tool_btn):
                b.setMinimumWidth(b.sizeHint().width())
        else:
            self._watching_tools = False
        self.yes_btn.setEnabled(not p["problems"])

    def _installer_argv(self):
        cmd = shutil.which("nfua-install")
        if cmd:
            return [cmd, "--page", "gaming"]
        return apps.run_args("nfua-install", "--page", "gaming")

    def install_ge_proton(self):
        why = launch.gate()
        if why:
            self.c_status.setText(why)
            return
        argv = self._installer_argv()
        if not argv:
            self.c_status.setText(
                "App Installer (nfua-install) is not available on this system. "
                "Install GE-Proton into ~/.steam/root/compatibilitytools.d/ or Proton in Steam, then click Check again."
            )
            return
        f = launch.fenced(argv)
        if f:
            self.c_status.setText(f)
            return
        self._watching_tools = True
        self._watch_tool_dirs()
        restart.start_detached(argv, dict(os.environ) if paths.in_test() else scale.child_env())
        self.c_status.setText("Opened App Installer (Gaming) to install GE-Proton. Once installed, click Check again.")

    def _watch_tool_dirs(self):
        if self._tool_watcher is None:
            self._tool_watcher = QFileSystemWatcher(self)
            self._tool_watcher.directoryChanged.connect(lambda _p: self.recheck_tool())
        watch = []
        home = os.path.expanduser("~")
        sroot = os.environ.get("NFUA_GAMES_STEAM_ROOT")
        bases = [p for p in (sroot or "").split(os.pathsep) if p] if sroot else [
            os.path.join(home, ".steam", "root"),
            os.path.join(home, ".steam", "steam"),
            os.path.join(home, ".local", "share", "Steam"),
        ]
        for b in bases:
            ct = os.path.join(b, "compatibilitytools.d")
            for cand in (ct, b):
                if os.path.isdir(cand):
                    watch.append(cand)
        have = set(self._tool_watcher.directories())
        add = [d for d in watch if d not in have]
        if add:
            self._tool_watcher.addPaths(add)

    def recheck_tool(self):
        if not self.path or self.pages.currentWidget() is not self.p_confirm:
            return
        self.plan = planmod.make(self.path, mode=self.mode)
        self.mode = self.plan["mode"]
        self._fill_confirm()
        if not self.plan.get("missing_tool") and self.plan.get("tool"):
            self.c_status.setText("Compatibility tool ready: %s." % self.plan["tool"]["name"])

    def changeEvent(self, e):
        if e.type() == QEvent.Type.WindowActivate and self._watching_tools:
            self.recheck_tool()
        super().changeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            if self.state == "running":
                self.cancel()
                return
            self.reject()
            return
        super().keyPressEvent(e)

    def confirm_yes(self):
        why = launch.gate()
        if why:
            self.c_status.setText(why)
            return
        st = password.state()
        if not st["active"]:
            self._confirmed()
            return
        self.yes_btn.setEnabled(False)
        self.c_status.setText("Waiting for your password ...")

        def ask():
            res, text = password.check()
            self.bridge.password.emit(res, text)
        if self.sync:
            ask()
        else:
            threading.Thread(target=ask, daemon=True, name="nfua-games-password").start()

    def _password_done(self, res, text):
        self.yes_btn.setEnabled(True)
        if res == "ok":
            self.c_status.setText("")
            self._confirmed()
        else:
            self.c_status.setText(text + " Nothing was changed.")

    def _confirmed(self):
        if self.mode == "run-once":
            self.run()
        else:
            self._fill_form()
            self.pages.setCurrentWidget(self.p_form)
            self.f_name.setFocus()

    # --------------------------------------------------------------------------------- form
    def _build_form(self):
        px = self.lk.px
        self.p_form, _v, inner = self._page()
        self.f_head = _heading(self.lk, "")
        inner.addWidget(self.f_head)
        self.f_info = _dim("")
        inner.addWidget(self.f_info)
        g = QGridLayout()
        g.setHorizontalSpacing(px(12))
        g.setVerticalSpacing(px(8))
        self.f_name = QLineEdit()
        self.f_name.textEdited.connect(self._name_edited)
        self.f_folder = QLineEdit()
        self.f_folder.textEdited.connect(lambda _t: setattr(self, "folder_edited", True))
        self.f_browse = QPushButton("&Browse...")
        self.f_browse.clicked.connect(self._browse)
        self.f_tool = QComboBox()
        rows = (("&Name:", self.f_name), ("&Folder:", self.f_folder), ("&Compatibility tool:", self.f_tool))
        for i, (text, w) in enumerate(rows):
            lbl = QLabel(text)
            lbl.setBuddy(w)
            g.addWidget(lbl, i, 0)
            if w is self.f_folder:
                row = QHBoxLayout()
                row.addWidget(w, 1)
                row.addWidget(self.f_browse)
                g.addLayout(row, i, 1)
            else:
                g.addWidget(w, i, 1)
        g.setColumnStretch(1, 1)
        inner.addLayout(g)
        self.f_sandbox = QCheckBox("Untrusted source (torrent / crack): run it in a &sandbox")
        self.f_sandbox.setToolTip("Your home folder is hidden from it; only the game's own folders can be written")
        self.f_network = QCheckBox("Allow the net&work in the sandbox")
        self.f_sandbox.toggled.connect(self.f_network.setEnabled)
        self.f_quiet = QCheckBox("Install &quietly (no setup window)")
        self.f_desktop = QCheckBox("&Desktop shortcut")
        self.f_menu = QCheckBox("Start &menu entry (Games)")
        for b in (self.f_sandbox, self.f_network, self.f_quiet, self.f_desktop, self.f_menu):
            if b is self.f_network:                            # belongs to the sandbox box: indented
                row = QHBoxLayout()
                row.setContentsMargins(px(28), 0, 0, 0)
                row.addWidget(b)
                inner.addLayout(row)
            else:
                inner.addWidget(b)
        self.f_status = _dim("", "note")
        inner.addWidget(self.f_status)
        inner.addStretch(1)
        self.f_ok = QPushButton("&Install")
        self.f_ok.setObjectName("primary")
        self.f_ok.setDefault(True)
        self.f_ok.clicked.connect(self.form_ok)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        inner.addLayout(self._buttons(self.f_ok, cancel))

    def _fill_form(self):
        p = self.plan
        self.folder_edited = False
        add = self.mode == "add"
        self.f_head.setText(("ADD %s" if add else "INSTALL %s") % p["name"].upper())
        self.f_info.setText(" · ".join(x for x in (p["kind_label"], p["confirm"]["arch"],
                                                   os.path.basename(p["file"])) if x))
        self.f_name.setText(p["name"])
        self.f_folder.setText(p["folder"])
        self.f_tool.clear()
        for name in p["tools"]:
            self.f_tool.addItem(name)
        if p["tool"]:
            self.f_tool.setCurrentText(p["tool"]["name"])
        self.f_sandbox.setChecked(p["sandbox"]["on"])
        self.f_network.setChecked(p["sandbox"]["network"])
        self.f_network.setEnabled(p["sandbox"]["on"])
        quiet_ok = p["kind"] in detect.QUIET_KINDS and not add
        self.f_quiet.setVisible(quiet_ok)
        self.f_quiet.setChecked(quiet_ok)
        self.f_desktop.setChecked(True)
        self.f_menu.setChecked(True)
        self.f_ok.setText("&Add" if add else "&Install")
        self.f_status.setText("")

    def _name_edited(self, text):
        if not getattr(self, "folder_edited", False) and text.strip():
            self.f_folder.setText(detect.unique_folder(local.games_dir(), text.strip()))

    def _browse(self):
        try:
            from nfua_common.qt import filedialog
            d = filedialog.folder(self, "Folder for the game", local.games_dir())
        except Exception as e:
            self.f_status.setText("The folder chooser failed: %s" % e)
            return
        if d:
            name = self.f_name.text().strip() or "New game"
            self.f_folder.setText(d if not os.listdir(d) else detect.unique_folder(d, name))
            self.folder_edited = True

    def form_ok(self):
        name = self.f_name.text().strip()
        folder = self.f_folder.text().strip()
        if not name or not folder:
            self.f_status.setText("Give the game a name and a folder.")
            return
        self.plan = planmod.make(self.path, mode=self.mode, name=name, folder=folder,
                                 tool=self.f_tool.currentText() or None, sandbox=self.f_sandbox.isChecked(),
                                 network=self.f_network.isChecked(), desktop=self.f_desktop.isChecked(),
                                 menu=self.f_menu.isChecked(),
                                 quiet=self.f_quiet.isChecked() if self.f_quiet.isVisible() else None)
        if self.plan["problems"]:
            self.f_status.setText("; ".join(self.plan["problems"]))
            return
        self.run()

    def options(self):
        """The command line words for the chosen plan."""
        p = self.plan
        a = ["--setup", p["file"], "--mode", p["mode"], "--progress"]
        if p["mode"] != "run-once":
            a += ["--name", p["name"], "--dir", p["folder"]]
        if p["tool"]:
            a += ["--tool", os.path.basename(p["tool"]["path"])]
        a += ["--sandbox", "on" if p["sandbox"]["on"] else "off", "--network", "on" if p["sandbox"]["network"] else "off"]
        if p["mode"] == "install":
            if not p["quiet"]:
                a.append("--interactive")
            a.append("--no-write")
        if p["mode"] == "add":
            a += ["--exe", p["exe"] or p["file"]]
        if not p["shortcuts"]["desktop"]:
            a.append("--no-desktop")
        if not p["shortcuts"]["menu"]:
            a.append("--no-menu")
        return a

    # ----------------------------------------------------------------------------- progress
    def _build_progress(self):
        px = self.lk.px
        self.p_progress, _v, inner = self._page()
        self.r_head = _heading(self.lk, "")
        inner.addWidget(self.r_head)
        self.r_step = QLabel("")
        self.r_step.setWordWrap(True)
        inner.addWidget(self.r_step)
        self.r_bar = QProgressBar()
        self.r_bar.setTextVisible(False)
        self.r_bar.setFixedHeight(px(10))
        inner.addWidget(self.r_bar)
        self.r_last = _dim("", "faint")
        inner.addWidget(self.r_last)
        self.r_details = QCheckBox("Show &details")
        inner.addWidget(self.r_details)
        self.r_log = QPlainTextEdit()
        self.r_log.setReadOnly(True)
        self.r_log.setMaximumBlockCount(3000)
        self.r_log.setFont(self.lk.font(11))
        self.r_log.setVisible(False)
        self.r_details.toggled.connect(self.r_log.setVisible)
        inner.addWidget(self.r_log, 1)
        inner.addStretch(0)
        self.r_cancel = QPushButton("Cancel")
        self.r_cancel.clicked.connect(self.cancel)
        inner.addLayout(self._buttons(self.r_cancel))

    def run(self):
        p = self.plan
        self.state = "running"
        self.r_head.setText(("RUNNING %s" if p["mode"] == "run-once" else
                             "ADDING %s" if p["mode"] == "add" else "INSTALLING %s") % p["name"].upper())
        self.r_step.setText("Starting ...")
        self.r_bar.setRange(0, len(p["steps"]))
        self.r_bar.setValue(0)
        self.r_log.clear()
        self.r_cancel.setEnabled(True)
        self.r_cancel.setText("Cancel")
        self.pages.setCurrentWidget(self.p_progress)
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        self.proc.setProcessEnvironment(env)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.start(sys.executable, [RUN_PY] + self.options())

    def _read(self):
        self.buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self.buf:
            raw, self.buf = self.buf.split(b"\n", 1)
            try:
                d = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                continue
            self.on_event(d)

    def on_event(self, d):
        if "step" in d:
            self.r_step.setText("Step %d of %d: %s" % (d["step"], d["of"], d["what"]))
            self.r_bar.setValue(d["step"] - 1)
        elif "log" in d:
            self.lines.append(d["log"])
            self.r_log.appendPlainText(d["log"])
            self.r_last.setText(d["log"][:120])
        elif "candidates" in d:
            self.candidates = d["candidates"]
        elif d.get("done"):
            self.game_id = d.get("game") or ""
            self.r_bar.setValue(self.r_bar.maximum())
        elif d.get("failed"):
            self.fail_text = str(d["failed"])

    def _finished(self, code, _status):
        err = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").strip() if self.proc else ""
        self._read()
        self.proc = None
        self.state = "ended"
        p = self.plan
        if code == 3:
            self.show_done("cancelled")
        elif code != 0:
            why = self.fail_text or (err.splitlines()[-1] if err else "The steps ended with code %d." % code)
            self.show_done("failed", why[:1].upper() + why[1:])
        elif p["mode"] == "install":
            self.show_pick()
        elif p["mode"] == "run-once":
            self.show_done("ran")
        else:
            self.show_done("ready")

    def cancel(self):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.r_cancel.setEnabled(False)
            self.r_cancel.setText("Cancelling ...")
            self.r_step.setText("Cancelling: stopping the setup and removing what it made ...")
            self.proc.terminate()

    def closeEvent(self, e):
        if self.proc and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.cancel()
            self.proc.waitForFinished(30000)
        super().closeEvent(e)

    def reject(self):
        if self.state == "running":
            self.cancel()
            return
        if self.state == "picking":
            self.discard()
        super().reject()

    # --------------------------------------------------------------------------------- pick
    def _build_pick(self):
        px = self.lk.px
        self.p_pick, _v, inner = self._page()
        self.k_head = _heading(self.lk, "WHICH PROGRAM STARTS THE GAME?")
        inner.addWidget(self.k_head)
        self.k_info = _dim("")
        inner.addWidget(self.k_info)
        self.k_list = QListWidget()
        self.k_list.setIconSize(QSize(px(32), px(32)))
        self.k_list.itemDoubleClicked.connect(lambda _i: self.pick_ok())
        inner.addWidget(self.k_list, 1)
        self.k_status = _dim("", "note")
        inner.addWidget(self.k_status)
        self.k_other = QPushButton("&Other program...")
        self.k_other.clicked.connect(self._other)
        self.k_ok = QPushButton("&Finish")
        self.k_ok.setObjectName("primary")
        self.k_ok.setDefault(True)
        self.k_ok.clicked.connect(self.pick_ok)
        self.k_cancel = QPushButton("Cancel")
        self.k_cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(self.k_other)
        row.addStretch(1)
        row.addWidget(self.k_ok)
        row.addWidget(self.k_cancel)
        inner.addLayout(row)

    def _fill_list(self, cands, base=None):
        self.k_list.clear()
        for c in cands:
            meta = " · ".join(x for x in (c.get("product"), c.get("arch"),
                                          fmt.size(c.get("size") or 0) if hasattr(fmt, "size") else "") if x)
            it = QListWidgetItem("%s\n%s" % (c.get("rel") or os.path.basename(c["path"]), meta))
            it.setData(Qt.ItemDataRole.UserRole, c["path"])
            pm = icon_pixmap(c["path"], self.lk.px(32))
            if pm:
                it.setIcon(QIcon(pm))
            self.k_list.addItem(it)
        if cands:
            self.k_list.setCurrentRow(0)

    def show_pick(self):
        self.state = "picking"
        p = self.plan
        self.k_head.setText("WHICH PROGRAM STARTS THE GAME?")
        self.k_info.setText("%s is installed. The new programs, the likely game first:" % p["name"])
        self._fill_list(self.candidates)
        self.k_status.setText("" if self.candidates else "The setup made no program. Choose one with “Other program”.")
        self.k_cancel.setText("Cancel (remove it)")
        self.pages.setCurrentWidget(self.p_pick)
        self.k_list.setFocus()

    def start_folder(self, folder):
        """Add an unpacked game: first which program starts it."""
        self.folder_given = folder
        self.state = "folder"
        name = os.path.basename(folder.rstrip(os.sep))
        cands = pick.candidates(set(), folder, "", name)
        self.candidates = cands
        self.k_head.setText("WHICH PROGRAM STARTS THE GAME?")
        self.k_info.setText("Programs in %s, the likely game first:" % folder)
        self._fill_list(cands)
        self.k_status.setText("" if cands else "No program found there. Choose one with “Other program”.")
        self.k_ok.setText("&Next")
        self.k_cancel.setText("Cancel")
        self.pages.setCurrentWidget(self.p_pick)

    def _other(self):
        base = self.folder_given or (self.plan or {}).get("game_dir") or local.games_dir()
        try:
            from nfua_common.qt import filedialog
            path = filedialog.open(self, "The game's program", base, "Programs (*.exe *.EXE)")
        except Exception as e:
            self.k_status.setText("The file chooser failed: %s" % e)
            return
        if path:
            sc, facts = pick.score(path, (self.plan or {}).get("name") or "", ())
            facts["score"] = sc
            self.candidates = [facts] + [c for c in self.candidates if c["path"] != path]
            self._fill_list(self.candidates)

    def chosen(self):
        it = self.k_list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def pick_ok(self):
        exe = self.chosen()
        if not exe:
            self.k_status.setText("Choose the program that starts the game.")
            return
        if self.state == "folder":
            self.start_file(exe, "add")
            return
        why = launch.gate()
        if why:
            self.k_status.setText(why)
            return
        p = self.plan
        try:
            rec = job.finish(p["folder"], exe, p["shortcuts"]["desktop"], p["shortcuts"]["menu"])
        except (job.Failed, OSError) as e:
            self.k_status.setText(str(e))
            return
        self.game_id = rec.get("game_id") or ""
        self.state = "ended"
        self.show_done("ready")

    def discard(self):
        """Cancel on the picker: the installed files are removed (the job's own folder only)."""
        if self.plan and launch.gate() is None:
            job.remove_own(self.plan["folder"])
        self.state = "ended"

    # --------------------------------------------------------------------------------- done
    def _build_done(self):
        px = self.lk.px
        self.p_done, _v, inner = self._page()
        top = QHBoxLayout()
        self.d_icon = QLabel()
        self.d_icon.setFixedSize(px(64), px(64))
        top.addWidget(self.d_icon, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        self.d_head = _heading(self.lk, "")
        col.addWidget(self.d_head)
        self.d_text = QLabel("")
        self.d_text.setWordWrap(True)
        col.addWidget(self.d_text)
        top.addLayout(col, 1)
        inner.addLayout(top)
        self.d_line = QFrame()
        self.d_line.setFixedHeight(max(1, px(2)))
        inner.addWidget(self.d_line)
        self.d_more = _dim("")
        inner.addWidget(self.d_more)
        self.d_log = QPlainTextEdit()
        self.d_log.setReadOnly(True)
        self.d_log.setFont(self.lk.font(11))
        self.d_log.setVisible(False)
        inner.addWidget(self.d_log, 1)
        self.fix_card = self._build_fix_card()
        inner.addWidget(self.fix_card)
        inner.addStretch(1)
        self.d_play = QPushButton("&Play")
        self.d_play.setObjectName("primary")
        self.d_play.clicked.connect(lambda: (self.play_game.emit(self.game_id), self.accept()))
        self.d_show = QPushButton("&Show in the library")
        self.d_show.clicked.connect(lambda: (self.show_game.emit(self.game_id), self.accept()))
        self.d_close = QPushButton("&Close")
        self.d_close.clicked.connect(self.accept)
        inner.addLayout(self._buttons(self.d_play, self.d_show, self.d_close))

    # ------------------------------------------------------------------- widescreen fix card
    def _build_fix_card(self):
        from .widgets import Card
        px = self.lk.px
        card = Card(self.lk)
        v = QVBoxLayout(card)
        v.setContentsMargins(px(18), px(14), px(18), px(14))
        v.setSpacing(px(8))
        v.addWidget(_heading(self.lk, "WIDESCREEN / 4K FIX"))
        self.x_text = _dim("Older games often stop at 4:3 pictures or small resolutions. A free fix may exist for "
                           "this game. Looking reads a public list on the internet; nothing is downloaded yet.")
        v.addWidget(self.x_text)
        self.x_list = QListWidget()
        self.x_list.setVisible(False)
        self.x_list.setMaximumHeight(px(130))
        v.addWidget(self.x_list)
        self.x_status = _dim("", "note")
        self.x_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.x_status)
        row = QHBoxLayout()
        self.x_look = QPushButton("&Look for a fix")
        self.x_look.clicked.connect(self.fix_look)
        self.x_add = QPushButton("Download and &add")
        self.x_add.setVisible(False)
        self.x_add.clicked.connect(self.fix_add)
        self.x_wiki = QPushButton("Game &wiki page")
        self.x_wiki.setToolTip("Opens the wiki's search for this game in your browser")
        self.x_wiki.clicked.connect(self.fix_wiki)
        row.addWidget(self.x_look)
        row.addWidget(self.x_add)
        row.addStretch(1)
        row.addWidget(self.x_wiki)
        v.addLayout(row)
        card.setVisible(False)
        return card

    def _fix_job(self, fn):
        why = launch.gate()
        if why:
            self.x_status.setText(why)
            return
        self.x_look.setEnabled(False)
        self.x_add.setEnabled(False)

        def run():
            try:
                out = fn()
            except Exception as e:                          # network, checksum, archive: all said plainly
                out = {"error": str(e)}
            self.bridge.fix.emit(out)
        if self.sync:
            run()
        else:
            threading.Thread(target=run, daemon=True, name="nfua-games-fix").start()

    def fix_look(self):
        from ..setup import fixes
        rec = write.read_record((self.plan or {}).get("folder") or "") or {}
        name = rec.get("name") or (self.plan or {}).get("name") or ""
        self.x_status.setText("Looking ...")
        self._fix_job(lambda: {"matches": fixes.match(name, rec.get("exe"), fixes.releases())})

    def fix_add(self):
        from ..setup import fixes
        it = self.x_list.currentItem()
        if not it:
            self.x_status.setText("Choose a fix first.")
            return
        m = self.fix_matches[self.x_list.row(it)]
        folder = (self.plan or {}).get("folder")
        self.x_status.setText("Downloading %s and checking it ..." % m["asset"]["name"])
        self._fix_job(lambda: {"added": fixes.add(folder, fixes.download(m["asset"]), m["release"])})

    def fix_wiki(self):
        from ..setup import fixes
        why = launch.gate()
        if why:
            self.x_status.setText(why)
            return
        argv = ["xdg-open", fixes.wiki_url((self.plan or {}).get("name") or "")]
        f = launch.fenced(argv)
        if f:
            self.x_status.setText(f)
            return
        from nfua_common import paths, restart, scale
        restart.start_detached(argv, dict(os.environ) if paths.in_test() else scale.child_env())
        self.x_status.setText("The wiki opens in your browser.")

    def _fix_done(self, out):
        self.x_look.setEnabled(True)
        self.x_add.setEnabled(True)
        if out.get("error"):
            self.x_status.setText(out["error"][:1].upper() + out["error"][1:])
            return
        if "matches" in out:
            self.fix_matches = out["matches"]
            self.x_list.clear()
            for m in self.fix_matches:
                a = m["asset"]
                self.x_list.addItem("%s\n%s · %s · sha256 %s" % (
                    m["release"], a["name"], fmt.size(a.get("size") or 0),
                    (a["sha256"][:16] + "…") if a.get("sha256") else "not published (cannot be added)"))
            if self.fix_matches:
                self.x_list.setCurrentRow(0)
            self.x_list.setVisible(bool(self.fix_matches))
            self.x_add.setVisible(bool(self.fix_matches))
            self.x_status.setText(("Found in the community widescreen fixes list. The download is checked against "
                                   "the checksum published with it.") if self.fix_matches else
                                  "No fix for this game in the community list. The game wiki page may know another way.")
            return
        a = out.get("added") or {}
        n = len(a.get("added") or []) + len(a.get("replaced") or [])
        self.x_add.setVisible(False)
        self.x_list.setVisible(False)
        self.x_status.setText("Added: %d files%s%s. To take it out again: right-click the game > Remove the "
                              "widescreen fix." % (n, (", %d replaced (kept as a backup)" % len(a["replaced"]))
                                                   if a.get("replaced") else "",
                              ("; launch.sh loads %s first" % ", ".join(d + ".dll" for d in a["dlls"]))
                              if a.get("dlls") else ""))

    def show_done(self, how, why=""):
        p = self.plan or {}
        name = p.get("name") or ""
        self.outcome = {"how": how, "why": why, "game": self.game_id}
        good = how in ("ready", "ran")
        self.d_line.setStyleSheet("background:%s;" % (C["gold_line"] if good else C["danger"]))
        pm = None
        if how == "ready":
            rec = write.read_record(p.get("folder") or "") or {}
            icon = rec.get("icon")
            if icon and os.path.isfile(icon):
                pm = QPixmap(icon).scaled(self.lk.px(64), self.lk.px(64), Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation)
            short = [("Desktop" if os.sep + "applications" + os.sep not in s else "Start menu (Games)")
                     for s in rec.get("shortcuts") or []]
            self.d_head.setText("%s IS READY" % name.upper())
            self.d_text.setText("It is in the Game Library now. Game Mode, the overlay and the presets work for it "
                                "like for every game.")
            self.d_more.setText(("Shortcuts: %s." % ", ".join(short)) if short else "No shortcuts.")
        elif how == "ran":
            self.d_head.setText("%s HAS CLOSED" % os.path.basename(p.get("file") or "").upper())
            self.d_text.setText("It ran once in a temporary prefix, which was removed. Nothing was kept.")
            self.d_more.setText("")
        elif how == "cancelled":
            self.d_head.setText("CANCELLED")
            self.d_text.setText("The setup was stopped and what it made was removed. Nothing was kept.")
            self.d_more.setText("")
        else:
            self.d_head.setText("THE SETUP DID NOT FINISH")
            self.d_text.setText(why or "It ended with an error.")
            self.d_more.setText("What was made was removed. The programs' lines:")
        self.d_icon.setPixmap(pm if pm else QPixmap())
        self.d_log.setPlainText("\n".join(self.lines[-200:]))
        self.d_log.setVisible(how == "failed" and bool(self.lines))
        self.fix_card.setVisible(how == "ready")
        self.d_play.setVisible(how == "ready")
        self.d_show.setVisible(how == "ready")
        self.pages.setCurrentWidget(self.p_done)
        (self.d_play if how == "ready" else self.d_close).setFocus()
        if how == "ready" and self.game_id:
            self.game_ready.emit(self.game_id)


class SettingsDialog(QDialog):
    """Game Library settings: the password check (on by default) and asking before Play."""
    LAUNCHER = "Install the Game Library password check"

    def __init__(self, lk, parent=None):
        super().__init__(parent)
        from .. import store
        from nfua_common import config
        self.store, self.config = store, config
        self.lk = lk
        px = lk.px
        self.setWindowTitle("Game Library settings")
        self.setMinimumWidth(px(560))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(px(20), px(18), px(20), px(18))
        lay.setSpacing(px(10))
        lay.addWidget(_heading(lk, "SETTINGS"))
        self.pw = QCheckBox("Ask for my &password before installing or running programs")
        self.pw.setChecked(bool(store.settings()["ask_password"]))
        self.pw.toggled.connect(self._pw)
        lay.addWidget(self.pw)
        self.pw_state = _dim("")
        self.pw_state.setContentsMargins(px(26), 0, 0, 0)
        lay.addWidget(self.pw_state)
        row = QHBoxLayout()
        row.setContentsMargins(px(26), 0, 0, 0)
        self.pw_help = QPushButton("&How to install it...")
        self.pw_help.clicked.connect(self._help)
        row.addWidget(self.pw_help)
        row.addStretch(1)
        lay.addLayout(row)
        self.help_text = _dim("", "note")
        self.help_text.setContentsMargins(px(26), 0, 0, 0)
        self.help_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.help_text)
        r3 = QHBoxLayout()
        self.forget_btn = QPushButton("&Forget what to do with files")
        self.forget_btn.setToolTip("The files where “Always do this for this file” was ticked ask again")
        self.forget_btn.clicked.connect(self._forget)
        r3.addWidget(self.forget_btn)
        r3.addStretch(1)
        lay.addLayout(r3)
        self.ask_play = QCheckBox("Ask before &starting a game")
        self.ask_play.setChecked(bool(store.settings()["confirm_play"]))
        self.ask_play.toggled.connect(lambda on: config.merge_write(store.settings_path(), {"confirm_play": bool(on)}))
        lay.addWidget(self.ask_play)
        self.status = _dim("", "note")
        lay.addWidget(self.status)
        lay.addStretch(1)
        close = QPushButton("&Close")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        r2 = QHBoxLayout()
        r2.addStretch(1)
        r2.addWidget(close)
        lay.addLayout(r2)
        self.show_state()

    def _forget(self):
        choices.forget_all()
        self.show_state()
        self.status.setText("Every file asks again what to do.")

    def show_state(self):
        n = choices.count()
        self.forget_btn.setText("&Forget what to do with files (%d)" % n)
        self.forget_btn.setEnabled(n > 0)
        st = password.state()
        self.pw_state.setText(st["text"])
        need = st["on"] and not st["installed"]
        self.pw_help.setVisible(need)
        if not need:
            self.help_text.setText("")
        self.pw_state.setObjectName("note" if need else "dim")
        self.pw_state.setStyleSheet("color:%s;" % C["note"] if need else "")

    def _pw(self, on):
        why = launch.gate()
        if why:
            self.status.setText(why)
            self.pw.blockSignals(True)
            self.pw.setChecked(not on)
            self.pw.blockSignals(False)
            return
        self.config.merge_write(self.store.settings_path(), {"ask_password": bool(on)})
        self.show_state()

    def _help(self):
        self.help_text.setText("The password check needs one system file. Double-click “%s” on your Desktop: it "
                               "asks for your password once and installs %s into %s." % (
                                   self.LAUNCHER, password.POLICY_FILE, password.SYSTEM_DIR))
        self.adjustSize()                       # the dialog grows with the text (never cut)


class PlayDialog(QDialog):
    """"Start <game>?" (Settings > Ask before starting a game): Play is the default, Cancel starts nothing."""

    def __init__(self, lk, game, parent=None):
        super().__init__(parent)
        self.lk = lk
        px = lk.px
        name = game.get("name") or game.get("id") or ""
        self.setWindowTitle("Start %s" % name)
        self.setMinimumWidth(px(480))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.band = WarnBand(lk, "START %s?" % name.upper(), "gold")
        lay.addWidget(self.band)
        inner = QVBoxLayout()
        inner.setContentsMargins(px(22), px(16), px(22), px(18))
        inner.setSpacing(px(8))
        lay.addLayout(inner)
        inner.addWidget(_dim("You asked to be asked before a game starts (Settings: Ask before starting a game)."))
        self.yes_btn = QPushButton("&Play")
        self.no_btn = QPushButton("&Cancel")
        self.yes_btn.setDefault(True)
        self.no_btn.setAutoDefault(False)
        self.yes_btn.clicked.connect(self.accept)
        self.no_btn.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.yes_btn)
        row.addWidget(self.no_btn)
        inner.addLayout(row)
        self.yes_btn.setFocus()


class PendingSteamPlayDialog(QDialog):
    """When clicking APPLY & PLAY while another Steam game or active Steam download is running:
    asks before cleanly shutting down Steam to apply pending settings, with Cancel and a small
    secondary 'Launch without fixes' escape hatch (never default)."""
    choice = pyqtSignal(str)    # "apply" | "raw" | "cancel"

    def __init__(self, lk, game, busy, parent=None):
        super().__init__(parent)
        self.lk = lk
        self.result_action = "cancel"
        self._emitted = False
        px = lk.px
        name = game.get("name") or game.get("id") or ""
        self.setWindowTitle("Apply Steam settings for %s" % name)
        self.setMinimumWidth(px(520))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.band = WarnBand(lk, "STEAM IS BUSY: APPLY SETTINGS FOR %s?" % name.upper(), "gold")
        lay.addWidget(self.band)
        inner = QVBoxLayout()
        inner.setContentsMargins(px(22), px(16), px(22), px(18))
        inner.setSpacing(px(10))
        lay.addLayout(inner)
        parts = []
        running = (busy or {}).get("running") or []
        downloads = (busy or {}).get("downloads") or []
        if running:
            parts.append("Running Steam game%s: %s." % (
                "" if len(running) == 1 else "s",
                ", ".join(n for _a, n in running[:3]) + (" ..." if len(running) > 3 else ""),
            ))
        if downloads:
            parts.append("Active Steam download%s: %s." % (
                "" if len(downloads) == 1 else "s",
                ", ".join(n for _a, n in downloads[:3]) + (" ..." if len(downloads) > 3 else ""),
            ))
        self.busy_lbl = QLabel(" ".join(parts) if parts else "Steam is currently busy.")
        self.busy_lbl.setTextFormat(Qt.TextFormat.PlainText)
        self.busy_lbl.setWordWrap(True)
        inner.addWidget(self.busy_lbl)
        inner.addWidget(_dim(
            "%s has pending Steam settings (overlay, Game Mode, launch options). "
            "Applying them cleanly restarts Steam for a few seconds, which will close any running "
            "Steam game or pause active downloads." % name
        ))
        self.apply_btn = QPushButton("&Close Steam, apply fixes && play")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setDefault(True)
        self.cancel_btn = QPushButton("&Cancel")
        self.cancel_btn.setAutoDefault(False)
        self.raw_btn = QPushButton("Launch without fixes")
        self.raw_btn.setAutoDefault(False)
        self.raw_btn.setToolTip("Starts the game now on raw Steam defaults (pending settings will apply after Steam closes)")
        self.apply_btn.clicked.connect(self._choose_apply)
        self.cancel_btn.clicked.connect(self.reject)
        self.raw_btn.clicked.connect(self._choose_raw)
        row = QHBoxLayout()
        row.setSpacing(px(8))
        row.addWidget(self.raw_btn)
        row.addStretch(1)
        row.addWidget(self.apply_btn)
        row.addWidget(self.cancel_btn)
        inner.addLayout(row)
        self.apply_btn.setFocus()

    def _finish(self, action):
        self.result_action = action
        if not self._emitted:
            self._emitted = True
            self.choice.emit(action)

    def _choose_apply(self):
        self._finish("apply")
        self.accept()

    def _choose_raw(self):
        self._finish("raw")
        self.accept()

    def reject(self):
        self._finish("cancel")
        super().reject()


class UninstallDialog(QDialog):
    """"Remove <game>?": what goes to the trash (and what stays), No is the default."""

    def __init__(self, lk, game, pl, parent=None):
        super().__init__(parent)
        self.lk = lk
        px = lk.px
        self.setWindowTitle("Uninstall %s" % game.get("name", ""))
        self.setMinimumWidth(px(560))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.band = WarnBand(lk, "UNINSTALL %s?" % (game.get("name") or "").upper(), "danger")
        lay.addWidget(self.band)
        inner = QVBoxLayout()
        inner.setContentsMargins(px(22), px(16), px(22), px(18))
        inner.setSpacing(px(8))
        lay.addLayout(inner)
        inner.addWidget(QLabel("These go to the trash (you can restore them from there):"))
        self.items = QLabel("\n".join("•  " + p for p in pl["trash"]))
        self.items.setWordWrap(True)
        self.items.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inner.addWidget(self.items)
        self.keeps = _dim(("Kept where they are (the game's own files): " + ", ".join(pl["keeps"]))
                          if pl.get("keeps") else "")
        self.keeps.setVisible(bool(pl.get("keeps")))
        inner.addWidget(self.keeps)
        inner.addWidget(_dim("Saved games inside the game's prefix go with it."))
        self.yes_btn = QPushButton("&Yes, uninstall")
        self.no_btn = QPushButton("&No")
        self.yes_btn.setAutoDefault(False)
        self.no_btn.setDefault(True)
        self.yes_btn.clicked.connect(self.accept)
        self.no_btn.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.yes_btn)
        row.addWidget(self.no_btn)
        inner.addLayout(row)
        self.no_btn.setFocus()
