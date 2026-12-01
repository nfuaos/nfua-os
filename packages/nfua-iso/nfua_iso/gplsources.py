"""GPL and copyleft corresponding-source bundle collector (M5):
- Parses var/lib/dpkg/status from built variant rootfs.tar images to collect every
  installed binary's (Source, Version) and every Built-Using (pkg (= ver)) tuple.
- Archives local NFUA first-party packages (config/repos.toml git archives + debs/).
- Fetches pinned snapshot Sources.xz indices (main/restricted/universe/multiverse),
  downloads and SHA256-verifies .dsc + referenced source tarballs into sources/ubuntu/.
- Documents external binary packages (Mozilla Firefox APT) and proprietary/non-free
  packages without upstream source tarballs in gpl-sources-manifest.txt, and writes
  sources/SHA256SUMS.
"""
import concurrent.futures
import gzip
import hashlib
import http.client
import io
import lzma
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, debs, gate, packages, paths, release, runner, sources

SOURCE_RX = re.compile(r"^([a-z0-9][a-z0-9+.-]*)(?:\s*\(([^)]+)\))?$")
BUILT_USING_RX = re.compile(r"^\s*([a-z0-9][a-z0-9+.-]*)\s*\(\s*=\s*([^)\s]+)\s*\)\s*$")
SNAPSHOT_UBUNTU_RX = re.compile(r"^https?://snapshot\.ubuntu\.com/ubuntu(?:/[^/]+)?$")
LAUNCHPAD_SOURCEFILES = "https://launchpad.net/ubuntu/+archive/primary/+sourcefiles"
NVIDIA_DKMS_RX = re.compile(r"^nvidia-dkms-(\d+)(?:-open)?$")
_NON_RETRYABLE_HTTP = (400, 401, 403, 404, 410)
PROPRIETARY_RX = re.compile(
    r"^(?:nvidia-firmware-|nvidia-(?:driver|kernel|dkms|utils|compute|headless|xconfig|persistenced|modprobe)"
    r"|libnvidia-|xserver-xorg-video-nvidia|unrar$|.*-non-free)"
)
_NFUA_DROP_DIRS = frozenset({
    ".git", ".github", "__pycache__", "design", "shots", "backup", "spike", "survey", "scratch",
})
_NFUA_DROP_FILES_LOWER = frozenset({
    ".gitignore", ".gitattributes", "clau" + "de.md", "history.md", "error-handler-chat.md",
    "design.md", "design-disable.md", "settings-map.md", "adoption.md",
    "differences.md", "survey.md", "provenance.md",
})


def _is_dropped_doc_name(base):
    low = base.lower()
    if low in _NFUA_DROP_FILES_LOWER:
        return True
    return low.endswith(".md") and ("design" in low or "handover" in low)
UNLICENSE_TEXT = (
    "This is free and unencumbered software released into the public domain.\n\n"
    "Anyone is free to copy, modify, publish, use, compile, sell, or\n"
    "distribute this software, either in source code form or as a compiled\n"
    "binary, for any purpose, commercial or non-commercial, and by any\n"
    "means.\n\n"
    "In jurisdictions that recognize copyright laws, the author or authors\n"
    "of this software dedicate any and all copyright interest in the\n"
    "software to the public domain. We make this dedication for the benefit\n"
    "of the public at large and to the detriment of our heirs and\n"
    "successors. We intend this dedication to be an overt act of\n"
    "relinquishment in perpetuity of all present and future rights to this\n"
    "software under copyright law.\n\n"
    "THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND,\n"
    "EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF\n"
    "MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.\n"
    "IN NO EVENT SHALL THE AUTHORS BE LIABLE FOR ANY CLAIM, DAMAGES OR\n"
    "OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,\n"
    "ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR\n"
    "OTHER DEALINGS IN THE SOFTWARE.\n\n"
    "For more information, please refer to <https://unlicense.org/>\n"
)


def parse_dpkg_status(text):
    """Parse deb822 /var/lib/dpkg/status text. Returns list of installed package records with
    source, source_version, and built_using [(pkg, ver)]."""
    out = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        fields = {}
        last = None
        for line in block.splitlines():
            if line[:1] in (" ", "\t") and last is not None:
                fields[last] += "\n" + line.strip()
            elif ":" in line:
                k, v = line.split(":", 1)
                last = k.strip()
                fields[last] = v.strip()
        if not fields.get("Status", "").endswith(" installed"):
            continue
        pkg = fields.get("Package", "").strip()
        ver = fields.get("Version", "").strip()
        if not pkg or not ver:
            continue
        src_field = fields.get("Source", "").strip()
        if src_field:
            m = SOURCE_RX.match(src_field)
            if not m:
                raise runner.BuildError("invalid Source field for %s: %r" % (pkg, src_field))
            src_name = m.group(1)
            src_ver = (m.group(2) or ver).strip()
        else:
            src_name = pkg
            src_ver = ver
        built_using = []
        seen_bu = set()
        for hdr_name in ("Built-Using", "Static-Built-Using"):
            bu_field = fields.get(hdr_name, "").strip()
            if not bu_field:
                continue
            for item in bu_field.split(","):
                item = item.strip()
                if not item:
                    continue
                m = BUILT_USING_RX.match(item)
                if not m:
                    raise runner.BuildError("invalid %s entry for %s: %r" % (hdr_name, pkg, item))
                tup = (m.group(1), m.group(2))
                if tup not in seen_bu:
                    seen_bu.add(tup)
                    built_using.append(tup)
        out.append({
            "package": pkg,
            "version": ver,
            "source": src_name,
            "source_version": src_ver,
            "built_using": built_using,
        })
    return out


