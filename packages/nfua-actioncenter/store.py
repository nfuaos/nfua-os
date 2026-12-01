"""Notification history on disk (no Qt).  ~/.local/share/nfua/actioncenter/ (mode 0700):

    history.json      list of entries, newest last (atomic writes)
    img/<uid>.png     pictures that came with notifications (avatars, previews), scaled

An entry is a dict:
    uid       our own id (int, increasing, never reused)
    nid       the notification server's id (for actions / closing)
    owner     unique D-Bus name of the server when it arrived (ids are only valid for it)
    key       group key (desktop entry, else app name)
    app       app name shown in the group header
    desktop   desktop-entry hint ('' if none)
    icon      app icon (theme name, path or file:// URL)
    summary, body   plain text (markup removed)
    actions   [[key, label], ...]
    time      unix time it arrived
    image     file name in img/ ('' if none);  image_icon: icon name given as image
    urgency   0 low, 1 normal, 2 critical
    pid       sender pid (0 if unknown)
"""

import html
import json
import os
import re
import tempfile
import time

MAX_ENTRIES = 300


def data_dir():
    if os.environ.get("NFUA_AC_DATA"):
        return os.environ["NFUA_AC_DATA"]
    import options                       # ~/.local/share/nfua/actioncenter, copied once from the legacy folder
    return options.moved_dir("data", options.OLD_APP)


_TAG = re.compile(r"<[^>]*>")
_BR = re.compile(r"<\s*(br|/p|p)\s*/?\s*>", re.I)


def plain(text, markup=True):
    """Notification body → plain text (the spec allows b, i, u, a, img and entities)."""
    if not text:
        return ""
    text = str(text)[:20000]
    if markup and ("<" in text or "&" in text):
        text = _BR.sub("\n", text)
        text = _TAG.sub("", text)
        text = html.unescape(text)
    text = text.replace("\x00", "")
    return text.strip()


_HREF = re.compile(r"""<a\s[^>]*href\s*=\s*["']([^"']+)["']""", re.I)
_URL = re.compile(r"https?://[^\s<>\"']+")


def links(raw):
    """http(s) links in a notification body: <a href> targets first, then bare URLs (max 5)."""
    if not raw:
        return []
    raw = str(raw)[:20000]
    out = []
    for u in _HREF.findall(raw) + _URL.findall(html.unescape(_TAG.sub(" ", raw))):
        u = html.unescape(u).rstrip(".,;:!?)]}")
        if u.startswith(("http://", "https://")) and u not in out and len(u) < 2048:
            out.append(u)
    return out[:5]


_STR = ("owner", "key", "app", "desktop", "icon", "summary", "body", "image", "image_icon")
_INT = ("nid", "urgency", "pid")


