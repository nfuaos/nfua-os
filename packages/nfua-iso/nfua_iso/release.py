"""Release artifacts and GPG signing helpers (M5): README.txt, GPL-SOURCE-OFFER.txt,
NVIDIA-LICENSE.txt extraction, detached signatures for ISOs and SHA256SUMS, and apt Repo/Release signing."""
import datetime
import email.utils
import functools
import gzip
import hashlib
import lzma
import os
import re
import shutil
import subprocess
import tarfile
import time

from . import config, debs, paths, runner

RELEASE_KEY_FPR = "DEF017D6768B0C7F5D277037815B6BD88CD315D2"
RELEASE_CONTACT_EMAIL = "hinoobfromua@gmail.com"
R2_BASE_URL = "https://pub-ea976d6a36654a42802198bcc9d3f1ef.r2.dev"
APT_REPO_URL = "https://dl.nfuaos.org/apt"
NVIDIA_COPYRIGHT_CANDIDATES = (
    "usr/share/doc/nvidia-driver-595-open/copyright",
    "usr/share/doc/libnvidia-gl-595/copyright",
)


def default_gnupg_home(environ=None):
    """Default release signing GNUPGHOME ($NFUA_RELEASE_GNUPGHOME, else XDG_DATA_HOME/nfua-release-signing/gnupg)."""
    env = os.environ if environ is None else environ
    if env.get("NFUA_RELEASE_GNUPGHOME"):
        return os.path.abspath(os.path.expanduser(env["NFUA_RELEASE_GNUPGHOME"]))
    data_home = env.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(data_home, "nfua-release-signing", "gnupg")


def _default_variants():
    return [config.variant(n) for n in ("standard", "nvidia")
            if os.path.isfile(os.path.join(paths.CONFIG, "variants", n + ".toml"))]


configured_variants = _default_variants


def variants_present(out_dir, fallback=None):
    """Configured variants whose current ISO exists in OUT_DIR (in standard, nvidia order).
    Falls back to FALLBACK (or configured_variants()) if none is present yet."""
    all_v = configured_variants()
    present = [v for v in all_v if os.path.isfile(os.path.join(out_dir, config.iso_name(v)))]
    if present:
        return present
    return list(fallback) if fallback is not None else all_v


def prune_stale_isos(out_dir, variants=None):
    """Remove stale prior-version nfua-os-*.iso{,.asc,.manifest} artifacts from OUT_DIR."""
    if not os.path.isdir(out_dir):
        return []
    variants = configured_variants() if variants is None else list(variants)
    keep = set()
    for v in variants:
        iso_n = config.iso_name(v)
        keep.update((iso_n, iso_n + ".asc", iso_n + ".manifest"))
    removed = []
    for n in sorted(os.listdir(out_dir)):
        if n.startswith("nfua-os-") and n.endswith((".iso", ".iso.asc", ".iso.manifest")) and n not in keep:
            p = os.path.join(out_dir, n)
            if os.path.isfile(p) or os.path.islink(p):
                os.unlink(p)
                removed.append(n)
    return removed


def _release_version(variants=None, version=None):
    if version:
        return version
    if variants:
        return variants[0].get("version", "beta1.3")
    return config.variant("standard")["version"]


def _release_title(version):
    if version == "beta1":
        return "NFUA OS 26.04 Beta (beta1, amd64)"
    m = re.fullmatch(r"beta(\d+(?:\.\d+)*)", version)
    if m:
        return "NFUA OS 26.04 Beta %s (%s, amd64)" % (m.group(1), version)
    if version.startswith("beta"):
        return "NFUA OS 26.04 %s (%s, amd64)" % (version.capitalize(), version)
    return "NFUA OS %s (based on Ubuntu 26.04 LTS, amd64)" % version


def _read_copyright_from_tar(tar_path):
    with tarfile.open(tar_path) as t:
        members = {}
        for m in t:
            rel = m.name[2:] if m.name.startswith("./") else m.name.lstrip("/")
            members[rel] = m
        for cand in NVIDIA_COPYRIGHT_CANDIDATES:
            cur = cand
            for _ in range(10):
                m = members.get(cur)
                if m is None:
                    break
                if m.issym():
                    base = os.path.dirname(cur)
                    cur = os.path.normpath(os.path.join("/", base, m.linkname)).lstrip("/")
                    continue
                if m.isreg():
                    return t.extractfile(m).read().decode("utf-8", "replace")
                break
    return None


