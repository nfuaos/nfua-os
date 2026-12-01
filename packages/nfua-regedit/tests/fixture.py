"""The stand-in machine of the tests: a throwaway HOME with COPIES of this PC's xfconf channels
plus a test channel with every type, system defaults in a private XDG_CONFIG_DIRS, a dconf
database written through a private dconf-service, and stand-in shell app CLIs (tests/fakeapp.py)
listed in a private apps.toml. Nothing here reads or writes a real setting except that the
channel XML files are copied (read) from the real ~/.config.

    fixture.py home DIR        prepare DIR as the sandbox HOME (before nfua_hidden --home DIR)
    fixture.py dconf           inside the sandbox: start dconf-service, seed the test values
"""

import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
PROJECT = os.path.dirname(HERE)
REAL_HOME = os.environ.get("REAL_HOME") or os.path.expanduser("~")
REAL_XF = os.path.join(REAL_HOME, ".config", "xfce4", "xfconf", "xfce-perchannel-xml")

TEST_CHANNEL = """<?xml version="1.0" encoding="UTF-8"?>
<channel name="regedit-test" version="1.0">
  <property name="types" type="empty">
    <property name="a_string" type="string" value="hello world"/>
    <property name="an_int" type="int" value="-5"/>
    <property name="a_uint" type="uint" value="4000000000"/>
    <property name="a_bool" type="bool" value="true"/>
    <property name="a_double" type="double" value="1.25"/>
    <property name="an_int64" type="int64" value="-9000000000"/>
    <property name="a_uint64" type="uint64" value="18000000000000000000"/>
    <property name="strings" type="array">
      <value type="string" value="one"/>
      <value type="string" value="two words"/>
    </property>
    <property name="ints" type="array">
      <value type="int" value="1"/>
      <value type="int" value="2"/>
    </property>
    <property name="mixed" type="array">
      <value type="string" value="x"/>
      <value type="int" value="3"/>
    </property>
    <property name="empty_string" type="string" value=""/>
  </property>
  <property name="nested" type="string" value="value of the key itself">
    <property name="child" type="int" value="7"/>
    <property name="deeper" type="empty">
      <property name="leaf" type="string" value="needle in a haystack"/>
    </property>
  </property>
  <property name="scratch" type="empty">
    <property name="one" type="int" value="1"/>
    <property name="two" type="string" value="2"/>
  </property>
</channel>
"""

DEFAULTS_CHANNEL = """<?xml version="1.0" encoding="UTF-8"?>
<channel name="regedit-test" version="1.0">
  <property name="types" type="empty">
    <property name="a_string" type="string" value="the system default"/>
  </property>
</channel>
"""

FAKE_APPS = [
    ("taskbar", "Test Taskbar", {"settings": {"clock_seconds": False, "height": 40, "label": "Start",
                                              "pinned": ["a", "b"], "ratio": 1.5, "layout": {"x": 1}}}),
    ("photoviewer", "Test Photo Viewer", {"settings": {"loop": True, "slideshow_speed": 4000}}),
    ("taskmgr", "Test Task Manager", {"alwaysOnTop": False, "textSize": 9, "pid": 1, "rssKb": 5}),
    ("broken", "Test Broken", None),
]


def apps_toml(folder):
    lines = ["# stand-in shell apps for the Registry Editor tests"]
    for app_id, name, _data in FAKE_APPS:
        lines += ["[[app]]", 'id = "%s"' % app_id, 'name = "%s"' % name, 'kind = "ondemand"',
                  'status = ["/usr/bin/python3", "%s", "%s", "--status"]' % (os.path.join(HERE, "fakeapp.py"), app_id),
                  'status_kind = "json"', ""]
    lines += ["[[app]]", 'id = "search"', 'name = "Not JSON"', 'status = ["/bin/true", "ping"]',
              'status_kind = "json"', ""]
    p = os.path.join(folder, "apps.toml")
    with open(p, "w") as f:
        f.write("\n".join(lines))
    for app_id, _name, data in FAKE_APPS:
        if data is not None:
            with open(os.path.join(folder, app_id + ".json"), "w") as f:
                json.dump(data, f)
    return p


def build_home(home):
    """The sandbox HOME: channel copies + test channel; also $home/../xdg and $home/../apps."""
    base = os.path.dirname(os.path.abspath(home))
    xf = os.path.join(home, ".config", "xfce4", "xfconf", "xfce-perchannel-xml")
    os.makedirs(xf, exist_ok=True)
    for fn in sorted(os.listdir(REAL_XF)) if os.path.isdir(REAL_XF) else []:
        if fn.endswith(".xml"):
            shutil.copy(os.path.join(REAL_XF, fn), os.path.join(xf, fn))
    with open(os.path.join(xf, "regedit-test.xml"), "w") as f:
        f.write(TEST_CHANNEL)
    xdg = os.path.join(base, "xdg", "xfce4", "xfconf", "xfce-perchannel-xml")
    os.makedirs(xdg, exist_ok=True)
    for fn in sorted(os.listdir("/etc/xdg/xfce4/xfconf/xfce-perchannel-xml")):
        shutil.copy(os.path.join("/etc/xdg/xfce4/xfconf/xfce-perchannel-xml", fn), os.path.join(xdg, fn))
    with open(os.path.join(xdg, "regedit-test.xml"), "w") as f:
        f.write(DEFAULTS_CHANNEL)
    apps = os.path.join(base, "apps")
    os.makedirs(apps, exist_ok=True)
    apps_toml(apps)
    os.makedirs(os.path.join(home, ".config", "dconf"), exist_ok=True)
    return {"home": home, "xdg": os.path.join(base, "xdg"), "apps": apps}


DCONF_SEED = {
    "/org/gnome/desktop/interface/font-name": ("s", "Sans 10"),
    "/org/gnome/desktop/interface/scaling-factor": ("u", 2),
    "/org/gnome/desktop/interface/cursor-size": ("i", 60),
    "/org/test/regedit/flag": ("b", True),
    "/org/test/regedit/size": ("(ii)", (411, 98)),
    "/org/test/regedit/list": ("as", ["a", "b"]),
}


def start_dconf():
    """Inside the sandbox: a private dconf-service on the private bus, then the seed values."""
    d = os.environ.get("DISPLAY", "")
    if d in ("", ":0", ":0.0") or "/run/user/" in os.environ.get("DBUS_SESSION_BUS_ADDRESS", "/run/user/"):
        sys.exit("FAIL fixture.py dconf runs only inside nfua_hidden")
    sys.path.insert(0, PROJECT)
    import gi
    gi.require_version("Gio", "2.0")
    from gi.repository import GLib
    import stores
    from values import Val
    log = open(os.path.join(os.environ["W"], "dconf-service.log"), "ab")
    subprocess.Popen(["/usr/libexec/dconf-service"], stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    time.sleep(0.3)
    st = stores.DconfStore()
    ops = []
    for path, (sig, v) in DCONF_SEED.items():
        parts = path.strip("/").split("/")
        ops.append((tuple(parts[:-1]), parts[-1], Val(sig, GLib.Variant(sig, v))))
    for _ in range(30):
        try:
            st.set_many(ops)
            break
        except stores.StoreError:
            time.sleep(0.2)
    else:
        sys.exit("FAIL dconf-service did not take the seed")
    print("dconf seeded: %s" % st.db_path())


if __name__ == "__main__":
    if sys.argv[1:2] == ["home"]:
        print(json.dumps(build_home(sys.argv[2])))
    elif sys.argv[1:2] == ["dconf"]:
        start_dconf()
    else:
        sys.exit(__doc__)
