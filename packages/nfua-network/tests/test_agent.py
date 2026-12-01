#!/usr/bin/env python3
"""The password agent on a hidden screen, between two stand-ins: the stand-in NetworkManager (private system
bus) and the stand-in keyring (another private bus). Never the real NetworkManager, never the real keyring.
Covers: registration, SaveSecrets into the keyring under NM's schema, GetSecrets from the keyring without a window,
the password window (right key, wrong key -> asked again, Cancel, NetworkManager canceling), "ask every time",
DeleteSecrets, a VPN password, no interaction allowed, the keyring locked, the gate, --agent-status, single instance,
no secret in any log or status."""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from nfua_network import wire  # noqa: E402,F401
from nfua_common.testing import require_harness  # noqa: E402
require_harness()
from nfua_common import testing  # noqa: E402
from nfua_common.testing.check import Checks  # noqa: E402

W = os.environ["W"]
assert os.environ.get("DISPLAY") not in (None, "", ":0", ":0.0"), "never on the real screen"
sys.path.insert(0, HERE)
import fixture  # noqa: E402

S = fixture.Standin.start(os.path.join(W, "agent"), "nm", step_ms=20)
S.start_secrets()

from PyQt6.QtWidgets import QApplication  # noqa: E402
from nfua_common.qt import accesskeys, mode as qmode, widgets as qw  # noqa: E402
from nfua_network import agent as agentmod, model, nm  # noqa: E402
from nfua_network.nm import Profile  # noqa: E402
from nfua_network.ui import agentui, look  # noqa: E402

with qw.plain_platform_theme():
    qa = QApplication([sys.argv[0]])
accesskeys.install(qa)
qa.setPalette(qmode.palette("apps", "dark"))
look.use("dark")
qa.setStyleSheet(look.qss())
t = Checks("nfua-network agent")
c = nm.Client()
SHOTS = os.environ.get("NFUA_NETWORK_SHOTS") or os.path.join(W, "shots")
os.makedirs(SHOTS, exist_ok=True)
SECRET = "correct horse"


def spin(sec=0.2, until=None):
    end = time.time() + sec
    while time.time() < end:
        qa.processEvents()
        if until and until():
            return True
        time.sleep(0.01)
    return bool(until and until())


def dialog():
    for w in qa.topLevelWidgets():
        if isinstance(w, agentui.PasswordDialog) and w.isVisible():
            return w
    return None


def items():
    return S.keyring({"op": "items"})


def calls():
    return S.calls()


def wlan_state():
    return S.state()["devices"]["wlan0"]


app = agentui.AgentApp(qa)


