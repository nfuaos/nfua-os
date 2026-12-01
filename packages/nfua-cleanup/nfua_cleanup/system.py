"""The categories that need root to clean ("Clean up system files"). Standard library only: the root
helper loads this file from its own root-owned copy. The window scans them as the user (everything
read here is readable without root); only the helper calls `clean`.

The helper takes a category id and the user's choices, never a path or a package name: every list
(snap revisions, kernel packages, journal targets) is built again here from the machine itself and
the choice is checked against it.
"""

import os
import re

from nfua_cleanup import base
from nfua_cleanup.base import Category, FileCategory, Scan, Cleaned

UNITS = {"B": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}


def parse_size(text):
    """'1.8G' / '120.5M' / '512K' / '900B' -> bytes, else None."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*([BKMGT])", text or "")
    return int(float(m.group(1)) * UNITS[m.group(2)]) if m else None


class AptCache(FileCategory):
    id = "apt"
    name = "Downloaded package files"
    description = ("Installer packages the package manager downloaded for updates and installs. Programs "
                   "are already installed from them; they are downloaded again if ever needed.")
    system = True
    default = True
    keep_dirs = True

    def roots(self, ctx):
        return [ctx.at("/var/cache/apt/archives")]

    def wanted(self, ctx, path, st):
        return (path is None or path.endswith(".deb")) and super().wanted(ctx, path, st)

    def clean(self, ctx, options=None, report=None):
        before = self.scan(ctx).size
        rc, _out, err = ctx.run(["apt-get", "clean"])
        after = self.scan(ctx).size
        if rc != 0:
            return Cleaned(freed=max(0, before - after), problems=["apt-get clean: %s" % (err.strip() or rc)])
        return Cleaned(freed=max(0, before - after), detail="apt-get clean")


class Journal(Category):
    id = "journal"
    name = "System log journal"
    description = ("The system's own log (the journal). Older entries are removed until it fits the size "
                   "or age you choose below; recent entries stay.")
    system = True
    default = False
    SIZES = ("50M", "100M", "200M", "500M", "1G", "2G")
    AGES = ("2weeks", "1month", "3months", "6months")
    DEFAULT = {"vacuum_size": "500M"}

    def usage(self, ctx):
        rc, out, _err = ctx.run(["journalctl", "--disk-usage"])
        return parse_size(out) if rc == 0 else None

    def scan(self, ctx):
        used = self.usage(ctx)
        if used is None:
            return Scan(available=False, reason="The journal's size could not be read.")
        est = {s: max(0, used - parse_size(s)) for s in self.SIZES}
        gain = est[self.DEFAULT["vacuum_size"]]
        return Scan(size=gain, files=0, estimate=True, view=ctx.at("/var/log/journal"),
                    options={"sizes": list(self.SIZES), "ages": list(self.AGES), "default": self.DEFAULT,
                             "estimates": est}, extra={"used": used})

    @classmethod
    def option_args(cls, options):
        """The journalctl argument for the user's choice; ValueError for anything not on the list."""
        o = dict(options or cls.DEFAULT)
        if set(o) - {"vacuum_size", "vacuum_time"} or len(o) != 1:
            raise ValueError("choose one of vacuum_size / vacuum_time")
        if "vacuum_size" in o:
            if o["vacuum_size"] not in cls.SIZES:
                raise ValueError("size not offered: %r" % (str(o["vacuum_size"])[:40],))
            return "--vacuum-size=%s" % o["vacuum_size"]
        if o["vacuum_time"] not in cls.AGES:
            raise ValueError("age not offered: %r" % (str(o["vacuum_time"])[:40],))
        return "--vacuum-time=%s" % o["vacuum_time"]

    def clean(self, ctx, options=None, report=None):
        arg = self.option_args(options)
        before = self.usage(ctx) or 0
        rc, _out, err = ctx.run(["journalctl", arg])
        after = self.usage(ctx) or before
        res = Cleaned(freed=max(0, before - after), detail="journalctl %s" % arg)
        if rc != 0:
            res.problems.append("journalctl: %s" % (err.strip() or rc))
        return res


class SystemCrashReports(FileCategory):
    id = "crash-system"
    name = "System crash reports"
    description = ("Reports the system wrote when a program or service stopped unexpectedly. They are only "
                   "needed to report that problem.")
    system = True
    default = True
    keep_dirs = True

    def roots(self, ctx):
        return [ctx.at("/var/crash")]


class Coredumps(FileCategory):
    id = "coredumps"
    name = "Memory dumps of crashed programs"
    description = ("Copies of a program's memory saved by the system when it crashed. They can be large and "
                   "are only useful to a developer looking into that crash.")
    system = True
    default = True
    keep_dirs = True

    def roots(self, ctx):
        return [ctx.at("/var/lib/systemd/coredump")]


NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


