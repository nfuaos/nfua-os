"""Every category on the fake world: scan sizes, clean removes exactly what it should, decoys stay,
system categories with the stand-in commands (as they run inside the helper)."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from nfua_common.testing import require_harness   # noqa: E402
require_harness()
from nfua_common.testing.check import Checks       # noqa: E402

import fixture                                     # noqa: E402
from nfua_cleanup import scan, system, user        # noqa: E402

t = Checks("categories")
W = tempfile.mkdtemp(prefix="nfua-cleanup-cat-")
fx = fixture.build(W)
H, R = fx.home, fx.root
ctx = fx.ctx()


def ex(p):
    return os.path.lexists(os.path.join(H, p) if not p.startswith("/") else R + p)


def s_scan_all():
    rep = scan.run(ctx, system_too=True)
    got = {e["id"]: e for e in rep["categories"]}
    t.eq(rep["drive"]["name"], "Test System (/)", "the drive by its label")
    t.eq([d["mount"] for d in rep["drives"]], ["/"], "NTFS / SMB / snap mounts are never offered", rep["drives"])
    for cid in ("trash", "thumbnails", "temp", "browser-chrome", "browser-chromium", "browser-firefox", "crash-user",
                "shell-logs", "devcaches", "fontcache", "shadercache", "apt", "journal", "crash-system", "coredumps",
                "snaps", "kernels"):
        t.ok(cid in got, "scanned: " + cid)
    t.ok("browser-brave" not in got and "flatpak" not in got, "absent browsers / tools are left out")
    t.eq(got["trash"]["files"], 4, "trash: 2 entries + 2 info files")
    t.eq([o["path"] for o in got["trash"]["originals"]], ["/home/jdoe/folder", "/home/jdoe/Pictures/old photo.jpg"],
         "trash: the original places are shown")
    t.eq(got["thumbnails"]["files"], 3, "thumbnails: 2 files + the inside link (links out are not counted)")
    t.eq(got["temp"]["files"], 3, "temp: only old files of the user, not the new one, not .X11-unix")
    t.ok(not got["browser-chromium"]["available"] and "open" in got["browser-chromium"]["reason"],
         "a running browser (live lock) is greyed with the reason", got["browser-chromium"]["reason"])
    t.ok(got["browser-chrome"]["available"], "a stale lock (dead pid) does not grey it")
    # browsers by their own menu entry's name (no product names in the code), else by the cache folder
    t.eq(got["browser-chrome"]["name"], "Example Browser cache", "a browser named by its menu entry (user folder)")
    t.eq(got["browser-firefox"]["name"], "Other Browser cache", "... or the system-wide one ([Desktop Entry] Name)")
    t.ok("Example Browser keeps" in got["browser-chrome"]["description"], "the description names it the same way",
         got["browser-chrome"]["description"])
    t.eq(got["browser-chromium"]["name"], "Web browser cache (~/.cache/chromium)", "no menu entry: by its folder")
    t.ok(got["browser-chromium"]["reason"].startswith("The web browser is open"), "... and the reason too",
         got["browser-chromium"]["reason"])
    from nfua_cleanup import user as _user
    for c in _user.BROWSERS:
        c.named(None)
        t.ok(c.name.startswith("Web browser cache (~/.cache/") and c.title == "The web browser",
             "%s: no fixed product name in the code" % c.id, c.name)
    t.eq(got["crash-user"]["files"], 1, "crash-user: only the old report")
    t.eq(got["shell-logs"]["files"], 1, "shell logs: only the old rotated log")
    t.ok(got["devcaches"]["files"] == 2 and "git repository" in got["devcaches"]["reason"],
         "dev caches: pip + npm; the yarn cache with a git repository is refused", got["devcaches"])
    t.eq(got["apt"]["files"], 2, "apt: the two .deb files")
    t.eq(got["journal"].get("used"), int(195.3 * 1024), "journal: usage from journalctl --disk-usage (195.3K)")
    t.eq(got["snaps"]["items"], ["core22=100"], "snaps: the disabled revision only")
    ks = {k["version"]: k for k in got["kernels"]["options"]["kernels"]}
    t.eq(sorted(ks), ["6.8.0-40", "6.8.0-45", "6.8.0-50"], "kernels: installed versions (config-files only left out)")
    t.ok(ks["6.8.0-50"]["blocked"] and ks["6.8.0-50"]["running"], "the running kernel is blocked")
    # H-36: the newest other kernel is the way back (nfua-install's rule): blocked like the running one
    t.ok(ks["6.8.0-45"]["blocked"] and ks["6.8.0-45"]["fallback"] and not ks["6.8.0-45"]["running"]
         and "way back" in ks["6.8.0-45"]["why"], "the newest fallback kernel is blocked", ks["6.8.0-45"])
    t.ok(not ks["6.8.0-40"]["blocked"] and not ks["6.8.0-40"]["newest"] and not ks["6.8.0-40"]["fallback"],
         "an older kernel is offered")
    t.eq(sorted(r["version"] for r in got["kernels"]["options"]["kernels"] if not r["blocked"]), ["6.8.0-40"],
         "only the kernel older than the fallback is offered")
    F = system.Kernels.fallbacks
    t.eq(F(["6.8.0-40", "6.8.0-45", "6.8.0-50"], "6.8.0-50"), {"6.8.0-45"}, "running = newest: the second newest stays")
    t.eq(F(["6.8.0-40", "6.8.0-45", "6.8.0-50"], "6.8.0-45"), {"6.8.0-50"},
         "booted an older one after an update: the newest stays as the way back")
    t.eq(F(["6.8.0-40", "6.8.0-45", "6.8.0-50"], "6.9.1-1"), {"6.8.0-45", "6.8.0-50"},
         "not booted from a packaged kernel: the newest two stay")
    t.eq(F(["6.8.0-50"], "6.8.0-50"), set(), "only the running kernel: no fallback to keep")
    t.eq(F(["6.8.0-9", "6.8.0-10", "6.8.0-11"], "6.8.0-11"), {"6.8.0-10"}, "versions compare as numbers (10 > 9)")
    t.eq(ks["6.8.0-40"]["packages"], ["linux-headers-6.8.0-40", "linux-headers-6.8.0-40-generic",
                                      "linux-image-6.8.0-40-generic", "linux-modules-6.8.0-40-generic"],
         "a kernel's packages are grouped by version")
    t.eq(rep["total_default"], sum(e["size"] for e in rep["categories"] if e["default"] and e["available"]),
         "total of the ticked categories")
    t.eq(fx.calls() and {c["cmd"] for c in fx.calls()} - {"journalctl", "snap", "dpkg-query", "flatpak"}, set(),
         "a scan only runs read commands")
    t.ok(all(c["args"][:1] in (["--disk-usage"], ["list"], ["-W"]) for c in fx.calls()), "and only read arguments",
         fx.calls())


def s_clean_user():
    r = user.Thumbnails().clean(ctx)
    t.ok(r.files == 3 and not ex(".cache/thumbnails/large/a.png") and ex(".cache/thumbnails/note-link"),
         "thumbnails cleaned; links leading out stay", r.json())
    t.ok(os.path.isdir(os.path.join(H, ".cache/thumbnails")), "the root folder stays")
    r = user.TempFiles().clean(ctx)
    t.ok(not ex("/tmp/old-mine.txt") and ex("/tmp/new-mine.txt") and not ex("/tmp/olddir") and ex("/tmp/.X11-unix/X0"),
         "temp: old files and the old folder gone; new file and X sockets folder stay", r.json())
    t.eq(r.files, 3, "temp: 3 files")
    r = user.Trash().clean(ctx)
    tr = os.path.join(H, ".local/share/Trash")
    t.ok(os.listdir(os.path.join(tr, "files")) == [] and os.listdir(os.path.join(tr, "info")) == [],
         "Recycle Bin emptied, its files / info folders kept", r.json())
    other = fx.ctx(uid=os.getuid() + 1)
    fixture.put(R + "/tmp/foreign.txt", 100, age=fixture.OLD)
    t.eq(user.TempFiles().scan(other).files, 0, "another uid's view: none of these files are its own")
    bc = [c for c in user.BROWSERS if c.id == "browser-chromium"][0]
    r = bc.clean(ctx)
    t.ok(r.skipped and ex(".cache/chromium/Default/Cache/f_000001"), "a running browser's cache is not touched", r.json())
    bc2 = [c for c in user.BROWSERS if c.id == "browser-chrome"][0]
    r = bc2.clean(ctx)
    t.ok(r.files == 1 and not ex(".cache/google-chrome/Default/Cache/Cache_Data/data_1"), "a closed browser's cache is",
         r.json())
    r = user.ShellLogs().clean(ctx)
    t.ok(not ex(".local/state/nfua/taskbar/taskbar.log.1") and ex(".local/state/nfua/taskbar/taskbar.log"),
         "shell logs: old one gone, today's kept", r.json())
    r = user.UserCrashReports().clean(ctx)
    t.ok(not ex("/var/crash/_usr_bin_app.%d.crash" % os.getuid()) and ex("/var/crash/_usr_bin_new.%d.crash" % os.getuid())
         and ex("/var/crash/_usr_sbin_svc.0.crash"), "user crash: only the user's old report", r.json())
    r = user.DevCaches().clean(ctx)
    t.ok(not ex(".cache/pip/http/1/a.whl") and ex(".cache/yarn/v6/pkg.tgz") and ex(".cache/yarn/.git/HEAD"),
         "dev caches: pip gone; the git-holding yarn folder untouched", r.json())
    t.eq(fx.decoys_intact(), [], "every decoy is still there after the user clean")


def s_clean_system():
    sctx = fx.ctx(uid=0)
    r = system.AptCache().clean(sctx)
    t.ok(r.freed > 0 and not ex("/var/cache/apt/archives/pkg_1.0_amd64.deb") and ex("/var/cache/apt/archives/lock"),
         "apt: apt-get clean ran, lock kept", r.json())
    t.ok(any(c["cmd"] == "apt-get" and c["args"] == ["clean"] for c in fx.calls()), "through apt-get clean")
    for bad in ({"vacuum_size": "1K"}, {"vacuum_time": "1sec"}, {"vacuum_size": "100M", "vacuum_time": "2weeks"},
                {"rm": "-rf /"}, {"vacuum_size": "100M; rm -rf /"}):
        try:
            system.Journal().clean(sctx, bad)
            t.ok(False, "journal refuses %r" % (bad,))
        except ValueError:
            t.ok(True, "journal refuses %r" % (bad,))
    js = os.path.join(R, "var/log/journal/abc")
    t.eq(len(os.listdir(js)), 4, "nothing vacuumed by the refused choices")
    r = system.Journal().clean(sctx, {"vacuum_time": "1month"})
    t.eq(len(os.listdir(js)), 3, "vacuum by age: the 40-day-old file went", r.json())
    r = system.Journal().clean(sctx, {"vacuum_size": "50M"})
    t.ok(r.detail == "journalctl --vacuum-size=50M", "vacuum by size", r.json())
    r = system.SystemCrashReports().clean(sctx)
    t.ok(not ex("/var/crash/_usr_sbin_svc.0.crash") and os.path.isdir(R + "/var/crash"), "system crash reports", r.json())
    r = system.Coredumps().clean(sctx)
    t.ok(r.files == 1 and os.path.isdir(R + "/var/lib/systemd/coredump"), "coredumps", r.json())
    r = system.Snaps().clean(sctx, {"revisions": ["core22=120", "core22=100", "evil=1; rm"]})
    t.ok(not ex("/var/lib/snapd/snaps/core22_100.snap") and ex("/var/lib/snapd/snaps/core22_120.snap"),
         "snaps: only the disabled revision removed; the one in use is not even tried", r.json())
    t.ok(not any(c["cmd"] == "snap" and "--revision=120" in c["args"] for c in fx.calls()), "snap remove never ran for 120")
    k = system.Kernels()
    t.eq(system.VERSION_RE.fullmatch("6.8.0-40\n"), None, "X-3: VERSION_RE rejects trailing newline")
    t.eq(system.KPKG.fullmatch("linux-image-6.8.0-40-generic\n"), None, "X-3: KPKG rejects trailing newline")
    t.eq(system.NAME_RE.fullmatch("core22\n"), None, "X-3: NAME_RE rejects trailing newline")
    t.eq(user.TempFiles.SKIP.fullmatch(".X11-unix\n"), None, "X-3: TempFiles.SKIP rejects trailing newline")
    t.eq(user.ShellLogs.LOG.search("foo.log\n"), None, "X-3: ShellLogs.LOG rejects trailing newline")
    apt_before = sum(c["cmd"] == "apt-get" for c in fx.calls())
    r = k.clean(sctx, {"versions": ["6.8.0-50", "6.8.0-45", "../../x", "6.8.0-99", "6.8.0-40\n"]})
    t.ok(r.files == 0 and len(r.skipped) == 5 and any(s.startswith("6.8.0-45: ") and "way back" in s for s in r.skipped),
         "kernels: the running one, the fallback, a bad and an unknown version refused", r.json())
    t.eq(sum(c["cmd"] == "apt-get" for c in fx.calls()), apt_before, "apt-get never ran for refused kernels")
    rctx = fx.ctx(uid=0)
    rctx.env["NFUA_CLEANUP_UNAME"] = "6.8.0-45-generic"
    r = k.clean(rctx, {"versions": ["6.8.0-50", "6.8.0-45"]})
    t.ok(r.files == 0 and len(r.skipped) == 2 and any(s.startswith("6.8.0-50: ") and "way back" in s for s in r.skipped),
         "booted 6.8.0-45: the newer 6.8.0-50 is the way back and stays", r.json())
    fixture.put(R + "/standin/apt-extra", data=b"linux-generic ubuntu-desktop")
    r = k.clean(sctx, {"versions": ["6.8.0-40"]})
    t.ok(r.files == 0 and "linux-generic" in " ".join(r.problems), "kernels: apt would remove more: nothing done",
         r.json())
    os.unlink(R + "/standin/apt-extra")
    r = k.clean(sctx, {"versions": ["6.8.0-40"]})
    t.ok(r.files == 4 and "6.8.0-40" not in {x["version"] for x in k.listing(sctx)}, "kernels: 6.8.0-40 purged", r.json())
    t.ok(not any(c["cmd"] == "apt-get" and "autoremove" in c["args"] for c in fx.calls()), "never apt autoremove")
    t.eq(fx.decoys_intact(), [], "every decoy is still there after the system clean")


def s_flatpak():
    fixture.put(R + "/standin/flatpak.tsv", data=(
        "runtime\torg.example.Platform/x86_64/22.08\t300.0M\t-\n"
        "runtime\torg.example.Platform/x86_64/23.08\t310.0M\t-\n"
        "runtime\torg.example.Platform.GL.default/x86_64/23.08\t100.0M\t-\n"
        "app\torg.example.App\t10.0M\torg.example.Platform/x86_64/23.08\n").encode())
    s = system.Flatpak().scan(ctx)
    t.eq(s.items, ["org.example.Platform/x86_64/22.08"], "flatpak: the unused runtime (GL extensions left out)")
    r = system.Flatpak().clean(fx.ctx(uid=0))
    t.ok(r.freed > 0, "flatpak uninstall --unused", r.json())


for fn in (s_scan_all, s_clean_user, s_clean_system, s_flatpak):
    t.section(fn, fn.__name__ + " ran to the end")
sys.exit(t.finish())
