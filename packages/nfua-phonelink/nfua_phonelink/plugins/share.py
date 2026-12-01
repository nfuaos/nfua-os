"""Sharing files, links and text both ways.

From the phone: files go to the Downloads folder (a safe name, never over an existing file,
never opened by themselves: the card offers Open / Open folder); http(s) links open in the
browser (option) and every other kind of link only shows as text; text shows with a Copy button.
To the phone: files one after another, links, text.
"""
import os
import re
import shutil
import time
import urllib.parse

from .. import safety
from ..proto import names
from ..proto.engine import free_name
from ..texts import _
from . import Plugin, clean

TEXT_LIMIT = 1024 * 1024
URL_LIMIT = 8192
SPACE_MARGIN = 64 * 1024 * 1024
_BAD_NAME = re.compile(r"[\x00-\x1f\x7f/\\‪-‮⁦-⁩]")


def safe_name(name):
    """A file name from the phone, made harmless: no folders, no control or direction marks, not
    hidden, not empty, at most 200 bytes (the extension kept)."""
    name = name if isinstance(name, str) else ""
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = _BAD_NAME.sub("_", name).strip().lstrip(".").strip()
    if name in ("", ".", ".."):
        name = "file"
    stem, ext = os.path.splitext(name)
    if len(ext.encode()) > 20:
        stem, ext = name, ""
    while len((stem + ext).encode()) > 200:
        stem = stem[:-1]
    return (stem + ext) or "file"


def web_url(url):
    """The URL when it is a plain http(s) address, else None."""
    if not isinstance(url, str) or len(url) > URL_LIMIT or re.search(r"[\s\x00-\x1f\x7f]", url):
        return None
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if u.scheme.lower() not in ("http", "https") or not u.hostname:
        return None
    return url


