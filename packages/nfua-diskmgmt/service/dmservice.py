#!/usr/bin/python3 -I
"""nfua-diskmgmt's root helper: reads the state of an NTFS volume and keeps the NTFS driver choice.

Bus-activated as root on the system bus (io.github.nfuaos.DiskMgmt1) when the window or the
Explorer asks, gone again after 60 s without calls. Nothing resident.

    ProbeNtfs(device)            JSON: hibernated / unclean journal / dirty flag of an NTFS volume
                                 (read-only: opens the block device O_RDONLY, reads a few KB)
    GetNtfsDriver()              JSON: the driver udisks uses for NTFS (ntfs3 or ntfs-3g) and the
                                 SHA-256 of /etc/udisks2/mount_options.conf
    SetNtfsDriver(driver, base)  writes the `ntfs_drivers=` line of mount_options.conf (backup first,
                                 refused when the file differs from `base`), or removes the file
                                 again when it only held our line

polkit decides every call for the caller:
    io.github.nfuaos.diskmgmt.read          ProbeNtfs, GetNtfsDriver   (no prompt for the active user)
    io.github.nfuaos.diskmgmt.ntfs-driver   SetNtfsDriver              (administrator password, kept 5 min)
A change is also refused when the calling process or one of its parents runs with an agent-session
marker variable: an automation session may read, never change.

Nothing here mounts, unmounts, repairs or writes a disk: Mount (read-only when the other OS did not shut
down) and Check and Repair (ntfsfix) go through udisks itself. Standard library + Gio only, so it
runs as `python3 -I`; the window imports this file for the reader and the texts' rules.

    dmservice.py --probe DEVICE-OR-IMAGE   the reader alone, JSON on stdout (read-only)
"""

import hashlib
import json
import os
import re
import resource
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

VERSION = "1.0"
BUS_NAME = "io.github.nfuaos.DiskMgmt1"
OBJ = "/io/github/nfuaos/DiskMgmt1"
IFACE = "io.github.nfuaos.DiskMgmt1"
ERR = "io.github.nfuaos.DiskMgmt1.Error."
A = "io.github.nfuaos.diskmgmt."
ACTION_READ = A + "read"
ACTION_DRIVER = A + "ntfs-driver"
ACTION_FSTAB = A + "fstab"
IDLE_SECONDS = 60
KEEP_BACKUPS = 20
MOUNT_OPTIONS = "/etc/udisks2/mount_options.conf"
STATE_DIR = "/var/lib/nfua-diskmgmt"
FSTAB = "/etc/fstab"
FSTAB_BACKUP_DIR = "/var/backups/nfua-diskmgmt"
AUTOMOUNT_DIR = "/mnt/nfua-disks"
AUTOMOUNT_OPTS = "nofail,nosuid,nodev,x-systemd.device-timeout=5s,x-gvfs-show"
CRITICAL_MOUNTS = frozenset({
    "/", "/boot", "/boot/efi", "/efi", "/usr", "/var", "/home", "/opt",
    "/srv", "/tmp", "/root", "/proc", "/sys", "/dev", "/run", "/snap", "/nix",
})

XML = """
<node>
 <interface name="io.github.nfuaos.DiskMgmt1">
  <method name="ProbeNtfs"><arg type="s" name="device" direction="in"/>
   <arg type="s" name="state" direction="out"/></method>
  <method name="GetNtfsDriver"><arg type="s" name="state" direction="out"/></method>
  <method name="SetNtfsDriver"><arg type="s" name="driver" direction="in"/><arg type="s" name="base" direction="in"/>
   <arg type="s" name="result" direction="out"/></method>
  <method name="GetFstabAutomount"><arg type="s" name="uuid" direction="in"/>
   <arg type="s" name="state" direction="out"/></method>
  <method name="SetFstabAutomount"><arg type="s" name="uuid" direction="in"/><arg type="s" name="mountpoint" direction="in"/>
   <arg type="b" name="enabled" direction="in"/><arg type="s" name="base" direction="in"/>
   <arg type="s" name="result" direction="out"/></method>
  <signal name="Changed"><arg type="s" name="what"/></signal>
 </interface>
</node>
"""

AGENT_WORDS = ("changes are refused from an %s (process %s); "
               "open Disk Management from the Start menu or the Run box to apply changes")
UNREADABLE_WORDS = ("changes are refused: the caller's process tree could not be read to rule out an %s "
                    "(the caller exited or /proc was not readable); try again from Disk Management")
BUSY_WORDS = "the Disk Management helper is busy (%d calls at once): try again in a moment"
ACTIONS = {
    "ProbeNtfs": ACTION_READ,
    "GetNtfsDriver": ACTION_READ,
    "SetNtfsDriver": ACTION_DRIVER,
    "GetFstabAutomount": ACTION_READ,
    "SetFstabAutomount": ACTION_FSTAB,
}


class Invalid(Exception):
    """A request that is not allowed (D-Bus error ...Error.Invalid)."""


class Changed(Exception):
    """The file changed since the window read it (...Error.Changed)."""


class Failed(Exception):
    """A step failed (...Error.Failed)."""


# =============================================================================== the NTFS reader
class NtfsError(Exception):
    pass


HIBER_MAGICS = (b"hibr", b"HIBR", b"rstr", b"RSTR")    # hibernated / resuming: the other OS still owns the volume
VOLUME_IS_DIRTY = 0x0001
RESTART_VOLUME_IS_CLEAN = 0x0002
LOGFILE_NO_CLIENT = 0xFFFF
READ_CAP = 32 * 1024 * 1024                            # never read (or make up as sparse zeros) more than this
MAX_INDEX_BLOCKS = 4096
INDEX_BLOCK_MIN, INDEX_BLOCK_MAX = 512, 65536          # an index block: a power of 2 in this range (NTFS uses 4096)
MAX_CALLS = 16                                         # calls worked on at once; more get ...Error.Busy at once


def _u(fmt, b, off):
    try:
        return struct.unpack_from("<" + fmt, b, off)[0]
    except struct.error:
        raise NtfsError("truncated structure") from None


def fixup(buf, what, stride=512):
    """Apply the update sequence array of a multi-sector record (FILE, INDX, RSTR)."""
    b = bytearray(buf)
    ofs, cnt = _u("H", b, 4), _u("H", b, 6)
    if cnt < 1 or ofs + 2 * cnt > len(b) or (cnt - 1) * stride > len(b):
        raise NtfsError("%s: bad update sequence array" % what)
    usn = b[ofs:ofs + 2]
    for i in range(1, cnt):
        end = i * stride
        if b[end - 2:end] != usn:
            raise NtfsError("%s: torn record (update sequence mismatch)" % what)
        b[end - 2:end] = b[ofs + 2 * i:ofs + 2 * i + 2]
    return bytes(b)


MAX_RUNS = 65536
MAX_LIST_ENTRIES = 4096
MAX_EXT_RECORDS = 512
PROBE_AS_LIMIT = 128 * 1024 * 1024
PROBE_CPU_LIMIT = 5
PROBE_TIMEOUT_S = 5.0
_RUN_SORT_KEY = lambda r: (r[0], -1 if r[1] is None else r[1], r[2])


def decode_runs(b, off, end=None):
    """A mapping-pairs array → [(vcn, lcn or None for sparse, length)]."""
    runs, vcn, lcn = [], 0, 0
    end = len(b) if end is None else end
    while off < end:
        h = b[off]
        if h == 0:
            break
        ln, lo = h & 0x0F, h >> 4
        if ln == 0 or ln > 8 or lo > 8 or off + 1 + ln + lo > len(b):
            raise NtfsError("bad run list")
        if len(runs) >= MAX_RUNS:
            raise NtfsError("run list too large")
        length = int.from_bytes(b[off + 1:off + 1 + ln], "little")
        if lo:
            lcn += int.from_bytes(b[off + 1 + ln:off + 1 + ln + lo], "little", signed=True)
            runs.append((vcn, lcn, length))
        else:
            runs.append((vcn, None, length))
        vcn += length
        off += 1 + ln + lo
    return runs


