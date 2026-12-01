"""Write a disk image to a USB drive (no Qt). The window is writerwin.py; the command line only
looks and plans (`--image-info`, `--targets`, `--write IMG --to DEV --dry-run`).

    inspect(path)              what the image is: size, compression, hybrid ISO / raw disk image /
                               plain ISO (no boot record: an exact copy would not start), label,
                               whether it carries an EFI System Partition
    targets(lay)               every disk with the reason it may not be written (removable / USB
                               only; never the running system, a protected disk or a kept backup)
    plan(lay, info, device)    the write as a plan: what is erased, the udisks calls, the question
    execute(plan, ...)         unmount (udisks) → Block.OpenForRestore (polkit) → copy with progress
                               → flush → Block.OpenForBackup → read back and compare SHA-256
    eject(device)              unmount what got mounted again, then Drive.PowerOff (safe removal)

Mode 1 only: "Image (exact copy)". Mode 2 ("Files", for images that are not hybrid) is planned in
the README, not built.

Never dd, never sudo / pkexec, never a raw open() of /dev: the only way to the device is the file
descriptor udisks hands out after polkit agreed. An automation session, $NFUA_DISKMGMT_READONLY and the
test harness reach only the stand-in udisks (udisks.gate)."""

import bz2
import gzip
import hashlib
import lzma
import os
import shutil
import struct
import subprocess
import time

import actions
import disks
import udisks

MiB = 1024 * 1024
GiB = 1024 ** 3
CHUNK = 4 * MiB
SYNC_EVERY = 64 * MiB         # flush often: progress then follows the drive, not the page cache
TYPED_ABOVE = 64 * GiB        # bigger drives need the model typed (likely not a throwaway stick)
EXTS = (".iso", ".img", ".raw", ".bin", ".img.xz", ".iso.xz", ".raw.xz", ".img.gz", ".iso.gz",
        ".raw.gz", ".img.bz2", ".img.zst", ".iso.zst", ".raw.zst")
KINDS = {"hybrid": "Hybrid ISO (bootable from USB)",
         "raw": "Disk image (exact copy)",
         "iso": "ISO without a USB boot record",
         "unknown": "Unknown image (no partition table found)"}
NOT_USABLE = ("The drive is not usable until an image is written to it again or it is formatted "
              "(Disk Management > Format).")


class Refused(Exception):
    pass


# --------------------------------------------------------------------------------- the image
def compression(path):
    p = path.lower()
    for ext, kind in ((".xz", "xz"), (".gz", "gz"), (".bz2", "bz2"), (".zst", "zst")):
        if p.endswith(ext):
            return kind
    return ""


def _zstd():
    try:
        from compression import zstd           # Python 3.14
        return zstd
    except ImportError:
        return None


def open_image(path):
    """A binary stream of the image's bytes (decompressed)."""
    c = compression(path)
    if c == "xz":
        return lzma.open(path, "rb")
    if c == "gz":
        return gzip.open(path, "rb")
    if c == "bz2":
        return bz2.open(path, "rb")
    if c == "zst":
        z = _zstd()
        if z is None:
            raise Refused("This Python cannot read .zst images.")
        return z.open(path, "rb")
    return open(path, "rb")


