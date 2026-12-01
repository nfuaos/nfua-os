"""Agent-session safety gate (`M-110` / `nfua_common.automation`)."""
import os

from nfua_common import automation


def is_sandboxed_config(cfg_path):
    """True when cfg_path is NOT inside the user's real home (safe for test sandboxes)."""
    if not cfg_path:
        return False
    real_home = automation._real_home()
    real_cfg = os.path.realpath(os.path.abspath(cfg_path))
    return not (real_cfg == real_home or real_cfg.startswith(real_home.rstrip(os.sep) + os.sep))


def gate(cfg_path=None):
    """Return refusal reason when an agent session tries to mutate real user settings, else ''."""
    if cfg_path and is_sandboxed_config(cfg_path):
        return ""
    return automation.session_problem()