def call_agent(method, args, out=None):
    """Call the agent (it lives in this process) from another connection, keeping the loop turning."""
    from gi.repository import Gio, GLib
    bus = Gio.DBusConnection.new_for_address_sync(
        S.addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
    res = {}

    def cb(conn, r):
        try:
            res["ok"] = conn.call_finish(r)
        except GLib.Error as e:
            res["err"] = Gio.DBusError.get_remote_error(e) or e.message
    bus.call(app.agent.conn.get_unique_name(), agentmod.AGENT_PATH, agentmod.I_AGENT, method, args,
             GLib.VariantType(out) if out else None, Gio.DBusCallFlags.NONE, 10000, None, cb)
    spin(8.0, lambda: res)
    bus.close_sync(None)
    return res


def a_register():
    t.eq(agentmod.agent_refused(), None, "on the two stand-in buses the agent may run")
    app.agent.start()
    t.ok(app.agent.registered, "the agent registered with (stand-in) NetworkManager")
    t.eq([a["id"] for a in S.control({"op": "agents"})], ["io.github.nfuaos.NetworkAgent1"], "under its NFUA name")
    st = app.status()
    t.ok(st["registered"] and st["keyring"] and st["pending"] == [], "status: registered, keyring there, nothing pending")


def wifi_profile(name, ssid, flags, psk=None):
    sec = {"key-mgmt": "wpa-psk", "psk-flags": GLibU(flags)}
    if psk is not None:
        sec["psk"] = psk
    raw = Profile.from_plain({"connection": {"id": name, "uuid": __import__("uuid").uuid4().__str__(),
                                             "type": "802-11-wireless", "autoconnect": False},
                              "802-11-wireless": {"ssid": ssid.encode(), "mode": "infrastructure"},
                              "802-11-wireless-security": sec, "ipv4": {"method": "auto"}, "ipv6": {"method": "auto"}}).raw
    return c.add_profile(raw)


def GLibU(v):
    from gi.repository import GLib
    return GLib.Variant("u", v)


def a_save_and_get():
    path = wifi_profile("HomeNet", "HomeNet", 1, SECRET)
    spin(2.0, lambda: items())
    it = items()
    t.eq(len(it), 1, "SaveSecrets: one keyring entry")
    if it:
        t.eq(it[0]["attributes"], {"xdg:schema": "org.freedesktop.NetworkManager.Connection",
                                   "connection-uuid": c.profile(path).uuid,
                                   "setting-name": "802-11-wireless-security", "setting-key": "psk"},
             "the entry uses NetworkManager's own attribute schema")
        t.eq(it[0]["value"], SECRET, "the key is in the keyring")
        t.ok("HomeNet" in it[0]["label"], "the entry's label names the network")
    t.eq(S.state()["profiles"][path]["802-11-wireless-security"].get("psk"), None,
         "NetworkManager did not keep the agent-owned key itself")
    dev = model.find_device(model.snapshot(c), "wlan0")
    c.activate(path, dev["path"])
    spin(4.0, lambda: wlan_state()["state"] == 100)
    t.eq(wlan_state()["active_profile"], "HomeNet", "connected with the key from the keyring")
    t.ok(dialog() is None, "no password window was needed")
    t.ok(any(x.startswith("agent GetSecrets HomeNet 802-11-wireless-security") for x in calls()),
         "NetworkManager asked the agent for exactly that setting")
    c.deactivate(model.find_device(model.snapshot(c), "wlan0")["active"])
    spin(1.0, lambda: wlan_state()["state"] == 30)
    return path


def a_wrong_then_right(path):
    S.control({"op": "ap_password", "ssid": "HomeNet", "password": "a new key 123"})
    dev = model.find_device(model.snapshot(c), "wlan0")
    c.activate(path, dev["path"])
    spin(4.0, lambda: dialog() is not None)
    d = dialog()
    t.ok(d is not None, "the stored key was wrong: NetworkManager asked again and the password window opened")
    if d is None:
        return
    t.ok(d.req["retry"], "the window knows the last key was not accepted")
    t.eq(len(app.status()["pending"]), 1, "status lists one pending request")
    t.ok(SECRET not in json.dumps(app.status()), "the status never holds a secret")
    d.grab().save(os.path.join(SHOTS, "agent-wifi-retry-dark.png"))
    look.use("light")
    qa.setPalette(qmode.palette("apps", "light"))
    qa.setStyleSheet(look.qss())
    spin(0.1)
    d.grab().save(os.path.join(SHOTS, "agent-wifi-retry-light.png"))
    look.use("dark")
    qa.setPalette(qmode.palette("apps", "dark"))
    qa.setStyleSheet(look.qss())
    d.fields["psk"][0].edit.setText("a new key 123")
    d._ok()
    spin(4.0, lambda: wlan_state()["state"] == 100)
    t.eq(wlan_state()["active_profile"], "HomeNet", "the new key from the window connects")
    spin(2.0, lambda: items() and items()[0]["value"] == "a new key 123")
    it = items()
    t.eq((len(it), it[0]["value"] if it else None), (1, "a new key 123"), "the keyring entry was replaced, not doubled")
    c.deactivate(model.find_device(model.snapshot(c), "wlan0")["active"])
    spin(1.0, lambda: wlan_state()["state"] == 30)


def a_cancel(path):
    S.keyring({"op": "add", "attributes": {}, "value": "x"})       # an unrelated entry must stay untouched
    S.control({"op": "ap_password", "ssid": "HomeNet", "password": "yet another key"})
    dev = model.find_device(model.snapshot(c), "wlan0")
    c.activate(path, dev["path"])
    spin(4.0, lambda: dialog() is not None)
    d = dialog()
    t.ok(d is not None, "asked again for a wrong key")
    if d:
        d.reject()
    spin(3.0, lambda: wlan_state()["state"] in (30, 120))
    t.ok(wlan_state()["state"] in (30, 120) and wlan_state()["reason"] == 7, "Cancel: the connection fails with no secrets")
    t.ok(any("error UserCanceled" in x for x in calls()), "NetworkManager got UserCanceled")
    t.eq(app.status()["pending"], [], "nothing pending after Cancel")


def a_nm_cancels(path):
    dev = model.find_device(model.snapshot(c), "wlan0")
    c.activate(path, dev["path"])
    spin(4.0, lambda: dialog() is not None)
    d = dialog()
    t.ok(d is not None, "window open for the next test")
    ac = model.find_device(model.snapshot(c), "wlan0")["active"]
    # NetworkManager withdraws the request (the user disconnected elsewhere): CancelGetSecrets
    from gi.repository import GLib
    r = call_agent("CancelGetSecrets", GLib.Variant("(os)", (path, "802-11-wireless-security")))
    t.ok("ok" in r, "CancelGetSecrets answered", r)
    spin(2.0, lambda: dialog() is None)
    t.ok(dialog() is None, "CancelGetSecrets closes the window")
    t.eq(app.status()["pending"], [], "and nothing is pending")
    spin(3.0, lambda: wlan_state()["state"] in (30, 120))
    del ac


def a_not_saved():
    S.control({"op": "ap_password", "ssid": "CafeOpen", "password": ""})
    path = wifi_profile("Library ask", "Library", 2)            # NOT_SAVED: ask every time
    before = len(items())
    dev = model.find_device(model.snapshot(c), "wlan0")
    c.activate(path, dev["path"])
    spin(4.0, lambda: dialog() is not None)
    d = dialog()
    t.ok(d is not None and not d.remember.isEnabled(), "ask-every-time: the window offers no Remember")
    if d:
        d.fields["psk"][0].edit.setText("books-and-more")
        d._ok()
    spin(4.0, lambda: wlan_state()["state"] == 100)
    t.eq(wlan_state()["active_profile"], "Library ask", "connected")
    t.eq(len(items()), before, "an ask-every-time key is never stored")
    c.deactivate(model.find_device(model.snapshot(c), "wlan0")["active"])
    spin(1.0, lambda: wlan_state()["state"] == 30)
    return path


def a_delete(path):
    uuid = c.profile(path).uuid
    c.delete_profile(path)
    spin(2.0, lambda: not any(i["attributes"].get("connection-uuid") == uuid for i in items()))
    t.ok(not any(i["attributes"].get("connection-uuid") == uuid for i in items()), "DeleteSecrets removes the profile's entries")
    t.ok(any(i["attributes"] == {} for i in items()), "and leaves other keyring entries alone")


def a_vpn():
    data = {"connection-type": "password", "remote": "vpn.example:1194", "password-flags": "1", "username": "jdoe"}
    raw = Profile.from_plain({"connection": {"id": "Office VPN", "uuid": __import__("uuid").uuid4().__str__(), "type": "vpn",
                                             "autoconnect": False},
                              "vpn": {"service-type": "org.freedesktop.NetworkManager.openvpn", "data": data,
                                      "secrets": {}}, "ipv4": {"method": "auto"}}).raw
    path = c.add_profile(raw)
    c.activate(path)
    spin(4.0, lambda: dialog() is not None)
    d = dialog()
    t.ok(d is not None and list(d.fields) == ["password"], "VPN: the window asks for the VPN's password only")
    if d:
        t.ok("Sign in to \"Office VPN\"" in d.windowTitle() + " ".join(l.text() for l in d.findChildren(__import__("PyQt6.QtWidgets", fromlist=["QLabel"]).QLabel)),
             "VPN: it names the VPN")
        d.grab().save(os.path.join(SHOTS, "agent-vpn-dark.png"))
        d.fields["password"][0].edit.setText("s3cret-word")
        d._ok()
    spin(4.0, lambda: model.find_profile(model.snapshot(c), "Office VPN")["active_state"] == 2)
    t.eq(model.find_profile(model.snapshot(c), "Office VPN")["active_state"], 2, "VPN connected with it")
    it = [i for i in items() if i["attributes"].get("setting-name") == "vpn"]
    t.ok(it and it[0]["attributes"]["setting-key"] == "password" and it[0]["value"] == "s3cret-word",
         "VPN password remembered in the keyring under setting vpn / key password")
    c.deactivate(model.find_profile(model.snapshot(c), "Office VPN")["active"])
    spin(1.0)
    c.activate(path)
    spin(4.0, lambda: model.find_profile(model.snapshot(c), "Office VPN")["active_state"] == 2)
    t.ok(dialog() is None and model.find_profile(model.snapshot(c), "Office VPN")["active_state"] == 2,
         "the second time the keyring answers, no window")
    c.deactivate(model.find_profile(model.snapshot(c), "Office VPN")["active"])
    spin(0.5)


def a_import_keyring():
    from nfua_network import actions
    data = {"connection-type": "password", "remote": "vpn.example:1194", "password-flags": "1"}
    prof = Profile.from_plain({"connection": {"id": "Imported VPN", "uuid": __import__("uuid").uuid4().__str__(),
                                              "type": "vpn", "autoconnect": False},
                               "vpn": {"service-type": "org.freedesktop.NetworkManager.openvpn", "data": data, "secrets": {}},
                               "ipv4": {"method": "auto"}})
    t.ok(actions.agent_running() is False, "agent_running() asks the agent process (none runs as a process here)")
    path = actions.vpn_add(c, model.snapshot(c), prof, username="jdoe", password="import-pw", store="keyring")
    spin(2.0, lambda: any(i["attributes"].get("connection-uuid") == c.profile(path).uuid for i in items()))
    it = [i for i in items() if i["attributes"].get("connection-uuid") == c.profile(path).uuid]
    t.ok(it and it[0]["value"] == "import-pw" and it[0]["attributes"]["setting-key"] == "password",
         "import with the keyring choice: the password went into the keyring through SaveSecrets")
    t.eq(S.state()["profiles"][path]["vpn"].get("secrets"), "<secret>", "(the stand-in shows secrets only as a mark)")
    c.delete_profile(path)
    spin(1.0)


def a_no_interaction():
    from gi.repository import GLib
    p = wifi_profile("Quiet", "Neighbour", 1)
    raw = {s2: dict(k) for s2, k in c.profile(p).raw.items()}
    r = call_agent("GetSecrets", GLib.Variant.new_tuple(GLib.Variant("a{sa{sv}}", raw), GLib.Variant("o", p),
                                                         GLib.Variant("s", "802-11-wireless-security"),
                                                         GLib.Variant("as", []), GLib.Variant("u", 0)), "(a{sa{sv}})")
    t.eq(r.get("err"), agentmod.E_NO_SECRETS, "no stored key and no interaction allowed: NoSecrets, no window", r)
    r = call_agent("GetSecrets", GLib.Variant.new_tuple(GLib.Variant("a{sa{sv}}", raw), GLib.Variant("o", p),
                                                         GLib.Variant("s", "802-1x"), GLib.Variant("as", []),
                                                         GLib.Variant("u", 1)), "(a{sa{sv}})")
    t.eq(r["ok"].unpack()[0] if "ok" in r else None, {}, "a setting the profile has no agent secret in: empty answer, nothing else")
    t.ok(dialog() is None, "no window opened")
    c.delete_profile(p)


def a_locked():
    path = wifi_profile("Locked test", "HomeNet", 1, "a new key 123")
    spin(2.0)
    S.keyring({"op": "lock", "on": True})
    S.control({"op": "ap_password", "ssid": "HomeNet", "password": "a new key 123"})
    dev = model.find_device(model.snapshot(c), "wlan0")
    c.activate(path, dev["path"])
    spin(5.0, lambda: wlan_state()["state"] == 100)
    t.eq(wlan_state()["active_profile"], "Locked test", "a locked keyring is unlocked through its own prompt, then answers")
    t.ok(any(x.startswith("Prompt") for x in S.keyring({"op": "calls"})), "the keyring's prompt was used")
    c.deactivate(model.find_device(model.snapshot(c), "wlan0")["active"])
    spin(1.0)
    c.delete_profile(path)


def a_gate_and_cli():
    run = [sys.executable, os.path.join(ROOT, "run.py")]
    env = {k: v for k, v in os.environ.items() if k not in ("NFUA_NETWORK_SECRETS_BUS",)}
    r = subprocess.run(run + ["--agent"], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 1 and "refused" in r.stderr, "inside the harness without a stand-in keyring: refused", r.stderr[-200:])
    env = {k: v for k, v in os.environ.items() if k not in ("NFUA_NETWORK_TEST_BUS",)}
    r = subprocess.run(run + ["--agent"], env=env, capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 1 and "refused" in r.stderr, "inside the harness with the real system bus: refused")
    from nfua_common import automation
    for pfx in automation.prefixes():
        t.eq(agentmod.agent_refused({pfx + "TEST": "1", "PATH": "/usr/bin"}),
             "refused: started from an %s; the password agent runs only in your own session" % automation.label(),
             "automation prefix %s is refused" % pfx)
    p = subprocess.Popen(run + ["--agent"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    st = {}
    end = time.time() + 15
    while time.time() < end:
        r = subprocess.run(run + ["--agent-status"], capture_output=True, text=True, timeout=10)
        try:
            st = json.loads(r.stdout)
        except ValueError:
            st = {}
        if st.get("registered"):
            break
        time.sleep(0.2)
    t.ok(st.get("running") and st.get("registered") and st.get("pid") == p.pid, "--agent-status of the separate process", st)
    r = subprocess.run(run + ["--agent"], capture_output=True, text=True, timeout=30)
    t.ok(r.returncode == 0 and "already running" in r.stderr, "a second --agent leaves the running one alone")
    r = subprocess.run(run + ["--agent-stop"], capture_output=True, text=True, timeout=10)
    try:
        rc = p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = "hung"
    t.ok(r.stdout.strip() == "stopped" and rc == 0, "--agent-stop ends it cleanly", (r.stdout, rc))
    r = subprocess.run(run + ["--agent-status"], capture_output=True, text=True, timeout=10)
    t.ok(r.returncode == 1 and json.loads(r.stdout)["running"] is False, "--agent-status when stopped")
    from nfua_network import journal
    logs = "\n".join(journal.lines(500)) + json.dumps(app.status()) + "\n".join(calls())
    t.ok(all(x not in logs for x in (SECRET, "a new key 123", "books-and-more", "s3cret-word")),
         "no secret in the change log, the status or the stand-in's call log")


def a_unregister():
    app.agent.stop()
    t.eq(S.control({"op": "agents"}), [], "stop() unregisters from NetworkManager")


def a_reset_revert_keyring():
    """Network Reset -> Revert must preserve and restore Gnome Keyring Wi-Fi and VPN secrets."""
    os.environ["NFUA_NETWORK_GSETTINGS"] = "memory"
    from nfua_network import actions
    run = [sys.executable, os.path.join(ROOT, "run.py")]
    p = subprocess.Popen(run + ["--agent"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        end = time.time() + 15
        while time.time() < end:
            r = subprocess.run(run + ["--agent-status"], capture_output=True, text=True, timeout=10)
            try:
                if json.loads(r.stdout).get("registered"):
                    break
            except ValueError:
                pass
            time.sleep(0.2)
        S.control({"op": "ap_password", "ssid": "HomeNet", "password": "wifi-keyring-secret"})
        wp = wifi_profile("KeyringWiFi", "HomeNet", 1, "wifi-keyring-secret")
        w_uuid = c.profile(wp).uuid
        vp_prof = Profile.from_plain({
            "connection": {"id": "KeyringVPN", "uuid": str(__import__("uuid").uuid4()), "type": "vpn", "autoconnect": False},
            "vpn": {"service-type": "org.freedesktop.NetworkManager.openvpn",
                    "data": {"connection-type": "password", "remote": "vpn.example:1194", "password-flags": "1"},
                    "secrets": {}},
            "ipv4": {"method": "auto"},
        })
        vp = actions.vpn_add(c, model.snapshot(c), vp_prof, username="jdoe", password="vpn-keyring-secret", store="keyring")
        v_uuid = c.profile(vp).uuid
        spin(3.0, lambda: (
            any(i["attributes"].get("connection-uuid") == w_uuid for i in items())
            and any(i["attributes"].get("connection-uuid") == v_uuid for i in items())
        ))
        dev = model.find_device(model.snapshot(c), "wlan0")
        c.activate(wp, dev["path"])
        spin(4.0, lambda: wlan_state()["state"] == 100)
        t.eq(wlan_state()["active_profile"], "KeyringWiFi", "KeyringWiFi connected before reset")

        pend = actions.network_reset(c, model.snapshot(c), keep_seconds=30)
        spin(2.0, lambda: (
            not any(i["attributes"].get("connection-uuid") == w_uuid for i in items())
            and not any(i["attributes"].get("connection-uuid") == v_uuid for i in items())
        ))
        t.ok(not any(i["attributes"].get("connection-uuid") in (w_uuid, v_uuid) for i in items()),
             "Network Reset deletes Wi-Fi and VPN secrets from keyring")

        actions.revert_reset(c, pend)
        spin(4.0, lambda: (
            any(i["attributes"].get("connection-uuid") == w_uuid and i["value"] == "wifi-keyring-secret" for i in items())
            and any(i["attributes"].get("connection-uuid") == v_uuid and i["value"] == "vpn-keyring-secret" for i in items())
        ))
        w_it = [i for i in items() if i["attributes"].get("connection-uuid") == w_uuid]
        v_it = [i for i in items() if i["attributes"].get("connection-uuid") == v_uuid]
        t.ok(w_it and w_it[0]["value"] == "wifi-keyring-secret",
             "Network Reset -> Revert restores active Wi-Fi secret in Gnome Keyring", w_it)
        t.ok(v_it and v_it[0]["value"] == "vpn-keyring-secret",
             "Network Reset -> Revert restores VPN secret in Gnome Keyring", v_it)
        # Verify restored profiles can be cleaned up cleanly
        for uid in (w_uuid, v_uuid):
            try:
                c.delete_profile(c.profile_by_uuid(uid))
            except Exception:
                pass
        spin(1.0)
    finally:
        subprocess.run(run + ["--agent-stop"], capture_output=True, text=True, timeout=10)
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()


app_path = [None]
for fn in (a_register,):
    t.section(fn)
for fn in (a_save_and_get,):
    try:
        app_path[0] = fn()
        t.ok(True, "section %s" % fn.__name__)
    except Exception as e:
        t.ok(False, "section %s" % fn.__name__, repr(e))
if app_path[0]:
    for fn in (a_wrong_then_right, a_cancel, a_nm_cancels):
        t.section(lambda fn=fn: fn(app_path[0]))
for fn in (lambda: a_delete(a_not_saved()), a_vpn, a_import_keyring, a_no_interaction, a_locked, a_gate_and_cli,
           a_unregister, a_reset_revert_keyring):
    t.section(fn)
S.stop()
testing.qt_exit(t)
