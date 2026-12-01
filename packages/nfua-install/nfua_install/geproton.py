"""GE-Proton installer & update tracker (M-03): checks GloriousEggroll/proton-ge-custom releases on
GitHub, verifies the .sha512sum digest BEFORE extracting into Steam's compatibilitytools.d folder,
and keeps all older GE-Proton builds intact so existing game prefixes never break.

Nothing reaches the network until the user clicks (Check for updates, Install/Update GE-Proton, or
`--ge-proton --check`), and network operations are refused from automation sessions.
"""

import hashlib
import json
import os
import re
import shutil
import ssl
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from nfua_common import paths
from nfua_install import gate

API_URL = "https://api.github.com/repos/GloriousEggroll/proton-ge-custom/releases/latest"
ALLOWED_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
UA = "nfua-install"
TIMEOUT = 30
MAX_SHA_BYTES = 64 * 1024
MAX_TAR_BYTES = 2 * 1024 * 1024 * 1024
_SHA512_HEX = re.compile(r"^[0-9a-f]{128}$")
_TAG_VER = re.compile(r"\d+")
_STEAM_SUBDIRS = (
    os.path.join(".steam", "root"),
    os.path.join(".steam", "steam"),
    os.path.join(".local", "share", "Steam"),
    os.path.join(".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam"),
)


class Problem(Exception):
    pass


def _state_file():
    try:
        from nfua_common import paths
        d = paths.state_dir("install")
    except Exception:
        base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
        d = os.path.join(base, "nfua", "install")
    return os.path.join(d, "ge-proton.json")


def _downloads_dir():
    try:
        from nfua_common import paths
        d = paths.cache_dir("install", "downloads", "geproton")
    except Exception:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
        d = os.path.join(base, "nfua", "install", "downloads", "geproton")
    return d


def compat_dirs(home=None, env=None):
    """All detected Steam compatibilitytools.d folders (deduplicated by realpath)."""
    e = os.environ if env is None else env
    override = paths.test_env("NFUA_INSTALL_COMPAT_DIR", environ=e)
    if override:
        return [os.path.abspath(os.path.expanduser(override))]
    h = os.path.expanduser("~") if home is None else home
    out, seen = [], set()
    for sub in _STEAM_SUBDIRS:
        d = os.path.join(h, sub, "compatibilitytools.d")
        if os.path.isdir(d):
            rp = os.path.realpath(d)
            if rp not in seen:
                seen.add(rp)
                out.append(d)
    return out


def target_compat_dir(home=None, env=None):
    """Where new GE-Proton builds are extracted (~/.steam/root/compatibilitytools.d or existing Steam dir)."""
    e = os.environ if env is None else env
    override = paths.test_env("NFUA_INSTALL_COMPAT_DIR", environ=e)
    if override:
        return os.path.abspath(os.path.expanduser(override))
    existing = compat_dirs(home=home, env=e)
    if existing:
        return existing[0]
    h = os.path.expanduser("~") if home is None else home
    for sub in _STEAM_SUBDIRS:
        root = os.path.join(h, sub)
        if os.path.isdir(root):
            return os.path.join(root, "compatibilitytools.d")
    return os.path.join(h, ".steam", "root", "compatibilitytools.d")


def parse_version(text):
    """Extract numeric version tuple from GE-Proton tag or folder name (e.g. GE-Proton11-12 -> (11, 12))."""
    nums = [int(x) for x in _TAG_VER.findall(normalize_tag(text))]
    return tuple(nums)


def normalize_tag(name):
    n = (name or "").strip()
    if n.endswith("-x86_64"):
        n = n[:-7]
    return n


def installed(dirs=None, home=None, env=None):
    """List installed GE-Proton builds newest first (local filesystem only, never touches network)."""
    search_dirs = dirs if dirs is not None else compat_dirs(home=home, env=env)
    found, seen_names = [], set()
    for d in search_dirs:
        if not os.path.isdir(d):
            continue
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            continue
        for name in entries:
            if not name.startswith("GE-Proton") or name.startswith(".tmp-"):
                continue
            full = os.path.join(d, name)
            if not os.path.isdir(full) or name in seen_names:
                continue
            has_proton = os.path.isfile(os.path.join(full, "proton"))
            has_vdf = os.path.isfile(os.path.join(full, "compatibilitytool.vdf"))
            if not (has_proton or has_vdf):
                continue
            seen_names.add(name)
            tag = normalize_tag(name)
            found.append({
                "name": name,
                "tag": tag,
                "version": list(parse_version(tag)),
                "path": full,
                "compat_dir": d,
                "valid": has_proton,
            })
    found.sort(key=lambda r: (tuple(r["version"]), r["name"]), reverse=True)
    return found


