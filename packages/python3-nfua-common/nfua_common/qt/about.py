"""Standard About & Keyboard Shortcuts dialog for NFUA OS PyQt6 apps (0.2.52).

    from nfua_common.qt import about
    about.show_about(
        self,
        title="App Name",
        version="1.0",
        summary="Short one- or two-line description of what the app does.",
        features=("Feature one", "Feature two"),
        shortcuts=(("Ctrl+O", "Open file"), ("Ctrl+Q", "Quit")),
        icon=self.windowIcon(),
        extra="Additional runtime note",
    )

Theme-aware (`nfua_common.theme` dark/light mode + accent), crisp fonts (`nfua_common.fonts` /
`nfua_common.qt.crisp`), and safe to import in headless contexts before a QApplication exists.
"""

import html
import os

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPalette, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from nfua_common import fonts, theme
from nfua_common.qt import crisp, dialogs

SCROLL_THRESHOLD = 10


def _norm_text(value):
    if value is None:
        return ""
    return str(value).strip()


def _norm_features(features):
    out = []
    for item in features or ():
        s = _norm_text(item)
        if s:
            out.append(s)
    return tuple(out)


def _norm_shortcuts(shortcuts):
    out = []
    for item in shortcuts or ():
        if not isinstance(item, (tuple, list)) or len(item) < 2:
            continue
        keys = _norm_text(item[0])
        desc = _norm_text(item[1])
        if keys or desc:
            out.append((keys, desc))
    return tuple(out)


def _font_family(role, fallback):
    try:
        return fonts.family(role) or fallback
    except Exception:
        return fallback