def _read_copyright_from_dir(root_dir):
    for cand in NVIDIA_COPYRIGHT_CANDIDATES:
        p = os.path.join(root_dir, cand)
        if os.path.isfile(p):
            with open(p, encoding="utf-8", errors="replace") as f:
                return f.read()
    return None


def extract_nvidia_license(rootfs_tar_or_dir):
    """Extract the complete unmodified DEP-5 `License: NVIDIA-graphics-drivers` agreement text
    from usr/share/doc/nvidia-driver-595-open/copyright (or libnvidia-gl-595/copyright fallback)
    in a rootfs tar or directory."""
    src = os.fspath(rootfs_tar_or_dir)
    if os.path.isdir(src):
        text = _read_copyright_from_dir(src)
    elif os.path.isfile(src):
        text = _read_copyright_from_tar(src)
    else:
        raise runner.BuildError("NVIDIA license source not found: %s" % src)
    if not text:
        raise runner.BuildError("NVIDIA copyright file not found in %s" % src)
    lines = text.splitlines()
    body = []
    for i, line in enumerate(lines):
        if line.strip() == "License: NVIDIA-graphics-drivers" and i + 1 < len(lines) and lines[i + 1].startswith(" "):
            for cont in lines[i + 1:]:
                if not cont.startswith(" "):
                    break
                unindented = cont[1:]
                body.append("" if unindented == "." else unindented)
            break
    if not body:
        raise runner.BuildError("License: NVIDIA-graphics-drivers stanza not found in %s" % src)
    while body and body[-1] == "":
        body.pop()
    result = "\n".join(body) + "\n"
    if not body or "1.1" not in result or "NVIDIA Corporation" not in result:
        raise runner.BuildError("incomplete NVIDIA-graphics-drivers license text in %s" % src)
    return result


