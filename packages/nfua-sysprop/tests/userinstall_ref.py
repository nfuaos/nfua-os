"""The user install before and after the package mode (NFUA OS M3, plan 3.1 step 2): the same exit codes,
output and files, run in a throwaway HOME and a fake root (no sudo; stand-in sudo / systemctl / busctl /
dbus-send / update-grub that only log and fail), with an environment built from nothing.

    collect(root, base, scenario, fake_root_var)   -> {"rows": [[args, rc, stdout+stderr]], "files": {...}}

BASE's result is stored in tests/data/user-install-<base>.json (the harness runs an export without git
history); where git has BASE it is run again from `git archive` and must equal the file. Standard library only.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

TRAPS = ("sudo", "pkexec", "systemctl", "busctl", "dbus-send", "update-grub", "grub-mkconfig")
TIME_RE = re.compile(rb"\d{4}-?\d{2}-?\d{2}[-T ]?\d{2}[-:]?\d{2}[-:]?\d{2}(?:-\d+(?![A-Za-z0-9_]))?")
TIME_KEYS = ("time", "installed", "date", "when", "stamp")
RAND_RE = re.compile(rb"<time>-[A-Za-z0-9_]{8}\b")          # mkdtemp's random suffix after a time stamp
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
HEX64_RE = re.compile(rb"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")   # a sha256 (before the time pattern sees its digits)


def scratch_dir(prefix):
    base = os.environ.get("XDG_CACHE_HOME")
    return tempfile.mkdtemp(prefix=prefix, dir=base if base and os.path.isdir(base) else None)


def base_available(root, base):
    return subprocess.run(["git", "-C", root, "cat-file", "-e", base + "^{commit}"], capture_output=True).returncode == 0


def _norm(data, subs):
    for a, b in subs:
        data = data.replace(a.encode(), b.encode())
    return RAND_RE.sub(b"<time>-<rand>", TIME_RE.sub(b"<time>", HEX64_RE.sub(b"<sha256>", data)))


def _drop_times(v):
    if isinstance(v, dict):
        return {k: ("<time>" if any(t in k.lower() for t in TIME_KEYS) else _drop_times(x)) for k, x in v.items()}
    if isinstance(v, list):
        return [_drop_times(x) for x in v]
    if isinstance(v, str) and SHA_RE.match(v):
        return "<sha256>"         # a recorded hash of a file whose text names the throwaway folder (checked as a file)
    return v


def fingerprint(top, subs):
    """{relative path: sha256 of the normalised bytes (JSON: times dropped), mode} of every file / link under TOP."""
    out = {}
    if not os.path.isdir(top):
        return out
    for d, dirs, names in os.walk(top):
        for n in sorted(names) + sorted(x for x in dirs if os.path.islink(os.path.join(d, x))):
            p = os.path.join(d, n)
            rel = _norm(os.path.relpath(p, top).encode(), ()).decode()
            if os.path.islink(p):
                out[rel] = "link -> " + _norm(os.readlink(p).encode(), subs).decode("utf-8", "replace")
                continue
            with open(p, "rb") as f:
                data = f.read()
            if n.endswith(".json"):
                try:
                    data = json.dumps(_drop_times(json.loads(_norm(data, subs))), sort_keys=True).encode()
                except ValueError:
                    data = _norm(data, subs)
            else:
                data = _norm(data, subs)
            out[rel] = "%s %o" % (hashlib.sha256(data).hexdigest()[:16], os.lstat(p).st_mode & 0o7777)
    return dict(sorted(out.items()))


def collect(root, base, scenario, fake_root_var, kind, app, extra_env=None, ignore=("__pycache__", ".git", "shots"),
            home_seed=None):
    """Run SCENARIO (a list of argument lists; the string "SNAP" takes a fingerprint of HOME and the fake
    root at that point) with BASE's tree (KIND "base": from git) or this tree ("tree") copied to the same
    throwaway folder name, so the output is comparable."""
    top = scratch_dir("nfua-userinst-")
    try:
        d = os.path.join(top, "apps", app)
        if kind == "base":
            os.makedirs(d)
            arc = subprocess.run(["git", "-C", root, "archive", base], capture_output=True, check=True).stdout
            subprocess.run(["tar", "-x", "-C", d], input=arc, check=True)
        else:
            shutil.copytree(root, d, ignore=shutil.ignore_patterns(*ignore))
        home, fake, rt, trap = (os.path.join(top, x) for x in ("home", "fakeroot", "rt", "trap"))
        for x in (home, fake, trap):
            os.makedirs(x)
        os.makedirs(rt, mode=0o700)
        if home_seed:
            home_seed(home)
        log = os.path.join(top, "trap.log")
        for n in TRAPS:
            with open(os.path.join(trap, n), "w") as f:
                f.write('#!/bin/sh\necho "%s $*" >> "%s"\nexit 99\n' % (n, log))
            os.chmod(os.path.join(trap, n), 0o755)
        env = {"PATH": trap + ":/usr/bin:/bin", "HOME": home, "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": rt,
               "XDG_CONFIG_HOME": home + "/.config", "XDG_DATA_HOME": home + "/.local/share",
               "XDG_STATE_HOME": home + "/.local/state", "XDG_CACHE_HOME": home + "/.cache",
               "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""), "NFUA_HARNESS": "1", "QT_QPA_PLATFORM": "offscreen",
               "QT_NO_XDG_DESKTOP_PORTAL": "1", fake_root_var: fake,
               "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus"),
               "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=" + os.path.join(top, "no-bus")}
        env.update(extra_env or {})
        lib = os.environ.get("NFUA_COMMON", "")
        subs = [(os.path.dirname(d), "<apps>"), (fake, "<root>"), (home, "<home>"), (top, "<top>")]
        if lib:                      # the library's folder (the harness runs a copy of it): launchers name it
            subs = [(os.path.realpath(lib), "<lib>"), (lib, "<lib>")] + subs
        rows, snaps = [], []
        for args in scenario:
            if args == "SNAP":
                snaps.append({"home": fingerprint(home, subs), "root": fingerprint(fake, subs)})
                continue
            r = subprocess.run([sys.executable, "-B", os.path.join(d, "install.py")] + list(args), env=env,
                               capture_output=True, timeout=300, stdin=subprocess.DEVNULL)
            rows.append([list(args), r.returncode, _norm(r.stdout + r.stderr, subs).decode("utf-8", "replace")])
        traps = open(log).read() if os.path.exists(log) else ""
        return {"base": base, "rows": rows, "snapshots": snaps, "trap_calls": _norm(traps.encode(), subs).decode()}
    finally:
        real = os.path.realpath(top)
        if os.path.basename(real).startswith("nfua-userinst-"):
            shutil.rmtree(real, ignore_errors=True)


def compare(t, ref, now, base, changed=()):
    """Add the checks: every run's exit code and output and every snapshot equal BASE's. CHANGED: fake-root files
    (relative paths) whose content changed on purpose since BASE (a root helper module the user install copies
    from the repo): present in the same snapshots with the same mode, the content is the caller's check."""
    t.eq(len(now["rows"]), len(ref["rows"]), "user install: every reference run made")
    for (args, rc, out), (_a, rc2, out2) in zip(ref["rows"], now["rows"]):
        t.eq((rc2, out2), (rc, out), "user install `install.py %s`: same exit code and output as %s"
             % (" ".join(args), base), out2[-600:])
    t.eq(len(now["snapshots"]), len(ref["snapshots"]), "user install: every snapshot taken")
    for i, (a, b) in enumerate(zip(ref["snapshots"], now["snapshots"])):
        for part in ("home", "root"):
            diff = sorted(set(a[part].items()) ^ set(b[part].items()))
            if part == "root":
                same_place = [p for p in changed if p in a[part] and p in b[part]
                              and a[part][p].split()[-1] == b[part][p].split()[-1]]
                diff = [x for x in diff if x[0] not in same_place]
            t.eq(diff, [], "user install snapshot %d: the same files in the throwaway %s as %s (bytes, modes)"
                 % (i + 1, "HOME" if part == "home" else "fake root", base))
    t.eq(now["trap_calls"], ref["trap_calls"], "user install: the same stand-in root commands as %s" % base)


def record(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
