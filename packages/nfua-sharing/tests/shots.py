"""Not a test: pictures of every window, both looks, 200 % (model B), for the report and for
before / after comparison. Run on a hidden screen:
    nfua_hidden --app nfua-sharing --look fonts,icons,themes --env NFUA_SHARING_SCALE=2 -- python3 tests/shots.py OUTDIR
Uses the same sandbox as the tests (private smb.conf, stand-ins, private bus with the service)."""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
d = os.environ.get("DISPLAY", "")
if d in ("", ":0", ":0.0"):
    sys.exit("not on a hidden screen (DISPLAY=%r)" % d)
if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
    os.execve(sys.executable, [sys.executable] + sys.argv,
              {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_"))})

import fixture   # noqa: E402

OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "shots"))
os.makedirs(OUT, exist_ok=True)
W = tempfile.mkdtemp(prefix="nfsh-shots-", dir=os.environ.get("W") or None)
HOME = os.environ["HOME"]
for f in ("Documents", "Pictures", "Public", "Projects", "Фото"):
    os.makedirs(os.path.join(HOME, f), exist_ok=True)
fixture.apply(fixture.setup(W))
BUS = fixture.Bus(W)
BUS.start_service(stop_pid=os.getppid())
BUS.start_firewall(allowed=False)
os.environ["NFUA_SHARING_BUS_ADDRESS"] = BUS.address
os.environ.setdefault("NFUA_SHARING_SCALE", "2")

import sharenames   # noqa: E402
sharenames.use_library()

from nfua_common import scale    # noqa: E402
scale.qt_scaling_off("nfua-sharing")

from PyQt6.QtCore import QEventLoop, QPoint, QTimer   # noqa: E402
from PyQt6.QtWidgets import QMenu   # noqa: E402

import app as appmod   # noqa: E402
import dialogs as D   # noqa: E402
import sharelook as looks   # noqa: E402
import shares as S   # noqa: E402

qapp, LOOK, CFG = appmod.build()
CTX = D.Ctx(LOOK)
ME = S.sid_of_user(S.me())


def spin(ms=80):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def shot(w, name):
    w.show()
    spin(250)
    w.grab().save(os.path.join(OUT, name + ".png"))


def set_mode(m):
    CFG.set("theme", m)
    qapp._nfua_sharing_follow.apply()
    spin(100)


def run(m):
    set_mode(m)
    docs = os.path.join(HOME, "Documents")
    S.stop_sharing(docs)
    # Give access to (the submenu as the hook adds it)
    import explorer_hook as H
    menu = QMenu()
    menu.addAction("Open")
    menu.addAction("Open in new window")
    menu.addSeparator()
    sub = H.add_menu(menu, docs)
    menu.addSeparator()
    menu.addMenu("Send to")
    menu.addSeparator()
    menu.addAction("Properties")
    menu.popup(QPoint(40, 40))
    spin(150)
    sub.popup(QPoint(40 + menu.width(), 40 + menu.actionGeometry(sub.menuAction()).y()))
    spin(250)
    big = menu.grab()
    sm = sub.grab()
    from PyQt6.QtGui import QPainter, QPixmap, QColor
    pm = QPixmap(big.width() + sm.width(), max(big.height(), sm.height() + menu.actionGeometry(sub.menuAction()).y()))
    pm.fill(QColor(looks.C["page"]))
    p = QPainter(pm)
    p.drawPixmap(0, 0, big)
    p.drawPixmap(big.width() - 2, menu.actionGeometry(sub.menuAction()).y(), sm)
    p.end()
    pm.save(os.path.join(OUT, "menu-%s.png" % m))
    sub.close()
    menu.close()
    # Network access, page 1 with Everyone added
    na = D.NetworkAccess(CTX, docs)
    na.name_box.setEditText("Everyone")
    na.add_typed()
    shot(na, "network-access-%s" % m)
    na.do_share()
    spin(200)
    shot(na, "network-access-shared-%s" % m)
    na.close()
    # Remove access
    st = D.StopSharing(CTX, docs)
    shot(st, "remove-access-%s" % m)
    st.close()
    # Sharing tab
    pw = D.PropertiesWindow(CTX, docs)
    shot(pw, "sharing-tab-%s" % m)
    pw.close()
    # Advanced Sharing + Permissions
    adv = D.AdvancedSharing(CTX, docs)
    shot(adv, "advanced-sharing-%s" % m)
    perm = D.PermissionsDialog(CTX, "Documents", S.shares_for(docs)[0].acl, adv)
    perm.list.setCurrentRow(1)
    shot(perm, "permissions-%s" % m)
    perm.close()
    adv.close()
    # warning and refusal
    na2 = D.NetworkAccess(CTX, os.path.join(HOME, "Projects"))
    shot(na2, "network-access-warning-%s" % m)
    na2.close()
    # password
    pd = D.PasswordDialog(CTX)
    shot(pd, "network-password-%s" % m)
    pd.close()
    # Control Panel page, all sections open
    import cpl
    page = cpl.AdvancedSettings(CTX, "shares")
    page.public_net.set_open(True)
    page.all_net.set_open(True)
    page.resize(LOOK.px(860), LOOK.px(1500))
    shot(page, "advanced-sharing-settings-%s" % m)
    page.close()
    S.stop_sharing(docs)


try:
    for m in ("dark", "light"):
        run(m)
finally:
    BUS.stop()
print("pictures in", OUT)
