"""Folder preview media selection tests (offscreen, throwaway HOME):
- _COVER_NAMES keeps strict priority over newer-mtime images (in existing sorted cover order).
- Local paths scan up to 2,000 entries and sort remaining images newest-mtime-first
  (st_mtime_ns descending, deterministic natural-name/path tie-breaker).
- Network paths (_is_network_path True) keep the 300 scan cap and perform no per-entry
  stat() flood for mtime sorting.
    python3 tests/folder_media_test.py        (exit 1 on failure; V=1 prints every check)"""
import os
import pwd
import shutil
import sys
import tempfile

REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SB = tempfile.mkdtemp(prefix="nfx-foldermedia-", dir=os.path.join(REAL_HOME, ".cache"))
H = SB + "/home"
for d in (".local/share", ".config", ".cache"):
    os.makedirs(H + "/" + d)

sys.path.insert(0, os.environ.get("NFUA_COMMON") or os.environ.get("WIN10COMMON")
                or os.path.join(REAL_HOME, "Claude", "nfua-common"))
from nfua_common import testing
from nfua_common.testing import offscreen

offscreen.setup(app="nfua-explorer", sandbox=False)
os.environ.update(
    HOME=H,
    XDG_DATA_HOME=H + "/.local/share",
    XDG_CONFIG_HOME=H + "/.config",
    XDG_CACHE_HOME=H + "/.cache",
    QT_QPA_PLATFORM="offscreen",
    NFUA_EXPLORER_CONFIG=SB + "/cfg.json",
    NFUA_EXPLORER_SERVER="nfx-foldermedia",
)
sys.path.insert(0, ROOT)
open(SB + "/cfg.json", "w").write("{}")

import core  # noqa: E402
import widgets as W  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
core.init_async()

ok, count, failed = True, 0, []


def check(name, cond, detail=""):
    global ok, count
    ok &= bool(cond)
    count += 1
    if not cond:
        failed.append("%s (%s)" % (name, detail) if detail != "" else name)
    if not cond or os.environ.get("V"):
        print(("PASS " if cond else "FAIL ") + name
              + ((" -> " + repr(detail)) if not cond and detail != "" else ""),
              flush=True)


def make_file(path, mtime_ns):
    with open(path, "wb") as f:
        f.write(b"x")
    os.utime(path, ns=(mtime_ns, mtime_ns))


# 1. _COVER_NAMES strict priority over newer-mtime images (in existing sorted order)
d1 = os.path.join(SB, "covers")
os.makedirs(d1)
make_file(os.path.join(d1, "folder.png"), 1_000_000_000)
make_file(os.path.join(d1, "cover.png"), 2_000_000_000)
make_file(os.path.join(d1, "b_old.png"), 3_000_000_000)
make_file(os.path.join(d1, "a_newer.png"), 8_000_000_000_000)
make_file(os.path.join(d1, "z_newest.png"), 9_000_000_000_000)

check("cover priority: _folder_media picks cover over newer-mtime images",
      W._folder_media(d1) == os.path.join(d1, "cover.png"),
      W._folder_media(d1))
check("cover priority: _folder_media_list puts cover first, then newest mtime images",
      W._folder_media_list(d1, 3) == [
          os.path.join(d1, "cover.png"),
          os.path.join(d1, "z_newest.png"),
          os.path.join(d1, "a_newer.png"),
      ],
      W._folder_media_list(d1, 3))

# Adding albumart.png with oldest mtime preserves existing sorted(covers) order
make_file(os.path.join(d1, "albumart.png"), 500_000_000)
check("cover priority: sorted(covers) existing order preserved",
      W._folder_media(d1) == os.path.join(d1, "albumart.png"),
      W._folder_media(d1))

# Case-insensitive cover stem
d1b = os.path.join(SB, "covers_case")
os.makedirs(d1b)
make_file(os.path.join(d1b, "Cover.JPG"), 1_000_000_000)
make_file(os.path.join(d1b, "recent.png"), 9_000_000_000_000)
check("cover priority: case-insensitive stem Cover.JPG beats newer image",
      W._folder_media(d1b) == os.path.join(d1b, "Cover.JPG"),
      W._folder_media(d1b))


# 2. Local images: newest mtime first, including beyond entry #300 and up to 2,000
d2 = os.path.join(SB, "local_500")
os.makedirs(d2)
base_ns = 1_000_000_000_000
for i in range(500):
    make_file(os.path.join(d2, f"img_{i:04d}.png"), base_ns + i * 1_000_000)

with os.scandir(d2) as it:
    entries_d2 = [e.path for e in it]
beyond_300 = entries_d2[400:403]
os.utime(beyond_300[0], ns=(9_000_000_000_000, 9_000_000_000_000))
os.utime(beyond_300[1], ns=(8_000_000_000_000, 8_000_000_000_000))
os.utime(beyond_300[2], ns=(7_000_000_000_000, 7_000_000_000_000))

check("local >300: _folder_media finds newest-mtime image past index 300",
      W._folder_media(d2) == beyond_300[0],
      (W._folder_media(d2), beyond_300[0]))
