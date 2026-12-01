"""Clipboard history on disk: ~/.local/share/nfua/clipboard/

    index.json            the list of items (metadata + a short preview), written atomically
    data/<id>/f<n>        one file per clipboard format of that item (raw bytes as offered)
    data/<id>/thumb.png   small picture for image items

No Qt here, so the model is testable on its own.  The newest `max_recent` unpinned items
are kept (25), pinned items are kept until unpinned, and unpinned pictures
are trimmed when they add up to more than `image_budget` bytes (the newest item always stays).
At most MAX_PINNED items can be pinned.
"""

import json
import os
import re
import shutil
import time
import uuid

INDEX_VERSION = 1
_ID = re.compile(r"^[0-9a-f]{16,32}$")     # anything else never becomes a path
_NAME = re.compile(r"^(f[0-9]{1,4}|thumb\.png)$")


def default_dir():
    import wire
    return wire.data_dir()


class Item:
    """One entry of the history.  `formats` is a list of [mime, file name, size]."""
    __slots__ = ("id", "time", "pinned", "kind", "preview", "formats", "files", "cut",
                 "w", "h", "key", "size", "thumb", "file")

    FIELDS = ("id", "time", "pinned", "kind", "preview", "formats", "files", "cut",
              "w", "h", "key", "size", "thumb", "file")

    def __init__(self, **kw):
        self.id = kw.get("id") or uuid.uuid4().hex[:16]
        self.time = kw.get("time") or time.time()
        self.pinned = bool(kw.get("pinned", False))
        self.kind = kw.get("kind", "text")          # text | image | files
        self.preview = kw.get("preview", "")
        self.formats = [list(f) for f in kw.get("formats", [])]
        self.files = list(kw.get("files", []))
        self.cut = bool(kw.get("cut", False))
        self.w = int(kw.get("w", 0))
        self.h = int(kw.get("h", 0))
        self.key = kw.get("key", "")
        self.size = int(kw.get("size", 0))
        self.thumb = kw.get("thumb", "")
        self.file = str(kw.get("file", "") or "")   # picture: its file in Screenshots (found lazily)

    def to_json(self):
        return {k: getattr(self, k) for k in self.FIELDS}

    def mimes(self):
        return [f[0] for f in self.formats]

    def __repr__(self):
        return f"<Item {self.id} {self.kind} pinned={self.pinned} {self.preview[:30]!r}>"


