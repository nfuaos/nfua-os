"""Settings' own option "Show technical details" (config.json `show_details`, off by default; brief part 3,
2026-11-20). Off: every row is tidy: no "Stored in · Applied by" line, no "Saved." after a change; where a setting
lives and how it applies is in the label's tooltip. On: the old lines show under every row again."""
import store

KEY = "show_details"
_listeners = []


def details():
    return bool(store.own_get(KEY, False))


def set_details(on):
    from model import SetError
    old = details()
    try:
        store.own_set(KEY, bool(on))
    except OSError as e:
        raise SetError("could not write Settings' config.json: %s" % e)
    if old != bool(on):
        store.log_change("show technical details", old, bool(on), "~/.config/nfua/settings/config.json " + KEY)
    for fn in list(_listeners):
        try:
            fn()
        except Exception:
            pass


def on_change(fn):
    _listeners.append(fn)


def tidy(item):
    """Is this row drawn tidy now (the item asks for it, or technical details are off)?"""
    return bool(getattr(item, "compact", False)) or not details()


def technical(widget):
    """A custom page's own "Stored: …" line: shown only with technical details on (marked for the tests)."""
    widget.setProperty("technical", True)
    widget.setVisible(details())
    return widget


class _StoredFilter:
    """Hides every QLabel named "stored" (the custom pages' "Stored: …" lines) when it is shown while
    technical details are off. Installed once on the application by the Settings window."""
    _obj = None

    @classmethod
    def install(cls, app):
        if cls._obj is not None or app is None:
            return
        from PyQt6.QtCore import QEvent, QObject
        from PyQt6.QtWidgets import QLabel

        class F(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.Type.Show and isinstance(obj, QLabel) and obj.objectName() == "stored":
                    obj.setProperty("technical", True)
                    if not details():
                        obj.hide()
                return False
        cls._obj = F(app)
        app.installEventFilter(cls._obj)
        import atexit

        def remove():                              # before Python tears its objects down (a filter called during
            try:                                   # Qt's own teardown crashed the interpreter at exit)
                app.removeEventFilter(cls._obj)
            except Exception:
                pass
            cls._obj = None
        atexit.register(remove)
        try:
            app.aboutToQuit.connect(remove)
        except Exception:
            pass


def install(app):
    _StoredFilter.install(app)
