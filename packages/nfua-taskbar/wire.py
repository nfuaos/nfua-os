"""What every started file of the taskbar needs first: where the common library is, and the
names on the session bus. No toolkit imports here (the front end loads this before anything else).

    import wire                      # then `from nfua_common import cli` works
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))


def _has_lib(d):
    return bool(d) and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py"))


def library_dir():
    """Return the nfua_common directory to add to sys.path, or None when none is valid."""
    for d in (os.environ.get("NFUA_COMMON"), os.path.join(os.path.dirname(HERE), "nfua-common")):
        if _has_lib(d):
            return d
    return None


_LIB = library_dir()
if _LIB and _LIB not in sys.path:
    sys.path.insert(0, _LIB)

APP = "nfua-taskbar"
APP_ID = os.environ.get("NFUA_TASKBAR_APP_ID", "io.github.nfuaos.Taskbar")      # the bus name (single instance)


def names(app_id):
    """(bus name, object path, hooks interface) of a bus name."""
    return app_id, "/" + app_id.replace(".", "/"), app_id + ".Hooks"


OBJECT = "/" + APP_ID.replace(".", "/")
# The hooks that give an answer (the application actions on the same object cannot return one):
#   Status()            -> the JSON text `nfua-taskbar --status` prints
#   Set(key, json text) -> (done, the value now in force as JSON | the one-line reason)
#   SetMany(json object {key: value}) -> (done, {key: value now} as JSON | the reason); all or nothing
#   LogoState(name, "on" | "off", seconds) -> (done, "" | the one-line reason)
#   ReleaseGrabs(why)   -> [what was closed]: every flyout, menu and the Shut Down box closed, keyboard and
#                          pointer let go (and the X server has them back) before it answers (lockwatch.py)
HOOKS = APP_ID + ".Hooks"
_HOOKS_XML = """<node><interface name="%s">
  <method name="Status"><arg type="s" direction="out"/></method>
  <method name="Set"><arg type="s" direction="in"/><arg type="s" direction="in"/>
    <arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="SetMany"><arg type="s" direction="in"/>
    <arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="LogoState"><arg type="s" direction="in"/><arg type="s" direction="in"/>
    <arg type="u" direction="in"/><arg type="b" direction="out"/><arg type="s" direction="out"/></method>
  <method name="ReleaseGrabs"><arg type="s" direction="in"/><arg type="as" direction="out"/></method>
</interface></node>"""
HOOKS_XML = _HOOKS_XML % HOOKS

LOG = os.environ.get("NFUA_TASKBAR_LOG") or os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nfua", "taskbar", "taskbar.log")

# The runtime folder (geometry file, pictures). Since wave 2c no copy is written under the old
# folder name (every reader tries the new file first).
_RUN = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
RUNTIME_DIR = os.path.join(_RUN, "nfua", "taskbar")
GEOMETRY_FILE = os.environ.get("NFUA_TASKBAR_GEOMETRY_FILE") or os.path.join(RUNTIME_DIR, "geometry.json")
