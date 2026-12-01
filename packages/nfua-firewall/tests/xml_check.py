"""Every XML file install.py writes as root (D-Bus policy, polkit actions, ...) and every XML-looking
file in the repo must be well-formed: dbus-daemon and polkit silently ignore a broken one
(2026-11-19: "--" inside a comment cost every call "Access denied" and all polkit actions). And none of
them names the retired old bus name or polkit ids (H-02)."""
import glob
import os
import sys
import xml.parsers.expat

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("XDG_CONFIG_HOME", os.path.join(ROOT, "tests", "no-such-config"))   # shipped files only
import install   # noqa: E402

files = {}
for dest, src, _mode in install.ROOT_FILES:
    files[os.path.join(ROOT, src)] = dest
for pat in ("*.xml", "*.conf", "*.policy"):
    for f in glob.glob(os.path.join(ROOT, "**", pat), recursive=True):
        files.setdefault(f, os.path.relpath(f, ROOT))
bad, checked = [], 0
for path, dest in sorted(files.items()):
    data = open(path, "rb").read()
    if not data.lstrip().startswith(b"<"):
        if path.endswith((".xml", ".policy")) or dest.endswith((".xml", ".policy")):
            bad.append("%s: not XML at all" % dest)
        continue
    checked += 1
    try:
        xml.parsers.expat.ParserCreate().Parse(data, True)
    except xml.parsers.expat.ExpatError as e:
        bad.append("%s: %s" % (dest, e))
# H-02: the old bus name and polkit ids are retired: no root file install.py writes names them, and none
# is written under an old name (the service itself keeps no old bus name either: tests/test_bus.py)
OLD_PREFIX = b"org." + b"win10shell"
for dest, src, _mode in install.ROOT_FILES:
    if OLD_PREFIX.decode() in dest:
        bad.append("%s: install.py writes a file under the retired old name" % dest)
    if src.startswith("system/") and OLD_PREFIX in open(os.path.join(ROOT, src), "rb").read():
        bad.append("%s: names the retired old bus name / polkit ids" % src)
for b in bad:
    print("FAIL", b)
if checked < 2:
    print("FAIL only %d XML files found (expected the D-Bus policy and the polkit actions)" % checked)
    sys.exit(1)
sys.exit(1 if bad else 0)
