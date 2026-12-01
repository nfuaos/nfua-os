"""What a click does, start to end, without Qt (the windows run these in a worker thread; tests call them
directly against the stand-in NetworkManager). Every function here passes gate.gate() first (nm.Client does)
and writes one line to the change log.

Keep-or-revert (every change to a connection in use):
    pend = apply_profile(client, snap, profile_path, raw_new)   backup, checkpoint, Update2, Reapply
    keep(client, pend)      the user pressed Keep: CheckpointDestroy
    revert(client, pend)    Revert / timeout / window closed: CheckpointRollback, or (no checkpoint) the saved
                            copy back through Update2 + re-activation
The checkpoint's own rollback timeout is the countdown plus a margin: if this program dies before the user
answers, NetworkManager puts the old settings back by itself.
"""
import json
import os
import time
import uuid

from . import consts as K
from . import gate, journal, linkinfo, model, wifi
from .nm import DELETE, NMError, Profile, to_variant  # noqa: F401

KEEP_SECONDS = 30
MARGIN = 15


class Pending:
    def __init__(self, profile_path, before, backup, device, checkpoint, active, what):
        self.profile_path, self.before, self.backup = profile_path, before, backup
        self.device, self.checkpoint, self.active, self.what = device, checkpoint, active, what
        self.started = time.time()
        self.done = None             # "kept" | "reverted"
        self.note = ""

    def needs_answer(self):
        return self.active and self.done is None

    def as_dict(self):
        return {"profile": self.profile_path, "backup": self.backup, "device": self.device,
                "checkpoint": self.checkpoint, "active": self.active, "what": self.what, "done": self.done,
                "note": self.note}


def _checkpoint(client, devices, seconds):
    """A checkpoint over DEVICES, or (None, why) when NM refuses (no password given, old NM)."""
    try:
        return client.checkpoint_create(devices, seconds + MARGIN, 0), ""
    except NMError as e:
        if e.kind == "Refused":
            raise
        if e.kind == "Denied":
            return None, "no permission for an automatic rollback (password not given)"
        if e.kind == "Unknown":
            return None, "this NetworkManager has no rollback points"
        return None, e.message


def _reactivate(client, profile_path, dev_path):
    try:
        client.reapply(dev_path)
        return "reapplied"
    except NMError as e:
        if e.kind == "Refused":
            raise
        client.activate(profile_path, dev_path)
        return "reactivated"


def apply_profile(client, snap, profile_path, raw_new, keep_seconds=KEEP_SECONDS, what="settings"):
    before = client.profile(profile_path)
    dev = model.device_of_profile(snap, profile_path)
    active = bool(dev and dev.get("connection") == profile_path and dev.get("active"))
    backup = journal.save_backup(before)
    cp, why = (None, "")
    if active:
        cp, why = _checkpoint(client, [dev["path"]], keep_seconds)
    try:
        client.update_profile(profile_path, raw_new)
        how = _reactivate(client, profile_path, dev["path"]) if active else "saved"
    except NMError as e:
        if cp:
            try:
                client.checkpoint_rollback(cp)
            except NMError:
                pass
        journal.log("change " + what, before.id, "failed", e.message)
        raise
    pend = Pending(profile_path, before, backup, dev["path"] if dev else None, cp, active, what)
    pend.note = why
    journal.log("change " + what, before.id, how, ("checkpoint" if cp else ("own backup: " + why if active else "")))
    return pend


SECRET_SETTINGS = ("802-11-wireless-security", "802-1x", "vpn", "wireguard", "gsm", "cdma", "pppoe")


def keep(client, pend):
    if pend.checkpoint:
        try:
            client.checkpoint_destroy(pend.checkpoint)
        except NMError as e:
            if e.kind == "Refused":
                raise
            # gone already (NM rolled back by itself after a long wait): say so
            pend.done = "reverted"
            journal.log("keep", pend.before.id, "too late", e.message)
            return False
    pend.done = "kept"
    if hasattr(pend, "in_memory"):
        pend.in_memory = {}           # kept: the passwords held for a revert are dropped
    journal.log("keep", pend.before.id, "kept")
    return True


def revert(client, pend):
    if pend.done:
        return pend.done == "reverted"
    if pend.checkpoint:
        try:
            client.checkpoint_rollback(pend.checkpoint)
            pend.done = "reverted"
            journal.log("revert", pend.before.id, "rolled back")
            return True
        except NMError as e:
            if e.kind == "Refused":
                raise
            journal.log("revert", pend.before.id, "checkpoint gone, own copy", e.message)
    client.update_profile(pend.profile_path, pend.before.raw)
    if pend.active and pend.device:
        _reactivate(client, pend.profile_path, pend.device)
    pend.done = "reverted"
    journal.log("revert", pend.before.id, "own copy back")
    return True


def restore_backup(client, profile_path, backup_path):
    """Put an older saved copy back (the Properties dialog's "Restore previous settings")."""
    old = journal.load_backup(backup_path, profile_path)
    cur = client.profile(profile_path)
    journal.save_backup(cur)
    client.update_profile(profile_path, old.raw)
    journal.log("restore", cur.id, "restored", backup_path.rsplit("/", 1)[-1])


# ---- devices
def disable_device(client, snap, dev_path, keep_seconds=KEEP_SECONDS):
    """Disable = no automatic connection + disconnect (NM keeps managing it; Enable undoes both).
    On the device of the primary connection this is a Pending (checkpoint) like a settings change."""
    dev = next((d for d in snap["devices"] if d["path"] == dev_path), None)
    if dev is None:
        raise NMError("Invalid", "the adapter is gone")
    cp, why = (None, "")
    if dev.get("primary"):
        cp, why = _checkpoint(client, [dev_path], keep_seconds)
    client.set_autoconnect(dev_path, False)
    if dev["state"] > K.DISCONNECTED or dev.get("active"):
        try:
            client.disconnect(dev_path)
        except NMError as e:
            if e.kind in ("Refused", "Denied"):
                raise
    journal.log("disable", dev["iface"], "disabled", "checkpoint" if cp else why)
    if dev.get("primary"):
        p = Pending(dev.get("connection"), _dummy(dev), None, dev_path, cp, True, "disable")
        p.note = why
        p.reenable = True
        return p
    return None


def _dummy(dev):
    return Profile(dev.get("connection"), {"connection": {}}) if not dev.get("connection") else _Named(dev)


