#!/usr/bin/env python3
"""Notepad for Linux (PyQt6).

    notepad.py [file | -] ...        open files (one window each); "-" reads standard input

Settings: ~/.config/nfua/notepad/settings.json.  Errors: ~/.cache/nfua/notepad/errors.log.
"""

import json
import os
import pwd
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

# Signals that arrive while Qt and the modules are still loading are only noted here; the real
# handlers (NotepadApp.install_signal_handlers) pick them up and take the clean quit path.
EARLY_SIGNALS = []


def _early_signals():
    import signal
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda num, frame: EARLY_SIGNALS.append(num))


if __name__ == "__main__":
    if not any(a in ("--set", "--get", "--status", "--keys") for a in sys.argv[1:2]):
        _early_signals()

import wire  # noqa: F401,E402  (puts the shared library on sys.path)
from nfua_common import paths as NPATHS
from nfua_common import config as WC
from nfua_common import recent as NRECENT
from nfua_common import winstate as WS
from nfua_common import theme as WTH
import textio as T
import session as SS
import ctl as CTL
import oldnames
VERSION = "1.0"
HOME = os.path.expanduser("~")
APP_ID = "notepad"                    # nfua_common.paths app folder: ~/.config/nfua/notepad ...
CONFIG_DIR = NPATHS.config_dir(APP_ID)
SETTINGS_PATH = os.environ.get("NFUA_NOTEPAD_SETTINGS") or os.path.join(CONFIG_DIR, "settings.json")
CACHE_DIR = NPATHS.cache_dir(APP_ID)


def ui_family():
    """The shell's ui font role (nfua_common.fonts): menus, dialogs and the editor's default font.
    No family is named in the code; an old library without roles gets Qt's generic sans."""
    try:
        from nfua_common import fonts as NFONTS
        return NFONTS.family("ui") or "Sans Serif"
    except Exception:
        return "Sans Serif"


def ui_sheet(sheet, family):
    """A style sheet below with the ui family put in (quotes in a family name dropped)."""
    return sheet.replace("@UI_FAMILY@", family.replace("'", "").replace("\\", ""))


def _record_recent(path):
    """Record an opened or saved text file in freedesktop recently-used.xbel."""
    if not path or not os.path.isfile(path):
        return False
    try:
        return bool(NRECENT.record(path, app_name="nfua-notepad"))
    except Exception:
        return False

DEFAULT_PAGE = {"paper": "A4", "landscape": False, "left": 20.0, "right": 20.0, "top": 25.0,
                "bottom": 25.0, "header": "&f", "footer": "Page &p"}

DEFAULTS = {
    "width": 1000, "height": 640, "x": None, "y": None, "maximized": False,
    "font_family": None, "font_style": "", "font_pt": 11.0,
    "wrap": False, "statusbar": True, "zoom": 100, "dark": False, "theme": "follow",
    "find": {"what": "", "repl": "", "case": False, "wrap": False, "down": True},
    "page": dict(DEFAULT_PAGE), "new_eol": "\n", "last_dir": "", "super": False,
    "restore_unsaved": True, "keep_on_close": False,
}

# --------------------------------------------------------------------------------------------
# Styles
# --------------------------------------------------------------------------------------------

