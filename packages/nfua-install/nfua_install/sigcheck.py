"""A maker's signature inside a package file (dpkg-sig style: an extra `_gpgbuilder` member holding a clearsigned
list of the other members with their md5, sha1 and size). Zoom signs its .deb this way.

verify(path, key_bytes, fingerprint) checks, in a throwaway GnuPG home (never the user's keyring):
  - the downloaded key file holds the key with the fingerprint pinned in the catalogue (from the maker's page);
  - the `_gpgbuilder` message is signed by exactly that key (gpg VALIDSIG);
  - every other member of the package is listed there with matching md5, sha1 and size, and nothing is missing.
Raises Bad with a plain sentence on any failure. Standard library + the gpg command only."""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile


class Bad(Exception):
    pass


def ar_members(path):
    """[(name, bytes)] of an ar archive (a .deb), read without the ar command."""
    out = []
    with open(path, "rb") as f:
        if f.read(8) != b"!<arch>\n":
            raise Bad("the file is not a package archive")
        while True:
            head = f.read(60)
            if not head:
                break
            if len(head) < 60 or head[58:60] != b"`\n":
                raise Bad("the package archive is damaged")
            name = head[:16].decode("ascii", "replace").strip().rstrip("/")
            try:
                size = int(head[48:58].decode("ascii").strip())
            except ValueError:
                raise Bad("the package archive is damaged")
            data = f.read(size)
            if len(data) != size:
                raise Bad("the package archive is cut short")
            if size % 2:
                f.read(1)
            out.append((name, data))
    return out


def signed_text(clear):
    """The text between the clearsign header and the signature (dash-escaping undone); one block only."""
    if clear.count("-----BEGIN PGP SIGNED MESSAGE-----") != 1:
        raise Bad("the signature block is not a single signed message")
    body = clear.split("-----BEGIN PGP SIGNED MESSAGE-----", 1)[1]
    head, sep, rest = body.partition("\n\n")
    if not sep or "-----BEGIN PGP SIGNATURE-----" not in rest:
        raise Bad("the signature block is damaged")
    text = rest.split("-----BEGIN PGP SIGNATURE-----", 1)[0]
    return "\n".join(l[2:] if l.startswith("- ") else l for l in text.splitlines())


def listed_files(text):
    """{name: (md5, sha1, size)} from the signed text's Files: section."""
    files = {}
    on = False
    for line in text.splitlines():
        if re.match(r"^Files:\s*$", line):
            on = True
            continue
        if on:
            m = re.match(r"^\s+([0-9a-f]{32})\s+([0-9a-f]{40})\s+([0-9]+)\s+(\S+)\s*$", line)
            if m:
                files[m.group(4)] = (m.group(1), m.group(2), int(m.group(3)))
            elif line.strip():
                on = False
    return files


def _gpg(home, args, data=None):
    try:
        r = subprocess.run(["gpg", "--homedir", home, "--batch", "--no-tty", "--no-autostart"] + args,
                           input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C"})
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    except FileNotFoundError:
        raise Bad("gpg is not installed, so the maker's signature cannot be checked")
    except subprocess.TimeoutExpired:
        raise Bad("gpg did not answer in time")


def verify(path, key_bytes, fingerprint):
    want = re.sub(r"\s+", "", fingerprint).upper()
    members = ar_members(path)
    sigs = [d for n, d in members if n == "_gpgbuilder"]
    if len(sigs) != 1:
        raise Bad("the package carries no maker's signature" if not sigs else "the package carries two signatures")
    clear = sigs[0].decode("utf-8", "replace")
    home = tempfile.mkdtemp(prefix="nfua-install-gpg-")
    try:
        os.chmod(home, 0o700)
        rc, _o, err = _gpg(home, ["--import"], key_bytes)
        if rc != 0:
            raise Bad("the maker's key could not be read")
        _rc, out, _e = _gpg(home, ["--with-colons", "--fingerprint", "--list-keys"])
        fprs = [l.split(":")[9] for l in out.splitlines() if l.startswith("fpr:")]
        if want not in fprs:
            raise Bad("the key file does not hold the maker's key with the published fingerprint")
        sig = os.path.join(home, "builder.asc")
        with open(sig, "w", encoding="utf-8") as f:
            f.write(clear)
        _rc, status, _e = _gpg(home, ["--status-fd", "1", "--verify", sig])
        ok = False
        for line in status.splitlines():
            p = line.split()
            if len(p) >= 3 and p[0] == "[GNUPG:]" and p[1] == "VALIDSIG" and want in (p[2], p[-1]):
                ok = True
        if not ok:
            raise Bad("the package is not signed by the maker's key")
    finally:
        try:
            subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            pass
        shutil.rmtree(home, ignore_errors=True)
    files = listed_files(signed_text(clear))
    others = {n: d for n, d in members if n != "_gpgbuilder"}
    if set(files) != set(others):
        raise Bad("the signature does not cover exactly the package's parts")
    for n, d in others.items():
        md5, sha1, size = files[n]
        if (hashlib.md5(d).hexdigest(), hashlib.sha1(d).hexdigest(), len(d)) != (md5, sha1, size):
            raise Bad("a part of the package (%s) was changed after it was signed" % n)
    return True
