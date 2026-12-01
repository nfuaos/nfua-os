"""Shared pieces of the network tests (import AFTER netns.isolate()): the main-loop spinner, the
stand-in desktop adapters and a rig that runs the whole service against stand-in phones."""
import os
import time

import gi

gi.require_version("Gio", "2.0")
from gi.repository import GLib   # noqa: E402

from fake_phone import Phone   # noqa: E402

CTX = GLib.MainContext.default()
LIVE = []


def pump():
    while CTX.pending():
        CTX.iteration(False)


def spin(cond=lambda: False, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pump()
        if cond():
            return True
        time.sleep(0.003)
    pump()
    return bool(cond())


Phone.pump = staticmethod(pump)


def stop_all():
    for thing in LIVE:
        try:
            thing.stop()
        except Exception:
            pass
    LIVE.clear()
    spin(timeout=0.6)


# ---------------------------------------------------------------- stand-in adapters
class FakeNotifier:
    def __init__(self):
        self.shown = {}
        self.log = []
        self.closed = []
        self.on_action = self.on_closed = None

    def show(self, tag, app, title, body, icon=None, actions=(), urgency=1, sound=None):
        self.shown[tag] = {"app": app, "title": title, "body": body, "icon": icon, "actions": list(actions),
                           "urgency": urgency, "sound": sound}
        self.log.append(("show", tag))

    def close(self, tag):
        self.closed.append(tag)
        self.shown.pop(tag, None)

    def click(self, tag, key):                 # a button or the card body, as Notification Center does it
        card = self.shown.pop(tag, {})        # the card leaves the center either way
        self.on_action(tag, key)
        if card.get("urgency") != 2:          # resident cards (urgency 2) get no NotificationClosed
            self.on_closed(tag, 2)

    def dismiss(self, tag):                    # the user closes a card
        self.shown.pop(tag, None)
        self.on_closed(tag, 2)

    def find(self, prefix):
        return {t: v for t, v in self.shown.items() if t.startswith(prefix)}

    def shows(self, prefix=""):
        return sum(1 for k, t in self.log if k == "show" and t.startswith(prefix))


class FakeClipboard:
    def __init__(self):
        self.text, self.secret = None, False
        self.sets = []
        self.on_change = None

    def get_text(self):
        return self.text, self.secret

    def set_text(self, text):
        self.sets.append(text)
        self.text, self.secret = text, False
        if self.on_change:                    # the real clipboard tells us about our own change too
            self.on_change(text, False)

    def copy(self, text, secret=False):       # the user copies something on the PC
        self.text, self.secret = text, secret
        if self.on_change:
            self.on_change(text, secret)


class FakeRinger:
    def __init__(self):
        self.ringing = False
        self.on_end = None
        self.starts = []

    def start(self, seconds, on_end=None):
        self.ringing = True
        self.on_end = on_end
        self.starts.append(seconds)

    def stop(self):
        self.ringing = False

    def time_up(self):
        self.ringing = False
        if self.on_end:
            self.on_end()


class FakeOpener:
    def __init__(self):
        self.urls, self.paths, self.folders = [], [], []

    def open_url(self, url):
        self.urls.append(url)

    def open_path(self, path):
        self.paths.append(path)

    def open_folder(self, path):
        self.folders.append(path)


class FakeLauncher:
    def __init__(self):
        self.replies = []
        self.windows = []

    def reply_box(self, dev_id, info):
        self.replies.append((dev_id, info))

    def open_window(self, dev_id):
        self.windows.append(dev_id)


def fake_adapters():
    return {"notifier": FakeNotifier(), "clipboard": FakeClipboard(), "ringer": FakeRinger(),
            "opener": FakeOpener(), "launcher": FakeLauncher()}


class ServiceRig:
    """The whole service on 127.0.0.1 with stand-in adapters; phones on 127.0.0.2 / .3."""

    def __init__(self, world, name, targets=("127.0.0.2", "127.0.0.3"), adapters=None, **kw):
        from nfua_phonelink import settings as settings_mod
        from nfua_phonelink.proto import store
        from nfua_phonelink.service import Service
        self.world = world
        self.store = store.Store(world.path(name))
        self.store.load()
        self.a = adapters or fake_adapters()
        self.downloads = world.path(name, "Downloads")
        self.icons = world.path(name, "icons")
        os.makedirs(self.icons, exist_ok=True)
        kw.setdefault("announce_every", 0)
        kw.setdefault("watch_network", False)
        self.settings = settings_mod.Settings(self.store.folder)
        self.s = Service(self.store, self.a, settings=self.settings, icon_dir=self.icons, downloads=self.downloads,
                         bind="127.0.0.1", targets=list(targets), allow_loopback=True, **kw)
        self.events = []
        self.s.listeners.append(lambda k, i: self.events.append((k, i)))
        self.s.start()
        LIVE.append(self)

    def ev(self, _kind, **match):
        return [i for k, i in self.events if k == _kind and all(i.get(a) == b for a, b in match.items())]

    def wait(self, _kind, timeout=5.0, **match):
        spin(lambda: self.ev(_kind, **match), timeout)
        found = self.ev(_kind, **match)
        return found[-1] if found else None

    def phone(self, ip="127.0.0.2", **kw):
        p = Phone(self.world.root, ip=ip, **kw)
        p.pc_cert_pem = self.store.cert_pem
        LIVE.append(p)
        return p

    def paired_phone(self, ip="127.0.0.2", **kw):
        """A started phone, linked and paired (pairing asked by the phone, accepted here)."""
        from nfua_phonelink.proto import names
        p = self.phone(ip=ip, **kw).start()
        p.auto_connect = False
        p.announce()
        spin(lambda: p.connected.is_set() and p.id in self.s.engine.devices
             and self.s.engine.devices[p.id].reachable)
        p.send(names.T_PAIR, {"pair": True, "timestamp": int(time.time())})
        spin(lambda: self.ev("pair-request", device=p.id))
        self.s.accept(p.id)
        p.expect(names.T_PAIR)
        spin(lambda: self.store.is_trusted(p.id) and p.id in self.s.up)
        return p

    def stop(self):
        if self.s.engine.running:
            self.s.stop()
        spin(timeout=0.2)