def newer(installed_ver, latest_ver):
    a = tuple(installed_ver) if isinstance(installed_ver, (list, tuple)) else parse_version(installed_ver)
    b = tuple(latest_ver) if isinstance(latest_ver, (list, tuple)) else parse_version(latest_ver)
    if not b:
        return False
    if not a:
        return True
    return b > a


def _effective_hosts(api_url, hosts):
    h = set(ALLOWED_HOSTS if hosts is None else hosts)
    pu = urlparse(api_url or "")
    if pu.hostname in ("localhost", "127.0.0.1") and hosts is None and paths.allow_test_switches():
        h |= {"localhost", "127.0.0.1"}
    return h


class _Stay(urllib.request.HTTPRedirectHandler):
    def __init__(self, hosts):
        super().__init__()
        self.hosts = set(hosts)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlparse(newurl)
        if u.scheme != "https" or u.hostname not in self.hosts:
            raise Problem("redirected to untrusted address %s" % (u.hostname or newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _check_url(url, hosts):
    pu = urlparse(url or "")
    if pu.scheme != "https" or pu.hostname not in hosts:
        raise Problem("untrusted address %s" % (url,))
    return url


def _get(url, hosts, headers=None):
    _check_url(url, hosts)
    hdrs = {"User-Agent": UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    ctx = ssl.create_default_context()
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _Stay(hosts))
    try:
        return opener.open(req, timeout=TIMEOUT)
    except Problem:
        raise
    except urllib.error.HTTPError as e:
        raise Problem("GitHub answered %d %s" % (e.code, e.reason))
    except (urllib.error.URLError, OSError, ssl.SSLError) as e:
        raise Problem("could not reach GitHub (%s)" % getattr(e, "reason", e))


def _pick_release(payload):
    items = payload if isinstance(payload, list) else [payload]
    for rel in items:
        if not isinstance(rel, dict) or rel.get("draft"):
            continue
        assets = rel.get("assets") or []
        tar_asset = next((a for a in assets if str(a.get("name", "")).endswith(".tar.gz")), None)
        sha_asset = next((a for a in assets if str(a.get("name", "")).endswith(".sha512sum")), None)
        tag = str(rel.get("tag_name") or "").strip()
        if tag and tar_asset and sha_asset:
            return {
                "tag": tag,
                "version": list(parse_version(tag)),
                "name": str(rel.get("name") or tag),
                "published_at": str(rel.get("published_at") or ""),
                "html_url": str(rel.get("html_url") or ""),
                "tarball_url": str(tar_asset.get("browser_download_url") or ""),
                "tarball_name": str(tar_asset.get("name") or ""),
                "tarball_size": int(tar_asset.get("size") or 0),
                "sha512_url": str(sha_asset.get("browser_download_url") or ""),
                "sha512_name": str(sha_asset.get("name") or ""),
            }
    return None


def latest_release(api_url=None, hosts=None):
    """Query GitHub releases API for the newest GE-Proton release (refused in automation sessions)."""
    why = gate.refusal()
    if why:
        raise Problem(why)
    url = api_url or paths.test_env("NFUA_INSTALL_GEPROTON_API") or API_URL
    eff_hosts = _effective_hosts(url, hosts)
    with _get(url, eff_hosts, headers={"Accept": "application/vnd.github+json"}) as resp:
        try:
            payload = json.loads(resp.read(2 * 1024 * 1024).decode("utf-8"))
        except ValueError:
            raise Problem("GitHub release metadata could not be read")
    rel = _pick_release(payload)
    if not rel:
        raise Problem("no GE-Proton release with tarball and .sha512sum was found")
    _check_url(rel["tarball_url"], eff_hosts)
    _check_url(rel["sha512_url"], eff_hosts)
    return rel


def saved_state():
    try:
        with open(_state_file(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except (OSError, ValueError):
        pass
    return {"checked": None, "latest": None, "error": None}


def _save_state(st):
    f = _state_file()
    os.makedirs(os.path.dirname(f), exist_ok=True)
    tmp = "%s.%d.tmp" % (f, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, indent=1)
    os.replace(tmp, f)


def status(home=None, env=None):
    """Local-only GE-Proton status (no network): installed builds + last checked latest release."""
    builds = installed(home=home, env=env)
    saved = saved_state()
    latest = saved.get("latest")
    have_ver = builds[0]["version"] if builds else []
    upd = bool(latest and newer(have_ver, latest.get("version") or []))
    return {
        "installed": builds,
        "latest_installed": builds[0] if builds else None,
        "latest_available": latest,
        "update_available": upd,
        "checked": saved.get("checked"),
        "error": saved.get("error"),
        "compat_dir": target_compat_dir(home=home, env=env),
    }


def check_updates(api_url=None, hosts=None, home=None, env=None):
    """Query GitHub for the latest GE-Proton release, save state, and return status()."""
    why = gate.refusal()
    if why:
        raise Problem(why)
    rel = latest_release(api_url=api_url, hosts=hosts)
    _save_state({"checked": time.time(), "latest": rel, "error": None})
    return status(home=home, env=env)


def parse_sha512sum(text, expected_filename=None):
    """Parse sha512sum file text and fail closed if malformed or filename does not match."""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        digest = parts[0].lower()
        fname = parts[1].lstrip("* ").strip()
        if not _SHA512_HEX.match(digest):
            raise Problem("invalid SHA-512 checksum format")
        if expected_filename and os.path.basename(fname) != expected_filename:
            raise Problem("SHA-512 file lists %r instead of %r" % (fname, expected_filename))
        return digest
    raise Problem("empty or unreadable SHA-512 checksum file")


def verify_sha512(path, expected_hex):
    h = hashlib.sha512()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 16)
            if not b:
                break
            h.update(b)
    got = h.hexdigest().lower()
    want = (expected_hex or "").lower()
    if not _SHA512_HEX.match(want) or got != want:
        raise Problem("SHA-512 checksum mismatch: file was rejected and not extracted")
    return got


def safe_extract_tar_gz(tar_path, dest_parent):
    """Safely extract a GE-Proton tarball into dest_parent, keeping all older builds intact.

    Rejects path traversal, absolute member paths, special devices/FIFOs, and links escaping the
    extracted build directory. Extracts to a temporary directory before moving into place.
    """
    os.makedirs(dest_parent, exist_ok=True)
    with tarfile.open(tar_path, "r:gz") as tf:
        members = tf.getmembers()
        if not members:
            raise Problem("archive is empty")
        top_names = set()
        for m in members:
            norm = os.path.normpath(m.name)
            if os.path.isabs(m.name) or norm == ".." or norm.startswith("../") or "\0" in m.name:
                raise Problem("unsafe archive path %r" % m.name)
            if not (m.isdir() or m.isreg() or m.issym() or m.islnk()):
                raise Problem("unsupported special file in archive: %r" % m.name)
            parts = norm.split("/")
            if not parts[0] or parts[0] == ".":
                continue
            top_names.add(parts[0])
        if len(top_names) != 1:
            raise Problem("archive must contain exactly one top-level GE-Proton directory")
        top = next(iter(top_names))
        if not top.startswith("GE-Proton"):
            raise Problem("unexpected archive directory %r" % top)

        tmp_root = tempfile.mkdtemp(prefix=".tmp-geproton-", dir=dest_parent)
        try:
            real_stage = os.path.realpath(os.path.join(tmp_root, top))
            for m in members:
                if m.issym() or m.islnk():
                    target_dir = os.path.dirname(os.path.join(tmp_root, m.name)) if m.issym() else tmp_root
                    resolved = os.path.realpath(os.path.join(target_dir, m.linkname))
                    if resolved != real_stage and not resolved.startswith(real_stage + os.sep):
                        raise Problem("unsafe archive link %r -> %r" % (m.name, m.linkname))
            tf.extractall(tmp_root, filter="tar") if hasattr(tarfile, "tar_filter") else tf.extractall(tmp_root)
            extracted = os.path.join(tmp_root, top)
            if not os.path.isdir(extracted):
                raise Problem("extracted GE-Proton folder is missing")
            final = os.path.join(dest_parent, top)
            backup = None
            if os.path.exists(final):
                backup = os.path.join(dest_parent, ".old-%s-%d" % (top, os.getpid()))
                os.replace(final, backup)
            try:
                os.replace(extracted, final)
            except BaseException:
                if backup and os.path.exists(backup) and not os.path.exists(final):
                    os.replace(backup, final)
                raise
            if backup and os.path.exists(backup):
                shutil.rmtree(backup, ignore_errors=True)
            return final
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)


def install(release=None, api_url=None, hosts=None, compat_dir=None, on_progress=None,
            cancelled=None, home=None, env=None):
    """Download, verify SHA-512, and extract GE-Proton into compatibilitytools.d (keeping older builds)."""
    why = gate.refusal()
    if why:
        raise Problem(why)
    dest_parent = compat_dir or target_compat_dir(home=home, env=env)
    eff_hosts = _effective_hosts(api_url or paths.test_env("NFUA_INSTALL_GEPROTON_API") or API_URL, hosts)
    rel = release or latest_release(api_url=api_url, hosts=hosts)
    _check_url(rel["tarball_url"], eff_hosts)
    _check_url(rel["sha512_url"], eff_hosts)

    if on_progress:
        on_progress("Fetching checksum %s..." % rel["sha512_name"])
    with _get(rel["sha512_url"], eff_hosts) as resp:
        sha_text = resp.read(MAX_SHA_BYTES).decode("utf-8", errors="replace")
    want_sha = parse_sha512sum(sha_text, expected_filename=rel["tarball_name"])

    dl_dir = _downloads_dir()
    os.makedirs(dl_dir, mode=0o700, exist_ok=True)
    part = os.path.join(dl_dir, "%s.%d.tar.gz.part" % (rel["tag"], os.getpid()))
    h = hashlib.sha512()
    got = 0
    try:
        if on_progress:
            on_progress("Downloading %s..." % rel["tarball_name"])
        last_pct = -1
        with _get(rel["tarball_url"], eff_hosts) as resp, open(part, "wb") as out:
            hdr_len = resp.headers.get("Content-Length")
            total = int(hdr_len) if hdr_len and hdr_len.isdigit() else (rel.get("tarball_size") or None)
            if total and total > MAX_TAR_BYTES:
                raise Problem("GE-Proton archive exceeds size limit")
            while True:
                if cancelled and cancelled():
                    raise Problem("stopped")
                b = resp.read(1 << 16)
                if not b:
                    break
                got += len(b)
                if got > MAX_TAR_BYTES:
                    raise Problem("GE-Proton archive exceeds size limit")
                h.update(b)
                out.write(b)
                if on_progress and total:
                    pct = int(got * 20 / total)
                    if pct != last_pct:
                        last_pct = pct
                        on_progress("Downloaded %d%% (%d / %d MB)" % (pct * 5, got >> 20, max(1, total >> 20)))
        if h.hexdigest().lower() != want_sha:
            raise Problem("SHA-512 checksum mismatch for %s: archive rejected before extraction" % rel["tarball_name"])
        if on_progress:
            on_progress("SHA-512 verified; extracting to %s..." % dest_parent)
        before = [b["name"] for b in installed(dirs=[dest_parent])]
        final_dir = safe_extract_tar_gz(part, dest_parent)
        _save_state({"checked": time.time(), "latest": rel, "error": None})
        kept = [n for n in before if n != os.path.basename(final_dir)]
        if on_progress:
            on_progress("Installed %s into %s" % (os.path.basename(final_dir), dest_parent))
        return {
            "ok": True,
            "tag": rel["tag"],
            "name": os.path.basename(final_dir),
            "path": final_dir,
            "compat_dir": dest_parent,
            "sha512": want_sha,
            "kept_older": kept,
        }
    finally:
        try:
            if os.path.exists(part):
                os.unlink(part)
        except OSError:
            pass
