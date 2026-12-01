"""How an app picks up a new icon.

The lookup reads the user's file at every resolve, so an app that starts later draws the new
icon by itself. A resident app (one that stays loaded: taskbar, tray ...) keeps what it drew until
it listens to the library's change signal (`assets.on_change`, library 0.2.4: "live") or restarts: "Restart <app> to apply"
runs the shell tool's own restart path, `nfua-shell --restart <id>` (each app's documented
way), found through `nfua_common.apps.command`. Refused in an automation session."""
import os

from nfua_common import apps as napps
from nfua_common import legacy, restart

from . import gate

SHELL = "nfua-shell"


def _toml(path):
    try:
        import tomllib
    except ImportError:                    # pragma: no cover (Python < 3.11)
        return {}
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError):
        return {}


def shell_apps(apps_dir=None):
    """{new folder name: {"id", "kind"}} from the shell's apps.toml ({} when not found)."""
    base = apps_dir or legacy.apps_dir()
    folder = napps.folder(SHELL, apps_dir=base)
    if not folder:
        return {}
    data = _toml(os.path.join(folder, "apps.toml"))
    out = {}
    for a in data.get("app") or []:
        if isinstance(a, dict) and a.get("dir") and a.get("id"):
            out[napps.new_name(os.path.basename(str(a["dir"])), apps_dir=base)] = {
                "id": a["id"], "kind": a.get("kind", "ondemand")}
    return out


_WATCH = {}
WATCH_MARKS = ("assets.on_change(", "qassets.on_change(")