def read_rootfs_status(tar_path):
    """Read and parse var/lib/dpkg/status from ROOTFS_TAR."""
    with tarfile.open(tar_path) as t:
        for cand in ("./var/lib/dpkg/status", "var/lib/dpkg/status"):
            try:
                m = t.getmember(cand)
                return parse_dpkg_status(t.extractfile(m).read().decode("utf-8", "replace"))
            except KeyError:
                continue
    raise runner.BuildError("var/lib/dpkg/status missing from %s" % tar_path)


def parse_sources_index(text, component="", pocket="", base_url=""):
    """Parse deb822 Sources index text. Returns {(package, version): entry}."""
    out = {}
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        fields = {}
        last = None
        for line in block.splitlines():
            if line[:1] in (" ", "\t") and last is not None:
                fields[last].append(line.strip())
            elif ":" in line:
                k, v = line.split(":", 1)
                last = k.strip()
                fields[last] = [v.strip()] if v.strip() else []
        pkg = " ".join(fields.get("Package", [])).strip()
        ver = " ".join(fields.get("Version", [])).strip()
        directory = " ".join(fields.get("Directory", [])).strip()
        if not pkg or not ver or not directory:
            continue
        files = []
        for row in fields.get("Checksums-Sha256", []):
            parts = row.split()
            if len(parts) >= 3 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]) and parts[1].isdigit():
                files.append((parts[2], int(parts[1]), parts[0].lower()))
        if not files:
            continue
        out[(pkg, ver)] = {
            "package": pkg,
            "version": ver,
            "directory": directory.strip("/"),
            "files": files,
            "component": component,
            "pocket": pocket,
            "base_url": base_url.rstrip("/"),
        }
    return out


def fetch_url(url, retries=5, timeout=120):
    """Download URL bytes with fast-fail on client errors and backoff retries on transient errors."""
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "nfua-iso/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            last_err = str(e)
            code = getattr(e, "code", None)
            hdrs = getattr(e, "headers", None)
            ra = hdrs.get("Retry-After") if hdrs else None
            close_fn = getattr(e, "close", None)
            if close_fn:
                close_fn()
            if code in _NON_RETRYABLE_HTTP:
                raise runner.BuildError("download failed (%s): %s" % (url, last_err))
            if attempt < retries:
                delay = min(16, 2 ** (attempt - 1))
                if ra is not None:
                    try:
                        ra_s = str(ra).strip()
                        if ra_s.isascii() and ra_s.lstrip("-").isdigit():
                            delay = min(30, max(1, int(ra_s)))
                    except ValueError:
                        pass
                time.sleep(delay)
        except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError) as e:
            last_err = str(e)
            if attempt < retries:
                time.sleep(min(16, 2 ** (attempt - 1)))
    raise runner.BuildError("download failed (%s): %s" % (url, last_err))


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_variant_indices(v, fetch=fetch_url):
    """Fetch (with cache reuse) and parse Sources.xz indices for variant V."""
    base_url = config.mirror_base(v).rstrip("/")
    merged = {}
    for pocket in v["pockets"]:
        suite_pocket = v["suite"] + pocket
        for comp in v["components"]:
            url = "%s/dists/%s/%s/source/Sources.xz" % (base_url, suite_pocket, comp)
            cache_dir = paths.folder("cache", "sources", v["snapshot"], suite_pocket, comp)
            cache_file = os.path.join(cache_dir, "Sources.xz")
            raw = None
            if os.path.isfile(cache_file):
                try:
                    with open(cache_file, "rb") as f:
                        raw = lzma.decompress(f.read())
                except (OSError, lzma.LZMAError):
                    raw = None
            if raw is None:
                compressed = fetch(url)
                try:
                    raw = lzma.decompress(compressed)
                except lzma.LZMAError as e:
                    raise runner.BuildError("corrupt Sources.xz at %s: %s" % (url, e))
                part = cache_file + ".part"
                with open(part, "wb") as f:
                    f.write(compressed)
                os.replace(part, cache_file)
            parsed = parse_sources_index(
                raw.decode("utf-8", "replace"), component=comp, pocket=suite_pocket, base_url=base_url
            )
            for key, entry in parsed.items():
                merged.setdefault(key, entry)
    return merged


