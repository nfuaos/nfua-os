"""The instant replay ring: 2 s segments in a RAM folder, the oldest removed as new ones come.

ffmpeg's segment muxer writes `seg<N>.ts` files and appends one line per FINISHED segment to
`list.csv` (`name,start,end`). The ring keeps its own table of finished segments (index ->
file, length), so a capture that is restarted after a crash simply continues the numbering.
Saving = the newest finished segments plus the bytes of the one being written (cut at a whole
transport packet), joined by ffmpeg's concat demuxer without re-encoding."""
import os
import re
import shutil
import subprocess
import tempfile

_SEG = re.compile(r"seg(\d{8})\.(ts|mkv)$")
TS_PACKET = 188


def ram_dir(env=None):
    """Where the ring lives: $NFUA_OVERLAY_RING, else /dev/shm (big tmpfs), else the runtime folder."""
    env = os.environ if env is None else env
    if env.get("NFUA_OVERLAY_RING"):
        return env["NFUA_OVERLAY_RING"]
    if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK):
        return "/dev/shm/nfua-overlay-%d" % os.getuid()
    from nfua_common import paths
    return paths.runtime_dir("overlay", "ring")


class Ring:
    def __init__(self, folder):
        self.dir = folder
        self.done = {}                  # index -> [path, seconds]
        self._list_pos = 0

    # ---- folder
    def prepare(self, clear=True):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700)
        if clear:
            for n in os.listdir(self.dir):
                if _SEG.search(n) or n in ("list.csv", "partial.ts") or n.endswith(".pcm") or n.endswith(".txt"):
                    try:
                        os.unlink(os.path.join(self.dir, n))
                    except OSError:
                        pass
            self.done.clear()
        self._list_pos = 0

    def remove_all(self):
        """Delete the ring folder (only our own file names inside; the folder when empty)."""
        if not os.path.isdir(self.dir):
            return
        self.prepare(clear=True)
        try:
            os.rmdir(self.dir)
        except OSError:
            pass

    def next_number(self):
        nums = list(self.done) + [i for i, _p in self.files()]
        return max(nums) + 1 if nums else 0

    def restart_list(self):
        """A new capture run writes a new list.csv from its start."""
        self._list_pos = 0

    # ---- reading
    def files(self):
        """[(index, path)] of every segment file now in the folder, oldest first."""
        out = []
        try:
            names = os.listdir(self.dir)
        except OSError:
            return out
        for n in names:
            m = _SEG.search(n)
            if m:
                out.append((int(m.group(1)), os.path.join(self.dir, n)))
        return sorted(out)

    def refresh(self):
        """Read the lines ffmpeg appended to list.csv since the last call."""
        p = os.path.join(self.dir, "list.csv")
        try:
            with open(p, "rb") as f:
                f.seek(self._list_pos)
                data = f.read()
        except OSError:
            return 0
        end = data.rfind(b"\n")
        if end < 0:
            return 0
        self._list_pos += end + 1
        added = 0
        for line in data[:end].decode("utf-8", "replace").splitlines():
            parts = line.split(",")
            if len(parts) < 3:
                continue
            m = _SEG.search(parts[0])
            if not m:
                continue
            try:
                secs = max(0.0, float(parts[2]) - float(parts[1]))
            except ValueError:
                continue
            self.done[int(m.group(1))] = [os.path.join(self.dir, parts[0]), secs]
            added += 1
        return added

    def current(self):
        """(index, path) of the segment being written, or None."""
        fin = set(self.done)
        open_ = [(i, p) for i, p in self.files() if i not in fin]
        return open_[-1] if open_ else None

    def seconds(self):
        return sum(s for _p, s in self.done.values())

    def bytes(self):
        total = 0
        for _i, p in self.files():
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
        return total

    # ---- keeping it short
    def prune(self, keep_seconds, protect_from=None):
        """Remove the oldest finished segments beyond `keep_seconds` (never index >= protect_from,
        the ones a running recording has not copied yet). Returns how many went."""
        idx = sorted(self.done)
        acc, keep = 0.0, set()
        for i in reversed(idx):
            if acc >= keep_seconds:
                break
            keep.add(i)
            acc += self.done[i][1]
        gone = 0
        for i in idx:
            if i in keep or (protect_from is not None and i >= protect_from):
                continue
            try:
                os.unlink(self.done[i][0])
            except FileNotFoundError:
                pass
            except OSError:
                continue
            del self.done[i]
            gone += 1
        # files that are neither finished nor the current one (left from a crashed run)
        cur = self.current()
        for i, p in self.files():
            if i not in self.done and (cur is None or i < cur[0]) and (protect_from is None or i < protect_from):
                try:
                    os.unlink(p)
                except OSError:
                    pass
        return gone

    # ---- saving
    def pick(self, seconds):
        """Indexes of the newest finished segments covering `seconds` (oldest first)."""
        out, acc = [], 0.0
        for i in sorted(self.done, reverse=True):
            if acc >= seconds:
                break
            out.append(i)
            acc += self.done[i][1]
        return sorted(out)


