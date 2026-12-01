"""The app's own settings (`~/.config/nfua/security/settings.json`) through `nfua_common.cli`
keys, so `--get / --set` and the window use the same table. Nothing here is a system setting."""
import os

from nfua_common import cli, config, paths

from . import CFG_APP

AREAS = ("firewall", "updates", "restore", "backup", "encryption", "secureboot", "account", "firmware",
         "antivirus", "mitigations")


def _dismissed(v):
    """{area: fingerprint}. From the command line a list of areas (`firewall,backup`; '' = none):
    each is dismissed whatever its warning says ("*"). The window stores the warning's own
    fingerprint, so a NEW warning of the same area shows again."""
    if isinstance(v, dict):
        out = {}
        for k, fp in v.items():
            if k not in AREAS or not isinstance(fp, str):
                raise ValueError("unknown area %r" % (k,))
            out[k] = fp
        return out
    names = cli.Names([]).parse(v)
    bad = [x for x in names if x not in AREAS]
    if bad:
        raise ValueError("unknown: %s (known: %s)" % (", ".join(bad), ", ".join(AREAS)))
    return {x: "*" for x in names}


KEYS = {
    "dismissed": cli.Custom({}, _dismissed, "yellow warnings the user dismissed: areas (e.g. encryption,secureboot); "
                                            "shown as dismissed, not counted on the home page. A red one is never "
                                            "hidden; a changed warning shows again", takes="AREAS"),
    "theme": cli.Word("follow", ("follow", "light", "dark"), "look: follow the apps setting, or light / dark"),
}


def path():
    return os.path.join(paths.config_dir(CFG_APP), "settings.json")


def load():
    """Settings in force: defaults + the file (bad values fall back to the default)."""
    return cli.effective(KEYS, config.read(path()))


def save(changes):
    """Check and write some keys (all or nothing). The caller checks the gate."""
    vals = {k: cli.parse(KEYS, k, v) for k, v in changes.items()}
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    config.merge_write(path(), vals, replace_broken=True)
    return vals