LIGHT = """
* { font-family:'@UI_FAMILY@'; font-size:9pt; }
QMainWindow { background:#ffffff; }
QDialog { background:#f0f0f0; color:#000000; }
QMenuBar { background:#ffffff; color:#000000; border:none; border-bottom:1px solid #d5d5d5; padding:0; }
QMenuBar::item { padding:3px 7px 4px 7px; background:transparent; border:1px solid transparent; }
QMenuBar::item:selected { background:#e5f3ff; border:1px solid #cce8ff; }
QMenuBar::item:pressed { background:#cce8ff; border:1px solid #99d1ff; }
QMenu { background:#f2f2f2; color:#000000; border:1px solid #8c8c8c; padding:2px 0; }
QMenu::item { padding:3px 24px 3px 30px; background:transparent; }
QMenu::item:selected { background:#91c9f7; color:#000000; }
QMenu::item:disabled { color:#6d6d6d; }
QMenu::item:disabled:selected { background:#e6e6e6; }
QMenu::separator { height:1px; background:#d7d7d7; margin:3px 2px 3px 28px; }
QMenu::indicator { width:14px; height:14px; left:8px; }
QMenu::right-arrow { margin-right:6px; }
QToolTip { background:#ffffff; color:#575757; border:1px solid #767676; padding:2px 4px; }
QPushButton { background:#e1e1e1; color:#000000; border:1px solid #adadad; padding:3px 12px; min-height:16px; }
QPushButton:hover { background:#e5f1fb; border-color:#0078d7; }
QPushButton:pressed { background:#cce4f7; border-color:#005499; }
QPushButton:default, QPushButton:focus { border:1px solid #0078d7; }
QPushButton:disabled { color:#838383; background:#cccccc; border-color:#bfbfbf; }
QLineEdit, QSpinBox, QDoubleSpinBox { background:#ffffff; color:#000000; border:1px solid #7a7a7a;
    padding:2px 3px; selection-background-color:#0078d7; selection-color:#ffffff; }
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover { border-color:#171717; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color:#0078d7; }
QComboBox { background:#e5e5e5; color:#000000; border:1px solid #adadad; padding:2px 6px; }
QComboBox:hover { background:#e5f1fb; border-color:#0078d7; }
QComboBox QAbstractItemView { background:#ffffff; color:#000000; border:1px solid #646464;
    selection-background-color:#0078d7; selection-color:#ffffff; }
QGroupBox { border:1px solid #dcdcdc; margin-top:9px; padding-top:4px; }
QGroupBox::title { subcontrol-origin:margin; left:7px; padding:0 3px; color:#000000; }
QLabel, QCheckBox, QRadioButton { color:#000000; background:transparent; }
QLabel#Hint { color:#6d6d6d; }
QScrollBar:vertical { background:#f0f0f0; width:17px; margin:0; }
QScrollBar:horizontal { background:#f0f0f0; height:17px; margin:0; }
QScrollBar::handle:vertical { background:#cdcdcd; min-height:24px; margin:0 2px; }
QScrollBar::handle:horizontal { background:#cdcdcd; min-width:24px; margin:2px 0; }
QScrollBar::handle:hover { background:#a6a6a6; }
QScrollBar::handle:pressed { background:#606060; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:#f0f0f0; }
QAbstractScrollArea::corner { background:#f0f0f0; }
QDialog#Prompt, QDialog#Message { background:#ffffff; }
QFrame#PromptTop { background:#ffffff; }
QLabel#PromptInstruction { color:#003399; font-size:12pt; }
QFrame#PromptBand { background:#f0f0f0; border-top:1px solid #dfdfdf; }
QTreeView, QListView { background:#ffffff; color:#000000; selection-background-color:#cce8ff;
    selection-color:#000000; border:1px solid #dcdcdc; }
QHeaderView::section { background:#ffffff; color:#4c607a; border:none; border-right:1px solid #e5e5e5; padding:3px 6px; }
"""

DARK = """
* { font-family:'@UI_FAMILY@'; font-size:9pt; }
QMainWindow { background:#1e1e1e; }
QDialog { background:#2b2b2b; color:#ffffff; }
QMenuBar { background:#2b2b2b; color:#ffffff; border:none; border-bottom:1px solid #3c3c3c; padding:0; }
QMenuBar::item { padding:3px 7px 4px 7px; background:transparent; border:1px solid transparent; }
QMenuBar::item:selected { background:#414141; }
QMenuBar::item:pressed { background:#555555; }
QMenu { background:#2b2b2b; color:#ffffff; border:1px solid #a0a0a0; padding:2px 0; }
QMenu::item { padding:3px 24px 3px 30px; background:transparent; }
QMenu::item:selected { background:#414141; }
QMenu::item:disabled { color:#6d6d6d; }
QMenu::separator { height:1px; background:#808080; margin:3px 2px 3px 28px; }
QMenu::indicator { width:14px; height:14px; left:8px; }
QMenu::right-arrow { margin-right:6px; }
QToolTip { background:#2b2b2b; color:#ffffff; border:1px solid #767676; padding:2px 4px; }
QPushButton { background:#333333; color:#ffffff; border:1px solid #9b9b9b; padding:3px 12px; min-height:16px; }
QPushButton:hover { border-color:#d6d6d6; background:#3d3d3d; }
QPushButton:default, QPushButton:focus { border:1px solid #0078d7; }
QPushButton:pressed { background:#666666; }
QPushButton:disabled { color:#6d6d6d; border-color:#555555; }
QLineEdit, QSpinBox, QDoubleSpinBox { background:#1e1e1e; color:#ffffff; border:1px solid #9b9b9b;
    padding:2px 3px; selection-background-color:#0078d7; selection-color:#ffffff; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color:#0078d7; }
QComboBox { background:#333333; color:#ffffff; border:1px solid #9b9b9b; padding:2px 6px; }
QComboBox QAbstractItemView { background:#2b2b2b; color:#ffffff; border:1px solid #767676;
    selection-background-color:#414141; }
QGroupBox { border:1px solid #535353; margin-top:9px; padding-top:4px; }
QGroupBox::title { subcontrol-origin:margin; left:7px; padding:0 3px; color:#ffffff; }
QLabel, QCheckBox, QRadioButton { color:#ffffff; background:transparent; }
QLabel#Hint { color:#9a9a9a; }
QScrollBar:vertical { background:#171717; width:17px; margin:0; }
QScrollBar:horizontal { background:#171717; height:17px; margin:0; }
QScrollBar::handle:vertical { background:#4d4d4d; min-height:24px; margin:0 2px; }
QScrollBar::handle:horizontal { background:#4d4d4d; min-width:24px; margin:2px 0; }
QScrollBar::handle:hover { background:#7a7a7a; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:#171717; }
QAbstractScrollArea::corner { background:#171717; }
QDialog#Prompt, QDialog#Message { background:#2b2b2b; }
QFrame#PromptTop { background:#2b2b2b; }
QLabel#PromptInstruction { color:#99ccff; font-size:12pt; }
QFrame#PromptBand { background:#202020; border-top:1px solid #3a3a3a; }
QTreeView, QListView { background:#202020; color:#ffffff; selection-background-color:#777777;
    selection-color:#ffffff; border:1px solid #3a3a3a; }
QHeaderView::section { background:#202020; color:#dedede; border:none; border-right:1px solid #636363; padding:3px 6px; }
"""


