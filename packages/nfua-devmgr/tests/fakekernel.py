"""A stand-in kernel for the helper's sysfs writes on the fake machine (tests/fixture.py): it
records every write (kernel-writes.jsonl in the root) and does what the kernel would do to the tree
(authorized, unbind / drivers_probe / bind, serio drvctl). Refuses any path outside the fake root."""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "service"))
import devservice as ds          # noqa: E402


class FakeKernel(ds.KernelWriter):
    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.log = os.path.join(self.root, "kernel-writes.jsonl")
        self.fail = set()                  # paths that should fail (tests)

    def _sys(self, *p):
        return os.path.join(self.root, "sys", *p)

    def writes(self):
        try:
            with open(self.log) as f:
                return [json.loads(x) for x in f if x.strip()]
        except OSError:
            return []

    def _relink(self, dev, bus, drv):
        link = os.path.join(dev, "driver")
        if os.path.lexists(link):
            os.unlink(link)
        os.symlink(self._sys("bus", bus, "drivers", drv), link)

    def write(self, path, value):
        real = os.path.realpath(path)
        if not real.startswith(self.root + os.sep):
            raise AssertionError("FakeKernel: a write outside the fake root: %s" % path)
        with open(self.log, "a") as f:
            f.write(json.dumps({"path": real[len(self.root):], "value": value}) + "\n")
        if real in self.fail or path in self.fail:
            raise ds.Failed("%s: Operation not permitted (stand-in)" % path)
        name = os.path.basename(real)
        folder = os.path.dirname(real)
        if name == "authorized":
            with open(real, "w") as f:
                f.write(value + "\n")
            return
        if name == "drvctl":
            if value == "none" and os.path.lexists(os.path.join(folder, "driver")):
                with open(os.path.join(folder, ".was-driver"), "w") as f:
                    f.write(os.path.basename(os.readlink(os.path.join(folder, "driver"))))
                os.unlink(os.path.join(folder, "driver"))
            elif value == "rescan" and os.path.exists(os.path.join(folder, ".was-driver")):
                self._relink(folder, "serio", open(os.path.join(folder, ".was-driver")).read())
            return
        if name in ("unbind", "bind"):
            drv, bus = os.path.basename(folder), os.path.basename(os.path.dirname(os.path.dirname(folder)))
            dev = self._find(bus, value)
            if name == "unbind":
                link = os.path.join(dev, "driver")
                if not os.path.lexists(link) or os.path.basename(os.readlink(link)) != drv:
                    raise ds.Failed("%s: No such device (stand-in)" % path)
                with open(os.path.join(dev, ".was-driver"), "w") as f:
                    f.write(drv)
                os.unlink(link)
            else:
                self._relink(dev, bus, drv)
            return
        if name == "drivers_probe":
            bus = os.path.basename(folder)
            dev = self._find(bus, value)
            was = os.path.join(dev, ".was-driver")
            if os.path.exists(was) and not os.path.lexists(os.path.join(dev, "driver")):
                self._relink(dev, bus, open(was).read())
            return
        raise AssertionError("FakeKernel: unexpected write %s" % path)

    def _find(self, bus, kernel):
        for top, dirs, _files in os.walk(self._sys("devices")):
            if os.path.basename(top) == kernel:
                return top
        raise ds.Failed("no device %s on %s (stand-in)" % (kernel, bus))


class FakeUnmounter:
    """Stand-in for udisks / systemd: drops the line from the fake mountinfo, unless the mount point
    is listed in ROOT/busy.json (then fails like udisks: target is busy). Records every call."""

    def __init__(self, root):
        self.root = os.path.realpath(root)
        self.calls = []

    def _busy(self):
        try:
            with open(os.path.join(self.root, "busy.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def _drop(self, mp):
        p = os.path.join(self.root, "proc/self/mountinfo")
        lines = open(p).read().splitlines()
        keep = [ln for ln in lines if ln.split()[4].replace("\\040", " ") != mp]
        if len(keep) == len(lines):
            raise ds.Failed("%s is not mounted (stand-in)" % mp)
        with open(p, "w") as f:
            f.write("\n".join(keep) + "\n")

    def unmount_block(self, block, mp):
        self.calls.append(("udisks", mp))
        if mp in self._busy():
            raise ds.Failed("Error unmounting %s: target is busy (stand-in)" % block)
        self._drop(mp)

    def stop_mount(self, mp):
        self.calls.append(("systemd", ds.systemd_escape_path(mp) + ".mount"))
        if mp in self._busy():
            raise ds.Failed("Job for %s failed (stand-in)" % mp)
        self._drop(mp)
