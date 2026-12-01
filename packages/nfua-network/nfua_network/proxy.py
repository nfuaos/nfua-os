"""Proxy settings for the whole desktop session: read, check, write, undo.

Two places hold them on an Xfce session, and both are written:
  - GSettings `org.gnome.system.proxy` (GIO / libproxy programs; also what a GNOME-schema reader such as
    GTK apps asks), mode none / manual / auto;
  - the environment variables http_proxy / https_proxy / ftp_proxy / no_proxy (and the upper-case twins) in
    ~/.config/environment.d/60-nfua-proxy.conf: web browsers on Xfce and command-line tools read these; they
    take effect at the next sign-in. A setup script (PAC) cannot be written as variables: only GSettings gets it.

    cfg = read()                     {"mode": "none"|"manual"|"auto", "host", "port", "script", "bypass": [...],
                                      "bypass_local": bool}
    problems = check(cfg)            [(field, text)]  (empty = fine)
    plan(cfg)                        {"gsettings": {...}, "env": text or None, "changes": [(what, old, new)]}
    pend = write(cfg)                backup first; returns the backup path
    undo(path)                       put a backup back exactly (GSettings keys and the file, or its absence)

$NFUA_NETWORK_GSETTINGS=memory (tests) uses a memory GSettings backend; inside a test harness anything else is
refused, so a test never writes the user's real dconf database.
"""
import ipaddress
import json
import os
import re
import time

from . import ID, gate, journal

SCHEMA = "org.gnome.system.proxy"
ENV_FILE = "60-nfua-proxy.conf"
HOST_RE = re.compile(r"^(?=.{1,253}$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?$")
BYPASS_RE = re.compile(r"^(\*\.)?[A-Za-z0-9.*-]+(:\d{1,5})?$")
DEFAULT_IGNORE = ["localhost", "127.0.0.0/8", "::1"]
LOCAL_IGNORE = ["*.local"]
_mem = {}


class ProxyError(Exception):
    pass


def env_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "environment.d")


def env_path():
    return os.path.join(env_dir(), ENV_FILE)


def _settings(sub=None):
    """Gio.Settings for the schema (or a child), or None when the schema is not installed."""
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    name = SCHEMA + ("." + sub if sub else "")
    src = Gio.SettingsSchemaSource.get_default()
    if src is None or src.lookup(name, True) is None:
        return None
    how = os.environ.get("NFUA_NETWORK_GSETTINGS", "")
    if how == "memory":
        if "backend" not in _mem:
            _mem["backend"] = Gio.memory_settings_backend_new()
        return Gio.Settings.new_with_backend(name, _mem["backend"])
    if gate.in_harness():
        raise ProxyError("inside a test harness the real proxy settings are never used")
    return Gio.Settings.new(name)


def available():
    try:
        return _settings() is not None
    except ProxyError:
        return False


def _env_read():
    try:
        with open(env_path()) as f:
            text = f.read()
    except OSError:
        return None, {}
    vals = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip().strip('"')
    return text, vals


def read():
    cfg = {"mode": "none", "host": "", "port": 8080, "script": "", "bypass": [], "bypass_local": False,
           "gsettings": False, "env_file": False}
    s = None
    try:
        s = _settings()
    except ProxyError:
        s = None
    if s is not None:
        cfg["gsettings"] = True
        cfg["mode"] = s.get_string("mode") or "none"
        cfg["script"] = s.get_string("autoconfig-url")
        h = _settings("http")
        cfg["host"], cfg["port"] = h.get_string("host"), h.get_int("port") or 8080
        ign = list(s.get_strv("ignore-hosts"))
        cfg["bypass_local"] = all(x in ign for x in LOCAL_IGNORE)
        cfg["bypass"] = [x for x in ign if x not in DEFAULT_IGNORE and x not in LOCAL_IGNORE]
    text, vals = _env_read()
    if text is not None:
        cfg["env_file"] = True
        if s is None and vals.get("http_proxy"):
            m = re.match(r"^\w+://([^/:]+|\[[^\]]+\]):(\d+)", vals["http_proxy"])
            if m:
                cfg.update(mode="manual", host=m.group(1).strip("[]"), port=int(m.group(2)))
    return cfg