class Snaps(Category):
    id = "snaps"
    name = "Old snap revisions"
    description = ("Earlier versions of snap packages, kept after an update so it could be undone. The "
                   "version in use is never removed.")
    system = True
    default = False
    hidden_when_absent = True

    def disabled(self, ctx):
        """[(name, revision)] of disabled revisions, or None when snap is not there."""
        rc, out, _err = ctx.run(["snap", "list", "--all"])
        if rc == 127:
            return None
        if rc != 0:
            return []
        rows = []
        for line in out.splitlines()[1:]:
            f = line.split()
            if len(f) >= 6 and "disabled" in f[-1].split(",") and NAME_RE.fullmatch(f[0]) and f[2].isdigit():
                rows.append((f[0], f[2]))
        return rows

    def scan(self, ctx):
        rows = self.disabled(ctx)
        if rows is None:
            return Scan(available=False, reason="snap is not installed", extra={"absent": True})
        size = 0
        items = []
        for name, rev in rows:
            p = ctx.at("/var/lib/snapd/snaps/%s_%s.snap" % (name, rev))
            try:
                size += os.stat(p).st_size
            except OSError:
                pass
            items.append("%s=%s" % (name, rev))
        return Scan(size=size, files=len(rows), items=items, options={"revisions": items})

    def clean(self, ctx, options=None, report=None):
        rows = self.disabled(ctx) or []
        want = (options or {}).get("revisions")
        out = Cleaned()
        for name, rev in rows:
            key = "%s=%s" % (name, rev)
            if want is not None and key not in want:
                continue
            p = ctx.at("/var/lib/snapd/snaps/%s_%s.snap" % (name, rev))
            try:
                size = os.stat(p).st_size
            except OSError:
                size = 0
            rc, _o, err = ctx.run(["snap", "remove", name, "--revision=%s" % rev])
            if rc == 0:
                out.freed += size
                out.files += 1
            else:
                out.problems.append("snap remove %s: %s" % (key, err.strip() or rc))
        for k in want or ():
            if k not in ["%s=%s" % r for r in rows]:
                out.skipped.append(k)
        return out


class Flatpak(Category):
    id = "flatpak"
    name = "Unused Flatpak runtimes"
    description = ("Shared parts of Flatpak apps that no installed app needs any more. Flatpak itself "
                   "decides what is unused.")
    system = True
    default = False
    hidden_when_absent = True

    def scan(self, ctx):
        rc, out, _err = ctx.run(["flatpak", "list", "--system", "--runtime", "--columns=ref,size"])
        if rc == 127:
            return Scan(available=False, reason="Flatpak is not installed", extra={"absent": True})
        rc2, used_out, _e = ctx.run(["flatpak", "list", "--system", "--app", "--columns=runtime"])
        used = {l.strip() for l in used_out.splitlines() if l.strip()}
        size = 0
        items = []
        for line in out.splitlines():
            f = line.split("\t")
            ref = f[0].strip()
            ref = ref[len("runtime/"):] if ref.startswith("runtime/") else ref
            if not ref or ref in used or re.search(r"\.(GL|GL32|Locale|Debug|Sources)\b|\.Platform\.(GL|VAAPI)", ref):
                continue
            items.append(ref)
            size += parse_size(f[1] if len(f) > 1 else "") or 0
        return Scan(size=size, files=len(items), items=items, estimate=True)

    def clean(self, ctx, options=None, report=None):
        before = self.scan(ctx).size
        rc, _o, err = ctx.run(["flatpak", "uninstall", "--unused", "--system", "--noninteractive", "-y"], timeout=900)
        after = self.scan(ctx).size
        res = Cleaned(freed=max(0, before - after), detail="flatpak uninstall --unused")
        if rc != 0:
            res.problems.append("flatpak: %s" % (err.strip() or rc))
        return res


KPKG = re.compile(
    r"linux-(?:"
    r"(?:image|modules|modules-extra|headers|tools|cloud-tools|buildinfo)-(?:unsigned-)?"
    r"|main-modules-[a-z0-9][a-z0-9.-]*-"
    r"|(?:modules|objects|signatures)-nvidia-[a-z0-9][a-z0-9.-]*-"
    r")(\d+\.\d+(?:\.\d+)?-\d+)(?:-([a-z][a-z0-9-]*))?"
)
VERSION_RE = re.compile(r"\d+\.\d+(?:\.\d+)?-\d+")