def watches_icons(folder):
    """True when the app in FOLDER subscribes to the library's icon-change signal
    (`assets.on_change`, library 0.2.4): it redraws a new choice at once, no restart needed.
    A look at its own Python files (not tests), cached per folder."""
    if not folder or not os.path.isdir(folder):
        return False
    if folder in _WATCH:
        return _WATCH[folder]
    found = False
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ("tests", ".git", "__pycache__", "venv", ".venv")]
        for f in files:
            if not f.endswith(".py"):
                continue
            try:
                with open(os.path.join(root, f), encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            if any(m in text for m in WATCH_MARKS):
                found = True
                break
        if found:
            break
    _WATCH[folder] = found
    return found


def how(src, table=None):
    """("live", id) for an app that redraws on the library's icon-change signal, ("restart", id)
    for a resident app without it, ("next-start", id) for the others, (None, None) for the shared
    slots / an unknown app."""
    if src.folder is None:
        return None, None
    table = shell_apps() if table is None else table
    row = table.get(src.new)
    if not row:
        return None, None
    if watches_icons(src.folder):
        return "live", row["id"]
    if row["kind"] == "resident":
        return "restart", row["id"]
    return "next-start", row["id"]


def restart_args(app_id, environ=None):
    """The command that restarts APP_ID, or None when the shell tool is not installed."""
    return napps.run_args(SHELL, "--restart", app_id, environ=environ)


def restart_app(app_id, environ=None):
    """Start the restart (detached). Returns the argv used. Raises gate.Refused / RuntimeError."""
    gate.check(environ)
    argv = restart_args(app_id, environ)
    if argv is None:
        raise RuntimeError("the shell tool (%s) is not installed" % SHELL)
    restart.launch(argv)
    return argv


LAUNCHER_FUNCS = ("refresh_launcher_icons",)
START_MENU = "nfua-startmenu"            # it caches QIcons: its own --restart reloads it (what its reload
MENU_RELOAD = "the Start menu's --restart"  # command wraps) after launcher files changed


def library_renders_launchers():
    """True once the library renders the apps' launcher icons (hicolor) from the resolved slot
    (nfua_common 0.2.12: assets.refresh_launcher_icons; the coordinator's decision of
    2026-11-20). Before that a new app icon showed in the app's own window only."""
    from nfua_common import assets
    return all(hasattr(assets, n) for n in LAUNCHER_FUNCS)


def is_launcher_slot(slot_id):
    """An app's own icon (`<app>.app`): the one its launcher shows too."""
    return slot_id.endswith(".app")


def launcher_apps(before, after):
    """The apps whose launcher slot (`<app>.app`) differs between two sets of icon choices."""
    keys = set(before) | set(after)
    return sorted(k[:-len(".app")] for k in keys if is_launcher_slot(k) and before.get(k) != after.get(k))


def menu_reload(environ=None):
    """Reload the Start menu (it caches QIcons) through its own `--restart`, found by the
    library's app lookup. Returns None when done, else why not."""
    import subprocess
    argv = napps.run_args(START_MENU, "--restart", environ=environ)
    if argv is None:
        return "the Start menu is not installed"
    from .presets import PartError, _not_real_in_test
    try:
        argv = _not_real_in_test(argv)
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, env=environ)
    except (PartError, OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    return None if p.returncode == 0 else ((p.stderr or p.stdout).strip()[-200:] or "exit %d" % p.returncode)


def refresh_launchers(apps, plan=False, environ=None, to_default=()):
    """Bring the launcher icons of APPS in line with the icon choices (the library renders them),
    and put the installed icons of TO_DEFAULT back (apps whose launcher slot has no choice of the
    user's any more: exactly what their installer wrote, `undo_launcher_icons`), then reload the
    Start menu when a file changed. Returns {"changed", "written", "removed", "restored",
    "skipped", "problems", "apps", "menu_reload": True / False / why not, "plan"}, or None when
    there is nothing to do (no apps, or a library without the renderer). plan=True: nothing written."""
    apps, to_default = [a for a in apps if a not in to_default], list(to_default)
    if not (apps or to_default) or not library_renders_launchers():
        return None
    from nfua_common import assets
    if not plan:
        gate.check(environ)
    res = {"changed": 0, "written": [], "removed": [], "restored": [], "skipped": [], "problems": [],
           "apps": apps + to_default, "menu_reload": False, "plan": plan}
    try:
        if to_default:
            u = assets.undo_launcher_icons(to_default, plan=plan)
            res["changed"] += u.get("changed", 0)
            res["restored"] += u.get("restored", [])
            res["problems"] += ["%s: %s" % (x.get("path"), x.get("why")) for x in u.get("left", [])]
        if apps:
            r = assets.refresh_launcher_icons(list(apps), plan=plan)
            for k in ("written", "removed", "skipped", "problems"):
                res[k] += r.get(k, [])
            res["changed"] += r.get("changed", 0)
    except Exception as e:                # a broken render never breaks the apply
        res["error"] = str(e)[:300]
    if res["changed"] and not plan:
        why = menu_reload(environ)
        res["menu_reload"] = True if why is None else why
    return res


def after_change(before, after, plan=False, environ=None):
    """The launcher step for the apps whose launcher slot changed from BEFORE to AFTER: refreshed
    from the new choice, or back to the installed icon when the choice is gone."""
    apps = launcher_apps(before, after)
    back = [a for a in apps if (a + ".app") not in after]
    return refresh_launchers(apps, plan=plan, environ=environ, to_default=back)


def summary(res):
    """One line about a launcher refresh for the user (None when there was nothing to do)."""
    if not res:
        return None
    if res.get("error"):
        return "Launcher icons: not refreshed (%s)." % res["error"]
    n = res.get("changed", 0)
    skipped = res.get("skipped") or []
    bits = ["Launcher icons: %s" % ("%d file%s %s" % (n, "" if n == 1 else "s",
                                                      "would change" if res.get("plan") else "changed")
                                     if n else "already up to date")]
    if res.get("menu_reload") is True:
        bits.append("the Start menu was reloaded")
    elif isinstance(res.get("menu_reload"), str):
        bits.append("the Start menu was not reloaded (%s)" % res["menu_reload"])
    elif res.get("plan") and n:
        bits.append("then the Start menu reloads")
    if skipped:
        bits.append("skipped: %s" % ", ".join(sorted({"%s (%s)" % (x.get("icon"), x.get("why")) for x in skipped}))[:300])
    return "; ".join(bits) + "."
