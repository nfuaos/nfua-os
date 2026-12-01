"""Components & Extras: optional NFUA OS parts and bundles (catalog/extras.json).

A component is a list of steps:
    apt     distribution packages: one apt job through the root helper, with the usual plan and confirmation
    module  an NFUA program's own installer, `python3 <its folder>/install.py` (user space); undo `--undo`
    script  a script from an NFUA program folder (`bash <folder>/<script>`, shown before it runs); its own
            `--status` says whether it is installed, `--undo` removes it
A bundle lists components and `apt:<package>` parts, plus a short guide. Programs are found through
nfua_common.apps (their NEW names), never by a written folder."""

import json
import os
import subprocess

from nfua_common import paths

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FILE = os.path.join(REPO, "catalog", "extras.json")
SELF = "nfua-install"
GAMECAPTURE_SO = "/usr/lib/x86_64-linux-gnu/obs-plugins/linux-gamecapture.so"


def _root_prefix():
    return paths.test_env("NFUA_INSTALL_ROOT").rstrip("/")


def is_packaged():
    """True when running from a packaged distro install rather than a dev git checkout."""
    ov = paths.test_env("NFUA_INSTALL_PACKAGED")
    if ov == "1":
        return True
    if ov == "0":
        return False
    if REPO.startswith("/usr/lib/nfua/"):
        return True
    return not os.path.isfile(os.path.join(REPO, "install.py"))


def _step_package(step):
    """APT package name backing a step (explicit `package` or a module step's own name)."""
    if step.get("package"):
        return step["package"]
    if step.get("kind") == "module":
        return step.get("module")
    return None


def _apt_available(pkgs, avail=None):
    if avail is not None:
        return avail
    names = sorted({p for p in pkgs if p})
    if not names:
        return {}
    try:
        from nfua_install import aptread
        return aptread.show(names)
    except Exception:
        return {}


def _flatpak_available(appid):
    if not appid:
        return False
    try:
        from nfua_install import flatpak
        return flatpak.available() and flatpak.has_flathub()
    except Exception:
        return False


def _step_local_ready(step):
    """(ok, why) for running a module or script step locally from a dev tree."""
    argv, why = step_argv(step)
    if not argv:
        return False, why
    if step.get("ready"):
        ok_ready, ready_msg = _ready(step, argv, why)
        if not ok_ready:
            return False, step.get("not_ready") or ready_msg or "not ready"
    return True, ""


def _component_supported_packaged(c, inst, avail):
    """True on packaged installs when every module/script step is installed, APT/Flatpak-backed, or local."""
    for s in c.get("steps", []):
        if s["kind"] not in ("module", "script"):
            continue
        if step_done(s, inst):
            continue
        pkg = _step_package(s)
        if pkg and pkg in avail:
            continue
        if s.get("flatpak") and _flatpak_available(s["flatpak"]):
            continue
        if _step_local_ready(s)[0]:
            continue
        return False
    return True


def filter_packaged(data, inst=None, avail=None):
    """Return DATA filtered for a packaged distro install (drops unavailable dev-only module/script items)."""
    if inst is None:
        try:
            from nfua_install import aptread
            inst = aptread.installed()
        except Exception:
            inst = {}
    pkg_cands = [_step_package(s) for c in data.get("components", []) for s in c.get("steps", [])
                 if s.get("kind") in ("module", "script")]
    avail = _apt_available(pkg_cands, avail)
    comps = [c for c in data.get("components", []) if _component_supported_packaged(c, inst, avail)]
    kept = {c["id"] for c in comps}
    while True:
        nxt = [c for c in comps if all(r in kept for r in c.get("requires", []))]
        if len(nxt) == len(comps):
            break
        comps = nxt
        kept = {c["id"] for c in comps}
    bundles = []
    for b in data.get("bundles", []):
        parts = [p for p in b.get("parts", []) if p.startswith("apt:") or p in kept]
        if parts:
            bundles.append(dict(b, parts=parts))
    out = dict(data)
    out["components"] = comps
    out["bundles"] = bundles
    return out


def load(path=None, packaged=None, inst=None, avail=None):
    with open(path or paths.test_env("NFUA_INSTALL_EXTRAS") or FILE, encoding="utf-8") as f:
        data = json.load(f)
    if is_packaged() if packaged is None else packaged:
        return filter_packaged(data, inst=inst, avail=avail)
    return data


def folder(module):
    if module == SELF:
        return REPO
    try:
        from nfua_common import apps
        return apps.folder(module)
    except Exception:
        return None


def command(module):
    try:
        from nfua_common import apps
        return apps.command(module)
    except Exception:
        return None


def _env():
    try:
        from nfua_common import scale
        return scale.child_env()
    except Exception:
        from nfua_common import automation
        return {k: v for k, v in os.environ.items() if not automation.is_marker(k)}


def step_argv(step, undo=False):
    """(argv, cwd) of a module or script step, or (None, why)."""
    d = folder(step.get("module", ""))
    if not d:
        return None, "%s is not on this PC" % step.get("module")
    if step["kind"] == "module":
        p = os.path.join(d, "install.py")
        if not os.path.isfile(p):
            return None, "%s has no installer" % step["module"]
        return ["/usr/bin/python3", p] + (["--undo"] if undo else []), d
    if step["kind"] == "script":
        p = os.path.realpath(os.path.join(d, step["script"]))
        if not p.startswith(os.path.realpath(d) + os.sep) or not os.path.isfile(p):
            return None, "%s is missing in %s" % (step["script"], step["module"])
        return ["/bin/bash", p] + (["--undo"] if undo else []), d
    return None, "unknown step kind %s" % step["kind"]


