#!/usr/bin/python3
"""Stand-in systemd manager for the tests: a peer-to-peer D-Bus server (Gio) at the address given,
answering the parts of org.freedesktop.systemd1 the Services window uses, from a JSON fixture.
Never touches anything real.

    fakesysd.py ADDRESS STATE.json CALLS.jsonl [--scope system|user] [--etc DIR]
                [--dropins DIR --dropins-as PREFIX]

- StartTransientUnit runs the Services window's root helper (/bin/sh + its fixed script) as the
  test user with its /etc/... path moved under --etc DIR (refused otherwise); ResetFailedUnit.
- Reload reads this window's recovery drop-ins (90-nfua-services.conf) under --dropins and sets
  Restart / RestartUSec / StartLimitBurst / StartLimitIntervalUSec / DropInPaths from them.

- Manager: ListUnitsByPatterns, ListUnitFilesByPatterns, GetUnit, LoadUnit, StartUnit, StopUnit,
  RestartUnit, FreezeUnit, ThawUnit, EnableUnitFiles, DisableUnitFiles, MaskUnitFiles,
  UnmaskUnitFiles, Reload, Subscribe; signals UnitNew, UnitRemoved, JobNew, JobRemoved,
  UnitFilesChanged, Reloading; PropertiesChanged on unit objects.
- polkit (system scope): a change without ALLOW_INTERACTIVE_AUTHORIZATION fails with
  InteractiveAuthorizationRequired; with it, state["polkit"] decides: "allow" / "deny".
- Test controls (interface org.nfuaservices.Fake): SetPolkit(s), Set(s unit, s key, s json),
  Dump() -> s json.
- Every call is appended to CALLS.jsonl: {"method", "args", "interactive", "scope"}."""

import json
import sys
import time

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib   # noqa: E402

PATH = "/org/freedesktop/systemd1"
M = "org.freedesktop.systemd1.Manager"
U = "org.freedesktop.systemd1.Unit"
S = "org.freedesktop.systemd1.Service"
F = "org.nfuaservices.Fake"

UNIT_PROPS = [("Id", "s"), ("Description", "s"), ("LoadState", "s"), ("ActiveState", "s"), ("SubState", "s"),
              ("FreezerState", "s"), ("UnitFileState", "s"), ("UnitFilePreset", "s"), ("FragmentPath", "s"),
              ("SourcePath", "s"), ("DropInPaths", "as"), ("Transient", "b"), ("CanStart", "b"), ("CanStop", "b"),
              ("CanReload", "b"), ("CanFreeze", "b"), ("Requires", "as"), ("Requisite", "as"), ("Wants", "as"),
              ("BindsTo", "as"), ("PartOf", "as"), ("RequiredBy", "as"), ("RequisiteOf", "as"), ("WantedBy", "as"),
              ("BoundBy", "as"), ("ConsistsOf", "as"), ("After", "as"), ("Before", "as"), ("TriggeredBy", "as"),
              ("Triggers", "as"), ("Documentation", "as"), ("ActiveEnterTimestamp", "t"),
              ("InactiveEnterTimestamp", "t"), ("StartLimitBurst", "u"), ("StartLimitIntervalUSec", "t"),
              ("StartLimitAction", "s"), ("Names", "as")]
SERVICE_PROPS = [("Type", "s"), ("ExecStart", "a(sasbttttuii)"), ("MainPID", "u"), ("User", "s"), ("Group", "s"),
                 ("DynamicUser", "b"), ("SupplementaryGroups", "as"), ("Restart", "s"), ("RestartUSec", "t"),
                 ("NRestarts", "u"), ("Result", "s"), ("ExecMainStatus", "i"), ("StatusText", "s"),
                 ("WorkingDirectory", "s"), ("Environment", "as"), ("MemoryCurrent", "t"),
                 ("TimeoutStartUSec", "t"), ("TimeoutStopUSec", "t")]
DEFAULTS = {"s": "", "as": [], "b": False, "u": 0, "t": 0, "i": 0, "a(sasbttttuii)": []}


def _props_xml(props):
    return "".join('<property name="%s" type="%s" access="read"/>' % p for p in props)


