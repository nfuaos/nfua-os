"""AppImages, all in user space (no root, no helper): read one without running it, install it into
~/Applications with a menu entry and its own icon, update it with zsync when it says where from, remove it
(to the Recycle Bin).

Reading never executes the file: the ELF header gives the offset of the squashfs image that follows it and
the `.upd_info` section (update information); `unsquashfs -o OFFSET` extracts only the top-level .desktop file
and the icon into a private temporary folder; links that lead out of that folder are ignored.

AppImages run WITHOUT a sandbox, with all of the user's rights: the window says so before Install.

Manifest: ~/.local/share/nfua/install/appimages.json {id: {"name", "file", "desktop", "icon", "sha256",
"version", "update", "installed"}}. Only files named there, inside their expected folders, are ever removed."""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import time

MAGIC = {b"AI\x01": 1, b"AI\x02": 2}
DESKTOP_PREFIX = "nfua-appimage-"
MAX_BYTES = 8 * 1024 ** 3
KEEP_KEYS = ("Name", "GenericName", "Comment", "Categories", "Keywords", "Terminal", "StartupWMClass")


class Problem(Exception):
    pass


def _home():
    return os.environ.get("HOME") or os.path.expanduser("~")


def folder():
    """Where installed AppImages go: ~/Applications (the usual place)."""
    return os.path.join(_home(), "Applications")


def data_dir():
    try:
        from nfua_common import paths
        return paths.data_dir("install")
    except Exception:
        return os.path.join(_home(), ".local", "share", "nfua", "install")


def applications_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local", "share"), "applications")


def manifest_path():
    return os.path.join(data_dir(), "appimages.json")


# ---------------------------------------------------------------------------------------------- reading
def elf_info(path):
    """{"type": 1|2|None, "offset": squashfs offset, "update": text or ""} from the ELF header (64 or 32 bit)."""
    with open(path, "rb") as f:
        head = f.read(64)
        if len(head) < 52 or head[:4] != b"\x7fELF":
            raise Problem("not a program file (no ELF header)")
        kind = MAGIC.get(head[8:11])
        bits64 = head[4] == 2
        end = "<" if head[5] == 1 else ">"
        if bits64:
            shoff, = struct.unpack(end + "Q", head[0x28:0x30])
            shentsize, shnum, shstrndx = struct.unpack(end + "HHH", head[0x3A:0x40])
        else:
            shoff, = struct.unpack(end + "I", head[0x20:0x24])
            shentsize, shnum, shstrndx = struct.unpack(end + "HHH", head[0x2E:0x34])
        size = os.fstat(f.fileno()).st_size
        offset = shoff + shentsize * shnum
        if not (0 < offset < size) or shentsize not in (40, 64) or shnum > 4096:
            raise Problem("the ELF header does not describe a file of this size")
        update = ""
        sections = []
        f.seek(shoff)
        table = f.read(shentsize * shnum)
        for i in range(shnum):
            e = table[i * shentsize:(i + 1) * shentsize]
            if bits64:
                name, _t, _fl, _a, off, sz = struct.unpack(end + "IIQQQQ", e[:40])
            else:
                name, _t, _fl, _a, off, sz = struct.unpack(end + "IIIIII", e[:24])
            sections.append((name, off, sz))
        if 0 <= shstrndx < len(sections):
            _n, soff, ssz = sections[shstrndx]
            f.seek(soff)
            strtab = f.read(min(ssz, 65536))
            for name, off, sz in sections:
                end_n = strtab.find(b"\0", name)
                if strtab[name:end_n if end_n >= 0 else None] == b".upd_info" and 0 < sz <= 8192:
                    f.seek(off)
                    update = f.read(sz).split(b"\0", 1)[0].decode("utf-8", "replace").strip()
    return {"type": kind, "offset": offset, "update": update}


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def parse_desktop(text):
    keys, section = {}, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line
            continue
        if section == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            keys.setdefault(k.strip(), v.strip())
    return keys


