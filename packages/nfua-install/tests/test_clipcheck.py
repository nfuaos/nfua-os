"""M-72 offscreen Qt clipping regression test for ExtrasPage under Liberation Sans at 100% and 150%."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)

from nfua_common.testing import offscreen  # noqa: E402

offscreen.setup(app="nfua-install", scale=None)

from nfua_common.testing import clipcheck, require_harness  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

require_harness()
import busfix  # noqa: E402
import fixture  # noqa: E402

t = Checks("extras-clipcheck")
W = tempfile.mkdtemp(prefix="nfua-install-clip-")
fx = fixture.build(W)
fx.apply_env(NFUA_INSTALL_NO_MODAL="1")
bus = busfix.start(fx)
os.environ["NFUA_INSTALL_BUS_ADDRESS"] = bus.address

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QHeaderView, QScrollArea, QSplitter  # noqa: E402
from nfua_install import extras  # noqa: E402
from nfua_install.ui import app as ui  # noqa: E402

qapp = ui.build()
REAL_DATA = extras.load(extras.FILE)
INST = {
    "nfua-gamemode": fixture.pkg("0.1.0-1", "0.1.0-1", "Game Mode"),
    "nfua-presets": fixture.pkg("0.1.0-1", "0.1.0-1", "Performance Presets"),
}
STATES = {c["id"]: extras.state(c, INST) for c in REAL_DATA["components"]}


def make_extras_window(scale, tick_many=False):
    f = qapp.font()
    f.setFamily("Liberation Sans")
    f.setPointSizeF(round(10.0 * scale, 1))
    qapp.setFont(f)
    app = ui.App(qapp, confirm=lambda _dlg: False)
    win = app.win
    avail = qapp.primaryScreen().availableGeometry()
    t.ok(win.width() <= avail.width() and win.height() <= avail.height(),
         "window size (%dx%d) clamped to screen (%dx%d) @ %.2gx"
         % (win.width(), win.height(), avail.width(), avail.height(), scale))
    page = win.pages["extras"]
    page.data = REAL_DATA
    page.states = STATES
    page.inst = INST
    if tick_many:
        page.select(["gamer", "voice", "studio"])
    else:
        page.fill(REAL_DATA, STATES, INST)
        page.tree.setCurrentItem(page.tree.topLevelItem(0).child(1))
    win.stack.setCurrentWidget(page)
    page.note.setText("Ticked for you: Gamer, Voice commands, NFUA Studio. Nothing is installed until you press Install.")
    page.note.setVisible(tick_many)
    return win


def s_extras_layout_invariants():
    app = ui.App(qapp, confirm=lambda _dlg: False)
    page = app.win.pages["extras"]
    t.ok(page.d_name.wordWrap(), "d_name has wordWrap enabled")
    t.ok(page.d_plan.wordWrap(), "d_plan has wordWrap enabled")
    split = page.findChild(QSplitter)
    t.ok(split is not None and not split.childrenCollapsible(), "ExtrasPage has non-collapsible QSplitter")
    t.ok(isinstance(split.widget(1), QScrollArea), "right details pane is inside a QScrollArea")
    t.ok(page.tree.minimumWidth() >= 240, "QTreeWidget has minimumWidth >= 240", page.tree.minimumWidth())
    t.eq(page.tree.header().sectionResizeMode(0), QHeaderView.ResizeMode.Interactive,
         "tree column 0 uses Interactive resize mode")
    app.win.close()
    app.win.deleteLater()
    qapp.processEvents()


def s_clipcheck():
    clipcheck.check_no_clipping(t, lambda s: make_extras_window(s, tick_many=False),
                                scales=(1.0, 1.5), font_family="Liberation Sans", label="ExtrasPage single")
    clipcheck.check_no_clipping(t, lambda s: make_extras_window(s, tick_many=True),
                                scales=(1.0, 1.5), font_family="Liberation Sans", label="ExtrasPage multi-tick")


def s_browse_card_clipcheck_m128():
    """M-128: BrowsePage hides detailsPane when unselected, disables horizontal scrollbar on cards_scroll,
    closes details on × click, and AppCard never clips [Install] / action buttons at 150% and 200% DPI."""
    long_featured = {
        "format": 1,
        "curated": [],
        "categories": [
            {"id": "internet", "name": "Internet", "packages": [
                "program:chatter", "program:painter", "streamstudio", "mediaplayer",
            ]},
        ],
    }
    long_programs = {
        "format": 1,
        "programs": [
            {"id": "chatter", "title": "Very Long Browser Name For Scale Stress", "names": ["chatter"],
             "badge": "Early Alpha",
             "publisher": "Maker", "about": "A full description that should wrap cleanly without pushing buttons.",
             "route": {"via": "deb", "url": "https://localhost:1/x.deb", "hosts": ["localhost"],
                       "package": "google-chrome-stable", "digest": None, "source": "Adds source."}},
            {"id": "painter", "title": "Prism Launcher Long Flatpak App", "names": ["painter"],
             "publisher": "Org", "about": "Community launcher with a very long Flatpak id.",
             "route": {"via": "flathub", "id": "org.prismlauncher.PrismLauncher"}},
        ],
    }
    feat_path = os.path.join(W, "m128-featured.json")
    prog_path = os.path.join(W, "m128-programs.json")
    import json
    with open(feat_path, "w") as f:
        json.dump(long_featured, f)
    with open(prog_path, "w") as f:
        json.dump(long_programs, f)
    old_feat = os.environ.get("NFUA_INSTALL_FEATURED")
    old_prog = os.environ.get("NFUA_INSTALL_PROGRAMS")
    os.environ["NFUA_INSTALL_FEATURED"] = feat_path
    os.environ["NFUA_INSTALL_PROGRAMS"] = prog_path
    orig_font = qapp.font()
    try:
        from nfua_install import catalog
        cats = catalog.load(with_details=True)
        for scale in (1.0, 1.5, 2.0):
            pt = round(10.0 * scale, 1)
            f = qapp.font()
            f.setFamily("Liberation Sans")
            f.setPointSizeF(pt)
            qapp.setFont(f)
            app = ui.App(qapp, confirm=lambda _dlg: False)
            win = app.win
            win.setStyleSheet("QWidget { font-family: 'Liberation Sans'; font-size: %.1fpt; }" % pt)
            win.resize(1000, 640)
            win.show_page("browse")
            b = win.pages["browse"]
            b.fill_featured(cats, ())
            win.show()
            qapp.processEvents()

            t.eq(b.cards_scroll.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                 "M-128 @%.2gx: horizontal scrollbar disabled on cards_scroll" % scale)
            t.ok(not b.rscroll.isVisibleTo(win),
                 "M-128 @%.2gx: detailsPane hidden when no app is selected" % scale)

            # Check every AppCard button geometry with details closed, then open details and re-check
            for phase_name, open_details in (("closed", False), ("open", True)):
                if open_details:
                    first_key = next(iter(b.cards))
                    b._select_key(first_key)
                    qapp.processEvents()
                    t.ok(b.rscroll.isVisibleTo(win),
                         "M-128 @%.2gx: detailsPane opens on app selection" % scale)
                vp_w = b.cards_scroll.viewport().width()
                for key, card in b.cards.items():
                    btn = card.action_btn
                    t.ok(btn.sizeHint().width() <= btn.width(),
                         "M-128 @%.2gx (%s) %s: button sizeHint (%d) <= width (%d)"
                         % (scale, phase_name, key, btn.sizeHint().width(), btn.width()))
                    t.ok(btn.geometry().right() <= card.rect().right() and card.width() <= vp_w,
                         "M-128 @%.2gx (%s) %s: card/button fits viewport (%d <= %d)"
                         % (scale, phase_name, key, card.width(), vp_w))
            t.ok(b.b_close_details.sizeHint().width() <= b.b_close_details.width(),
                 "M-128 @%.2gx: details close button not clipped" % scale)

            # Check viewToggle buttons ("Cards" / "Compact Table") in both unchecked & bold checked states
            from PyQt6.QtGui import QFontMetrics
            for btn in (b.view_cards_b, b.view_table_b):
                for chk in (False, True):
                    btn.setChecked(chk)
                    qapp.processEvents()
                    bf = btn.font()
                    bf.setBold(True)
                    bold_adv = QFontMetrics(bf).horizontalAdvance(btn.text())
                    t.ok(btn.width() >= btn.sizeHint().width() and btn.width() >= bold_adv + 20,
                         "DPI @%.2gx: %r (checked=%s) width=%d >= hint=%d and bold=%d+20"
                         % (scale, btn.text(), chk, btn.width(), btn.sizeHint().width(), bold_adv))
            b.view_cards_b.setChecked(True)
            b.view_table_b.setChecked(False)
            qapp.processEvents()

            # Check _ElidedLabel on long Flatpak ID card (org.prismlauncher.PrismLauncher)
            p_card = b.find_card("prog:painter")
            t.ok(p_card is not None and p_card.pkg_lbl is not None,
                 "DPI @%.2gx: long Flatpak ID card has pkg_lbl" % scale)
            if p_card is not None and p_card.pkg_lbl is not None:
                lbl = p_card.pkg_lbl
                t.ok(isinstance(lbl, ui._ElidedLabel), "pkg_lbl is _ElidedLabel")
                t.eq(lbl.text(), "org.prismlauncher.PrismLauncher", "pkg_lbl retains full pkg_id text")
                t.eq(lbl.toolTip(), "org.prismlauncher.PrismLauncher", "pkg_lbl sets full pkg_id tooltip")
                elided_narrow = lbl.elided_text(80)
                t.ok(elided_narrow != lbl.text() and len(elided_narrow) < len(lbl.text())
                     and ("\u2026" in elided_narrow or "..." in elided_narrow),
                     "DPI @%.2gx: _ElidedLabel elides long Flatpak ID at narrow width" % scale, elided_narrow)

            b.b_close_details.click()
            qapp.processEvents()
            t.ok(b.current is None and not b.rscroll.isVisibleTo(win),
                 "M-128 @%.2gx: clicking × clears selection and hides detailsPane" % scale)
            win.hide()
            win.deleteLater()
            qapp.processEvents()
    finally:
        qapp.setFont(orig_font)
        qapp.processEvents()
        if old_feat is None:
            os.environ.pop("NFUA_INSTALL_FEATURED", None)
        else:
            os.environ["NFUA_INSTALL_FEATURED"] = old_feat
        if old_prog is None:
            os.environ.pop("NFUA_INSTALL_PROGRAMS", None)
        else:
            os.environ["NFUA_INSTALL_PROGRAMS"] = old_prog


def s_run_py_offscreen_smoke_m152():
    """M-152: run.py launches the Qt main loop offscreen without NameError or Traceback."""
    import socket
    import subprocess
    import time
    sock = os.path.join(W, "m152.sock")
    env = fx.env(NFUA_INSTALL_SERVER=sock, QT_QPA_PLATFORM="offscreen")
    env.pop("DISPLAY", None)
    p = subprocess.Popen([sys.executable, os.path.join(REPO, "run.py"), "--page", "browse"],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        end = time.time() + 15
        answered = ""
        while time.time() < end and p.poll() is None:
            if os.path.exists(sock):
                try:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                        s.settimeout(2)
                        s.connect(sock)
                        s.sendall(b"SHOW\n")
                        answered = s.recv(64).decode("utf-8", "replace").strip()
                        break
                except OSError:
                    pass
            time.sleep(0.05)
        t.eq(answered, "OK", "M-152: run.py started offscreen GUI and answered SHOW on socket", (p.poll(), answered))
    finally:
        p.terminate()
        try:
            out, err = p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate(timeout=5)
    t.ok("NameError" not in err and "Traceback" not in err, "M-152: run.py had no NameError or Traceback", err[-400:])


t.section(s_extras_layout_invariants)
t.section(s_clipcheck)
t.section(s_browse_card_clipcheck_m128)
t.section(s_run_py_offscreen_smoke_m152)
bus.stop()
fixture.remove(W)
from nfua_common import testing  # noqa: E402
testing.qt_exit(t, threads=[])