XML = """<node>
<interface name="%(M)s">
 <method name="ListUnitsByPatterns"><arg type="as" direction="in"/><arg type="as" direction="in"/><arg type="a(ssssssouso)" direction="out"/></method>
 <method name="ListUnitFilesByPatterns"><arg type="as" direction="in"/><arg type="as" direction="in"/><arg type="a(ss)" direction="out"/></method>
 <method name="GetUnit"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="LoadUnit"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="StartUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="StopUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="RestartUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
 <method name="FreezeUnit"><arg type="s" direction="in"/></method>
 <method name="ThawUnit"><arg type="s" direction="in"/></method>
 <method name="EnableUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="out"/><arg type="a(sss)" direction="out"/></method>
 <method name="DisableUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/><arg type="a(sss)" direction="out"/></method>
 <method name="MaskUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/><arg type="b" direction="in"/><arg type="a(sss)" direction="out"/></method>
 <method name="UnmaskUnitFiles"><arg type="as" direction="in"/><arg type="b" direction="in"/><arg type="a(sss)" direction="out"/></method>
 <method name="Reload"/>
 <method name="StartTransientUnit"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="a(sv)" direction="in"/><arg type="a(sa(sv))" direction="in"/><arg type="o" direction="out"/></method>
 <method name="ResetFailedUnit"><arg type="s" direction="in"/></method>
 <method name="Subscribe"/>
 <signal name="UnitNew"><arg type="s"/><arg type="o"/></signal>
 <signal name="UnitRemoved"><arg type="s"/><arg type="o"/></signal>
 <signal name="JobNew"><arg type="u"/><arg type="o"/><arg type="s"/></signal>
 <signal name="JobRemoved"><arg type="u"/><arg type="o"/><arg type="s"/><arg type="s"/></signal>
 <signal name="UnitFilesChanged"/>
 <signal name="Reloading"><arg type="b"/></signal>
 <property name="Version" type="s" access="read"/>
</interface>
<interface name="%(F)s">
 <method name="SetPolkit"><arg type="s" direction="in"/></method>
 <method name="Set"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
 <method name="Dump"><arg type="s" direction="out"/></method>
</interface>
</node>""" % {"M": M, "F": F}
UXML = '<node><interface name="%s">%s</interface><interface name="%s">%s</interface></node>' % (
    U, _props_xml(UNIT_PROPS), S, _props_xml(SERVICE_PROPS))
MINFO = Gio.DBusNodeInfo.new_for_xml(XML)
UINFO = Gio.DBusNodeInfo.new_for_xml(UXML)
TYPES = dict(UNIT_PROPS + SERVICE_PROPS)


def esc(name):
    out = []
    for i, ch in enumerate(name):
        out.append(ch if (ch.isalnum() and ch.isascii() and not (i == 0 and ch.isdigit())) else "_%02x" % ord(ch))
    return PATH + "/unit/" + "".join(out)


