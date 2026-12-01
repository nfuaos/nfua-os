"""A tray icon that survives a restart of the tray host (PyQt6, QSystemTrayIcon).

    from nfua_common.qt.tray import TrayIcon
    tray = TrayIcon(icon=lambda: make_icon(), tooltip="Clipboard", menu=menu,
                    on_click=toggle, on_middle_click=None, parent=app)
    tray.refresh()                # after the icon or tooltip changed
    tray.set_visible(False)       # the "show tray icon" setting

The taskbar's tray (org.kde.StatusNotifierWatcher, a wire name) may start after the app at
login and is restarted with the taskbar; Qt does not register an existing icon again. So the
icon is rebuilt 300 ms after the watcher name appears on the bus.

What the host (nfua-taskbar/tray.py) does with it: left click = Activate (`on_click`), middle
click = SecondaryActivate (`on_middle_click`), right click = the menu.

Model: nfua-clipboard/clipboard.py `make_tray` and nfua-actioncenter/actioncenter.py
`_build_tray` (identical logic); the Event Viewer watcher lacks the rebuild.
"""

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QSystemTrayIcon

WATCHER = "org.kde.StatusNotifierWatcher"


class TrayIcon(QObject):
    def __init__(self, icon, tooltip="", menu=None, on_click=None, on_middle_click=None,
                 parent=None, visible=True, rebuild_delay_ms=300):
        super().__init__(parent)
        self._icon, self._tooltip = icon, tooltip
        self.menu, self.on_click, self.on_middle_click = menu, on_click, on_middle_click
        self.visible = visible
        self.tray = None
        self.builds = 0
        self._delay = rebuild_delay_ms
        self._watch = None
        self._watch_bus()
        self.build()

    def _watch_bus(self):
        try:
            from PyQt6.QtDBus import QDBusConnection, QDBusServiceWatcher
        except ImportError:
            return
        bus = QDBusConnection.sessionBus()
        if bus.isConnected():
            self._watch = QDBusServiceWatcher(WATCHER, bus,
                                              QDBusServiceWatcher.WatchModeFlag.WatchForRegistration, self)
            self._watch.serviceRegistered.connect(lambda *_a: QTimer.singleShot(self._delay, self.build))

    def _value(self, v):
        return v() if callable(v) else v

    def build(self):
        """(Re)create the icon. Safe to call any time; does nothing visible when the setting
        is off or no tray exists yet (the watcher signal builds it later)."""
        if self.tray is not None:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
        if not self.visible or not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        self.tray = QSystemTrayIcon(self)
        if self.menu is not None:
            self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self.refresh()
        self.tray.show()
        self.builds += 1
        return True

    def refresh(self):
        if self.tray is None:
            return
        self.tray.setIcon(self._value(self._icon))
        self.tray.setToolTip(self._value(self._tooltip) or "")

    def set_icon(self, icon):
        self._icon = icon
        self.refresh()

    def set_tooltip(self, text):
        self._tooltip = text
        self.refresh()

    def set_visible(self, on):
        self.visible = bool(on)
        self.build()

    def hide(self):
        """For quitting: remove the icon without changing the setting."""
        if self.tray is not None:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None

    def _activated(self, reason):
        R = QSystemTrayIcon.ActivationReason
        if reason in (R.Trigger, R.DoubleClick) and self.on_click:
            self.on_click()
        elif reason == R.MiddleClick and self.on_middle_click:
            self.on_middle_click()
