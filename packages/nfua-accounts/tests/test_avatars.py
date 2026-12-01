#!/usr/bin/env python3
"""M-144 default & gallery avatar discovery, fallback display, and picker UI tests (offscreen)."""

import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]

import wire  # noqa: E402,F401  (finds nfua_common)
from nfua_common import testing  # noqa: E402
from nfua_common.testing import offscreen  # noqa: E402

TMP = offscreen.setup(app="nfua-accounts", model="B")

from PyQt6.QtCore import QEventLoop, QTimer  # noqa: E402
from PyQt6.QtGui import QColor, QImage  # noqa: E402
from PyQt6.QtWidgets import QPushButton  # noqa: E402

from nfua_common.testing.check import Checks  # noqa: E402

import accountdialogs as AD  # noqa: E402
import app as appmod  # noqa: E402
import icons  # noqa: E402
import pictures  # noqa: E402
import sandbox  # noqa: E402

t = Checks("avatars")
EXPECTED_GALLERY = ["Dragon", "Fox", "Hooded", "Phantom", "Pilot", "Ronin", "Wolf"]


def spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def until(cond, seconds=8.0):
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        spin(30)
    return bool(cond())


def section_discovery():
    dflt = pictures.default_avatar(96)
    t.ok(dflt is not None and os.path.isfile(dflt), "default_avatar(96) finds shipped/dev PNG", dflt)
    im = QImage(dflt)
    t.ok(not im.isNull() and im.width() >= 96 and im.height() >= 96, "default avatar image loads cleanly")

    gal = pictures.gallery()
    t.eq([lbl for _p, lbl in gal], EXPECTED_GALLERY, "gallery() discovers all 7 NFUA OS avatars in order")
    for p, lbl in gal:
        gim = QImage(p)
        t.ok(os.path.isfile(p) and not gim.isNull() and gim.width() > 0, "gallery avatar %s loads" % lbl, p)

    # Priority & deduplication across multiple dirs (system dir overrides dev sibling)
    sys_def = os.path.join(TMP, "sys-def")
    dev_def = os.path.join(TMP, "dev-def")
    sys_gal = os.path.join(TMP, "sys-gal")
    dev_gal = os.path.join(TMP, "dev-gal")
    for d in (sys_def, dev_def, sys_gal, dev_gal):
        os.makedirs(d, exist_ok=True)
    QImage(48, 48, QImage.Format.Format_ARGB32).save(os.path.join(sys_def, "nfua-default-avatar-48.png"), "PNG")
    QImage(96, 96, QImage.Format.Format_ARGB32).save(os.path.join(dev_def, "nfua-default-avatar-96.png"), "PNG")
    QImage(256, 256, QImage.Format.Format_ARGB32).save(os.path.join(sys_gal, "nfua-avatar-wolf.png"), "PNG")
    QImage(256, 256, QImage.Format.Format_ARGB32).save(os.path.join(dev_gal, "nfua-avatar-wolf.png"), "PNG")
    QImage(256, 256, QImage.Format.Format_ARGB32).save(os.path.join(dev_gal, "nfua-avatar-fox.png"), "PNG")

    cands = pictures.default_avatar_candidates(96, dirs=(sys_def, dev_def))
    t.eq(cands[0], os.path.join(sys_def, "nfua-default-avatar-48.png"),
         "default_avatar_candidates prefers earlier root directory")
    t.eq(pictures.default_avatar(96, dirs=()), None, "default_avatar returns None when no directory exists")

    merged = pictures.gallery(dirs=(sys_gal, dev_gal))
    t.eq([lbl for _p, lbl in merged], ["Fox", "Wolf"], "gallery() merges and orders canonical names")
    t.eq(dict((lbl, p) for p, lbl in merged)["Wolf"], os.path.join(sys_gal, "nfua-avatar-wolf.png"),
         "gallery() deduplicates by filename with earlier dir winning")


def section_fallback(qapp):
    # With shipped/dev default avatar present, empty/missing/corrupt path renders default avatar (not silhouette)
    corrupt = os.path.join(TMP, "corrupt.face")
    with open(corrupt, "wb") as f:
        f.write(b"not-a-png")
    sil = icons.silhouette(96).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    for label, path in (("empty", ""), ("missing", os.path.join(TMP, "no-such.face")), ("corrupt", corrupt)):
        pm = icons.account_picture(path, 96)
        t.eq((pm.width(), pm.height()), (96, 96), "account_picture(%s) returns 96x96 pixmap" % label)
        t.ok(pm.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied) != sil,
             "account_picture(%s) uses M-144 default avatar instead of silhouette" % label)

    # Custom image takes precedence over default avatar
    custom_path = os.path.join(TMP, "custom.png")
    cim = QImage(64, 64, QImage.Format.Format_ARGB32)
    cim.fill(QColor("#12ab34"))
    cim.save(custom_path, "PNG")
    custom_pm = icons.account_picture(custom_path, 96).toImage()
    t.eq(custom_pm.pixelColor(48, 48).name(), "#12ab34", "custom picture overrides default avatar")

    # When no default avatar exists (or default is corrupt), falls back cleanly to grey silhouette
    saved_dirs = pictures.DEFAULT_AVATAR_DIRS
    bad_dir = os.path.join(TMP, "bad-def")
    os.makedirs(bad_dir, exist_ok=True)
    with open(os.path.join(bad_dir, "nfua-default-avatar.png"), "wb") as f:
        f.write(b"broken")
    try:
        pictures.DEFAULT_AVATAR_DIRS = ()
        t.eq(icons.account_picture("", 96).toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), sil,
             "account_picture falls back to silhouette when no default avatar is staged")
        pictures.DEFAULT_AVATAR_DIRS = (bad_dir,)
        t.eq(icons.account_picture("", 96).toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied), sil,
             "account_picture falls back to silhouette when default avatar is corrupt")
    finally:
        pictures.DEFAULT_AVATAR_DIRS = saved_dirs