class _Named(Profile):
    def __init__(self, dev):
        Profile.__init__(self, dev.get("connection"), {})
        self._id = dev.get("connection_id") or dev["iface"]

    @property
    def id(self):
        return self._id


def enable_device(client, snap, dev_path):
    dev = next((d for d in snap["devices"] if d["path"] == dev_path), None)
    if dev is None:
        raise NMError("Invalid", "the adapter is gone")
    client.set_autoconnect(dev_path, True)
    try:
        client.activate(K.NO_PATH, dev_path)        # NM picks the best profile for the device
    except NMError as e:
        if e.kind in ("Refused", "Denied"):
            raise
    journal.log("enable", dev["iface"], "enabled")


def revert_disable(client, pend):
    """Revert of a Pending from disable_device: rollback, or Enable by hand."""
    if pend.checkpoint:
        try:
            client.checkpoint_rollback(pend.checkpoint)
            pend.done = "reverted"
            journal.log("revert", pend.before.id, "rolled back")
            return True
        except NMError as e:
            if e.kind == "Refused":
                raise
    client.set_autoconnect(pend.device, True)
    if pend.profile_path:
        client.activate(pend.profile_path, pend.device)
    pend.done = "reverted"
    journal.log("revert", pend.before.id, "enabled again")
    return True


def connect(client, profile_path, dev_path=K.NO_PATH, specific=K.NO_PATH):
    a = client.activate(profile_path, dev_path, specific)
    journal.log("connect", profile_path.rsplit("/", 1)[-1], "started")
    return a


def disconnect(client, snap, dev_path):
    dev = next((d for d in snap["devices"] if d["path"] == dev_path), None)
    if dev and dev.get("active"):
        client.deactivate(dev["active"])
    else:
        client.disconnect(dev_path)
    journal.log("disconnect", dev["iface"] if dev else dev_path, "done")


def rename(client, profile_path, new_name):
    new_name = (new_name or "").strip()
    if not new_name:
        raise NMError("Invalid", "A connection needs a name.")
    if len(new_name) > 255:
        raise NMError("Invalid", "The name is too long.")
    p = client.profile(profile_path)
    journal.save_backup(p)
    client.update_profile(profile_path, p.changed({"connection": {"id": new_name}}))
    journal.log("rename", p.id, "renamed", new_name)


def set_metered(client, profile_path, on):
    p = client.profile(profile_path)
    client.update_profile(profile_path, p.changed({"connection": {"metered": K.METERED_YES if on else K.METERED_NO}}))
    journal.log("metered", p.id, "on" if on else "off")


def set_profile_autoconnect(client, profile_path, on):
    p = client.profile(profile_path)
    client.update_profile(profile_path, p.changed({"connection": {"autoconnect": bool(on)}}))
    journal.log("auto-connect", p.id, "on" if on else "off")


# ---- Wi-Fi
def set_wifi_powersave(client, profile_path, value):
    """802-11-wireless.powersave of one Wi-Fi profile (0 default, 1 ignore, 2 off, 3 on), saved to disk through
    Update2 (NetworkManager asks polkit). It applies when the network next connects: NetworkManager cannot
    reapply a Wi-Fi setting to a connection in use, so nothing is cut now. A copy without secrets is kept first."""
    if value not in wifi.POWERSAVE_WORDS:
        raise NMError("Invalid", "Wi-Fi power saving is default, ignore, off or on.")
    p = client.profile(profile_path)
    if p.type != "802-11-wireless":
        raise NMError("Invalid", "Power saving is a Wi-Fi setting; \"%s\" is not a Wi-Fi connection." % p.id)
    if int(p.get("802-11-wireless", "powersave", 0) or 0) == value:
        return False
    journal.save_backup(p)
    client.update_profile(profile_path, p.changed({"802-11-wireless": {"powersave": value}}))
    journal.log("wifi power saving", p.id, wifi.powersave_word(value))
    return True


def wifi_connect(client, snap, dev_path, ssid, security, key="", autoconnect=True, hidden=False, ap_path=None):
    """A saved profile for SSID is used as it is; else a new one is added and activated. Returns
    {"active": path, "profile": path, "new": bool}. The key is never logged."""
    if security in ("wpa-eap",):
        raise NMError("Invalid", wifi.check_key(security, key))
    saved = next((p for p in snap["profiles"] if p.get("kind") == "wifi" and p.get("ssid") == ssid), None)
    if saved and not key:
        a = client.activate(saved["path"], dev_path, ap_path or K.NO_PATH)
        journal.log("wifi connect", ssid, "saved profile")
        return {"active": a, "profile": saved["path"], "new": False}
    if wifi.needs_key(security):
        bad = wifi.check_key(security, key)
        if bad:
            raise NMError("Invalid", bad)
    if saved:
        p = client.profile(saved["path"])
        sec = wifi.new_profile(ssid, security, key)["802-11-wireless-security"]
        client.update_profile(saved["path"], p.changed({"802-11-wireless-security": sec,
                                                         "connection": {"autoconnect": bool(autoconnect)}}))
        a = client.activate(saved["path"], dev_path, ap_path or K.NO_PATH)
        journal.log("wifi connect", ssid, "saved profile, new key")
        return {"active": a, "profile": saved["path"], "new": False}
    raw = Profile.from_plain(wifi.new_profile(ssid, security, key, autoconnect, hidden)).raw
    prof, a = client.add_and_activate(raw, dev_path, ap_path or K.NO_PATH)
    journal.log("wifi connect", ssid, "new profile")
    return {"active": a, "profile": prof, "new": True}


def wifi_forget(client, profile_path):
    p = client.profile(profile_path)
    journal.save_backup(p)
    client.delete_profile(profile_path)
    journal.log("wifi forget", p.id, "deleted")


