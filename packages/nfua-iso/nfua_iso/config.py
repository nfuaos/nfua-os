"""Variant files (config/variants/*.toml) and package lists (config/packages/*.list)."""
import os
import re
import tomllib

from . import paths

NAME_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]*$")


class ConfigError(Exception):
    pass


def variant(name):
    path = os.path.join(paths.CONFIG, "variants", name + ".toml")
    try:
        with open(path, "rb") as f:
            v = tomllib.load(f)
    except FileNotFoundError:
        raise ConfigError("no variant %r (config/variants/%s.toml)" % (name, name))
    v["variant"] = name
    for key in ("name", "title", "version", "suite", "snapshot", "mirror", "components", "pockets",
                "lists"):
        if key not in v:
            raise ConfigError("%s: missing %r" % (path, key))
    return v


def package_list(name, folder="packages"):
    """The package names of one list file (comments and blank lines dropped)."""
    path = os.path.join(paths.CONFIG, folder, name + ".list")
    out = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            if not NAME_RX.match(line):
                raise ConfigError("%s:%d: not a package name: %r" % (path, n, line))
            out.append(line)
    return out


def packages(v):
    """All packages of variant V, in list order."""
    out = []
    for n in v["lists"]:
        for p in package_list(n):
            if p not in out:
                out.append(p)
    never = set(package_list("never"))
    bad = sorted(set(out) & never)
    if bad:
        raise ConfigError("packages on the never list: %s" % ", ".join(bad))
    return out


def mirror_base(v):
    return v["mirror"].format(snapshot=v["snapshot"])


def mirror_lines(v):
    comps = " ".join(v["components"])
    return ["deb [signed-by=%s] %s %s%s %s" % (paths.ARCHIVE_KEYRING, mirror_base(v), v["suite"], p, comps)
            for p in v["pockets"]]


def iso_name(v):
    return "%s-%s-amd64.iso" % (v["name"], v["version"])
