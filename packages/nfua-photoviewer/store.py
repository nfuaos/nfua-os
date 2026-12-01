"""Decoded pictures shared by every window: the cache, prefetching, and job bookkeeping.

The cache holds pictures as previews (scaled to the window); full-size images are kept
only for the pictures windows show right now.  It is trimmed to a byte budget, oldest
first, so flipping through thousands of files never grows memory."""

import gc
import os
from collections import OrderedDict

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

import decode as D

P_CURRENT, P_FULL, P_NEAR, P_FAR = 0, 1, 2, 4
CACHE_BUDGET = 320 * D.MB


class Store(QObject):
    updated = pyqtSignal(str)            # something changed for this path
    region_ready = pyqtSignal(object)    # a zoomed piece (vector / huge JPEG) is ready

    def __init__(self, threads=3, parent=None):
        super().__init__(parent)
        self.pool = D.Pool(threads, self)
        self.pool.done.connect(self._done)
        self.pics = OrderedDict()        # (path, page) -> Picture (most recent last)
        self.jobs = {}                   # key -> Job (queued or running)
        self.wanted = {}                 # owner id -> set of (path, page) it wants
        self.current = {}                # owner id -> (path, page) shown now
        self.turns = {}                  # path -> quarter turns shown but not saved
        self.dpr = 1.0
        self.decodes = 0                 # statistics (tests)
        self.trim_timer = QTimer(self, singleShot=True, interval=50, timeout=self.trim)
        self.cached_bytes = 0

    # ---------------------------------------------------------------- lookup
    def get(self, path, page=0, check=False):
        """The cached picture (None when absent or the file changed, if check)."""
        key = (path, page)
        pic = self.pics.get(key)
        if pic is None:
            return None
        if check:
            try:
                stamp = D.file_stamp(path)
            except OSError:
                stamp = None
            if stamp != pic.stamp and not (pic.error is not None and pic.error.kind == "missing" and stamp is None):
                self.pics.pop(key, None)
                return None
        self.pics.move_to_end(key)
        return pic

    def fits(self, pic, box):
        """Is the preview right for a picture area of `box`?"""
        if pic is None or not pic.ok:
            return True
        fw, fh = D.fit_size(pic.width, pic.height, *box)
        pv = pic.preview
        # made for this very box (whatever size came out), or an interim RAW preview the
        # full decode replaces anyway
        return (pv.width(), pv.height()) == (fw, fh) or pic.interim or tuple(pic.box) == tuple(box)

    # ---------------------------------------------------------------- requests
    def request(self, owner, path, box, page=0, prio=P_CURRENT, full=False):
        """Make sure `path` gets decoded for `box`.  Returns the cached picture (maybe
        made for another box) or None."""
        key = (path, page)
        pic = self.get(path, page)
        if pic is not None and pic.error is not None:
            return pic
        if pic is not None and self.fits(pic, box):
            if full and not pic.full_ready() and not pic.vector and not pic.region_mode and pic.frames <= 1:
                self.request_full(path, page, prio=P_FULL if prio == P_CURRENT else prio + 1)
            return pic
        if pic is not None and pic.full is not None and not pic.interim:
            self._submit(("scale", path, page, box), prio, self._rescale_fn(pic, box), path=path, page=page)
            return pic
        jk = ("decode", path, page)
        job = self.jobs.get(jk)
        if job is not None and job.info.get("box") == tuple(box) and (job.info.get("full") or not full):
            if job.prio > prio and not job.started:    # more urgent now: queue it again in front
                job.cancelled = True
                del self.jobs[jk]
            else:
                return pic
        dpr = self.dpr
        ahead = prio >= P_NEAR
        self._submit(jk, prio, lambda: D.decode(path, box, page, full, dpr, prefetch=ahead), path=path, page=page,
                     box=tuple(box), full=full)
        return pic

    def request_full(self, path, page=0, prio=P_FULL):
        pic = self.get(path, page)
        if pic is None or not pic.ok or pic.full_ready() or pic.vector or pic.region_mode:
            return
        if pic.frames > 1:
            return
        key = ("full", path, page)
        if key in self.jobs:
            return
        box = pic.box
        self._submit(key, prio, lambda: self._full_fn(path, page, pic, box), path=path, page=page)

    def request_mips(self, pic):
        if pic.full is None or pic.mips or pic.full is pic.preview:
            return
        key = ("mips", pic.path, pic.page)
        if key in self.jobs:
            return
        full, small = pic.full, (pic.preview.width(), pic.preview.height())
        self._submit(key, P_FULL, lambda: D.make_mips(full, small), path=pic.path, page=pic.page,
                     target=pic)

    def request_region(self, owner, pic, scale, rect, token):
        """Draw part `rect` (QRect in picture pixels at `scale`) of a vector / huge picture."""
        key = ("region", owner)
        old = self.jobs.get(key)
        if old is not None:
            old.cancelled = True
        path = pic.path
        full_w, full_h = max(1, round(pic.width * scale)), max(1, round(pic.height * scale))
        if pic.vector:
            fn = lambda: D.render_vector(path, full_w, full_h, rect)
        else:
            o = pic.orientation if pic.orientation != 1 else _jpeg_orientation(path)
            fn = lambda: D.render_jpeg_region(path, pic.width, pic.height, scale, rect, o)
        self._submit(key, P_FULL, fn, path=path, owner=owner, token=token, scale=scale, rect=rect,
                     region=True)

    def _full_fn(self, path, page, pic, box):
        img = D.decode_full(path, page, pic)
        if img is None or img.isNull():
            return None
        turns = self.turns.get(path, 0)
        img = D.turned(img, turns)
        preview = None
        if pic.interim or (img.width(), img.height()) != (pic.width, pic.height):
            fw, fh = D.fit_size(img.width(), img.height(), *box)
            preview = D.smooth_scaled(img, fw, fh) if (fw, fh) != (img.width(), img.height()) else img
        return img, preview

    @staticmethod
    def _rescale_fn(pic, box):
        full = pic.full

        def fn():
            fw, fh = D.fit_size(full.width(), full.height(), *box)
            return D.smooth_scaled(full, fw, fh) if (fw, fh) != (full.width(), full.height()) else full
        return fn

    def _submit(self, key, prio, fn, **info):
        old = self.jobs.get(key)
        if old is not None:
            old.cancelled = True
        job = D.Job(prio, key, fn, **info)
        self.jobs[key] = job
        self.pool.submit(job)
        return job

    def want(self, owner, keys, current=None):
        """The pictures `owner` cares about now; queued jobs nobody wants are dropped."""
        self.wanted[owner] = set(keys)
        if current is not None:
            self.current[owner] = current
        keep = set()
        for s in self.wanted.values():
            keep |= s
        for key, job in list(self.jobs.items()):
            if key[0] in ("decode", "full", "scale", "mips") and (key[1], key[2]) not in keep:
                job.cancelled = True
                del self.jobs[key]
        self._trim_soon()

    def _trim_soon(self):
        # never restarted while pending: fast flipping must not keep postponing it
        if not self.trim_timer.isActive():
            self.trim_timer.start()

    def release(self, owner):
        self.wanted.pop(owner, None)
        self.current.pop(owner, None)
        j = self.jobs.pop(("region", owner), None)
        if j is not None:
            j.cancelled = True
        self.want(owner, [])

    def forget(self, path):
        for key in [k for k in self.pics if k[0] == path]:
            del self.pics[key]
        self._drop_jobs(path)

    def _drop_jobs(self, path):
        for key, job in list(self.jobs.items()):
            if len(key) > 1 and key[1] == path:
                job.cancelled = True
                job.info["stale"] = True
                del self.jobs[key]

    def clear(self):
        for job in self.jobs.values():
            job.cancelled = True
        self.jobs.clear()
        self.pics.clear()
        gc.collect()

    # ---------------------------------------------------------------- results
    def _done(self, job):
        if self.jobs.get(job.key) is job:
            del self.jobs[job.key]
        if job.info.get("stale"):
            return                          # the file was turned or deleted meanwhile
        kind = job.key[0]
        if job.cancelled and kind != "decode":
            return                          # (a finished decode is worth keeping anyway)
        path = job.info.get("path")
        page = job.info.get("page", 0)
        if kind == "region":
            if not job.cancelled and job.error is None and job.result is not None:
                self.region_ready.emit(job)
            return
        if job.error is not None:
            if kind != "decode":
                return
            pic = D.Picture(path)
            pic.error = D.DecodeError("damaged", f"{type(job.error).__name__}: {job.error}")
            try:
                pic.stamp = D.file_stamp(path)
            except OSError:
                pass
            job.result = pic
        if kind == "decode":
            pic = job.result
            if pic.error is not None and pic.error.kind == "deferred":
                return                      # a huge neighbour: decoded when it is shown
            self.decodes += 1
            old = self.pics.get((path, page))
            turns = self.turns.get(path, 0)
            if turns and pic.ok:
                _turn_pic(pic, turns)
            if old is not None and old.ok and pic.ok and old.stamp == pic.stamp and pic.full is None \
                    and old.full is not None and not old.interim:
                pic.full, pic.mips = old.full, old.mips          # keep a full image already there
            self.pics[(path, page)] = pic
            self.pics.move_to_end((path, page))
            if pic.ok and pic.interim and self._is_current(path, page):
                self.request_full(path, page)
        elif kind == "full":
            pic = self.pics.get((path, page))
            if pic is None or job.result is None:
                if pic is not None and job.result is None and not pic.interim:
                    pic.region_mode = pic.fmt == "jpeg"
                if pic is not None and pic.interim:
                    pic.interim = False
                self.updated.emit(path)
                return
            img, preview = job.result
            pic.full = img
            pic.mips = []
            if preview is not None:
                pic.preview = preview
                pic.width, pic.height = img.width(), img.height()
            if pic.interim:
                pic.interim = False
                pic.via = "libraw"
        elif kind == "scale":
            pic = self.pics.get((path, page))
            if pic is None or pic.full is None:
                return
            pic.preview = job.result
            pic.box = job.key[3]
        elif kind == "mips":
            pic = job.info["target"]
            if self.pics.get((path, page)) is pic and pic.full is not None:
                pic.mips = job.result
        self._trim_soon()
        if self.total_bytes() > CACHE_BUDGET * 1.25:
            self.trim()
        self.updated.emit(path)

    def _is_current(self, path, page):
        return (path, page) in self.current.values()

    # ---------------------------------------------------------------- memory
    def total_bytes(self):
        return sum(p.nbytes() for p in self.pics.values())

    def trim(self):
        cur = set(self.current.values())
        wanted = set()
        for s in self.wanted.values():
            wanted |= s
        for key, pic in self.pics.items():
            if key not in cur and (pic.full is not None and pic.full is not pic.preview or pic.mips):
                pic.drop_full()
        total = self.total_bytes()
        if total <= CACHE_BUDGET:
            return
        for key in list(self.pics):
            if total <= CACHE_BUDGET * 0.85:
                break
            if key in cur or key in wanted:
                continue
            total -= self.pics.pop(key).nbytes()
        if total > CACHE_BUDGET:                       # still over: neighbours go too, not the shown ones
            for key in list(self.pics):
                if total <= CACHE_BUDGET or key in cur:
                    continue
                total -= self.pics.pop(key).nbytes()

    # ---------------------------------------------------------------- rotation
    def turn(self, path, quarter_turns, saved):
        """Show `path` turned clockwise; `saved` = the file itself was turned too."""
        if not saved:
            self.turns[path] = (self.turns.get(path, 0) + quarter_turns) % 4
        for key, pic in self.pics.items():
            if key[0] == path and pic.ok:
                _turn_pic(pic, quarter_turns, keep_region=saved)
                if saved:
                    try:
                        pic.stamp = D.file_stamp(path)
                    except OSError:
                        pass
        self._drop_jobs(path)
        self.updated.emit(path)


def _turn_pic(pic, q, keep_region=False):
    q %= 4
    if not q:
        return
    same = pic.full is pic.preview
    pic.preview = D.turned(pic.preview, q)
    pic.full = pic.preview if same else (D.turned(pic.full, q) if pic.full is not None else None)
    pic.mips = []
    if q % 2:
        pic.width, pic.height = pic.height, pic.width
    pic.box = (0, 0)                    # fitted again for the new shape
    pic.region_mode = pic.region_mode and keep_region


def _jpeg_orientation(path):
    import meta
    return meta.exif_orientation(path)