def wifi_password(client, profile_path):
    """Return {"ssid", "security", "password", "hidden", "qr"} for a saved Wi-Fi profile.
    Refused in agent sessions / non-test harnesses; calls GetSecrets with interactive polkit
    authorization and never logs the password."""
    why = gate.gate()
    if why:
        raise NMError("Refused", why)
    prof = client.profile(profile_path)
    if prof.type != "802-11-wireless":
        raise NMError("Invalid", "\"%s\" is not a Wi-Fi connection." % prof.id)
    ssid = model.ssid_text(prof.get("802-11-wireless", "ssid", b""))
    hidden = bool(prof.get("802-11-wireless", "hidden", False))
    km = prof.get("802-11-wireless-security", "key-mgmt", "") or ""
    if km in ("wpa-eap", "ieee8021x"):
        raise NMError("Invalid", "Enterprise Wi-Fi (802.1X) passwords cannot be shown or shared as a QR code.")
    if not km or km == "owe":
        journal.log("wifi password", prof.id, "viewed (open)")
        return {"ssid": ssid, "security": "nopass", "password": "", "hidden": hidden,
                "qr": wifi.qr_payload(ssid, "nopass", "", hidden)}
    key_name = "wep-key0" if km == "none" else "psk"
    flags_name = "wep-key-flags" if km == "none" else "psk-flags"
    qr_sec = "WEP" if km == "none" else "WPA"
    sec = client.secrets(profile_path, "802-11-wireless-security", interactive=True)
    pw_var = (sec.get("802-11-wireless-security") or {}).get(key_name)
    from .nm import plain
    pw = str(plain(pw_var) or "") if pw_var is not None else ""
    if not pw:
        flags = int(prof.get("802-11-wireless-security", flags_name, 0) or 0)
        from . import keyring
        if (flags & 1) and (not gate.in_harness() or keyring.test_bus_ok()):
            pw = keyring.Keyring().lookup(prof.uuid, "802-11-wireless-security", key_name) or ""
    if not pw:
        raise NMError("Failed", "The Wi-Fi password is not saved or could not be read.")
    journal.log("wifi password", prof.id, "viewed")
    return {"ssid": ssid, "security": qr_sec, "password": pw, "hidden": hidden,
            "qr": wifi.qr_payload(ssid, qr_sec, pw, hidden)}


class RadioSwitches:
    """NetworkManager's radio switches (Wi-Fi, mobile broadband) for nfua_common.airplane, over this program's own
    D-Bus client: the gate, polkit and the test bus stay in charge, nmcli is never run."""
    PROPS = {"wifi": "WirelessEnabled", "wwan": "WwanEnabled"}

    def __init__(self, client):
        self.client = client

    def get(self, kind):
        try:
            return "enabled" if self.client.prop(K.ROOT, K.IFACE, self.PROPS[kind]) else "disabled"
        except NMError:
            return None

    def set(self, kind, on):
        try:
            self.client.set_radio(self.PROPS[kind], bool(on))
        except NMError as e:
            if kind == "wifi" or e.kind in ("Refused", "Denied"):
                raise
            return False             # no mobile broadband here: nothing to switch
        return True

    def all(self, on):
        self.set("wifi", on)
        self.set("wwan", on)
        return True


class SnapSwitches:
    """The same switches as a snapshot (model.snapshot) has them, for reading only."""

    def __init__(self, snap):
        self.snap = snap

    def get(self, kind):
        d = self.snap.get({"wifi": "wireless", "wwan": "wwan"}[kind]) or {}
        return None if "enabled" not in d else ("enabled" if d["enabled"] else "disabled")


def _sysfs():
    """The /sys folder for the kernel's radios: the stand-in of a test ($NFUA_NETWORK_SYSFS), else the library's."""
    return linkinfo.sysfs_root() or None


def set_airplane(client, on, run=None):
    """Airplane mode = the shell's one Airplane mode (nfua_common.airplane, shared with the Action Center and the
    taskbar): the radios' state is saved, then the kernel's radios (Wi-Fi, Bluetooth, mobile broadband: rfkill)
    AND NetworkManager's switches go off; off brings back only what was on. RUN: a stand-in command runner (tests)."""
    why = gate.gate()
    if why:
        raise NMError("Refused", why)
    from nfua_common import airplane
    r = airplane.set_mode(bool(on), sysfs=_sysfs(), run=run, nm=RadioSwitches(client))
    journal.log("airplane mode", "radios", "on" if on else "off")
    return r


def set_wifi(client, on):
    client.set_radio("WirelessEnabled", bool(on))
    journal.log("wi-fi", "radio", "on" if on else "off")


def set_radio(client, which, on):
    """One of NetworkManager's two radio switches (Airplane mode page), journaled like the others."""
    client.set_radio(which, bool(on))
    journal.log("wi-fi" if which == "WirelessEnabled" else "mobile broadband", "radio", "on" if on else "off")


def radio_tier(snap, which, on):
    """Red when switching OFF the radio that carries this computer's connection (the primary device is Wi-Fi
    for WirelessEnabled, a modem for WwanEnabled): it goes offline."""
    if on:
        return "none", ""
    kinds = ("wifi",) if which == "WirelessEnabled" else ("modem",)
    prim = next((d for d in snap["devices"] if d.get("primary")), None)
    if prim and prim["kind"] in kinds:
        return "red", ("Turning off %s cuts this computer's connection \"%s\": it goes offline until the switch is "
                       "turned on again." % (model.kind_word(prim["kind"]), prim.get("connection_id")))
    return "none", ""


def airplane_on(snap):
    """On when every kernel radio is soft-blocked; on a PC without kernel radios: both NetworkManager switches off
    (nfua_common.airplane.state)."""
    from nfua_common import airplane
    return bool(airplane.state(_sysfs(), nm=SnapSwitches(snap)))


def airplane_tier(snap):
    prim = next((d for d in snap["devices"] if d.get("primary")), None)
    if prim and prim["kind"] in ("wifi", "modem", "bluetooth"):
        return "red", ("Airplane mode turns off %s, which carries this computer's connection \"%s\": it goes offline "
                       "until airplane mode is turned off again." % (model.kind_word(prim["kind"]), prim.get("connection_id")))
    return "none", ""


def disable_tier(dev):
    if dev.get("primary"):
        return "red", ("\"%s\" carries this computer's network connection. Disabling it cuts the connection: other "
                       "computers, shared folders and the Internet stop answering until it is enabled again. "
                       "You get 30 seconds to keep it disabled; without an answer it comes back on."
                       % (dev.get("connection_id") or dev["iface"]))
    if dev.get("active"):
        return "yellow", "\"%s\" is connected; disabling it ends that connection." % (dev.get("connection_id") or dev["iface"])
    return "none", ""


# ---- network reset
RESET_SECONDS = 60
RESET_WORD = "RESET"