class Share(Plugin):
    incoming = (names.T_SHARE, names.T_SHARE_UPDATE)
    outgoing = (names.T_SHARE, names.T_SHARE_UPDATE)
    tag = "share"

    def __init__(self, service):
        super().__init__(service)
        self.cards = {}                       # tag -> {"path": ..., "text": ..., "url": ...}
        self.queue = {}                       # dev_id -> [paths to send]
        self.sending = {}                     # dev_id -> Upload
        self.receiving = {}                   # tag -> Download
        self.n = 0

    def _tag(self):
        self.n += 1
        return "share:%d:%d" % (int(time.time()), self.n)

    # ---------------------------------------------------------------- from the phone
    def on_packet(self, dev, pkt, payload):
        if pkt.type == names.T_SHARE_UPDATE:
            return
        if pkt.body.get("filename") is not None:
            self._file(dev, pkt, payload)
        elif pkt.body.get("url") is not None:
            self._url(dev, pkt.get_str("url", ""))
        elif pkt.body.get("text") is not None:
            self._text(dev, pkt.get_str("text", ""))

    def _file(self, dev, pkt, payload):
        name = safe_name(pkt.get_str("filename", ""))
        if payload is None:
            return
        if not self.s.settings.get("files"):
            self.s.notify(self._tag(), self.name(dev), _("A file from %s was not taken") % self.name(dev),
                          _("Receiving files is turned off in Phone Link."))
            return
        folder = self.s.downloads()
        try:
            safety.check_write(folder)
            os.makedirs(folder, exist_ok=True)
            free = shutil.disk_usage(folder).free
        except (OSError, safety.Refused) as e:
            self._failed(dev, name, str(e))
            return
        if payload.size + SPACE_MARGIN > free:
            self._failed(dev, name, _("not enough free space"))
            return
        target = free_name(folder, name)
        tag = self._tag()
        self.s.emit("transfer", {"tag": tag, "device": dev.id, "direction": "in", "name": os.path.basename(target),
                                 "done": 0, "total": payload.size})

        def progress(done, total):
            self.s.emit("transfer", {"tag": tag, "device": dev.id, "direction": "in",
                                     "name": os.path.basename(target), "done": done, "total": total})

        def finished(tr, ok, why):
            self.receiving.pop(tag, None)
            self.s.emit("transfer", {"tag": tag, "device": dev.id, "direction": "in", "name": os.path.basename(target),
                                     "done": tr.done_bytes, "total": payload.size, "ok": ok, "why": why})
            if ok:
                self.cards[tag] = {"path": target}
                self.s.notify(tag, self.name(dev), _("Received %s") % os.path.basename(target),
                              _("From %s, saved in %s") % (self.name(dev), folder),
                              actions=[("open", _("Open")), ("folder", _("Open folder")),
                                       ("default", _("Show in folder"))])
            else:
                self._failed(dev, name, why)
        try:
            self.receiving[tag] = payload.save(target, on_done=finished, on_progress=progress)
        except (OSError, safety.Refused) as e:
            self._failed(dev, name, str(e))

    def _failed(self, dev, name, why):
        self.s.notify(self._tag(), self.name(dev), _("Could not receive %s") % name, why or "")

    def _url(self, dev, url):
        ok = web_url(url)
        tag = self._tag()
        if ok and self.s.settings.get("open_links") and safety.gate() is None:
            self.s.opener.open_url(ok)
            self.cards[tag] = {"text": ok}
            self.s.notify(tag, self.name(dev), _("Opened a link from %s") % self.name(dev), clean(ok, 500),
                          actions=[("copy", _("Copy link"))], urgency=0)
        else:
            shown = clean(url, 2000)
            if not shown:
                return
            self.cards[tag] = {"text": url[:URL_LIMIT], "url": ok}
            buttons = [("copy", _("Copy"))] + ([("openurl", _("Open"))] if ok else [])
            self.s.notify(tag, self.name(dev), _("Link from %s") % self.name(dev), shown, actions=buttons)
        self.s.emit("shared", {"device": dev.id, "kind": "url", "opened": bool(ok and self.s.settings.get("open_links"))})

    def _text(self, dev, text):
        if not text or len(text) > TEXT_LIMIT:
            return
        tag = self._tag()
        self.cards[tag] = {"text": text}
        self.s.notify(tag, self.name(dev), _("Text from %s") % self.name(dev), clean(text, 2000),
                      actions=[("copy", _("Copy"))])
        self.s.emit("shared", {"device": dev.id, "kind": "text", "length": len(text)})

    def on_action(self, tag, key):
        card = self.cards.get(tag)
        if card is None:
            return
        if key == "copy" and card.get("text"):
            self.s.clipboard.set_text(card["text"])
        elif key == "openurl" and card.get("url"):
            self.s.opener.open_url(card["url"])
        elif key == "open" and card.get("path") and os.path.isfile(card["path"]):
            self.s.opener.open_path(card["path"])
        elif key in ("folder", "default") and card.get("path"):
            self.s.opener.open_folder(card["path"])

    def on_closed(self, tag, reason):
        self.cards.pop(tag, None)

    # ---------------------------------------------------------------- to the phone
    def send_files(self, dev_id, paths):
        safety.require()
        dev = self.engine._dev(dev_id)
        if not self.wants(dev, names.T_SHARE):
            raise ValueError("the phone does not take files")
        files = []
        for p in paths:
            p = os.path.realpath(p)
            if not os.path.isfile(p) or not os.access(p, os.R_OK):
                raise FileNotFoundError(p)
            files.append(p)
        if not files:
            return 0
        q = self.queue.setdefault(dev_id, [])
        q.extend(files)
        total = sum(os.path.getsize(p) for p in q)
        if self.wants(dev, names.T_SHARE_UPDATE):
            self.engine.send(dev_id, names.T_SHARE_UPDATE, {"numberOfFiles": len(q), "totalPayloadSize": total})
        self._next(dev_id, len(q), total)
        return len(files)

    def _next(self, dev_id, count=None, total=None):
        if dev_id in self.sending:
            return
        q = self.queue.get(dev_id) or []
        if not q:
            self.queue.pop(dev_id, None)
            return
        path = q.pop(0)
        dev = self.engine.devices.get(dev_id)
        if dev is None or not dev.reachable or not dev.paired:
            self.queue.pop(dev_id, None)
            self.s.notify(self._tag(), self.name(dev), _("Could not send %s") % os.path.basename(path),
                          _("The phone is not connected."))
            return
        name = os.path.basename(path)
        body = {"filename": name, "numberOfFiles": count or (len(q) + 1),
                "totalPayloadSize": total or os.path.getsize(path),
                "lastModified": int(os.path.getmtime(path) * 1000)}
        tag = self._tag()

        def progress(done, size):
            self.s.emit("transfer", {"tag": tag, "device": dev_id, "direction": "out", "name": name,
                                     "done": done, "total": size})

        def finished(tr, ok, why):
            self.sending.pop(dev_id, None)
            self.s.emit("transfer", {"tag": tag, "device": dev_id, "direction": "out", "name": name,
                                     "done": tr.done_bytes, "total": tr.size, "ok": ok, "why": why})
            if not ok:
                self.s.notify(self._tag(), self.name(dev), _("Could not send %s") % name, why or "")
            self._next(dev_id)
        try:
            self.sending[dev_id] = self.engine.send(dev_id, names.T_SHARE, body, payload=path,
                                                    on_done=finished, on_progress=progress)
        except (OSError, ValueError, PermissionError) as e:
            self.sending.pop(dev_id, None)
            self.s.notify(self._tag(), self.name(dev), _("Could not send %s") % name, str(e))
            self._next(dev_id)

    def send_url(self, dev_id, url):
        dev = self.engine._dev(dev_id)
        if not self.wants(dev, names.T_SHARE):
            raise ValueError("the phone does not take links")
        if not isinstance(url, str) or not url or len(url) > URL_LIMIT:
            raise ValueError("bad link")
        self.engine.send(dev_id, names.T_SHARE, {"url": url})

    def send_text(self, dev_id, text):
        dev = self.engine._dev(dev_id)
        if not self.wants(dev, names.T_SHARE):
            raise ValueError("the phone does not take text")
        if not isinstance(text, str) or not text or len(text) > TEXT_LIMIT:
            raise ValueError("empty or too long")
        self.engine.send(dev_id, names.T_SHARE, {"text": text})

    def disconnected(self, dev_id):
        self.queue.pop(dev_id, None)

    def stop(self):
        for tr in list(self.receiving.values()) + list(self.sending.values()):
            if tr is not None:
                tr.abort("stopping")
