"""Phones and cameras under This PC (2026-11-19, user: photo import from MTP and AFC phones
working as smoothly as from USB drives).

GIO's volume monitors (gvfs-backends: mtp, afc, gphoto2) announce a plugged-in phone or camera
as a volume; there is no gvfs-fuse on this PC, so a device is not a folder on disk and
everything goes through the `gio` command (found on PATH, a stand-in in the tests):

    gio mount -li                 the devices (Volume / Mount entries whose activation root or
                                  location is mtp://, afc:// or gphoto2://)
    gio mount <uri>               mounts one (the phone asks to be unlocked / trusted first)
    gio list -l -u -a ... <uri>   a folder of the device
    gio cat <uri>                 a file's bytes (copy out: our own copy dialog job, with byte
                                  progress, Replace or Skip and Cancel)
    gio remove <uri>              delete on the device (only after the usual confirm; no
                                  Recycle Bin on a phone)

A device location in the Explorer is ("dev", <device root uri>, <folder inside, "" = top>);
its entries carry the full uri as their path.
"""
import os
import re
import subprocess
import time
import urllib.parse

import core

SCHEMES = ("mtp", "afc", "gphoto2", "smb")   # smb: a mapped share without gvfs-fuse (read-only, netmap.py)
LIST_SCHEMES = ("mtp", "afc", "gphoto2")      # what This PC lists as phones / cameras
LIST_ATTRS = "standard::display-name,standard::type,standard::size,time::modified,standard::content-type"
CHUNK = 1 << 20
LOCKED_RE = re.compile(r"lock|trust|password protected|passcode|pair", re.I)
PAIR_HINT = "Unlock your phone or tablet and tap Trust."      # an afc device asks to be trusted
MTP_HINT = ("Unlock your phone, then tap the USB notification on it and choose "
                "\"File transfer\".")


class DeviceError(Exception):
    pass


def is_uri(path):
    """True for a path of a phone / camera (mtp://, afc://, gphoto2://)."""
    return isinstance(path, str) and "://" in path and path.split("://", 1)[0] in SCHEMES


def scheme_of(uri):
    return uri.split("://", 1)[0] if is_uri(uri) else ""


def kind_of(uri):
    return {"afc": "iphone", "gphoto2": "camera", "smb": "net"}.get(scheme_of(uri), "phone")