class Store:
    MAX_PINNED = 100

    def __init__(self, path=None, max_recent=25, image_budget=256 << 20, max_pinned=None):
        self.path = path or default_dir()
        self.data_dir = os.path.join(self.path, "data")
        self.index_path = os.path.join(self.path, "index.json")
        self.max_recent = max_recent
        self.image_budget = image_budget
        if max_pinned is not None:
            self.MAX_PINNED = max_pinned        # instance value over the class default
        self._items = []                  # newest first (pinned and unpinned mixed)
        self.dirty = False
        self.recovered = ""               # "backup" / "none" when index.json was damaged
        self._orphan_cleanup = True

    # ---------------------------------------------------------------- loading / saving
    def load(self):
        os.makedirs(self.data_dir, mode=0o700, exist_ok=True)
        try:
            os.chmod(self.path, 0o700)    # the history can hold anything the user copied
        except OSError:
            pass
        self.recovered = ""
        self.dirty = False
        bak = self.index_path + ".bak"
        try:
            has_data = any(os.scandir(self.data_dir))
        except OSError:
            has_data = False
        has_bak = os.path.exists(bak)
        items, ok, missing = self._read_index_checked(self.index_path)
        if missing:
            if not has_bak and not has_data:
                self._orphan_cleanup = True
            else:
                # index.json went missing while .bak or data/ items exist: recover from .bak
                # and never drop unindexed items from data/.
                items, ok_bak, _ = self._read_index_checked(bak)
                self.recovered = "backup" if ok_bak else "none"
                self.dirty = True
                self._orphan_cleanup = False
        elif not ok:
            # damaged index: try the previous good one; never delete data we can't account for
            bad = self.index_path + ".corrupt"
            try:
                if os.path.exists(self.index_path) and not os.path.exists(bad):
                    os.replace(self.index_path, bad)
            except OSError:
                pass
            items, ok_bak, _ = self._read_index_checked(bak)
            self.recovered = "backup" if ok_bak else "none"
            self.dirty = True
            self._orphan_cleanup = False
        else:
            self._orphan_cleanup = True
        items.sort(key=lambda i: i.time, reverse=True)
        self._items = items
        if self._orphan_cleanup:
            self._drop_orphans()
        return self

    def _read_index(self, path):
        """(items, readable).  A missing file is readable (empty history); a broken entry
        is skipped on its own instead of losing the whole history."""
        items, ok, missing = self._read_index_checked(path)
        return items, (True if missing else ok)

    def _read_index_checked(self, path):
        """(items, readable, missing).  `readable` is False when the file is missing or damaged."""
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except FileNotFoundError:
            return [], False, True
        except (OSError, ValueError, UnicodeDecodeError):
            return [], False, False
        if not isinstance(doc, dict) or not isinstance(doc.get("items", []), list):
            return [], False, False
        items, seen = [], set()
        for d in doc.get("items", []):
            try:
                if not isinstance(d, dict) or not _ID.match(str(d.get("id", ""))) or d["id"] in seen:
                    continue
                it = Item(**{k: v for k, v in d.items() if k in Item.FIELDS})
                it.time = float(it.time)
                it.preview = str(it.preview)
                it.files = [str(x) for x in it.files]
                it.formats = [[str(m), str(n), int(z)] for m, n, z in it.formats if _NAME.match(str(n))]
                if it.thumb and not _NAME.match(str(it.thumb)):
                    it.thumb = ""
                if it.kind not in ("text", "image", "files"):
                    continue
                d_ = self.item_dir(it.id)
                # data files must exist, or the item can't be pasted
                if not it.formats or not all(os.path.isfile(os.path.join(d_, n)) for _, n, _z in it.formats):
                    continue
                if it.thumb and not os.path.isfile(os.path.join(d_, it.thumb)):
                    it.thumb = ""
            except (TypeError, ValueError, KeyError):
                continue
            seen.add(it.id)
            items.append(it)
        return items, True, False

    @staticmethod
    def _fsync_dir(folder):
        try:
            flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
            fd = os.open(folder, flags)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)

    def _backup_valid_index(self):
        """Copy an existing valid index.json to .bak without ever removing index.json first."""
        if not os.path.exists(self.index_path):
            return
        try:
            with open(self.index_path, "rb") as f:
                raw = f.read()
            doc = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return
        if not isinstance(doc, dict) or not isinstance(doc.get("items", []), list):
            return
        bak = self.index_path + ".bak"
        bak_tmp = bak + ".tmp"
        try:
            if os.path.exists(bak_tmp):
                os.unlink(bak_tmp)
            os.link(self.index_path, bak_tmp)
            os.replace(bak_tmp, bak)
            return
        except OSError:
            try:
                if os.path.exists(bak_tmp):
                    os.unlink(bak_tmp)
            except OSError:
                pass
        try:
            with open(bak_tmp, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            os.replace(bak_tmp, bak)
        except OSError:
            try:
                os.unlink(bak_tmp)
            except OSError:
                pass

    def save(self):
        doc = {"version": INDEX_VERSION, "items": [i.to_json() for i in self._items]}
        tmp = self.index_path + ".tmp"
        self._backup_valid_index()
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.index_path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        self._fsync_dir(os.path.dirname(self.index_path) or ".")
        self.dirty = False

    def _drop_orphans(self):
        """Data folders without an index entry (a crash between writing data and index)."""
        known = {i.id for i in self._items}
        try:
            names = os.listdir(self.data_dir)
        except OSError:
            return
        for n in names:
            if n not in known:
                shutil.rmtree(os.path.join(self.data_dir, n), ignore_errors=True)

    # ---------------------------------------------------------------- access
    def item_dir(self, item_id):
        if not _ID.match(str(item_id)):
            raise ValueError(f"bad item id {item_id!r}")
        return os.path.join(self.data_dir, item_id)

    def items(self):
        """Display order: pinned first, then the rest; newest first within each group."""
        return [i for i in self._items if i.pinned] + [i for i in self._items if not i.pinned]

    def get(self, item_id):
        for i in self._items:
            if i.id == item_id:
                return i
        return None

    def find_key(self, key):
        for i in self._items:
            if key and i.key == key:
                return i
        return None

    def read_formats(self, item):
        """{mime: bytes} of an item, in the order they were offered."""
        out = {}
        d = self.item_dir(item.id)
        for mime, name, _size in item.formats:
            try:
                with open(os.path.join(d, name), "rb") as f:
                    out[mime] = f.read()
            except OSError:
                pass
        return out

    def thumb_path(self, item):
        return os.path.join(self.item_dir(item.id), item.thumb) if item.thumb else ""

    # ---------------------------------------------------------------- changes
    def add(self, item, payload, thumb_png=None, keep_time=False):
        """Add a captured item.  payload = {mime: bytes}.  When the same content is already
        in the history it moves to the top instead (returns (existing, False))."""
        old = self.find_key(item.key)
        if old is not None:
            old.time = max(time.time(), self._newest_time() + 1e-6)
            self._sort()
            self.dirty = True
            return old, False
        final = self.item_dir(item.id)
        tmp = final + ".part"
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            os.makedirs(tmp, mode=0o700)
            item.formats = []
            total = 0
            for n, (mime, data) in enumerate(payload.items()):
                name = f"f{n}"
                with open(os.path.join(tmp, name), "wb") as f:
                    f.write(data)
                item.formats.append([mime, name, len(data)])
                total += len(data)
            if thumb_png:
                with open(os.path.join(tmp, "thumb.png"), "wb") as f:
                    f.write(thumb_png)
                item.thumb = "thumb.png"
            item.size = total
            os.replace(tmp, final)
        except OSError:                       # disk full etc.: leave nothing half-written
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        if not keep_time:      # keep_time: finished late (picture decoded in a thread)
            item.time = max(item.time, self._newest_time() + 1e-6)
        self._items.insert(0, item)
        self._sort()
        self._trim()
        self.dirty = True
        return item, True

    def touch(self, item):
        """Used again (pasted from the history): newest of its group."""
        item.time = max(time.time(), self._newest_time() + 1e-6)
        self._sort()
        self.dirty = True

    def can_pin(self):
        return sum(1 for i in self._items if i.pinned) < self.MAX_PINNED

    def pin(self, item, on=True):
        if on and not item.pinned and not self.can_pin():
            return False
        item.pinned = bool(on)
        self._trim()
        self.dirty = True
        return True

    def delete(self, item):
        self._items = [i for i in self._items if i.id != item.id]
        shutil.rmtree(self.item_dir(item.id), ignore_errors=True)
        self.dirty = True

    CLEARED_KEEP = 5           # Clear all batches kept for Restore
    CLEARED_DAYS = 7

    def clear(self):
        """Clear all: everything except pinned items.  The cleared items are moved to
        cleared/<time>/ instead of being deleted, so restore_cleared() can bring them back
        (the last CLEARED_KEEP batches, at most CLEARED_DAYS days).  Returns how many."""
        gone = [i for i in self._items if not i.pinned]
        if not gone:
            return 0
        root = os.path.join(self.path, "cleared")
        batch = os.path.join(root, time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
        os.makedirs(batch, mode=0o700)
        moved = []
        for it in gone:
            try:
                os.replace(self.item_dir(it.id), os.path.join(batch, it.id))
                moved.append(it)
            except OSError:
                shutil.rmtree(self.item_dir(it.id), ignore_errors=True)
        tmp = os.path.join(batch, "items.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"cleared": time.time(), "items": [i.to_json() for i in moved]}, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(batch, "items.json"))
        self._items = [i for i in self._items if i.pinned]
        self.dirty = True
        self._prune_cleared()
        return len(gone)

    def cleared_batches(self):
        """Restorable Clear all batches, newest first: [(path, item count, time)]."""
        root = os.path.join(self.path, "cleared")
        out = []
        try:
            names = sorted(os.listdir(root), reverse=True)
        except OSError:
            return out
        for n in names:
            try:
                with open(os.path.join(root, n, "items.json"), encoding="utf-8") as f:
                    doc = json.load(f)
                out.append((os.path.join(root, n), len(doc.get("items", [])), float(doc.get("cleared", 0))))
            except (OSError, ValueError, TypeError):
                continue
        return out

    def restore_cleared(self):
        """Bring back the newest Clear all batch.  Returns how many items came back."""
        batches = self.cleared_batches()
        if not batches:
            return 0
        batch = batches[0][0]
        with open(os.path.join(batch, "items.json"), encoding="utf-8") as f:
            doc = json.load(f)
        have = {i.id for i in self._items}
        keys = {i.key for i in self._items}
        back = 0
        for d in doc.get("items", []):
            try:
                it = Item(**{k: v for k, v in d.items() if k in Item.FIELDS})
                src = os.path.join(batch, str(it.id))
                if not _ID.match(str(it.id)) or it.id in have or not os.path.isdir(src):
                    continue
                if it.key and it.key in keys:          # copied again since: keep the newer one
                    continue
                os.replace(src, self.item_dir(it.id))
            except (OSError, TypeError, ValueError):
                continue
            self._items.append(it)
            back += 1
        shutil.rmtree(batch, ignore_errors=True)
        self._sort()
        self._trim()
        self.dirty = True
        return back

    def _prune_cleared(self):
        old = time.time() - self.CLEARED_DAYS * 86400
        for n, (path, _count, when) in enumerate(self.cleared_batches()):
            if n >= self.CLEARED_KEEP or when < old:
                shutil.rmtree(path, ignore_errors=True)

    # ---------------------------------------------------------------- internals
    def _newest_time(self):
        return max((i.time for i in self._items), default=0.0)

    def _sort(self):
        self._items.sort(key=lambda i: i.time, reverse=True)

    def _trim(self):
        unpinned = [i for i in self._items if not i.pinned]
        for it in unpinned[self.max_recent:]:
            self.delete(it)
        # all unpinned items together stay within the byte budget (newest win), so 25
        # screenshots or 25 huge texts can't fill the disk
        used = 0
        for it in [i for i in self._items if not i.pinned]:
            used += it.size
            if used > self.image_budget and it is not self._items[0]:
                self.delete(it)
