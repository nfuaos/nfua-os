"""The installer's look sheet: the pictures the install-window tests saved in shots/ (dark and
light), composed into one sheet per look with a caption per page.

    QT_QPA_PLATFORM=offscreen python3 tools/installer_sheet.py [OUT_DIR] [--views]
Writes OUT_DIR/installer-look-sheet-dark.png and -light.png (default <apps>/notes/shots/nfua-games).
Run `ONLY=idark,ilight tests/all.sh` first: it makes the pictures. --views: the list view and the
"What to play?" card instead (views-look-sheet-*.png; pictures from `ONLY=bdark,blight`)."""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SHOTS = os.path.join(HERE, "shots")
PAGES = [("installer-choose", "1  Double-click: what to do"), ("installer-confirm", "2  Are you sure (publisher known)"),
         ("installer-confirm-unknown", "2b Are you sure (unknown, torrent)"), ("installer-form", "3  Install page"),
         ("installer-progress", "4  Progress"), ("installer-pick", "5  Which program starts the game"),
         ("installer-done", "6  Ready"), ("installer-fix", "6b Widescreen / 4K fix found"),
         ("installer-cancelled", "Cancelled"), ("installer-failed", "Did not finish"),
         ("installer-folder", "Unpacked folder: pick first"), ("settings-password", "Settings: password check"),
         ("uninstall", "Uninstall (to the trash)")]


VIEWS = [("list", "List view (3000 games)"), ("picks", "What to play? (list view)"),
         ("picks-tiles", "What to play? (tiles)"), ("picks-wide", "What to play? (wide window: five)")]


def main(out, pages=None, prefix="installer", cols=4):
    pages = pages or PAGES
    from PyQt6.QtCore import QRect, Qt
    from PyQt6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter
    app = QGuiApplication.instance() or QGuiApplication([])
    os.makedirs(out, exist_ok=True)
    for mode, bg, fg in (("dark", "#05070b", "#e8edf6"), ("light", "#d3dbe6", "#0f1723")):
        imgs = [(QImage(os.path.join(SHOTS, "%s-%s.png" % (n, mode))), cap) for n, cap in pages]
        imgs = [(i, c) for i, c in imgs if not i.isNull()]
        if not imgs:
            print("no pictures for %s (run the install-window tests first)" % mode)
            continue
        cw = max(i.width() for i, _c in imgs) // 2
        ch = max(i.height() for i, _c in imgs) // 2
        pad, cap_h = 24, 40
        rows = (len(imgs) + cols - 1) // cols
        sheet = QImage(cols * (cw + pad) + pad, rows * (ch + cap_h + pad) + pad + 60, QImage.Format.Format_RGB32)
        sheet.fill(QColor(bg))
        p = QPainter(sheet)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        f = QFont("Arial")
        f.setPixelSize(30)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(fg))
        p.drawText(pad, 44, "Game Library: %s (%s, shown at half size)" % (
            "adding a game from a setup file" if prefix == "installer" else "list view and What to play?", mode))
        f.setPixelSize(22)
        p.setFont(f)
        for k, (img, cap) in enumerate(imgs):
            x = pad + (k % cols) * (cw + pad)
            y = 60 + pad + (k // cols) * (ch + cap_h + pad)
            p.drawText(QRect(x, y, cw, cap_h), Qt.AlignmentFlag.AlignVCenter, cap)
            small = img.scaled(img.width() // 2, img.height() // 2, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            p.drawImage(x, y + cap_h, small)
            p.setPen(QColor("#38bdf8"))
            p.drawRect(x - 1, y + cap_h - 1, small.width() + 1, small.height() + 1)
            p.setPen(QColor(fg))
        p.end()
        path = os.path.join(out, "%s-look-sheet-%s.png" % (prefix, mode))
        sheet.save(path)
        print(path)
    del app


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--views"]
    out = args[0] if args else os.path.join(os.path.dirname(HERE), "notes", "shots", "nfua-games")
    if "--views" in sys.argv[1:]:
        main(out, VIEWS, "views", cols=2)
    else:
        main(out)