def _gio(*args, timeout=30, binary=False):
    try:
        return subprocess.run(["gio", *args], capture_output=True, timeout=timeout,
                              text=not binary, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise DeviceError("The gio program is not installed.")
    except subprocess.TimeoutExpired:
        raise DeviceError("The device did not respond.")


def _err_text(r):
    out = r.stderr if isinstance(r.stderr, str) else r.stderr.decode("utf-8", "replace")
    lines = [l.strip() for l in out.splitlines()
             if l.strip() and not l.startswith("Error creating proxy")]      # a masked monitor (goa)
    text = lines[-1] if lines else "The device did not respond."
    return re.sub(r"^gio: (\S+: )?", "", text)


def friendly(text, uri):
    """The message shown for a failure on a device: what to do on the phone first."""
    if scheme_of(uri) == "afc" and (LOCKED_RE.search(text) or "Lockdown" in text or "did not respond" in text):
        return f"{PAIR_HINT}\n\n({text})"
    if scheme_of(uri) == "mtp" and re.search(r"unable to connect|no storage|denied|not found|did not respond", text, re.I):
        return f"{MTP_HINT}\n\n({text})"
    return text


# ---------------------------------------------------------------------- the devices

def _uri_root(uri):
    """"mtp://Google_Pixel_7_ABC/Internal/..." -> "mtp://Google_Pixel_7_ABC/"."""
    s, rest = uri.split("://", 1)
    return f"{s}://{rest.split('/', 1)[0]}/"


def parse_mounts(text):
    """Devices in `gio mount -li` output: [{"uri", "label", "kind", "mounted"}], one per device,
    in the order listed."""
    found, order = {}, []
    stack = []                                       # (indent, obj)
    for line in text.splitlines():
        m = re.match(r"^(\s*)(Volume|Mount|Drive)\(\d+\): (.*)$", line)
        if m:
            ind = len(m.group(1))
            while stack and stack[-1][0] >= ind:
                stack.pop()
            obj = {"what": m.group(2), "label": m.group(3), "uri": "", "parent": stack[-1][1] if stack else None}
            if obj["what"] == "Mount" and " -> " in obj["label"]:
                obj["label"], obj["uri"] = obj["label"].rsplit(" -> ", 1)
            stack.append((ind, obj))
            if obj["what"] != "Drive":
                order.append(obj)
            continue
        if not stack:
            continue
        s = line.strip()
        for key in ("activation_root=", "default_location="):
            if s.startswith(key):
                stack[-1][1].setdefault("uri_" + key[:-1], s[len(key):])
    for obj in order:
        uri = obj.get("uri_activation_root") or obj.get("uri_default_location") or obj["uri"]
        if not is_uri(uri) or scheme_of(uri) not in LIST_SCHEMES:
            continue
        root = _uri_root(uri)
        mounted = obj["what"] == "Mount"
        d = found.get(root)
        if d is None:
            par = obj["parent"]
            label = obj["label"] if not (mounted and par and par["what"] == "Volume") else par["label"]
            d = found[root] = {"uri": root, "label": label.strip() or root, "kind": kind_of(root), "mounted": False}
        d["mounted"] = d["mounted"] or mounted
    return list(found.values())


_CACHE = [0.0, None]
CACHE_S = 3.0                 # every Explorer window refreshes its drives every 10 s


def in_test():
    """True inside a test or agent session (a throwaway HOME, harness env, or automation marker)."""
    import exwire  # noqa: F401
    from nfua_common import automation
    if automation.in_environ():
        return True
    import pwd
    try:
        real = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return True
    return bool(os.environ.get("NFUA_TEST_NO_ROOT")) or \
        os.path.realpath(os.path.expanduser("~")) != os.path.realpath(real)


def list_devices():
    """Phones and cameras plugged in now, as drive dicts for This PC (no letter, no size)."""
    now = time.monotonic()
    if _CACHE[1] is not None and now - _CACHE[0] < CACHE_S:
        return [dict(d) for d in _CACHE[1]]
    try:
        r = _gio("mount", "-li", timeout=10)
    except DeviceError:
        return []
    out = []
    for d in parse_mounts(r.stdout or ""):
        out.append({"key": d["uri"], "label": d["label"], "name": d["label"], "mount": "", "dev": None,
                    "kind": d["kind"], "device": d["uri"], "mounted": d["mounted"], "network": False,
                    "letter": None, "parent": None, "fstype": scheme_of(d["uri"]), "total": None, "free": None})
    _CACHE[:] = [now, out]
    return [dict(d) for d in out]


def forget():
    """Read the devices again at the next list_devices() (after a mount)."""
    _CACHE[1] = None


def mount(uri):
    """Mount a device (returns None) or raise DeviceError with the message for the user."""
    r = _gio("mount", uri, timeout=60)
    if r.returncode != 0:
        text = _err_text(r)
        if "already mounted" in text.lower():
            return None
        raise DeviceError(friendly(text, uri))
    return None


# ---------------------------------------------------------------------- browsing

class DevEntry(core.Entry):
    """An item on a device; `path` is its uri."""


def _parse_attrs(s):
    out = {}
    keys = list(re.finditer(r"(?:^| )([a-z0-9-]+::[a-z0-9-]+)=", s))
    for i, m in enumerate(keys):
        end = keys[i + 1].start() if i + 1 < len(keys) else len(s)
        out[m.group(1)] = s[m.end():end]
    return out


def _safe_name(name):
    """Validate a single decoded path component from a device; reject traversal or separators."""
    if not name or not isinstance(name, str) or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise DeviceError("Unsafe item name from device: %r" % (name,))
    return name


def list_folder(uri):
    """[DevEntry] of one folder of a device (folders first is the view's business)."""
    r = _gio("list", "-l", "-u", "-a", LIST_ATTRS, uri, timeout=120)
    if r.returncode != 0:
        raise DeviceError(friendly(_err_text(r), uri))
    out = []
    for line in r.stdout.splitlines():
        parts = line.split("\t", 3)
        if len(parts) < 3:
            continue
        child, size, typ = parts[0], parts[1], parts[2].strip("()")
        attrs = _parse_attrs(parts[3]) if len(parts) > 3 else {}
        child_name = urllib.parse.unquote(child.rstrip("/").rsplit("/", 1)[-1])
        name = attrs.get("standard::display-name") or child_name
        try:
            _safe_name(child_name)
            name = _safe_name(name)
        except DeviceError:
            continue
        is_dir = typ == "directory"
        try:
            mtime = float(attrs.get("time::modified") or 0)
        except ValueError:
            mtime = 0.0
        try:
            nbytes = 0 if is_dir else int(size)
        except ValueError:
            nbytes = 0
        out.append(DevEntry(name, child, is_dir, nbytes, mtime,
                            type_="File folder" if is_dir else core.type_name(name, False)))
    return out


def child_uri(folder_uri, name):
    return folder_uri.rstrip("/") + "/" + urllib.parse.quote(name)


def folder_uri(loc):
    """The uri of a ("dev", root, inner) location."""
    root, inner = loc[1], loc[2]
    return root if not inner else root.rstrip("/") + "/" + "/".join(urllib.parse.quote(p) for p in inner.split("/"))


def inner_of(root, uri):
    """The folder-inside path ("DCIM/Camera") of a uri below the device root."""
    rest = uri[len(root.rstrip("/")):].strip("/")
    return "/".join(urllib.parse.unquote(p) for p in rest.split("/") if p)


def name_of(uri):
    return _safe_name(urllib.parse.unquote(uri.rstrip("/").rsplit("/", 1)[-1]))


def walk(uri):
    """(files, folders) below a folder uri: files as (uri, relative path, size, mtime),
    folders as relative paths (parents first)."""
    files, folders = [], []

    def go(u, rel):
        for e in list_folder(u):
            cname = _safe_name(e.name)
            r = (rel + "/" + cname).strip("/")
            if e.is_dir:
                folders.append(r)
                go(e.path, r)
            else:
                files.append((e.path, r, e.size, e.mtime))
    go(uri, "")
    return files, folders


def remove(uris):
    """Delete items on the device (folders with everything in them).  Returns error strings."""
    errors = []

    def rm(u, is_dir):
        if is_dir:
            for e in list_folder(u):
                rm(e.path, e.is_dir)
        r = _gio("remove", u, timeout=60)
        if r.returncode != 0:
            raise DeviceError(_err_text(r))
    for u, is_dir in uris:
        try:
            rm(u, is_dir)
        except DeviceError as ex:
            errors.append(f"{name_of(u)}: {ex}")
    return errors


def read_to(uri, path, job=None, mtime=None):
    """Copy one file of the device to `path` (written as a temp .part file, then renamed)."""
    if len(os.fsencode(os.path.basename(path))) > 240:
        part = os.path.join(os.path.dirname(path), "." + os.urandom(6).hex() + ".part")
    else:
        part = path + ".part"
    try:
        p = subprocess.Popen(["gio", "cat", uri], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise DeviceError("The gio program is not installed.")
    ok = False
    try:
        try:
            os.unlink(part)
        except FileNotFoundError:
            pass
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        written = 0
        flushed_at = 0
        with os.fdopen(fd, "wb") as f:
            out_fd = f.fileno()
            while True:
                if job is not None:
                    job._check()
                b = p.stdout.read(CHUNK)
                if not b:
                    break
                f.write(b)
                written += len(b)
                if written - flushed_at >= (32 << 20):
                    f.flush()
                    try:
                        os.posix_fadvise(out_fd, flushed_at, written - flushed_at, os.POSIX_FADV_DONTNEED)
                    except OSError:
                        pass
                    flushed_at = written
                if job is not None:
                    job.done += len(b)
                    job._tick(name_of(uri))
            if written >= (32 << 20):
                f.flush()
                try:
                    os.posix_fadvise(out_fd, 0, 0, os.POSIX_FADV_DONTNEED)
                except OSError:
                    pass
        rc = p.wait(timeout=30)
        if rc != 0:
            raise DeviceError(friendly(_err_text(subprocess.CompletedProcess([], rc, b"", p.stderr.read())), uri))
        if mtime:
            os.utime(part, (mtime, mtime))
        os.replace(part, path)
        ok = True
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
        if not ok:
            try:
                os.remove(part)
            except OSError:
                pass


class CopyOutJob(core.FileJob):
    """Copy items of a phone / camera to a folder on this PC: the Explorer's own copy dialog
    (progress, Replace or Skip, Cancel).  sources = [(uri, is_dir, size, mtime)]."""

    def __init__(self, items, dest, parent=None):
        super().__init__("copy", [u for u, *_ in items], dest, parent)
        self.items = list(items)

    def headline(self):
        n = len(self.items)
        dst = os.path.basename(self.dest.rstrip("/")) or "/"
        return f"Copying {n} item{'s' if n != 1 else ''} from the device to {dst}"

    def _inside_dest(self, dest_real, candidate):
        rp = os.path.realpath(candidate)
        prefix = dest_real.rstrip(os.sep) + os.sep
        return rp != dest_real and rp.startswith(prefix)

    def run(self):
        try:
            dest_real = os.path.realpath(self.dest)
            plan = []                       # (uri, local path, size, mtime) ; folders first
            dirs = []
            for uri, is_dir, size, mtime in self.items:
                self._check()
                cname = name_of(uri)
                top = os.path.join(dest_real, cname)
                if not self._inside_dest(dest_real, top):
                    raise DeviceError("Destination escapes target folder: %r" % (cname,))
                if is_dir:
                    self.progress.emit(-1.0, self.headline(), "Discovering items on the device...")
                    files, folders = walk(uri)
                    dirs.append(top)
                    for f in folders:
                        for seg in f.split("/"):
                            _safe_name(seg)
                        dp = os.path.join(top, f)
                        if not self._inside_dest(dest_real, dp):
                            raise DeviceError("Destination escapes target folder: %r" % (f,))
                        dirs.append(dp)
                    for u, r, s, t in files:
                        for seg in r.split("/"):
                            _safe_name(seg)
                        fp = os.path.join(top, r)
                        if not self._inside_dest(dest_real, fp):
                            raise DeviceError("Destination escapes target folder: %r" % (r,))
                        plan.append((u, fp, s, t))
                else:
                    plan.append((uri, top, size, mtime))
                self.pairs.append((uri, top))
            self.total = sum(s for *_x, s, _t in plan)
            self.items_total = len(plan)
            self.measured = True
            for d in dirs:
                if not self._inside_dest(dest_real, d):
                    raise DeviceError("Destination escapes target folder: %r" % (d,))
                if os.path.islink(d):
                    raise DeviceError(f"A link named '{os.path.basename(d)}' is in the way")
                if not os.path.isdir(d):
                    os.makedirs(d, exist_ok=True)
                    self.created.append(d)
            for uri, path, _size, mtime in plan:
                self._check()
                if not self._inside_dest(dest_real, path):
                    raise DeviceError("Destination escapes target folder: %r" % (path,))
                existed = os.path.lexists(path)
                if existed:
                    if os.path.islink(path) or os.path.isdir(path):
                        raise DeviceError(f"A folder or link named '{os.path.basename(path)}' is in the way")
                    choice = self._ask(uri, path)
                    if choice == "skip":
                        continue
                    if choice == "keep":
                        path = core.unique_path(os.path.dirname(path), os.path.basename(path))
                        existed = False
                try:
                    read_to(uri, path, self, mtime)
                    if not existed:
                        self.created.append(path)
                except DeviceError as ex:
                    self.errors.append(f"{os.path.basename(path)}: {ex}")
                except OSError as ex:
                    self.errors.append(f"{os.path.basename(path)}: {ex.strerror or ex}")
                self.items_done += 1
            self._tick("", force=True)
        except core.Cancelled:
            self.cancelled = True
        except DeviceError as ex:
            self.errors.append(str(ex))
        except Exception as ex:                       # never leave the dialog hanging
            self.errors.append(f"{type(ex).__name__}: {ex}")
        self.finished_job.emit(self.created, self.errors)


# ---------------------------------------------------------------------- import

def import_args(uri):
    """argv of "Import pictures and videos" for a device, None while nfua-import is missing."""
    try:
        from nfua_common import apps
    except ImportError:
        return None
    try:
        return apps.run_args("nfua-import", "--device", uri)
    except Exception:
        return None


def start_import(uri):
    argv = import_args(uri)
    return bool(argv) and core._spawn(argv, cwd=os.path.expanduser("~"))


# ---------------------------------------------------------------------- clipboard, drag and drop

MIME_RAW = "application/x-nfua-explorer-uris"


def uri_list(paths):
    """text/uri-list lines for local paths and device uris (a device uri is written as gio gave
    it: gphoto2 hosts like "[usb:002,004]" do not survive a QUrl)."""
    from PyQt6.QtCore import QUrl
    return [p if is_uri(p) else bytes(QUrl.fromLocalFile(p).toEncoded()).decode() for p in paths]


def mime_with(md, paths, cut=None):
    """Put `paths` on a QMimeData as text/uri-list (+ the GNOME copied-files list when `cut` is
    True or False)."""
    lines = uri_list(paths)
    md.setData("text/uri-list", ("\r\n".join(lines) + "\r\n").encode())
    if any(is_uri(p) for p in paths):           # Qt re-parses text/uri-list (lower-case hosts,
        md.setData(MIME_RAW, "\n".join(lines).encode())     # gphoto2's "[usb:002,004]"): ours as given
    if cut is not None:
        md.setData("x-special/gnome-copied-files", (("cut\n" if cut else "copy\n") + "\n".join(lines)).encode())
    return md


def paths_of_mime(md):
    """Local paths and device uris of a QMimeData's text/uri-list (other remote urls left out)."""
    from PyQt6.QtCore import QUrl
    if md is None or not (md.hasFormat(MIME_RAW) or md.hasFormat("text/uri-list")):
        return []
    out = []
    raw = md.data(MIME_RAW) if md.hasFormat(MIME_RAW) else md.data("text/uri-list")
    for line in bytes(raw).decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if is_uri(line):
            out.append(line)
        elif line.startswith("file:"):
            p = QUrl(line).toLocalFile()
            if p:
                out.append(p)
    return out
