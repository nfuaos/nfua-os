"""Fingerprint of the account's REAL files that a preset could change (run with python3 -I from
tests/all.sh before and after the suites; the two lists must be equal). Read only."""
import glob
import hashlib
import os
import pwd

HOME = pwd.getpwuid(os.getuid()).pw_dir          # the password database, never $HOME
paths = [os.path.join(HOME, ".config/environment.d"), os.path.join(HOME, ".config/MangoHud"),
         os.path.join(HOME, ".config/nfua/presets"), os.path.join(HOME, ".local/state/nfua/presets"),
         os.path.join(HOME, ".config/autostart/nfua-presets.desktop"),
         os.path.join(HOME, ".local/share/applications/nfua-presets.desktop"),
         os.path.join(HOME, ".local/bin/nfua-presets")]
for r in (".steam/root", ".steam/steam", ".local/share/Steam"):
    paths += glob.glob(os.path.join(HOME, r, "compatibilitytools.d", "*", "user_settings.py"))
seen = set()
for p in sorted(paths):
    rp = os.path.realpath(p)
    if rp in seen:
        continue
    seen.add(rp)
    files = [rp] if not os.path.isdir(rp) else sorted(os.path.join(d, f) for d, _s, fs in os.walk(rp) for f in fs)
    if not os.path.exists(rp):
        print("absent", rp.replace(HOME, "~"))
        continue
    for f in files:
        try:
            with open(f, "rb") as fh:
                print(hashlib.sha256(fh.read()).hexdigest()[:16], f.replace(HOME, "~"))
        except OSError as e:
            print("unreadable", f.replace(HOME, "~"), e.__class__.__name__)
# the window manager's keys a preset could change (xfwm4.xml as xfconfd keeps it; values only, so
# a key xfconfd merely rewrites in another order does not count)
import xml.etree.ElementTree as ET  # noqa: E402
xml = os.path.join(HOME, ".config/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml")
WATCH = ("use_compositing", "move_opacity", "resize_opacity", "inactive_opacity", "frame_opacity", "box_move",
         "box_resize")
try:
    root = ET.parse(xml).getroot()
    gen = next((p for p in root.findall("property") if p.get("name") == "general"), None)
    vals = {p.get("name"): p.get("value") for p in (gen.findall("property") if gen is not None else [])}
    for k in WATCH:
        print("xfwm4", k, vals.get(k, "(not set)"))
except (OSError, ET.ParseError) as e:
    print("xfwm4 unreadable", e.__class__.__name__)
