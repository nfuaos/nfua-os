"""Applies the own key -> key remaps to the X server, keeping everything already set.

The rules names in use (`setxkbmap -query`: rules, model, layouts, variants and EVERY option,
e.g. caps:menu, compose:menu) are read first; `setxkbmap -print` with exactly those names gives
the keymap description, our symbols are added on top of each layout group, and `xkbcomp` loads
it. Nothing else is changed: the root's rules names stay as they were, so the login's keyboard
setup, the layout switch helper and every reader still see the same options. Without remaps the
plain keymap of the same names is loaded again (that is the reset)."""
import os
import re
import shutil
import subprocess

from . import store, xkb

PROGRAM = "nfua-keybinder"


def _run(argv, stdin=None, timeout=15):
    try:
        return subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise store.WriteError("%s failed: %s" % (argv[0], e)) from None


def names_args(spec):
    a = ["-rules", spec.rules, "-model", spec.model, "-layout", spec.layout]
    if spec.variant:
        a += ["-variant", spec.variant]
    a += ["-option", ""]
    for o in spec.option_list:
        a += ["-option", o]
    return a


def current_spec(display):
    old = os.environ.pop(xkb.ENV_SPEC, None)        # the live server, never a stand-in text
    try:
        s = xkb.query_names(display)
    finally:
        if old is not None:
            os.environ[xkb.ENV_SPEC] = old
    if s.origin != "display":
        raise store.WriteError("cannot read the keyboard map of display %r" % display)
    return s


def with_remaps(description, groups):
    """Adds `+nfua-keybinder(remaps):G` for every layout group to the symbols include."""
    extra = "".join("+%s(remaps):%d" % (PROGRAM, g) for g in range(1, groups + 1))
    new, n = re.subn(r'(xkb_symbols\s*\{\s*include\s*")([^"]*)(")', lambda m: m.group(1) + m.group(2) + extra + m.group(3),
                     description, count=1)
    if n != 1:
        raise store.WriteError("unexpected keymap description (no symbols include)")
    return new


def apply(display=None, remaps=None):
    """Load the keymap of the current names plus REMAPS (default: the saved ones). Returns the
    spec it kept."""
    display = display or os.environ.get("DISPLAY")
    if not display:
        raise store.WriteError("no X display")
    remaps = store.read_remaps() if remaps is None else remaps
    spec = current_spec(display)
    if not remaps:
        r = _run(["setxkbmap", "-display", display] + names_args(spec))
        if r.returncode != 0:
            raise store.WriteError("setxkbmap: %s" % r.stderr.strip())
        return spec
    store.write_remaps(remaps)
    r = _run(["setxkbmap", "-display", display] + names_args(spec) + ["-print"])
    if r.returncode != 0:
        raise store.WriteError("setxkbmap -print: %s" % r.stderr.strip())
    desc = with_remaps(r.stdout, max(1, len(spec.layouts)))
    exe = shutil.which("xkbcomp")
    if not exe:
        raise store.WriteError("xkbcomp is not installed")
    r = _run([exe, "-w", "0", "-I" + store.symbols_dir(), "-", display], stdin=desc)
    if r.returncode != 0:
        raise store.WriteError("xkbcomp: %s" % (r.stderr.strip() or r.stdout.strip()))
    return spec


def live_symbols(display):
    """{key name: [keysyms of group 1]} of the keymap loaded in the X server now (read only)."""
    r = _run(["xkbcomp", "-xkb", display, "-"])
    if r.returncode != 0:
        return {}
    out = {}
    for m in re.finditer(r"key\s+<([A-Z0-9+\-]+)>\s*\{(.*?)\};", r.stdout, re.S):
        body = m.group(2)
        g = re.search(r"symbols\[Group1\]\s*=\s*\[([^\]]*)\]", body) or re.search(r"\[([^\]]*)\]", body)
        if g:
            out[m.group(1)] = [s.strip() for s in g.group(1).split(",") if s.strip()]
    return out


def remaps_live(display, remaps=None):
    """[(key, wanted, live)] of remaps that are NOT in the server's keymap now."""
    remaps = store.read_remaps() if remaps is None else remaps
    live = live_symbols(display)
    return [(k, v, live.get(k)) for k, v in sorted(remaps.items()) if not live.get(k) or live[k][0] != v]