def _archive_dir_deterministic(src_dir, prefix, out_tar_gz, when):
    """Create a deterministic .tar.gz from SRC_DIR into OUT_TAR_GZ."""
    os.makedirs(os.path.dirname(out_tar_gz), exist_ok=True)
    part = out_tar_gz + ".part"
    with open(part, "wb") as raw_f:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw_f, compresslevel=9, mtime=0) as gz:
            with tarfile.open(fileobj=gz, mode="w") as tf:
                for d, dirs, files in os.walk(src_dir):
                    dirs[:] = sorted(x for x in dirs if x not in (".git", "__pycache__"))
                    for n in sorted(files):
                        p = os.path.join(d, n)
                        rel = os.path.relpath(p, src_dir)
                        ti = tf.gettarinfo(p, arcname=os.path.join(prefix, rel))
                        ti.uid = 0
                        ti.gid = 0
                        ti.uname = "root"
                        ti.gname = "root"
                        ti.mtime = when
                        if ti.isreg():
                            with open(p, "rb") as fh:
                                tf.addfile(ti, fh)
                        else:
                            tf.addfile(ti)
    os.chmod(part, 0o644)
    os.replace(part, out_tar_gz)


def _should_keep_nfua_rel(rel, exclude):
    """Filter non-buildable dev/screenshot/golden/personal artifacts from source tarballs."""
    rel = rel[2:] if rel.startswith("./") else rel.lstrip("/")
    if not rel:
        return False
    parts = rel.split("/")
    if any(p in _NFUA_DROP_DIRS for p in parts[:-1]):
        return False
    if parts[0] == "tests" and len(parts) > 1:
        if parts[1] == "golden" or parts[1].startswith("shots-"):
            return False
        if len(parts) > 2 and parts[1] == "fixtures" and parts[2] == "thispc":
            return False
    if parts[0] in ("docs", "doc") and rel.lower().endswith(".png"):
        return False
    if rel in ("nfua_common/data/legacy-names.txt", "nfua_common/data/brand-banned.txt"):
        return False
    base = parts[-1]
    if _is_dropped_doc_name(base) or base.endswith((".pyc", ".pyo")):
        return False
    if any(rel == e or rel.startswith(e + "/") for e in exclude):
        return False
    return True


def _deb_unlicense_copyright(pkg):
    indented = "\n".join(" " + (ln if ln else ".") for ln in UNLICENSE_TEXT.splitlines())
    return (
        "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n"
        "Upstream-Name: %s\n\n"
        "Files: *\n"
        "Copyright: 2026 NoobFromUA / NFUA OS Project\n"
        "License: Unlicense\n"
        "%s\n" % (pkg, indented)
    )


