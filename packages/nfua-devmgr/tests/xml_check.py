"""The root files install.py writes (D-Bus policy, bus activation, polkit actions) parse, and agree
with the helper's own names: dbus-daemon and polkit silently ignore a broken file, and a name that
differs between the files only shows as "Access denied" on the real system. Also: the helper's
interface description parses, and the old bus name / polkit ids are retired (H-02): in no file
install.py writes, never owned by the helper."""
import configparser
import glob
import os
import sys
import xml.dom.minidom

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common.testing.check import Checks     # noqa: E402

os.environ.setdefault("XDG_CONFIG_HOME", os.path.join(HERE, "no-such-config"))
import install                                   # noqa: E402
import devservice as ds                          # noqa: E402  (install.py put service/ on the path)

t = Checks("xml")
docs = {}
for dest, src, _mode in install.ROOT_FILES:
    t.ok(os.path.isfile(os.path.join(ROOT, src)), "repo file for %s" % dest, src)
for f in sorted(glob.glob(os.path.join(ROOT, "**", "*.conf"), recursive=True) +
                glob.glob(os.path.join(ROOT, "**", "*.policy"), recursive=True)):
    rel = os.path.relpath(f, ROOT)
    try:
        docs[rel] = xml.dom.minidom.parse(f)
        t.ok(True, "%s parses" % rel)
    except Exception as e:                      # noqa: BLE001
        t.ok(False, "%s parses" % rel, e)
t.ok(len(docs) >= 2, "the D-Bus policy and the polkit actions were found", sorted(docs))

conf = docs.get("system/%s.conf" % ds.BUS_NAME)
t.ok(conf is not None, "bus policy named after the new bus name")
if conf:
    own = {e.getAttribute("own") for e in conf.getElementsByTagName("allow") if e.getAttribute("own")}
    send = {(e.getAttribute("send_destination"), e.getAttribute("send_interface"))
            for e in conf.getElementsByTagName("allow")}
    for name, _obj, iface, _err in ds.NAMES:
        t.ok(name in own, "root may own %s" % name, sorted(own))
        t.ok((name, iface) in send, "anyone may call %s on %s" % (iface, name))
    t.eq(own, {ds.BUS_NAME}, "the bus policy lets root own only the new name (H-02)")
    t.ok(all(d == ds.BUS_NAME for d, _i in send if d), "the bus policy names only the new name", sorted(send))

pol = docs.get("system/%s.policy" % ds.ACTION_READ.rsplit(".", 1)[0])
t.ok(pol is not None, "polkit file named after the action prefix")
if pol:
    ids = {a.getAttribute("id") for a in pol.getElementsByTagName("action")}
    t.eq(ids, {ds.ACTION_READ, ds.ACTION_CHANGE}, "polkit actions = the helper's, no old ids (H-02)")
    for a in pol.getElementsByTagName("action"):
        if a.getAttribute("id") == ds.ACTION_CHANGE:
            act = a.getElementsByTagName("allow_active")[0].firstChild.data.strip()
            t.eq(act, "auth_admin", "a change asks for the password every time")

svc = configparser.ConfigParser(interpolation=None)
svc.optionxform = str
svc.read(os.path.join(ROOT, "system", ds.BUS_NAME + ".service"))
t.eq(svc.get("D-BUS Service", "Name", fallback=None), ds.BUS_NAME, "activation file: the new bus name")
t.eq(svc.get("D-BUS Service", "Exec", fallback="").split()[-1], ds.HELPER, "activation file: the new helper path")
t.eq(svc.get("D-BUS Service", "User", fallback=None), "root", "activation file: runs as root")

for _name, _obj, iface, _err in ds.NAMES:
    node = xml.dom.minidom.parseString(ds.XML % iface)
    t.eq([i.getAttribute("name") for i in node.getElementsByTagName("interface")], [iface],
         "interface description for %s" % iface)
t.eq([n[0] for n in ds.NAMES], [ds.BUS_NAME], "the helper owns and serves only the new bus name (H-02)")
t.ok(not hasattr(ds, "OLD_ACTIONS") and not hasattr(ds, "OLD_IFACE"), "no old polkit ids or interface left to fall back to")
for dest, src, _mode in install.ROOT_FILES:
    if not src.startswith("system/"):
        continue                                # the helper keeps the old names as file paths only
    with open(os.path.join(ROOT, src), "rb") as f:
        t.ok(ds.OLD_PREFIX.encode() not in f.read(), "%s does not name the old prefix" % src)
t.ok(not any(ds.OLD_PREFIX in d for d, _s, _m in install.ROOT_FILES), "install.py writes no old-name file")
t.ok(all(n.startswith("io.github.nfuaos.") for n in (ds.BUS_NAME, ds.IFACE, ds.ACTION_READ, ds.ACTION_CHANGE)),
     "new names under io.github.nfuaos")
t.ok(ds.OLD_SAFE_WORD in ds.SAFE_WORDS and ds.SAFE_WORD in ds.SAFE_WORDS and "nfua-devmgr.safe" in ds.SAFE_WORDS,
     "every boot word honoured (new, its dash spelling, old)")
sys.exit(t.finish())