class Attr:
    def __init__(self, rec, off):
        self.type = _u("I", rec, off)
        self.length = _u("I", rec, off + 4)
        if self.length < 16 or off + self.length > len(rec):
            raise NtfsError("bad attribute length")
        self.nonres = rec[off + 8]
        nl, no = rec[off + 9], _u("H", rec, off + 10)
        if nl and off + no + 2 * nl > off + self.length:
            raise NtfsError("bad attribute name")
        self.name = rec[off + no:off + no + 2 * nl].decode("utf-16-le", "replace") if nl else ""
        if self.nonres:
            self.lowest_vcn = _u("Q", rec, off + 0x10)
            mp = _u("H", rec, off + 0x20)
            if mp >= self.length:
                raise NtfsError("bad attribute mapping offset")
            self.data_size = _u("Q", rec, off + 0x30)
            self.runs = decode_runs(rec, off + mp, off + self.length)
            self.value = None
        else:
            vl, vo = _u("I", rec, off + 0x10), _u("H", rec, off + 0x14)
            if off + vo + vl > len(rec):
                raise NtfsError("bad resident value")
            self.value = rec[off + vo:off + vo + vl]
            self.data_size = vl
            self.lowest_vcn = 0
            self.runs = []


class Ntfs:
    """Read-only view of an NTFS volume in an open binary file (block device or image)."""

    def __init__(self, f):
        self.f = f
        self.read_total = 0
        bs = self.read(0, 512)
        if bs[3:11] != b"NTFS    ":
            raise NtfsError("not an NTFS volume (no NTFS boot sector)")
        self.bps = _u("H", bs, 0x0B)
        spc = bs[0x0D]
        spc = (1 << (256 - spc)) if spc > 0x80 else spc
        if self.bps not in (256, 512, 1024, 2048, 4096) or not spc:
            raise NtfsError("unusual boot sector (sector or cluster size)")
        self.cluster = self.bps * spc
        self.mft_lcn = _u("Q", bs, 0x30)
        self.rec_size = self._size(struct.unpack_from("<b", bs, 0x40)[0])
        self.idx_size = self._size(struct.unpack_from("<b", bs, 0x44)[0])
        if not 256 <= self.rec_size <= 65536:
            raise NtfsError("unusual MFT record size %d" % self.rec_size)
        self.mft_runs = None
        rec0 = self.record_at(self.mft_lcn * self.cluster, 0)
        data = [a for a in self.attrs(rec0) if a.type == 0x80 and not a.name]
        if not data or not data[0].nonres:
            raise NtfsError("$MFT has no data runs")
        self.mft_runs = list(data[0].runs)
        if any(a.type == 0x20 for a in self.attrs(rec0)):          # a fragmented $MFT: more runs elsewhere
            more = self._list_runs(rec0, 0, 0x80, "", skip_base=True)
            if more:
                combined = self.mft_runs + more
                if len(combined) > MAX_RUNS:
                    raise NtfsError("too many $MFT runs")
                self.mft_runs = sorted(combined, key=_RUN_SORT_KEY)

    def _size(self, v):
        return v * self.cluster if v > 0 else 1 << (-v)

    def _count(self, n):
        """Every byte handed out counts toward READ_CAP, read from the volume or made up for a sparse run: a
        crafted volume must not make the root helper build gigabytes of zeros (H-4)."""
        self.read_total += n
        if self.read_total > READ_CAP:
            raise NtfsError("read limit reached")

    def read(self, off, n):
        if off < 0 or n < 0:
            raise NtfsError("bad offset")
        self._count(n)
        try:
            self.f.seek(off)
            b = self.f.read(n)
        except (OverflowError, OSError) as e:
            raise NtfsError("read failed at %d: %s" % (off, e))
        if len(b) != n:
            raise NtfsError("short read at %d" % off)
        return b

    def runs_offset(self, runs, pos):
        """Byte offset on the volume of byte `pos` of a non-resident stream (None = sparse)."""
        vcn, within = divmod(pos, self.cluster)
        for v, lcn, ln in runs:
            if v <= vcn < v + ln:
                return None if lcn is None else (lcn + vcn - v) * self.cluster + within
        raise NtfsError("position %d is outside the run list" % pos)

    def read_stream(self, runs, pos, n):
        out = []
        while n > 0:
            chunk = min(n, self.cluster - pos % self.cluster)
            o = self.runs_offset(runs, pos)
            if o is None:
                self._count(chunk)                     # sparse zeros count like bytes read
                out.append(bytes(chunk))
            else:
                out.append(self.read(o, chunk))
            pos += chunk
            n -= chunk
        return b"".join(out)

    def record_at(self, off, num):
        rec = self.read(off, self.rec_size)
        if rec[:4] != b"FILE":
            raise NtfsError("MFT record %d: no FILE signature" % num)
        return fixup(rec, "MFT record %d" % num, 512)

    def record(self, num):
        if num < 0 or num > 1 << 32:
            raise NtfsError("bad MFT record number")
        if self.mft_runs is None:
            return self.record_at(self.mft_lcn * self.cluster + num * self.rec_size, num)
        pos = num * self.rec_size
        if self.cluster >= self.rec_size:
            o = self.runs_offset(self.mft_runs, pos)
            if o is None:
                raise NtfsError("MFT record %d is sparse" % num)
            return self.record_at(o, num)
        raw = self.read_stream(self.mft_runs, pos, self.rec_size)
        if raw[:4] != b"FILE":
            raise NtfsError("MFT record %d: no FILE signature" % num)
        return fixup(raw, "MFT record %d" % num, 512)

    def attrs(self, rec):
        out, off = [], _u("H", rec, 0x14)
        while off + 8 <= len(rec):
            t = _u("I", rec, off)
            if t == 0xFFFFFFFF:
                break
            a = Attr(rec, off)
            out.append(a)
            off += a.length
            if len(out) > 512:
                raise NtfsError("too many attributes")
        return out

    def _list_entries(self, base):
        """[(type, name, lowest_vcn, record)] of the $ATTRIBUTE_LIST in `base` (empty without one)."""
        al = [a for a in self.attrs(base) if a.type == 0x20]
        if not al:
            return []
        a = al[0]
        val = a.value if not a.nonres else self.read_stream(a.runs, 0, min(a.data_size, 1 << 20))
        out, off = [], 0
        while off + 26 <= len(val):
            t, ln = _u("I", val, off), _u("H", val, off + 4)
            if ln < 26 or off + ln > len(val):
                break
            nl, no = val[off + 6], val[off + 7]
            if nl and off + no + 2 * nl > off + ln:
                raise NtfsError("bad $ATTRIBUTE_LIST entry")
            nm = val[off + no:off + no + 2 * nl].decode("utf-16-le", "replace") if nl else ""
            out.append((t, nm, _u("Q", val, off + 8), _u("Q", val, off + 16) & 0xFFFFFFFFFFFF))
            if len(out) >= MAX_LIST_ENTRIES:
                raise NtfsError("$ATTRIBUTE_LIST too large")
            off += ln
        return out

    def _list_runs(self, base, base_num, atype, name, skip_base=False):
        """Runs of attribute (atype, name) held in extension records (via $ATTRIBUTE_LIST)."""
        runs, seen_refs = [], set()
        for t, nm, _vcn, ref in self._list_entries(base):
            if t == atype and nm == name and ref != base_num and ref not in seen_refs:
                seen_refs.add(ref)
                if len(seen_refs) > MAX_EXT_RECORDS:
                    raise NtfsError("too many extension records")
                for x in self.attrs(self.record(ref)):
                    if x.type == atype and x.name == name and x.nonres:
                        if len(runs) + len(x.runs) > MAX_RUNS:
                            raise NtfsError("too many attribute runs")
                        runs += x.runs
        return runs

    def attr(self, num, atype, name=""):
        """The attribute (atype, name) of record `num`, its runs gathered from every extension
        record, or None."""
        rec = self.record(num)
        found = [a for a in self.attrs(rec) if a.type == atype and a.name == name]
        a = found[0] if found else None
        if a is None:
            for t, nm, vcn, ref in self._list_entries(rec):
                if t == atype and nm == name and vcn == 0 and ref != num:
                    a = next((x for x in self.attrs(self.record(ref)) if x.type == atype and x.name == name), None)
                    break
        if a is not None and a.nonres:
            more = self._list_runs(rec, num, atype, name)
            if more:
                combined = set(a.runs + more)
                if len(combined) > MAX_RUNS:
                    raise NtfsError("too many attribute runs")
                a.runs = sorted(combined, key=_RUN_SORT_KEY)
        return a

    def value(self, a, n):
        """The first `n` bytes of an attribute's value (resident or not)."""
        n = min(n, a.data_size)
        if not a.nonres:
            return a.value[:n]
        return self.read_stream(a.runs, 0, n)

    # --- the three facts
    def volume_flags(self):
        a = self.attr(3, 0x70)
        if a is None or a.nonres or len(a.value) < 12:
            raise NtfsError("$Volume has no volume information")
        return _u("H", a.value, 10), "%d.%d" % (a.value[8], a.value[9])

    def logfile(self):
        """(clean: bool, log version, why) from the two restart pages of $LogFile."""
        a = self.attr(2, 0x80)
        if a is None:
            raise NtfsError("$LogFile has no data")
        head = self.value(a, 4096)
        if head[:4] not in (b"RSTR", b"CHKD"):
            if head.count(0xFF) == len(head):
                return True, "", "the journal is empty (reset)"
            raise NtfsError("$LogFile: no restart page")
        page = _u("I", head, 16)
        if page not in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
            raise NtfsError("$LogFile: bad restart page size")
        best = None
        for start in (0, page):
            if start + page > a.data_size:
                continue
            raw = self.value(a, start + page)[start:]
            if raw[:4] == b"CHKD":
                return False, "", "chkdsk left the journal unfinished"
            if raw[:4] != b"RSTR":
                continue
            try:
                rp = fixup(raw, "$LogFile restart page", 512)
            except NtfsError:
                continue
            ra = _u("H", rp, 24)
            if ra + 16 > len(rp):
                continue
            cur = (_u("Q", rp, ra), _u("H", rp, ra + 12), _u("H", rp, ra + 14),
                   "%d.%d" % (struct.unpack_from("<h", rp, 28)[0], struct.unpack_from("<h", rp, 26)[0]))
            if best is None or cur[0] > best[0]:
                best = cur
        if best is None:
            raise NtfsError("$LogFile: no valid restart page")
        _lsn, in_use, flags, ver = best
        clean = in_use == LOGFILE_NO_CLIENT or bool(flags & RESTART_VOLUME_IS_CLEAN)
        return clean, ver, "" if clean else "the journal holds changes that were not written"

    def _entries(self, buf, start, end):
        off = start
        while off + 16 <= end:
            ln, kl, fl = _u("H", buf, off + 8), _u("H", buf, off + 10), _u("H", buf, off + 12)
            if ln < 16 or off + ln > end + 8:
                raise NtfsError("bad index entry")
            name = ""
            if not fl & 2 and kl >= 0x42:
                k = off + 16
                nl = buf[k + 0x40]
                name = buf[k + 0x42:k + 0x42 + 2 * nl].decode("utf-16-le", "replace")
            sub = _u("Q", buf, off + ln - 8) if fl & 1 else None
            yield name, _u("Q", buf, off) & 0xFFFFFFFFFFFF, sub
            if fl & 2:
                break
            off += ln

    def find_in_root(self, want):
        """MFT record number of `want` in the root folder (case-insensitive), or None."""
        want = want.casefold()
        ir = self.attr(5, 0x90, "$I30")
        if ir is None or ir.nonres:
            raise NtfsError("the root folder has no index")
        v = ir.value
        block = _u("I", v, 8) or self.idx_size
        if not INDEX_BLOCK_MIN <= block <= INDEX_BLOCK_MAX or block & (block - 1):
            raise NtfsError("unusual index block size %d" % block)
        eo, il = _u("I", v, 16), _u("I", v, 20)
        todo = []
        for name, ref, sub in self._entries(v, 16 + eo, 16 + il):
            if name.casefold() == want:
                return ref
            if sub is not None:
                todo.append(sub)
        if not todo:
            return None
        ia = self.attr(5, 0xA0, "$I30")
        if ia is None:
            raise NtfsError("the root folder index is missing its blocks")
        unit = self.cluster if block >= self.cluster else 512
        seen = set()
        while todo:
            vcn = todo.pop()
            if vcn in seen:
                continue
            seen.add(vcn)
            if len(seen) > MAX_INDEX_BLOCKS:
                raise NtfsError("the root folder index is too large")
            raw = self.read_stream(ia.runs, vcn * unit, block)
            if raw[:4] != b"INDX":
                raise NtfsError("index block %d: no INDX signature" % vcn)
            b = fixup(raw, "index block %d" % vcn, 512)
            eo, il = _u("I", b, 24), _u("I", b, 28)
            for name, ref, sub in self._entries(b, 24 + eo, 24 + il):
                if name.casefold() == want:
                    return ref
                if sub is not None:
                    todo.append(sub)
        return None

    def hiberfil(self):
        """(present, first 4 bytes, size) of hiberfil.sys in the root folder."""
        num = self.find_in_root("hiberfil.sys")
        if num is None:
            return False, b"", 0
        a = self.attr(num, 0x80)
        if a is None:
            return True, b"", 0
        return True, self.value(a, 4096)[:4] if a.data_size else b"", a.data_size


