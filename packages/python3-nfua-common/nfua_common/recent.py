"""Freedesktop recently-used.xbel reader and atomic writer (0.2.47, M-141; standard library only).

    from nfua_common import recent
    recent.record("/path/to/file.txt", app_name="nfua-notepad")
    items = recent.read(limit=15)
"""

from datetime import datetime, timezone
import mimetypes
import os
from pathlib import Path
import re
import urllib.parse
import xml.etree.ElementTree as ET

from nfua_common import automation, config, paths

BOOKMARK_NS = "http://www.freedesktop.org/standards/desktop-bookmarks"
MIME_NS = "http://www.freedesktop.org/standards/shared-mime-info"
METADATA_OWNER = "http://freedesktop.org"
DEFAULT_LIMIT = 200

_MIME_TAG = "{%s}mime-type" % MIME_NS
_APPS_TAG = "{%s}applications" % BOOKMARK_NS
_APP_TAG = "{%s}application" % BOOKMARK_NS
_XML_BAD_RX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")

ET.register_namespace("bookmark", BOOKMARK_NS)
ET.register_namespace("mime", MIME_NS)


def _clean_xml_str(value):
    """Strip XML 1.0 disallowed control/noncharacter/surrogate codepoints from a string."""
    text = value if isinstance(value, str) else str(value)
    cleaned = _XML_BAD_RX.sub("", text)
    return cleaned.encode("utf-8", errors="replace").decode("utf-8")


def default_path(environ=None):
    """Path to the user's freedesktop recently-used.xbel ($XDG_DATA_HOME/recently-used.xbel)."""
    return paths.guard(os.path.join(paths.base("data", environ), "recently-used.xbel"), environ)


def _target_path(xbel_path, create=False):
    if xbel_path is None:
        return paths.guard(os.path.join(paths.base("data"), "recently-used.xbel"), create=create)
    expanded = os.path.expanduser(os.fspath(xbel_path))
    return paths.guard(expanded, create=create)


def _is_test_cache(real_target, real_home):
    cache = os.path.join(real_home, ".cache")
    if not paths._under(real_target, cache):
        return False
    rel = os.path.relpath(real_target, cache)
    return bool(rel and rel != "." and "test" in rel.split(os.sep)[0].lower())


def _is_real_home_blocked(target, environ=None, real_home=None):
    """True when an agent session or test harness would write to the real home's non-test files."""
    env = os.environ if environ is None else environ
    real = real_home if real_home is not None else paths._real_home()
    p = os.path.realpath(os.path.abspath(target))
    if not paths._under(p, real):
        return False
    if _is_test_cache(p, real):
        return False
    home = env.get("HOME")
    h = os.path.realpath(home) if home else None
    sandboxed = bool(h) and not paths._under(real, h)
    if sandboxed and paths._under(p, h):
        return False
    if paths.in_test(env):
        return True
    return automation.in_environ(env) or bool(automation.agent_in_tree())


