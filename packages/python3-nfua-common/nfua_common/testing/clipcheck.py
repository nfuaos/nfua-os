"""M-68: Multi-scale Qt widget clipping checks under the distro font (Liberation Sans).

    from nfua_common.testing import clipcheck
    clipcheck.check_no_clipping(t, make_dialog, scales=(1.0, 1.5), label="Pointers")
"""
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStyle,
    QStyleOptionFrame,
    QToolButton,
    QWidget,
)

CHECK_TYPES = (QPushButton, QToolButton, QCheckBox, QRadioButton, QComboBox, QLineEdit, QLabel)


def _is_internal(w):
    p = w.parent()
    while p is not None:
        if isinstance(p, QAbstractSpinBox):
            return True
        if isinstance(w, QLineEdit) and isinstance(p, QComboBox):
            return True
        p = p.parent()
    return False


def _in_scroll_area(w):
    p = w.parent()
    while p is not None:
        if isinstance(p, QScrollArea):
            return True
        p = p.parent()
    return False


def _describe(w):
    kind = type(w).__name__
    name = w.objectName() or ""
    text = ""
    if hasattr(w, "text"):
        try:
            text = w.text()
        except Exception:
            text = ""
    elif isinstance(w, QComboBox):
        text = w.currentText()
    if isinstance(w, QLineEdit) and not text:
        text = w.placeholderText()
    tag = "%s(%s)" % (kind, name) if name else kind
    return "%s %r" % (tag, text[:40]) if text else tag


def _lineedit_text_width(w):
    opt = QStyleOptionFrame()
    w.initStyleOption(opt)
    inner = w.style().subElementRect(QStyle.SubElement.SE_LineEditContents, opt, w)
    m = w.textMargins()
    return max(0, inner.width() - m.left() - m.right())


def find_clipped(root, *, tolerance_px=0, include_labels=True):
    """Return list of human-readable descriptions for visible clipped child widgets under ROOT."""
    problems = []
    widgets = [root] + list(root.findChildren(QWidget))
    for w in widgets:
        if not isinstance(w, CHECK_TYPES):
            continue
        if not w.isVisible() or w.property("nfua_clip_exempt"):
            continue
        if _is_internal(w):
            continue
        if isinstance(w, QLabel):
            if not include_labels or w.wordWrap() or not w.text().strip():
                continue
            if _in_scroll_area(w):
                continue
            hint_w = w.sizeHint().width()
            if w.width() + tolerance_px < hint_w:
                problems.append("%s width=%d < hint=%d" % (_describe(w), w.width(), hint_w))
            continue
        if isinstance(w, QLineEdit):
            need = w.minimumSizeHint().width()
            ph = w.placeholderText()
            if ph and not w.text():
                fm = w.fontMetrics()
                avail = _lineedit_text_width(w)
                ph_w = fm.horizontalAdvance(ph)
                if avail > 0 and avail + tolerance_px < ph_w:
                    problems.append("%s textWidth=%d < placeholder=%d" % (_describe(w), avail, ph_w))
                    continue
            if w.width() + tolerance_px < need:
                problems.append("%s width=%d < minHint=%d" % (_describe(w), w.width(), need))
            continue
        hint_w = w.sizeHint().width()
        if hint_w > 0 and w.width() + tolerance_px < hint_w:
            problems.append("%s width=%d < sizeHint=%d" % (_describe(w), w.width(), hint_w))
    return problems


def check_widget(t, widget, *, tolerance_px=0, include_labels=True, label="widget"):
    """Assert that an already-shown WIDGET is visible and has no clipped controls."""
    widget.ensurePolished()
    QApplication.processEvents()
    t.ok(widget.isVisible(), "%s: widget must be visible for clipcheck" % label)
    bad = find_clipped(widget, tolerance_px=tolerance_px, include_labels=include_labels)
    t.eq(bad, [], "%s: no clipped controls" % label, bad)
    return bad


def check_no_clipping(t, factory, *, scales=(1.0, 1.5), font_family="Liberation Sans",
                      tolerance_px=0, include_labels=True, label="dialog"):
    """Call FACTORY(scale) under FONT_FAMILY across SCALES and assert zero clipped controls."""
    app = QApplication.instance()
    if app is None:
        raise RuntimeError("check_no_clipping requires an active QApplication")
    orig_font = app.font()
    try:
        for s in scales:
            if font_family:
                f = QFont(orig_font)
                f.setFamily(font_family)
                app.setFont(f)
            win = factory(s)
            try:
                win.ensurePolished()
                win.show()
                QApplication.processEvents()
                bad = find_clipped(win, tolerance_px=tolerance_px, include_labels=include_labels)
                t.eq(bad, [], "%s (@%.2gx %s): no clipped controls" % (label, s, font_family), bad)
            finally:
                win.hide()
                win.deleteLater()
                QApplication.processEvents()
    finally:
        app.setFont(orig_font)
        QApplication.processEvents()
