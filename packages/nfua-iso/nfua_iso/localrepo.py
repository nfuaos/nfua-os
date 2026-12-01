"""The build's local apt repository (plan 2.3 step 7, decision Q9): build/repo holds every package the
pipeline built, with a `Packages` index and a `Release` file written here (standard library only).
mmdebstrap reads it as `deb [trusted=yes] copy://<build>/repo ./` (a flat repository): no key
material anywhere in build/, and the line never reaches the image's own sources (hook 80 writes those,
hook 95 and mmdebstrap's cleanup drop the lists)."""
import email.utils
import hashlib
import os
import shutil
import subprocess

from . import debs, paths, runner

# fields of a binary package's control file that the index carries (in this order, the rest after)
FIRST = ("Package", "Version", "Architecture", "Maintainer", "Installed-Size", "Pre-Depends", "Depends",
         "Recommends", "Suggests", "Enhances", "Conflicts", "Breaks", "Replaces", "Provides", "Section",
         "Priority", "Multi-Arch")


def repo_dir():
    return paths.sub("repo")


def source_line():
    """The sources line mmdebstrap gets for the local repo."""
    return "deb [trusted=yes] copy://%s ./" % repo_dir()


def _fields(deb):
    r = subprocess.run(["dpkg-deb", "-f", deb], capture_output=True, text=True)
    if r.returncode != 0:
        raise runner.BuildError("%s: %s" % (deb, r.stderr.strip()))
    return debs.control(r.stdout)


def stanza(deb, name):
    """The Packages stanza of DEB, stored in the repo as NAME."""
    f = _fields(deb)
    with open(deb, "rb") as fh:
        data = fh.read()
    keys = [k for k in FIRST if k in f] + sorted(k for k in f if k not in FIRST and k != "Description")
    out = ["%s: %s" % (k, f[k]) for k in keys]
    out += ["Filename: ./%s" % name, "Size: %d" % len(data), "MD5sum: %s" % hashlib.md5(data).hexdigest(),
            "SHA256: %s" % hashlib.sha256(data).hexdigest()]
    out.append("Description: %s" % f.get("Description", ""))
    return "\n".join(out) + "\n", f


def write(debs_in, when=None):
    """build/repo (emptied first) = DEBS_IN + Packages + Release. Returns {package: version}."""
    out = repo_dir()
    runner.remove_tree(out)
    os.makedirs(out)
    stanzas, have = [], {}
    for deb in sorted(debs_in, key=os.path.basename):
        name = os.path.basename(deb)
        shutil.copyfile(deb, os.path.join(out, name))
        text, f = stanza(os.path.join(out, name), name)
        if f["Package"] in have:
            raise runner.BuildError("local repo: %s is built twice" % f["Package"])
        have[f["Package"]] = f["Version"]
        stanzas.append((f["Package"], text))
    index = "\n".join(t for _n, t in sorted(stanzas)).encode()
    with open(os.path.join(out, "Packages"), "wb") as fh:
        fh.write(index)
    when = when if when is not None else debs.epoch()
    rel = ["Origin: NFUA OS build", "Label: NFUA OS build", "Suite: local", "Codename: local",
           "Date: %s" % (email.utils.formatdate(when, usegmt=True).removesuffix("GMT") + "UTC"),
           "Architectures: amd64 all", "Description: packages of this build only (never shipped)",
           "MD5Sum:", " %s %d Packages" % (hashlib.md5(index).hexdigest(), len(index)),
           "SHA256:", " %s %d Packages" % (hashlib.sha256(index).hexdigest(), len(index))]
    with open(os.path.join(out, "Release"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(rel) + "\n")
    return have


def read_index(path=None):
    """[{field: value}] of a Packages file (the repo's by default)."""
    path = path or os.path.join(repo_dir(), "Packages")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    return [debs.control(block) for block in text.split("\n\n") if block.strip()]
