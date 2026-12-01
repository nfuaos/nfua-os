"""Shared clipboard: text copied on the phone lands here, text copied here goes to the phone.
Content a password manager marks as secret never leaves this PC. Nothing echoes back."""
import time

from ..proto import names
from . import Plugin

LIMIT = 1024 * 1024               # characters, both ways


class Clipboard(Plugin):
    incoming = (names.T_CLIPBOARD, names.T_CLIPBOARD_CONNECT)
    outgoing = (names.T_CLIPBOARD, names.T_CLIPBOARD_CONNECT)
    tag = "clip"

    def __init__(self, service):
        super().__init__(service)
        self.last_text = None             # what the clipboard holds as far as we know
        self.last_ms = 0                  # when it changed (ms)
        self.from_phone = None            # the text a phone put there (not sent back)
        service.clipboard.on_change = self.changed

    # ---- this PC copied something ----
    def changed(self, text, secret=False):
        if not isinstance(text, str) or not text or len(text) > LIMIT:
            return
        if text == self.last_text:
            return
        self.last_text, self.last_ms = text, int(time.time() * 1000)
        if secret or text == self.from_phone or not self.s.settings.get("clipboard_to_phone"):
            return
        self.from_phone = None
        for dev in self.s.paired_reachable():
            if self.wants(dev, names.T_CLIPBOARD):
                self.engine.send(dev.id, names.T_CLIPBOARD, {"content": text})
        self.s.emit("clipboard", {"direction": "out", "length": len(text)})

    def connected(self, dev):
        if not self.s.settings.get("clipboard_to_phone") or not self.wants(dev, names.T_CLIPBOARD_CONNECT):
            return
        text, secret = self.s.clipboard.get_text()
        if text and not secret and len(text) <= LIMIT and text != self.from_phone:
            if text != self.last_text:
                self.last_text, self.last_ms = text, int(time.time() * 1000)
            self.engine.send(dev.id, names.T_CLIPBOARD_CONNECT, {"content": text, "timestamp": self.last_ms})

    # ---- the phone copied something ----
    def on_packet(self, dev, pkt, payload):
        if not self.s.settings.get("clipboard_from_phone"):
            return
        text = pkt.get_str("content")
        if not text or len(text) > LIMIT:
            return
        if pkt.type == names.T_CLIPBOARD_CONNECT:
            ts = pkt.get_int("timestamp", 0)
            if not ts or ts <= self.last_ms:
                return
        if text == self.last_text:
            return
        self.from_phone = text
        self.last_text, self.last_ms = text, int(time.time() * 1000)
        self.s.clipboard.set_text(text)
        self.s.emit("clipboard", {"direction": "in", "device": dev.id, "length": len(text)})
