"""Licence records of an app's repo: `nfua-shell --copyright APP` (DEP-5 debian/copyright) and the
licence part of `--brand-check --release`. Works on a git work tree (its tracked files) and on an
exported tree with no .git (`git archive` of a pinned commit, the ISO pipeline's build/src/<repo>: every
file of it), see repo_files().

The user's decision (2026-11-19, notes/briefs/nfua-licensing-draft.md):
  * all NFUA art (icons from the user's sets, the 3x3 logo, boot / About artwork) = CC0-1.0
  * all NFUA code = Unlicense
  * the same Copyright line on both (COPYRIGHT below: the only place the holder's name is written)
  * third-party files keep their own licence and notice: found, never relabelled.

How every tracked file is classed (first rule that fits):
  1. third-party: under a folder (not the repo root) that carries its own LICENSE* / LICENCE* / COPYING*
     or a SOURCE.txt with a "Licence:" line; the licence is read from that text (MIT, GPL, LGPL,
     Apache, OFL, BSD, Unlicense, CC0, ...); no readable licence = unknown;
  2. unknown: a font file (ttf / otf / woff / pcf ...) outside such a folder, anything under a
     vendor/, vendored/, third_party/ or 3rdparty/ folder without one, a prebuilt binary (ELF or
     PE/DOS MZ magic) outside such a folder, or a picture (png, svg, jpg, ico, xpm, gif, webp, bmp)
     that is not NFUA art (fixtures copied from screenshots look like this);
  3. NFUA art: a picture under assets/, or named by the slot manifest's "current", or under a
     folder named icons/, logo/, artwork/, branding/;
  4. NFUA code: everything else.
The release gate fails on any unknown file and on a repo without a LICENSE file at its root.
"""
import fnmatch
import os
import re
import subprocess

COPYRIGHT = "2026 NoobFromUA"
ART, CODE = "CC0-1.0", "Unlicense"
DEP5 = "https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"

PICTURES = (".png", ".svg", ".svgz", ".jpg", ".jpeg", ".ico", ".xpm", ".gif", ".webp", ".bmp", ".icns")
FONTS = (".ttf", ".otf", ".woff", ".woff2", ".pcf", ".pcf.gz", ".bdf", ".ttc", ".pfb")
LICENCE_NAMES = re.compile(r"^(LICEN[CS]E|COPYING|COPYRIGHT|OFL)([._-].*)?$", re.I)   # OFL.txt: nfua-fonts layout
VENDOR_DIRS = {"vendor", "vendored", "third_party", "third-party", "3rdparty", "_vendor", "external"}
ART_DIRS = {"assets", "icons", "logo", "artwork", "branding", "avatars"}

# (SPDX id, pattern) in the order they are tried on a licence text
KNOWN = (
    ("Unlicense", r"This is free and unencumbered software released into the public domain"),
    ("CC0-1.0", r"\bCC0\b|Creative Commons (Legal Code\s+)?CC0|CC0 1\.0 Universal"),
    ("OFL-1.1", r"SIL OPEN FONT LICENSE"),
    ("Apache-2.0", r"Apache License,?\s+Version 2\.0"),
    ("LGPL-3.0", r"GNU LESSER GENERAL PUBLIC LICENSE\s+Version 3"),
    ("LGPL-2.1", r"GNU LESSER GENERAL PUBLIC LICENSE\s+Version 2\.1"),
    ("GPL-3.0", r"GNU GENERAL PUBLIC LICENSE\s+Version 3"),
    ("GPL-2.0", r"GNU GENERAL PUBLIC LICENSE\s+Version 2"),
    ("MPL-2.0", r"Mozilla Public License,?\s+(Version|v\.?)\s*2\.0"),
    ("BSD-3-Clause", r"Redistribution and use in source and binary forms(?s:.*)Neither the name"),
    ("BSD-2-Clause", r"Redistribution and use in source and binary forms"),
    ("MIT", r"Permission is hereby granted, free of charge"),
    ("ISC", r"Permission to use, copy, modify, and(/or)? distribute this software for any purpose"),
)
SPDX_LINE = re.compile(r"^\s*(?:Licen[cs]e|SPDX-License-Identifier)\s*:\s*([A-Za-z0-9.+-]+)", re.M | re.I)

