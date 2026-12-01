"""Shared Folders (fsmgmt.msc), read-only: Shares, Sessions, Open Files.

Shares: the shares of smb.conf (`testparm -s`) and the users' shares (`net usershare info`), both
readable without root. Sessions and open files need root (`smbstatus` refuses anyone else): they
come from folder sharing's root service (nfua-sharing) when it offers a read-only `GetSessions` (smbstatus --json,
proposed to it), else the pages say why they are empty. Nothing here changes a share.

Tests: NFUA_COMPMGMT_SAMBA_BIN = a folder of stand-in testparm / net; NFUA_COMPMGMT_SMBD_RUNNING =
1 / 0; NFUA_COMPMGMT_SESSIONS_FIXTURE = a JSON file in smbstatus --json form, or "none"."""

import json
import os
import subprocess

import wire

# folder sharing's root service: (bus name, object, interface), the new name first, plus any
# legacy prefix from the library's transition table while present.
def _services():
    out = [("io.github.nfuaos.Sharing1", "/io/github/nfuaos/Sharing1", "io.github.nfuaos.Sharing1")]
    try:
        from nfua_common import legacy
        for prefix in legacy.old("name", "io.github.nfuaos"):
            out.append((prefix + ".Sharing1", "/" + prefix.replace(".", "/") + "/Sharing1", prefix + ".Sharing1"))
    except Exception:
        pass
    return tuple(out)


SERVICES = _services()


def _exe(name):
    d = wire.env("SAMBA_BIN")
    if d:
        p = os.path.join(d, name)
        return p if os.path.exists(p) else None
    for base in ("/usr/bin", "/usr/sbin", "/bin", "/sbin"):
        p = os.path.join(base, name)
        if os.path.exists(p):
            return p
    return None


def _run(argv, timeout=10):
    if not argv[0]:
        return None
    try:
        env = dict(os.environ, LC_ALL="C")
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
        return r
    except (OSError, subprocess.SubprocessError):
        return None


def samba_installed():
    return _exe("testparm") is not None and _exe("net") is not None


def smbd_running():
    v = wire.env("SMBD_RUNNING")
    if v is not None:
        return v == "1"
    for pid in os.listdir("/proc"):
        if pid.isdigit():
            try:
                with open("/proc/%s/comm" % pid) as f:
                    if f.read().strip() == "smbd":
                        return True
            except OSError:
                pass
    return False


def _ini(text):
    """[name] + key = value blocks -> [(name, {key: value})]."""
    out = []
    cur = None
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith(("#", ";")):
            continue
        if s.startswith("[") and s.endswith("]"):
            cur = (s[1:-1], {})
            out.append(cur)
        elif cur is not None and "=" in s:
            k, _, v = s.partition("=")
            cur[1][k.strip().lower()] = v.strip()
    return out


class Share:
    TYPE = "SMB"                                 # the client type column (the protocol, no other system's name)

    def __init__(self, name, path, comment, kind, owner_share):
        self.name, self.path, self.comment, self.kind = name, path, comment, kind
        self.user_share = owner_share           # a user's own share (net usershare): has Properties
        self.connections = None

    def as_json(self):
        return {"name": self.name, "path": self.path, "type": self.TYPE, "description": self.comment,
                "printer": self.kind == "printer", "user_share": self.user_share,
                "client_connections": self.connections}


class Snapshot:
    def __init__(self):
        self.installed = samba_installed()
        self.running = smbd_running()
        self.usershares_note = ""
        self.shares = []
        if self.installed:
            r = _run([_exe("testparm"), "-s"])
            for name, kv in _ini(r.stdout if r else ""):
                if name.lower() == "global":
                    continue
                printer = kv.get("printable", "no").lower() in ("yes", "true", "1")
                self.shares.append(Share(name, kv.get("path", ""), kv.get("comment", ""),
                                         "printer" if printer else "folder", False))
            r = _run([_exe("net"), "usershare", "info"])
            text = (r.stdout + r.stderr) if r else ""
            if "disabled" in text.lower():
                self.usershares_note = "Folder sharing for users is off (usershare max shares = 0)."
            for name, kv in _ini(r.stdout if r else ""):
                self.shares.append(Share(name, kv.get("path", ""), kv.get("comment", ""), "folder", True))
        self.sessions, self.open_files, self.why = self._status()
        tcons = {}
        for s in (self.raw or {}).get("tcons", {}).values() if isinstance((self.raw or {}).get("tcons"), dict) else []:
            tcons[s.get("service")] = tcons.get(s.get("service"), 0) + 1
        for sh in self.shares:
            if self.raw is not None:
                sh.connections = tcons.get(sh.name, 0)
        self.shares.sort(key=lambda s: s.name.lower())

    def _status(self):
        self.raw = None
        if not self.installed:
            return [], [], "Samba (the file sharing server) isn't installed."
        if not self.running:
            return [], [], "The Server service (smbd) isn't running."
        fx = wire.env("SESSIONS_FIXTURE")
        data = None
        if fx == "none":
            data = None
        elif fx:
            with open(fx, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = self._ask_service()
        if data is None:
            return [], [], ("Only an administrator can see who is connected (smbstatus needs root), and the "
                            "sharing service doesn't offer it yet.")
        self.raw = data
        sessions = []
        for s in (data.get("sessions") or {}).values():
            sessions.append({"user": s.get("username", ""), "computer": s.get("remote_machine") or s.get("hostname", ""),
                             "type": Share.TYPE, "open_files": 0, "connected": s.get("session_dialect", ""),
                             "guest": "Yes" if (s.get("auth_session_info") or {}).get("guest") else "No",
                             "id": s.get("session_id", "")})
        files = []
        for path, f in (data.get("open_files") or {}).items():
            opens = f.get("opens") or {}
            who = sorted({(o.get("uid") and str(o.get("uid"))) or "" for o in opens.values()}) if isinstance(opens, dict) else []
            files.append({"path": os.path.join(f.get("service_path", ""), f.get("filename", path)) if f.get("filename") else path,
                          "by": ", ".join(w for w in who if w), "type": Share.TYPE,
                          "locks": len(f.get("locks") or []) if isinstance(f.get("locks"), list) else 0,
                          "mode": "Read" if all((o.get("access_mask") or {}).get("READ_DATA") and
                                                not (o.get("access_mask") or {}).get("WRITE_DATA")
                                                for o in opens.values()) else "Write + Read"})
        for s in sessions:
            s["open_files"] = sum(1 for f in files if s["user"] and s["user"] in f["by"])
        return sessions, files, ""

    @staticmethod
    def _ask_service():
        try:
            from gi.repository import Gio, GLib
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except Exception:
            return None
        for name, obj, iface in SERVICES:
            try:
                r = bus.call_sync(name, obj, iface, "GetSessions", None, GLib.VariantType("(s)"),
                                  Gio.DBusCallFlags.NONE, 3000, None)
                return json.loads(r.unpack()[0])
            except Exception:             # not installed, no such method, refused: the next name, else say why
                continue
        return None

    def share(self, name):
        for s in self.shares:
            if s.name == name:
                return s
        return None