def _clean(e):
    """An entry from disk with every field of the right type (None = unusable)."""
    if not isinstance(e, dict):
        return None
    try:
        uid = int(e["uid"])
    except (KeyError, TypeError, ValueError):
        return None
    out = dict(e)
    out["uid"] = uid
    for k in _STR:
        v = out.get(k)
        out[k] = v if isinstance(v, str) else ("" if v is None else str(v))
    for k in _INT:
        try:
            out[k] = int(out.get(k) or 0)
        except (TypeError, ValueError):
            out[k] = 0
    try:
        out["time"] = float(out.get("time") or 0)
    except (TypeError, ValueError):
        out["time"] = 0.0
    acts = out.get("actions")
    out["actions"] = [[str(a[0]), str(a[1])] for a in acts if isinstance(a, (list, tuple)) and len(a) == 2] \
        if isinstance(acts, list) else []
    lk = out.get("links")
    out["links"] = [str(u) for u in lk if isinstance(u, str)][:5] if isinstance(lk, list) else []
    if out["image"] and ("/" in out["image"] or out["image"].startswith(".")):
        out["image"] = ""                 # only plain file names inside img/
    out["key"] = out["key"] or out["app"] or "Notifications"
    out["resident"] = bool(out.get("resident"))
    for k in ("snooze_until",):
        try:
            out[k] = float(out.get(k) or 0)
        except (TypeError, ValueError):
            out[k] = 0.0
    v = out.get("value")
    out["value"] = max(0, min(100, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    return out


class Store:
    def __init__(self, path=None):
        self.path = path or data_dir()
        self.file = os.path.join(self.path, "history.json")
        self.img_dir = os.path.join(self.path, "img")
        self.entries = []           # oldest first
        self.next_uid = 1
        self.dirty = False
        self.recovered = ""
        self.trash = []             # last dismissed batch (pictures kept until purge_trash())

    # ------------------------------------------------------------------ disk
    def load(self):
        os.makedirs(self.img_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(self.path, 0o700)
        except OSError:
            pass
        try:
            with open(self.file) as f:
                data = json.load(f)
            if not isinstance(data, dict) or not isinstance(data.get("entries", []), list):
                raise ValueError("not a history file")
            ents = [c for c in (_clean(e) for e in data.get("entries", [])) if c is not None]
            self.entries = ents[-MAX_ENTRIES:]
            self.next_uid = max([int(data.get("next_uid", 1))] + [e["uid"] + 1 for e in self.entries])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError) as e:
            self.recovered = repr(e)
            try:
                os.replace(self.file, self.file + ".corrupt")
            except OSError:
                pass
            self.entries = []
        self._clean_images()
        return self

    def save(self):
        data = {"version": 1, "next_uid": self.next_uid, "entries": self.entries}
        fd, tmp = tempfile.mkstemp(prefix=".history.", dir=self.path)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.file)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self.dirty = False

    def _clean_images(self):
        keep = {e.get("image") for e in self.entries if e.get("image")}
        try:
            for n in os.listdir(self.img_dir):
                if n not in keep:
                    try:
                        os.unlink(os.path.join(self.img_dir, n))
                    except OSError:
                        pass
        except OSError:
            pass

    def image_path(self, e):
        return os.path.join(self.img_dir, e["image"]) if e.get("image") else ""

    def _drop_image(self, e):
        if e.get("image"):
            try:
                os.unlink(self.image_path(e))
            except OSError:
                pass

    # ------------------------------------------------------------------ edits
    def new_uid(self):
        u = self.next_uid
        self.next_uid += 1
        return u

    def add(self, e):
        """Add an entry (it must have a uid from new_uid()).  A notification that replaces
        an earlier one from the same server (replaces_id) takes its place: the old entry
        goes, the new one is the newest."""
        rep = e.pop("replaces", 0)
        if rep:
            old = self.find_nid(e.get("owner"), rep)
            if old is not None:
                self._remove(old)
        e.setdefault("time", time.time())
        self.entries.append(e)
        while len(self.entries) > MAX_ENTRIES:
            self._remove(self.entries[0])
        self.dirty = True
        return e

    def _remove(self, e, keep=False):
        try:
            self.entries.remove(e)
        except ValueError:
            return False
        if keep:
            self.trash.append(e)
        else:
            self._drop_image(e)
        self.dirty = True
        return True

    # ------------------------------------------------------------------ undo
    def begin_trash(self):
        """Start a new undoable batch: the previous one is gone for good."""
        self.purge_trash()

    def purge_trash(self):
        for e in self.trash:
            self._drop_image(e)
        self.trash = []

    def undo(self):
        """Put the last dismissed batch back (in arrival order)."""
        back, self.trash = self.trash, []
        if not back:
            return []
        self.entries = sorted(self.entries + back, key=lambda e: (e.get("time", 0), e["uid"]))
        self.dirty = True
        return back

    # ------------------------------------------------------------------ snooze
    def snooze(self, uid, until):
        e = self.get(uid)
        if e is not None:
            e["snooze_until"] = float(until)
            self.dirty = True
        return e

    def snoozed(self, now=None):
        now = time.time() if now is None else now
        return [e for e in self.entries if e.get("snooze_until", 0) > now]

    def wake_due(self, now=None):
        """Entries whose reminder time has come: they become the newest again."""
        now = time.time() if now is None else now
        due = [e for e in self.entries if 0 < e.get("snooze_until", 0) <= now]
        for e in due:
            self.entries.remove(e)
            e.pop("snooze_until", None)
            e["time"] = now
            e["reminded"] = True
            self.entries.append(e)
            self.dirty = True
        return due

    def get(self, uid):
        for e in self.entries:
            if e["uid"] == uid:
                return e
        return None

    def find_nid(self, owner, nid):
        for e in reversed(self.entries):
            if e.get("nid") == nid and e.get("owner") == owner:
                return e
        return None

    def remove(self, uid, keep=False):
        e = self.get(uid)
        return self._remove(e, keep) if e else None

    def remove_group(self, key, keep=False):
        gone = [e for e in self.entries if e.get("key") == key]
        for e in gone:
            self._remove(e, keep)
        return gone

    def clear(self, keep=False):
        gone = list(self.entries)
        for e in gone:
            self._remove(e, keep)
        return gone

    # ------------------------------------------------------------------ views
    def groups(self):
        """[(key, [entries newest first])], groups ordered by their newest entry."""
        by = {}
        order = []
        now = time.time()
        for e in reversed(self.entries):
            if e.get("snooze_until", 0) > now:
                continue                      # hidden until its reminder time
            k = e.get("key") or e.get("app") or "?"
            if k not in by:
                by[k] = []
                order.append(k)
            by[k].append(e)
        return [(k, by[k]) for k in order]

    def count(self):
        return len(self.entries)

    def visible_count(self):
        now = time.time()
        return sum(1 for e in self.entries if e.get("snooze_until", 0) <= now)