def _resolve_pixmap(icon, size, dpr):
    if isinstance(icon, QIcon):
        if icon.isNull():
            return QPixmap()
        return icon.pixmap(QSize(size, size), float(dpr))
    if isinstance(icon, QPixmap):
        if icon.isNull():
            return QPixmap()
        dev = max(1, int(round(size * float(dpr))))
        if icon.width() != dev or icon.height() != dev:
            pm = icon.scaled(
                dev,
                dev,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            pm = QPixmap(icon)
        pm.setDevicePixelRatio(float(dpr))
        return pm
    return QPixmap()


def build_about_html(
    title,
    summary="",
    shortcuts=(),
    features=(),
    version="",
    extra="",
    dark=None,
    which="apps",
):
    """Build theme-aware rich HTML describing an app, its features, and keyboard shortcuts."""
    is_dark = (not theme.is_light(which)) if dark is None else bool(dark)
    c = theme.table_for("dark" if is_dark else "light")
    ui_fam = html.escape(_font_family("ui", theme.FONT_FALLBACK))
    mono_fam = html.escape(_font_family("mono", "monospace"))

    title_s = _norm_text(title)
    summary_s = _norm_text(summary)
    version_s = _norm_text(version)
    extra_s = _norm_text(extra)
    feats = _norm_features(features)
    scuts = _norm_shortcuts(shortcuts)

    parts = [
        "<!DOCTYPE html><html><body style=\"font-family:'%s'; color:%s; background:%s; margin:0;\">"
        % (ui_fam, c["text"], c["dialog"])
    ]

    if title_s or version_s:
        parts.append("<div>")
        if title_s:
            parts.append("<span style=\"font-size:14pt; font-weight:bold;\">%s</span>" % html.escape(title_s))
        if version_s:
            parts.append(
                " <span style=\"font-size:8.5pt; color:%s; background:%s; border:1px solid %s; "
                "border-radius:4px; padding:1px 6px;\">%s</span>"
                % (c["text_dim"], c["bar"], c["line"], html.escape(version_s))
            )
        parts.append("</div>")

    if summary_s:
        parts.append(
            "<p style=\"margin:8px 0 0 0; color:%s;\">%s</p>"
            % (c["text"], html.escape(summary_s).replace("\n", "<br>"))
        )

    if feats:
        items = "".join("<li style=\"margin:3px 0;\">%s</li>" % html.escape(f) for f in feats)
        parts.append("<ul style=\"margin:10px 0 0 18px; padding:0;\">%s</ul>" % items)

    if scuts:
        parts.append("<hr style=\"border:none; border-top:1px solid %s; margin:12px 0;\">" % c["line"])
        parts.append("<div style=\"font-weight:bold; margin-bottom:6px;\">Keyboard Shortcuts</div>")
        parts.append("<table cellspacing=\"0\" cellpadding=\"4\" style=\"border-collapse:collapse;\">")
        for keys, desc in scuts:
            keycap = (
                "<span style=\"font-family:'%s'; font-weight:600; font-size:8.5pt; "
                "background:%s; color:%s; border:1px solid %s; border-radius:3px; padding:1px 6px;\">%s</span>"
                % (mono_fam, c["bar"], c["text"], c["border"], html.escape(keys))
            )
            parts.append(
                "<tr><td style=\"padding:3px 12px 3px 0; white-space:nowrap;\">%s</td>"
                "<td style=\"padding:3px 0; color:%s;\">%s</td></tr>"
                % (keycap, c["text"], html.escape(desc))
            )
        parts.append("</table>")

    if extra_s:
        parts.append(
            "<p style=\"margin:12px 0 0 0; font-size:8.5pt; color:%s;\">%s</p>"
            % (c["text_dim"], html.escape(extra_s).replace("\n", "<br>"))
        )

    parts.append("</body></html>")
    return "".join(parts)


class AboutDialog(QDialog):
    """Consistent, theme-aware About & Keyboard Shortcuts dialog for NFUA OS apps."""

    def __init__(
        self,
        parent=None,
        title="",
        summary="",
        shortcuts=(),
        features=(),
        version="",
        icon=None,
        extra="",
        dark=None,
        which="apps",
        scale=None,
    ):
        super().__init__(parent)
        self.setObjectName("nfuaAboutDialog")
        self.setModal(True)

        self.title_text = _norm_text(title)
        self.summary_text = _norm_text(summary)
        self.version_text = _norm_text(version)
        self.extra_text = _norm_text(extra)
        self.features_list = _norm_features(features)
        self.shortcuts_list = _norm_shortcuts(shortcuts)
        self.which = which
        self._explicit_dark = dark
        self.dark = (not theme.is_light(which)) if dark is None else bool(dark)
        self.scale = (
            dialogs._detect_scale(QApplication.instance())
            if scale is None
            else max(1.0, float(scale or 1.0))
        )
        self._theme_off = None

        win_title = self.title_text or "About"
        if self.title_text and not self.title_text.lower().startswith("about "):
            win_title = "About " + self.title_text
        self.setWindowTitle(win_title)

        if isinstance(icon, QIcon) and not icon.isNull():
            self.setWindowIcon(icon)
        elif isinstance(icon, QPixmap) and not icon.isNull():
            self.setWindowIcon(QIcon(icon))

        self.setMinimumWidth(self._px(480))
        self.setMaximumWidth(self._px(620))
        self.setMaximumHeight(self._px(700))

        self.icon_label = None
        self.title_label = None
        self.version_label = None
        self.summary_label = None
        self.features_widget = None
        self.divider = None
        self.shortcuts_heading = None
        self.shortcuts_container = None
        self.shortcuts_grid = None
        self.shortcuts_scroll = None
        self.keycap_labels = []
        self.shortcut_desc_labels = []
        self.extra_label = None
        self.ok_button = None

        self._build_ui(icon)
        self.restyle()

        if self._explicit_dark is None and QApplication.instance() is not None:
            try:
                self._theme_off = theme.on_change(self._on_theme_change)
            except Exception:
                self._theme_off = None

    def _px(self, v):
        return max(1, int(round(v * self.scale)))

    def _make_font(self, pt, bold=False, weight=None, role="ui"):
        fallback = "monospace" if role == "mono" else theme.FONT_FALLBACK
        fam = _font_family(role, fallback)
        if os.environ.get("QT_ENABLE_HIGHDPI_SCALING") == "0":
            px_sz = pt * 96.0 / 72.0 * self.scale
            f = crisp.px_font(px_sz, bold=bold, family=fam)
        else:
            f = crisp.ui_font(pt * self.scale, bold=bold, family=fam)
        if weight is not None:
            f.setWeight(weight)
        return f

    def _build_ui(self, icon):
        root = QVBoxLayout(self)
        root.setContentsMargins(self._px(24), self._px(22), self._px(24), self._px(20))
        root.setSpacing(self._px(13))

        # Header: optional 48x48 icon + title/version/summary
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(self._px(16))

        dpr = 1.0 if os.environ.get("QT_ENABLE_HIGHDPI_SCALING") == "0" else crisp.screen_dpr()
        icon_sz = self._px(48)
        pm = _resolve_pixmap(icon, icon_sz, dpr)
        if not pm.isNull():
            self.icon_label = QLabel(self)
            self.icon_label.setObjectName("nfuaAboutIcon")
            self.icon_label.setFixedSize(icon_sz, icon_sz)
            self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.icon_label.setPixmap(pm)
            header.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        head_text = QVBoxLayout()
        head_text.setContentsMargins(0, 0, 0, 0)
        head_text.setSpacing(self._px(6))

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(self._px(8))

        self.title_label = QLabel(self.title_text or "About", self)
        self.title_label.setObjectName("nfuaAboutTitle")
        self.title_label.setFont(self._make_font(13.5, bold=True))
        title_row.addWidget(self.title_label, 0, Qt.AlignmentFlag.AlignVCenter)

        if self.version_text:
            self.version_label = QLabel(self.version_text, self)
            self.version_label.setObjectName("nfuaAboutVersion")
            self.version_label.setFont(self._make_font(8.5, weight=QFont.Weight.DemiBold))
            self.version_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            title_row.addWidget(self.version_label, 0, Qt.AlignmentFlag.AlignVCenter)

        title_row.addStretch(1)
        head_text.addLayout(title_row)

        if self.summary_text:
            self.summary_label = QLabel(self.summary_text, self)
            self.summary_label.setObjectName("nfuaAboutSummary")
            self.summary_label.setWordWrap(True)
            self.summary_label.setFont(self._make_font(9.5))
            head_text.addWidget(self.summary_label)

        header.addLayout(head_text, 1)
        root.addLayout(header)

        # Optional concise features bullet list
        if self.features_list:
            self.features_widget = QWidget(self)
            self.features_widget.setObjectName("nfuaAboutFeatures")
            feat_lay = QVBoxLayout(self.features_widget)
            feat_lay.setContentsMargins(self._px(2), 0, 0, 0)
            feat_lay.setSpacing(self._px(5))
            feat_font = self._make_font(9.0)
            bullet_font = self._make_font(9.0, bold=True)
            for feat in self.features_list:
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(self._px(8))
                dot = QLabel("\u2022", self.features_widget)
                dot.setObjectName("nfuaAboutBullet")
                dot.setFont(bullet_font)
                dot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                lbl = QLabel(feat, self.features_widget)
                lbl.setObjectName("nfuaAboutFeature")
                lbl.setWordWrap(True)
                lbl.setFont(feat_font)
                row.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
                row.addWidget(lbl, 1)
                feat_lay.addLayout(row)
            root.addWidget(self.features_widget)

        # Subtle 1 px horizontal divider
        self.divider = QFrame(self)
        self.divider.setObjectName("nfuaAboutDivider")
        self.divider.setFrameShape(QFrame.Shape.HLine)
        self.divider.setFrameShadow(QFrame.Shadow.Plain)
        self.divider.setFixedHeight(max(1, self._px(1)))
        root.addWidget(self.divider)

        # Optional 2-column Keyboard Shortcuts section
        if self.shortcuts_list:
            self.shortcuts_heading = QLabel("Keyboard Shortcuts", self)
            self.shortcuts_heading.setObjectName("nfuaAboutSectionHeading")
            self.shortcuts_heading.setFont(self._make_font(9.5, bold=True))
            root.addWidget(self.shortcuts_heading)

            self.shortcuts_container = QWidget(self)
            self.shortcuts_container.setObjectName("nfuaAboutShortcutsContainer")
            grid = QGridLayout(self.shortcuts_container)
            grid.setContentsMargins(0, self._px(2), self._px(4), self._px(2))
            grid.setHorizontalSpacing(self._px(14))
            grid.setVerticalSpacing(self._px(7))
            grid.setColumnStretch(0, 0)
            grid.setColumnStretch(1, 1)
            self.shortcuts_grid = grid

            key_font = self._make_font(8.5, weight=QFont.Weight.DemiBold, role="mono")
            desc_font = self._make_font(9.0)

            for r, (keys, desc) in enumerate(self.shortcuts_list):
                cap = QLabel(keys, self.shortcuts_container)
                cap.setObjectName("nfuaAboutKeycap")
                cap.setFont(key_font)
                cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cap.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                self.keycap_labels.append(cap)

                dlbl = QLabel(desc, self.shortcuts_container)
                dlbl.setObjectName("nfuaAboutShortcutDesc")
                dlbl.setFont(desc_font)
                dlbl.setWordWrap(True)
                self.shortcut_desc_labels.append(dlbl)

                grid.addWidget(cap, r, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(dlbl, r, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

            if len(self.shortcuts_list) > SCROLL_THRESHOLD:
                scroll = QScrollArea(self)
                scroll.setObjectName("nfuaAboutScroll")
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.Shape.NoFrame)
                scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                scroll.viewport().setObjectName("nfuaAboutScrollViewport")
                scroll.viewport().setAutoFillBackground(False)
                scroll.setWidget(self.shortcuts_container)
                scroll.setFixedHeight(self._px(270))
                self.shortcuts_scroll = scroll
                root.addWidget(scroll)
            else:
                root.addWidget(self.shortcuts_container)

        # Optional footer note
        if self.extra_text:
            self.extra_label = QLabel(self.extra_text, self)
            self.extra_label.setObjectName("nfuaAboutExtra")
            self.extra_label.setWordWrap(True)
            self.extra_label.setFont(self._make_font(8.5))
            root.addWidget(self.extra_label)

        # Right-aligned OK button
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, self._px(4), 0, 0)
        btn_row.addStretch(1)
        self.ok_button = QPushButton("OK", self)
        self.ok_button.setObjectName("nfuaAboutOk")
        self.ok_button.setFont(self._make_font(9.0))
        self.ok_button.setDefault(True)
        self.ok_button.setAutoDefault(True)
        self.ok_button.clicked.connect(self.accept)
        btn_row.addWidget(self.ok_button)
        root.addLayout(btn_row)

    def _on_theme_change(self):
        if self._explicit_dark is not None:
            return
        try:
            self.restyle()
        except RuntimeError:
            self._unwatch()

    def _unwatch(self):
        off, self._theme_off = self._theme_off, None
        if off is not None:
            try:
                off()
            except Exception:
                pass

    def done(self, result):
        self._unwatch()
        super().done(result)

    def closeEvent(self, event):
        self._unwatch()
        super().closeEvent(event)

    def restyle(self, dark=None):
        if dark is None:
            self.dark = (not theme.is_light(self.which)) if self._explicit_dark is None else bool(self._explicit_dark)
        else:
            self.dark = bool(dark)
        mode_name = "dark" if self.dark else "light"
        c = dict(theme.table_for(mode_name))

        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, QColor(c["dialog"]))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
        pal.setColor(QPalette.ColorRole.Base, QColor(c["bar"]))
        pal.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
        pal.setColor(QPalette.ColorRole.Button, QColor(c["button"]))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
        self.setPalette(pal)

        b = max(1, self._px(1))
        fb = max(1, self._px(2))
        ver_bg = "#2d2d2d" if self.dark else c["bar"]
        ver_border = c["line"] if self.dark else c["border"]
        key_bg = c["bar"]
        key_border = c["border"]
        focus_border = "#ffffff" if self.dark else "#000000"

        d = dict(
            c,
            b=b,
            fb=fb,
            rad=self._px(3),
            kr=self._px(4),
            kpy=self._px(2),
            kpx=self._px(8),
            vpy=self._px(2),
            vpx=self._px(8),
            vr=self._px(9),
            bpy=self._px(5),
            bpx=self._px(20),
            bmw=self._px(76),
            bmh=self._px(24),
            ver_bg=ver_bg,
            ver_border=ver_border,
            key_bg=key_bg,
            key_border=key_border,
            focus_border=focus_border,
        )

        m = theme.scaled(self.scale) if self.scale != 1.0 else theme.METRICS
        qss = (
            "QDialog#nfuaAboutDialog { background:%(dialog)s; color:%(text)s; }\n"
            "QLabel#nfuaAboutTitle, QLabel#nfuaAboutSummary, QLabel#nfuaAboutFeature, "
            "QLabel#nfuaAboutSectionHeading, QLabel#nfuaAboutShortcutDesc "
            "{ color:%(text)s; background:transparent; }\n"
            "QLabel#nfuaAboutBullet { color:%(accent)s; background:transparent; }\n"
            "QLabel#nfuaAboutVersion { color:%(text_dim)s; background:%(ver_bg)s; "
            "border:%(b)dpx solid %(ver_border)s; border-radius:%(vr)dpx; padding:%(vpy)dpx %(vpx)dpx; }\n"
            "QFrame#nfuaAboutDivider { background:%(line)s; border:none; }\n"
            "QScrollArea#nfuaAboutScroll, QWidget#nfuaAboutScrollViewport, QWidget#nfuaAboutShortcutsContainer "
            "{ background:transparent; border:none; }\n"
            "QLabel#nfuaAboutKeycap { background:%(key_bg)s; color:%(text)s; "
            "border:%(b)dpx solid %(key_border)s; border-radius:%(kr)dpx; padding:%(kpy)dpx %(kpx)dpx; }\n"
            "QLabel#nfuaAboutExtra { color:%(text_dim)s; background:transparent; }\n"
            "QPushButton#nfuaAboutOk { background:%(accent_text_bg)s; color:%(accent_text)s; "
            "border:%(b)dpx solid %(accent)s; border-radius:%(rad)dpx; padding:%(bpy)dpx %(bpx)dpx; "
            "min-width:%(bmw)dpx; min-height:%(bmh)dpx; }\n"
            "QPushButton#nfuaAboutOk:hover { background:%(accent_hover)s; border-color:%(accent_hover)s; }\n"
            "QPushButton#nfuaAboutOk:pressed { background:%(accent_pressed)s; }\n"
            "QPushButton#nfuaAboutOk:focus { border:%(fb)dpx solid %(focus_border)s; }\n"
        ) % d
        qss += theme.scrollbar_qss(c, m)
        self.setStyleSheet(qss)


def show_about(
    parent,
    title,
    summary="",
    shortcuts=(),
    features=(),
    version="",
    icon=None,
    extra="",
    dark=None,
    which="apps",
    scale=None,
):
    """Create and execute the standard About & Keyboard Shortcuts dialog modally."""
    dlg = AboutDialog(
        parent=parent,
        title=title,
        summary=summary,
        shortcuts=shortcuts,
        features=features,
        version=version,
        icon=icon,
        extra=extra,
        dark=dark,
        which=which,
        scale=scale,
    )
    return dlg.exec()
