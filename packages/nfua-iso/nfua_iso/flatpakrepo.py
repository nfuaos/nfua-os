"""The Flatpak remote the image pre-enables (M-26, README 4.1): config/flatpak.toml names where its
.flatpakrepo file comes from, the repository address it must name and the pinned fingerprint of its
signing key. Hook 25-flatpak.sh downloads the file at build time and runs `check` (this file, standard
library only, run with python3 -I) before it goes to /etc/flatpak/remotes.d/ of the image, where
flatpak reads static system remotes; gate B checks the result again (`problems`).

    flatpakrepo.py source CONFIG            print "NAME ADDRESS" (remote name, download address)
    flatpakrepo.py check CONFIG IN OUT      validate IN, write it to OUT (exit 1 and why otherwise)
"""
import base64
import binascii
import hashlib
import os
import re
import sys
import tomllib

GROUP = "[Flatpak Repo]"
# the keys the published file carries (2026-11-27); flatpakrepo(5) has more (filters, collection ids,
# default branch) that change what the remote does: a new one stops the build until it is reviewed
KEYS = {"Title", "Url", "Homepage", "Comment", "Description", "Icon", "GPGKey"}
FPR_RX = re.compile(r"^[0-9A-F]{40}$")
MAX_SIZE = 64 * 1024


class RepoError(Exception):
    pass


def load(path):
    """{name, from, url, fingerprint} of config/flatpak.toml (RepoError when it is not usable)."""
    with open(path, "rb") as f:
        data = tomllib.load(f)
    r = data.get("remote")
    if not isinstance(r, dict):
        raise RepoError("%s: no [remote] table" % path)
    for k in ("name", "from", "url"):
        if not isinstance(r.get(k), str) or not r[k]:
            raise RepoError("%s: [remote] needs %s" % (path, k))
    if not re.match(r"^[a-z][a-z0-9-]*$", r["name"]):
        raise RepoError("%s: bad remote name %r" % (path, r["name"]))
    for k in ("from", "url"):
        if not re.match(r"^https://[A-Za-z0-9._~:/?#@!$&'()*+,;=%-]+$", r[k]):
            raise RepoError("%s: %s must be an https:// address without spaces" % (path, k))
    fpr = normal_fingerprint(r.get("fingerprint", ""))
    return {"name": r["name"], "from": r["from"], "url": r["url"], "fingerprint": fpr}


def normal_fingerprint(text):
    return re.sub(r"\s+", "", str(text or "")).upper()


def parse(text):
    """{key: value} of a .flatpakrepo file's text (RepoError on anything unexpected)."""
    out, group = {}, None
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("["):
            if group is not None or s != GROUP:
                raise RepoError("line %d: only one %s group is allowed" % (n, GROUP))
            group = s
            continue
        if group is None:
            raise RepoError("line %d: text before %s" % (n, GROUP))
        if "=" not in s:
            raise RepoError("line %d: not a key=value line" % n)
        k, v = s.split("=", 1)
        k, v = k.strip(), v.strip()
        if k not in KEYS:
            raise RepoError("line %d: key %r is not one of %s" % (n, k, ", ".join(sorted(KEYS))))
        if k in out:
            raise RepoError("line %d: key %s twice" % (n, k))
        out[k] = v
    if group is None:
        raise RepoError("no %s group" % GROUP)
    for k in ("Url", "GPGKey"):
        if not out.get(k):
            raise RepoError("no %s" % k)
    return out


def _packets(data):
    """(tag, body) of each OpenPGP packet in DATA (RFC 4880 section 4.2)."""
    i = 0
    while i < len(data):
        h = data[i]
        if not h & 0x80:
            raise RepoError("not an OpenPGP key (bad packet header)")
        if h & 0x40:                                   # new format
            tag = h & 0x3F
            i += 1
            if i >= len(data):
                raise RepoError("truncated key")
            o = data[i]
            if o < 192:
                n, i = o, i + 1
            elif o < 224:
                if i + 1 >= len(data):
                    raise RepoError("truncated key")
                n, i = ((o - 192) << 8) + data[i + 1] + 192, i + 2
            elif o == 255:
                n, i = int.from_bytes(data[i + 1:i + 5], "big"), i + 5
            else:
                raise RepoError("partial packet lengths are not used in keys")
        else:                                          # old format
            tag, lt = (h >> 2) & 0x0F, h & 0x03
            if lt == 3:
                raise RepoError("indeterminate packet length")
            size = (1, 2, 4)[lt]
            n, i = int.from_bytes(data[i + 1:i + 1 + size], "big"), i + 1 + size
        if i + n > len(data):
            raise RepoError("truncated key")
        yield tag, data[i:i + n]
        i += n


def fingerprint(gpgkey):
    """The v4 fingerprint (40 hex digits, upper case) of the primary key in a GPGKey= value
    (base64 of a binary OpenPGP public key)."""
    try:
        data = base64.b64decode(re.sub(r"\s+", "", gpgkey), validate=True)
    except (binascii.Error, ValueError):
        raise RepoError("GPGKey is not base64")
    for tag, body in _packets(data):
        if tag != 6:
            raise RepoError("the key does not start with a public key packet")
        if not body or body[0] != 4:
            raise RepoError("only version 4 keys are checked (version %s)" % (body[:1].hex() or "?"))
        return hashlib.sha1(b"\x99" + len(body).to_bytes(2, "big") + body).hexdigest().upper()
    raise RepoError("GPGKey is empty")


def problems(data, cfg):
    """[problem] of a .flatpakrepo file's bytes against the config (empty = the pinned remote)."""
    if len(data) > MAX_SIZE:
        return ["larger than %d bytes" % MAX_SIZE]
    try:
        fields = parse(data.decode("utf-8"))
        fpr = fingerprint(fields["GPGKey"])
    except UnicodeDecodeError:
        return ["not UTF-8 text"]
    except RepoError as e:
        return [str(e)]
    out = []
    if fields["Url"] != cfg["url"]:
        out.append("Url is %s, not %s" % (fields["Url"], cfg["url"]))
    if not FPR_RX.match(cfg["fingerprint"]):
        out.append("no signing key fingerprint pinned in config/flatpak.toml (this file's key: %s; check it "
                   "against the fingerprint the repository publishes, then pin it)" % fpr)
    elif fpr != cfg["fingerprint"]:
        out.append("signing key %s is not the pinned %s" % (fpr, cfg["fingerprint"]))
    return out


def main(argv):
    if len(argv) == 2 and argv[0] == "source":
        c = load(argv[1])
        print(c["name"], c["from"])
        return 0
    if len(argv) == 4 and argv[0] == "check":
        cfg = load(argv[1])
        with open(argv[2], "rb") as f:
            data = f.read(MAX_SIZE + 1)
        bad = problems(data, cfg)
        if bad:
            for b in bad:
                print("flatpakrepo: %s: %s" % (argv[2], b), file=sys.stderr)
            return 1
        tmp = argv[3] + ".part"
        with open(tmp, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, argv[3])
        print("flatpakrepo: remote %s (%s, key %s) -> %s" % (cfg["name"], cfg["url"], cfg["fingerprint"], argv[3]))
        return 0
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, RepoError, tomllib.TOMLDecodeError) as e:
        print("flatpakrepo: %s" % e, file=sys.stderr)
        sys.exit(1)