def copy_partial(src, dest, min_bytes=TS_PACKET * 64):
    """Copy the whole transport packets of a segment being written; False when too short."""
    try:
        size = os.path.getsize(src)
    except OSError:
        return False
    size -= size % TS_PACKET
    if size < min_bytes:
        return False
    with open(src, "rb") as fi, open(dest, "wb") as fo:
        left = size
        while left > 0:
            b = fi.read(min(left, 1 << 20))
            if not b:
                break
            fo.write(b)
            left -= len(b)
    return True


def mkv_set_titles_inplace(path, titles):
    """Set Matroska audio track titles in-place with mkvpropedit (zero copy). Returns True on success."""
    exe = shutil.which("mkvpropedit")
    if not exe or not titles or not os.path.isfile(path):
        return False
    argv = [exe, os.path.abspath(path)]
    for i, title in enumerate(titles, 1):
        argv += ["--edit", "track:a%d" % i, "--set", "name=" + title]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def titles_match(path, titles, ffmpeg="ffmpeg"):
    """True when `path`'s audio streams already carry the exact `titles` (avoids redundant remux)."""
    if not titles:
        return True
    probe = os.path.join(os.path.dirname(ffmpeg), "ffprobe") if os.path.isabs(ffmpeg) else "ffprobe"
    probe = probe if shutil.which(probe) or os.path.exists(probe) else "ffprobe"
    try:
        import json as _json
        r = subprocess.run([probe, "-v", "error", "-select_streams", "a", "-show_entries",
                            "stream_tags=title", "-of", "json", path],
                           capture_output=True, text=True, timeout=15)
        if r.returncode != 0:
            return False
        got = [(s.get("tags") or {}).get("title") for s in (_json.loads(r.stdout or "{}").get("streams") or [])]
        return got == list(titles)
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def join(parts, out, container, ffmpeg="ffmpeg", workdir=None, timeout=600, titles=None):
    """Join segment files into one clip (no re-encoding). Written as `<out>.part` and renamed,
    so a clip with its final name is always whole. Avoids temp concat lists and redundant copies
    when a single file already matches the target container and metadata. Returns (True, out) or (False, reason)."""
    if not parts:
        return False, "nothing recorded yet"
    workdir = workdir or os.path.dirname(out)
    ext = os.path.splitext(parts[0])[1].lstrip(".").lower()
    if len(parts) == 1 and ext == container.lower() and container != "mp4":
        if not titles or (container == "mkv" and mkv_set_titles_inplace(parts[0], titles)) \
                or titles_match(parts[0], titles, ffmpeg=ffmpeg):
            try:
                if os.stat(parts[0]).st_dev == os.stat(os.path.dirname(os.path.abspath(out))).st_dev:
                    os.replace(parts[0], out)
                    return True, out
            except OSError:
                pass
    lst = None
    if len(parts) > 1:
        fd, lst = tempfile.mkstemp(prefix="concat-", suffix=".txt", dir=workdir)
        with os.fdopen(fd, "w") as f:
            for p in parts:
                f.write("file '%s'\n" % p.replace("'", "'\\''"))
        inp_args = ["-f", "concat", "-safe", "0", "-i", lst]
    else:
        inp_args = ["-i", parts[0]]
    tmp = out + ".part"
    argv = [ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y"] + inp_args + ["-map", "0", "-c", "copy"]
    for i, title in enumerate(titles or []):
        argv += ["-metadata:s:a:%d" % i, "title=" + title]
    if container == "mp4":
        argv += ["-tag:v", "hvc1", "-movflags", "+faststart", "-f", "mp4"] if _codec_is_hevc(parts[0], ffmpeg) \
            else ["-movflags", "+faststart", "-f", "mp4"]
    else:
        argv += ["-f", "matroska"]
    argv.append(tmp)
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        ok = r.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 0
        why = (r.stderr.strip().splitlines() or ["ffmpeg failed"])[-1] if not ok else ""
    except (OSError, subprocess.SubprocessError) as e:
        ok, why = False, str(e)
    finally:
        if lst:
            try:
                os.unlink(lst)
            except OSError:
                pass
    if not ok:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False, why
    os.replace(tmp, out)
    return True, out


def _codec_is_hevc(path, ffmpeg):
    probe = os.path.join(os.path.dirname(ffmpeg), "ffprobe") if os.path.isabs(ffmpeg) else "ffprobe"
    probe = probe if shutil.which(probe) or os.path.exists(probe) else "ffprobe"
    try:
        r = subprocess.run([probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=codec_name", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=20)
        return r.stdout.strip() == "hevc"
    except (OSError, subprocess.SubprocessError):
        return False