def reset_plan(snap):
    """What a reset does, in plain items: (profiles to delete, adapters that get a fresh profile, other steps)."""
    gone = [p for p in snap["profiles"] if p["kind"] != "loopback" and p["interface"] != "lo"]
    eth = [d for d in snap["devices"] if d["kind"] == "ethernet" and d["managed"]]
    rk = rfkill_plan()
    steps = ["every saved connection is deleted (%d), Wi-Fi keys included" % len(gone),
             "each Ethernet adapter gets a fresh automatic (DHCP) connection (%d)" % len(eth),
             "Wi-Fi and mobile broadband are turned on (airplane mode off)",
             rfkill_step(rk),
             "every adapter connects automatically again (Disable is undone)",
             "the proxy is turned off"]
    if rk["hard"]:
        steps.insert(3, "a hardware switch keeps %s off: the reset leaves that alone (turn it on at the computer)"
                     % ", ".join(radio_label(r) for r in rk["hard"]))
    pw = [p["id"] for p in gone if p.get("needs_secret")]
    return {"delete": gone, "fresh": eth, "steps": steps, "passwords": pw, "rfkill": rk}


# ---- the kernel's radio blocks (rfkill) at a reset: soft blocks are cleared, hard blocks never touched
RADIO_WORDS = {"wlan": "Wi-Fi", "bluetooth": "Bluetooth", "wwan": "mobile broadband", "gps": "GPS", "fm": "FM",
               "nfc": "NFC", "uwb": "UWB", "wimax": "WiMAX"}


def radio_label(r):
    """"Bluetooth hci0": the kind of a kernel radio and its name."""
    word = RADIO_WORDS.get(r.get("type"), r.get("type") or "radio")
    return ("%s %s" % (word, r["name"])) if r.get("name") else word


def _radio_row(r):
    return {"idx": r["idx"], "type": r["type"], "name": r["name"]}


def rfkill_plan(sysfs=None):
    """The kernel's radios at a reset (nfua_common.airplane.radios, read only): {"unblock": radios with a SOFT block
    (airplane mode, `rfkill block` by hand) that the reset turns back on, "hard": radios a hardware switch keeps
    off (a hard block: software cannot lift it, the reset never tries)}, each {"idx", "type", "name"}."""
    from nfua_common import airplane
    rs = airplane.radios(sysfs or _sysfs())
    return {"unblock": [_radio_row(r) for r in rs if r["soft"]], "hard": [_radio_row(r) for r in rs if r["hard"]]}


def rfkill_step(rk):
    """The reset plan's sentence about the kernel's radio blocks."""
    if not rk["unblock"]:
        return ("no kernel radio is blocked (rfkill): nothing to unblock; the shell's airplane snapshot is dropped")
    return ("the kernel's radio blocks are cleared (rfkill unblock, soft blocks only): %s; the shell's airplane "
            "snapshot is dropped" % ", ".join(radio_label(r) for r in rk["unblock"]))


def clear_soft_blocks(run=None, sysfs=None):
    """The reset's rfkill step: `rfkill unblock <index>` for each radio with a SOFT block only (the library's
    runner: inside a test harness it never starts the system's rfkill), then the shell's airplane snapshot is
    dropped (after a reset airplane mode is off; an old snapshot would make a later Airplane mode off "restore" a
    state from before the reset). A HARD block (a hardware switch) is never touched: it is reported. Never raises.
    Returns {"unblocked": [index], "failed": [index], "hard": [{"idx", "type", "name"}], "snapshot_dropped": bool}."""
    from nfua_common import airplane
    run = run or airplane.default_run
    rk = rfkill_plan(sysfs)
    out = {"unblocked": [], "failed": [], "hard": rk["hard"], "snapshot_dropped": False}
    for r in rk["unblock"]:
        try:
            ok = run(["rfkill", "unblock", str(r["idx"])], 5)[0] == 0
        except Exception:                                    # noqa: BLE001  (a reset never stops here)
            ok = False
        out["unblocked" if ok else "failed"].append(r["idx"])
    try:
        airplane.adopt()                                     # an app's older snapshot first (the library's rule)
    except Exception:                                        # noqa: BLE001
        pass
    try:
        os.unlink(airplane.snapshot_path())
        out["snapshot_dropped"] = True
    except OSError:
        pass
    return out


def _airplane_before():
    """What the reset's rfkill step changes, for its backup: the soft-blocked / hard-blocked radios and the shell's
    airplane snapshot (None: there was none)."""
    from nfua_common import airplane
    rk = rfkill_plan()
    try:
        airplane.adopt()
    except Exception:                                        # noqa: BLE001
        pass
    return {"soft": rk["unblock"], "hard": rk["hard"], "snapshot": airplane.load()}


def restore_soft_blocks(before, run=None, sysfs=None):
    """Revert / restore of the rfkill step: `rfkill block <index>` again for the radios that had a soft block
    before the reset and have none now (found by index + kind + name, else by kind + name: a replugged adapter), and
    the shell's airplane snapshot of that moment back when none is saved now. Returns the indexes blocked again."""
    if not isinstance(before, dict):
        return []
    from nfua_common import airplane
    run = run or airplane.default_run
    now = airplane.radios(sysfs or _sysfs())
    blocked = []
    for r in before.get("soft") or []:
        if not isinstance(r, dict):
            continue
        same = [c for c in now if (c["idx"], c["type"], c["name"]) == (r.get("idx"), r.get("type"), r.get("name"))] or \
            [c for c in now if (c["type"], c["name"]) == (r.get("type"), r.get("name"))]
        for c in same:
            if c["soft"] or c["idx"] in blocked:
                continue
            try:
                if run(["rfkill", "block", str(c["idx"])], 5)[0] == 0:
                    blocked.append(c["idx"])
            except Exception:                                # noqa: BLE001
                pass
    snap = before.get("snapshot")
    p = airplane.snapshot_path()
    if isinstance(snap, dict) and not os.path.exists(p):
        try:
            os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
            tmp = "%s.%d.tmp" % (p, os.getpid())
            with open(tmp, "w") as f:
                json.dump(snap, f)
            os.replace(tmp, p)
        except OSError:
            pass
    return blocked


