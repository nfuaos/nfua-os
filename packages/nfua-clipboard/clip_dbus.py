"""The clipboard history's own D-Bus API (Xfce).

    service   net.local.Clipboard
    object    /Clipboard
    interface net.local.Clipboard

    SetText(s text)            own the clipboard with `text` and record it in the history;
                               returns when the clipboard is set (so a Ctrl+V right after
                               pastes it).  Use this from scripts.
    GetText() -> s             the clipboard's current text
    History() -> as            short previews, newest first (pinned items first, like the flyout)
    HistoryItem(i i) -> s      full text of history item i ("" when out of range)
    Show() / Hide() / Toggle() the flyout (Show opens it above the tray icon)
    ClearClipboard()           empty the clipboard itself (history kept, nothing restored)
    Clear()                    Clear all (pinned items stay; restorable from the flyout/tray)
    signal HistoryChanged()

Shell:
    gdbus call --session --dest net.local.Clipboard --object-path /Clipboard \\
        --method net.local.Clipboard.SetText "some text"
"""

from PyQt6.QtCore import QObject, pyqtClassInfo, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusAbstractAdaptor, QDBusConnection, QDBusMessage

SERVICE = "net.local.Clipboard"
PATH = "/Clipboard"


def _caller(msg):
    try:
        r = QDBusConnection.sessionBus().interface().servicePid(msg.service())
        pid = int(r.value()) if r.isValid() else 0
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()[:160]
        return f"pid {pid} ({cmd})"
    except Exception:
        return msg.service() or "unknown"


@pyqtClassInfo("D-Bus Interface", "net.local.Clipboard")
class ClipboardAdaptor(QDBusAbstractAdaptor):
    HistoryChanged = pyqtSignal()

    def __init__(self, parent, daemon):
        super().__init__(parent)
        self.d = daemon

    @pyqtSlot(str)
    def SetText(self, text):
        self.d.set_text(text)

    @pyqtSlot(result=str)
    def GetText(self):
        return self.d.cb.text()

    @pyqtSlot(result="QStringList")
    def History(self):
        return [self.d.history_text(i, short=True) for i in range(len(self.d.store.items()))]

    @pyqtSlot(int, result=str)
    def HistoryItem(self, i):
        return self.d.history_text(i)

    @pyqtSlot()
    def Show(self):
        self.d.show()

    @pyqtSlot()
    def Hide(self):
        self.d.popup.close()

    @pyqtSlot()
    def Toggle(self):
        if self.d.popup.isVisible():
            self.d.popup.close()
        else:
            self.d.show()

    @pyqtSlot(int, result=bool)
    def Pin(self, i):
        return self.d._outside("PIN", [str(i)]) == b"OK\n"

    @pyqtSlot(int, result=bool)
    def Unpin(self, i):
        return self.d._outside("UNPIN", [str(i)]) == b"OK\n"

    @pyqtSlot()
    def ClearClipboard(self):
        """Empty the clipboard itself (not the history); no automatic restore."""
        self.d.clear_clipboard()

    @pyqtSlot(QDBusMessage)
    def Clear(self, msg):
        self.d.clear(f"D-Bus Clear by {_caller(msg)}")


class ClipboardService:
    def __init__(self, daemon):
        self.obj = QObject()
        self.adaptor = ClipboardAdaptor(self.obj, daemon)
        self.bus = QDBusConnection.sessionBus()
        self.ok = (self.bus.isConnected()
                   and self.bus.registerObject(PATH, self.obj, QDBusConnection.RegisterOption.ExportAdaptors)
                   and self.bus.registerService(SERVICE))

    def updated(self):
        if self.ok:
            self.adaptor.HistoryChanged.emit()