def section_picker_ui(qapp, app_obj, sb):
    # 1. Control Panel Change Picture page: 7 gallery buttons, select Wolf, submit -> ~/.face + SetIconFile
    cp = app_obj.open_page("picture", "alice")
    spin()
    gal_btns = [b for b in cp.findChildren(QPushButton) if b.objectName().startswith("galleryAvatar_")]
    t.eq(len(gal_btns), 7, "cpl page_picture renders 7 gallery avatar buttons")
    wolf_btn = cp.findChild(QPushButton, "galleryAvatar_wolf")
    t.ok(wolf_btn is not None, "cpl page_picture has galleryAvatar_wolf")
    btn_change = cp.findChild(QPushButton, "btn_change")
    t.ok(btn_change is not None and not btn_change.isEnabled(), "cpl Change Picture starts disabled until picked")
    wolf_btn.click()
    spin()
    t.ok(cp.picture_choice and cp.picture_choice.endswith("nfua-avatar-wolf.png"),
         "clicking Wolf gallery button selects nfua-avatar-wolf.png", cp.picture_choice)
    t.ok(btn_change.isEnabled(), "Change Picture button wakes after choosing a gallery avatar")
    btn_change.click()
    t.ok(until(lambda: not app_obj.ctrl.working and not app_obj.ctrl.reading), "cpl picture change completes")
    face = os.path.join(os.environ["HOME"], ".face")
    t.ok(os.path.isfile(face), "cpl gallery avatar wrote ~/.face in sandbox HOME")
    fim = QImage(face)
    t.eq((fim.width(), fim.height()), (448, 448), "cpl gallery avatar prepared to 448x448 PNG")
    t.ok(sb.db()["users"]["alice"]["icon"].endswith("/icons/alice"), "cpl gallery avatar updated SetIconFile")

    # 2. Settings > Your info PictureDialog (--dialog picture): 7 gallery buttons + Default picture
    me = app_obj.ctrl.state.me
    dlg = AD.PictureDialog(app_obj.look, None, app_obj.ctrl, me)
    dlg_gal = [b for b in dlg.findChildren(QPushButton) if b.objectName().startswith("galleryAvatar_")]
    t.eq(len(dlg_gal), 7, "PictureDialog renders 7 gallery avatar buttons")
    t.ok(not dlg.ok_btn.isEnabled(), "PictureDialog OK starts disabled")
    dragon_btn = dlg.findChild(QPushButton, "galleryAvatar_dragon")
    t.ok(dragon_btn is not None, "PictureDialog has galleryAvatar_dragon")
    dragon_btn.click()
    spin()
    t.ok(dlg.path and dlg.path.endswith("nfua-avatar-dragon.png"),
         "PictureDialog gallery click selects dragon without touching cache yet", dlg.path)
    t.ok(dlg.ok_btn.isEnabled(), "PictureDialog OK wakes on gallery selection")
    dlg.submit()
    t.ok(until(lambda: dlg.changed and not app_obj.ctrl.working), "PictureDialog submit updates avatar")
    dlg.close()

    # Reset back to Default picture via PictureDialog
    app_obj.ctrl.load_now()
    dlg2 = AD.PictureDialog(app_obj.look, None, app_obj.ctrl, app_obj.ctrl.state.me)
    def_btn = dlg2.findChild(QPushButton, "btn_default")
    t.ok(def_btn is not None, "PictureDialog has Default picture button")
    def_btn.click()
    spin()
    t.eq(dlg2.path, "", "Default picture sets path=''")
    dlg2.submit()
    t.ok(until(lambda: dlg2.changed and not app_obj.ctrl.working), "PictureDialog default reset completes")
    t.ok(not os.path.exists(face), "Default picture clears ~/.face")
    t.eq(sb.db()["users"]["alice"]["icon"], "", "Default picture clears SetIconFile")
    dlg2.close()


def main():
    sb = sandbox.Sandbox(os.path.join(TMP, "sb"))
    qapp, app_obj = appmod.build(2)
    app_obj.ctrl.load_now()
    try:
        t.section(section_discovery, "M-144 avatar discovery")
        t.section(lambda: section_fallback(qapp), "M-144 default avatar fallback")
        t.section(lambda: section_picker_ui(qapp, app_obj, sb), "M-144 gallery picker UI")
    finally:
        for w in app_obj.windows():
            w.close()
        app_obj.ctrl.stop()
        sb.stop()
    return testing.qt_exit(t)


if __name__ == "__main__":
    main()