def passwords_text(names):
    """The plain sentence about passwords (reset dialog, restore, --plan reset)."""
    if not names:
        return "No saved connection needs a password, so nothing has to be typed in again."
    return ("Passwords will be asked again for: %s. Passwords and keys are never kept in the saved copy, so a later "
            "restore brings these connections back without them as well." % ", ".join(names))


def backup_passwords(folder):
    """The names in a reset backup that come back without their password (None: an older copy that did not say)."""
    try:
        with open(os.path.join(folder, "manifest.json")) as f:
            man = json.load(f)
    except (OSError, ValueError):
        return None
    if not man["profiles"] or "needs_secret" not in man["profiles"][0]:
        return None
    return [p["id"] for p in man["profiles"] if p.get("needs_secret")]


class ResetPending(Pending):
    """A reset waiting for Keep / Revert (revert_reset puts every profile back)."""
    rfkill = None                # clear_soft_blocks()'s result: radios unblocked, failed, kept off by a hardware switch

    def as_dict(self):
        return dict(Pending.as_dict(self), rfkill=self.rfkill)


def network_reset(client, snap, keep_seconds=RESET_SECONDS, run=None):
    """Back everything up, make a rollback point, then put the network settings back to a fresh install's.
    Returns a ResetPending for the keep-or-revert countdown (Revert puts every profile back); its `rfkill` says
    which kernel radios were unblocked and which a hardware switch keeps off. RUN: a stand-in command runner
    for rfkill (tests)."""
    from . import proxy
    plan = reset_plan(snap)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = os.path.join(journal.folder(create=True), "backup", "reset-" + stamp)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    manifest = {"time": time.time(), "profiles": [], "radios": {"WirelessEnabled": snap["wireless"]["enabled"],
                                                              "WwanEnabled": snap["wwan"]["enabled"]},
                "autoconnect": {d["path"]: d["autoconnect"] for d in snap["devices"] if d["managed"]},
                "active": {d["path"]: d.get("uuid") for d in snap["devices"] if d.get("connection") and d.get("uuid")
                           and d["kind"] != "loopback"},
                "rfkill": _airplane_before()}
    in_memory = {}             # uuid -> full profile WITH its secrets, for a revert during the countdown only
    for p in plan["delete"]:
        full = client.profile(p["path"])
        if p.get("needs_secret"):
            raw = {sec: dict(keys) for sec, keys in full.raw.items()}
            for sec in SECRET_SETTINGS:
                if sec in raw:
                    try:
                        for s2, keys in client.secrets(p["path"], sec).items():
                            raw.setdefault(s2, {}).update(keys)
                    except NMError as e:
                        if e.kind == "Refused":
                            raise
            in_memory[full.uuid] = raw
        prof = full.without_secrets()
        name = "%s.gvariant" % (prof.uuid or p["path"].rsplit("/", 1)[-1])
        with open(os.path.join(folder, name), "w") as f:
            f.write(prof.text() + "\n")
        os.chmod(os.path.join(folder, name), 0o600)
        manifest["profiles"].append({"uuid": prof.uuid, "id": prof.id, "file": name, "path": p["path"],
                                     "needs_secret": bool(p.get("needs_secret"))})
    try:
        manifest["proxy_backup"] = proxy.save_backup("proxy-before-reset") if proxy.available() else None
    except Exception:
        manifest["proxy_backup"] = None
    with open(os.path.join(folder, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    devs = [d["path"] for d in snap["devices"] if d["managed"] and d["kind"] not in ("loopback",)]
    cp, why = (None, "")
    if devs:
        try:
            cp = client.checkpoint_create(devs, keep_seconds + MARGIN, K.CP_DELETE_NEW_CONNECTIONS)
        except NMError as e:
            if e.kind == "Refused":
                raise
            why = "no permission for an automatic rollback (password not given)" if e.kind == "Denied" else e.message
    created = []
    try:
        try:
            proxy.write({"mode": "none", "host": "", "port": 8080, "script": "", "bypass": [], "bypass_local": False})
        except proxy.ProxyError:
            pass
        for which in ("WirelessEnabled", "WwanEnabled"):
            try:
                client.set_radio(which, True)
            except NMError as e:
                if e.kind == "Refused":
                    raise
        rk = clear_soft_blocks(run)                  # the kernel's soft blocks too (airplane mode), hard ones never
        for p in plan["delete"]:
            try:
                client.delete_profile(p["path"])
            except NMError as e:
                if e.kind in ("Refused", "Denied"):
                    raise
        for d in snap["devices"]:
            if d["managed"] and not d["autoconnect"]:
                client.set_autoconnect(d["path"], True)
        for n, d in enumerate(plan["fresh"], 1):
            raw = Profile.from_plain({
                "connection": {"id": "Wired connection %d" % n, "uuid": str(uuid.uuid4()), "type": "802-3-ethernet",
                               "interface-name": d["iface"], "autoconnect": True},
                "802-3-ethernet": {}, "ipv4": {"method": "auto"}, "ipv6": {"method": "auto"}}).raw
            if d.get("carrier"):
                path, _a = client.add_and_activate(raw, d["path"])
            else:
                path = client.add_profile(raw)
            created.append(path)
    except NMError as e:
        journal.log("network reset", "all", "failed", e.message)
        pend = ResetPending(None, None, folder, None, cp, True, "reset")
        pend.created, pend.manifest, pend.in_memory, pend.run = created, manifest, in_memory, run
        revert_reset(client, pend)
        raise
    journal.log("network reset", "all", "done", "checkpoint" if cp else ("own backup: " + why))
    if rk["unblocked"] or rk["failed"] or rk["hard"]:
        journal.log("network reset", "radios", "unblocked %s" % (",".join(map(str, rk["unblocked"])) or "none"),
                    "; ".join(x for x in (
                        "could not unblock %s" % ",".join(map(str, rk["failed"])) if rk["failed"] else "",
                        "hardware switch off: %s" % ", ".join(radio_label(r) for r in rk["hard"]) if rk["hard"] else "")
                        if x))
    pend = ResetPending(None, _Named({"iface": "network settings", "connection_id": "every connection"}), folder, None,
                        cp, True, "reset")
    pend.created, pend.manifest, pend.note = created, manifest, why
    pend.in_memory, pend.rfkill, pend.run = in_memory, rk, run
    return pend


def restore_reset_backup(client, folder, created=(), full=None, run=None):
    """Add every profile of a reset backup that is not there (by uuid); delete CREATED (the fresh profiles of the
    reset) when given. FULL ({uuid: raw with secrets}, kept in memory during the countdown) is used instead of the
    saved copy where it has the profile. The kernel's radios that had a soft block before the reset get it back
    (RUN: a stand-in runner for rfkill, tests). Returns the number of profiles added back."""
    from .nm import parse_profile_text
    with open(os.path.join(folder, "manifest.json")) as f:
        man = json.load(f)
    for path in created:
        try:
            client.delete_profile(path)
        except NMError as e:
            if e.kind == "Refused":
                raise
    have = {}
    for path in client.profiles():
        try:
            have[client.profile(path).uuid] = path
        except NMError:
            pass
    added = 0
    for p in man["profiles"]:
        uid = p["uuid"]
        if uid in have:
            if full and uid in full:
                client.update_profile(have[uid], full[uid])
            continue
        if full and uid in full:
            client.add_profile(full[uid])
            added += 1
            continue
        with open(os.path.join(folder, p["file"])) as f:
            prof = parse_profile_text(f.read())
        client.add_profile(prof.raw)
        added += 1
    for which, on in man.get("radios", {}).items():
        try:
            client.set_radio(which, on)
        except NMError as e:
            if e.kind == "Refused":
                raise
    restore_soft_blocks(man.get("rfkill"), run)
    for dev, on in man.get("autoconnect", {}).items():
        try:
            client.set_autoconnect(dev, on)
        except NMError as e:
            if e.kind == "Refused":
                raise
    for dev, uid in man.get("active", {}).items():          # what was connected before connects again
        try:
            if client.prop(dev, K.I_DEVICE, "State") < K.PREPARE:
                client.activate(client.profile_by_uuid(uid), dev)
        except NMError as e:
            if e.kind == "Refused":
                raise
    if man.get("proxy_backup"):
        from . import proxy
        try:
            proxy.undo(man["proxy_backup"])
        except (proxy.ProxyError, OSError):
            pass
    journal.log("network reset", "restore", "added %d" % added, folder.rsplit("/", 1)[-1])
    return added


def revert_reset(client, pend):
    if pend.done:
        return pend.done == "reverted"
    if pend.checkpoint:
        try:
            client.checkpoint_rollback(pend.checkpoint)
            pend.created = [p for p in pend.created if p in client.profiles()]
        except NMError as e:
            if e.kind == "Refused":
                raise
    restore_reset_backup(client, pend.backup, pend.created, getattr(pend, "in_memory", None), getattr(pend, "run", None))
    pend.in_memory = {}
    pend.done = "reverted"
    journal.log("revert", "network reset", "settings back")
    return True


def reset_backups():
    d = os.path.join(journal.folder(), "backup")
    try:
        names = [n for n in os.listdir(d) if n.startswith("reset-") and os.path.isfile(os.path.join(d, n, "manifest.json"))]
    except OSError:
        return []
    return sorted([(os.path.join(d, n), os.path.getmtime(os.path.join(d, n))) for n in names], key=lambda x: -x[1])


def revert_for(pend):
    """The revert function of a pending change."""
    if isinstance(pend, ResetPending):
        return revert_reset
    if getattr(pend, "what", "") == "hotspot":
        return revert_hotspot
    if getattr(pend, "reenable", False):
        return revert_disable
    return revert


# ---- VPN
def unique_name(snap, name):
    have = {p["id"] for p in snap["profiles"]}
    if name not in have:
        return name
    n = 2
    while "%s %d" % (name, n) in have:
        n += 1
    return "%s %d" % (name, n)


def vpn_dns_leak_changes(profile, on):
    """Profile changes enabling/disabling DNS leak protection (`dns-priority=-50` and `~.` search domain)."""
    ch = {}
    for fam in ("ipv4", "ipv6"):
        method = profile.get(fam, "method", "auto") or "auto"
        if fam == "ipv6" and method in ("disabled", "ignore"):
            continue
        searches = [str(x) for x in (profile.get(fam, "dns-search", []) or [])]
        if on:
            if "~." not in searches:
                searches.append("~.")
            ch[fam] = {"dns-priority": -50, "dns-search": searches}
        else:
            searches = [x for x in searches if x != "~."]
            ch[fam] = {"dns-priority": 0, "dns-search": searches}
    return ch


def vpn_allow_lan_changes(profile, on):
    """Profile changes storing whether LAN / SMB / printers stay reachable alongside the VPN."""
    data = dict(profile.get("user", "data", {}) or {})
    data["nfua.allow-lan"] = "1" if on else "0"
    return {"user": {"data": data}}


def vpn_prepare(snap, profile, name=None, username=None, password=None, store="system",
                dns_leak=None, allow_lan=True, autoconnect=False):
    """The raw profile to add: the imported one with its name (made unique), the user name, and a password
    given in the dialog saved by NetworkManager (password-flags 0), the way `nmcli connection import` keeps a
    password it is given. Without a password the importer's own flags stay (agent-owned = asked at connect)."""
    from . import vpnimport
    ch = {"connection": {"id": unique_name(snap, (name or profile.id or "VPN").strip()),
                         "autoconnect": bool(autoconnect)}}
    if profile.type == "vpn":
        data = dict(profile.get("vpn", "data", {}) or {})
        secrets = dict(profile.get("vpn", "secrets", {}) or {})
        if username:
            data["username"] = username
        if store == "ask":
            data["password-flags"] = "2"              # not saved: the password agent asks at every connect
            secrets.pop("password", None)
        elif password and store == "keyring":
            data["password-flags"] = "1"              # agent-owned: NM hands it to the agent's keyring (SaveSecrets)
            secrets["password"] = password
        elif password:
            data["password-flags"] = "0"
            secrets["password"] = password
        ch["vpn"] = {"data": data, "secrets": secrets}
    if dns_leak is None:
        dns_leak = bool(vpnimport.summary(profile).get("full_tunnel"))
    ch.update(vpn_dns_leak_changes(profile, bool(dns_leak)))
    ch.update(vpn_allow_lan_changes(profile, bool(allow_lan)))
    return Profile(None, profile.changed(ch))


def vpn_add(client, snap, profile, name=None, username=None, password=None, store="system",
            dns_leak=None, allow_lan=True, autoconnect=False):
    p = vpn_prepare(snap, profile, name, username, password, store,
                    dns_leak=dns_leak, allow_lan=allow_lan, autoconnect=autoconnect)
    path = client.add_profile(p.raw)
    journal.save_backup(Profile(path, p.raw))           # without secrets
    journal.log("vpn import", p.id, "added", p.type)
    return path


def set_vpn_options(client, snap, profile_path, dns_leak=None, allow_lan=None, autoconnect=None):
    """Update DNS leak protection, Allow local network, or Auto-connect on a saved VPN profile."""
    p = client.profile(profile_path)
    if p.type not in ("vpn", "wireguard"):
        raise NMError("Invalid", "\"%s\" is not a VPN connection." % p.id)
    ch = {}
    if autoconnect is not None:
        ch.setdefault("connection", {})["autoconnect"] = bool(autoconnect)
    if dns_leak is not None:
        ch.update(vpn_dns_leak_changes(p, bool(dns_leak)))
    if allow_lan is not None:
        ch.update(vpn_allow_lan_changes(p, bool(allow_lan)))
    if not ch:
        return False
    journal.save_backup(p)
    client.update_profile(profile_path, p.changed(ch))
    parts = []
    if dns_leak is not None:
        parts.append("dns-leak=" + ("on" if dns_leak else "off"))
    if allow_lan is not None:
        parts.append("allow-lan=" + ("on" if allow_lan else "off"))
    if autoconnect is not None:
        parts.append("autoconnect=" + ("on" if autoconnect else "off"))
    journal.log("vpn options", p.id, "saved", ", ".join(parts))
    return True


FIREWALL_BUS = "io.github.nfuaos.Firewall1"
FIREWALL_OBJ = "/io/github/nfuaos/Firewall1"
FIREWALL_IFACE = FIREWALL_BUS


def kill_switch_available(client):
    try:
        return client.has_service(FIREWALL_BUS)
    except NMError:
        return False


def kill_switch_state(client):
    """Read VPN Kill Switch status from nfua-firewall's root service (read-only)."""
    off = {"available": False, "active": False, "allow_lan": True, "vpn_name": "", "interfaces": [], "endpoints": []}
    if not kill_switch_available(client):
        return off
    try:
        from gi.repository import GLib
        r = client.call_service(FIREWALL_BUS, FIREWALL_OBJ, FIREWALL_IFACE, "GetVpnKillSwitch", None, "(s)",
                                write=False)
        st = json.loads(r.unpack()[0])
        st["available"] = True
        return st
    except Exception:
        return off


def resolve_vpn_endpoints(endpoints):
    """Normalize VPN server endpoints to IP[:port][/proto] strings for nfua-firewall."""
    import ipaddress
    import socket
    out = []
    for raw in endpoints or ():
        s = str(raw or "").strip()
        if not s:
            continue
        proto = "any"
        if "/" in s:
            head, _, tail = s.rpartition("/")
            if tail.lower() in ("tcp", "udp", "any"):
                proto = tail.lower()
                s = head
        port = ""
        if s.startswith("["):
            host, sep, rest = s[1:].partition("]")
            if sep and rest.startswith(":"):
                port = rest[1:]
        elif s.count(":") == 1:
            host, _, port = s.partition(":")
        else:
            host = s
        try:
            ip = str(ipaddress.ip_address(host))
            addrs = [ip]
        except ValueError:
            try:
                infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
                addrs = []
                for fam, _st, _pr, _cn, sa in infos:
                    if fam in (socket.AF_INET, socket.AF_INET6) and sa[0] not in addrs:
                        addrs.append(sa[0])
            except OSError as e:
                raise NMError("Invalid", "Could not resolve VPN server \"%s\": %s" % (host, e))
            if not addrs:
                raise NMError("Invalid", "No IP address found for VPN server \"%s\"." % host)
        for a in addrs[:4]:
            fmt_a = ("[%s]" % a) if (":" in a and port) else a
            ep = "%s%s%s" % (fmt_a, (":" + port) if port else "", ("/" + proto) if proto != "any" else "")
            if ep not in out:
                out.append(ep)
    return out


def set_kill_switch(client, snap, on, profile=None, allow_lan=True):
    """Enable or disable the VPN Kill Switch via nfua-firewall's D-Bus root service (gated + polkit)."""
    why = gate.gate()
    if why:
        raise NMError("Refused", why)
    from gi.repository import GLib
    if on:
        ifaces = ["tun+", "wg+"]
        eps = []
        vpn_name = "VPN"
        if profile is not None:
            vpn_name = profile.get("id") or "VPN"
            if profile.get("interface"):
                ifaces.insert(0, profile["interface"])
            if profile.get("device_iface") and profile["device_iface"] not in ifaces:
                ifaces.insert(0, profile["device_iface"])
            eps = resolve_vpn_endpoints(profile.get("endpoints") or [])
        opts = {
            "vpn_name": GLib.Variant("s", vpn_name),
            "allow_lan": GLib.Variant("b", bool(allow_lan)),
            "interfaces": GLib.Variant("as", ifaces),
            "endpoints": GLib.Variant("as", eps),
        }
    else:
        vpn_name = "VPN"
        opts = {}
    try:
        client.call_service(FIREWALL_BUS, FIREWALL_OBJ, FIREWALL_IFACE, "SetVpnKillSwitch",
                            GLib.Variant("(ba{sv})", (bool(on), opts)), None, write=True, timeout=120000)
    except NMError:
        raise
    except GLib.Error as e:
        from .nm import Gio
        name = Gio.DBusError.get_remote_error(e) or ""
        Gio.DBusError.strip_remote_error(e)
        kind = ("Denied" if ("NotAuthorized" in name or "Dismissed" in name)
                else "Refused" if (any(s in name for s in ("AutomationSession", "AgentSession"))
                                   or name.rsplit(".", 1)[-1].endswith("Session"))
                else "Invalid" if "Invalid" in name
                else "NotRunning" if ("ServiceUnknown" in name or "NameHasNoOwner" in name)
                else "Failed")
        raise NMError(kind, e.message)
    journal.log("vpn kill switch", vpn_name, "on" if on else "off")
    return kill_switch_state(client)


def vpn_connect(client, profile_path):
    a = client.activate(profile_path, K.NO_PATH, K.NO_PATH)
    journal.log("vpn connect", profile_path.rsplit("/", 1)[-1], "started")
    return a


def vpn_disconnect(client, active_path):
    client.deactivate(active_path)
    journal.log("vpn disconnect", active_path.rsplit("/", 1)[-1], "done")


def vpn_tier(snap, prof):
    """Connecting: yellow when every Internet connection would go through the VPN."""
    if prof.get("kind") in ("vpn", "wireguard") and prof.get("full_tunnel"):
        return "yellow", ("While \"%s\" is connected, all Internet traffic of this computer goes through it. If the VPN "
                          "server does not answer, web pages stop loading until you disconnect it here." % prof["id"])
    return "none", ""


def agent_running():
    """True when this user's password agent answers and is registered with NetworkManager."""
    import json as _j
    from nfua_common import instance
    from . import APP
    r = instance.ask(instance.socket_path(APP + "-agent"), "STATUS", timeout=1.0)
    try:
        return bool(r and _j.loads(r).get("registered"))
    except ValueError:
        return False


# ---- mobile hotspot
def hotspot_device(snap):
    return next((d for d in snap["devices"] if d["kind"] == "wifi" and d["managed"]), None)


def hotspot_find(snap):
    return next((p for p in snap["profiles"] if p.get("kind") == "wifi" and p.get("hotspot")), None)


def hotspot_state(snap):
    """{"device", "profile", "on", "capable", "why", "share_from", "clients"} for the page and --list."""
    dev = hotspot_device(snap)
    prof = hotspot_find(snap)
    on = bool(dev and prof and dev.get("connection") == prof["path"] and dev["state"] == K.ACTIVATED)
    why = ""
    if dev is None:
        why = "This computer has no Wi-Fi adapter, so it cannot share its connection over Wi-Fi."
    elif not dev.get("ap_capable"):
        why = "This computer's Wi-Fi adapter cannot work as a hotspot (no access point mode)."
    elif not snap["wireless"]["enabled"]:
        why = "Wi-Fi is turned off (or airplane mode is on)."
    prim = next((d for d in snap["devices"] if d.get("primary") and (dev is None or d["path"] != dev["path"])), None)
    clients = linkinfo.hotspot_clients(dev["iface"]) if (dev and on) else []
    return {"device": dev, "profile": prof, "on": on, "capable": bool(dev and dev.get("ap_capable")), "why": why,
            "share_from": prim, "clients": clients}


def hotspot_tier(snap):
    st = hotspot_state(snap)
    dev = st["device"]
    if dev and dev.get("primary"):
        return "red", ("\"%s\" carries this computer's connection over the same Wi-Fi adapter. Turning the hotspot on "
                       "ends it, and other devices get no Internet through the hotspot either. You get 30 seconds to "
                       "keep it on; without an answer the Wi-Fi connection comes back." % dev.get("connection_id"))
    if not st["share_from"]:
        return "yellow", "This computer is not connected to the Internet now: devices can join the hotspot but get no Internet."
    return "none", ""


def hotspot_save(client, snap, name, password, band=""):
    """Create the hotspot profile, or change name / password / band of the existing one. Returns its path."""
    prof = hotspot_find(snap)
    keep_pw = prof is not None and (password is None or password == "")
    bad = wifi.check_hotspot(name, password, band, allow_empty_password=keep_pw)
    if bad:
        raise NMError("Invalid", bad[1])
    dev = hotspot_device(snap)
    if prof is None:
        raw = Profile.from_plain(wifi.hotspot_profile(name, password, band, dev["iface"] if dev else "")).raw
        path = client.add_profile(raw)
        journal.log("hotspot", name, "created")
        return path
    p = client.profile(prof["path"])
    journal.save_backup(p)
    ch = {"802-11-wireless": {"ssid": name.encode("utf-8"), "band": band if band else DELETE}}
    if not keep_pw:
        ch["802-11-wireless-security"] = {"psk": password, "psk-flags": 0}
    client.update_profile(prof["path"], p.changed(ch))
    journal.log("hotspot", name, "changed")
    return prof["path"]


def hotspot_password(client, snap):
    """The hotspot's key, read back from NetworkManager for the page (never logged)."""
    prof = hotspot_find(snap)
    if prof is None:
        return ""
    try:
        sec = client.secrets(prof["path"], "802-11-wireless-security")
    except NMError:
        return ""
    v = sec.get("802-11-wireless-security", {}).get("psk")
    from .nm import plain
    return plain(v) if v is not None else ""


def hotspot_on(client, snap, keep_seconds=KEEP_SECONDS):
    st = hotspot_state(snap)
    if not st["capable"] or st["why"]:
        raise NMError("Invalid", st["why"] or "No Wi-Fi adapter can be a hotspot here.")
    if st["profile"] is None:
        raise NMError("Invalid", "Set the hotspot's name and password first.")
    dev = st["device"]
    cp, why = (None, "")
    if dev.get("primary"):
        cp, why = _checkpoint(client, [dev["path"]], keep_seconds)
    try:
        client.activate(st["profile"]["path"], dev["path"])
    except NMError:
        if cp:
            try:
                client.checkpoint_rollback(cp)
            except NMError:
                pass
        raise
    journal.log("hotspot", st["profile"]["id"], "on", "checkpoint" if cp else "")
    if dev.get("primary"):
        p = Pending(st["profile"]["path"], _Named({"iface": dev["iface"], "connection_id": "the hotspot"}), None,
                    dev["path"], cp, True, "hotspot")
        p.note = why
        p.previous = dev.get("connection")
        return p
    return None


def revert_hotspot(client, pend):
    """Revert of hotspot_on on the adapter that carried the connection: rollback, else hotspot off + the old Wi-Fi."""
    if pend.done:
        return pend.done == "reverted"
    if pend.checkpoint:
        try:
            client.checkpoint_rollback(pend.checkpoint)
            pend.done = "reverted"
            journal.log("revert", "hotspot", "rolled back")
            return True
        except NMError as e:
            if e.kind == "Refused":
                raise
    if getattr(pend, "previous", None):
        client.activate(pend.previous, pend.device)
    pend.done = "reverted"
    journal.log("revert", "hotspot", "previous Wi-Fi back")
    return True


def hotspot_off(client, snap):
    st = hotspot_state(snap)
    if st["on"]:
        client.deactivate(st["device"]["active"])
        journal.log("hotspot", st["profile"]["id"], "off")