def probe_ntfs(f):
    """Every fact the window needs, as a dict; never raises (problems go to `error`)."""
    out = {"ntfs": False, "dirty": None, "log_clean": None, "hiberfil": None, "hiber_magic": "",
           "hibernated": None, "flags": None, "ntfs_version": "", "log_version": "", "why": "", "error": ""}
    try:
        v = Ntfs(f)
        out["ntfs"] = True
        flags, ver = v.volume_flags()
        out["flags"], out["ntfs_version"], out["dirty"] = flags, ver, bool(flags & VOLUME_IS_DIRTY)
        clean, lver, why = v.logfile()
        out["log_clean"], out["log_version"], out["why"] = clean, lver, why
        present, magic, size = v.hiberfil()
        out["hiberfil"] = present
        out["hiber_magic"] = magic.decode("latin-1") if magic else ""
        out["hibernated"] = bool(present and (magic in HIBER_MAGICS or 0 < size < 4096))
    except NtfsError as e:
        out["error"] = str(e)
    except OSError as e:
        out["error"] = "could not read the volume: %s" % (e.strerror or e)
    out["state"] = classify(out)
    return out


def classify(st):
    """hibernated | unclean | dirty | clean | unknown (in that order of weight)."""
    if not st.get("ntfs") or st.get("error"):
        return "unknown"
    if st.get("hibernated"):
        return "hibernated"
    if st.get("log_clean") is False:
        return "unclean"
    if st.get("dirty"):
        return "dirty"
    return "clean"


def hiber_magic_state(magic, size):
    """The same rule for a hiberfil.sys read through a mount point."""
    return bool(magic in HIBER_MAGICS or 0 < size < 4096)


# =============================================================================== the driver choice
DRIVERS = {"ntfs3": "ntfs3,ntfs", "ntfs-3g": "ntfs,ntfs3"}
OUR_HEAD = ("# Written by nfua-diskmgmt (Disk Management > Action > NTFS Driver). udisks reads it at every\n"
            "# mount. Remove this file to go back to udisks' built-in order (ntfs3 first).\n")
LINE_RE = re.compile(r"^\s*ntfs_drivers\s*=\s*(.*?)\s*$")


def _sections(text):
    sec = None
    for ln in text.splitlines():
        m = re.match(r"^\s*\[(.+)\]\s*$", ln)
        if m:
            sec = m.group(1).strip()
        yield sec, ln


