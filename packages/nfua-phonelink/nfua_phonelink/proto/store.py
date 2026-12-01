"""What Phone Link keeps on disk (all in ONE folder, given by the caller):

    identity.json    our device id and the name phones see
    certificate.pem  our self-signed certificate (common name = device id)
    private.pem      its private key (0600)
    devices.json     paired devices: name, type, pinned certificate, protocol, last address (0600)

The folder is made 0700. Every write goes through a temp file + rename, mode 0600, and through
the test fence (safety.check_write).
"""
import json
import os
import socket
import time

from .. import safety
from . import certs, identity


def _write(path, data, mode=0o600):
    safety.check_write(path)
    if isinstance(data, (dict, list)):
        data = (json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + "\n").encode()
    elif isinstance(data, str):
        data = data.encode()
    tmp = "%s.tmp%d" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as e:
        return None, e


def default_name():
    return identity.filter_name(socket.gethostname()) or "NFUA PC"


class Store:
    def __init__(self, folder):
        self.folder = folder
        self.notes = []                 # what happened at load (shown in --status / the log)
        self.device_id = None
        self.name = None
        self.cert = None                # cryptography certificate
        self.cert_pem = None
        self.key_pem = None
        self.devices = {}
        self._forget_all_on_new_cert = False
        self._id_made_safe = False

    def path(self, name):
        return os.path.join(self.folder, name)

    # ---- load / create ----
    def load(self, create=True):
        """Read everything; with create=True make what is missing (our id, key, certificate)."""
        if create:
            safety.check_write(self.folder)
            os.makedirs(self.folder, mode=0o700, exist_ok=True)
        ident, err = _read_json(self.path("identity.json"))
        if err:
            self.notes.append("identity.json unreadable: a new identity is made")
        ident = ident if isinstance(ident, dict) else {}
        dev_id = ident.get("deviceId")
        name = ident.get("name")
        changed = False
        if not identity.valid_id(dev_id):
            if not create:
                return False
            dev_id, changed = identity.new_device_id(), True
        elif not identity.dns_safe(dev_id) and create:
            # An id from before 2026-11-20 ("_" in it): the iOS app sends our id as the TLS server
            # name and GnuTLS refuses "_" there. New id (same digits), so a new certificate too.
            new = dev_id.replace("_", "")
            dev_id = new if identity.dns_safe(new) else identity.new_device_id()
            changed = True
            self._id_made_safe = True
            self.notes.append("device id made DNS-safe (%s): paired phones must pair again" % dev_id)
        if not isinstance(name, str) or not identity.filter_name(name):
            name, changed = default_name(), True
        self.device_id, self.name = dev_id, identity.filter_name(name)
        if changed:
            _write(self.path("identity.json"), {"deviceId": self.device_id, "name": self.name})
        self._load_cert(create)
        self._load_devices()
        return True

    def _load_cert(self, create):
        why = None
        try:
            with open(self.path("certificate.pem"), "rb") as f:
                cert_pem = f.read()
            with open(self.path("private.pem"), "rb") as f:
                key_pem = f.read()
            cert = certs.load(cert_pem)
            if certs.common_name(cert) != self.device_id:
                why = "certificate name differs from the device id"
            elif not certs.valid_now(cert):
                why = "certificate expired"
            elif not certs.key_matches(cert, key_pem):
                why = "key does not match the certificate"
        except FileNotFoundError:
            why = "missing"
        except (OSError, ValueError) as e:
            why = "unreadable (%s)" % type(e).__name__
        if why is None:
            self.cert, self.cert_pem, self.key_pem = cert, cert_pem, key_pem
            return
        if not create:
            return
        if why != "missing":
            if not self._id_made_safe:          # that note already says it
                self.notes.append("own certificate %s: a new one is made; paired phones must pair again" % why)
            self._forget_all_on_new_cert = True
        cert_pem, key_pem = certs.make(self.device_id)
        _write(self.path("private.pem"), key_pem)
        _write(self.path("certificate.pem"), cert_pem)
        self.cert, self.cert_pem, self.key_pem = certs.load(cert_pem), cert_pem, key_pem

    def _load_devices(self):
        data, err = _read_json(self.path("devices.json"))
        if err:
            broken = self.path("devices.json.broken-%d" % int(time.time()))
            try:
                os.replace(safety.check_write(self.path("devices.json")), broken)
            except OSError:
                pass
            self.notes.append("devices.json unreadable: kept as %s, no paired devices" % os.path.basename(broken))
            data = None
        devs = (data or {}).get("devices") if isinstance(data, dict) else None
        self.devices = {}
        for dev_id, d in (devs or {}).items():
            if not identity.valid_id(dev_id) or not isinstance(d, dict):
                continue
            try:
                cert = certs.load(d.get("certificate", ""))
            except (ValueError, TypeError):
                self.notes.append("paired device %s: pinned certificate unreadable, dropped" % dev_id)
                continue
            if certs.common_name(cert) != dev_id:
                continue
            self.devices[dev_id] = {
                "name": identity.filter_name(d.get("name", "")) or dev_id[:8],
                "type": identity.device_type(d.get("type", "")),
                "certificate": certs.pem(cert),
                "protocol": d.get("protocol") if isinstance(d.get("protocol"), int) else 8,
                "address": d.get("address") if isinstance(d.get("address"), str) else None,
                "paired": d.get("paired") if isinstance(d.get("paired"), (int, float)) else 0,
            }
        if self._forget_all_on_new_cert and self.devices:
            self.devices = {}
            self.save_devices()

    # ---- changes ----
    def save_devices(self):
        _write(self.path("devices.json"), {"version": 1, "devices": self.devices})

    def set_name(self, name):
        name = identity.filter_name(name)
        if not name:
            raise ValueError("empty name")
        self.name = name
        _write(self.path("identity.json"), {"deviceId": self.device_id, "name": self.name})
        return name

    def is_trusted(self, dev_id):
        return dev_id in self.devices

    def pinned(self, dev_id):
        """DER of the pinned certificate, or None."""
        d = self.devices.get(dev_id)
        return certs.der(certs.load(d["certificate"])) if d else None

    def trust(self, peer, cert, address=None):
        self.devices[peer.id] = {"name": peer.name, "type": peer.type, "certificate": certs.pem(cert),
                                 "protocol": peer.protocol, "address": address, "paired": int(time.time())}
        self.save_devices()

    def update_seen(self, peer, address):
        d = self.devices.get(peer.id)
        if not d:
            return
        new = dict(d, name=peer.name or d["name"], type=peer.type, protocol=max(d["protocol"], peer.protocol),
                   address=address)
        if new != d:
            self.devices[peer.id] = new
            self.save_devices()

    def forget(self, dev_id):
        if self.devices.pop(dev_id, None) is not None:
            self.save_devices()
            return True
        return False
