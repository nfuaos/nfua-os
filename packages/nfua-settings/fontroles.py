"""Personalisation > Fonts: "Choose your fonts" (no Qt here). Every write goes through the shared library's font
roles (nfua_common.fonts 0.2.5+: set_role / size / reset_roles, the roles file of the shell); Settings never
writes a font file itself. Until the library has them the section shows one plain line.

    ROLES                  the roles a user picks: interface text, monospace, documents (the symbol role is the
                           icon font: not a choice for the user)
    supported()            the library can store a role's family and size
    current(role)          {"family" in force, "chosen" (None = the default), "size" (None = each app's own)}
    set(role, family, size) / reset()   through the library; refused from an automation session (gate())
"""
import os

import store
import wire  # noqa: F401  (finds the library)
from model import SetError
from nfua_common import fonts

ROLES = (("ui", "Interface text", "Menus, buttons, dialogs and the shell's own apps"),
         ("mono", "Monospace", "Terminals, code, the Notepad's fixed font"),
         ("serif", "Documents", "Text that uses a serif face"))
SIZES = (8, 9, 10, 10.5, 11, 12, 13, 14, 16)
WAITING = "Choosing fonts turns on with the next shared-library update."
FOLLOWS = ("The shell's own apps use these from their next start; other programs keep the desktop's fonts "
           "(Appearance, Fonts tab).")


def supported():
    return all(hasattr(fonts, n) for n in ("set_role", "reset_roles", "size", "choices", "resolve"))


def gate():
    """None, or why this process may not change the fonts (full-control rule: an automation session only reads). A test
    may change its own sandbox roles file when its own process carries no automation-session marker."""
    why = "started from an automation session: fonts are changed only from Settings opened on the desktop"
    from nfua_common import automation
    if automation.in_environ():
        return why
    w = os.environ.get("W", "")
    if w and os.environ.get("NFUA_SETTINGS_CALLS") and supported():
        try:
            if os.path.realpath(fonts.roles_file()).startswith(os.path.realpath(w) + os.sep):
                return None
        except Exception:
            pass
    try:
        import netedit
        if netedit._ancestors_env_automation():
            return why
    except Exception:
        pass
    return None


def current(role):
    r = fonts.resolve(role)
    try:
        size = fonts.size(role) if supported() else None
    except Exception:
        size = None
    fam, source = fonts.choices().get(role) or (None, None)
    return {"family": r.get("family"), "chosen": fam if source == "file" else None, "size": size}


def set(role, family, size=None):  # noqa: A001 (the page's verb)
    if not supported():
        raise SetError(WAITING)
    why = gate()
    if why:
        raise SetError(why)
    old = current(role)
    try:
        fonts.set_role(role, family, size)
    except (ValueError, OSError) as e:
        raise SetError(str(e))
    store.log_change("font role %s" % role, {"family": old["chosen"], "size": old["size"]}, {"family": family, "size": size},
                     "nfua_common.fonts.set_role")


def reset():
    if not supported():
        raise SetError(WAITING)
    why = gate()
    if why:
        raise SetError(why)
    fonts.reset_roles()
    store.log_change("font roles", "chosen", "defaults", "nfua_common.fonts.reset_roles")
