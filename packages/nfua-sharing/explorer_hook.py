"""The sharing app's hook for the Explorer (and the Desktop through the Explorer's shared code).

Load it like the search app's hook (importlib spec_from_file_location on
<the sharing app's folder>/explorer_hook.py); a missing file or any exception means: no menu, no tab.

    add_menu(menu, path, parent=None)  -> the "Give access to" QMenu, or None
        One local folder only. Items: "Remove access" (greyed when the folder isn't shared) and
        "Specific people...". Each starts `nfua-sharing --stop|--share PATH` as its own process:
        a crash or a polkit wait never blocks the Explorer. Reads the usershare files directly
        (no subprocess while the menu opens).
    sharing_page(path, parent=None)    -> QWidget: the Sharing tab of Properties (model A: Qt's
        own scaling, the host's style sheet). Its buttons start the sharing app's windows; it
        refreshes itself when the share list changes.
    is_shared(path)                    -> bool (e.g. for a shared-folder overlay)
    open_properties(path)              -> starts `nfua-sharing --properties PATH`
"""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
# Appended, never put first: the host's own modules (the Explorer's look.py, widgets.py...) always win.
# Ours have names the Explorer does not use (shares, dialogs, icons, sharelook, client).
OURS = ("shares", "dialogs", "icons", "sharelook", "client", "sharenames")
for _m in OURS:
    _have = sys.modules.get(_m)
    if _have is not None and os.path.dirname(os.path.realpath(getattr(_have, "__file__", "") or "/")) != HERE:
        raise ImportError("sharing hook: the host already has a module called %s" % _m)
if HERE not in sys.path:
    sys.path.append(HERE)
import sharenames as N                               # noqa: E402
N.use_library(append=True)

import shares as S                                   # noqa: E402  (no Qt)

API = 1


def eligible(path):
    """Shown for one real, local folder (not /, not the network or an archive)."""
    try:
        rp = os.path.realpath(path)
    except (TypeError, ValueError):
        return False
    return bool(path) and os.path.isabs(path) and os.path.isdir(rp) and rp != "/"


def is_shared(path):
    try:
        return bool(S.shares_for(path))
    except Exception:
        return False


def add_menu(menu, path, parent=None):
    if not eligible(path):
        return None
    import dialogs as D
    sub = menu.addMenu("Give access to")
    shared = is_shared(path)
    a = sub.addAction("Remove access", lambda: D.launch(["--stop", path]))
    a.setEnabled(shared)
    if not shared:
        a.setToolTip("This folder isn't shared.")
    sub.addAction("Specific people...", lambda: D.launch(["--share", path]))
    sub.setToolTipsVisible(True)
    return sub


def sharing_page(path, parent=None):
    import sharelook as look
    import dialogs as D
    from nfua_common import theme
    c = look.use(theme.mode("apps"))
    ctx = D.Ctx(look.Look(1.0), in_process=False)
    page = D.SharingPage(ctx, path, parent)
    # the host's style sheet styles buttons, group boxes and text; these few roles are ours
    page.setStyleSheet("QLabel#link { color:%(link)s; } QLabel#dim { color:%(dim)s; }"
                       "QWidget#page { background:transparent; }" % c)
    return page


def open_properties(path):
    import dialogs as D
    D.launch(["--properties", path])