def _inside(base, path):
    real = os.path.realpath(path)
    return real == base or real.startswith(base + os.sep)


def extract(path, offset, work):
    """(desktop keys, icon file path or None) from the squashfs part, extracted into `work` (never run)."""
    abs_path = os.path.abspath(path)
    listing = subprocess.run(["unsquashfs", "-o", str(offset), "-lls", "-no-progress", abs_path],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120)
    if listing.returncode != 0:
        raise Problem("the file system inside the AppImage cannot be read")
    top, links, every = [], {}, set()
    for line in listing.stdout.splitlines():
        at = line.find(" squashfs-root/")
        if at < 0:
            continue
        rest = line[at + len(" squashfs-root/"):]
        rel, _arrow, target = rest.partition(" -> ")
        every.add(rel)
        if line.startswith("l") and target:
            links[rel] = target
        if rel and "/" not in rel:
            top.append(rel)
    wanted = [n for n in top
              if (n.endswith(".desktop") or n == ".DirIcon" or n.endswith((".png", ".svg", ".xpm")))
              and not n.startswith("-") and ".." not in n.split("/") and "\x00" not in n]
    for n in list(wanted):                       # an icon link (.DirIcon -> usr/share/icons/...): its target too
        t = links.get(n, "")
        if t and not t.startswith(("/", "-")) and ".." not in t.split("/") and "\x00" not in t and t in every and t not in wanted:
            wanted.append(t)
    wanted = [w for w in wanted if not w.startswith("-") and ".." not in w.split("/") and "\x00" not in w]
    if not wanted:
        return {}, None
    dest = os.path.join(work, "x")
    r = subprocess.run(["unsquashfs", "-o", str(offset), "-d", dest, "-no-xattrs", "-no-progress", "-no-wildcards",
                        abs_path] + wanted,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=120)
    if r.returncode not in (0, 2) or not os.path.isdir(dest):
        raise Problem("the menu entry inside the AppImage cannot be read")
    base = os.path.realpath(dest)
    keys = {}
    for n in sorted(w for w in wanted if "/" not in w):
        p = os.path.join(dest, n)
        if n.endswith(".desktop") and os.path.isfile(p) and _inside(base, p):
            with open(p, encoding="utf-8", errors="replace") as f:
                keys = parse_desktop(f.read(65536))
            break
    icon = None
    choices = []
    if keys.get("Icon"):
        choices += [keys["Icon"] + ext for ext in (".png", ".svg", ".xpm")]
    choices.append(".DirIcon")
    for n in choices:
        p = os.path.join(dest, n)
        if os.path.isfile(p) and _inside(base, p) and os.path.getsize(os.path.realpath(p)) < 4 * 1024 * 1024:
            icon = os.path.realpath(p)
            break
    return keys, icon


def icon_ext(path):
    with open(path, "rb") as f:
        head = f.read(512)
    if head.startswith(b"\x89PNG"):
        return ".png"
    if b"<svg" in head or head.lstrip().startswith(b"<?xml"):
        return ".svg"
    if head.startswith(b"/* XPM"):
        return ".xpm"
    return None


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:48] or "app"