def _xz_size(path):
    """Uncompressed size from the xz index (xz --robot --list), None when unknown."""
    xz = shutil.which("xz", path="/usr/bin:/bin")
    if not xz:
        return None
    try:
        out = subprocess.run([xz, "--robot", "--list", path], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        f = line.split("\t")
        if f[0] == "totals" and len(f) > 4 and f[4].isdigit():
            return int(f[4])
    return None


def _zst_size(path):
    z = _zstd()
    if z is None:
        return None
    try:
        with open(path, "rb") as f:
            head = f.read(64)
        n = z.get_frame_info(head).decompressed_size
        return n if n and n > 0 else None
    except Exception:                          # noqa: BLE001 - a multi-frame file: size unknown
        return None


def data_size(path):
    """(bytes the drive gets, exact) - exact False when only a guess (gzip, bz2)."""
    c = compression(path)
    if not c:
        return os.path.getsize(path), True
    if c == "xz":
        n = _xz_size(path)
    elif c == "zst":
        n = _zst_size(path)
    else:
        n = None
    return n, n is not None


def _mbr_parts(head):
    if len(head) < 512 or head[510:512] != b"\x55\xaa":
        return []
    out = []
    for i in range(4):
        e = head[446 + 16 * i: 462 + 16 * i]
        ptype = e[4]
        start, count = struct.unpack("<II", e[8:16])
        if ptype and count:
            out.append({"type": "0x%02x" % ptype, "start": start, "sectors": count, "boot": e[0] == 0x80})
    return out


def _gpt_esp(head):
    if len(head) < 1024 or head[512:520] != b"EFI PART":
        return None
    lba, count, size = struct.unpack("<QII", head[512 + 72: 512 + 88])
    off = lba * 512
    want = bytes.fromhex("28732ac11ff8d211ba4b00a0c93ec93b")      # C12A7328-F81F-11D2-BA4B-00A0C93EC93B
    for i in range(min(count, 128)):
        e = head[off + i * size: off + i * size + 16]
        if len(e) < 16:
            break
        if e == want:
            return True
    return False


def inspect(path):
    """Facts about the image file. Raises Refused when it is no usable image."""
    if not path:
        raise Refused("Choose an image file.")
    if not os.path.isfile(path):
        raise Refused("%s is not a file." % path)
    try:
        with open_image(path) as f:
            head = f.read(64 * 1024)
    except (OSError, EOFError, lzma.LZMAError) as e:
        raise Refused("Cannot read %s: %s" % (os.path.basename(path), e))
    if len(head) < 1024:
        raise Refused("%s is too small to be a disk image." % os.path.basename(path))
    size, exact = data_size(path)
    iso = head[0x8001:0x8006] == b"CD001"
    label = head[0x8028:0x8048].decode("ascii", "replace").strip() if iso else ""
    parts = _mbr_parts(head)
    gpt = head[512:520] == b"EFI PART"
    protective = len(parts) == 1 and parts[0]["type"] == "0xee"
    esp = bool(_gpt_esp(head)) if gpt else any(p["type"] == "0xef" for p in parts)
    if iso:
        kind = "hybrid" if (parts or gpt) else "iso"
    else:
        kind = "raw" if (parts or gpt) else "unknown"
    return {"path": os.path.abspath(path), "name": os.path.basename(path), "file_size": os.path.getsize(path),
            "size": size, "size_exact": exact, "compression": compression(path), "kind": kind,
            "kind_text": KINDS[kind], "label": label, "partition_table": "GPT" if gpt or protective else
            ("MBR" if parts else ""), "efi": esp, "bios_boot": head[510:512] == b"\x55\xaa"}


def sha256(path, progress=None, cancel=None):
    """SHA-256 of the image FILE as it is on disk (what download pages publish)."""
    h = hashlib.sha256()
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                return None
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
            done += len(b)
            if progress:
                progress(done, total)
    return h.hexdigest()


# --------------------------------------------------------------------------------- the drives
SOFT = ("a bootable", "an EFI System Partition", "holds an installed system", "holds an installed OS")


def target_why(d):
    """'' when disk `d` may be written, else why not (the reasons the window shows)."""
    if d.kind_word != "disk":
        return "Not a disk (an optical drive)."
    if d.refuse:
        return "Refused: %s." % d.refuse
    if not (d.removable or d.tran in ("usb", "mmc")):
        return "Not a removable or USB drive: only those can be written here."
    if d.ro:
        return "The drive is write-protected."
    if not d.size:
        return "No medium in the drive."
    hard = [x for x in d.danger if not x.startswith(SOFT)]
    for v in d.volumes:
        if v.refuse:
            return "Refused: %s is %s." % (v.name, v.refuse)
        hard += [x for x in v.danger if not x.startswith(SOFT) and x not in hard]
    if hard:
        return "Protected: %s." % "; ".join(hard)
    return ""


def targets(lay):
    return [(d, target_why(d)) for d in lay.disks]


def disk_line(d):
    return "%s - %s (%s, %s)" % (d.name, d.display_model, disks.gb(d.size), d.device_type)


def volume_lines(d):
    out = []
    for v in d.volumes:
        bits = [v.name, v.fs_name or "no file system", disks.gb(v.size)]
        if v.mounted:
            bits.append("mounted at %s" % v.mount_point)
        out.append(", ".join(bits))
    return out


def _find_disk(lay, device):
    it = lay.find(device)
    if it is not None and it.kind == "volume":
        it = it.disk
    if it is None or it.kind != "disk":
        raise Refused("%s is not a disk." % device)
    return it


class WritePlan:
    action = "write-image"
    title = "Write Image"

    def __init__(self, info, disk, verify=True):
        self.info = info
        self.disk = disk
        self.device = disk.path
        self.verify = verify
        self.unmounts = [v for v in disk.volumes if v.mounted]
        self.busy = []
        self.erased = volume_lines(disk)
        self.warnings = [x for x in disk.danger] + [x for v in disk.volumes for x in v.danger if x not in disk.danger]
        self.typed = disk.size > TYPED_ABOVE
        self.confirm_word = disk.model or disk.kname
        self.question = "Everything on %s (%s) will be erased." % (disk.display_model, disks.gb(disk.size))
        self.notes = []
        if not info["size_exact"]:
            self.notes.append("The image's unpacked size is known only while writing: the write stops "
                              "if it does not fit.")
        if info["kind"] == "unknown":
            self.notes.append("The image has no partition table: the drive will hold exactly these bytes.")
        self.steps = ["Filesystem.Unmount %s" % v.path for v in self.unmounts]
        self.steps.append("Block.OpenForRestore %s (polkit asks the administrator password)" % disk.path)
        self.steps.append("write %s%s to the drive from its first byte" % (
            disks.gb(info["size"]) if info["size"] else "the unpacked image", "" if not info["compression"]
            else " (unpacked from .%s)" % info["compression"]))
        if verify:
            self.steps.append("Block.OpenForBackup %s, read the written range back, compare SHA-256" % disk.path)

    @property
    def subject(self):
        return "%s (%s)" % (self.disk.name, self.disk.display_model)

    def finger(self):
        d = self.disk
        return [d.path, d.serial, d.wwn, d.size, d.ro]

    def as_dict(self):
        return {"action": self.action, "image": self.info, "target": self.device,
                "drive": {"name": self.disk.name, "model": self.disk.display_model, "size": self.disk.size,
                          "bus": self.disk.device_type, "serial": self.disk.serial},
                "question": self.question, "erased": self.erased, "warnings": self.warnings,
                "notes": self.notes, "typed_confirmation": self.confirm_word if self.typed else None,
                "unmounted_first": [v.name for v in self.unmounts],
                "programs_using_it": [{"pid": p, "program": n, "volume": vol} for p, n, vol in self.busy],
                "udisks_calls": self.steps, "verify": self.verify}


def plan(lay, info, device, verify=True, look_busy=True):
    d = _find_disk(lay, device)
    why = target_why(d)
    if why:
        raise Refused(why)
    if info["kind"] == "iso":
        raise Refused("%s is an ISO without a USB boot record: an exact copy would not start. Writing "
                      "its files (mode \"Files\") is not in this version." % info["name"])
    if info["size"] and info["size"] > d.size:
        raise Refused("The image (%s) is larger than %s (%s)." % (disks.gb(info["size"]), d.display_model,
                                                                   disks.gb(d.size)))
    p = WritePlan(info, d, verify)
    if look_busy and p.unmounts:
        p.busy = actions.busy_programs(lay, p.unmounts)
    return p


def plan_text(p):
    out = ["Write image: %s (%s, %s)" % (p.info["name"], p.info["kind_text"],
                                         disks.gb(p.info["size"]) if p.info["size"] else "size unknown"),
           "To: %s" % disk_line(p.disk), p.question]
    out += ["  erased: %s" % x for x in p.erased]
    out += ["  note: %s" % x for x in p.warnings + p.notes]
    if p.busy:
        out.append("In use by: %s" % ", ".join("%s (%d)" % (n, pid) for pid, n, _v in p.busy))
    if p.typed:
        out.append("Typed confirmation: %s" % p.confirm_word)
    out.append("udisks calls:")
    out += ["  %s" % s for s in p.steps]
    return "\n".join(out)


# --------------------------------------------------------------------------------- the write
class Result:
    def __init__(self):
        self.ok = False
        self.written = 0
        self.verified = None
        self.sha256 = ""
        self.message = ""
        self.unusable = False
        self.cancelled = False

    def as_dict(self):
        return dict(self.__dict__)


def _fresh_check(p, source):
    lay = disks.Layout(source or disks.Source(), read_smart=False, read_ntfs=False)
    try:
        d = _find_disk(lay, p.device)
    except Refused:
        raise Refused("%s is gone (was the drive pulled out?)." % p.device)
    fresh = WritePlan(p.info, d, p.verify)
    if fresh.finger() != p.finger():
        raise Refused("The drive changed since this was planned: nothing was written.")
    why = target_why(d)
    if why:
        raise Refused(why)
    return lay, fresh


def _flush(fd):
    os.fsync(fd)
    try:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except (OSError, AttributeError):
        pass


def execute(p, client=None, source=None, progress=None, cancel=None):
    """Write the plan. progress(phase, done, total) with phase unmount / write / flush / verify.
    Returns a Result (never raises for the drive's sake)."""
    r = Result()
    client = client or udisks.Client()
    why = udisks.gate(client)
    if why:
        r.message = why
        actions.log_change("refused", "write-image", p.subject, "C", detail=why)
        return r
    say = progress or (lambda *a: None)
    try:
        lay, fresh = _fresh_check(p, source)
        objs = client.objects()
        for v in fresh.unmounts:
            say("unmount", 0, 0)
            try:
                client.call(client.block_path(v.path, objs), udisks.I + "Filesystem", "Unmount",
                            udisks.GLib.Variant("(a{sv})", (udisks.opts(),)))
            except udisks.UdisksError as e:
                if e.name == "DeviceBusy":
                    who = actions.busy_programs(lay, [v])
                    raise Refused("%s is in use%s: close it and try again. Nothing was written." % (
                        v.name, (" by " + ", ".join("%s (%d)" % (n, pid) for pid, n, _ in who)) if who else ""))
                raise Refused("Could not unmount %s: %s. Nothing was written." % (v.name, e))
        fd = client.open_fd(p.device, "OpenForRestore", objs)
    except (Refused, udisks.UdisksError) as e:
        r.message = str(e)
        actions.log_change("refused", "write-image", p.subject, "C", detail=r.message)
        return r
    h = hashlib.sha256()
    total = p.info["size"] or 0
    started = False
    t0 = time.monotonic()
    since_sync = 0
    try:
        with open_image(p.info["path"]) as src:
            while True:
                if cancel is not None and cancel.is_set():
                    r.cancelled = True
                    break
                b = src.read(CHUNK)
                if not b:
                    break
                if r.written + len(b) > p.disk.size:
                    raise Refused("The unpacked image is larger than the drive (%s)." % disks.gb(p.disk.size))
                started = True
                view = memoryview(b)
                while view:
                    n = os.write(fd, view)
                    view = view[n:]
                h.update(b)
                r.written += len(b)
                since_sync += len(b)
                if since_sync >= SYNC_EVERY:
                    os.fdatasync(fd)
                    since_sync = 0
                say("write", r.written, total or r.written, time.monotonic() - t0)
        if r.cancelled:
            if started:
                _zero_start(fd)
                r.unusable = True
            r.message = "Cancelled after %s. %s" % (disks.gb(r.written), NOT_USABLE if started else
                                                    "Nothing was written.")
        else:
            say("flush", r.written, r.written, time.monotonic() - t0)
            _flush(fd)
    except Refused as e:
        _zero_start(fd)
        r.unusable = True
        r.message = "%s %s" % (e, NOT_USABLE)
    except (OSError, EOFError, lzma.LZMAError) as e:
        r.unusable = started
        if isinstance(e, (EOFError, lzma.LZMAError)) or getattr(e, "filename", None):
            r.message = "Could not read the image: %s." % e
        else:
            r.message = ("Writing stopped after %s: the drive stopped answering (%s). Was it pulled out?" %
                         (disks.gb(r.written), e.strerror or e))
        if started:
            r.message += " " + NOT_USABLE
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
    r.sha256 = h.hexdigest()
    if r.message:
        actions.log_change("cancelled" if r.cancelled else "failed", "write-image", p.subject, "C",
                           detail="%s: %s" % (p.info["name"], r.message))
        return r
    if p.verify:
        say("verify", 0, r.written, 0)
        try:
            ok = _verify(client, p, r, say, cancel)
        except (OSError, udisks.UdisksError) as e:
            r.message = "Written, but reading it back failed: %s." % e
            actions.log_change("failed", "write-image", p.subject, "C", detail=r.message)
            return r
        if ok is None:
            r.ok = True
            r.message = "Written (%s); the check was cancelled." % disks.gb(r.written)
        elif not ok:
            r.unusable = True
            r.message = ("Verify failed: what the drive returns differs from the image. The drive may be "
                         "faulty or fake (smaller than it says). " + NOT_USABLE)
            actions.log_change("failed", "write-image", p.subject, "C", detail=r.message)
            return r
        else:
            r.ok = True
            r.message = "Written and verified (%s, SHA-256 %s...)." % (disks.gb(r.written), r.sha256[:16])
    else:
        r.ok = True
        r.message = "Written (%s), not verified." % disks.gb(r.written)
    actions.log_change("done", "write-image", p.subject, "C", detail="%s: %s" % (p.info["name"], r.message))
    return r


def _zero_start(fd):
    """A half-written image must not look bootable: zero the first MiB."""
    try:
        os.pwrite(fd, b"\0" * MiB, 0)
        os.fsync(fd)
    except OSError:
        pass


def _verify(client, p, r, say, cancel):
    fd = client.open_fd(p.device, "OpenForBackup")
    h = hashlib.sha256()
    left = r.written
    done = 0
    t0 = time.monotonic()
    try:
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except (OSError, AttributeError):
            pass
        while left:
            if cancel is not None and cancel.is_set():
                return None
            b = os.read(fd, min(CHUNK, left))
            if not b:
                break
            h.update(b)
            left -= len(b)
            done += len(b)
            say("verify", done, r.written, time.monotonic() - t0)
    finally:
        os.close(fd)
    r.verified = not left and h.hexdigest() == r.sha256
    return r.verified


def eject(device, client=None, source=None):
    """Unmount what is mounted on it (the desktop may have mounted the new volumes), then power the
    drive off: safe to pull out. Returns (ok, text)."""
    client = client or udisks.Client()
    why = udisks.gate(client)
    if why:
        return False, why
    try:
        lay = disks.Layout(source or disks.Source(), read_smart=False, read_ntfs=False)
        d = _find_disk(lay, device)
        if target_why(d):
            return False, target_why(d)
        objs = client.objects()
        for v in d.volumes:
            if v.mounted:
                client.call(client.block_path(v.path, objs), udisks.I + "Filesystem", "Unmount",
                            udisks.GLib.Variant("(a{sv})", (udisks.opts(),)))
        client.call(client.drive_path(d.path, objs), udisks.I + "Drive", "PowerOff",
                    udisks.GLib.Variant("(a{sv})", (udisks.opts(),)))
    except (Refused, udisks.UdisksError) as e:
        return False, "Could not eject: %s" % e
    actions.log_change("done", "eject", "%s (%s)" % (d.name, d.display_model), "C")
    return True, "%s can be removed now." % d.display_model
