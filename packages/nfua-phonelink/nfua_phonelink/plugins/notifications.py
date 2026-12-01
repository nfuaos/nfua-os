"""Phone notifications in Notification Center.

* New ones pop up; the ones already on the phone when it connects (`silent`) go quietly into the
  history; the same notification sent again replaces its card instead of adding one.
* Buttons: Reply (messaging apps; opens the reply box), then the phone app's own actions.
* Dismissing a card here dismisses it on the phone (option); the phone dismissing it closes it here.
* App icons come as payloads, PNG only, cached by their hash, at most 1 MB.
"""
import hashlib
import logging
import os
import re

from .. import safety
from ..proto import names
from ..texts import _
from . import Plugin, clean

log = logging.getLogger("nfua-phonelink.notifications")
ICON_LIMIT = 1024 * 1024
_HASH = re.compile(r"^[0-9a-fA-F]{32}$")
MAX_TRACKED = 500
MAX_BUTTONS = 3


class Notifications(Plugin):
    incoming = (names.T_NOTIFICATION,)
    outgoing = (names.T_NOTIFICATION_REQUEST, names.T_NOTIFICATION_REPLY, names.T_NOTIFICATION_ACTION)
    tag = "note"

    def __init__(self, service):
        super().__init__(service)
        self.live = {}                    # tag -> info about a card we show

    @staticmethod
    def make_tag(dev_id, nid):
        return "note:%s:%s" % (dev_id, hashlib.sha256(nid.encode()).hexdigest()[:24])

    def connected(self, dev):
        if self.sends(dev, names.T_NOTIFICATION) and self.wants(dev, names.T_NOTIFICATION_REQUEST):
            self.engine.send(dev.id, names.T_NOTIFICATION_REQUEST, {"request": True})

    def on_packet(self, dev, pkt, payload):
        nid = pkt.get_str("id")
        if not nid or len(nid) > 512:
            return
        tag = self.make_tag(dev.id, nid)
        if pkt.get_bool("isCancel"):
            if self.live.pop(tag, None) is not None:
                self.s.close(tag)
            return
        if not self.s.settings.get("notifications"):
            return
        app = clean(pkt.get_str("appName", ""), 64) or _("Phone")
        title = clean(pkt.get_str("title", ""), 256)
        text = clean(pkt.get_str("text", ""), 4096)
        if not title and not text:
            text = clean(pkt.get_str("ticker", ""), 4096)
        if not title and not text:
            return
        actions = [clean(a, 64) for a in (pkt.get_list("actions", []) or [])][:3]
        actions = [a for a in actions if a]
        reply_id = pkt.get_str("requestReplyId")
        if reply_id is not None and (not reply_id or len(reply_id) > 256):
            reply_id = None
        info = {"device": dev.id, "id": nid, "app": app, "title": title, "text": text, "actions": actions,
                "reply": reply_id, "clearable": pkt.get_bool("isClearable", True)}
        old = self.live.get(tag)
        same = old is not None and all(old[k] == info[k] for k in ("app", "title", "text"))
        if same and (pkt.get_bool("silent") or pkt.get_bool("onlyOnce")):
            old.update(info)                  # nothing new to show
            return
        quiet = bool(pkt.get_bool("silent")) or same
        h = pkt.get_str("payloadHash")
        icon = self._cached(h)
        log.debug("notification %s: payload %s, icon hash %s, cached %s", nid[:40], payload is not None, h, icon)
        if payload is not None and h and _HASH.match(h) and icon is None:
            payload.read(ICON_LIMIT, on_done=lambda data, ok, why: self._icon_then_show(tag, info, quiet, h, data, why))
            return
        self._show(tag, info, quiet, icon)

    def _cached(self, h):
        if not h or not _HASH.match(h):
            return None
        p = os.path.join(self.s.icon_dir(), h.lower() + ".png")
        return p if os.path.isfile(p) else None

    def _icon_then_show(self, tag, info, quiet, h, data, why=None):
        icon = None
        if data is None:
            log.info("notification icon not fetched: %s", why)
        if data and data.startswith(b"\x89PNG\r\n\x1a\n"):
            p = os.path.join(self.s.icon_dir(), h.lower() + ".png")
            try:
                safety.check_write(p)
                tmp = p + ".tmp"
                with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                    f.write(data)
                os.replace(tmp, p)
                icon = p
            except (OSError, safety.Refused) as e:
                log.warning("notification icon not kept: %s", e)
                icon = None
        elif data is not None:
            log.info("notification icon is not a PNG (%d bytes): left out", len(data))
        self._show(tag, info, quiet, icon)

    def _show(self, tag, info, quiet, icon):
        dev = self.engine.devices.get(info["device"])
        if dev is None or not dev.paired:
            return
        # Notification Center draws at most 3 buttons: Reply first, then the phone app's own
        # (its own "Reply" left out when ours is there); a click on the card opens Phone Link.
        buttons = []
        if info["reply"]:
            buttons.append(("reply", _("Reply")))
        own = {"reply", _("Reply").lower()} if info["reply"] else set()
        buttons += [("a%d" % i, label) for i, label in enumerate(info["actions"]) if label.lower() not in own]
        buttons = buttons[:MAX_BUTTONS] + [("default", _("Open"))]
        if len(self.live) >= MAX_TRACKED and tag not in self.live:
            self.live.pop(next(iter(self.live)))
        self.live[tag] = info
        self.s.notify(tag, "%s · %s" % (info["app"], self.name(dev)), info["title"] or info["app"], info["text"],
                      icon=icon, actions=buttons, urgency=0 if quiet else 1)
        self.s.emit("notification", {"device": info["device"], "id": info["id"], "app": info["app"],
                                     "title": info["title"], "quiet": quiet, "repliable": bool(info["reply"])})

    # ---- the user acted on a card ----
    def on_action(self, tag, key):
        info = self.live.get(tag)
        if info is None:
            return
        if key == "default":
            self.s.launcher.open_window(info["device"])
        elif key == "reply" and info["reply"]:
            self.s.launcher.reply_box(info["device"], {"reply": info["reply"], "app": info["app"],
                                                       "title": info["title"], "text": info["text"]})
        elif key.startswith("a") and key[1:].isdigit() and int(key[1:]) < len(info["actions"]):
            dev = self.engine.devices.get(info["device"])
            if dev is not None and dev.reachable:
                self.engine.send(dev.id, names.T_NOTIFICATION_ACTION,
                                 {"key": info["id"], "action": info["actions"][int(key[1:])]})

    def on_closed(self, tag, reason):
        info = self.live.pop(tag, None)
        if info is None or reason != 2:           # 2 = dismissed by the user
            return
        dev = self.engine.devices.get(info["device"])
        if self.s.settings.get("dismiss_on_phone") and info["clearable"] and dev is not None and dev.reachable \
                and safety.gate() is None:
            self.engine.send(dev.id, names.T_NOTIFICATION_REQUEST, {"cancel": info["id"]})

    def reply(self, dev_id, reply_id, message):
        message = message if isinstance(message, str) else ""
        if not message.strip() or len(message) > 4096 or not reply_id:
            raise ValueError("empty or too long")
        self.engine.send(dev_id, names.T_NOTIFICATION_REPLY, {"requestReplyId": reply_id, "message": message})

    def unpaired(self, dev_id):
        for tag in [t for t, i in self.live.items() if i["device"] == dev_id]:
            self.live.pop(tag, None)
            self.s.close(tag)