def vkey(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


class Kernels(Category):
    id = "kernels"
    name = "Old kernels"
    description = ("Earlier versions of the system's core (the kernel), kept after updates as a way back. "
                   "Each one is listed on its own; tick only the ones you are sure you no longer need. "
                   "The kernel running now and the newest other one (the way back) cannot be removed.")
    system = True
    default = False

    def running(self, ctx):
        r = ctx.env.get("NFUA_CLEANUP_UNAME") if ctx.root != "/" else None
        r = r or os.uname().release
        m = re.match(r"^(\d+\.\d+(?:\.\d+)?-\d+)", r)
        return m.group(1) if m else r

    def installed(self, ctx):
        """{version: {"packages": [...], "size": bytes}} of installed kernel packages."""
        rc, out, _err = ctx.run(["dpkg-query", "-W", "-f=${Package}\t${Status}\t${Installed-Size}\n",
                                 "linux-image-*", "linux-modules-*", "linux-headers-*", "linux-tools-*",
                                 "linux-cloud-tools-*", "linux-buildinfo-*", "linux-main-modules-*",
                                 "linux-objects-nvidia-*", "linux-signatures-nvidia-*"])
        if rc == 127:
            return None
        found = {}
        for line in out.splitlines():
            f = line.split("\t")
            if len(f) < 3 or not f[1].endswith(" installed") or f[1].split()[0] not in ("install", "hold"):
                continue
            m = KPKG.fullmatch(f[0])
            if not m:
                continue
            v = found.setdefault(m.group(1), {"packages": [], "size": 0})
            v["packages"].append(f[0])
            v["size"] += int(f[2]) * 1024 if f[2].isdigit() else 0
        return found

    def listing(self, ctx):
        inst = self.installed(ctx)
        if inst is None:
            return None
        run = self.running(ctx)
        images = [v for v, e in inst.items() if any(p.startswith("linux-image-") for p in e["packages"])]
        newest = max(images, key=vkey) if images else None
        fallback = self.fallbacks(images, run)
        rows = []
        for v in sorted(inst, key=vkey, reverse=True):
            e = inst[v]
            why = ("This is the kernel running now." if v == run else
                   "This is the way back: the newest other kernel, kept in case the running one fails to start."
                   if v in fallback else "")
            rows.append({"version": v, "packages": sorted(e["packages"]), "size": e["size"], "running": v == run,
                         "newest": v == newest, "fallback": v in fallback, "blocked": bool(why), "why": why})
        return rows

    @staticmethod
    def fallbacks(images, run):
        """The kernel versions besides the running one that always stay (nfua-install's rule, rollback.kernels):
        the newest other kernel with an image; not booted from a packaged kernel: the newest two."""
        order = sorted(images, key=vkey)
        if run not in order:
            return set(order[-2:])
        others = [v for v in order if v != run]
        return set(others[-1:])

    def scan(self, ctx):
        rows = self.listing(ctx)
        if rows is None:
            return Scan(available=False, reason="dpkg is not installed", extra={"absent": True})
        offer = [r for r in rows if not r["blocked"]]
        return Scan(size=0, files=0, items=["%s (%d packages)" % (r["version"], len(r["packages"])) for r in offer],
                    options={"kernels": rows, "default": {"versions": []}},
                    extra={"offered": sum(r["size"] for r in offer), "running": self.running(ctx)})

    def clean(self, ctx, options=None, report=None):
        want = list((options or {}).get("versions") or [])
        rows = {r["version"]: r for r in (self.listing(ctx) or [])}
        out = Cleaned()
        pkgs = []
        size = 0
        for v in want:
            if not isinstance(v, str) or not VERSION_RE.fullmatch(v) or v not in rows:
                out.skipped.append("%s: not installed" % (v,))
                continue
            if rows[v]["blocked"]:
                out.skipped.append("%s: %s" % (v, rows[v]["why"]))
                continue
            pkgs += rows[v]["packages"]
            size += rows[v]["size"]
        if not pkgs:
            out.detail = "no kernel chosen"
            return out
        # what apt would really remove: only the listed packages, nothing else, and never install/upgrade anything
        rc, sim, err = ctx.run(["apt-get", "-s", "--no-install-recommends", "purge"] + pkgs, timeout=300)
        gone = set(re.findall(r"^(?:Purg|Remv) (\S+)", sim, re.M))
        inst = sorted(set(re.findall(r"^Inst (\S+)", sim, re.M)))
        extra = sorted(gone - set(pkgs))
        if rc != 0 or extra or inst:
            if extra:
                out.problems.append("apt would also remove: %s" % ", ".join(extra))
            if inst:
                out.problems.append("apt would install or upgrade: %s" % ", ".join(inst))
            if not extra and not inst:
                out.problems.append("apt-get -s purge: %s" % (err.strip() or rc))
            out.detail = "nothing removed"
            return out
        rc, _o, err = ctx.run(["apt-get", "purge", "-y", "-q", "--no-install-recommends"] + pkgs, timeout=1800)
        if rc != 0:
            out.problems.append("apt-get purge: %s" % (err.strip()[-400:] or rc))
            return out
        out.freed, out.files, out.detail = size, len(pkgs), "removed: %s" % " ".join(pkgs)
        return out


CATEGORIES = [AptCache(), Journal(), SystemCrashReports(), Coredumps(), Snaps(), Flatpak(), Kernels()]
BY_ID = {c.id: c for c in CATEGORIES}