def check(cfg):
    out = []
    mode = cfg.get("mode")
    if mode not in ("none", "manual", "auto"):
        out.append(("mode", "Choose no proxy, a setup script or a proxy server."))
        return out
    if mode == "auto":
        url = (cfg.get("script") or "").strip()
        if not re.match(r"^(https?|file)://\S+$", url):
            out.append(("script", "The script address starts with http://, https:// or file:// (for example "
                                  "http://proxy.example/proxy.pac)."))
    if mode == "manual":
        host = (cfg.get("host") or "").strip()
        ok = False
        try:
            ipaddress.ip_address(host.strip("[]"))
            ok = True
        except ValueError:
            ok = bool(HOST_RE.match(host))
        if not host:
            out.append(("host", "Enter the proxy server's address."))
        elif not ok:
            out.append(("host", "%s is not a valid server name or IP address (no http:// in front)." % host))
        try:
            p = int(cfg.get("port"))
            if not 1 <= p <= 65535:
                raise ValueError
        except (TypeError, ValueError):
            out.append(("port", "The port is a number from 1 to 65535."))
    for i, b in enumerate(cfg.get("bypass", [])):
        b = b.strip()
        if not b:
            continue
        try:
            ipaddress.ip_network(b, strict=False)
            continue
        except ValueError:
            pass
        if not BYPASS_RE.match(b):
            out.append(("bypass%d" % i, "%s is not an address, a name or a pattern like *.example.com." % b))
    return out


def _ignore(cfg):
    ign = list(DEFAULT_IGNORE)
    if cfg.get("bypass_local"):
        ign += LOCAL_IGNORE
    for b in cfg.get("bypass", []):
        b = b.strip()
        if b and b not in ign:
            ign.append(b)
    return ign


def env_text(cfg):
    """The environment.d file for CFG, or None (no file) for no proxy / a setup script."""
    if cfg.get("mode") != "manual":
        return None
    host = cfg["host"].strip()
    try:
        if ipaddress.ip_address(host.strip("[]")).version == 6:
            host = "[%s]" % host.strip("[]")
    except ValueError:
        pass
    url = "http://%s:%d/" % (host, int(cfg["port"]))
    no = [(x[1:] if x.startswith("*.") else x) for x in _ignore(cfg)]     # no_proxy: ".example.com" = a domain
    lines = ["# Network Settings (proxy): written by %s; edit it there. Read at sign-in." % ("nfua-" + ID)]
    for k in ("http_proxy", "https_proxy", "ftp_proxy"):
        lines.append("%s=%s" % (k, url))
        lines.append("%s=%s" % (k.upper(), url))
    lines.append("no_proxy=%s" % ",".join(no))
    lines.append("NO_PROXY=%s" % ",".join(no))
    return "\n".join(lines) + "\n"


def gsettings_values(cfg):
    m = cfg.get("mode", "none")
    vals = {"mode": m, "autoconfig-url": (cfg.get("script") or "").strip() if m == "auto" else "",
            "ignore-hosts": _ignore(cfg), "use-same-proxy": True}
    host = (cfg.get("host") or "").strip() if m == "manual" else ""
    port = int(cfg.get("port") or 8080) if m == "manual" else 0
    for sub in ("http", "https", "ftp"):
        vals[sub + ".host"] = host
        vals[sub + ".port"] = port if m == "manual" else (8080 if sub == "http" else 0)
    vals["http.enabled"] = m == "manual"
    return vals


