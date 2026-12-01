"""The short on-screen confirmation: the OSD's text panel when it has one, else a notification."""
import subprocess

from nfua_common import automation
from nfua_presets import APP, DISPLAY_NAME, fence


def _env(ctx):
    return {k: v for k, v in ctx.env.items() if not automation.is_marker(k)}


def osd_command(ctx):
    """The OSD's command when it understands `text`, else None."""
    cmd = ctx.command("nfua-osd")
    if not cmd:
        return None
    try:
        fence.check_command(cmd, ctx.env)
        p = subprocess.run([cmd, "text", "--help"], capture_output=True, text=True, timeout=3, env=_env(ctx),
                           stdin=subprocess.DEVNULL)
        return cmd if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, fence.Refused):
        return None


def show(ctx, title, line):
    """Returns "osd", "notification" or "none"."""
    cmd = osd_command(ctx)
    argvs = []
    if cmd:
        argvs.append(("osd", [cmd, "text", title, "--sub", line, "--icon", APP]))
    argvs.append(("notification", ["notify-send", "-a", DISPLAY_NAME, "-i", APP, "-t", "3000",
                                   "-h", "string:x-canonical-private-synchronous:" + APP, title, line]))
    for how, argv in argvs:
        try:
            if how == "notification":
                import shutil
                exe = shutil.which("notify-send", path=ctx.env.get("PATH"))
                if not exe:
                    continue
                fence.check_command(exe, ctx.env)
                argv[0] = exe
            p = subprocess.run(argv, capture_output=True, timeout=5, env=_env(ctx), stdin=subprocess.DEVNULL)
            if p.returncode == 0:
                return how
        except (OSError, subprocess.TimeoutExpired, fence.Refused):
            continue
    return "none"