def read_driver(text):
    """'ntfs3' or 'ntfs-3g' from mount_options.conf's [defaults] ntfs_drivers= (None/'' = built-in)."""
    if text:
        for sec, ln in _sections(text):
            m = LINE_RE.match(ln)
            if sec == "defaults" and m and not ln.lstrip().startswith(("#", ";")):
                first = m.group(1).split(",")[0].strip()
                return "ntfs-3g" if first in ("ntfs", "ntfs-3g", "fuseblk") else "ntfs3"
    return "ntfs3"


def edit_driver(text, driver):
    """New text of mount_options.conf for `driver`, or None when the file should not exist."""
    if driver not in DRIVERS:
        raise Invalid("unknown NTFS driver %r (ntfs3 or ntfs-3g)" % driver)
    line = "ntfs_drivers=" + DRIVERS[driver]
    if not text:
        return None if driver == "ntfs3" else OUR_HEAD + "[defaults]\n" + line + "\n"
    if text == OUR_HEAD + "[defaults]\n" + "ntfs_drivers=" + DRIVERS["ntfs-3g"] + "\n" and driver == "ntfs3":
        return None                                    # only ours: back to no file at all
    out, done, last_def = [], False, None
    for sec, ln in _sections(text):
        if sec == "defaults" and LINE_RE.match(ln) and not ln.lstrip().startswith(("#", ";")):
            if not done:
                out.append(line)
                done = True
            continue
        out.append(ln)
        if sec == "defaults" and ln.strip():
            last_def = len(out)                       # after the last non-blank line of [defaults]
    if not done:
        if last_def is not None:
            out.insert(last_def, line)
        else:
            out = ["[defaults]", line, ""] + out
    return "\n".join(out).rstrip("\n") + "\n"