def inspect(path, work=None):
    """What the window shows before Install. Never runs the file."""
    info = {"path": path, "kind": "appimage", "problems": [], "name": None, "version": "", "comment": "",
            "update": "", "type": None, "size": None, "sha256": None, "icon": None, "keys": {}}
    try:
        st = os.stat(path)
        if not os.path.isfile(path):
            raise Problem("this is not a regular file")
        if st.st_size > MAX_BYTES:
            raise Problem("the file is too large")
        info["size"] = st.st_size
        e = elf_info(path)
        if e["type"] is None:
            raise Problem("this program file is not an AppImage")
        info["type"], info["update"] = e["type"], e["update"]
        info["sha256"] = sha256_of(path)
        if e["type"] == 2:
            work = work or tempfile.mkdtemp(prefix="nfua-install-appimage-")
            info["work"] = work
            keys, icon = extract(path, e["offset"], work)
            info["keys"], info["icon"] = keys, icon
        else:
            info["problems_soft"] = ["An older (type 1) AppImage: its menu entry and icon are not read."]
    except (OSError, Problem, subprocess.SubprocessError, struct.error) as ex:
        info["problems"].append(str(ex) if isinstance(ex, Problem) else "The file cannot be read: %s" % ex)
        return info
    k = info["keys"]
    stem = re.sub(r"(?i)\.appimage$", "", os.path.basename(path))
    info["name"] = k.get("Name") or re.sub(r"[-_](x86_64|amd64|aarch64|\d[\w.]*).*$", "", stem) or stem
    info["version"] = k.get("X-AppImage-Version", "")
    info["comment"] = k.get("Comment", "")
    return info


def cleanup(info):
    """Remove the temporary folder inspect() made (the extracted menu entry and icon)."""
    w = (info or {}).get("work")
    if w and os.path.basename(w).startswith("nfua-install-appimage-"):
        shutil.rmtree(w, ignore_errors=True)


# ---------------------------------------------------------------------------------------------- manifest
def load():
    try:
        with open(manifest_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    p = manifest_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, p)


def installed():
    """[row with "id" and "present"] of the AppImages installed with App Installer."""
    out = []
    for i, r in sorted(load().items()):
        r = dict(r, id=i)
        r["present"] = os.path.isfile(r.get("file", ""))
        out.append(r)
    return out


def find(path):
    real = os.path.realpath(path)
    for i, r in load().items():
        if os.path.realpath(r.get("file", "")) == real:
            return i
    return None


# ---------------------------------------------------------------------------------------------- install
def _check_desktop_path(p, label):
    if not isinstance(p, str) or not p or any(ord(c) < 32 or ord(c) == 127 for c in p):
        raise Problem("unsafe character in %s path" % label)
    return p


