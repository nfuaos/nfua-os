"""nfua-cad: the Ctrl+Alt+Del screen."""
import os


def env(name, default=None):
    """$NFUA_CAD_<name>."""
    v = os.environ.get("NFUA_CAD_" + name)
    return default if v is None else v
