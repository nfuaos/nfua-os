"""The tool tree: mtools, xorriso, dosfstools, GRUB's image maker, squashfs tools and lintian from the
same archive snapshot as the image, unpacked as plain user files and run with their own loader."""
import json
import os
import tarfile

from . import mmdeb, paths, runner

PACKAGES = ["mtools", "xorriso", "dosfstools", "grub-common", "grub-pc-bin", "squashfs-tools", "lintian"]


def _stamp(v):
    return {"snapshot": v["snapshot"], "suite": v["suite"], "packages": PACKAGES}


def ensure(v, force=False):
    tree = runner.tree_dir()
    stamp_file = paths.sub("tools", "tree.json")
    want = _stamp(v)
    if not force and os.path.isdir(tree):
        try:
            with open(stamp_file) as f:
                if json.load(f) == want:
                    return tree
        except (OSError, ValueError):
            pass
    runner.say("tool tree: building (%s)" % v["snapshot"])
    tar = paths.sub("tools", "tooltree.tar")
    mmdeb.run(v, PACKAGES, tar, "tools", runner.log_path("tooltree"))
    runner.remove_tree(tree)
    os.makedirs(tree)
    with tarfile.open(tar) as t:
        members = [m for m in t.getmembers() if not (m.isdev() or m.isfifo())]
        t.extractall(tree, members=members, filter=_plain)
    with open(stamp_file, "w") as f:
        json.dump(want, f)
    runner.say("tool tree: ready")
    return tree


def _plain(member, dest):
    """Extract as the user's own files: no owners, no set-id bits, nothing outside DEST."""
    m = tarfile.data_filter(member, dest) if not member.issym() else member
    m = m.replace(uid=None, gid=None, uname=None, gname=None, deep=False)
    if m.mode is not None:
        m = m.replace(mode=m.mode & 0o755 | (0o200 if not m.issym() else 0), deep=False)
    return m
