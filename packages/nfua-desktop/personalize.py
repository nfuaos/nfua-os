"""Personalize: compact desktop background (Picture / Solid color / Slideshow with bundled
wallpapers and selected-pictures or folder rotation), unified Colors, and desktop icon switches.
Every change applies (and is saved) at once."""
import json
import os
import sys

from PyQt6 import sip
from PyQt6.QtCore import QPointF, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
                             QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QRadioButton,
                             QScrollArea, QVBoxLayout, QWidget)

import colours
import slideshow as SS
import wallpaper as WP
from bridge import EXPLORER_DIR, K, core, ui_family
from nfua_common import automation

_open = []
PICTURES = "Pictures (*.png *.jpg *.jpeg *.jfif *.bmp *.gif *.webp *.tif *.tiff *.svg *.heic *.avif);;All files (*)"
ICON_SIZES = [(96, "Large icons"), (48, "Medium icons"), (32, "Small icons")]
SLIDE_INTERVALS = [(1, "1 minute"), (10, "10 minutes"), (30, "30 minutes"),
                   (60, "1 hour"), (360, "6 hours"), (1440, "1 day")]
THUMB_COLS = 5
THUMB_SIZE = QSize(76, 44)
FOOTER_LINKS = (
    ("studio", "NFUA Studio", ("nfua-studio",)),
    ("start_wheel", "Start button & wheel", ("nfua-presets", "--configure")),
    ("lockscreen", "Lock screen background", ("nfua-settings", "--page", "lockscreen")),
)
FOLDER_STYLES = (("classic", "Classic / Rounded"), ("esports", "Esports"))
FOLDER_STYLE_SETTINGS_ICON = {"classic": "line", "esports": "sharp"}
FOLDER_STYLE_BUTTON_STYLES = {
    "classic": "QPushButton { border-radius: 7px; }",
    "esports": "QPushButton { border-radius: 0px; }",
}
FOLDER_STYLE_TIP = "Sets both folder icons and Settings icons — customize separately in Settings"
FOLDER_STYLE_LOCKED = "started from an %s: folder style is changed only from the desktop" % automation.label()
HUE_SHIFT_MODES = (("off", "Off"), ("slow", "Slow"), ("medium", "Medium"), ("fast", "Fast"))
HUE_SHIFT_HINT = "Subtle zero-compositor colour cycle; auto-pauses in games & fullscreen"


def _explorer_args(*args):
    """CLI argv for nfua-explorer (installed command first, else EXPLORER_DIR/run.py)."""
    argv = colours._app_args("nfua-explorer", *args)
    if argv:
        return argv
    run_py = os.path.join(EXPLORER_DIR, "run.py")
    if os.path.isfile(run_py):
        return [sys.executable, run_py, *map(str, args)]
    return None


def _settings_args(*args):
    """CLI argv for nfua-settings (installed command on PATH / ~/.local/bin, or None)."""
    return colours._app_args("nfua-settings", *args)


def _settings_cfg_path():
    """Settings' own config file path, for the automation safety gate."""
    cfg_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(cfg_home, "nfua", "settings", "config.json")


def _folder_style_gate():
    """None, or why this process may not change the Explorer's folder_icons."""
    return colours.automation_locked(getattr(core, "CFG_PATH", ""), FOLDER_STYLE_LOCKED)


def _read_folder_style():
    """-> (style or None, writable_cli_available) from `nfua-explorer --get folder_icons`."""
    fallback = getattr(core, "folder_icons", lambda: None)()
    fallback = fallback if fallback in dict(FOLDER_STYLES) else None
    argv = _explorer_args("--get", "folder_icons")
    if not argv:
        return fallback, False
    rc, out, _err = colours._run_tool(argv, timeout=3.0)
    if rc != 0:
        return fallback, False
    raw = (out or "").strip()
    try:
        val = json.loads(raw) if raw else ""
    except ValueError:
        val = raw.strip('"')
    if val in dict(FOLDER_STYLES):
        return val, True
    return fallback, False


def pick_frame(p, rect):
    """Frame of the chosen / pointed-at tile, in the look in force (read when painting)."""
    p.setPen(QPen(K.desk_pick, 2))
    p.drawRect(rect.adjusted(1, 1, -1, -1))
    if K.desk_pick_inner.alpha():
        p.setPen(QPen(K.desk_pick_inner, 1))
        p.drawRect(rect.adjusted(2, 2, -3, -3))