UNLICENSE_TEXT = """This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or distribute this software, either in
source code form or as a compiled binary, for any purpose, commercial or non-commercial, and by any
means.

In jurisdictions that recognize copyright laws, the author or authors of this software dedicate any
and all copyright interest in the software to the public domain. We make this dedication for the
benefit of the public at large and to the detriment of our heirs and successors. We intend this
dedication to be an overt act of relinquishment in perpetuity of all present and future rights to
this software under copyright law.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT
NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

For more information, please refer to <https://unlicense.org/>"""

CC0_TEXT = """To the extent possible under law, the person who associated CC0 with this work has waived all
copyright and related or neighboring rights to this work, worldwide.

On Debian systems, the complete text of the CC0 1.0 Universal license can be found in
`/usr/share/common-licenses/CC0-1.0'. Online: <https://creativecommons.org/publicdomain/zero/1.0/legalcode>"""

GPL2_LATER_TEXT = """This program is free software; you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation; either version 2 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

On Debian systems, the complete text of the GNU General Public License
Version 2 can be found in `/usr/share/common-licenses/GPL-2'."""


def tracked(repo):
    """The repo's tracked files (relative paths), read only."""
    out = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True,
                         env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    if out.returncode != 0:
        raise SystemExit("--copyright: %s is not a git repo" % repo)
    return sorted(p for p in out.stdout.decode(errors="replace").split("\0") if p)


def worktree_top(path):
    """True when PATH is the top folder of a git work tree. False for an exported tree (`git archive`
    of a pinned commit, the ISO pipeline's build/src/<repo>: no .git), also when such a tree lies
    INSIDE another repo's folder: git would answer for that other repo there (its tracked files under
    PATH, maybe none), never for the export."""
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           timeout=30, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and os.path.realpath(r.stdout.strip()) == os.path.realpath(path)


SKIP_WALK_DIRS = {".git", "__pycache__"}


def repo_files(repo):
    """The files of a repo (relative paths, sorted): the tracked files of a git work tree, or every
    file and link of an exported tree (a walk; .git and __pycache__ folders left out, *.pyc too:
    git archive never carries them)."""
    if worktree_top(repo):
        return tracked(repo)
    out = []
    for d, dirs, names in os.walk(repo):
        keep = []
        for x in sorted(dirs):
            if x in SKIP_WALK_DIRS:
                continue
            if os.path.islink(os.path.join(d, x)):          # a link to a folder: one entry, not followed
                out.append(os.path.relpath(os.path.join(d, x), repo))
            else:
                keep.append(x)
        dirs[:] = keep
        for n in names:
            if not n.endswith((".pyc", ".pyo")):
                out.append(os.path.relpath(os.path.join(d, n), repo))
    return sorted(out)


def root_licence_file(repo, files=None):
    """{"present", "file", "spdx", "unlicense"} of the repo's root LICENSE (LICENCE, COPYING ...):
    gate A (decision Q2) wants the Unlicense text there in every repo."""
    names = [f for f in (files if files is not None else os.listdir(repo)) if "/" not in f and LICENCE_NAMES.match(f)]
    for n in sorted(names, key=lambda x: (not x.upper().startswith("LICEN"), x)):
        try:
            with open(os.path.join(repo, n), errors="replace") as f:
                spdx = detect(f.read(200000)) or "unknown"
        except OSError:
            continue
        return {"present": True, "file": n, "spdx": spdx, "unlicense": spdx == CODE}
    return {"present": False, "file": None, "spdx": None, "unlicense": False}


# What a repo's package never carries (plan 3.1 step 1, the library's Stage.code() skips and the ISO
# pipeline's gate A seed rule): tests, docs, shots, design and packaging folders at any depth, repo docs
# (*.md), byte code, patch / editor leftovers, the root git files and LICENSE (it goes into the
# copyright file). An app's own extra list comes from apps.toml (`not_shipped`).
NOT_SHIPPED_DIRS = {"tests", "test", "shots", "design", "scratch", "packaging", "packaging-dev", "docs", "doc",
                    ".git", ".github", "__pycache__", "node_modules", ".pytest_cache"}
