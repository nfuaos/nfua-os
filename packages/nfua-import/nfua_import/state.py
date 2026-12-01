"""What was imported before (`~/.local/state/nfua/import/`):

* devices.json: per device id, its name, kind, the last import time and the files already
  imported from it ("rel\\tsize"), so "new since last import" survives renames of the phone and
  works for every device by its stable id.
* hashes.json: sha256 -> the imported copy's path and size, the first step of the duplicate check.

Written only by an import (the agent-session gate stops that), inside the test fence in a harness.
"""
import os
import time

from nfua_common import config, paths

from . import CFG_APP, safety


def folder():
    return paths.state_dir(CFG_APP)


def _p(name):
    return os.path.join(folder(), name)


def _read(name):
    d = config.read(_p(name))
    return d if isinstance(d, dict) else {}


def _write(name, data):
    p = _p(name)
    safety.check_write(p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    config.atomic_write(p, data, indent=None)


def key(rel, size):
    return "%s\t%d" % (rel, int(size or 0))


class State:
    def __init__(self):
        self.devices = _read("devices.json")
        self.hashes = _read("hashes.json")
        self.dirty = False

    def device(self, dev_id):
        return self.devices.get(dev_id) or {}

    def imported_keys(self, dev_id):
        return set(self.device(dev_id).get("imported") or [])

    def last_import(self, dev_id):
        return self.device(dev_id).get("last_import")

    def mark(self, dev, rel, size):
        d = self.devices.setdefault(dev["id"], {})
        d["name"], d["kind"] = dev.get("name", ""), dev.get("kind", "")
        lst = d.setdefault("imported", [])
        k = key(rel, size)
        if k not in lst:
            lst.append(k)
        self.dirty = True

    def finish(self, dev):
        d = self.devices.setdefault(dev["id"], {})
        d["name"], d["kind"] = dev.get("name", ""), dev.get("kind", "")
        d["last_import"] = time.time()
        d.setdefault("imported", [])
        self.dirty = True

    def known(self, digest, skip=()):
        """The path of an earlier copy with this content (still there, same size), or None."""
        e = self.hashes.get(digest)
        if not e:
            return None
        p, size = e.get("path"), e.get("size")
        if not p:
            return None
        rp = os.path.realpath(p)
        skip_real = {os.path.realpath(s) for s in skip if s}
        if rp in skip_real:
            return None
        try:
            if os.path.getsize(rp) == size:
                return rp
        except OSError:
            pass
        return None

    def add_hash(self, digest, path, size):
        self.hashes[digest] = {"path": os.path.realpath(path), "size": int(size)}
        self.dirty = True

    def save(self):
        if not self.dirty:
            return
        _write("devices.json", self.devices)
        _write("hashes.json", self.hashes)
        self.dirty = False

    def forget(self, dev_id):
        if self.devices.pop(dev_id, None) is not None:
            self.dirty = True