def desktop_text(app_id, info, file_path, icon_path):
    _check_desktop_path(file_path, "AppImage")
    if icon_path:
        _check_desktop_path(icon_path, "icon")
    k = info.get("keys", {})
    lines = ["[Desktop Entry]", "Type=Application"]
    lines.append("Name=%s" % _clean(k.get("Name") or info["name"]))
    for key in KEEP_KEYS[1:]:
        if k.get(key):
            lines.append("%s=%s" % (key, _clean(k[key])))
    q = '"%s"' % (file_path.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`")
                  .replace("$", "\\$").replace("%", "%%"))
    lines.append("Exec=%s %%U" % q)
    lines.append("TryExec=%s" % file_path)
    if icon_path:
        lines.append("Icon=%s" % icon_path)
    lines.append("X-NFUA-AppImage=%s" % _clean(app_id))
    return "\n".join(lines) + "\n"


def _clean(v):
    return v.replace("\x00", "").replace("\n", " ").replace("\r", " ")[:400]


def install(info, dest_folder=None):
    """Copy into ~/Applications (or `dest_folder`), executable; menu entry + icon; the manifest row.
    Installing the same app again replaces it (the old file goes to the Recycle Bin). Returns the row."""
    if info["problems"]:
        raise Problem(info["problems"][0])
    src = info["path"]
    if sha256_of(src) != info["sha256"]:
        raise Problem("the file changed after it was shown (its checksum differs)")
    dest_folder = dest_folder or folder()
    os.makedirs(dest_folder, exist_ok=True)
    app_id = slug(info["name"])
    rows = load()
    old = rows.get(app_id)
    name = re.sub(r"[\x00-\x1f\x7f/\\]+", "", os.path.basename(src))
    if not name or name in (".", ".."):
        name = app_id
    if not name.lower().endswith(".appimage"):
        name += ".AppImage"
    target = os.path.join(dest_folder, name)
    if os.path.realpath(src) != os.path.realpath(target):
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".appimage-")
        os.close(fd)
        try:
            shutil.copyfile(src, tmp)
            if sha256_of(tmp) != info["sha256"]:
                raise Problem("the copy differs from the file shown")
            os.chmod(tmp, 0o755)
            if os.path.exists(target) and not old:
                trash(target)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    else:
        os.chmod(target, os.stat(target).st_mode | 0o111)
    icon_path = None
    if info.get("icon"):
        ext = icon_ext(info["icon"])
        if ext:
            icons = os.path.join(data_dir(), "appimage-icons")
            os.makedirs(icons, exist_ok=True)
            icon_path = os.path.join(icons, app_id + ext)
            shutil.copyfile(info["icon"], icon_path)
    apps = applications_dir()
    os.makedirs(apps, exist_ok=True)
    desktop = os.path.join(apps, DESKTOP_PREFIX + app_id + ".desktop")
    with open(desktop + ".tmp", "w", encoding="utf-8") as f:
        f.write(desktop_text(app_id, info, target, icon_path))
    os.replace(desktop + ".tmp", desktop)
    if old and old.get("file") and os.path.realpath(old["file"]) != os.path.realpath(target) and \
            os.path.isfile(old["file"]):
        trash(old["file"])
    row = {"name": info["name"], "file": target, "desktop": desktop, "icon": icon_path, "sha256": info["sha256"],
           "version": info.get("version", ""), "update": info.get("update", ""), "installed": time.time()}
    rows[app_id] = row
    _save(rows)
    _refresh_menu(apps)
    return dict(row, id=app_id)


def _refresh_menu(apps):
    try:
        subprocess.run(["update-desktop-database", "-q", apps], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass


def trash(path):
    """To the Recycle Bin (gio trash); never a permanent delete."""
    r = subprocess.run(["gio", "trash", "--", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                       timeout=60)
    if r.returncode != 0:
        raise Problem("could not move %s to the Recycle Bin: %s" % (os.path.basename(path), r.stdout.strip()))


def remove(app_id):
    """The AppImage to the Recycle Bin, its menu entry and icon deleted, the manifest row gone."""
    rows = load()
    r = rows.get(app_id)
    if not r:
        raise Problem("no AppImage %s was installed with App Installer" % app_id)
    f = r.get("file", "")
    home = os.path.realpath(_home())
    if f and os.path.isfile(f) and not os.path.islink(f):
        if os.path.realpath(f).startswith(home + os.sep) and f.lower().endswith(".appimage"):
            trash(f)                                     # only an AppImage file in the home folder
        else:
            r["left_alone"] = f
    apps = os.path.realpath(applications_dir())
    d = r.get("desktop", "")
    if d and os.path.dirname(os.path.realpath(d)) == apps and os.path.basename(d).startswith(DESKTOP_PREFIX) \
            and os.path.isfile(d):
        os.unlink(d)
    icons = os.path.realpath(os.path.join(data_dir(), "appimage-icons"))
    ic = r.get("icon") or ""
    if ic and os.path.dirname(os.path.realpath(ic)) == icons and os.path.isfile(ic):
        os.unlink(ic)
    del rows[app_id]
    _save(rows)
    _refresh_menu(applications_dir())
    return r


# ---------------------------------------------------------------------------------------------- update
def update_source(update, fetch=None):
    """The .zsync address from the AppImage's update information, or Problem. Kinds:
    `zsync|URL` and `gh-releases-zsync|owner|repo|tag|file pattern` (the release is looked up on GitHub's
    public API; `fetch(url) -> bytes` is replaced in tests)."""
    parts = (update or "").split("|")
    if parts[0] == "zsync" and len(parts) == 2 and parts[1].startswith(("https://", "http://")):
        return parts[1]                                   # plain http: allowed, the window warns in red
    if parts[0] == "gh-releases-zsync" and len(parts) == 5:
        owner, repo, tag, pattern = parts[1:]
        if not all(re.match(r"^[A-Za-z0-9_.-]+$", x) for x in (owner, repo)) or not re.match(r"^[\w.-]+$", tag):
            raise Problem("the update information names an odd release")
        api = "https://api.github.com/repos/%s/%s/releases/%s" % (owner, repo, "latest" if tag == "latest"
                                                                   else "tags/" + tag)
        data = json.loads((fetch or _fetch)(api).decode("utf-8"))
        for a in data.get("assets", []):
            if fnmatch.fnmatch(a.get("name", ""), pattern):
                url = a.get("browser_download_url", "")
                if url.startswith(("https://", "http://")):
                    return url
        raise Problem("the release has no file matching %s" % pattern)
    if not update:
        raise Problem("this AppImage does not say where its updates come from")
    raise Problem("this kind of update information is not supported: %s" % parts[0])


def plain_http(url):
    """True for an address that is not encrypted: anyone on the way could change what arrives (the window
    warns in red; zsync's checksums come over the same connection)."""
    return isinstance(url, str) and url.lower().startswith("http://")


def _check_public_ip(ip, raw_host):
    for addr in (ip, getattr(ip, "ipv4_mapped", None)):
        if addr is None:
            continue
        if (addr.is_loopback or addr.is_private or addr.is_link_local or addr.is_unspecified
                or addr.is_multicast or addr.is_reserved or not addr.is_global):
            raise Problem("refusing non-public network address: %s" % raw_host)


def _resolve_public_addrs(host, port):
    import ipaddress
    import socket
    low = (host or "").lower().rstrip(".")
    if not low or low == "localhost" or low.endswith(".localhost"):
        raise Problem("refusing non-public network address: %s" % host)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        _check_public_ip(ip, host)
        fam = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
        return [(fam, socket.SOCK_STREAM, 0, (str(ip), port))]
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise Problem("could not resolve host %s: %s" % (host, e))
    if not infos:
        raise Problem("could not resolve host %s" % host)
    out = []
    for fam, socktype, proto, _canon, sockaddr in infos:
        addr_str = sockaddr[0].split("%", 1)[0]
        _check_public_ip(ipaddress.ip_address(addr_str), host)
        out.append((fam, socktype, proto, sockaddr))
    return out


def _validate_https_url(url, resolve=False):
    import ipaddress
    import urllib.parse
    if not isinstance(url, str) or not url:
        raise Problem("the update address must be HTTPS")
    u = urllib.parse.urlsplit(url)
    if u.scheme.lower() != "https" or not u.hostname:
        raise Problem("only HTTPS update URLs are allowed (%s)" % url)
    host = u.hostname
    low = host.lower().rstrip(".")
    if low == "localhost" or low.endswith(".localhost"):
        raise Problem("refusing non-public network address: %s" % host)
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        _check_public_ip(ip, host)
        return url
    if resolve:
        _resolve_public_addrs(host, u.port or 443)
    return url


def _https_opener():
    import http.client
    import ipaddress
    import socket
    import ssl
    import urllib.parse
    import urllib.request

    class _NoHTTP(urllib.request.HTTPHandler):
        def http_open(self, req):
            raise Problem("plain http is not allowed (%s)" % req.full_url)

    class _NoFTP(urllib.request.FTPHandler):
        def ftp_open(self, req):
            raise Problem("only HTTPS downloads are allowed (%s)" % req.full_url)

    class _NoFile(urllib.request.FileHandler):
        def file_open(self, req):
            raise Problem("only HTTPS downloads are allowed (%s)" % req.full_url)

    class _NoData(urllib.request.DataHandler):
        def data_open(self, req):
            raise Problem("only HTTPS downloads are allowed (%s)" % req.full_url)

    class _SafeHTTPSConnection(http.client.HTTPSConnection):
        def connect(self):
            infos = _resolve_public_addrs(self.host, self.port or 443)
            last_err = None
            sock = None
            for fam, socktype, proto, sockaddr in infos:
                s = None
                try:
                    s = socket.socket(fam, socktype, proto)
                    if self.timeout is not socket._GLOBAL_DEFAULT_TIMEOUT and self.timeout is not None:
                        s.settimeout(self.timeout)
                    if self.source_address:
                        s.bind(self.source_address)
                    s.connect(sockaddr)
                    peer_ip = s.getpeername()[0].split("%", 1)[0]
                    _check_public_ip(ipaddress.ip_address(peer_ip), self.host)
                    sock = s
                    break
                except Problem:
                    if s is not None:
                        s.close()
                    raise
                except OSError as e:
                    last_err = e
                    if s is not None:
                        s.close()
            if sock is None:
                raise last_err or OSError("could not connect to %s" % self.host)
            try:
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
            except BaseException:
                try:
                    sock.close()
                except OSError:
                    pass
                raise

    class _SafeHTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(_SafeHTTPSConnection, req, context=self._context)

    class _SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            target = urllib.parse.urljoin(req.full_url, newurl)
            _validate_https_url(target, resolve=False)
            return super().redirect_request(req, fp, code, msg, headers, target)

    ctx = ssl.create_default_context()
    return urllib.request.build_opener(_NoHTTP(), _NoFTP(), _NoFile(), _NoData(), urllib.request.ProxyHandler({}),
                                       _SafeHTTPSHandler(context=ctx), _SafeRedirect())


def _fetch_with_url(url, limit=1 << 20):
    import urllib.request
    _validate_https_url(url, resolve=False)
    req = urllib.request.Request(url, headers={"User-Agent": "nfua-install", "Accept": "application/json, */*"})
    with _https_opener().open(req, timeout=30) as r:
        final_url = r.geturl() or url
        _validate_https_url(final_url, resolve=False)
        return r.read(limit), final_url


def _fetch(url, limit=1 << 20):
    return _fetch_with_url(url, limit=limit)[0]


def has_zsync():
    return bool(shutil.which("zsync"))


def _parse_zsync(raw, zsync_url):
    import urllib.parse
    seps = [idx for s in (b"\r\n\r\n", b"\n\n") if (idx := raw.find(s)) != -1]
    head = raw[:min(seps)] if seps else raw
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError:
        text = head.decode("latin-1")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines or not any(ln.lower().startswith("zsync:") for ln in lines):
        raise Problem("zsync is not installed and %s did not return a valid .zsync control file; "
                      "install the zsync package to update" % zsync_url)
    hdr = {}
    for ln in lines:
        if ":" in ln:
            k, v = ln.split(":", 1)
            hdr[k.strip().lower()] = v.strip()
    target = hdr.get("url") or hdr.get("filename")
    if not target:
        raise Problem("zsync is not installed and no direct HTTPS download URL was found in the .zsync file; "
                      "install the zsync package to update")
    dl_url = urllib.parse.urljoin(zsync_url, target)
    _validate_https_url(dl_url, resolve=False)
    sha256 = (hdr.get("sha-256") or hdr.get("sha256") or "").lower()
    sha1 = (hdr.get("sha-1") or hdr.get("sha1") or "").lower()
    if not sha256 and not sha1:
        raise Problem("zsync is not installed and the .zsync file has no checksum to verify the download; "
                      "install the zsync package to update")
    length = None
    if "length" in hdr:
        try:
            length = int(hdr["length"])
        except ValueError:
            raise Problem("zsync is not installed and the .zsync file has an invalid length")
        if length < 0 or length > MAX_BYTES:
            raise Problem("zsync is not installed and the .zsync file has an invalid length")
    return {"url": dl_url, "sha256": sha256 or None, "sha1": sha1 or None, "length": length}


def _download_https(url, dest, expected_len=None, on_line=None):
    import urllib.request
    _validate_https_url(url, resolve=False)
    req = urllib.request.Request(url, headers={"User-Agent": "nfua-install"})
    h256 = hashlib.sha256()
    h1 = hashlib.sha1()
    got = 0
    with _https_opener().open(req, timeout=60) as r:
        _validate_https_url(r.geturl() or url, resolve=False)
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_BYTES or (expected_len is not None and got > expected_len):
                    raise Problem("the downloaded file is larger than expected; nothing was changed")
                h256.update(chunk)
                h1.update(chunk)
                f.write(chunk)
    return got, h256.hexdigest(), h1.hexdigest()


def _update_https(url, dest, on_line=None, fetch=None, download=None):
    _validate_https_url(url, resolve=False)
    try:
        if fetch is None:
            raw, final_url = _fetch_with_url(url, 4 << 20)
        else:
            res = fetch(url, 4 << 20)
            raw, final_url = res if isinstance(res, tuple) else (res, url)
    except Problem:
        raise
    except Exception as e:
        raise Problem("could not read the .zsync file over HTTPS (%s); nothing was changed" % e)
    meta = _parse_zsync(raw, final_url)
    if on_line:
        on_line("zsync is not installed; downloading full file over HTTPS...")
    try:
        got, got256, got1 = (download or _download_https)(meta["url"], dest, expected_len=meta["length"],
                                                          on_line=on_line)
    except Problem:
        raise
    except Exception as e:
        raise Problem("HTTPS download failed (%s); nothing was changed" % e)
    if meta["length"] is not None and got != meta["length"]:
        raise Problem("the downloaded file length did not match the .zsync file; nothing was changed")
    if meta["sha256"] and got256 != meta["sha256"]:
        raise Problem("the downloaded file's checksum did not match the .zsync file; nothing was changed")
    if meta["sha1"] and got1 != meta["sha1"]:
        raise Problem("the downloaded file's checksum did not match the .zsync file; nothing was changed")


def update(app_id, url, on_line=None, fetch=None, download=None):
    """Download the new version with zsync (it reuses the parts of the old file and checks the result
    against the .zsync file's checksums), or fall back to full HTTPS download + .zsync checksum
    verification when zsync is not installed. Swaps it in; the old file goes to the Recycle Bin.
    Returns the new row."""
    rows = load()
    r = rows.get(app_id)
    if not r or not os.path.isfile(r.get("file", "")):
        raise Problem("the AppImage is not there any more")
    _validate_https_url(url, resolve=True)
    old = r["file"]
    work = tempfile.mkdtemp(prefix=".nfua-update-", dir=os.path.dirname(old))
    new = os.path.join(work, os.path.basename(old))
    try:
        zsync_bin = shutil.which("zsync")
        if zsync_bin:
            p = subprocess.Popen([zsync_bin, "-i", old, "-o", new, "-q", "--", url], cwd=work,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                if on_line:
                    on_line(line.rstrip("\n"))
            rc = p.wait()
            if rc != 0 or not os.path.isfile(new):
                raise Problem("zsync ended with code %s; nothing was changed" % rc)
        else:
            _update_https(url, new, on_line=on_line, fetch=fetch, download=download)
        info = inspect(new)
        cleanup(info)
        if info["problems"]:
            raise Problem("the downloaded file is not a usable AppImage: %s" % info["problems"][0])
        os.chmod(new, 0o755)
        keep = old + ".previous"
        os.replace(old, keep)
        os.replace(new, old)
        trash(keep)
        info["path"] = old
        r.update({"sha256": info["sha256"], "version": info.get("version", ""),
                  "update": info.get("update") or r.get("update", ""), "updated": time.time()})
        rows[app_id] = r
        _save(rows)
        return dict(r, id=app_id)
    finally:
        shutil.rmtree(work, ignore_errors=True)