# --------------------------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------------------------

THEME_CHOICES = ("follow", "dark", "light")


class Settings:
    def __init__(self):
        self.data = self._from_disk()
        self.base = json.loads(json.dumps(self.data))      # what the file held when we last synced

    @staticmethod
    def _from_disk():
        """defaults + the file as it is now (a file that is not a JSON object counts as empty)."""
        data = json.loads(json.dumps(DEFAULTS))
        raw = WC.read(SETTINGS_PATH)
        for k, v in raw.items():
            if isinstance(v, dict) and isinstance(data.get(k), dict):
                data[k].update(v)
            else:
                data[k] = v
        if data["theme"] not in THEME_CHOICES:
            data["theme"] = "follow"
        if "theme" not in raw and raw.get("dark") is True:
            # the old View > Dark Theme: pinned only when the user had changed it from its default (off)
            data["theme"] = "dark"
        return data

    def reload(self):
        """Take over what another program changed in the file (keys we did not change ourselves
        keep following the file, keys we changed and haven't saved stay).  Returns the changed keys."""
        disk = self._from_disk()
        changed = [k for k in disk if disk[k] != self.base.get(k)]
        for k in changed:
            self.data[k] = json.loads(json.dumps(disk[k]))
        self.base = disk
        return changed

    def __getitem__(self, k):
        return self.data[k]

    def __setitem__(self, k, v):
        self.data[k] = v

    def save(self):
        """Write only what this process changed on top of the file's current content (locked,
        atomic: nfua_common config.merge_write), so a value set from outside (``notepad --set``)
        is never overwritten with an old one.  A broken file is replaced by this process's state."""
        changes = {k: v for k, v in self.data.items() if v != self.base.get(k)}
        try:
            WC.merge_write(SETTINGS_PATH, changes, replace_broken=json.loads(json.dumps(self.data)))
            merged = self._from_disk()
            # keys changed from outside meanwhile follow the file (shown at the next reload)
            for k in merged:
                if k not in self.data or self.data[k] == self.base.get(k):
                    self.data[k] = json.loads(json.dumps(merged[k]))
            self.base = json.loads(json.dumps(merged))
        except OSError:
            pass


def mem_available():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None


def human(n):
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def _os_error(e):
    import errno as _e
    if isinstance(e, PermissionError) or getattr(e, "errno", None) == _e.EACCES:
        return "Access is denied."
    if getattr(e, "errno", None) == _e.EROFS:
        return "The disk is write-protected (read-only file system)."
    if getattr(e, "errno", None) == _e.ENOSPC:
        return "There is not enough space on the disk."
    if getattr(e, "errno", None) == _e.ENOENT:
        return "File not found."
    return getattr(e, "strerror", None) or str(e)


_GUI_MOD = None
_GUI_NAMES = frozenset({
    "appicon", "QWS", "leave", "QMODE", "MARKS", "E", "D", "crisp", "SX", "NPMenu",
    "QApplication", "QTimer", "StatusBar", "Loader", "Notepad",
    "make_icon", "make_palette", "NPStyle", "MnemonicFilter", "NotepadApp",
})


def _load_gui():
    global _GUI_MOD
    if _GUI_MOD is None:
        if __name__ == "__main__":
            sys.modules.setdefault("notepad", sys.modules[__name__])
        import npui
        _GUI_MOD = npui
        globals().update({k: getattr(npui, k) for k in _GUI_NAMES if hasattr(npui, k)})
    return _GUI_MOD