NOT_SHIPPED_SUFFIXES = (".md", ".pyc", ".pyo", ".orig", ".rej", "~")
NOT_SHIPPED_ROOT = {".gitignore", ".gitattributes", "LICENSE"}


def _listed(rel, patterns):
    for pat in patterns:
        if pat.endswith("/"):
            if rel.startswith(pat):
                return True
        elif fnmatch.fnmatch(rel, pat) or rel == pat:
            return True
    return False


def shipped(files, extra=()):
    """The files of FILES a package would carry (see NOT_SHIPPED_*); EXTRA: the app's own list of
    globs / names / folders ending in "/" (apps.toml `not_shipped`)."""
    out = []
    for rel in files:
        parts = rel.split("/")
        if any(p in NOT_SHIPPED_DIRS or p.endswith("-dev") for p in parts[:-1]):
            continue
        if rel.endswith(NOT_SHIPPED_SUFFIXES) or (len(parts) == 1 and rel in NOT_SHIPPED_ROOT):
            continue
        if _listed(rel, extra):
            continue
        out.append(rel)
    return out


def detect(text):
    """SPDX id of a licence text (or a SOURCE.txt / header naming one), or None."""
    for spdx, pat in KNOWN:
        if re.search(pat, text, re.I if spdx not in ("BSD-3-Clause",) else 0):
            return spdx
    m = SPDX_LINE.search(text)
    if m:
        return {"mit": "MIT", "unlicense": "Unlicense", "cc0": "CC0-1.0", "cc0-1.0": "CC0-1.0"}.get(
            m.group(1).lower(), m.group(1))
    return None


def notice_of(text):
    """The copyright line of a licence text ("Copyright (c) Example Org"), or None."""
    m = re.search(r"^\s*(?:Copyright|\(c\)|©)\s*(?:\(c\)|©)?\s*(.+?)\s*$", text, re.M | re.I)
    if not m:
        return None
    holder = re.sub(r"^(?:\(c\)|©)\s*", "", m.group(1), flags=re.I).strip()
    if not holder or holder.lower().startswith(("and related", "law", "notice", "holders")):
        return None
    return holder


def source_holders(text):
    """The copyright holders of a SOURCE.txt notice: its first "Copyright ..." line without the word and
    without a trailing ": what it covers" remark, or None."""
    holder = notice_of(text)
    if not holder:
        return None
    holder = re.sub(r"^copyright\s+", "", holder, flags=re.I).strip()
    holder = re.split(r":\s", holder, maxsplit=1)[0].strip().rstrip(";,")
    return holder or None


def licence_folders(repo, files):
    """{folder (relative, not ""): {"spdx", "copyright", "files" [licence file paths], "text"}}."""
    out = {}
    for f in files:
        d, n = os.path.split(f)
        if not d or d.split("/")[0] in ("packaging", "packaging-dev"):
            continue
        if LICENCE_NAMES.match(n) or (n == "SOURCE.txt"):
            try:
                with open(os.path.join(repo, f), errors="replace") as fh:
                    text = fh.read(200000)
            except OSError:
                text = ""
            if n == "SOURCE.txt" and not re.search(r"^\s*Licen[cs]e\s*:", text, re.M | re.I):
                continue
            e = out.setdefault(d, {"spdx": None, "copyright": None, "files": [], "text": "", "source": ""})
            e["files"].append(f)
            if n == "SOURCE.txt":
                e["source"] = text
                e["spdx"] = e["spdx"] or detect("\n".join(l for l in text.splitlines() if re.match(r"\s*Licen[cs]e\s*:", l, re.I)))
                # the holders written in the notice ("Copyright 2006-2008 Red Hat, Inc.; ...: the stock pictures
                # of X."): the folder's own provenance note wins over the notice of a licence file next to it
                # (a COPYING with the GPL text names the licence's authors, not the work's)
                e["copyright"] = source_holders(text) or e["copyright"]
                e["from_source"] = bool(source_holders(text))
            else:
                e["spdx"] = detect(text) or e["spdx"]
                if not e.get("from_source"):
                    e["copyright"] = e["copyright"] or notice_of(text)
                e["text"] = e["text"] or text
    for e in out.values():
        e.pop("from_source", None)
    return out


