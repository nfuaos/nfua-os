"""The guard against hostile roots and paths, inside the test's own fenced folder only."""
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
from nfua_cleanup import guard                     # noqa: E402
from nfua_cleanup.guard import Fence, Refused      # noqa: E402

t = Checks("guard")
W = tempfile.mkdtemp(prefix="nfua-cleanup-guard-")
fx = fixture.build(W)
H, R = fx.home, fx.root
TH = os.path.join(H, ".cache/thumbnails")


def refused(fn, what):
    try:
        fn()
    except Refused:
        return t.ok(True, what)
    except Exception as e:
        return t.ok(False, what, "raised %r" % e)
    return t.ok(False, what, "was allowed")


def s_roots():
    for bad, what in (("/", "the real /"), (H, "the home itself"), (os.path.join(H, "Desktop"), "~/Desktop"),
                      (os.path.join(H, "Claude"), "a project folder in the home"),
                      (os.path.join(H, "superMPV"), "another visible home folder"),
                      (os.path.dirname(H), "the folder above the home"), ("relative/path", "a relative path"),
                      (TH + "/../..", "a path with .."), (TH + "/", "a trailing slash"), ("//" + TH.lstrip("/"), "//"),
                      (os.path.join(H, ".cache/yarn"), "a root that holds a git repository"),
                      (os.path.join(H, ".cache/nothere"), "a root that does not exist"),
                      (os.path.join(H, ".config/app/settings.json"), "a file as root"),
                      (R, "the stand-in / itself"), (R + "/etc", "a system folder (stand-in /etc)"),
                      (R + "/var", "stand-in /var itself")):
        refused(lambda b=bad: Fence([b], home=H, system_root=R), "root refused: " + what)
    refused(lambda: Fence(["/etc"], home=None), "root refused: the real /etc (system fence)")
    refused(lambda: Fence(["/usr"], home=None), "root refused: the real /usr")
    # a root through a link
    os.makedirs(os.path.join(H, ".cache/linked-src"), exist_ok=True)
    os.symlink(os.path.join(H, "Desktop"), os.path.join(H, ".cache/linked"))
    refused(lambda: Fence([os.path.join(H, ".cache/linked")], home=H, system_root=R), "root refused: a link to ~/Desktop")
    os.symlink(os.path.join(H, "Documents"), os.path.join(H, ".local/share/docs-link"))
    os.makedirs(os.path.join(H, "Documents/inner"), exist_ok=True)
    refused(lambda: Fence([os.path.join(H, ".local/share/docs-link/inner")], home=H, system_root=R),
            "root refused: a path through a link")
    refused(lambda: Fence([TH], home=H, protect=[os.path.join(H, ".cache")], system_root=R),
            "root refused: inside a protected folder")
    refused(lambda: Fence([os.path.join(H, ".cache")], home=H, protect=[TH], system_root=R),
            "root refused: holds a protected folder")
    f = Fence([TH], home=H, system_root=R)
    t.eq(f.roots, [TH], "a good root is taken")


def s_paths():
    f = Fence([TH], home=H, system_root=R)
    for bad, what in ((TH, "the root itself"), (os.path.join(H, "Desktop/notes.txt"), "~/Desktop/notes.txt"),
                      (TH + "/../../Desktop/notes.txt", "escape with .."), (TH + "/large/../../x", "inner .."),
                      ("large/a.png", "relative"), (TH + "//large/a.png", "double slash"),
                      (TH + "x/a.png", "a sibling folder with the root's name as prefix"),
                      (TH + "/large/a.png\0", "a NUL byte"), ("/etc/passwd", "/etc/passwd"),
                      (R + "/etc/fstab", "stand-in /etc/fstab")):
        refused(lambda b=bad: f.remove_file(b), "path refused: " + what)
    t.eq(fx.decoys_intact(), [], "every decoy is still there")


def s_links():
    f = Fence([TH], home=H, system_root=R)
    refused(lambda: f.remove_file(os.path.join(TH, "note-link")), "a link to ~/Desktop/notes.txt is refused")
    t.ok(os.path.islink(os.path.join(TH, "note-link")), "that link is left")
    refused(lambda: f.remove_file(os.path.join(TH, "to-desktop")), "a link to the ~/Desktop folder is refused")
    refused(lambda: f.remove_file(os.path.join(TH, "to-desktop/notes.txt")), "a path THROUGH that link is refused")
    t.ok(f.remove_file(os.path.join(TH, "inner-link")) >= 0 and not os.path.lexists(os.path.join(TH, "inner-link")),
         "a link that stays inside the root is removed (the link only)")
    t.ok(os.path.isfile(os.path.join(TH, "large/a.png")), "its target is kept")
    # a folder on the way swapped for a link after the fence was made
    sub = os.path.join(TH, "swap")
    fixture.put(os.path.join(sub, "victim.txt"), 10)
    os.rename(sub, sub + "-moved")
    os.symlink(os.path.join(H, "Desktop"), sub)
    refused(lambda: f.remove_file(os.path.join(sub, "notes.txt")), "a folder swapped for a link mid-way stops the walk")
    freed, n, problems = f.remove_tree(os.path.join(TH, "to-desktop"))
    t.ok(n == 0 and problems, "remove_tree on a link out: nothing removed, a problem reported", problems)
    t.eq(fx.decoys_intact(), [], "every decoy is still there after the link attacks")


def s_dirs_and_dev():
    f = Fence([TH], home=H, system_root=R)
    refused(lambda: f.remove_empty_dir(TH), "the root folder itself is never removed")
    t.eq(f.remove_empty_dir(os.path.join(TH, "large")), False, "a folder with files is not removed")
    os.makedirs(os.path.join(TH, "empty"), exist_ok=True)
    t.eq(f.remove_empty_dir(os.path.join(TH, "empty")), True, "an empty folder is removed")
    f.dev[TH] = f.dev[TH] + 12345
    refused(lambda: f.remove_file(os.path.join(TH, "large/a.png")), "another file system (device differs): refused")
    t.ok(os.path.isfile(os.path.join(TH, "large/a.png")), "and the file stays")


def s_ctx():
    from nfua_cleanup import user
    fx.decoy(os.path.join(H, "Desktop/thumbnails/keep.png"))
    ctx = fx.ctx(env={"XDG_CACHE_HOME": os.path.join(H, "Desktop"), "XDG_DATA_HOME": "/"})
    s = user.Thumbnails().scan(ctx)
    t.ok(not s.available and "visible folder" in s.reason, "XDG_CACHE_HOME=~/Desktop: thumbnails greyed", s.reason)
    r = user.Thumbnails().clean(ctx)
    t.eq((r.files, r.freed), (0, 0), "and its clean removes nothing")
    t.eq(ctx.data_home(), os.path.join(H, ".local/share"), "XDG_DATA_HOME=/ is not trusted")
    t.eq(fx.decoys_intact(), [], "every decoy is still there")


for fn in (s_roots, s_paths, s_links, s_dirs_and_dev, s_ctx):
    t.section(fn, fn.__name__ + " ran to the end")
t.ok(guard.inside("/a/b", "/a") and not guard.inside("/ab", "/a"), "inside() compares whole folder names")
sys.exit(t.finish())