def plan(cfg):
    now = read()
    old_text, _v = _env_read()
    new_text = env_text(cfg)
    changes = []
    if now["mode"] != cfg["mode"]:
        changes.append(("Proxy", {"none": "off", "manual": "proxy server", "auto": "setup script"}.get(now["mode"], now["mode"]),
                        {"none": "off", "manual": "proxy server", "auto": "setup script"}[cfg["mode"]]))
    if cfg["mode"] == "manual" and (now["host"], now["port"]) != (cfg["host"].strip(), int(cfg["port"])):
        changes.append(("Proxy server", "%s:%s" % (now["host"], now["port"]) if now["host"] else "(none)",
                        "%s:%s" % (cfg["host"].strip(), cfg["port"])))
    if cfg["mode"] == "auto" and now["script"] != cfg["script"].strip():
        changes.append(("Setup script", now["script"] or "(none)", cfg["script"].strip()))
    if sorted(now["bypass"]) != sorted(b.strip() for b in cfg.get("bypass", []) if b.strip()) or \
            now["bypass_local"] != bool(cfg.get("bypass_local")):
        changes.append(("Addresses without the proxy", ", ".join(now["bypass"]) or "(none)",
                        ", ".join(b.strip() for b in cfg.get("bypass", []) if b.strip()) or "(none)"))
    if (old_text or None) != new_text:
        changes.append(("Sign-in variables (%s)" % ENV_FILE, "present" if old_text else "none", "written" if new_text else "removed"))
    return {"gsettings": gsettings_values(cfg) if available() else None, "env": new_text, "changes": changes,
            "env_file": env_path(), "next_sign_in": (old_text or None) != new_text}


def _snapshot():
    snap = {"time": time.time(), "gsettings": None, "env": None}
    try:
        s = _settings()
    except ProxyError:
        s = None
    if s is not None:
        g = {"mode": s.get_string("mode"), "autoconfig-url": s.get_string("autoconfig-url"),
             "ignore-hosts": list(s.get_strv("ignore-hosts")), "use-same-proxy": s.get_boolean("use-same-proxy")}
        for sub in ("http", "https", "ftp", "socks"):
            c = _settings(sub)
            g[sub + ".host"], g[sub + ".port"] = c.get_string("host"), c.get_int("port")
        g["http.enabled"] = _settings("http").get_boolean("enabled")
        snap["gsettings"] = g
    snap["env"] = _env_read()[0]
    return snap


def _apply_gsettings(vals):
    s = _settings()
    if s is None or vals is None:
        return
    subs = {}
    for k, v in vals.items():
        if "." in k:
            sub, key = k.split(".", 1)
            c = subs.setdefault(sub, _settings(sub))
            (c.set_boolean if isinstance(v, bool) else c.set_int if isinstance(v, int) else c.set_string)(key, v)
        elif isinstance(v, list):
            s.set_strv(k, v)
        elif isinstance(v, bool):
            s.set_boolean(k, v)
        else:
            s.set_string(k, v)
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import Gio
    Gio.Settings.sync()


def _apply_env(text):
    p = env_path()
    if text is None:
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def _check_gate():
    why = gate.gate()
    if why:
        raise ProxyError(why)
    if gate.in_harness() and os.environ.get("NFUA_NETWORK_GSETTINGS") != "memory":
        raise ProxyError("inside a test harness the real proxy settings are never changed")


def save_backup(tag="proxy"):
    snap = _snapshot()
    d = os.path.join(journal.folder(create=True), "backup")
    os.makedirs(d, mode=0o700, exist_ok=True)
    path = os.path.join(d, "%s-%s.json" % (tag, time.strftime("%Y%m%d-%H%M%S")))
    n = 1
    while os.path.exists(path):
        n += 1
        path = path.rsplit(".", 1)[0].rsplit("~", 1)[0] + "~%d.json" % n
    with open(path, "w") as f:
        json.dump(snap, f, indent=1)
    os.chmod(path, 0o600)
    return path


def write(cfg):
    _check_gate()
    bad = check(cfg)
    if bad:
        raise ProxyError(bad[0][1])
    path = save_backup()
    _apply_gsettings(gsettings_values(cfg) if available() else None)
    _apply_env(env_text(cfg))
    journal.log("proxy", cfg["mode"], "saved", path.rsplit("/", 1)[-1])
    return path


def undo(path):
    _check_gate()
    with open(path) as f:
        snap = json.load(f)
    if snap.get("gsettings"):
        _apply_gsettings(snap["gsettings"])
    _apply_env(snap.get("env"))
    journal.log("proxy", "undo", "restored", path.rsplit("/", 1)[-1])


def backups():
    d = os.path.join(journal.folder(), "backup")
    try:
        names = [n for n in os.listdir(d) if n.startswith("proxy-") and n.endswith(".json")]
    except OSError:
        return []
    out = [(os.path.join(d, n), os.path.getmtime(os.path.join(d, n))) for n in names]
    return sorted(out, key=lambda x: -x[1])