check("local >300: _folder_media_list orders newest-mtime images past index 300",
      W._folder_media_list(d2, 3) == beyond_300,
      (W._folder_media_list(d2, 3), beyond_300))

# Up to 2,000 cap: entry at index 1950 is picked, entry at index 2050 is outside cap
d3 = os.path.join(SB, "local_2100")
os.makedirs(d3)
for i in range(2100):
    make_file(os.path.join(d3, f"p_{i:04d}.png"), base_ns)

with os.scandir(d3) as it:
    entries_d3 = [e.path for e in it]
inside_2000 = entries_d3[1950]
outside_2000 = entries_d3[2050]
os.utime(inside_2000, ns=(8_500_000_000_000, 8_500_000_000_000))
os.utime(outside_2000, ns=(9_500_000_000_000, 9_500_000_000_000))

check("local cap 2000: picks newest mtime inside 2000 and stops at 2000",
      W._folder_media(d3) == inside_2000,
      (W._folder_media(d3), inside_2000, outside_2000))

# Deterministic tie-breaker when mtime is identical
d4 = os.path.join(SB, "local_tie")
os.makedirs(d4)
tie_ns = 5_000_000_000_000
for name in ("img10.png", "img2.png", "img1.png"):
    make_file(os.path.join(d4, name), tie_ns)
check("local tie-breaker: natural filename order when st_mtime_ns matches",
      W._folder_media_list(d4, 3) == [
          os.path.join(d4, "img1.png"),
          os.path.join(d4, "img2.png"),
          os.path.join(d4, "img10.png"),
      ],
      W._folder_media_list(d4, 3))


# 3. Network paths (_is_network_path True): 300 scan cap and no per-entry stat() flood
d5 = os.path.join(SB, "net_450")
os.makedirs(d5)
for i in range(450):
    make_file(os.path.join(d5, f"net_{i:03d}.png"), base_ns + i * 1_000_000)

real_scandir = os.scandir
real_is_net = W._is_network_path


class _SpyEntry:
    def __init__(self, real_entry, stats_log):
        self._e = real_entry
        self.name = real_entry.name
        self.path = real_entry.path
        self._stats_log = stats_log

    def is_dir(self, follow_symlinks=True):
        return self._e.is_dir(follow_symlinks=follow_symlinks)

    def is_file(self, follow_symlinks=True):
        return self._e.is_file(follow_symlinks=follow_symlinks)

    def stat(self, follow_symlinks=True):
        self._stats_log.append(self.path)
        return self._e.stat(follow_symlinks=follow_symlinks)


class _SpyScandir:
    def __init__(self, ordered_entries, yielded_log, stats_log):
        self._entries = ordered_entries
        self._yielded_log = yielded_log
        self._stats_log = stats_log

    def __enter__(self):
        return self._iter()

    def __exit__(self, *args):
        return False

    def _iter(self):
        for e in self._entries:
            self._yielded_log.append(e.path)
            yield _SpyEntry(e, self._stats_log)


with real_scandir(d5) as it:
    raw_entries = sorted(list(it), key=lambda e: e.name, reverse=True)
# raw_entries[0..299] are net_449..net_150 (older mtimes? no, newer mtimes in reverse order),
# while raw_entries[300..449] are net_149..net_000 (alphabetically earliest!).
# If scan cap 300 is honored, net_000..net_149 are NEVER seen, so natural order picks net_150..net_152.
yielded_single, stats_single = [], []
yielded_list, stats_list = [], []
try:
    W._is_network_path = lambda p: True

    os.scandir = lambda p: _SpyScandir(raw_entries, yielded_single, stats_single)
    net_one = W._folder_media(d5)

    os.scandir = lambda p: _SpyScandir(raw_entries, yielded_list, stats_list)
    net_many = W._folder_media_list(d5, 3)
finally:
    os.scandir = real_scandir
    W._is_network_path = real_is_net

check("network cap 300: _folder_media scans at most 300 entries",
      len(yielded_single) == 300, len(yielded_single))
check("network no stat flood: _folder_media makes 0 stat() calls for images",
      len(stats_single) == 0, stats_single)
check("network order: _folder_media uses natural order within first 300 entries",
      net_one == os.path.join(d5, "net_150.png"), net_one)

check("network cap 300: _folder_media_list scans at most 300 entries",
      len(yielded_list) == 300, len(yielded_list))
check("network no stat flood: _folder_media_list makes 0 stat() calls for images",
      len(stats_list) == 0, stats_list)
check("network order: _folder_media_list uses natural order within first 300 entries",
      net_many == [
          os.path.join(d5, "net_150.png"),
          os.path.join(d5, "net_151.png"),
          os.path.join(d5, "net_152.png"),
      ],
      net_many)

print("folder_media_test: %d checks, %d failed%s"
      % (count, len(failed), (": " + "; ".join(failed)) if failed else ""),
      flush=True)
shutil.rmtree(SB, ignore_errors=True)
testing.qt_exit(0 if ok else 1)