def sha256_file(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return ""


# =============================================================================== the service
DEV_RE = re.compile(r"^/dev/(sd[a-z]{1,3}\d{0,3}|nvme\d{1,3}n\d{1,3}(p\d{1,3})?|mmcblk\d{1,3}(p\d{1,3})?|"
                    r"vd[a-z]{1,3}\d{0,3}|xvd[a-z]{1,3}\d{0,3}|hd[a-z]{1,2}\d{0,3}|dm-\d{1,4}|"
                    r"loop\d{1,4}(p\d{1,3})?|mapper/[A-Za-z0-9_.+-]{1,120})$")
UUID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
HARNESS_ENV = ("NFUA_HARNESS", "NFUA_COMMON_RESTART_TEST", "NFUA_NO_BUS", "NFUA_HIDDEN_DISPLAY",
               "NFUA_DISKMGMT_FAKE")


def _allow_test_switches():
    """True only inside a test harness and never when running packaged under /usr/."""
    try:
        from nfua_common import paths as _paths
        return _paths.allow_test_switches()
    except Exception:
        raw = (sys.argv[0] if sys.argv else "") or getattr(sys.modules.get("__main__"), "__file__", "") or ""
        if raw and os.path.realpath(raw).startswith("/usr/"):
            return False
        return any(os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_HIDDEN_DISPLAY"))


def _in_test_env():
    if not _allow_test_switches():
        return False
    return any(os.environ.get(k) for k in HARNESS_ENV) or any(
        os.environ.get(k) and k.endswith(("_HARNESS", "_NO_BUS", "_HIDDEN", "_HIDDEN_DISPLAY", "_RESTART_TEST"))
        for k in os.environ
    )


def _unescape_fstab(s):
    return s.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\")


def _escape_fstab(s):
    return s.replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011").replace("\n", "\\012")


def validate_uuid(uuid):
    """Strictly validate a filesystem UUID against [A-Za-z0-9_-]+ (no whitespace, #, or line breaks)."""
    if not isinstance(uuid, str) or not uuid or not UUID_RE.match(uuid):
        raise Invalid("invalid volume UUID: %r" % (uuid,))
    if uuid.startswith("-") or all(c in "_-" for c in uuid):
        raise Invalid("invalid volume UUID: %r" % (uuid,))
    return uuid


def _ensure_no_symlinks(path, stop_at="/"):
    """Verify neither `path` nor any existing parent up to `stop_at` is a symlink."""
    stop = os.path.normpath(stop_at) if stop_at else "/"
    cur = os.path.normpath(path)
    parts = []
    while cur and cur != stop:
        parts.append(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    for p in reversed(parts):
        if os.path.lexists(p):
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                raise Invalid("symlink not allowed at %s" % p)
            if p != parts[0] and not stat.S_ISDIR(st.st_mode):
                raise Invalid("expected directory at %s" % p)


def validate_mountpoint(mountpoint, root="", automount_dir=AUTOMOUNT_DIR):
    """Canonicalize and validate `mountpoint` strictly under /mnt/nfua-disks/<slug> (no .., no symlinks)."""
    if not isinstance(mountpoint, str) or not mountpoint:
        raise Invalid("mount point is required")
    if any(ord(c) < 32 or c in "# \t\r\n" for c in mountpoint):
        raise Invalid("mount point contains disallowed characters: %r" % (mountpoint,))
    if not mountpoint.startswith(AUTOMOUNT_DIR + "/"):
        raise Invalid("mount point must be strictly under %s/" % AUTOMOUNT_DIR)
    rel = mountpoint[len(AUTOMOUNT_DIR) + 1:]
    if "/" in rel or rel in ("", ".", "..") or ".." in rel or not SLUG_RE.match(rel):
        raise Invalid("invalid mount point slug: %r" % (mountpoint,))
    norm = os.path.normpath(mountpoint)
    if norm != mountpoint or norm in CRITICAL_MOUNTS:
        raise Invalid("mount point is not canonical: %r" % (mountpoint,))
    real_base = os.path.normpath(automount_dir)
    real_target = os.path.join(real_base, rel)
    stop = os.path.normpath(root) if root else "/"
    _ensure_no_symlinks(real_target, stop_at=stop)
    if os.path.lexists(real_target):
        st = os.lstat(real_target)
        if not stat.S_ISDIR(st.st_mode):
            raise Invalid("mount point exists and is not a directory: %s" % mountpoint)
    return norm, real_target


def write_atomic(path, text, mode=0o644):
    """Atomically write `text` to regular file `path` after os.lstat symlink/type checks."""
    parent = os.path.dirname(path)
    if not os.path.lexists(parent):
        raise Failed("parent directory does not exist: %s" % parent)
    pst = os.lstat(parent)
    if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
        raise Invalid("refusing write under non-directory or symlink: %s" % parent)
    if os.path.lexists(path):
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise Invalid("refusing to overwrite symlink or non-regular file: %s" % path)
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if os.geteuid() == 0:
            os.chown(tmp, 0, 0)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    st_after = os.lstat(path)
    if stat.S_ISLNK(st_after.st_mode) or not stat.S_ISREG(st_after.st_mode):
        raise Invalid("post-write check failed (not a regular file): %s" % path)


def parse_fstab(text):
    """Parse fstab lines into [(raw_line, entry_dict_or_None)]."""
    rows = []
    for raw in text.splitlines(keepends=True):
        s = raw.strip()
        if not s or s.startswith("#"):
            rows.append((raw, None))
            continue
        parts = s.split()
        if len(parts) < 2:
            rows.append((raw, {"parse_error": "too few fields", "raw": s}))
            continue
        if len(parts) > 6:
            rows.append((raw, {"parse_error": "too many fields", "raw": s}))
            continue
        fsname = _unescape_fstab(parts[0])
        mp = _unescape_fstab(parts[1])
        fstype = parts[2] if len(parts) >= 3 else "auto"
        opts = parts[3] if len(parts) >= 4 else "defaults"
        freq = parts[4] if len(parts) >= 5 else "0"
        passno = parts[5] if len(parts) >= 6 else "0"
        rows.append((raw, {
            "fsname": fsname, "dir": mp, "fstype": fstype, "opts": opts,
            "freq": freq, "passno": passno,
        }))
    return rows


def verify_fstab_text(text):
    """Structural check on fstab text before external verification."""
    seen_dirs = {}
    for idx, (_raw, entry) in enumerate(parse_fstab(text), 1):
        if entry is None:
            continue
        if entry.get("parse_error"):
            raise Failed("fstab parse error on line %d: %s" % (idx, entry["parse_error"]))
        for k in ("freq", "passno"):
            if not entry[k].isdigit() or int(entry[k]) > 9:
                raise Failed("fstab invalid %s on line %d: %r" % (k, idx, entry[k]))
        d = entry["dir"]
        if d not in ("none", "swap") and entry["fstype"] != "swap":
            if d in seen_dirs:
                raise Failed("fstab duplicate mount point %s (lines %d and %d)" % (d, seen_dirs[d], idx))
            seen_dirs[d] = idx


def _match_uuid(fsname, uuid):
    if not fsname.upper().startswith("UUID="):
        return False
    val = fsname.split("=", 1)[1].strip('"').strip("'")
    return val.lower() == uuid.lower()


def _is_critical_entry(entry):
    return (entry["dir"] in CRITICAL_MOUNTS
            or entry["fstype"] == "swap"
            or entry["dir"] in ("swap", "none"))


class Paths:
    def __init__(self, mount_options=MOUNT_OPTIONS, state_dir=STATE_DIR, devdir=None,
                 fstab=FSTAB, fstab_backups=FSTAB_BACKUP_DIR, automount_dir=AUTOMOUNT_DIR,
                 root="", mountinfo="/proc/self/mountinfo"):
        self.mount_options = mount_options
        self.state_dir = state_dir
        self.devdir = devdir           # tests: /dev/X → <devdir>/X, a plain image file
        self.fstab = fstab
        self.fstab_backups = fstab_backups
        self.automount_dir = automount_dir
        self.root = root
        self.mountinfo = mountinfo

    @classmethod
    def under(cls, root, devdir):
        mi = os.path.join(root, "proc", "self", "mountinfo")
        return cls(root + MOUNT_OPTIONS, root + STATE_DIR, devdir,
                   fstab=root + FSTAB, fstab_backups=root + FSTAB_BACKUP_DIR,
                   automount_dir=root + AUTOMOUNT_DIR, root=root, mountinfo=mi)

    @property
    def backups(self):
        return os.path.join(self.state_dir, "backups")

    @property
    def log_file(self):
        return os.path.join(self.state_dir, "changes.log")


def _probe_child_limits(as_limit=PROBE_AS_LIMIT, cpu_limit=PROBE_CPU_LIMIT):
    for res, val in (
        (resource.RLIMIT_AS, as_limit),
        (resource.RLIMIT_CPU, cpu_limit),
        (resource.RLIMIT_CORE, 1),
    ):
        try:
            _soft, hard = resource.getrlimit(res)
            lim = val if hard in (resource.RLIM_INFINITY, -1) else min(val, hard)
            resource.setrlimit(res, (lim, lim))
        except (OSError, ValueError):
            pass


def probe_fd_bounded(fd, device="", timeout=PROBE_TIMEOUT_S, as_limit=PROBE_AS_LIMIT):
    """Run probe_ntfs in an isolated -I -B child process with RLIMIT_AS and short timeout."""
    cmd = [sys.executable, "-I", "-B", os.path.realpath(__file__), "--probe-fd", str(fd)]
    try:
        res = subprocess.run(
            cmd,
            pass_fds=(fd,),
            close_fds=True,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            preexec_fn=lambda: _probe_child_limits(as_limit=as_limit),
        )
    except subprocess.TimeoutExpired:
        out = probe_ntfs_error("NTFS probe timed out")
        if device:
            out["device"] = device
        return out
    except OSError as e:
        out = probe_ntfs_error("NTFS probe failed: %s" % (e.strerror or e))
        if device:
            out["device"] = device
        return out
    if res.returncode != 0:
        out = probe_ntfs_error("NTFS probe stopped safely (exit %d)" % res.returncode)
        if device:
            out["device"] = device
        return out
    try:
        out = json.loads(res.stdout)
        if not isinstance(out, dict):
            raise ValueError("expected JSON object")
    except (ValueError, TypeError):
        out = probe_ntfs_error("NTFS probe returned invalid data")
    if device:
        out["device"] = device
    return out


class DiskMgmt:
    def __init__(self, paths=None, verify_fstab=None, findmnt_cmd="findmnt"):
        self.paths = paths or Paths()
        self.lock = threading.Lock()   # one SetNtfsDriver / SetFstabAutomount at a time
        self.verify_fstab_hook = verify_fstab
        self.findmnt_cmd = findmnt_cmd

    def device_file(self, device):
        if not isinstance(device, str) or not DEV_RE.match(device):
            raise Invalid("not a disk device name: %r" % (device,))
        if self.paths.devdir:
            p = os.path.join(self.paths.devdir, device[5:].replace("/", "_"))
            if not os.path.isfile(p):
                raise Invalid("%s does not exist" % device)
            return p
        real = os.path.realpath(device)
        try:
            st = os.stat(real)
        except OSError:
            raise Invalid("%s does not exist" % device) from None
        if not stat.S_ISBLK(st.st_mode):
            raise Invalid("%s is not a block device" % device)
        return real

    def probe(self, device):
        path = self.device_file(device)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | getattr(os, "O_NOATIME", 0))
        except PermissionError:
            fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
        except OSError as e:
            return dict(probe_ntfs_error("could not open %s: %s" % (device, e.strerror or e)), device=device)
        try:
            return probe_fd_bounded(fd, device=device)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    def driver_state(self):
        p = self.paths.mount_options
        try:
            with open(p, encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            text = None
        return {"driver": read_driver(text), "file": p, "exists": text is not None,
                "base": sha256_file(p), "line": next((ln.strip() for s, ln in _sections(text or "")
                                                      if s == "defaults" and LINE_RE.match(ln)), "")}

    def set_driver(self, driver, base):
        with self.lock:                # calls run in threads: two must never both pass the base check (M-10)
            return self._set_driver(driver, base)

    def _set_driver(self, driver, base):
        p = self.paths.mount_options
        if sha256_file(p) != base:
            raise Changed("%s changed since it was read: look again" % p)
        try:
            with open(p, encoding="utf-8") as f:
                old = f.read()
        except FileNotFoundError:
            old = None
        new = edit_driver(old, driver)
        if new == old:
            return {"driver": driver, "changed": False, "backup": ""}
        bk = ""
        if old is not None:
            bk = self._backup(old)
            self._trim_backups()
        if new is None:
            os.unlink(p)
        else:
            os.makedirs(os.path.dirname(p), mode=0o755, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".mount_options.", dir=os.path.dirname(p))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(new)
            os.chmod(tmp, 0o644)
            os.replace(tmp, p)
        return {"driver": driver, "changed": True, "backup": bk, "removed": new is None}

    def _backup(self, text):
        """A NEW backup file (never an existing one, never through a link): two changes in the same second
        each keep their own copy (`.<time>`, then `.<time>-001`, ...; they sort in order)."""
        os.makedirs(self.paths.backups, mode=0o755, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        for n in range(1000):
            bk = os.path.join(self.paths.backups, "mount_options.conf.%s%s" % (stamp, "-%03d" % n if n else ""))
            try:
                fd = os.open(bk, flags, 0o644)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            return bk
        raise Failed("no free backup name in %s" % self.paths.backups)

    def _trim_backups(self):
        try:
            names = sorted(n for n in os.listdir(self.paths.backups) if n.startswith("mount_options.conf."))
        except OSError:
            return
        for n in names[:-KEEP_BACKUPS]:
            try:
                os.unlink(os.path.join(self.paths.backups, n))
            except OSError:
                pass

    # --- fstab startup auto-mount (M-19)
    def _active_mounts(self):
        """Return ({mountpoint: (source, fstype)}) from mountinfo if readable."""
        mi = self.paths.mountinfo
        out = {}
        if not mi or not os.path.exists(mi):
            return out
        try:
            with open(mi, encoding="utf-8", errors="surrogateescape") as f:
                for ln in f:
                    parts = ln.split()
                    if " - " not in ln or len(parts) < 6:
                        continue
                    tail = ln.split(" - ", 1)[1].split()
                    mp = _unescape_fstab(parts[4])
                    fstype = tail[0] if tail else ""
                    src = _unescape_fstab(tail[1]) if len(tail) > 1 else ""
                    out[mp] = (src, fstype)
        except OSError:
            pass
        return out

    def _uuid_active_critical(self, uuid):
        """Check mountinfo for an active critical mount belonging to `uuid`."""
        if self.paths.root:
            return None
        by_uuid = os.path.join("/dev/disk/by-uuid", uuid)
        dev = os.path.realpath(by_uuid) if os.path.exists(by_uuid) else ""
        for mp, (src, fstype) in self._active_mounts().items():
            if mp in CRITICAL_MOUNTS or fstype == "swap":
                if dev and os.path.realpath(src) == dev:
                    return mp
        return None

    def fstab_state(self, uuid=""):
        if uuid:
            uuid = validate_uuid(uuid)
        p = self.paths.fstab
        if os.path.lexists(p):
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise Invalid("%s is a symlink or not a regular file" % p)
            with open(p, encoding="utf-8", errors="surrogateescape") as f:
                text = f.read()
        else:
            text = None
        entries = [e for _raw, e in parse_fstab(text or "") if e is not None and not e.get("parse_error")]
        automount = custom = None
        critical = bool(uuid and self._uuid_active_critical(uuid))
        used_mounts = {}
        for e in entries:
            used_mounts[e["dir"]] = e["fsname"]
            if uuid and _match_uuid(e["fsname"], uuid):
                if _is_critical_entry(e):
                    critical = True
                if e["dir"].startswith(AUTOMOUNT_DIR + "/"):
                    automount = e
                else:
                    custom = e
        return {
            "file": p,
            "exists": text is not None,
            "base": sha256_file(p),
            "uuid": uuid,
            "enabled": automount is not None,
            "mountpoint": automount["dir"] if automount else "",
            "options": automount["opts"] if automount else AUTOMOUNT_OPTS,
            "custom": custom,
            "critical": critical,
            "used_mounts": used_mounts,
        }

    def set_fstab_automount(self, uuid, mountpoint, enabled, base):
        with self.lock:
            return self._set_fstab_automount(uuid, mountpoint, bool(enabled), base)

    def _set_fstab_automount(self, uuid, mountpoint, enabled, base):
        uuid = validate_uuid(uuid)
        p = self.paths.fstab
        if p == FSTAB:
            if _in_agent_env() or _in_test_env():
                raise Invalid("refusing to modify real /etc/fstab from an agent or test environment")
        _ensure_no_symlinks(p, stop_at=self.paths.root or "/")
        if sha256_file(p) != base:
            raise Changed("%s changed since it was read: look again" % p)
        old_mode = 0o644
        if os.path.lexists(p):
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise Invalid("refusing to modify symlink or non-regular file %s" % p)
            old_mode = stat.S_IMODE(st.st_mode) or 0o644
            with open(p, encoding="utf-8", errors="surrogateescape") as f:
                old_text = f.read()
        else:
            old_text = None

        crit_mp = self._uuid_active_critical(uuid)
        if crit_mp:
            raise Invalid("refusing to modify active critical mount %s" % crit_mp)
        rows = parse_fstab(old_text or "")
        for _raw, e in rows:
            if e is None or e.get("parse_error"):
                continue
            if _match_uuid(e["fsname"], uuid) and _is_critical_entry(e):
                raise Invalid("refusing to modify critical system or swap mount %s" % e["dir"])

        created_dir = None
        if enabled:
            norm_mp, real_mp = validate_mountpoint(mountpoint, root=self.paths.root,
                                                   automount_dir=self.paths.automount_dir)
            for _raw, e in rows:
                if e is None or e.get("parse_error"):
                    continue
                if _match_uuid(e["fsname"], uuid) and not e["dir"].startswith(AUTOMOUNT_DIR + "/"):
                    raise Invalid("UUID=%s already has an fstab entry at %s" % (uuid, e["dir"]))
                if e["dir"] == norm_mp and not _match_uuid(e["fsname"], uuid):
                    raise Invalid("mount point %s is already used by %s" % (norm_mp, e["fsname"]))
            if os.path.isdir(real_mp) and not os.path.ismount(real_mp) and os.listdir(real_mp):
                raise Invalid("mount point %s exists and is not empty" % norm_mp)
            line = "UUID=%s  %s  auto  %s  0  0\n" % (uuid, _escape_fstab(norm_mp), AUTOMOUNT_OPTS)
            kept = []
            already = False
            for raw, e in rows:
                if e is not None and not e.get("parse_error") and _match_uuid(e["fsname"], uuid) and \
                        e["dir"].startswith(AUTOMOUNT_DIR + "/"):
                    if not already and e["dir"] == norm_mp and e["fstype"] == "auto" and \
                            e["opts"] == AUTOMOUNT_OPTS and e["freq"] == "0" and e["passno"] == "0":
                        kept.append(raw)
                        already = True
                    continue
                kept.append(raw)
            if already and len(kept) == len(rows):
                self._ensure_mount_dir(real_mp)
                return {"changed": False, "enabled": True, "mountpoint": norm_mp, "options": AUTOMOUNT_OPTS,
                        "backup": ""}
            if kept and not kept[-1].endswith("\n"):
                kept[-1] = kept[-1] + "\n"
            kept.append(line)
            new_text = "".join(kept)
            created_dir = self._ensure_mount_dir(real_mp)
            target_mp = norm_mp
            removed_mps = []
        else:
            kept = []
            removed_mps = []
            for raw, e in rows:
                if e is not None and not e.get("parse_error") and _match_uuid(e["fsname"], uuid) and \
                        e["dir"].startswith(AUTOMOUNT_DIR + "/") and not _is_critical_entry(e):
                    removed_mps.append(e["dir"])
                    continue
                kept.append(raw)
            if not removed_mps:
                return {"changed": False, "enabled": False, "mountpoint": "", "options": AUTOMOUNT_OPTS,
                        "backup": ""}
            new_text = "".join(kept)
            target_mp = None

        parent = os.path.dirname(p)
        os.makedirs(parent, mode=0o755, exist_ok=True)
        pst = os.lstat(parent)
        if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
            if created_dir:
                self._cleanup_empty_dir(created_dir)
            raise Invalid("refusing write under non-directory or symlink: %s" % parent)
        fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(p) + ".", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(new_text)
                f.flush()
                os.fsync(f.fileno())
            if os.geteuid() == 0:
                os.chown(tmp, 0, 0)
            os.chmod(tmp, old_mode)
            self._verify_fstab(tmp, target_mp=target_mp)
        except Exception as e:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            if created_dir:
                self._cleanup_empty_dir(created_dir)
            raise Failed("fstab verification failed (nothing changed): %s" % e) from None

        bk = ""
        if old_text is not None:
            bk = self._backup_fstab(old_text, mode=(old_mode & 0o600) or 0o600)
            self._trim_fstab_backups()
        try:
            if os.path.lexists(p):
                st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                    raise Invalid("refusing to overwrite symlink or non-regular file %s" % p)
            os.replace(tmp, p)
            st_after = os.lstat(p)
            if stat.S_ISLNK(st_after.st_mode) or not stat.S_ISREG(st_after.st_mode):
                raise Invalid("post-write check failed (not a regular file): %s" % p)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            if created_dir:
                self._cleanup_empty_dir(created_dir)
            raise

        if not self.paths.root:
            try:
                self._reload_systemd()
            except Exception as e:
                try:
                    if old_text is None:
                        if os.path.lexists(p):
                            os.unlink(p)
                    else:
                        write_atomic(p, old_text, mode=old_mode)
                    try:
                        self._reload_systemd()
                    except Exception:
                        pass
                except Exception as rb_err:
                    raise Failed("%s (rollback also failed: %s)" % (e, rb_err)) from None
                if created_dir:
                    self._cleanup_empty_dir(created_dir)
                raise Failed("rolled back %s after daemon-reload error: %s" % (p, e)) from None

        if not enabled:
            for mp in removed_mps:
                try:
                    _, real_rm = validate_mountpoint(mp, root=self.paths.root,
                                                     automount_dir=self.paths.automount_dir)
                    self._cleanup_empty_dir(real_rm)
                except (Invalid, OSError):
                    pass
        return {
            "changed": True,
            "enabled": enabled,
            "mountpoint": target_mp or (removed_mps[0] if removed_mps else ""),
            "options": AUTOMOUNT_OPTS,
            "backup": bk,
            "file": p,
        }

    def _cleanup_empty_dir(self, real_dir):
        try:
            if not os.path.lexists(real_dir):
                return
            st = os.lstat(real_dir)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                return
            if os.path.ismount(real_dir):
                return
            os.rmdir(real_dir)
        except OSError:
            pass

    def _ensure_mount_dir(self, real_mp):
        stop = os.path.normpath(self.paths.root) if self.paths.root else "/"
        _ensure_no_symlinks(real_mp, stop_at=stop)
        existed = os.path.lexists(real_mp)
        os.makedirs(real_mp, mode=0o755, exist_ok=True)
        _ensure_no_symlinks(real_mp, stop_at=stop)
        st = os.lstat(real_mp)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise Invalid("mount point is not a real directory: %s" % real_mp)
        return None if existed else real_mp

    def _backup_fstab(self, text, mode=0o600):
        bdir = self.paths.fstab_backups
        stop = os.path.normpath(self.paths.root) if self.paths.root else "/"
        _ensure_no_symlinks(bdir, stop_at=stop)
        os.makedirs(bdir, mode=0o700, exist_ok=True)
        _ensure_no_symlinks(bdir, stop_at=stop)
        os.chmod(bdir, 0o700)
        bst = os.lstat(bdir)
        if stat.S_ISLNK(bst.st_mode) or not stat.S_ISDIR(bst.st_mode):
            raise Invalid("backup path is not a real directory: %s" % bdir)
        if os.geteuid() == 0 and (bst.st_uid != 0 or (stat.S_IMODE(bst.st_mode) & 0o077) != 0):
            raise Invalid("backup directory ownership/permissions unsafe: %s" % bdir)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
        for n in range(1000):
            bk = os.path.join(bdir, "fstab.%s%s" % (stamp, "-%03d" % n if n else ""))
            try:
                fd = os.open(bk, flags, mode)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            return bk
        raise Failed("no free backup name in %s" % bdir)

    def _trim_fstab_backups(self):
        try:
            names = sorted(n for n in os.listdir(self.paths.fstab_backups) if n.startswith("fstab."))
        except OSError:
            return
        for n in names[:-KEEP_BACKUPS]:
            try:
                os.unlink(os.path.join(self.paths.fstab_backups, n))
            except OSError:
                pass

    def _verify_fstab(self, fstab_path, target_mp=None):
        with open(fstab_path, encoding="utf-8", errors="surrogateescape") as f:
            verify_fstab_text(f.read())
        if self.verify_fstab_hook is not None:
            self.verify_fstab_hook(fstab_path, target_mp)
            return

        def _core_limit():
            try:
                import resource
                resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
            except Exception:
                pass

        try:
            r = subprocess.run([self.findmnt_cmd, "--verify", "--tab-file", fstab_path],
                               capture_output=True, text=True, timeout=15,
                               stdin=subprocess.DEVNULL, preexec_fn=_core_limit)
        except FileNotFoundError:
            return
        except (OSError, subprocess.SubprocessError) as e:
            raise Failed("findmnt --verify failed: %s" % e) from None
        out = (r.stdout or "") + "\n" + (r.stderr or "")
        if r.returncode < 0 or re.search(r"parse error at|\b[1-9]\d* parse errors?\b", out, re.I):
            raise Failed("findmnt --verify rejected fstab: %s" % out.strip()[:240])
        if not self.paths.root:
            if r.returncode != 0 or any("[E]" in ln for ln in out.splitlines()):
                raise Failed("findmnt --verify failed (rc=%d): %s" % (r.returncode, out.strip()[:240]))
        else:
            bad = [ln.strip() for ln in out.splitlines() if "[E]" in ln and "unreachable on boot required" not in ln]
            if bad:
                raise Failed("findmnt --verify failed: %s" % "; ".join(bad)[:240])

    def _reload_systemd(self):
        r = subprocess.run(["systemctl", "daemon-reload"], capture_output=True, text=True,
                           timeout=30, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            raise Failed("systemctl daemon-reload failed: %s" % (r.stderr.strip() or r.returncode))


def probe_ntfs_error(text):
    out = {"ntfs": False, "error": text}
    out["state"] = "unknown"
    return out


def _load_automation():
    try:
        from nfua_common import automation
        return automation
    except (ImportError, OSError, ValueError, SyntaxError):
        here = os.path.dirname(os.path.realpath(__file__))
        if (os.path.isfile(os.path.join(here, "nfua_common", "__init__.py"))
                and os.path.isfile(os.path.join(here, "nfua_common", "automation.py"))):
            if here not in sys.path:
                sys.path.insert(0, here)
            try:
                from nfua_common import automation
                return automation
            except (ImportError, OSError, ValueError, SyntaxError):
                pass
        return None


_automation = _load_automation()
MAX_DEPTH = _automation.MAX_DEPTH if _automation is not None else 128


def _agent_label():
    mod = _automation if _automation is not None else _load_automation()
    if mod is None:
        return "automation session"
    try:
        return mod.label()
    except (RuntimeError, ImportError, OSError, ValueError, SyntaxError):
        return "automation session"


def _in_agent_env():
    mod = _automation if _automation is not None else _load_automation()
    if mod is None:
        return True
    try:
        return mod.in_environ()
    except (RuntimeError, ImportError, OSError, ValueError, SyntaxError):
        return True


def agent_in_tree(pid, stop_pid=1, proc="/proc"):
    """The pid of the first process from `pid` up to (not including) `stop_pid` whose environment
    has an agent-session marker variable, or -1 when a process cannot be read (fail closed: a /proc
    read error, a caller that exited or was reparented mid-walk, a torn stat line), else None."""
    mod = _automation if _automation is not None else _load_automation()
    if mod is None:
        return -1
    try:
        return mod.in_tree(pid, stop_pid=stop_pid, proc=proc, max_depth=MAX_DEPTH)
    except (RuntimeError, ImportError, OSError, ValueError, SyntaxError):
        return -1


def agent_words(who):
    """The refusal text for agent_in_tree's answer (-1 = the caller's process tree could not be read)."""
    lab = _agent_label()
    if who == -1:
        return UNREADABLE_WORDS % lab
    return AGENT_WORDS % (lab, who)


class PolkitAuthority:
    def __init__(self, conn):
        self.conn = conn

    def check(self, sender, action, interactive):
        from gi.repository import GLib
        subject = ("system-bus-name", {"name": GLib.Variant("s", sender)})
        try:
            r = self.conn.call_sync("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                                    "org.freedesktop.PolicyKit1.Authority", "CheckAuthorization",
                                    GLib.Variant("((sa{sv})sa{ss}us)", (subject, action, {}, 1 if interactive else 0, "")),
                                    GLib.VariantType("((bba{ss}))"), 0, 300000, None)
        except GLib.Error as e:
            return "no", "polkit: %s" % e.message
        ok, challenge, details = r.unpack()[0]
        if ok:
            return "yes", ""
        if details.get("polkit.dismissed"):
            return "dismissed", "the password prompt was closed"
        return "no", "not authorized" + (" (a password is needed)" if challenge else "")


class FileAuthority:
    """Tests: polkit's answers from a JSON file {"deny": [...], "dismiss": [...]} (actions)."""

    def __init__(self, path):
        if not _allow_test_switches():
            raise PermissionError("FileAuthority is only allowed inside a test harness")
        self.path = path
        self.asked = []

    def check(self, sender, action, interactive):
        self.asked.append(action)
        try:
            with open(self.path) as f:
                pk = json.load(f)
        except (OSError, ValueError):
            pk = {}
        with open(self.path + ".asked", "a") as f:
            f.write(action + "\n")
        if action in pk.get("dismiss", []):
            return "dismissed", "the password prompt was closed"
        if action in pk.get("deny", []):
            return "no", "not authorized"
        return "yes", ""


class Service:
    def __init__(self, conn, logic, authority, stop_pid=1, idle=IDLE_SECONDS, on_idle=None):
        from gi.repository import Gio
        self.conn = conn
        self.dm = logic
        self.authority = authority
        self.stop_pid = stop_pid
        self.idle = idle
        self.on_idle = on_idle
        self.busy = 0
        self.slots = threading.BoundedSemaphore(MAX_CALLS)
        self.last = time.monotonic()
        info = Gio.DBusNodeInfo.new_for_xml(XML)
        self.reg = conn.register_object(OBJ, info.interfaces[0], self._call, None, None)

    def _caller(self, sender):
        from gi.repository import GLib
        out = []
        for m in ("GetConnectionUnixProcessID", "GetConnectionUnixUser"):
            r = self.conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", m,
                                    GLib.Variant("(s)", (sender,)), GLib.VariantType("(u)"), 0, 5000, None)
            out.append(r.unpack()[0])
        return out

    def log(self, uid, pid, method, args, result):
        line = "%s uid=%s pid=%s %s %s -> %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), uid, pid, method,
                                                    json.dumps(list(args))[:300], str(result).replace("\n", " ")[:300])
        try:
            os.makedirs(self.dm.paths.state_dir, mode=0o755, exist_ok=True)
            with open(self.dm.paths.log_file, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass

    def _call(self, conn, sender, path, iface, method, params, invocation):
        # At most MAX_CALLS calls at once (each is a thread, a slow one waits up to 5 min on polkit): any caller
        # on the bus could otherwise start threads without end (M-1). The next one gets Busy at once.
        if not self.slots.acquire(blocking=False):
            invocation.return_dbus_error(ERR + "Busy", BUSY_WORDS % MAX_CALLS)
            return
        self.busy += 1
        self.last = time.monotonic()
        try:
            threading.Thread(target=self._work, args=(sender, method, params.unpack(), invocation),
                             daemon=True).start()
        except Exception as e:                         # noqa: BLE001 - no thread: answer now, free the slot
            self.busy -= 1
            self.slots.release()
            invocation.return_dbus_error(ERR + "Failed", "%s: %s" % (type(e).__name__, e))

    def _finish(self, invocation, value=None, error=None):
        from gi.repository import GLib

        def done():
            if error:
                invocation.return_dbus_error(ERR + error[0], error[1])
            else:
                invocation.return_value(value)
            self.busy -= 1
            self.slots.release()
            self.last = time.monotonic()
            return False
        GLib.idle_add(done)

    def _work(self, sender, method, args, invocation):
        from gi.repository import GLib
        uid = pid = "?"
        action = ACTIONS.get(method)
        try:
            if action is None:
                raise Invalid("unknown method %s" % method)
            pid, uid = self._caller(sender)
            if action != ACTION_READ:
                who = agent_in_tree(pid, self.stop_pid)
                if who is not None:
                    self.log(uid, pid, method, args, "refused (%s, pid %s)" % (_agent_label(), who))
                    return self._finish(invocation, error=("AutomationSession", agent_words(who)))
            verdict, why = self.authority.check(sender, action, action != ACTION_READ)
            if verdict != "yes":
                if action != ACTION_READ:
                    self.log(uid, pid, method, args, verdict)
                return self._finish(invocation, error=("Dismissed" if verdict == "dismissed" else "NotAuthorized",
                                                       why or "not authorized"))
            if method == "ProbeNtfs":
                value = json.dumps(self.dm.probe(args[0]))
            elif method == "GetNtfsDriver":
                value = json.dumps(self.dm.driver_state())
            elif method == "SetNtfsDriver":
                res = self.dm.set_driver(args[0], args[1])
                self.log(uid, pid, method, args, "done %s" % json.dumps(res))
                self.conn.emit_signal(None, OBJ, IFACE, "Changed", GLib.Variant("(s)", ("ntfs-driver",)))
                value = json.dumps(res)
            elif method == "GetFstabAutomount":
                value = json.dumps(self.dm.fstab_state(args[0]))
            elif method == "SetFstabAutomount":
                res = self.dm.set_fstab_automount(args[0], args[1], args[2], args[3])
                self.log(uid, pid, method, args, "done %s" % json.dumps(res))
                self.conn.emit_signal(None, OBJ, IFACE, "Changed", GLib.Variant("(s)", ("fstab",)))
                value = json.dumps(res)
            else:
                raise Invalid("unknown method %s" % method)
            return self._finish(invocation, value=GLib.Variant("(s)", (value,)))
        except Invalid as e:
            if action and action != ACTION_READ:
                self.log(uid, pid, method, args, "invalid: %s" % e)
            return self._finish(invocation, error=("Invalid", str(e)))
        except Changed as e:
            self.log(uid, pid, method, args, "changed: %s" % e)
            return self._finish(invocation, error=("Changed", str(e)))
        except Exception as e:                         # never leave a caller hanging
            self.log(uid, pid, method, args, "error: %r" % e)
            return self._finish(invocation, error=("Failed", "%s: %s" % (type(e).__name__, e)))

    def idle_check(self):
        if self.busy == 0 and time.monotonic() - self.last > self.idle:
            if self.on_idle:
                self.on_idle()
            return False
        return True


def serve(conn, svc_logic, authority, stop_pid=1, idle=IDLE_SECONDS):
    from gi.repository import Gio, GLib
    loop = GLib.MainLoop()
    svc = Service(conn, svc_logic, authority, stop_pid=stop_pid, idle=idle, on_idle=loop.quit)
    Gio.bus_own_name_on_connection(conn, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, lambda *_: loop.quit())
    GLib.timeout_add_seconds(5, svc.idle_check)
    return loop, svc


def main(argv):
    if argv[:1] == ["--probe-fd"] and len(argv) == 2:
        try:
            fd = int(argv[1])
        except ValueError:
            return 2
        with os.fdopen(fd, "rb", buffering=0) as f:
            print(json.dumps(probe_ntfs(f)))
        return 0
    if argv[:1] == ["--probe"] and len(argv) == 2:              # the reader alone (read-only)
        with open(argv[1], "rb", buffering=0) as f:
            print(json.dumps(probe_ntfs(f), indent=1))
        return 0
    if argv[:1] == ["--test-bus"]:                               # tests: a private bus, a fake root
        if not _allow_test_switches():
            print("dmservice: --test-bus is disabled outside test harnesses", file=sys.stderr)
            return 2
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("--test-bus", required=True)
        ap.add_argument("--root", required=True)
        ap.add_argument("--devdir", required=True)
        ap.add_argument("--polkit", required=True)
        ap.add_argument("--stop-pid", type=int, default=1)
        a = ap.parse_args(argv)
        if "system_bus_socket" in a.test_bus or not a.test_bus.startswith("unix:path="):
            print("dmservice: refusing a bus that looks like the system bus", file=sys.stderr)
            return 2
        if not a.root or os.path.realpath(a.root) == "/":
            print("dmservice: a test root is needed", file=sys.stderr)
            return 2
        from gi.repository import Gio
        conn = Gio.DBusConnection.new_for_address_sync(
            a.test_bus, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
            Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        loop, _svc = serve(conn, DiskMgmt(Paths.under(a.root, a.devdir)), FileAuthority(a.polkit),
                           stop_pid=a.stop_pid, idle=3600)
        print("READY", flush=True)
        loop.run()
        return 0
    if argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    if os.geteuid() != 0:
        print("nfua-diskmgmt-service: runs as root, started by the system bus", file=sys.stderr)
        return 2
    os.umask(0o022)
    from gi.repository import Gio
    conn = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
    loop, _svc = serve(conn, DiskMgmt(), PolkitAuthority(conn))
    loop.run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
