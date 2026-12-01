"""The Phone Link service: the engine, the plugins, the settings and the desktop adapters.

Adapters (real ones in `adapters.py`, stand-ins in the tests):
    notifier   show(tag, app, title, body, icon=None, actions=(), urgency=1, sound=None), close(tag);
               the service sets on_action(tag, key) and on_closed(tag, reason)
    clipboard  get_text() -> (text, secret), set_text(text); the service sets on_change(text, secret)
    ringer     start(seconds, on_end), stop(), .ringing
    opener     open_url(url), open_path(path), open_folder(path)
    launcher   reply_box(dev_id, info)

Listeners (the D-Bus layer, tests) get every event as fn(kind, info).
"""
import logging

from . import DISPLAY_NAME, safety, settings as settings_mod
from .plugins.battery import Battery
from .plugins.clipboard import Clipboard
from .plugins.findmyphone import FindMyPhone
from .plugins.notifications import Notifications
from .plugins.ping import Ping
from .plugins.share import Share
from .proto import certs
from .proto.engine import Engine
from .texts import _

log = logging.getLogger("nfua-phonelink.service")
CERT_WARN_GAP_S = 3600


class Service:
    def __init__(self, store, adapters, settings=None, icon_dir=None, downloads=None, **engine_kw):
        self.store = store
        self.notifier = adapters["notifier"]
        self.clipboard = adapters["clipboard"]
        self.ringer = adapters["ringer"]
        self.opener = adapters["opener"]
        self.launcher = adapters["launcher"]
        self.settings = settings or settings_mod.Settings(store.folder)
        self._icon_dir = icon_dir
        self._downloads = downloads
        self.listeners = []
        self.states = {}
        self.up = set()                       # paired devices whose link is up
        self.cert_warned = {}
        self.acted = set()                    # cards the user clicked (their next close is not a dismissal)
        self.resident = set()                 # cards sent with the resident hint (no close after a click)
        self.engine = Engine(store, on_event=self._event, **engine_kw)
        self.find = FindMyPhone(self)
        self.notes = Notifications(self)
        self.share = Share(self)
        self.clip = Clipboard(self)
        self.plugins = [Ping(self), Battery(self), self.notes, self.share, self.clip, self.find]
        self.owners = {p.tag: p for p in self.plugins}
        for p in self.plugins:
            p.attach()
        self.notifier.on_action = self._action
        self.notifier.on_closed = self._closed

    # ---------------------------------------------------------------- life
    def start(self):
        self.engine.manual = list(self.settings.get("addresses"))
        self.engine.start()

    def stop(self):
        for p in self.plugins:
            try:
                p.stop()
            except Exception:
                log.exception("plugin stop")
        self.engine.stop()

    # ---------------------------------------------------------------- helpers for plugins
    def emit(self, kind, info):
        for fn in list(self.listeners):
            try:
                fn(kind, info)
            except Exception:
                log.exception("listener failed for %s", kind)

    def notify(self, tag, app, title, body, icon=None, actions=(), urgency=1, sound=None):
        if urgency == 2:
            self.resident.add(tag)                # stays open after a click (the resident hint)
        else:
            self.resident.discard(tag)
        try:
            self.notifier.show(tag, app, title, body, icon=icon, actions=list(actions), urgency=urgency, sound=sound)
        except Exception:
            log.exception("notification failed")

    def close(self, tag):
        try:
            self.notifier.close(tag)
        except Exception:
            log.exception("closing a notification failed")

    def state(self, dev_id):
        return self.states.setdefault(dev_id, {})

    def paired_reachable(self):
        return [d for d in self.engine.devices.values() if d.paired and d.reachable]

    def icon_dir(self):
        return self._icon_dir or settings_mod.icon_cache()

    def downloads(self):
        return self._downloads or settings_mod.downloads_folder(self.settings)

    # ---------------------------------------------------------------- events
    def _event(self, kind, info):
        if kind == "device":
            dev_id = info["id"]
            now = info.get("paired") and info.get("reachable") and not info.get("gone")
            dev = self.engine.devices.get(dev_id)
            if now and dev_id not in self.up:
                self.up.add(dev_id)
                for p in self.plugins:
                    self._safe(p.connected, dev)
            elif not now and dev_id in self.up:
                self.up.discard(dev_id)
                for p in self.plugins:
                    self._safe(p.disconnected, dev_id)
            info = dict(info, **self.states.get(dev_id, {}))
        elif kind == "unpaired":
            for p in self.plugins:
                self._safe(p.unpaired, info["device"])
            self.states.pop(info["device"], None)
        elif kind == "pair-request":
            self.notify("pair:%s" % info["device"], DISPLAY_NAME, _("Pair with %s?") % info["name"],
                        _("Check that the phone shows the same key: %s") % info["key"],
                        actions=[("accept", _("Pair")), ("refuse", _("Refuse")), ("default", _("Open"))],
                        urgency=2)
        elif kind in ("paired", "pair-failed"):
            self.close("pair:%s" % info["device"])
            if kind == "pair-failed":
                self.notify("pairfail:%s" % info["device"], DISPLAY_NAME,
                            _("Pairing with %s did not finish") % info.get("name", ""), info.get("why", ""), urgency=0)
        elif kind == "cert-changed":
            import time
            last = self.cert_warned.get(info["device"], 0)
            if time.time() - last > CERT_WARN_GAP_S:
                self.cert_warned[info["device"]] = time.time()
                self.notify("cert:%s" % info["device"], DISPLAY_NAME,
                            _("A device that claims to be %s was refused") % (info.get("name") or info["device"]),
                            _("Its key differs from the paired phone's. If you reset the phone app, unpair it "
                              "here and pair again."), urgency=2)
        self.emit(kind, info)

    def _safe(self, fn, *a):
        try:
            fn(*a)
        except Exception:
            log.exception("plugin hook %s failed", getattr(fn, "__qualname__", fn))

    def _owner(self, tag):
        return self.owners.get(tag.split(":", 1)[0])

    def _action(self, tag, key):
        # Notification Center closes a card right after a button or a click on it (reason 2):
        # that close is the end of the click, not the user dismissing the card.
        if tag not in self.resident:
            self.acted.add(tag)
            if len(self.acted) > 1000:
                self.acted.clear()
        if tag.startswith("pair:"):
            dev_id = tag[5:]
            try:
                if key == "default":
                    self.launcher.open_window(dev_id)
                elif key == "accept":
                    self.engine.accept_pair(dev_id)
                elif key == "refuse":
                    self.engine.reject_pair(dev_id)
            except (KeyError, safety.Refused) as e:
                log.info("pair action %s: %r", key, e)
            return
        owner = self._owner(tag)
        if owner is not None and hasattr(owner, "on_action"):
            self._safe(owner.on_action, tag, key)

    def _closed(self, tag, reason):
        self.resident.discard(tag)
        if tag in self.acted:
            self.acted.discard(tag)
            reason = 0                                # closed by the click, not dismissed
        if tag.startswith("pair:") and reason == 2:
            try:
                self.engine.reject_pair(tag[5:])
            except (KeyError, safety.Refused):
                pass
            return
        owner = self._owner(tag)
        if owner is not None and hasattr(owner, "on_closed"):
            self._safe(owner.on_closed, tag, reason)

    # ---------------------------------------------------------------- what the window / D-Bus call
    def devices(self):
        out = []
        for snap in self.engine.list():
            out.append(dict(snap, **self.states.get(snap["id"], {})))
        return out

    def status(self):
        st = self.engine.status()
        st["devices"] = self.devices()
        st["settings"] = dict(self.settings.data)
        st["ringing"] = self.ringer.ringing
        return st

    def pair(self, dev_id):
        return self.engine.request_pair(dev_id)

    def accept(self, dev_id):
        return self.engine.accept_pair(dev_id)

    def refuse(self, dev_id):
        return self.engine.reject_pair(dev_id)

    def unpair(self, dev_id):
        return self.engine.unpair(dev_id)

    def ring(self, dev_id):
        safety.require()
        self.find.ring(dev_id)

    def stop_ringing(self):
        self.find.stop_ringing()

    def send_files(self, dev_id, paths):
        return self.share.send_files(dev_id, paths)

    def send_url(self, dev_id, url):
        safety.require()
        self.share.send_url(dev_id, url)

    def send_text(self, dev_id, text):
        safety.require()
        self.share.send_text(dev_id, text)

    def send_clipboard(self, dev_id):
        safety.require()
        text, secret = self.clipboard.get_text()
        if not text or secret:
            raise ValueError("no text to send" if not text else "the clipboard holds a secret")
        self.share.send_text(dev_id, text)

    def reply(self, dev_id, reply_id, message):
        safety.require()
        self.notes.reply(dev_id, reply_id, message)

    def ping(self, dev_id, message=None):
        return self.engine.ping(dev_id, message)

    def refresh(self):
        return self.engine.announce()

    def set_name(self, name):
        safety.require()
        new = self.store.set_name(name)
        if self.engine.mdns is not None:
            self.engine.mdns.update()
        return new

    def add_address(self, address):
        """Remember a phone's address and tell it we are here (now and at every look)."""
        safety.require()
        address = (address or "").strip()
        sent = self.engine.connect_address(address)       # checks the address (LAN only)
        if address not in self.settings.get("addresses"):
            self.settings.set("addresses", (self.settings.get("addresses") + [address])[-16:])
        self.engine.manual = list(self.settings.get("addresses"))
        return sent

    def remove_address(self, address):
        safety.require()
        self.settings.set("addresses", [a for a in self.settings.get("addresses") if a != address])
        self.engine.manual = list(self.settings.get("addresses"))

    def fingerprint(self):
        return certs.fingerprint(self.store.cert)