def _format_ts(now=None):
    if now is None:
        dt = datetime.now(timezone.utc)
    elif isinstance(now, datetime):
        dt = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    else:
        dt = datetime.fromtimestamp(float(now), tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(text):
    if not text:
        return 0.0
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _bookmark_ts(elem):
    for attr in ("visited", "modified", "added"):
        val = elem.get(attr)
        if val:
            ts = _parse_ts(val)
            if ts > 0.0:
                return ts
    return 0.0


def _uri_to_path(uri):
    if not uri or not uri.startswith("file://"):
        return None
    parsed = urllib.parse.urlparse(uri)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return None
    return urllib.parse.unquote(parsed.path)


def _guess_mime(resolved, explicit=None):
    if isinstance(explicit, str):
        cleaned = _clean_xml_str(explicit).strip()
        if cleaned:
            return cleaned
    if resolved.is_dir():
        return "inode/directory"
    guessed, _encoding = mimetypes.guess_type(str(resolved))
    return _clean_xml_str(guessed or "application/octet-stream")


def _local_name(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_metadata(info):
    meta = next((c for c in info if _local_name(c.tag) == "metadata" and c.get("owner") == METADATA_OWNER), None)
    if meta is not None:
        return meta
    return next((c for c in info if _local_name(c.tag) == "metadata"), None)


def _ensure_metadata(bm):
    info = next((c for c in bm if _local_name(c.tag) == "info"), None)
    if info is None:
        info = ET.SubElement(bm, "info")
    meta = _find_metadata(info)
    if meta is None:
        meta = ET.SubElement(info, "metadata", {"owner": METADATA_OWNER})
    return meta


def _update_bookmark(bm, app, exec_cmd, mime_type, ts, *, explicit_mime=False):
    if not bm.get("added"):
        bm.set("added", ts)
    bm.set("modified", ts)
    bm.set("visited", ts)
    meta = _ensure_metadata(bm)
    mime_el = next((c for c in meta if _local_name(c.tag) == "mime-type"), None)
    if mime_el is None:
        ET.SubElement(meta, _MIME_TAG, {"type": mime_type})
    elif explicit_mime:
        mime_el.set("type", mime_type)
    apps_el = next((c for c in meta if _local_name(c.tag) == "applications"), None)
    if apps_el is None:
        apps_el = ET.SubElement(meta, _APPS_TAG)
    app_el = next((c for c in apps_el if _local_name(c.tag) == "application" and c.get("name") == app), None)
    if app_el is None:
        ET.SubElement(apps_el, _APP_TAG, {"name": app, "exec": exec_cmd, "modified": ts, "count": "1"})
        return
    try:
        count = max(0, int(app_el.get("count", "0"))) + 1
    except ValueError:
        count = 1
    app_el.set("exec", exec_cmd)
    app_el.set("modified", ts)
    app_el.set("count", str(count))


def _load_bookmarks(target):
    try:
        root = ET.parse(target).getroot()
    except FileNotFoundError:
        return []
    except (ET.ParseError, UnicodeDecodeError):
        return []
    if _local_name(root.tag) != "xbel":
        return []
    by_href = {}
    for child in list(root):
        if _local_name(child.tag) != "bookmark":
            continue
        href = child.get("href")
        if not href:
            continue
        prev = by_href.get(href)
        if prev is None or _bookmark_ts(child) >= _bookmark_ts(prev):
            by_href[href] = child
    return list(by_href.values())


def record(path, app_name="nfua", mime=None, xbel_path=None, *, exec_cmd=None, limit=DEFAULT_LIMIT, now=None):
    """Record PATH as recently used in XBEL_PATH (default: $XDG_DATA_HOME/recently-used.xbel).

    Ignores non-existent or unresolvable paths cleanly (returns False). Uses an atomic temp file
    in the target directory + os.replace; dedupes by href and caps to LIMIT newest entries."""
    if not path:
        return False
    try:
        resolved = Path(path).resolve()
        if not resolved.exists():
            return False
        uri = _clean_xml_str(resolved.as_uri())
    except (OSError, RuntimeError, ValueError):
        return False
    if not uri:
        return False

    explicit_mime = isinstance(mime, str) and bool(_clean_xml_str(mime).strip())
    mime_type = _guess_mime(resolved, mime)
    app = _clean_xml_str(app_name or "").strip() or "nfua"
    cmd = _clean_xml_str(exec_cmd) if exec_cmd is not None else "'%s %%u'" % app
    ts = _clean_xml_str(_format_ts(now))

    try:
        target = _target_path(xbel_path, create=True)
    except paths.RealHome:
        return False
    if _is_real_home_blocked(target):
        return False

    try:
        bookmarks = _load_bookmarks(target)
    except OSError:
        return False

    current = next((b for b in bookmarks if b.get("href") == uri), None)
    if current is None:
        current = ET.Element("bookmark", {"href": uri, "added": ts, "modified": ts, "visited": ts})
        _update_bookmark(current, app, cmd, mime_type, ts, explicit_mime=True)
        bookmarks.append(current)
    else:
        _update_bookmark(current, app, cmd, mime_type, ts, explicit_mime=explicit_mime)

    bookmarks.sort(key=lambda b: (_bookmark_ts(b), 1 if b is current else 0), reverse=True)
    if limit is not None and limit >= 0:
        bookmarks = bookmarks[:limit]

    ET.register_namespace("bookmark", BOOKMARK_NS)
    ET.register_namespace("mime", MIME_NS)
    root = ET.Element("xbel", {"version": "1.0"})
    for bm in bookmarks:
        root.append(bm)
    ET.indent(root, space="  ")
    text = ET.tostring(root, encoding="unicode", xml_declaration=True)
    if not text.endswith("\n"):
        text += "\n"
    try:
        config.atomic_write(target, text)
    except OSError:
        return False
    return True


def read(xbel_path=None, limit=None, *, existing_only=True, include_dirs=True):
    """Read file:// bookmarks from XBEL_PATH, newest first, deduped by resolved path."""
    target = _target_path(xbel_path, create=False)
    try:
        root = ET.parse(target).getroot()
    except (OSError, ET.ParseError, UnicodeDecodeError):
        return []
    if _local_name(root.tag) != "xbel":
        return []

    raw = []
    for idx, bm in enumerate(root):
        if _local_name(bm.tag) != "bookmark":
            continue
        href = bm.get("href", "")
        local = _uri_to_path(href)
        if not local:
            continue
        mime_type = None
        apps = []
        info = next((c for c in bm if _local_name(c.tag) == "info"), None)
        if info is not None:
            meta = _find_metadata(info)
            if meta is not None:
                mime_el = next((c for c in meta if _local_name(c.tag) == "mime-type"), None)
                if mime_el is not None:
                    mime_type = mime_el.get("type")
                apps_el = next((c for c in meta if _local_name(c.tag) == "applications"), None)
                if apps_el is not None:
                    for app_el in apps_el:
                        if _local_name(app_el.tag) == "application":
                            try:
                                cnt = int(app_el.get("count", "1"))
                            except ValueError:
                                cnt = 1
                            apps.append({
                                "name": app_el.get("name", ""),
                                "exec": app_el.get("exec", ""),
                                "modified": app_el.get("modified", ""),
                                "count": cnt,
                            })
        raw.append((_bookmark_ts(bm), -idx, {
            "path": local,
            "uri": href,
            "mime": mime_type,
            "added": bm.get("added", ""),
            "modified": bm.get("modified", ""),
            "visited": bm.get("visited", ""),
            "timestamp": _bookmark_ts(bm),
            "apps": apps,
        }))

    raw.sort(key=lambda item: (item[0], item[1]), reverse=True)
    out, seen = [], set()
    for _ts, _neg_idx, entry in raw:
        p = entry["path"]
        if p in seen:
            continue
        if existing_only:
            if include_dirs:
                if not os.path.exists(p):
                    continue
            elif not os.path.isfile(p):
                continue
        seen.add(p)
        out.append(entry)
        if limit is not None and len(out) >= limit:
            break
    return out