class Swatch(QWidget):
    clicked = pyqtSignal(str)

    def __init__(self, color, side=28):
        super().__init__()
        self.color, self.chosen = color, False
        self.setFixedSize(side, side)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(color)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.color))
        if self.chosen or self.underMouse():
            pick_frame(p, self.rect())
        p.end()

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.color)


class Thumb(QWidget):
    clicked = pyqtSignal(str)

    def __init__(self, path, size=THUMB_SIZE, checkable=False, checked=False, chosen=False):
        super().__init__()
        self.path = path
        self.checkable = checkable
        self.checked = checked
        self.chosen = chosen
        self.setFixedSize(size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        title = WP.wallpaper_title(path)
        self.setToolTip(title if title == path else "%s\n%s" % (title, path))
        self.pm = None
        px = size * max(1.0, self.devicePixelRatioF())        # device pixels of the tile, at the screen's scale
        core.run_async(lambda: WP.preview(path, "fill", "#000000", px), self._ready, thumbs=True)

    def _ready(self, img):
        if sip.isdeleted(self):                   # the row was refilled / the window closed meanwhile
            return
        if img is not None and not isinstance(img, Exception):
            self.pm = QPixmap.fromImage(img)
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), K.desk_tile)
        if self.pm is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            p.drawPixmap(self.rect(), self.pm)
        if self.chosen or self.underMouse():
            pick_frame(p, self.rect())
        if self.checkable:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            box = QRect(self.width() - 18, 4, 14, 14)
            if self.checked:
                p.fillRect(box, K.accent)
                p.setPen(QPen(QColor("#ffffff"), 1.8))
                p.drawPolyline([QPointF(box.left() + 3, box.top() + 7),
                                QPointF(box.left() + 6, box.top() + 10),
                                QPointF(box.left() + 11, box.top() + 4)])
            else:
                p.fillRect(box, QColor(0, 0, 0, 140))
                p.setPen(QPen(QColor("#ffffff"), 1))
                p.drawRect(box.adjusted(0, 0, -1, -1))
        p.end()

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.path)


class IconSettings(QDialog):
    """Desktop Icon Settings dialog: which built-in icons are on the desktop."""

    def __init__(self, view, parent):
        super().__init__(parent)
        self.view = view
        self.setWindowTitle("Desktop Icon Settings")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.addWidget(QLabel("Desktop icons"))
        self.boxes = {}
        for key, text in (("pc", "Computer (This PC)"), ("home", "User's Files"), ("trash", "Recycle Bin")):
            b = QCheckBox(text)
            b.setChecked(bool(view.cfg["special"].get(key)))
            lay.addWidget(b)
            self.boxes[key] = b
        lay.addSpacing(8)
        self.dup = QCheckBox("Hide launcher files that do the same as one of these icons")
        self.dup.setChecked(bool(view.cfg.get("hide_duplicates", True)))
        lay.addWidget(self.dup)
        self.arrow = QCheckBox("Show the shortcut arrow on links and launchers")
        self.arrow.setChecked(bool(view.cfg.get("shortcut_arrow", True)))
        lay.addWidget(self.arrow)
        lay.addSpacing(10)
        row = QHBoxLayout()
        row.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)

    def accept(self):
        self.view.change({"special": {k: b.isChecked() for k, b in self.boxes.items()},
                          "hide_duplicates": self.dup.isChecked(), "shortcut_arrow": self.arrow.isChecked()})
        super().accept()