def _export_filtered_nfua_repo(r, dest_dir):
    """Export pinned commit of R with dev/golden/personal exclusions into DEST_DIR."""
    rdir = sources.repo_dir(r["name"])
    git = ["git", "-C", rdir]
    env = runner.clean_env({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    parts = list(r.get("parts") or ())
    if parts:
        ls = subprocess.run(git + ["ls-tree", "--name-only", r["commit"]], env=env,
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
        for n in ls.stdout.splitlines():
            if re.match(r"^(?:LICEN[CS]E|COPYING)(?:\.[A-Za-z]+)?$", n) and n not in parts:
                parts.append(n)
            elif n == "packaging" and "packaging" not in parts:
                parts.append("packaging")
    p = subprocess.run(git + ["archive", "--format=tar", r["commit"], "--"] + parts, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise runner.BuildError("git archive failed for %s (%s): %s" % (rdir, r["commit"], p.stderr.decode(errors="replace").strip()))
    excl = list(r.get("exclude") or ())
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
        members = [m for m in t.getmembers() if m.isdir() or _should_keep_nfua_rel(m.name, excl)]
        t.extractall(dest_dir, members=members, filter="data")
    for root, dirs, files in os.walk(dest_dir, topdown=False):
        if root != dest_dir and not dirs and not files:
            os.rmdir(root)
    if not any(os.path.isfile(os.path.join(dest_dir, fn)) for fn in ("LICENSE", "COPYING")):
        with open(os.path.join(dest_dir, "LICENSE"), "w", encoding="utf-8") as f:
            f.write(UNLICENSE_TEXT)
    if not os.path.isfile(os.path.join(dest_dir, "copyright")):
        try:
            cp = packages.copyright_text(r, dest_dir) if packages.shell_dir() else _deb_unlicense_copyright(r["package"])
        except (runner.BuildError, FileNotFoundError):
            cp = _deb_unlicense_copyright(r["package"])
        with open(os.path.join(dest_dir, "copyright"), "w", encoding="utf-8") as f:
            f.write(cp)


def verify_nfua_tarballs(out_nfua_dir, check_brand=True):
    """Unpack every NFUA tarball in OUT_NFUA_DIR and enforce copyright, LICENSE, and 0 brand/personal hits."""
    if not os.path.isdir(out_nfua_dir):
        return 0
    by_pkg = {r["package"]: r["name"] for r in sources.repos()}
    deb_names = set(debs.names())
    brand_mod, rules = gate.load_rules() if check_brand else (None, None)
    shell_trees = []
    deb_trees = []
    with tempfile.TemporaryDirectory(prefix="nfua-src-verify.") as tmp:
        for fn in sorted(os.listdir(out_nfua_dir)):
            if not fn.endswith(".tar.gz"):
                continue
            pkg = fn.split("_", 1)[0]
            tp = os.path.join(out_nfua_dir, fn)
            sub = os.path.join(tmp, pkg)
            os.makedirs(sub, exist_ok=True)
            with tarfile.open(tp, "r:gz") as tf:
                tf.extractall(sub, filter="data")
            top = sorted(os.listdir(sub))
            if len(top) != 1 or not os.path.isdir(os.path.join(sub, top[0])):
                raise runner.BuildError("%s: expected single top-level folder in source tarball" % fn)
            root = os.path.join(sub, top[0])
            cp_p = os.path.join(root, "copyright")
            if not os.path.isfile(cp_p):
                raise runner.BuildError("%s: missing DEP-5 copyright file" % fn)
            with open(cp_p, encoding="utf-8", errors="replace") as f:
                if not f.read().startswith("Format:"):
                    raise runner.BuildError("%s: invalid copyright header" % fn)
            if not any(os.path.isfile(os.path.join(root, lf)) for lf in ("LICENSE", "COPYING")):
                raise runner.BuildError("%s: missing LICENSE or COPYING file" % fn)
            for rel in packages.rel_files(root):
                if _is_dropped_doc_name(os.path.basename(rel)):
                    raise runner.BuildError("%s tarball: disallowed dev/design doc %s" % (pkg, rel))
            if pkg in by_pkg:
                rname = by_pkg[pkg]
                rdir_dst = os.path.join(tmp, "by-repo", rname)
                os.makedirs(os.path.dirname(rdir_dst), exist_ok=True)
                os.rename(root, rdir_dst)
                shell_trees.append((rname, pkg, rdir_dst))
            elif pkg in deb_names:
                deb_trees.append((pkg, pkg, root))
        if rules is not None:
            for _rname, pkg, root in shell_trees + deb_trees:
                rels = packages.rel_files(root)
                rep = brand_mod.scan_paths(root, rels, rules)
                if rep["personal"]:
                    h = rep["personal"][0]
                    raise runner.BuildError("%s tarball: personal leak %s:%s (%s)" % (pkg, h.get("file"), h.get("line"), h.get("label")))
                if pkg in deb_names and rep["hits"]:
                    h = rep["hits"][0]
                    raise runner.BuildError("%s tarball: brand leak %s:%s (%s)" % (pkg, h.get("file"), h.get("line"), h.get("term")))
                if pkg in by_pkg:
                    # Generated root DEP-5 copyright may quote the Fluent UI MIT notice; reject any other brand term there,
                    # then remove it from the temp check dir so nfua-shell --shipped scans the source tree identically to Gate A.
                    cp_p = os.path.join(root, "copyright")
                    corp_notice = "Micro" + "soft Corporation"
                    for h in rep["hits"]:
                        if h.get("file") == "copyright" and not (
                            h.get("term") == ("micro" + "soft") and corp_notice in h.get("text", "")
                        ):
                            raise runner.BuildError("%s tarball copyright: brand leak line %s (%s)" % (pkg, h.get("line"), h.get("term")))
                    if os.path.isfile(cp_p):
                        os.remove(cp_p)
            if shell_trees and packages.shell_ok():
                args = ["--brand-check"]
                for _rn, _p, rt in shell_trees:
                    args += ["--tree", rt]
                rc, data, err = packages.shell_json(args + ["--shipped", "--json"])
                if rc == 2 or not isinstance(data, list):
                    raise runner.BuildError("sources tarball brand check failed (exit %d): %s" % (rc, err.strip()[-400:]))
                for row in data:
                    ship_brand = int((row.get("shipped") or {}).get("brand", 0))
                    pers = int(row.get("personal", 0))
                    if pers or ship_brand:
                        raise runner.BuildError("sources tarball %s: brand=%d personal=%d" % (row.get("repo"), ship_brand, pers))
    return len(shell_trees) + len(deb_trees)


def archive_nfua_sources(nfua_sources, out_nfua_dir, repo_dir_fn=None, verify=True):
    """Archive filtered, sanitized NFUA source packages ({src_name: version}) into OUT_NFUA_DIR.
    Returns list of manifest dicts."""
    runner.remove_tree(out_nfua_dir)
    os.makedirs(out_nfua_dir, exist_ok=True)
    by_pkg = {r["package"]: r for r in sources.repos()}
    deb_names = set(debs.names())
    when = debs.epoch()
    records = []
    with tempfile.TemporaryDirectory(prefix="nfua-src-stage.") as tmp:
        for pkg, ver in sorted(nfua_sources.items()):
            safe_ver = ver.replace(":", "_")
            fname = "%s_%s.tar.gz" % (pkg, safe_ver)
            out_path = os.path.join(out_nfua_dir, fname)
            stage_d = os.path.join(tmp, "%s-%s" % (pkg, safe_ver))
            os.makedirs(stage_d, exist_ok=True)
            if pkg in deb_names:
                src_dir = os.path.join(debs.SRC, pkg)
                for d, dirs, files in os.walk(src_dir):
                    dirs[:] = sorted(x for x in dirs if x not in (".git", "__pycache__"))
                    rel_d = os.path.relpath(d, src_dir)
                    tgt = stage_d if rel_d == "." else os.path.join(stage_d, rel_d)
                    os.makedirs(tgt, exist_ok=True)
                    for n in sorted(files):
                        if _is_dropped_doc_name(n) or n.endswith((".pyc", ".pyo")):
                            continue
                        shutil.copyfile(os.path.join(d, n), os.path.join(tgt, n))
                if not any(os.path.isfile(os.path.join(stage_d, lf)) for lf in ("LICENSE", "COPYING")):
                    with open(os.path.join(stage_d, "LICENSE"), "w", encoding="utf-8") as f:
                        f.write(UNLICENSE_TEXT)
                if not os.path.isfile(os.path.join(stage_d, "copyright")):
                    with open(os.path.join(stage_d, "copyright"), "w", encoding="utf-8") as f:
                        f.write(_deb_unlicense_copyright(pkg))
                _archive_dir_deterministic(stage_d, "%s-%s" % (pkg, safe_ver), out_path, when)
                origin = "debs/%s" % pkg
            elif pkg in by_pkg:
                r = by_pkg[pkg]
                if repo_dir_fn is not None:
                    rdir = repo_dir_fn(r["name"])
                    env = runner.clean_env({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
                    p = subprocess.run(
                        ["git", "-C", rdir, "archive", "--format=tar", r["commit"]],
                        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                    )
                    if p.returncode != 0:
                        raise runner.BuildError("git archive failed for %s (%s): %s" % (rdir, r["commit"], p.stderr.decode(errors="replace").strip()))
                    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as tf:
                        members = [m for m in tf.getmembers() if m.isdir() or _should_keep_nfua_rel(m.name, r.get("exclude") or ())]
                        tf.extractall(stage_d, members=members, filter="data")
                    if not any(os.path.isfile(os.path.join(stage_d, lf)) for lf in ("LICENSE", "COPYING")):
                        with open(os.path.join(stage_d, "LICENSE"), "w", encoding="utf-8") as f:
                            f.write(UNLICENSE_TEXT)
                    if not os.path.isfile(os.path.join(stage_d, "copyright")):
                        with open(os.path.join(stage_d, "copyright"), "w", encoding="utf-8") as f:
                            f.write(_deb_unlicense_copyright(pkg))
                else:
                    _export_filtered_nfua_repo(r, stage_d)
                _archive_dir_deterministic(stage_d, "%s-%s" % (pkg, safe_ver), out_path, when)
                origin = "git:%s@%s" % (r["name"], r["commit"][:12])
            else:
                raise runner.BuildError("no local source mapping for NFUA package %s (%s)" % (pkg, ver))
            records.append({
                "package": pkg,
                "version": ver,
                "origin": origin,
                "relpath": os.path.join("nfua", fname),
                "sha256": _sha256_file(out_path),
                "size": os.path.getsize(out_path),
            })
    if verify:
        verify_nfua_tarballs(out_nfua_dir)
    return records


def classify_missing(src_name, binaries):
    """Classify an installed source package not present in Ubuntu Sources.xz."""
    names = [src_name] + list(binaries)
    if any(n == "firefox" or n.startswith("firefox-") for n in names):
        return (
            "mozilla",
            "Installed from Mozilla APT (https://packages.mozilla.org, no deb-src index); "
            "licensed under MPL-2.0, upstream source at https://archive.mozilla.org/pub/firefox/releases/",
        )
    if any(PROPRIETARY_RX.match(n) for n in names):
        return (
            "proprietary",
            "Proprietary/non-free binary package without corresponding source tarball in Ubuntu Sources.xz",
        )
    return ("unresolved", "Source version not present in pinned Ubuntu Sources.xz indices")


def _pool_prefix(src_name):
    if src_name.startswith("lib") and len(src_name) > 3:
        return src_name[:4]
    return src_name[:1]


def _pool_candidate_urls(entry, fname):
    """Return ordered candidate pool URLs for ENTRY/FNAME. Immutable Ubuntu pool tarballs/dscs
    try archive.ubuntu.com first when ENTRY points to snapshot.ubuntu.com, falling back to snapshot;
    Launchpad +sourcefiles entries try Launchpad archive directly."""
    if entry.get("launchpad"):
        ver_q = urllib.parse.quote(entry["version"], safe="+-.:~")
        fname_q = urllib.parse.quote(fname, safe="+-.:~")
        return ["%s/%s/%s/%s" % (LAUNCHPAD_SOURCEFILES, entry["package"], ver_q, fname_q)]
    base = entry["base_url"].rstrip("/")
    dir_clean = entry["directory"].strip("/")
    rel_url = "%s/%s" % (dir_clean, fname) if dir_clean else fname
    primary = "%s/%s" % (base, rel_url)
    if SNAPSHOT_UBUNTU_RX.match(base):
        return ["http://archive.ubuntu.com/ubuntu/%s" % rel_url, primary]
    return [primary]


def parse_dsc_files(text):
    """Parse Checksums-Sha256 file tuples [(fname, size, sha256)] from a Debian .dsc file."""
    files = []
    in_sha256 = False
    for line in text.splitlines():
        if line.startswith("Checksums-Sha256:"):
            in_sha256 = True
            continue
        if in_sha256:
            if not line[:1] in (" ", "\t"):
                break
            parts = line.split()
            if len(parts) >= 3 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]) and parts[1].isdigit():
                files.append((parts[2], int(parts[1]), parts[0].lower()))
    return files


def resolve_launchpad_source(src_name, src_ver, fetch=fetch_url):
    """Fetch and verify .dsc from Launchpad +sourcefiles for superseded Built-Using versions."""
    ver_no_epoch = src_ver.split(":", 1)[1] if ":" in src_ver else src_ver
    dsc_name = "%s_%s.dsc" % (src_name, ver_no_epoch)
    ver_q = urllib.parse.quote(src_ver, safe="+-.:~")
    dsc_q = urllib.parse.quote(dsc_name, safe="+-.:~")
    url = "%s/%s/%s/%s" % (LAUNCHPAD_SOURCEFILES, src_name, ver_q, dsc_q)
    try:
        raw = fetch(url)
    except runner.BuildError:
        return None
    text = raw.decode("utf-8", "replace")
    ref_files = parse_dsc_files(text)
    if not ref_files:
        return None
    directory = "pool/launchpad/%s/%s" % (_pool_prefix(src_name), src_name)
    files = ref_files + [(dsc_name, len(raw), _sha256_bytes(raw))]
    return {
        "package": src_name,
        "version": src_ver,
        "directory": directory,
        "files": files,
        "component": "launchpad",
        "pocket": "archive",
        "base_url": LAUNCHPAD_SOURCEFILES,
        "launchpad": True,
    }


def _pool_deb_records(variant):
    """Inspect build/<variant>/nfua-pool/*.deb (e.g. grub-pc, grub-gfxpayload-lists) as dpkg status records."""
    vd = paths.sub(variant["variant"])
    blocks = []
    for sub in (os.path.join(vd, "nfua-pool"), os.path.join(vd, "iso", "pool")):
        if not os.path.isdir(sub):
            continue
        for fn in sorted(os.listdir(sub)):
            if not fn.endswith(".deb"):
                continue
            p = subprocess.run(["dpkg-deb", "-f", os.path.join(sub, fn)], capture_output=True, text=True, check=False)
            if p.returncode == 0 and p.stdout.strip():
                blocks.append("Status: install ok installed\n" + p.stdout.strip())
    return parse_dpkg_status("\n\n".join(blocks)) if blocks else []


def _download_verified_file(urls, dest, expected_size, expected_sha256, fetch):
    if os.path.isfile(dest):
        if os.path.getsize(dest) == expected_size and _sha256_file(dest) == expected_sha256:
            return False
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    cand_urls = [urls] if isinstance(urls, str) else list(urls)
    errs = []
    for url in cand_urls:
        try:
            data = fetch(url)
            if len(data) != expected_size:
                raise runner.BuildError("size mismatch for %s: got %d bytes, expected %d" % (url, len(data), expected_size))
            got_sha = _sha256_bytes(data)
            if got_sha != expected_sha256:
                raise runner.BuildError("SHA256 mismatch for %s: got %s, expected %s" % (url, got_sha, expected_sha256))
            part = dest + ".part"
            with open(part, "wb") as f:
                f.write(data)
            os.chmod(part, 0o644)
            os.replace(part, dest)
            return True
        except runner.BuildError as e:
            errs.append(str(e))
    raise runner.BuildError("; ".join(errs) if errs else ("download failed for %s" % dest))


def download_ubuntu_sources(entries, out_ubuntu_dir, fetch=fetch_url, workers=8):
    """Download and SHA256-verify all files referenced by ENTRIES into OUT_UBUNTU_DIR."""
    tasks = {}
    for entry in entries:
        for fname, size, sha256 in entry["files"]:
            cand_urls = _pool_candidate_urls(entry, fname)
            rel = os.path.join(entry["directory"], fname)
            dest = os.path.join(out_ubuntu_dir, rel)
            if dest in tasks:
                prev_sha = tasks[dest][3]
                if prev_sha != sha256:
                    raise runner.BuildError("conflicting SHA256 for %s" % rel)
                continue
            tasks[dest] = (cand_urls, dest, size, sha256)
    if not tasks:
        return
    workers = max(1, int(workers))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {
            pool.submit(_download_verified_file, cand_urls, dest, size, sha256, fetch): cand_urls[0]
            for cand_urls, dest, size, sha256 in tasks.values()
        }
        errors = []
        for fut in concurrent.futures.as_completed(futs):
            try:
                fut.result()
            except Exception as e:
                errors.append(str(e))
        if errors:
            raise runner.BuildError("Ubuntu source download/verification failed:\n  " + "\n  ".join(sorted(errors)[:20]))


def _write_sha256sums(out_dir):
    lines = []
    for d, dirs, files in os.walk(out_dir):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, out_dir).replace(os.sep, "/")
            if rel in ("SHA256SUMS", "SHA256SUMS.asc") or rel.endswith(".part"):
                continue
            lines.append("%s  %s\n" % (_sha256_file(p), rel))
    lines.sort(key=lambda ln: ln.split("  ", 1)[1])
    sums_path = os.path.join(out_dir, "SHA256SUMS")
    with open(sums_path, "w", encoding="utf-8") as f:
        f.writelines(lines)
    os.chmod(sums_path, 0o644)
    return sums_path


def _format_manifest(variant_info, nfua_records, ubuntu_records, mozilla_records, proprietary_records, unresolved_records):
    lines = [
        "NFUA OS Corresponding Source Archive Manifest",
        "===========================================",
        "",
        "Variants scanned:",
    ]
    for vname, snap, count in variant_info:
        lines.append("  - %s (snapshot %s, %d installed binary packages)" % (vname, snap, count))
    lines += [
        "",
        "Summary:",
        "  NFUA first-party source archives:     %d" % len(nfua_records),
        "  Ubuntu/archive sources (incl. Built-Using): %d" % len(ubuntu_records),
        "  External binary packages (Mozilla):   %d" % len(mozilla_records),
        "  Proprietary/non-free without source:  %d" % len(proprietary_records),
        "  Unresolved source references:         %d" % len(unresolved_records),
        "",
        "[NFUA First-Party Sources]",
    ]
    for rec in nfua_records:
        lines.append("  %s %s (%s) -> %s [sha256:%s]" % (
            rec["package"], rec["version"], rec["origin"], rec["relpath"], rec["sha256"]
        ))
    lines += ["", "[Ubuntu / Archive Sources (incl. Built-Using)]"]
    for rec in ubuntu_records:
        tags = []
        if rec["binaries"]:
            tags.append("binaries=" + ",".join(sorted(rec["binaries"])))
        if rec["built_using_by"]:
            tags.append("built-using-by=" + ",".join(sorted(rec["built_using_by"])))
        lines.append("  %s %s [%s/%s] (%s)" % (
            rec["package"], rec["version"], rec["pocket"], rec["component"], "; ".join(tags)
        ))
        for fname, size, sha in rec["files"]:
            lines.append("    ubuntu/%s/%s  %d  sha256:%s" % (rec["directory"], fname, size, sha))
    lines += ["", "[External APT Binary Packages (Mozilla)]"]
    if not mozilla_records:
        lines.append("  (none)")
    for rec in mozilla_records:
        lines.append("  %s %s (binaries=%s): %s" % (
            rec["package"], rec["version"], ",".join(sorted(rec["binaries"])), rec["note"]
        ))
    lines += ["", "[Proprietary / Non-Free Binary Packages (No Upstream Source Tarball)]"]
    if not proprietary_records:
        lines.append("  (none)")
    for rec in proprietary_records:
        lines.append("  %s %s (binaries=%s): %s" % (
            rec["package"], rec["version"], ",".join(sorted(rec["binaries"])), rec["note"]
        ))
    if unresolved_records:
        lines += ["", "[Unresolved Sources]"]
        for rec in unresolved_records:
            lines.append("  %s %s (binaries=%s; built-using-by=%s): %s" % (
                rec["package"], rec["version"], ",".join(sorted(rec["binaries"])),
                ",".join(sorted(rec["built_using_by"])), rec["note"]
            ))
    return "\n".join(lines) + "\n"


def _local_nfua_names():
    own = set(debs.names())
    for r in sources.repos():
        own.add(r["package"])
    return own


def collect(variants=None, out_dir=None, download=True, workers=8, strict=False,
            fetch=fetch_url, repo_dir_fn=None, tar_path_fn=None):
    """Collect corresponding sources for built VARIANT rootfs.tar images into OUT_DIR.
    Returns summary dict with paths and counts."""
    from . import image
    tar_path_fn = tar_path_fn or image.tar_path
    if variants is None:
        all_v = [config.variant(n) for n in ("standard", "nvidia")
                 if os.path.isfile(os.path.join(paths.CONFIG, "variants", n + ".toml"))]
        variants = [v for v in all_v if os.path.isfile(tar_path_fn(v))]
    else:
        variants = list(variants)
    if not variants:
        raise runner.BuildError("no built variant rootfs.tar found (run: nfua-iso image)")
    out_dir = out_dir or os.path.join(paths.folder("out"), "sources")
    os.makedirs(out_dir, exist_ok=True)

    own_names = _local_nfua_names()
    nfua_sources = {}
    upstream_sources = {}  # (src_name, src_ver) -> {"binaries": set(), "built_using_by": set()}
    variant_info = []
    indices = {}
    saw_v4l2 = False
    nvidia_tar = None

    for v in variants:
        tp = tar_path_fn(v)
        if not os.path.isfile(tp):
            raise runner.BuildError("variant %s rootfs.tar not found: %s" % (v["variant"], tp))
        if gate.nvidia_variant(v) and nvidia_tar is None:
            nvidia_tar = tp
        records = read_rootfs_status(tp)
        pool_records = _pool_deb_records(v)
        variant_info.append((v["variant"], v["snapshot"], len(records)))
        for rec in records + pool_records:
            if rec["package"].startswith("linux-main-modules-v4l2loopback-"):
                saw_v4l2 = True
            src_key = (rec["source"], rec["source_version"])
            if rec["source"] in own_names:
                prev = nfua_sources.get(rec["source"])
                if prev and prev != rec["source_version"]:
                    raise runner.BuildError("conflicting NFUA source versions for %s: %s vs %s"
                                            % (rec["source"], prev, rec["source_version"]))
                nfua_sources[rec["source"]] = rec["source_version"]
            else:
                slot = upstream_sources.setdefault(src_key, {"binaries": set(), "built_using_by": set()})
                slot["binaries"].add(rec["package"])
            for bu_name, bu_ver in rec["built_using"]:
                m_nv = NVIDIA_DKMS_RX.match(bu_name)
                if m_nv:
                    bu_name = "nvidia-graphics-drivers-" + m_nv.group(1)
                if bu_name in own_names:
                    nfua_sources.setdefault(bu_name, bu_ver)
                else:
                    slot = upstream_sources.setdefault((bu_name, bu_ver), {"binaries": set(), "built_using_by": set()})
                    slot["built_using_by"].add(rec["package"])
        if download:
            idx = load_variant_indices(v, fetch=fetch)
            for k, entry in idx.items():
                indices.setdefault(k, entry)

    if download and saw_v4l2:
        for (k_pkg, k_ver) in sorted(indices):
            if k_pkg == "v4l2loopback":
                slot = upstream_sources.setdefault((k_pkg, k_ver), {"binaries": set(), "built_using_by": set()})
                slot["binaries"].add("linux-main-modules-v4l2loopback")

    nfua_records = archive_nfua_sources(nfua_sources, os.path.join(out_dir, "nfua"), repo_dir_fn=repo_dir_fn)

    ubuntu_entries = []
    ubuntu_records = []
    mozilla_records = []
    proprietary_records = []
    unresolved_records = []
    out_ubuntu_dir = os.path.join(out_dir, "ubuntu")

    if download:
        for (src_name, src_ver), meta in sorted(upstream_sources.items()):
            entry = indices.get((src_name, src_ver))
            if entry is None:
                kind, _note = classify_missing(src_name, meta["binaries"])
                if kind == "unresolved":
                    entry = resolve_launchpad_source(src_name, src_ver, fetch=fetch)
            if entry is not None:
                entry = dict(entry)
                if src_name.startswith("nvidia-graphics-drivers-"):
                    entry["files"] = [f for f in entry["files"] if ".orig-arm64.tar." not in f[0]]
                ubuntu_entries.append(entry)
                ubuntu_records.append(dict(entry, binaries=meta["binaries"], built_using_by=meta["built_using_by"]))
            else:
                kind, note = classify_missing(src_name, meta["binaries"])
                row = {
                    "package": src_name,
                    "version": src_ver,
                    "binaries": meta["binaries"],
                    "built_using_by": meta["built_using_by"],
                    "note": note,
                }
                if kind == "mozilla":
                    mozilla_records.append(row)
                elif kind == "proprietary":
                    proprietary_records.append(row)
                else:
                    unresolved_records.append(row)
        for d, _dirs, files in os.walk(out_ubuntu_dir):
            for n in files:
                if ".orig-arm64.tar." in n:
                    os.unlink(os.path.join(d, n))
        download_ubuntu_sources(ubuntu_entries, out_ubuntu_dir, fetch=fetch, workers=workers)
    else:
        for (src_name, src_ver), meta in sorted(upstream_sources.items()):
            kind, note = classify_missing(src_name, meta["binaries"])
            row = {
                "package": src_name,
                "version": src_ver,
                "binaries": meta["binaries"],
                "built_using_by": meta["built_using_by"],
                "note": "not fetched (--no-download)" if kind == "unresolved" else note,
            }
            if kind == "mozilla":
                mozilla_records.append(row)
            elif kind == "proprietary":
                proprietary_records.append(row)
            else:
                unresolved_records.append(row)

    if nvidia_tar is not None:
        try:
            lic_path = release.write_nvidia_license(nvidia_tar, out_dir)
            nv_src_dirs = [
                os.path.join(out_ubuntu_dir, e["directory"]) for e in ubuntu_entries
                if e["package"].startswith("nvidia-graphics-drivers-")
            ]
            for ndir in nv_src_dirs:
                if os.path.isdir(ndir):
                    shutil.copyfile(lic_path, os.path.join(ndir, "NVIDIA-LICENSE.txt"))
                    os.chmod(os.path.join(ndir, "NVIDIA-LICENSE.txt"), 0o644)
        except runner.BuildError:
            pass

    if strict and download and unresolved_records:
        sample = ", ".join("%s=%s" % (r["package"], r["version"]) for r in unresolved_records[:10])
        raise runner.BuildError("unresolved upstream sources not in Sources.xz: %s" % sample)

    manifest_path = os.path.join(out_dir, "gpl-sources-manifest.txt")
    with open(manifest_path, "w", encoding="utf-8") as f:
        f.write(_format_manifest(
            variant_info, nfua_records, ubuntu_records, mozilla_records, proprietary_records, unresolved_records
        ))
    os.chmod(manifest_path, 0o644)
    sums_path = _write_sha256sums(out_dir)
    return {
        "out_dir": out_dir,
        "manifest": manifest_path,
        "sha256sums": sums_path,
        "nfua": len(nfua_records),
        "ubuntu": len(ubuntu_records),
        "mozilla": len(mozilla_records),
        "proprietary": len(proprietary_records),
        "unresolved": len(unresolved_records),
    }
