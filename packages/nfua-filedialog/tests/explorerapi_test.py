#!/usr/bin/env python3
"""Every name the file dialog takes from the Explorer is still there (run after an Explorer change:
NFUA_FILEDIALOG_EXPLORER=<worktree> python3 tests/explorerapi_test.py). Offscreen, throwaway HOME."""
import os, pwd, sys
HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
import fdwire                                        # noqa: E402  (library path)
fdwire.setup()
from nfua_common import testing                     # noqa: E402
from nfua_common.testing import offscreen           # noqa: E402
TMP = offscreen.setup(app="nfua-filedialog")
from nfua_common.testing.check import Checks         # noqa: E402
from PyQt6.QtWidgets import QApplication             # noqa: E402
t = Checks("nfua-filedialog explorerapi")
app = QApplication(sys.argv[:1])
fdwire.explorer_on_path()
import core, explorer as EX, features as F, look, widgets as W   # noqa: E402,E401

NEED = {
    EX: ["ExplorerWindow", "PC", "VIEW_NAMES", "start_look", "maybe_quit", "make_spare", "open_window",
         "pins_changed", "WINDOWS", "DV"],
    EX.DV: ["is_uri", "DevEntry"],
    EX.ExplorerWindow: ["navigate", "go_back", "go_forward", "go_up", "reload", "refresh_drives", "nav_rebuild",
                        "current_dir", "view", "file_view", "selected_entries", "selected_paths", "select_paths",
                        "set_view", "new_folder", "rename_selected", "delete", "show_properties", "copy", "paste",
                        "select_all", "clipboard_files", "undo", "redo", "message", "open_entry", "open_selected",
                        "_loaded", "_remember", "_pins_changed", "new_tab", "_update_chrome", "_selection_changed",
                        "closeEvent", "pin", "place_window"],
    core: ["load_config", "save_config", "init_async", "HOME", "icon"],
    F: ["on"],
    look: ["PAIRS", "K", "styled", "apply"],
    W: ["draw_chevron", "FileModel", "ui_font"],
    W.FileModel: ["refilter", "set_filter"],
}
for obj, names in NEED.items():
    missing = [n for n in names if not hasattr(obj, n)]
    t.eq(missing, [], "Explorer names used: %s" % getattr(obj, "__name__", obj))
core.init_async()
cfg = core.load_config()
w = EX.ExplorerWindow(cfg, EX.PC)
attrs = ["outer", "header", "status", "split", "nav", "addr", "search", "model", "details", "icons", "drive_timer",
         "loc", "view_mode", "loading", "cfg", "feat"]
t.eq([a for a in attrs if not hasattr(w, a)], [], "ExplorerWindow attributes used")
t.ok(hasattr(w.model, "result_filter") and hasattr(w.addr, "line"), "FileModel.result_filter, AddressBar.line")
t.ok(w.outer.indexOf(w.split) >= 0, "the window's outer layout holds the panes (the command bar goes before them)")
w.close()
testing.qt_exit(t)
