"""The resident Phone Link daemon: network, features and the D-Bus API on one GLib main loop.

One copy per session (the bus name decides). Quits within a moment on SIGTERM / SIGINT / SIGHUP.
Refuses to start from an automation session. Inside a test harness, $NFUA_PHONELINK_BIND,
$NFUA_PHONELINK_TARGETS (comma list) and $NFUA_PHONELINK_LOOPBACK=1 point it at the test's own
network namespace; they are ignored outside a harness.
"""
import logging
import logging.handlers
import os
import signal
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

from . import adapters, safety, settings as settings_mod   # noqa: E402
from .dbus_api import NAME, Api   # noqa: E402
from .proto import store as store_mod   # noqa: E402
from .service import Service   # noqa: E402

log = logging.getLogger("nfua-phonelink")


def setup_logging():
    from nfua_common import paths
    folder = paths.cache_dir("phonelink", create=True)
    handler = logging.handlers.RotatingFileHandler(os.path.join(folder, "daemon.log"), maxBytes=512 * 1024,
                                                   backupCount=1)
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.addHandler(logging.StreamHandler(sys.stderr))
    root.setLevel(logging.DEBUG if os.environ.get("NFUA_PHONELINK_DEBUG") else logging.INFO)


def network_options():
    if not safety.in_harness():
        return {}
    kw = {}
    if os.environ.get("NFUA_PHONELINK_BIND"):
        kw["bind"] = os.environ["NFUA_PHONELINK_BIND"]
    if os.environ.get("NFUA_PHONELINK_TARGETS"):
        kw["targets"] = [a for a in os.environ["NFUA_PHONELINK_TARGETS"].split(",") if a]
    if os.environ.get("NFUA_PHONELINK_LOOPBACK") == "1":
        kw["allow_loopback"] = True
        kw["watch_network"] = False
    return kw


def main():
    why = safety.gate()
    if why:
        sys.stderr.write("nfua-phonelink --daemon: %s\n" % why)
        return 1
    setup_logging()
    loop = GLib.MainLoop()
    st = store_mod.Store(settings_mod.config_folder())
    st.load()
    for note in st.notes:
        log.warning(note)
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    bus.set_exit_on_close(False)
    service = Service(st, adapters.real(), mdns=True, **network_options())
    api = Api(service, bus)
    state = {"rc": 0, "started": False}

    def quit_now(rc=0):
        state["rc"] = rc
        if loop.is_running():
            loop.quit()
        return False

    def acquired():
        try:
            service.start()
        except OSError as e:
            log.error("cannot start the network side: %s", e)
            quit_now(1)
            return
        state["started"] = True
        log.info("running: id %s, TCP port %d", st.device_id, service.engine.lan.tcp_port)

    def lost():
        if not state["started"]:
            log.info("another copy owns %s: leaving", NAME)
            quit_now(0)
        else:
            log.warning("lost %s: leaving", NAME)
            quit_now(1)

    api.register()
    api.own(acquired, lost)
    # The session bus ends at sign-out: leave cleanly then (never linger without a session).
    bus.connect("closed", lambda *_a: GLib.idle_add(quit_now, 0))
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, quit_now, 0)
    try:
        loop.run()
    finally:
        if state["started"]:
            service.stop()
        api.unregister()
        try:
            service.notifier.stop()
        except Exception:
            pass
        bus.flush_sync(None)
        log.info("stopped")
    return state["rc"]