class Personalize(QDialog):
    def __init__(self, view):
        super().__init__(None)
        self.view = view
        self.setWindowTitle("Personalization")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowIcon(core.icon("desktop"))
        body = QWidget()                         # in a scroll area: taller than the screen it scrolls
        lay = QVBoxLayout(body)
        lay.setContentsMargins(20, 14, 20, 14)
        lay.setSpacing(6)
        head = QLabel("Background")
        head.setStyleSheet("QLabel{font-family:'%s';font-weight:300;font-size:18pt;}"     # ui role, light
                           % ui_family().replace("'", ""))
        lay.addWidget(head)

        lay.addWidget(QLabel("Background"))
        self.kind = QComboBox()
        self.kind.addItem("Picture", "picture")
        self.kind.addItem("Solid color", "color")
        self.kind.addItem("Slideshow", "slideshow")
        self.kind.setFixedWidth(240)
        lay.addWidget(self.kind)

        # ---- Slideshow source & interval controls (shown when Background == Slideshow)
        self.slideshow_part = QWidget()
        sl = QVBoxLayout(self.slideshow_part)
        sl.setContentsMargins(0, 4, 0, 0)
        sl.setSpacing(6)
        src_row = QHBoxLayout()
        src_row.setSpacing(12)
        src_row.addWidget(QLabel("Rotate:"))
        self.src_pics = QRadioButton("Selected pictures")
        self.src_folder = QRadioButton("Folder")
        self._src_grp = QButtonGroup(self)
        self._src_grp.addButton(self.src_pics, 0)
        self._src_grp.addButton(self.src_folder, 1)
        src_row.addWidget(self.src_pics)
        src_row.addWidget(self.src_folder)
        src_row.addStretch(1)
        sl.addLayout(src_row)

        self.folder_row = QWidget()
        fr = QHBoxLayout(self.folder_row)
        fr.setContentsMargins(0, 0, 0, 0)
        fr.setSpacing(8)
        self.ss_folder_lbl = QLabel("No folder selected")
        self.ss_folder_lbl.setWordWrap(True)
        self.ss_folder_btn = QPushButton("Browse folder…")
        self.ss_folder_btn.clicked.connect(self.browse_folder)
        fr.addWidget(self.ss_folder_lbl, 1)
        fr.addWidget(self.ss_folder_btn)
        sl.addWidget(self.folder_row)

        self.sel_hint = QLabel("")
        self.sel_hint.setWordWrap(True)
        sl.addWidget(self.sel_hint)

        srow = QHBoxLayout()
        srow.setSpacing(8)
        srow.addWidget(QLabel("Change every"))
        self.ss_interval = QComboBox()
        for mins, text in SLIDE_INTERVALS:
            self.ss_interval.addItem(text, mins)
        self.ss_interval.setFixedWidth(130)
        srow.addWidget(self.ss_interval)
        self.ss_shuffle = QCheckBox("Shuffle")
        srow.addWidget(self.ss_shuffle)
        self.ss_next = QPushButton("Next picture")
        self.ss_next.clicked.connect(self._next_picture)
        srow.addWidget(self.ss_next)
        srow.addStretch(1)
        sl.addLayout(srow)
        lay.addWidget(self.slideshow_part)

        # ---- Picture thumbnails (bundled 5 + recent user pictures)
        self.thumbs_part = QWidget()
        tl = QVBoxLayout(self.thumbs_part)
        tl.setContentsMargins(0, 4, 0, 0)
        tl.setSpacing(6)
        self.pic_label = QLabel("Choose your picture")
        tl.addWidget(self.pic_label)
        self.thumb_grid = QGridLayout()
        self.thumb_grid.setSpacing(6)
        tgw = QWidget()
        tgw.setLayout(self.thumb_grid)
        trow = QHBoxLayout()
        trow.addWidget(tgw)
        trow.addStretch(1)
        tl.addLayout(trow)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        self.browse_btn = QPushButton("Browse…")
        self.browse_btn.clicked.connect(self.browse)
        brow.addWidget(self.browse_btn)
        self.all_builtin_btn = QPushButton("Select all built-in")
        self.all_builtin_btn.clicked.connect(self._select_all_builtin)
        brow.addWidget(self.all_builtin_btn)
        brow.addStretch(1)
        tl.addLayout(brow)
        lay.addWidget(self.thumbs_part)

        # ---- Fit (shown for Picture and Slideshow)
        self.fit_part = QWidget()
        fl = QVBoxLayout(self.fit_part)
        fl.setContentsMargins(0, 2, 0, 0)
        fl.setSpacing(4)
        fl.addWidget(QLabel("Choose a fit"))
        self.fit = QComboBox()
        for key, text in WP.STYLES:
            self.fit.addItem(text, key)
        self.fit.setFixedWidth(240)
        fl.addWidget(self.fit)
        lay.addWidget(self.fit_part)

        # ---- Ambient hue shift (shown for Picture and Slideshow)
        self.hue_shift_part = QWidget()
        hl = QVBoxLayout(self.hue_shift_part)
        hl.setContentsMargins(0, 4, 0, 0)
        hl.setSpacing(3)
        hrow = QHBoxLayout()
        hrow.setSpacing(6)
        self.hue_shift_label = QLabel("Ambient hue shift")
        hrow.addWidget(self.hue_shift_label)
        self._hue_shift_group, self.hue_shift_btns = colours.make_button_group(
            self, hrow, HUE_SHIFT_MODES, "hueShift_", self._set_hue_shift,
        )
        hrow.addStretch(1)
        hl.addLayout(hrow)
        self.hue_shift_hint = QLabel(HUE_SHIFT_HINT)
        self.hue_shift_hint.setWordWrap(True)
        hl.addWidget(self.hue_shift_hint)
        lay.addWidget(self.hue_shift_part)

        # ---- Solid background color (ONLY shown when Background == Solid color, M-08)
        self.color_part = QWidget()
        col_l = QVBoxLayout(self.color_part)
        col_l.setContentsMargins(0, 4, 0, 0)
        col_l.setSpacing(6)
        self.color_label = QLabel("Choose your background color")
        col_l.addWidget(self.color_label)
        grid = QGridLayout()
        grid.setSpacing(3)
        self.swatches = []
        for n, c in enumerate(WP.COLORS):
            s = Swatch(c)
            s.clicked.connect(self.set_color)
            grid.addWidget(s, n // 8, n % 8)
            self.swatches.append(s)
        gw = QWidget()
        gw.setLayout(grid)
        row = QHBoxLayout()
        row.addWidget(gw)
        row.addStretch(1)
        col_l.addLayout(row)
        custom = QPushButton("Custom color")
        custom.clicked.connect(self.custom_color)
        row = QHBoxLayout()
        row.addWidget(custom)
        row.addStretch(1)
        col_l.addLayout(row)
        lay.addWidget(self.color_part)

        lay.addSpacing(8)
        self.colours = colours.ColorsSection(ink=lambda: K.text.name())     # light / dark + unified palette
        lay.addWidget(self.colours)
        lay.addSpacing(8)
        head2 = QLabel("Desktop icons")
        head2.setStyleSheet("QLabel{font-size:13pt;}")
        lay.addWidget(head2)
        row = QHBoxLayout()
        self.size = QComboBox()
        for px, text in ICON_SIZES:
            self.size.addItem(text, px)
        self.size.setFixedWidth(160)
        row.addWidget(self.size)
        self.show_icons = QCheckBox("Show desktop icons")
        self.auto = QCheckBox("Auto arrange")
        self.align = QCheckBox("Align to grid")
        for b in (self.show_icons, self.auto, self.align):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        fs_row = QHBoxLayout()
        fs_row.setSpacing(6)
        self.folder_style_label = QLabel("Icon & folder style")
        self.folder_style_label.setToolTip(FOLDER_STYLE_TIP)
        fs_row.addWidget(self.folder_style_label)
        self._folder_style_group, self.folder_style_btns = colours.make_button_group(
            self, fs_row, FOLDER_STYLES, "folderStyle_", self._set_folder_style,
        )
        for _b in self.folder_style_btns.values():
            _b.setToolTip(FOLDER_STYLE_TIP)
        fs_row.addStretch(1)
        lay.addLayout(fs_row)
        self.folder_style_msg = QLabel("")
        self.folder_style_msg.setWordWrap(True)
        self.folder_style_msg.hide()
        lay.addWidget(self.folder_style_msg)
        row = QHBoxLayout()
        icons = QPushButton("Desktop icon settings")
        icons.clicked.connect(lambda: IconSettings(self.view, self).exec())
        row.addWidget(icons)
        row.addStretch(1)
        lay.addLayout(row)

        lay.addSpacing(6)
        links = QHBoxLayout()
        links.setSpacing(14)
        self.footer_links = {}
        for key, text, _cmd in FOOTER_LINKS:
            lbl = QLabel('<a href="%s">%s</a>' % (key, text))
            lbl.setObjectName("footerLink_" + key)
            lbl.linkActivated.connect(self._open_footer_link)
            links.addWidget(lbl)
            self.footer_links[key] = lbl
        links.addStretch(1)
        lay.addLayout(links)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        bottom = QHBoxLayout()                    # Close stays in view however far the page scrolls
        bottom.setContentsMargins(20, 6, 20, 12)
        bottom.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        outer.addLayout(bottom)
        self.body, self.scroll = body, scroll
        self.thumbs = []
        self.load()
        body.adjustSize()
        hint = body.sizeHint()
        screen = self.screen().availableGeometry() if self.screen() else None
        foot = 46                                  # the Close row under the scroll area
        high = min(hint.height() + foot, (screen.height() - 60) if screen else hint.height() + foot)
        bar = scroll.verticalScrollBar().sizeHint().width() if high < hint.height() + foot else 0
        self.resize(hint.width() + bar, high)
        self.kind.currentIndexChanged.connect(self.kind_changed)
        self.fit.currentIndexChanged.connect(lambda _i: self.change({"wallpaper": {"style": self.fit.currentData()}}))
        self.src_pics.toggled.connect(self._source_toggled)
        self.ss_interval.currentIndexChanged.connect(self._slideshow_changed)
        self.ss_shuffle.toggled.connect(self._slideshow_changed)
        self.size.currentIndexChanged.connect(lambda _i: self.change({"icon_size": self.size.currentData()}))
        self.show_icons.toggled.connect(lambda on: self.view.set_icons_shown(on))
        self.auto.toggled.connect(lambda on: self.view.set_auto_arrange(on))
        self.align.toggled.connect(lambda on: self.view.set_align(on))
        self.colours.changed.connect(self._refresh_folder_style)
        self.colours.changed.connect(self._refresh_hue_shift)
        view.statusChanged.connect(self.load)

    # ---- state
    def _available_pictures(self, wp):
        """Bundled 5 wallpapers + recent user pictures + any selected slideshow pictures, deduplicated."""
        out, seen = [], set()

        def add(p):
            if not p or not isinstance(p, str):
                return
            rp = os.path.realpath(p) if os.path.isfile(p) else None
            if rp and rp not in seen:
                seen.add(rp)
                out.append(p)

        for p in WP.bundled_wallpapers():
            add(p)
        if wp.get("image"):
            add(wp.get("image"))
        for p in (self.view.cfg.get("wallpaper_history") or []):
            add(p)
        for p in SS.selected_pictures(wp):
            add(p)
        return out[:10]

    def _slideshow_source(self, wp):
        ss = SS.settings_of(wp)
        if ss.get("source") in ("folder", "pictures"):
            return ss["source"]
        if ss.get("pictures") and not ss.get("folder"):
            return "pictures"
        if ss.get("folder") and not ss.get("pictures"):
            return "folder"
        return "pictures"

    def load(self):
        """Show the current settings (also after they changed elsewhere)."""
        cfg = self.view.cfg
        wp = cfg["wallpaper"]
        mode = SS.mode_of(wp)
        ss = SS.settings_of(wp)
        src_mode = self._slideshow_source(wp)
        widgets = (self.kind, self.fit, self.size, self.show_icons, self.auto, self.align,
                   self.src_pics, self.src_folder, self.ss_interval, self.ss_shuffle)
        for w in widgets:
            w.blockSignals(True)
        kidx = max(self.kind.findData(mode), 0)
        self.kind.setCurrentIndex(kidx)
        self.fit.setCurrentIndex(max(self.fit.findData(wp.get("style")), 0))
        self.src_pics.setChecked(src_mode == "pictures")
        self.src_folder.setChecked(src_mode == "folder")
        iv = ss["interval_min"]
        ii = self.ss_interval.findData(iv)
        if ii < 0:
            self.ss_interval.addItem("%d min" % iv, iv)
            ii = self.ss_interval.count() - 1
        self.ss_interval.setCurrentIndex(ii)
        self.ss_shuffle.setChecked(bool(ss["shuffle"]))
        i = self.size.findData(int(cfg["icon_size"]))
        if i < 0:                                   # a size set with Ctrl+wheel: show it too
            self.size.addItem("%d px icons" % int(cfg["icon_size"]), int(cfg["icon_size"]))
            i = self.size.count() - 1
        self.size.setCurrentIndex(i)
        self.show_icons.setChecked(bool(cfg.get("show_icons", True)))
        self.auto.setChecked(bool(cfg.get("auto_arrange")))
        self.align.setChecked(bool(cfg.get("align_to_grid", True)))
        for w in widgets:
            w.blockSignals(False)

        is_pic = mode == "picture"
        is_ss = mode == "slideshow"
        is_col = mode == "color"
        is_sel_pics = is_ss and src_mode == "pictures"
        self.slideshow_part.setVisible(is_ss)
        self.folder_row.setVisible(is_ss and src_mode == "folder")
        self.sel_hint.setVisible(is_sel_pics)
        self.thumbs_part.setVisible(is_pic or is_sel_pics)
        self.all_builtin_btn.setVisible(is_sel_pics)
        self.fit_part.setVisible(is_pic or is_ss)
        self.hue_shift_part.setVisible(is_pic or is_ss)
        self.color_part.setVisible(is_col)
        self.pic_label.setText("Choose pictures to rotate" if is_sel_pics else "Choose your picture")
        self.ss_folder_lbl.setText(ss["folder"] or "No folder selected")
        sel_pics = SS.selected_pictures(wp)
        self.sel_hint.setText("Click thumbnails below to include or exclude them (%d selected)." % len(sel_pics))
        self.ss_next.setEnabled(self.view.slides.cfg is not None)
        for s in self.swatches:
            s.chosen = s.color.lower() == (wp.get("color") or "").lower()
            s.update()
        avail = tuple(self._available_pictures(wp))
        key = (mode, src_mode, wp.get("image"), tuple(sel_pics), avail)
        if key != getattr(self, "_shown", None):
            self._shown = key
            self.fill_thumbs(avail, mode, wp.get("image"), sel_pics)
        self._refresh_hue_shift()
        self._refresh_folder_style()

    def _refresh_hue_shift(self):
        cur = self.view.cfg.get("wallpaper_hue_shift", "off")
        if cur not in dict(HUE_SHIFT_MODES):
            cur = "off"
        acc = self.colours.accent() if hasattr(self, "colours") else colours.DEFAULT_ACCENT
        colours.sync_button_group(self._hue_shift_group, self.hue_shift_btns, cur, True, acc)

    def _set_hue_shift(self, mode):
        if mode not in dict(HUE_SHIFT_MODES):
            return
        self.change({"wallpaper_hue_shift": mode})
        self._refresh_hue_shift()

    def _refresh_folder_style(self):
        cur, avail = _read_folder_style()
        why = _folder_style_gate()
        acc = self.colours.accent() if hasattr(self, "colours") else colours.DEFAULT_ACCENT
        colours.sync_button_group(self._folder_style_group, self.folder_style_btns,
                                  cur, why is None and avail, acc,
                                  extra_styles=FOLDER_STYLE_BUTTON_STYLES)
        if why:
            self.folder_style_msg.setText(why)
            self.folder_style_msg.show()
        elif not avail:
            self.folder_style_msg.setText("File Explorer is not installed.")
            self.folder_style_msg.show()
        else:
            self.folder_style_msg.setText("")
            self.folder_style_msg.hide()

    def _set_folder_style(self, style):
        if style not in dict(FOLDER_STYLES):
            return
        why = _folder_style_gate()
        if why:
            self._refresh_folder_style()
            self.folder_style_msg.setText(why)
            self.folder_style_msg.show()
            return
        argv = _explorer_args("--set", "folder_icons=" + style)
        if not argv:
            self._refresh_folder_style()
            self.folder_style_msg.setText("File Explorer is not installed.")
            self.folder_style_msg.show()
            return
        rc, out, err = colours._run_tool(argv, timeout=10)
        if rc != 0:
            self._refresh_folder_style()
            self.folder_style_msg.setText((err or out).strip() or "File Explorer refused the change")
            self.folder_style_msg.show()
            return
        settings_err = ""
        icon_style = FOLDER_STYLE_SETTINGS_ICON.get(style)
        if icon_style and not colours.automation_locked(_settings_cfg_path(), FOLDER_STYLE_LOCKED):
            s_argv = _settings_args("--set", "icon_style=" + icon_style)
            if s_argv:
                s_rc, s_out, s_err = colours._run_tool(s_argv, timeout=10)
                if s_rc != 0:
                    settings_err = (s_err or s_out).strip() or "Settings refused the icon style change"
        if hasattr(self.view, "host") and hasattr(self.view.host, "follow_explorer_cfg"):
            self.view.host.follow_explorer_cfg()
        if hasattr(self.view, "apply_settings"):
            self.view.apply_settings()
        self._refresh_folder_style()
        if settings_err and not self.folder_style_msg.isVisible():
            self.folder_style_msg.setText(settings_err)
            self.folder_style_msg.show()

    def fill_thumbs(self, avail, mode, current_img, sel_pics):
        while self.thumb_grid.count():
            w = self.thumb_grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.thumbs = []
        is_ss = mode == "slideshow"
        sel_real = {os.path.realpath(p) for p in sel_pics}
        cur_real = os.path.realpath(current_img) if current_img and os.path.exists(current_img) else None
        for idx, path in enumerate(avail):
            rp = os.path.realpath(path) if os.path.exists(path) else path
            checked = rp in sel_real
            chosen = (not is_ss) and (cur_real == rp)
            t = Thumb(path, checkable=is_ss, checked=checked, chosen=chosen)
            t.clicked.connect(self._thumb_clicked)
            self.thumb_grid.addWidget(t, idx // THUMB_COLS, idx % THUMB_COLS)
            self.thumbs.append(t)

    # ---- changes
    def change(self, changes):
        self.view.change(changes)

    def _thumb_clicked(self, path):
        if SS.mode_of(self.view.cfg["wallpaper"]) == "slideshow":
            self._toggle_slide_picture(path)
        else:
            self.set_picture(path)

    def _toggle_slide_picture(self, path):
        wp = self.view.cfg["wallpaper"]
        cur = SS.selected_pictures(wp)
        rp = os.path.realpath(path)
        kept = [p for p in cur if os.path.realpath(p) != rp]
        if len(kept) == len(cur):
            kept.append(path)
        elif not kept:
            return                               # keep at least one picture in rotation
        self.change({"wallpaper": {"mode": "slideshow",
                                   "slideshow": {"source": "pictures", "folder": "", "pictures": kept}}})

    def _select_all_builtin(self):
        built = WP.bundled_wallpapers()
        if not built:
            return
        cur = SS.selected_pictures(self.view.cfg["wallpaper"])
        merged = list(built) + [p for p in cur if os.path.realpath(p) not in {os.path.realpath(b) for b in built}]
        self.change({"wallpaper": {"mode": "slideshow",
                                   "slideshow": {"source": "pictures", "folder": "", "pictures": merged}}})

    def kind_changed(self, i):
        mode = self.kind.itemData(i)
        if mode == "color":
            self.change({"wallpaper": {"image": "", "mode": "color"}})
        elif mode == "picture":
            wp = self.view.cfg["wallpaper"]
            cand = ([self.view.slides.current] if getattr(self.view.slides, "current", "") else []) + \
                   ([wp.get("image")] if wp.get("image") else []) + \
                   [p for p in (self.view.cfg.get("wallpaper_history") or []) if os.path.isfile(p)] + \
                   WP.bundled_wallpapers()
            pick = next((p for p in cand if p and os.path.isfile(p)), "")
            if pick:
                self.set_picture(pick)
            else:
                self.load()
                self.browse()
        else:                                    # slideshow
            wp = self.view.cfg["wallpaper"]
            ss = SS.settings_of(wp)
            if ss.get("folder") and not ss.get("pictures") and self._slideshow_source(wp) == "folder":
                self.change({"wallpaper": {"mode": "slideshow", "slideshow": {"source": "folder"}}})
                return
            pics = SS.selected_pictures(wp)
            if not pics:
                pics = WP.bundled_wallpapers() or [p for p in (self.view.cfg.get("wallpaper_history") or [])
                                                   if os.path.isfile(p)]
                if not pics and wp.get("image") and os.path.isfile(wp.get("image")):
                    pics = [wp.get("image")]
            if pics:
                self.change({"wallpaper": {"mode": "slideshow",
                                           "slideshow": {"source": "pictures", "folder": "", "pictures": pics}}})
            else:
                self.load()
                self.browse_folder()

    def _source_toggled(self, pics_checked):
        wp = self.view.cfg["wallpaper"]
        ss = SS.settings_of(wp)
        if pics_checked:
            pics = SS.selected_pictures(wp) or WP.bundled_wallpapers() or \
                   [p for p in (self.view.cfg.get("wallpaper_history") or []) if os.path.isfile(p)]
            self.change({"wallpaper": {"mode": "slideshow",
                                       "slideshow": {"source": "pictures", "folder": "", "pictures": pics}}})
        else:
            folder = ss["folder"]
            if not folder or not os.path.isdir(folder):
                self.browse_folder()
            else:
                self.change({"wallpaper": {"mode": "slideshow", "slideshow": {"source": "folder", "folder": folder}}})

    def _slideshow_changed(self, *_a):
        iv = int(self.ss_interval.currentData() or 30)
        sh = bool(self.ss_shuffle.isChecked())
        self.change({"wallpaper": {"mode": "slideshow", "slideshow": {"interval_min": iv, "shuffle": sh}}})

    def _next_picture(self):
        self.view.next_background()

    def _open_footer_link(self, key):
        entry = next((item for item in FOOTER_LINKS if item[0] == key), None)
        if entry is None:
            return
        ok, err = colours.open_app(*entry[2])
        if not ok:
            self.colours.say(err)

    def set_picture(self, path):
        hist = [path] + [p for p in (self.view.cfg.get("wallpaper_history") or []) if p != path]
        self.change({"wallpaper": {"image": path, "mode": "picture"}, "wallpaper_history": hist[:5]})

    def browse(self):
        cur = self.view.cfg["wallpaper"].get("image") or ""
        start = os.path.dirname(cur) if cur else os.path.join(core.HOME, "Pictures")
        if SS.mode_of(self.view.cfg["wallpaper"]) == "slideshow":
            from nfua_common.qt import filedialog
            paths = filedialog.open(self, "Add pictures to slideshow", folder=start, filters=PICTURES,
                                    multiple=True) or []
            if paths:
                wp = self.view.cfg["wallpaper"]
                cur_pics = SS.selected_pictures(wp)
                seen = {os.path.realpath(p) for p in cur_pics}
                added = cur_pics + [p for p in paths if os.path.isfile(p) and os.path.realpath(p) not in seen]
                hist = list(paths[:5]) + [p for p in (self.view.cfg.get("wallpaper_history") or [])
                                          if p not in paths[:5]]
                self.change({"wallpaper": {"mode": "slideshow",
                                           "slideshow": {"source": "pictures", "folder": "", "pictures": added}},
                             "wallpaper_history": hist[:5]})
            return
        path = core.pick_file(self, "Choose a picture", start, PICTURES)
        if path:
            self.set_picture(path)

    def browse_folder(self):
        cur = SS.settings_of(self.view.cfg["wallpaper"]).get("folder") or os.path.join(core.HOME, "Pictures")
        folder = core.pick_folder(self, "Choose slideshow folder", cur)
        if folder:
            self.change({"wallpaper": {"mode": "slideshow",
                                       "slideshow": {"source": "folder", "folder": folder}}})
        else:
            self.load()

    def set_color(self, color):
        self.change({"wallpaper": {"color": color}})

    def custom_color(self):
        c = QColorDialog.getColor(QColor(self.view.cfg["wallpaper"].get("color") or "#000000"), self,
                                  "Pick a background color")
        if c.isValid():
            self.set_color(c.name())

    def _finish(self):
        """The window goes away (Close, the title bar's x, or Esc): stop following the theme and
        the desktop, and let show() make a new one.  Esc goes through reject() -> done(), which
        hides and deletes the window without a close event: with this only in closeEvent the
        dead window stayed in _open and Personalize never opened again."""
        if getattr(self, "_finished", False):
            return
        self._finished = True
        try:
            self.colours.stop()
        except RuntimeError:
            pass
        try:
            self.view.statusChanged.disconnect(self.load)
        except (TypeError, RuntimeError):
            pass
        if self in _open:
            _open.remove(self)

    def done(self, r):
        self._finish()
        super().done(r)

    def closeEvent(self, e):
        self._finish()
        super().closeEvent(e)


def show(view):
    _open[:] = [d for d in _open if not sip.isdeleted(d)]
    if _open:
        _open[0].show()
        _open[0].raise_()
        _open[0].activateWindow()
        return _open[0]
    d = Personalize(view)
    _open.append(d)
    d.show()
    d.raise_()
    d.activateWindow()
    return d