def write_nvidia_license(rootfs_tar_or_dir, out_dir):
    """Extract NVIDIA-LICENSE.txt from ROOTFS_TAR_OR_DIR and write it to OUT_DIR/NVIDIA-LICENSE.txt."""
    os.makedirs(out_dir, exist_ok=True)
    text = extract_nvidia_license(rootfs_tar_or_dir)
    out = os.path.join(out_dir, "NVIDIA-LICENSE.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(out, 0o644)
    return out


def readme_text(variants=None, version=None, fingerprint=None):
    """Plain-text release README for ISO root and release output directory."""
    variants = list(variants) if variants is not None else _default_variants()
    ver = _release_version(variants, version)
    title = _release_title(ver)
    names = ", ".join(config.iso_name(v) for v in variants)
    fpr = fingerprint or RELEASE_KEY_FPR
    key_url = "%s/%s/NFUA-RELEASE-KEY.asc" % (R2_BASE_URL, ver)
    sources_url = "%s/%s/sources/" % (R2_BASE_URL, ver)
    return (
        "%s\n"
        "%s\n\n"
        "Images: %s\n\n"
        "Disclaimer:\n"
        "  NFUA OS is an independent distribution based on Ubuntu 26.04 LTS and is\n"
        "  not affiliated with, endorsed by, or sponsored by Canonical Ltd. Ubuntu is\n"
        "  a registered trademark of Canonical Ltd.\n\n"
        "Verification (Signing Key Primary Fingerprint: %s):\n"
        "  curl -LO %s\n"
        "  gpg --import NFUA-RELEASE-KEY.asc\n"
        "  gpg --verify SHA256SUMS.asc SHA256SUMS\n"
        "  sha256sum -c --ignore-missing SHA256SUMS\n\n"
        "Writing a USB drive (replace /dev/sdX with your target USB block device):\n"
        "  dd if=<image>.iso of=/dev/sdX bs=4M status=progress oflag=sync\n\n"
        "Third-party software, repositories, and licences:\n"
        "  - Mozilla Firefox (package `firefox`) is installed from Mozilla's official\n"
        "    APT repository (https://packages.mozilla.org) under the MPL-2.0 licence.\n"
        "  - NVIDIA variant images (`nfua-os-nvidia-*`) include proprietary NVIDIA\n"
        "    graphics driver components subject to the NVIDIA Driver License\n"
        "    Agreement. See NVIDIA-LICENSE.txt alongside the image (and in the ISO\n"
        "    root) for the complete unmodified license text.\n"
        "  - Ubuntu `multiverse` / `restricted` non-free components included in base\n"
        "    images: `unrar`, `7zip-rar`, `intel-media-va-driver-non-free`,\n"
        "    `linux-firmware`, `intel-microcode`, and `amd64-microcode`.\n"
        "  - Flatpak is configured with the upstream Flathub remote\n"
        "    (https://dl.flathub.org/repo/flathub.flatpakrepo); third-party Flatpak\n"
        "    applications remain governed by their respective upstream licences.\n"
        "  - Official APT channel: %s (Suite: resolute, Component: main).\n\n"
        "Source availability and licensing:\n"
        "  Corresponding source archives: %s\n"
        "  See GPL-SOURCE-OFFER.txt for source bundle details and the written source\n"
        "  offer for copyleft binaries. NFUA OS first-party code is released under\n"
        "  The Unlicense and NFUA OS artwork under CC0 1.0, unless a package's\n"
        "  /usr/share/doc/<package>/copyright says otherwise (e.g. linux-gamecapture\n"
        "  under GPL-2.0-or-later and bundled Fluent UI icons under MIT).\n"
        % (title, "=" * len(title), names, fpr, key_url, APT_REPO_URL, sources_url)
    )


def gpl_source_offer_text(version=None):
    """Written source offer and source bundle notice for GPL/LGPL binaries."""
    ver = _release_version(version=version)
    header = "NFUA OS %s Written Source Code Offer" % ver
    sources_url = "%s/%s/sources/" % (R2_BASE_URL, ver)
    return (
        "%s\n"
        "%s\n\n"
        "Offeror: NoobFromUA / NFUA OS Project (%s)\n\n"
        "NFUA OS includes free and open-source software components licensed under the\n"
        "GNU General Public License (GPL), GNU Lesser General Public License (LGPL),\n"
        "and other open-source licences. First-party NFUA OS code is dedicated to the\n"
        "public domain under The Unlicense and NFUA OS artwork under CC0 1.0, unless\n"
        "a package's /usr/share/doc/<package>/copyright says otherwise (including\n"
        "`linux-gamecapture` under GPL-2.0-or-later and MIT-licensed icon assets).\n\n"
        "Complete Corresponding Source code for all GPL/LGPL binaries shipped in this\n"
        "release (matching the exact package versions in `sources/gpl-sources-manifest.txt`)\n"
        "is published free of charge alongside the release images (GPLv3 Section 6(d)):\n"
        "  - Source bundle: %s\n"
        "  - Project git repositories: https://github.com/nfuaos\n\n"
        "In addition, in accordance with GPLv2 Section 3(b) and GPLv3 Section 6(b), for\n"
        "a period of three (3) years from the date of distribution of NFUA OS %s,\n"
        "NoobFromUA / NFUA OS Project offers to provide any third party, upon written\n"
        "request to %s, a complete machine-readable copy of the corresponding source\n"
        "code for a charge no more than our cost of physically performing source\n"
        "distribution.\n"
        % (header, "=" * len(header), RELEASE_CONTACT_EMAIL, sources_url, ver, RELEASE_CONTACT_EMAIL)
    )


def write_docs(out_dir, variants=None, version=None):
    """Write README.txt and GPL-SOURCE-OFFER.txt into OUT_DIR."""
    variants = list(variants) if variants is not None else _default_variants()
    ver = _release_version(variants, version)
    os.makedirs(out_dir, exist_ok=True)
    files = {
        "README.txt": readme_text(variants, version=ver),
        "GPL-SOURCE-OFFER.txt": gpl_source_offer_text(ver),
    }
    written = []
    for name, content in files.items():
        p = os.path.join(out_dir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(p, 0o644)
        written.append(p)
    return written


def _gpg_env(gnupg_home):
    if not os.path.isdir(gnupg_home):
        raise runner.BuildError("signing keyring directory not found: %s" % gnupg_home)
    env = {"PATH": runner.CLEAN_PATH, "GNUPGHOME": gnupg_home, "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8"}
    try:
        subprocess.run(["gpgconf", "--create-socketdir"], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL)
    except OSError:
        pass
    return env


def _signing_key(env):
    p = subprocess.run(["gpg", "--list-secret-keys", "--with-colons"], capture_output=True, text=True,
                       env=env, stdin=subprocess.DEVNULL)
    if p.returncode != 0:
        raise runner.BuildError("gpg --list-secret-keys failed: %s" % p.stderr.strip())
    subkeys = []
    primaries = []
    cur = None
    for line in p.stdout.splitlines():
        parts = line.split(":")
        rec = parts[0]
        if rec in ("sec", "ssb"):
            valid = parts[1] if len(parts) > 1 else ""
            caps = parts[11] if len(parts) > 11 else ""
            avail = parts[14] if len(parts) > 14 else ""
            cur = (rec, valid, caps, avail)
        elif rec == "fpr" and cur is not None:
            fpr = parts[9] if len(parts) > 9 else ""
            rec_type, valid, caps, avail = cur
            cur = None
            if not fpr or valid in ("r", "e", "d", "n", "i") or avail == "#":
                continue
            if rec_type == "ssb" and "s" in caps:
                subkeys.append(fpr + "!")
            elif rec_type == "sec" and ("s" in caps or "S" in caps):
                primaries.append(fpr)
        elif rec not in ("grp", "uid", "uat"):
            cur = None
    if subkeys:
        return subkeys[0]
    if primaries:
        return primaries[0]
    raise runner.BuildError("no secret signing key in %s" % env["GNUPGHOME"])


def detach_sign(path, asc_path=None, gnupg_home=None):
    """Create ASCII-armored detached signature ASC_PATH (default PATH.asc) for PATH."""
    gnupg_home = gnupg_home or default_gnupg_home()
    env = _gpg_env(gnupg_home)
    fpr = _signing_key(env)
    out = asc_path or (path + ".asc")
    p = subprocess.run(
        ["gpg", "--batch", "--yes", "--armor", "--local-user", fpr, "--output", out, "--detach-sign", path],
        capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL,
    )
    if p.returncode != 0:
        raise runner.BuildError("gpg --detach-sign failed for %s: %s" % (path, p.stderr.strip()))
    return out


def sign_release(out_dir, gnupg_home=None, names=None):
    """Sign SHA256SUMS -> SHA256SUMS.asc, target .iso files -> <iso>.asc, and sources/SHA256SUMS if present.
    When NAMES is given, only those ISO filenames are signed."""
    gnupg_home = gnupg_home or default_gnupg_home()
    signed = []
    sums = os.path.join(out_dir, "SHA256SUMS")
    if os.path.isfile(sums):
        signed.append(detach_sign(sums, sums + ".asc", gnupg_home=gnupg_home))
    targets = sorted(names) if names is not None else [n for n in sorted(os.listdir(out_dir)) if n.endswith(".iso")]
    for n in targets:
        p = os.path.join(out_dir, n)
        if os.path.isfile(p):
            signed.append(detach_sign(p, p + ".asc", gnupg_home=gnupg_home))
    src_sums = os.path.join(out_dir, "sources", "SHA256SUMS")
    if os.path.isfile(src_sums):
        signed.append(detach_sign(src_sums, src_sums + ".asc", gnupg_home=gnupg_home))
    if not signed:
        raise runner.BuildError("no release files to sign in %s" % out_dir)
    return signed


def sign_apt_repo(repo_dir, gnupg_home=None):
    """Sign an apt repository's Release file -> Release.gpg and InRelease."""
    gnupg_home = gnupg_home or default_gnupg_home()
    env = _gpg_env(gnupg_home)
    fpr = _signing_key(env)
    rel = os.path.join(repo_dir, "Release")
    if not os.path.isfile(rel):
        raise runner.BuildError("apt Release file not found: %s" % rel)
    rel_gpg = os.path.join(repo_dir, "Release.gpg")
    in_rel = os.path.join(repo_dir, "InRelease")
    for args, out in (
        (["--armor", "--detach-sign", "-o", rel_gpg, rel], rel_gpg),
        (["--clearsign", "-o", in_rel, rel], in_rel),
    ):
        p = subprocess.run(["gpg", "--batch", "--yes", "--local-user", fpr] + args,
                           capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        if p.returncode != 0:
            raise runner.BuildError("gpg failed for %s: %s" % (out, p.stderr.strip()))
    return rel_gpg, in_rel


def export_public_key(out_dir, gnupg_home=None):
    """Export ASCII-armored release public key to OUT_DIR/NFUA-RELEASE-KEY.asc."""
    gnupg_home = gnupg_home or default_gnupg_home()
    env = _gpg_env(gnupg_home)
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, "NFUA-RELEASE-KEY.asc")
    p = subprocess.run(
        ["gpg", "--batch", "--yes", "--armor", "--export"],
        capture_output=True, env=env, stdin=subprocess.DEVNULL,
    )
    if p.returncode != 0 or b"BEGIN PGP PUBLIC KEY BLOCK" not in p.stdout:
        raise runner.BuildError("gpg --export failed for %s: %s" % (gnupg_home, p.stderr.decode(errors="replace").strip()))
    part = out + ".part"
    with open(part, "wb") as f:
        f.write(p.stdout)
    os.chmod(part, 0o644)
    os.replace(part, out)
    return out


_APT_FIRST = (
    "Package", "Version", "Architecture", "Maintainer", "Installed-Size",
    "Pre-Depends", "Depends", "Recommends", "Suggests", "Enhances",
    "Conflicts", "Breaks", "Replaces", "Provides", "Section", "Priority", "Multi-Arch",
)


def _pool_prefix(pkg_name):
    if pkg_name.startswith("lib") and len(pkg_name) > 3:
        return pkg_name[:4]
    return pkg_name[:1]


def _apt_stanza(deb_path, rel_filename):
    r = subprocess.run(["dpkg-deb", "-f", deb_path], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise runner.BuildError("dpkg-deb -f failed for %s: %s" % (deb_path, r.stderr.strip()))
    f = debs.control(r.stdout)
    with open(deb_path, "rb") as fh:
        data = fh.read()
    keys = [k for k in _APT_FIRST if k in f] + sorted(k for k in f if k not in _APT_FIRST and k != "Description")
    out = ["%s: %s" % (k, f[k]) for k in keys]
    out += [
        "Filename: %s" % rel_filename,
        "Size: %d" % len(data),
        "MD5sum: %s" % hashlib.md5(data).hexdigest(),
        "SHA1: %s" % hashlib.sha1(data).hexdigest(),
        "SHA256: %s" % hashlib.sha256(data).hexdigest(),
        "Description: %s" % f.get("Description", ""),
    ]
    return "\n".join(out) + "\n", f


def _cmp_deb_version(a, b):
    """Compare Debian package versions A and B using dpkg --compare-versions (-1, 0, 1)."""
    if a == b or subprocess.run(["dpkg", "--compare-versions", a, "eq", b], capture_output=True).returncode == 0:
        return 0
    r = subprocess.run(["dpkg", "--compare-versions", a, "lt", b], capture_output=True)
    return -1 if r.returncode == 0 else 1


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _deb_meta(deb_path):
    r = subprocess.run(["dpkg-deb", "-f", deb_path, "Package", "Version", "Architecture"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise runner.BuildError("dpkg-deb -f failed for %s: %s" % (deb_path, r.stderr.strip()))
    meta = debs.control(r.stdout)
    return meta.get("Package", ""), meta.get("Version", ""), meta.get("Architecture", "all")


def _prior_packages_shas(prior_root, suite, component, arch):
    """{(pkg, version, pkg_arch): sha256} recorded in an existing Packages index (if present)."""
    out = {}
    idx = os.path.join(prior_root, "dists", suite, component, "binary-" + arch, "Packages")
    if not os.path.isfile(idx):
        return out
    with open(idx, encoding="utf-8", errors="replace") as f:
        text = f.read()
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        fields = debs.control(block)
        pkg = fields.get("Package", "")
        ver = fields.get("Version", "")
        parch = fields.get("Architecture", "all")
        sha = fields.get("SHA256", "").lower()
        if pkg and ver and sha:
            out[(pkg, ver, parch)] = sha
    return out


def _collect_pool_debs(root_dir):
    out = []
    if not root_dir or not os.path.isdir(root_dir):
        return out
    for d, dirs, files in os.walk(root_dir):
        dirs.sort()
        for n in sorted(files):
            if n.endswith(".deb"):
                out.append(os.path.join(d, n))
    return out


def build_apt_repo(debs_dir, out_apt_dir, suite="resolute", component="main", arch="amd64",
                   gnupg_home=None, sign=True, valid_days=90, exclude=None,
                   retain_from=None, retain_versions=3):
    """Build a complete structured & signed APT repository (pool/ + dists/<suite>/...), retaining
    up to RETAIN_VERSIONS versions (default 3) per (package, arch) from RETAIN_FROM (defaults to
    OUT_APT_DIR) and refusing to reuse an identical (package, version) with a different SHA-256."""
    deb_paths = sorted(
        os.path.join(debs_dir, n) for n in os.listdir(debs_dir) if n.endswith(".deb")
    )
    if not deb_paths:
        raise runner.BuildError("no .deb packages in %s to publish to apt repo" % debs_dir)
    exclude_set = set(exclude or ())
    retain_versions = max(1, int(retain_versions))
    prior_root = out_apt_dir if retain_from is None else retain_from
    prior_index_shas = _prior_packages_shas(prior_root, suite, component, arch) if prior_root else {}
    prior_pool = os.path.join(prior_root, "pool") if prior_root else None
    prior_debs = _collect_pool_debs(prior_pool if (prior_pool and os.path.isdir(prior_pool)) else prior_root)

    new_by_pkg = {}     # (pkg, pkg_arch) -> {ver: (src_deb, sha256)}
    for src_deb in deb_paths:
        bn = os.path.basename(src_deb)
        pkg_probe = bn.split("_", 1)[0]
        if pkg_probe in exclude_set:
            continue
        pkg, ver, pkg_arch = _deb_meta(src_deb)
        if pkg in exclude_set:
            continue
        if pkg_arch not in (arch, "all"):
            continue
        sha = _sha256_file(src_deb)
        prior_sha = prior_index_shas.get((pkg, ver, pkg_arch))
        if prior_sha and prior_sha != sha:
            raise runner.BuildError(
                "apt repo: refusing to reuse %s %s (%s) with different SHA-256 (%s != %s)"
                % (pkg, ver, pkg_arch, sha, prior_sha)
            )
        vers = new_by_pkg.setdefault((pkg, pkg_arch), {})
        if ver in vers:
            if vers[ver][1] != sha:
                raise runner.BuildError(
                    "apt repo: refusing to reuse %s %s (%s) with different SHA-256"
                    % (pkg, ver, pkg_arch)
                )
            continue
        vers[ver] = (src_deb, sha)

    prior_by_pkg = {}   # (pkg, pkg_arch) -> {ver: (src_deb, sha256)}
    for pdeb in prior_debs:
        bn = os.path.basename(pdeb)
        pkg_probe = bn.split("_", 1)[0]
        if pkg_probe in exclude_set:
            continue
        pkg, ver, pkg_arch = _deb_meta(pdeb)
        if pkg in exclude_set or pkg_arch not in (arch, "all"):
            continue
        sha = _sha256_file(pdeb)
        prior_idx_sha = prior_index_shas.get((pkg, ver, pkg_arch))
        if prior_index_shas:
            if prior_idx_sha is None:
                continue
            if prior_idx_sha != sha:
                raise runner.BuildError(
                    "apt repo: retained %s %s (%s) pool SHA-256 mismatch against Packages index (%s != %s)"
                    % (pkg, ver, pkg_arch, sha, prior_idx_sha)
                )
        new_entry = new_by_pkg.get((pkg, pkg_arch), {}).get(ver)
        if new_entry is not None:
            if new_entry[1] != sha:
                raise runner.BuildError(
                    "apt repo: refusing to reuse %s %s (%s) with different SHA-256 (%s != %s)"
                    % (pkg, ver, pkg_arch, new_entry[1], sha)
                )
            continue
        prior_by_pkg.setdefault((pkg, pkg_arch), {}).setdefault(ver, (pdeb, sha))

    tmp_dir = out_apt_dir + ".new"
    runner.remove_tree(tmp_dir)
    binary_dir = os.path.join(tmp_dir, "dists", suite, component, "binary-" + arch)
    os.makedirs(binary_dir, exist_ok=True)
    stanzas = []
    ver_key = functools.cmp_to_key(_cmp_deb_version)
    all_keys = sorted(set(new_by_pkg) | set(prior_by_pkg))
    for pkg, pkg_arch in all_keys:
        new_vers = new_by_pkg.get((pkg, pkg_arch), {})
        old_vers = prior_by_pkg.get((pkg, pkg_arch), {})
        if not new_vers:
            continue
        keep = [(v, new_vers[v][0]) for v in sorted(new_vers, key=ver_key, reverse=True)]
        slots = max(0, retain_versions - len(keep))
        for v in sorted(old_vers, key=ver_key, reverse=True)[:slots]:
            keep.append((v, old_vers[v][0]))
        for ver, src_deb in keep:
            bn = os.path.basename(src_deb)
            rel = os.path.join("pool", component, _pool_prefix(pkg), pkg, bn).replace(os.sep, "/")
            dst_deb = os.path.join(tmp_dir, rel)
            os.makedirs(os.path.dirname(dst_deb), exist_ok=True)
            shutil.copyfile(src_deb, dst_deb)
            os.chmod(dst_deb, 0o644)
            stanza, _ = _apt_stanza(dst_deb, rel)
            stanzas.append((pkg, ver_key(ver), bn, stanza))
    if not stanzas:
        raise runner.BuildError("no eligible .deb packages for %s in %s" % (arch, debs_dir))
    raw_pkg = ("\n".join(s for _p, _vk, _bn, s in sorted(stanzas))).encode("utf-8")
    with open(os.path.join(binary_dir, "Packages"), "wb") as f:
        f.write(raw_pkg)
    import io
    gz_io = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=gz_io, compresslevel=9, mtime=0) as g:
        g.write(raw_pkg)
    with open(os.path.join(binary_dir, "Packages.gz"), "wb") as f:
        f.write(gz_io.getvalue())
    with open(os.path.join(binary_dir, "Packages.xz"), "wb") as f:
        f.write(lzma.compress(raw_pkg))
    with open(os.path.join(binary_dir, "Release"), "w", encoding="utf-8") as f:
        f.write("Origin: NFUA OS\nLabel: NFUA OS\nArchive: %s\nArchitecture: %s\nComponent: %s\n"
                % (suite, arch, component))
    for fn in ("Packages", "Packages.gz", "Packages.xz", "Release"):
        os.chmod(os.path.join(binary_dir, fn), 0o644)

    suite_dir = os.path.join(tmp_dir, "dists", suite)
    now = debs.epoch()
    if abs(time.time() - now) > 30 * 86400:
        now = int(time.time())
    date_s = email.utils.formatdate(now, usegmt=True).removesuffix("GMT") + "UTC"
    valid_s = email.utils.formatdate(now + int(valid_days) * 86400, usegmt=True).removesuffix("GMT") + "UTC"
    rel_files = []
    for d, dirs, files in os.walk(suite_dir):
        dirs.sort()
        for n in sorted(files):
            fp = os.path.join(d, n)
            rpath = os.path.relpath(fp, suite_dir).replace(os.sep, "/")
            with open(fp, "rb") as fh:
                data = fh.read()
            rel_files.append((rpath, len(data), hashlib.md5(data).hexdigest(),
                              hashlib.sha1(data).hexdigest(), hashlib.sha256(data).hexdigest()))
    rel_lines = [
        "Origin: NFUA OS",
        "Label: NFUA OS",
        "Suite: %s" % suite,
        "Codename: %s" % suite,
        "Date: %s" % date_s,
        "Valid-Until: %s" % valid_s,
        "Architectures: %s" % arch,
        "Components: %s" % component,
        "Description: NFUA OS Official Package Repository",
        "MD5Sum:",
    ]
    rel_lines += [" %s %16d %s" % (md5, sz, rp) for rp, sz, md5, _s1, _s2 in rel_files]
    rel_lines.append("SHA1:")
    rel_lines += [" %s %16d %s" % (s1, sz, rp) for rp, sz, _m, s1, _s2 in rel_files]
    rel_lines.append("SHA256:")
    rel_lines += [" %s %16d %s" % (s2, sz, rp) for rp, sz, _m, _s1, s2 in rel_files]
    rel_path = os.path.join(suite_dir, "Release")
    with open(rel_path, "w", encoding="utf-8") as f:
        f.write("\n".join(rel_lines) + "\n")
    os.chmod(rel_path, 0o644)
    if sign:
        sign_apt_repo(suite_dir, gnupg_home=gnupg_home)
    runner.remove_tree(out_apt_dir)
    os.makedirs(os.path.dirname(os.path.abspath(out_apt_dir)), exist_ok=True)
    os.replace(tmp_dir, out_apt_dir)
    return out_apt_dir