def step_done(step, inst):
    """True / False: is this step's part on the PC now (apt: every package installed; module: its .deb
    package is installed or its command exists in /usr/bin / PATH; script: package / .so / `--status` exits 0)."""
    if step["kind"] == "apt":
        return all(p in inst for p in step["packages"])
    if step["kind"] == "module":
        mod = step["module"]
        pkg = step.get("package")
        return mod in inst or (bool(pkg) and pkg in inst) or command(mod) is not None
    if step["kind"] == "script":
        pkg = step.get("package")
        if pkg and pkg in inst:
            return True
        if pkg == "linux-gamecapture" and os.path.isfile(_root_prefix() + GAMECAPTURE_SO):
            return True
        argv, cwd = step_argv(step)
        if not argv:
            return False
        try:
            return subprocess.run(argv + ["--status"], cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  stdin=subprocess.DEVNULL, timeout=20, env=_env()).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def _ready(step, argv, cwd):
    try:
        r = subprocess.run(argv + [step["ready"]], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           stdin=subprocess.DEVNULL, text=True, timeout=20, env=_env())
        lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
        return r.returncode == 0, (lines[-1] if lines else "")
    except (OSError, subprocess.SubprocessError):
        return False, ""


def components(data=None):
    data = data or load()
    return {c["id"]: c for c in data["components"]}


def expand(ids, data=None):
    """The ordered parts of the chosen component / bundle ids: components first by their `requires`, then
    `apt:` parts. Returns (component list, extra apt packages)."""
    data = data or load()
    comps = components(data)
    bundles = {b["id"]: b for b in data.get("bundles", [])}
    order, extra = [], []

    def add(cid):
        if cid.startswith("apt:"):
            if cid[4:] not in extra:
                extra.append(cid[4:])
            return
        if cid in bundles:
            for p in bundles[cid]["parts"]:
                add(p)
            return
        c = comps.get(cid)
        if c is None:
            raise ValueError("unknown component %s" % cid)
        for r in c.get("requires", []):
            add(r)
        if c not in order:
            order.append(c)
    for i in ids:
        add(i)
    return order, extra


def state(c, inst, avail=None):
    """("installed" | "partly" | "not installed" | "not available", detail)."""
    done = [step_done(s, inst) for s in c["steps"]]
    if all(done):
        return "installed", ""
    for s, is_done in zip(c["steps"], done):
        if is_done:
            continue
        if s["kind"] in ("module", "script"):
            ok_local, why = _step_local_ready(s)
            if not ok_local:
                pkg = _step_package(s)
                if pkg and pkg in _apt_available([pkg], avail):
                    continue
                return "not available", why
    if any(done):
        missing = [s.get("module") or ", ".join(s.get("packages", [])) for s, d in zip(c["steps"], done) if not d]
        return "partly", "missing: " + "; ".join(missing)
    return "not installed", ""


def plan(ids, inst, data=None, avail=None):
    """What installing `ids` does now: {"apt": [packages not installed], "steps": [{"name", "argv", "cwd"}],
    "unavailable": [why...], "already": [names]}."""
    order, extra = expand(ids, data)
    apt, steps, unavailable, already = [], [], [], []
    pkg_cands = [_step_package(s) for c in order for s in c["steps"] if s["kind"] in ("module", "script")]
    avail = _apt_available(pkg_cands, avail)
    for p in extra:
        if p not in inst and p not in apt:
            apt.append(p)
    for c in order:
        st, why = state(c, inst, avail=avail)
        if st == "not available":
            unavailable.append("%s: %s" % (c["name"], why))
            continue
        if st == "installed":
            already.append(c["name"])
            continue
        for s in c["steps"]:
            if step_done(s, inst):
                continue
            if s["kind"] == "apt":
                apt += [p for p in s["packages"] if p not in inst and p not in apt]
            elif _step_local_ready(s)[0]:
                argv, cwd = step_argv(s)
                steps.append({"name": c["name"], "argv": argv, "cwd": cwd})
            else:
                pkg = _step_package(s)
                if pkg and pkg not in inst and pkg not in apt:
                    apt.append(pkg)
    return {"apt": apt, "steps": steps, "unavailable": unavailable, "already": already}


def run_step(step, on_line=None, timeout=3600):
    """Run one user-space step (as the user, the session's environment); returns its exit code."""
    p = subprocess.Popen(step["argv"], cwd=step["cwd"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=_env())
    for line in p.stdout:
        if on_line:
            on_line(line.rstrip("\n"))
    try:
        return p.wait(timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        return 124


def undo_steps(cid, data=None, inst=None):
    """The undo commands of a component's module / script steps (apt packages stay: the window says so)."""
    c = components(data or load())[cid]
    out = []
    for s in reversed(c["steps"]):
        if s["kind"] in ("module", "script"):
            if inst is not None and s.get("package") and s["package"] in inst:
                continue
            if inst is not None and s["kind"] == "module" and s.get("module") in inst:
                continue
            argv, cwd = step_argv(s, undo=True)
            if argv:
                out.append({"name": c["name"], "argv": argv, "cwd": cwd})
    return out