def _manifest_info(repo):
    """(currents, sources, fluent_used) from assets/slots.json."""
    import json
    man = os.path.join(repo, "assets", "slots.json")
    if not os.path.isfile(man):
        return set(), [], False
    try:
        with open(man, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return set(), [], False
    root = os.path.normpath(os.path.join(os.path.dirname(man), data.get("root", ".")))
    cur, sources, fluent = set(), [], False
    for s in data.get("slots", []):
        c = s.get("current")
        fb = s.get("fallback")
        if (c and str(c).startswith("fluent:")) or (fb and str(fb).startswith("fluent:")):
            fluent = True
        if c and not str(c).startswith(("glyph:", "theme:", "fluent:")):
            cur.add(os.path.relpath(os.path.normpath(os.path.join(root, c)), repo))
        if s.get("source"):
            sources.append(s["source"])
    return cur, sources, fluent


def manifest_currents(repo):
    """Picture files (relative to the repo) named by assets/slots.json "current", and the sources."""
    cur, sources, _ = _manifest_info(repo)
    return cur, sources


def _is_prebuilt_binary(path):
    """True when PATH is a regular file whose header has ELF or PE/DOS (MZ) magic."""
    if os.path.islink(path) or not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as fh:
            head = fh.read(4)
    except OSError:
        return False
    return head.startswith((b"\x7fELF", b"MZ"))


def classify(repo, files=None):
    """{"third": {folder: {...entry, "members": [...]}}, "art": [...], "code": [...], "unknown": [(file, why)],
    "root_licence": spdx or None, "sources": [...], "fluent_used": bool}"""
    files = repo_files(repo) if files is None else files
    lic = licence_folders(repo, files)
    cur, sources, fluent = _manifest_info(repo)
    res = {"third": {}, "art": [], "code": [], "unknown": [], "sources": sources,
           "root_licence": None, "fluent_used": fluent}
    root_names = sorted((f for f in files if "/" not in f and LICENCE_NAMES.match(f)),
                        key=lambda x: (not x.upper().startswith("LICEN"), x))
    if root_names:
        try:
            with open(os.path.join(repo, root_names[0]), errors="replace") as fh:
                res["root_licence"] = detect(fh.read(200000)) or "unknown"
        except OSError:
            res["root_licence"] = "unknown"
    for f in files:
        parts = f.split("/")
        owner = next(("/".join(parts[:i]) for i in range(len(parts) - 1, 0, -1) if "/".join(parts[:i]) in lic), None)
        low = f.lower()
        if owner is not None:
            e = res["third"].setdefault(owner, dict(lic[owner], members=[]))
            e["members"].append(f)
            if not e["spdx"]:
                res["unknown"].append((f, "its folder %s/ has a licence file with no licence this tool knows" % owner))
            continue
        if any(p.lower() in VENDOR_DIRS for p in parts[:-1]):
            res["unknown"].append((f, "vendored code without a licence file next to it"))
            continue
        if low.endswith(FONTS):
            res["unknown"].append((f, "a font file without a licence file next to it"))
            continue
        if low.endswith(PICTURES):
            if f in cur or parts[0] in ART_DIRS or any(p in ART_DIRS for p in parts[:-1]):
                res["art"].append(f)
            else:
                res["unknown"].append((f, "a picture that is not NFUA art (not under assets/ or named by slots.json)"))
            continue
        if _is_prebuilt_binary(os.path.join(repo, f)):
            res["unknown"].append((f, "a prebuilt binary without a licence file next to it"))
            continue
        res["code"].append(f)
    return res


def root_matches(found, expected=CODE):
    """True when a detected root licence SPDX id satisfies EXPECTED."""
    if expected == "GPL-2.0-or-later":
        return found in ("GPL-2.0", "GPL-2.0-or-later")
    return found == expected


def release_problems(res, expected_root=CODE):
    """The licence problems that fail `--brand-check --release`."""
    out = ["%s: no known licence (%s)" % (f, why) for f, why in res["unknown"]]
    if not res["root_licence"]:
        out.append("no LICENSE file at the repo root (every code repo ships the Unlicense text as LICENSE)"
                   if expected_root == CODE else
                   "no LICENSE/COPYING file at the repo root (expected %s)" % expected_root)
    elif not root_matches(res["root_licence"], expected_root):
        out.append("the root LICENSE is %s, not %s" % (
            res["root_licence"], "the Unlicense" if expected_root == CODE else expected_root))
    return out


def _globs(files):
    """A short Files: list: a whole folder as dir/* when every tracked file under it is in `files`."""
    return sorted(files)


def _wrap(text):
    return "\n".join(" " + l if l.strip() else " ." for l in text.strip("\n").splitlines())


def provenance(sources, roots):
    """{set name: path of its PROVENANCE.md or None} for the sets named by slot sources."""
    out = {}
    for s in sources:
        if os.path.isabs(s):
            continue
        name = s.split("/")[0]
        if name in out:
            continue
        out[name] = next((os.path.join(r, name, "PROVENANCE.md") for r in roots
                          if os.path.isfile(os.path.join(r, name, "PROVENANCE.md"))), None)
    return out


def derived_classes(res, derived):
    """Where each DERIVED shipped path (apps.toml `[licence] derived`: {"usr/share/x/*.jpg": "artwork/*.png"},
    files the package makes at stage time from tracked sources) belongs: {"art": [paths], "third":
    {folder: [paths]}, "code": [paths], "unknown": [(path, why)]}. A path goes with the licence of ALL its
    sources; no source file, or sources of different licences = unknown."""
    out = {"art": [], "third": {}, "code": [], "unknown": []}
    art = set(res["art"])
    owner = {m: k for k, e in res["third"].items() for m in e["members"]}
    every = sorted(art | set(res["code"]) | set(owner) | {f for f, _ in res["unknown"]})
    for dst, src in sorted((derived or {}).items()):
        srcs = [src] if isinstance(src, str) else list(src)
        found = [f for f in every if any(fnmatch.fnmatch(f, g) for g in srcs)]
        if not found:
            out["unknown"].append((dst, "derived from %s: no such file in the repo" % ", ".join(srcs)))
            continue
        kinds = {"art" if f in art else ("third", owner[f]) if f in owner else
                 "code" if f in set(res["code"]) else "unknown" for f in found}
        if len(kinds) != 1 or "unknown" in kinds:
            out["unknown"].append((dst, "derived from %s: sources of %s" % (
                ", ".join(srcs), "an unknown licence" if "unknown" in kinds else "different licences")))
            continue
        k = kinds.pop()
        if k == "art":
            out["art"].append(dst)
        elif k == "code":
            out["code"].append(dst)
        else:
            out["third"].setdefault(k[1], []).append(dst)
    return out


def _default_fluent_dir():
    """Locate nfua_common/data/fluent dynamically without hardcoding third-party notices."""
    import importlib.util
    here = os.path.dirname(os.path.realpath(__file__))
    cands = []
    for d in (os.environ.get("NFUA_COMMON"),
              os.path.join(os.path.dirname(here), "nfua-common")):
        if d:
            cands.append(os.path.join(os.path.abspath(os.path.expanduser(d)), "nfua_common", "data", "fluent"))
    try:
        spec = importlib.util.find_spec("nfua_common")
    except (ImportError, ValueError):
        spec = None
    if spec and spec.origin:
        cands.append(os.path.join(os.path.dirname(os.path.abspath(spec.origin)), "data", "fluent"))
    for d in cands:
        if os.path.isdir(d) and os.path.isfile(os.path.join(d, "LICENSE")):
            return d
    return None


def dep5(app_name, res, roots=(), derived=None, root_licence=None, root_copyright=None, repo_path=None, fluent_dir=None):
    """The debian/copyright text (DEP-5) of a classified repo. DERIVED: apps.toml `[licence] derived`
    (shipped paths made at stage time: listed in the stanza of their sources, see derived_classes)."""
    dv = derived_classes(res, derived)
    main_licence = root_licence or CODE
    holders = [h.strip() for h in re.split(r"[;\n]+", root_copyright or "") if h.strip()]
    main_copyright = "\n           ".join(holders) if holders else COPYRIGHT
    out = ["Format: " + DEP5, "Upstream-Name: " + app_name, ""]
    out += ["Files: *", "Copyright: " + main_copyright, "License: " + main_licence]
    if main_licence == CODE:
        out.append("Comment: NFUA code (all of it is released under the Unlicense).")
    out.append("")
    if res["art"]:
        prov = provenance(res["sources"], roots)
        comment = "NFUA art: icons from the user's own sets, the NFUA logo and artwork."
        if dv["art"]:
            comment += "\n The package makes %s from this art when it is built (the same licence)." % ", ".join(dv["art"])
        if prov:
            comment += "\n Provenance: " + "; ".join(
                "%s: %s" % (k, "PROVENANCE.md of the set" if v else "PROVENANCE.md not found") for k, v in sorted(prov.items()))
        out += ["Files: " + "\n       ".join(_globs(res["art"]) + dv["art"]), "Copyright: " + COPYRIGHT, "License: " + ART,
                "Comment: " + comment, ""]
    used = {main_licence, ART} if res["art"] else {main_licence}
    third_texts = {}
    for folder, e in sorted(res["third"].items()):
        if not e["spdx"]:
            continue
        spdx = e["spdx"]
        holders = [h.strip() for h in (e["copyright"] or "").split(";") if h.strip()]
        out += ["Files: " + "\n       ".join(["%s/*" % folder] + dv["third"].get(folder, [])),
                "Copyright: " + ("\n           ".join(holders) if holders else
                                 "the upstream authors (see %s)" % ", ".join(e["files"])),
                "License: " + spdx]
        src = [l.strip() for l in e.get("source", "").splitlines() if l.strip()
               and not re.match(r"\s*(?:Copyright\b|\(c\)|©|Licen[cs]e\s*:)", l, re.I)]
        if src:
            out.append("Comment: " + src[0][:200])
        out.append("")
        used.add(spdx)
        if e["text"] and spdx not in third_texts:
            third_texts[spdx] = e["text"]
    if res.get("fluent_used") and "nfua_common/data/fluent" not in res.get("third", {}):
        fdir = fluent_dir if (fluent_dir and os.path.isfile(os.path.join(fluent_dir, "LICENSE"))) else _default_fluent_dir()
        lic_text, src_note = "", ""
        if fdir:
            try:
                with open(os.path.join(fdir, "LICENSE"), encoding="utf-8", errors="replace") as fh:
                    lic_text = fh.read(200000)
            except OSError:
                lic_text = ""
            src_path = os.path.join(fdir, "SOURCE.txt")
            if os.path.isfile(src_path):
                try:
                    with open(src_path, encoding="utf-8", errors="replace") as fh:
                        src_note = next((l.strip() for l in fh if l.strip()), "")
                except OSError:
                    src_note = ""
        holder = notice_of(lic_text) if lic_text else None
        comment = ("Bundled runtime fallback icons from python3-nfua-common (referenced by assets/slots.json)"
                   + (": " + src_note[:200] if src_note else "."))
        out += [
            "Files: usr/lib/python3/dist-packages/nfua_common/data/fluent/*",
            "Copyright: " + (holder or "the upstream authors (see python3-nfua-common)"),
            "License: MIT",
            "Comment: " + comment,
            "",
        ]
        used.add("MIT")
        if lic_text and "MIT" not in third_texts:
            third_texts["MIT"] = lic_text
    texts = {CODE: UNLICENSE_TEXT, ART: CC0_TEXT, "GPL-2.0-or-later": GPL2_LATER_TEXT}
    for spdx in sorted(used):
        out.append("License: " + spdx)
        body = texts.get(spdx) or third_texts.get(spdx)
        if body:
            out.append(_wrap(body))
        else:
            out.append(" On Debian systems the full text is in /usr/share/common-licenses/.")
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"
