"""The window manager's own keys (xfconf channel xfwm4), read and written with `xfconf-query`.

    get(ctx, prop)            the value (bool / int / str) or None when the key is not set
    put(ctx, prop, value)     set it (creates it with the right type when missing)
    reset(ctx, prop)          remove the key again (xfwm4 then uses its built-in default)

Tests point PATH at a stand-in `xfconf-query` inside their fence (fence.check_command refuses
the real one there). G-SYNC / VRR are never among these keys.
"""
import shutil

from nfua_presets import fence

CHANNEL = "xfwm4"
COMPOSITOR = "/general/use_compositing"
TYPES = {bool: "bool", int: "int", str: "string"}


def command(ctx):
    p = shutil.which("xfconf-query", path=ctx.env.get("PATH") or "/usr/bin:/bin")
    if p and fence.in_harness(ctx.env):
        try:
            fence.check_command(p, ctx.env)
        except fence.Refused:
            return None
    return p


def _parse(text):
    v = text.strip()
    if v in ("true", "false"):
        return v == "true"
    try:
        return int(v)
    except ValueError:
        return v


def get(ctx, prop):
    cmd = command(ctx)
    if not cmd:
        return None
    rc, out, _err = ctx.run([cmd, "-c", CHANNEL, "-p", prop], timeout=10)
    return _parse(out) if rc == 0 else None


def put(ctx, prop, value):
    cmd = command(ctx)
    if not cmd:
        return False, "xfconf-query is not installed"
    if isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = str(value)
    rc, out, err = ctx.run([cmd, "-c", CHANNEL, "-p", prop, "-n", "-t", TYPES[type(value)], "-s", text], timeout=10)
    return rc == 0, (err or out).strip()[-200:]


def reset(ctx, prop):
    cmd = command(ctx)
    if not cmd:
        return False, "xfconf-query is not installed"
    rc, out, err = ctx.run([cmd, "-c", CHANNEL, "-p", prop, "-r"], timeout=10)
    return rc == 0, (err or out).strip()[-200:]


# ---- the compositor ---------------------------------------------------------------------------
def compositor_now(ctx):
    """True / False; a key that is not set counts as on (xfwm4's own default)."""
    if not command(ctx):
        return None
    v = get(ctx, COMPOSITOR)
    return True if v is None else bool(v)


def compositor_set(ctx, on):
    if not command(ctx):
        return False, "xfconf-query is not installed"
    if compositor_now(ctx) == bool(on):
        return True, "compositor already %s" % ("on" if on else "off")
    ok, detail = put(ctx, COMPOSITOR, bool(on))
    return ok, detail or "compositor %s" % ("on" if on else "off")