class Fake:
    def __init__(self, address, state_path, calls_path, scope, etc=None, dropins=None, dropins_as=None):
        self.scope = scope
        self.etc = etc
        self.dropins = dropins
        self.dropins_as = dropins_as or dropins
        self.orig = {}
        self.calls_path = calls_path
        with open(state_path) as f:
            self.st = json.load(f)
        self.st.setdefault("polkit", "allow")
        self.units = self.st["units"]
        for n, u in self.units.items():
            u.setdefault("Id", n)
            u.setdefault("LoadState", "loaded" if u.get("loaded", True) else "not-loaded")
        self.conns = []
        self.registered = {}            # conn -> set of paths
        self.job = 0
        guid = Gio.dbus_generate_guid()
        self.server = Gio.DBusServer.new_sync(address, Gio.DBusServerFlags.AUTHENTICATION_REQUIRE_SAME_USER,
                                              guid, None, None)
        self.server.connect("new-connection", self.new_conn)
        self.server.start()

    # ---------------------------------------------------------------- objects
    def loaded(self, n):
        u = self.units.get(n)
        return u is not None and u.get("loaded", True)

    def new_conn(self, _server, conn):
        self.conns.append(conn)
        conn.connect("closed", lambda c, *_: self.conns.remove(c) if c in self.conns else None)
        conn.register_object(PATH, MINFO.interfaces[0], self.method, self.get_prop, None)
        conn.register_object(PATH, MINFO.interfaces[1], self.method, None, None)
        self.registered[conn] = set()
        for n in self.units:
            if self.loaded(n):
                self.reg(conn, n)
        return True

    def reg(self, conn, n):
        p = esc(n)
        if p in self.registered.setdefault(conn, set()):
            return
        for iface in UINFO.interfaces:
            conn.register_object(p, iface, None, lambda c, s, path, i, prop, n=n: self.unit_prop(n, prop), None)
        self.registered[conn].add(p)

    def reg_all(self, n):
        for c in list(self.conns):
            self.reg(c, n)

    def unit_prop(self, n, prop):
        u = self.units.get(n, {})
        t = TYPES[prop]
        v = u.get(prop, DEFAULTS[t])
        if prop == "Id":
            v = n
        if prop == "ExecStart":
            v = [(e[0], list(e[1]), False, 0, 0, 0, 0, 0, 0, 0) for e in v]
        if prop == "FreezerState" and not v:
            v = "running"
        return GLib.Variant(t, v)

    def get_prop(self, conn, sender, path, iface, prop):
        return GLib.Variant("s", "fake-" + self.scope)

    # ---------------------------------------------------------------- signals
    def emit(self, path, iface, name, sig=None, args=None):
        for c in list(self.conns):
            try:
                c.emit_signal(None, path, iface, name, GLib.Variant(sig, tuple(args)) if sig else None)
            except GLib.Error:
                pass

    def changed(self, n, keys):
        u = self.units[n]
        ch = {}
        for k in keys:
            if k in TYPES:
                ch[k] = self.unit_prop(n, k)
        uk = {k: v for k, v in ch.items() if k in dict(UNIT_PROPS)}
        sk = {k: v for k, v in ch.items() if k not in uk}
        if uk:
            self.emit(esc(n), "org.freedesktop.DBus.Properties", "PropertiesChanged", "(sa{sv}as)", (U, uk, []))
        if sk:
            self.emit(esc(n), "org.freedesktop.DBus.Properties", "PropertiesChanged", "(sa{sv}as)", (S, sk, []))
        del u

    def job_done(self, n, kind):
        self.job += 1
        jp = "%s/job/%d" % (PATH, self.job)
        self.emit(PATH, M, "JobNew", "(uos)", (self.job, jp, n))
        self.emit(PATH, M, "JobRemoved", "(uoss)", (self.job, jp, n, "done"))
        return jp

    # ---------------------------------------------------------------- calls
    def record(self, meth, params, interactive):
        with open(self.calls_path, "a") as f:
            f.write(json.dumps(default=str, obj={"scope": self.scope, "method": meth, "args": params, "interactive": interactive,
                                "time": time.time()}) + "\n")

    def method(self, conn, sender, path, iface, meth, params, inv):
        args = params.unpack() if params is not None else ()
        interactive = bool(inv.get_message().get_flags() & Gio.DBusMessageFlags.ALLOW_INTERACTIVE_AUTHORIZATION)
        self.record(meth, list(args), interactive)
        try:
            r = self.dispatch(iface, meth, args, interactive)
        except _Err as e:
            inv.return_dbus_error(e.name, e.text)
            return
        inv.return_value(r)

    def need_auth(self, interactive):
        if self.scope != "system":
            return
        if not interactive:
            raise _Err("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired", "Interactive authentication required.")
        if self.st.get("polkit") not in ("allow", "fail-helper"):
            raise _Err("org.freedesktop.DBus.Error.AccessDenied", "Access denied")

    def unit(self, n):
        u = self.units.get(n)
        if u is None:
            raise _Err("org.freedesktop.systemd1.NoSuchUnit", "Unit %s not found." % n)
        return u

    def dispatch(self, iface, meth, a, interactive):
        if iface == F:
            if meth == "SetPolkit":
                self.st["polkit"] = a[0]
                return None
            if meth == "Set":
                u = self.units.setdefault(a[0], {})
                new = a[0] not in self.units or not u
                u[a[1]] = json.loads(a[2])
                if u.get("loaded", True):
                    self.reg_all(a[0])
                    if new:
                        self.emit(PATH, M, "UnitNew", "(so)", (a[0], esc(a[0])))
                    self.changed(a[0], [a[1]])
                return None
            if meth == "Dump":
                return GLib.Variant("(s)", (json.dumps(self.st),))
        if meth == "ListUnitsByPatterns":
            out = []
            for n, u in sorted(self.units.items()):
                if not u.get("loaded", True):
                    continue
                out.append((n, u.get("Description", ""), u.get("LoadState", "loaded"), u.get("ActiveState", "inactive"),
                            u.get("SubState", "dead"), "", esc(n), 0, "", "/"))
            return GLib.Variant("(a(ssssssouso))", (out,))
        if meth == "ListUnitFilesByPatterns":
            out = [(u.get("FragmentPath") or "/usr/lib/systemd/%s/%s" % (self.scope, n), u.get("UnitFileState"))
                   for n, u in sorted(self.units.items()) if u.get("UnitFileState") not in (None, "", "transient", "generated")]
            return GLib.Variant("(a(ss))", (out,))
        if meth == "GetUnit":
            if not self.loaded(a[0]):
                raise _Err("org.freedesktop.systemd1.NoSuchUnit", "Unit %s not loaded." % a[0])
            return GLib.Variant("(o)", (esc(a[0]),))
        if meth == "LoadUnit":
            u = self.unit(a[0])
            u["loaded"] = True
            u["LoadState"] = "loaded" if not str(u.get("UnitFileState", "")).startswith("masked") else "masked"
            self.reg_all(a[0])
            return GLib.Variant("(o)", (esc(a[0]),))
        if meth == "Subscribe":
            return None
        if meth == "StartTransientUnit":
            self.need_auth(interactive)
            return self.transient(a)
        if meth == "ResetFailedUnit":
            self.need_auth(interactive)
            u = self.units.get(a[0])
            if u is not None and u.get("ActiveState") == "failed":
                if u.get("Transient"):
                    del self.units[a[0]]
                    self.emit(PATH, M, "UnitRemoved", "(so)", (a[0], esc(a[0])))
                else:
                    u.update(ActiveState="inactive", SubState="dead")
            return None
        if meth == "Reload":
            self.need_auth(interactive)
            self.apply_dropins()
            self.emit(PATH, M, "Reloading", "(b)", (True,))
            self.emit(PATH, M, "Reloading", "(b)", (False,))
            return None
        if meth in ("StartUnit", "StopUnit", "RestartUnit", "FreezeUnit", "ThawUnit"):
            self.need_auth(interactive)
            n = a[0]
            u = self.unit(n)
            if meth in ("StartUnit", "RestartUnit"):
                if str(u.get("UnitFileState", "")).startswith("masked"):
                    raise _Err("org.freedesktop.systemd1.UnitMasked", "Unit %s is masked." % n)
                if u.get("fail_start"):
                    u.update(ActiveState="failed", SubState="failed", Result="exit-code", ExecMainStatus=1)
                    self.changed(n, ["ActiveState", "SubState", "Result", "ExecMainStatus"])
                    raise _Err("org.freedesktop.systemd1.JobFailed",
                               "Job for %s failed because the control process exited with error code." % n)
                u.update(ActiveState="active", SubState="running", MainPID=4242, FreezerState="running")
                u["loaded"] = True
                self.reg_all(n)
                self.changed(n, ["ActiveState", "SubState", "MainPID", "FreezerState"])
                return GLib.Variant("(o)", (self.job_done(n, "start"),))
            if meth == "StopUnit":
                for d in [n] + self.dependents(n):
                    du = self.units[d]
                    du.update(ActiveState="inactive", SubState="dead", MainPID=0, FreezerState="running")
                    self.changed(d, ["ActiveState", "SubState", "MainPID", "FreezerState"])
                return GLib.Variant("(o)", (self.job_done(n, "stop"),))
            if not u.get("CanFreeze"):
                raise _Err("org.freedesktop.DBus.Error.NotSupported", "Unit %s does not support freezing." % n)
            if u.get("ActiveState") != "active":
                raise _Err("org.freedesktop.systemd1.UnitInactive", "Unit %s is not active." % n)
            u["FreezerState"] = "frozen" if meth == "FreezeUnit" else "running"
            self.changed(n, ["FreezerState"])
            return None
        if meth in ("EnableUnitFiles", "DisableUnitFiles", "MaskUnitFiles", "UnmaskUnitFiles"):
            self.need_auth(interactive)
            changes = []
            for n in a[0]:
                u = self.unit(n)
                st = u.get("UnitFileState", "")
                if meth == "EnableUnitFiles":
                    if st in ("static", "indirect"):
                        raise _Err("org.freedesktop.systemd1.NoInstallInfo",
                                   "Unit %s does not have any installation config." % n)
                    if st.startswith("masked"):
                        raise _Err("org.freedesktop.systemd1.UnitMasked", "Unit file %s is masked." % n)
                    u["UnitFileState"] = "enabled"
                    changes.append(("symlink", "/etc/systemd/x/%s" % n, u.get("FragmentPath", "")))
                elif meth == "DisableUnitFiles":
                    if st in ("enabled", "enabled-runtime", "linked"):
                        u["UnitFileState"] = "disabled"
                        changes.append(("unlink", "/etc/systemd/x/%s" % n, ""))
                elif meth == "MaskUnitFiles":
                    if not st.startswith("masked"):
                        u["_before_mask"] = st
                    u["UnitFileState"] = "masked"
                    changes.append(("symlink", "/etc/systemd/%s/%s" % (self.scope, n), "/dev/null"))
                else:
                    if st.startswith("masked"):
                        u["UnitFileState"] = u.pop("_before_mask", "disabled")
                        changes.append(("unlink", "/etc/systemd/%s/%s" % (self.scope, n), ""))
                if u.get("loaded", True):
                    self.changed(n, ["UnitFileState"])
            self.emit(PATH, M, "UnitFilesChanged")
            if meth == "EnableUnitFiles":
                return GLib.Variant("(ba(sss))", (True, changes))
            return GLib.Variant("(a(sss))", (changes,))
        raise _Err("org.freedesktop.DBus.Error.UnknownMethod", "stand-in: %s not supported" % meth)

    def transient(self, a):
        import subprocess
        name, _mode, props, _aux = a
        p = dict(props)
        execs = p.get("ExecStartEx") or p.get("ExecStart") or []
        if not execs or not self.etc:
            raise _Err("org.freedesktop.DBus.Error.NotSupported", "stand-in: no ExecStartEx / no --etc")
        argv = list(execs[0][1])
        if argv[:2] != ["/bin/sh", "-c"] or len(argv) < 6 or not argv[5].startswith("/etc/"):
            raise _Err("org.freedesktop.DBus.Error.AccessDenied", "stand-in: only the root helper on /etc paths")
        argv[5] = self.etc.rstrip("/") + "/" + argv[5][len("/etc/"):]
        script = argv[2].replace("/etc/systemd/system/*.d)", self.etc.rstrip("/") + "/systemd/system/*.d)")
        argv[2] = script
        r = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        self.job += 1
        jp = "%s/job/%d" % (PATH, self.job)
        if r.returncode != 0 or self.st.get("polkit") == "fail-helper":
            self.units[name] = {"Id": name, "Description": p.get("Description", ""), "LoadState": "loaded",
                                "ActiveState": "failed", "SubState": "failed", "Transient": True,
                                "Result": "exit-code", "ExecMainStatus": r.returncode or 1}
            self.reg_all(name)
        return GLib.Variant("(o)", (jp,))

    def apply_dropins(self):
        if not self.dropins:
            return
        import os
        for n, u in self.units.items():
            f = os.path.join(self.dropins, n + ".d", "90-nfua-services.conf")
            keys = ("Restart", "RestartUSec", "StartLimitBurst", "StartLimitIntervalUSec", "DropInPaths")
            if os.path.exists(f):
                self.orig.setdefault(n, {k: u.get(k) for k in keys})
                vals = {}
                for line in open(f).read().splitlines():
                    k, eq, v = line.strip().partition("=")
                    if eq:
                        vals[k] = v.strip()
                u["Restart"] = vals.get("Restart", "no")
                u["RestartUSec"] = int(float(vals.get("RestartSec", 0)) * 1e6)
                u["StartLimitBurst"] = int(vals.get("StartLimitBurst", 0))
                u["StartLimitIntervalUSec"] = int(float(vals.get("StartLimitIntervalSec", 0)) * 1e6)
                u["DropInPaths"] = [os.path.join(self.dropins_as, n + ".d", "90-nfua-services.conf")]
            elif n in self.orig:
                for k, v in self.orig.pop(n).items():
                    if v is None:
                        u.pop(k, None)
                    else:
                        u[k] = v
            else:
                continue
            if u.get("loaded", True):
                self.changed(n, list(keys))

    def dependents(self, n):
        seen, todo, out = {n}, [n], []
        while todo:
            cur = self.units.get(todo.pop(), {})
            for k in ("RequiredBy", "BoundBy", "ConsistsOf"):
                for d in cur.get(k, []):
                    if d not in seen and self.units.get(d, {}).get("ActiveState") == "active":
                        seen.add(d)
                        out.append(d)
                        todo.append(d)
        return out


class _Err(Exception):
    def __init__(self, name, text):
        super().__init__(text)
        self.name, self.text = name, text


def main():
    address, state, calls = sys.argv[1:4]
    scope = "system"
    if "--scope" in sys.argv:
        scope = sys.argv[sys.argv.index("--scope") + 1]
    opt = {}
    for key in ("--etc", "--dropins", "--dropins-as"):
        if key in sys.argv:
            opt[key[2:].replace("-", "_")] = sys.argv[sys.argv.index(key) + 1]
    Fake(address, state, calls, scope, **opt)
    print("ready", flush=True)
    GLib.MainLoop().run()


if __name__ == "__main__":
    import warnings
    warnings.simplefilter("ignore", DeprecationWarning)
    main()
