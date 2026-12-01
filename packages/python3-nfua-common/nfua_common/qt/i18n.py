"""Qt side of nfua_common.i18n (0.2.9): the app's gettext catalog behind `tr()` / Qt's own
texts, and Qt's own translation (qtbase_<lang>.qm: the OK / Cancel / Yes buttons, the file
dialog, context menus of text fields).

    from nfua_common import i18n
    from nfua_common.qt import i18n as qi18n
    tr = i18n.domain("nfua-clock", base=APP_DIR)
    qi18n.install(app, tr)                   # before the first window is built

Right-to-left languages: `install(..., mirror=True)` also sets the layout direction (not on by
default: no app has been checked mirrored yet).
"""
from PyQt6.QtCore import QLibraryInfo, QLocale, QTranslator, Qt


class GettextTranslator(QTranslator):
    """A QTranslator that answers from a nfua_common.i18n Domain (context = Qt's context, then
    the plain entry); Qt keeps its own text when the catalog has none."""

    def __init__(self, domain, parent=None):
        super().__init__(parent)
        self.domain = domain

    def translate(self, context, source, disambiguation=None, n=-1):
        if not source:
            return None
        v = self.domain.lookup(disambiguation or context, source, n=n if n is not None else -1)
        return v

    def isEmpty(self):
        return not self.domain.file


def install(app, domain, qt_own=True, mirror=False):
    """Install the translators on APP (a QCoreApplication). Returns the list installed (keep
    it: a QTranslator that is collected stops working)."""
    from nfua_common import i18n
    out = []
    lang = domain.language if domain.file else i18n.language()
    if qt_own and lang != "en":
        q = QTranslator(app)
        path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if q.load(QLocale(lang), "qtbase", "_", path):
            app.installTranslator(q)
            out.append(q)
    g = GettextTranslator(domain, app)
    app.installTranslator(g)
    out.append(g)
    if mirror and i18n.direction() == "rtl":
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    app._nfua_translators = out
    return out