def __getattr__(name):
    if name in _GUI_NAMES:
        return getattr(_load_gui(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def install_error_log():
    import traceback
    log = os.path.join(CACHE_DIR, "errors.log")

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        sys.stderr.write(text)
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            if os.path.exists(log) and os.path.getsize(log) > 300000:
                os.replace(log, log + ".old")
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(time.strftime("--- %Y-%m-%d %H:%M:%S ") + f"Notepad {VERSION}\n{text}\n")
        except OSError:
            pass

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


QT_ARGS_WITH_VALUE = ("-session", "-name", "-display", "-platform", "-style", "-qwindowgeometry",
                      "-qwindowtitle", "-qwindowicon", "-platformtheme", "-stylesheet")


def split_args(argv):
    """(arguments for Qt, file arguments).  Session managers (Xfce's xfce4-session, any XSMP one)
    relaunch Qt programs with ``-session <id>``; those belong to Qt, not to the file list.
    ``--`` ends the options, so a file really called "-session" can still be opened."""
    qt, files = [argv[0]], []
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--":
            files.extend(argv[i + 1:])
            break
        if a in QT_ARGS_WITH_VALUE and i + 1 < len(argv):
            qt += [a, argv[i + 1]]
            i += 2
            continue
        if a in ("-reverse", "-nograb", "-dograb", "-sync"):
            qt.append(a)
        else:
            files.append(a)
        i += 1
    return qt, files


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if any(a in ("--set", "--get", "--status", "--keys") for a in argv[1:2]):
        import signal
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, signal.SIG_DFL)
        if argv[1] != "--keys":         # --keys reads no settings: nothing to copy first
            oldnames.migrate()
        return CTL.cli(argv[1:])
    oldnames.migrate()                  # once: copy the settings / sessions / cache of the build before the rename
    _load_gui()
    qt_argv, file_args = split_args(argv)
    argv = [argv[0]] + file_args
    stdin_data = None
    if "-" in argv[1:]:
        try:
            stdin_data = sys.stdin.buffer.read()
        except OSError:
            stdin_data = b""
    QApplication.setApplicationName("nfua-notepad")
    QApplication.setDesktopFileName("nfua-notepad")
    # Notepad styles everything itself; skipping the desktop's platform theme plugin (qt6ct)
    # keeps its own fonts/colours and saved ~70 ms of
    # start-up.  The variable is put back so programs we start (browser for Google search) are unaffected.
    saved_theme = os.environ.get("QT_QPA_PLATFORMTHEME")
    os.environ["QT_QPA_PLATFORMTHEME"] = os.environ.get("NFUA_NOTEPAD_PLATFORMTHEME", "generic")
    qapp = QApplication(qt_argv)
    if saved_theme is None:
        os.environ.pop("QT_QPA_PLATFORMTHEME", None)
    else:
        os.environ["QT_QPA_PLATFORMTHEME"] = saved_theme
    install_error_log()
    app = NotepadApp(qapp)
    app.set_style(app.effective_dark())
    app.follow = QMODE.follow(qapp, app.restyle_all, which="apps", set_palette=False,
                              pin=lambda: app.settings["theme"])
    w = app.open_args(argv[1:], stdin_data=stdin_data)
    app.install_signal_handlers()
    if not os.environ.get("NFUA_NOTEPAD_NO_RESTORE"):
        QTimer.singleShot(0, lambda: app.restore_orphans(w if not argv[1:] else None))
    hook = globals().get("_MAIN_HOOK")          # tests/test_stability.py drives scenarios with this
    if hook is not None:
        hook(app, w)
    if os.environ.get("NFUA_NOTEPAD_T0"):
        # benchmark hook: report launch -> first painted window, then quit
        t0 = float(os.environ["NFUA_NOTEPAD_T0"])
        orig = w.ed.paintEvent

        def first_paint(ev, orig=orig):
            orig(ev)
            if w.loader is None and not getattr(w, "_timed", False):
                w._timed = True
                print(f"first paint after {(time.time() - t0) * 1000:.0f} ms", flush=True)
                QTimer.singleShot(0, qapp.quit)
        w.ed.paintEvent = first_paint
    rc = qapp.exec()

    def stop_workers():
        # session writer: everything queued must be on disk; loaders: told to stop (daemon threads)
        app.writer.flush(30)
        loaders = [win.loader for win in app.windows if win.loader is not None]
        for ld in loaders:
            ld.cancel.set()
        for ld in loaders:
            if getattr(ld, "thread", None) is not None:
                ld.thread.join(2.0)

    app.settings.save()                         # all that must reach the disk comes before leave()
    return leave.leave(rc, threads=[stop_workers])


if __name__ == "__main__":
    sys.exit(main())
