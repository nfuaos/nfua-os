"""Installed packages of a system tree (dpkg's status file) and what a restore would change.
Standard library only (the root helper writes packages.tsv with it)."""

import os
import re

KERNEL_RE = re.compile(r"\Avmlinuz-(.+)\Z")


def parse_status(text):
    """{"name:arch": version} of every installed package in a dpkg status file."""
    out = {}
    for block in text.split("\n\n"):
        f = {}
        key = None
        for line in block.splitlines():
            if line[:1] in (" ", "\t"):
                continue
            if ":" in line:
                key, _, val = line.partition(":")
                f[key.strip().lower()] = val.strip()
        st = f.get("status", "").split()
        if f.get("package") and len(st) == 3 and st[2] == "installed":
            out["%s:%s" % (f["package"], f.get("architecture", "all"))] = f.get("version", "")
    return out


def read_status(tree):
    try:
        with open(os.path.join(tree, "var/lib/dpkg/status"), encoding="utf-8", errors="replace") as f:
            return parse_status(f.read())
    except OSError:
        return None


def to_tsv(pkgs):
    return "".join("%s\t%s\n" % (k, pkgs[k]) for k in sorted(pkgs))


def from_tsv(text):
    out = {}
    for line in text.splitlines():
        k, _, v = line.partition("\t")
        if k:
            out[k] = v
    return out


def kernels(tree):
    """Kernel versions with a vmlinuz in the tree's /boot, newest name last."""
    try:
        names = os.listdir(os.path.join(tree, "boot"))
    except OSError:
        return []
    return sorted(m.group(1) for m in (KERNEL_RE.fullmatch(n) for n in names) if m)


def short(key):
    name, _, arch = key.partition(":")
    return name if arch in ("amd64", "all", "") else key


def diff(now, then):
    """What restoring `then` over `now` does to the packages:
    removed = installed now, not in the point; added = in the point, not installed now (put back);
    changed = both, other version (now -> then)."""
    removed = sorted(k for k in now if k not in then)
    added = sorted(k for k in then if k not in now)
    changed = sorted(k for k in now if k in then and now[k] != then[k])
    return {"removed": [{"name": short(k), "version": now[k]} for k in removed],
            "added": [{"name": short(k), "version": then[k]} for k in added],
            "changed": [{"name": short(k), "now": now[k], "then": then[k]} for k in changed]}
