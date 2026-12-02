#!/usr/bin/env python3
"""Stand-ins for the programs Welcome runs, acting on JSON files in $NFUA_WELCOME_STANDIN_STATE:

    xfconf-query   channel files xfconf-<channel>.json (-c -lv | -p P -s V [-n -t T] | -p P)
    setxkbmap      xkb.json (-query | -model -layout -variant -option ...)
    nfua-studio    studio.json: presets, snapshot, export / plan / apply of a preset file
    nfua-install   install.json: --extras [--json] [ids], --help (with --select when
                   $NFUA_WELCOME_STANDIN_SELECT=1), --page extras ... (logged)
    nfua-import    import-opened.json: the arguments it was started with (the photo import)
    nfua-restore   restore.json: --status --json, --configure enabled=true, --create ... --json
    nfua-explorer  explorer.json: --get folder_icons, --set folder_icons=...
    nfua-settings  settings.json: --get icon_style, --set icon_style=...
    nfua-startmenu startmenu.json: --get layout, --set layout=...
    nfua-frames    frames.json: --get corner_radius, --set corner_radius=...
    nmcli          network.json: state, connectivity, Wi-Fi radio / devices / networks, connect
    nfua-network   network-opened.json: the arguments it was started with (Network Settings)
    nfua-devmgr    devmgr-opened.json: the arguments it was started with (Device Manager)

Every call is appended to calls.log (one JSON line). No real program is ever started."""
import json
import os
import sys
import zipfile

NAME = sys.argv[1]
ARGS = sys.argv[2:]
STATE = os.environ.get("NFUA_WELCOME_STANDIN_STATE")
if not STATE or not os.path.isdir(STATE):
    sys.exit("stand-in %s: no $NFUA_WELCOME_STANDIN_STATE" % NAME)


def log(**extra):
    with open(os.path.join(STATE, "calls.log"), "a", encoding="utf-8") as f:
        f.write(json.dumps(dict({"prog": NAME, "args": ARGS,
                                 "claude": any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ)},
                                **extra)) + "\n")


def load(name, default):
    p = os.path.join(STATE, name)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, data):
    with open(os.path.join(STATE, name), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def opt(name, default=None):
    if name in ARGS:
        i = ARGS.index(name)
        return ARGS[i + 1] if i + 1 < len(ARGS) else default
    return default


log()

if NAME == "xfconf-query":
    ch = opt("-c")
    path = "xfconf-%s.json" % ch
    props = load(path, {})
    if "-l" in ARGS or "-lv" in ARGS:
        for k in sorted(props):
            print("%-30s%s" % (k, props[k]))
        sys.exit(0)
    p = opt("-p")
    if "-s" in ARGS:
        if p not in props and "-n" not in ARGS:
            print("Property \"%s\" does not exist on channel \"%s\"." % (p, ch), file=sys.stderr)
            sys.exit(1)
        props[p] = opt("-s", "")
        save(path, props)
        sys.exit(0)
    if p in props:
        print(props[p])
        sys.exit(0)
    sys.exit(1)

if NAME == "setxkbmap":
    x = load("xkb.json", {"model": "pc105", "layout": "us", "variant": "", "options": ""})
    if "-query" in ARGS:
        print("rules:      evdev\nmodel:      %s\nlayout:     %s" % (x["model"], x["layout"]))
        if x.get("variant"):
            print("variant:    %s" % x["variant"])
        if x.get("options"):
            print("options:    %s" % x["options"])
        sys.exit(0)
    i = 0
    opts = x.get("options", "")
    while i < len(ARGS):
        a = ARGS[i]
        v = ARGS[i + 1] if i + 1 < len(ARGS) else ""
        if a == "-model":
            x["model"] = v
        elif a == "-layout":
            x["layout"] = v
        elif a == "-variant":
            x["variant"] = v
        elif a == "-option":
            opts = "" if v == "" else ",".join([o for o in opts.split(",") if o] + [v])
        i += 2
    x["options"] = opts
    save("xkb.json", x)
    sys.exit(0)

if NAME == "nfua-studio":
    st = load("studio.json", {"presets": ["NFUA default", "Night"],
                              "parts": {"mode": {"apps": "dark", "shell": "dark"},
                                        "frames": {"accent_color": "#0078d7", "accent_border": False},
                                        "taskbar": {"accent": False}}, "applied": []})
    if "--presets" in ARGS:
        print(json.dumps({"presets": [{"name": n, "builtin": n == "NFUA default", "parts": ["mode"]}
                                      for n in st["presets"]]}))
        sys.exit(0)
    if "--snapshot" in ARGS:
        print(json.dumps({"parts": st["parts"]}))
        sys.exit(0)
    if "--export-preset" in ARGS:
        i = ARGS.index("--export-preset")
        name, dest = ARGS[i + 1], ARGS[i + 2]
        if name not in st["presets"]:
            print("no preset %r" % name, file=sys.stderr)
            sys.exit(1)
        with zipfile.ZipFile(dest, "w") as z:
            z.writestr("theme.json", json.dumps({"format": 1, "kind": "nfua-theme", "name": name, "parts": {
                "mode": {"apps": "dark", "shell": "dark"}, "alttab": {"thumb_height": 120}}}))
            z.writestr("icons/x.app/x.svg", "<svg/>")
        sys.exit(0)

    def read_preset(f):
        if f.endswith(".nfua-theme"):
            with zipfile.ZipFile(f) as z:
                return json.loads(z.read("theme.json")), z.namelist()
        with open(f, encoding="utf-8") as h:
            return json.load(h), []

    if "--apply-preset" in ARGS:
        f = opt("--apply-preset")
        theme, names = read_preset(f)
        diff = {}
        for part, vals in theme["parts"].items():
            now = st["parts"].get(part, {})
            ch = {k: v for k, v in vals.items() if now.get(k) != v}
            diff[part] = ch
        if "--plan" in ARGS:
            print(json.dumps({"preset": theme.get("name"), "parts": diff, "skipped": {}, "notes": []}))
            sys.exit(0)
        if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
            print("refused: Claude session", file=sys.stderr)
            sys.exit(1)
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "studio":
            print("frames: could not write", file=sys.stderr)
            sys.exit(1)
        for part, vals in theme["parts"].items():
            st["parts"].setdefault(part, {}).update(vals)
        st["applied"].append({"name": theme.get("name"), "files": names})
        save("studio.json", st)
        print(json.dumps({"ok": True}))
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-install":
    st = load("install.json", {
        "components": [{"id": "overlay", "name": "Game overlay", "state": "not installed", "detail": ""},
                       {"id": "vkcapture", "name": "Game capture", "state": "not available",
                        "detail": "not pinned yet"},
                       {"id": "studio", "name": "NFUA Studio", "state": "installed", "detail": ""}],
        "bundles": [{"id": "gamer", "name": "Gamer", "parts": ["apt:steam-installer", "apt:mangohud", "overlay"]}]})
    if "--help" in ARGS:
        print("nfua-install --page updates|browse|extras|history")
        if os.environ.get("NFUA_WELCOME_STANDIN_SELECT") == "1":
            print("nfua-install --page extras --select ID...   open Components & Extras with these ticked")
        sys.exit(0)
    if "--extras" in ARGS:
        ids = [a for a in ARGS if not a.startswith("--")]
        if ids:
            print(json.dumps({"apt": ["mangohud"] if "gamer" in ids else [],
                              "steps": [{"name": "Game overlay", "argv": ["x"], "cwd": "/"}] if
                              ("overlay" in ids or "gamer" in ids) else [],
                              "unavailable": [], "already": []}))
        else:
            print(json.dumps(st))
        sys.exit(0)
    if "--catalog" in ARGS:
        cat = load("catalog.json", None)
        if cat is None:
            sys.exit(2)
        print(json.dumps(cat))
        sys.exit(0)
    if "--gaming" in ARGS:
        gm = load("gaming.json", None)
        if gm is None:
            sys.exit(2)
        print(json.dumps(gm))
        sys.exit(0)
    if "--ge-proton" in ARGS:
        gp = load("geproton.json", None)
        if gp is None:
            sys.exit(2)
        print(json.dumps(gp))
        sys.exit(0)
    if "--page" in ARGS:
        save("install-opened.json", {"args": ARGS})
        sys.exit(0)
    sys.exit(2)

if NAME == "xdg-mime":
    if ARGS[:1] == ["default"] and len(ARGS) >= 3:
        if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
            print("refused: Claude session", file=sys.stderr)
            sys.exit(1)
        save("default-browser.json", {"desktop": ARGS[1], "mimes": ARGS[2:]})
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-taskbar":
    if ARGS[:1] == ["--pin"] and len(ARGS) == 2:
        if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
            print("refused: Claude session", file=sys.stderr)
            sys.exit(1)
        pins = load("taskbar-pins.json", {"pinned": []})
        if ARGS[1] not in pins["pinned"]:
            pins["pinned"].append(ARGS[1])
        save("taskbar-pins.json", pins)
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-import":
    save("import-opened.json", {"args": ARGS})
    sys.exit(0)

if NAME == "nfua-restore":
    st = load("restore.json", {"points": 0, "enabled": False, "protection": False,
                               "helper": {"installed": True}, "created": []})
    if "--status" in ARGS:
        print(json.dumps(st))
        sys.exit(0)
    if "--configure" in ARGS:
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "restore-configure":
            print("configure failed", file=sys.stderr)
            sys.exit(1)
        if "enabled=true" in ARGS:
            st["enabled"] = True
            st["protection"] = True
            save("restore.json", st)
        print(json.dumps({"settings": {"enabled": st["enabled"]}}))
        sys.exit(0)
    if "--create" in ARGS:
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "restore-create":
            print(json.dumps({"ok": False, "error": "Failed", "message": "disk full"}))
            sys.exit(1)
        if not st.get("enabled"):
            print(json.dumps({"ok": False, "error": "ProtectionOff",
                              "message": "system protection is off: turn it on in Configure first"}))
            sys.exit(4)
        rid = "20261129-00000%d" % (len(st.get("created", [])) + 1)
        reason = opt("--reason", "Initial setup")
        st.setdefault("created", []).append({"id": rid, "description": reason})
        st["points"] = int(st.get("points", 0)) + 1
        save("restore.json", st)
        print(json.dumps({"ok": True, "id": rid, "type": "Manual", "description": reason}))
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-startmenu":
    sm = load("startmenu.json", {"layout": "classic"})
    if "--get" in ARGS:
        key = opt("--get")
        if key == "layout":
            print(json.dumps(sm.get("layout", "classic")))
            sys.exit(0)
        print("unknown key %r" % key, file=sys.stderr)
        sys.exit(2)
    if "--set" in ARGS:
        if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
            print("refused: Claude session", file=sys.stderr)
            sys.exit(1)
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "startmenu":
            print("startmenu: could not write settings", file=sys.stderr)
            sys.exit(1)
        pairs = []
        i = ARGS.index("--set") + 1
        while i < len(ARGS):
            a = ARGS[i]
            if "=" in a:
                k, v = a.split("=", 1)
                pairs.append((k, v))
                i += 1
            elif i + 1 < len(ARGS):
                pairs.append((a, ARGS[i + 1]))
                i += 2
            else:
                sys.exit(2)
        for k, v in pairs:
            if k != "layout" or v not in ("classic", "modern"):
                print("invalid %s=%r" % (k, v), file=sys.stderr)
                sys.exit(2)
            sm["layout"] = v
        save("startmenu.json", sm)
        print(json.dumps(sm["layout"]))
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-explorer":
    ex = load("explorer.json", {"folder_icons": "classic"})
    if "--get" in ARGS:
        key = opt("--get")
        if key == "folder_icons":
            print(json.dumps(ex.get("folder_icons", "classic")))
            sys.exit(0)
        print("unknown key %r" % key, file=sys.stderr)
        sys.exit(2)
    if "--set" in ARGS:
        if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
            print("refused: Claude session", file=sys.stderr)
            sys.exit(1)
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "explorer":
            print("explorer: could not write settings", file=sys.stderr)
            sys.exit(1)
        pairs = []
        i = ARGS.index("--set") + 1
        while i < len(ARGS):
            a = ARGS[i]
            if "=" in a:
                k, v = a.split("=", 1)
                pairs.append((k, v))
                i += 1
            elif i + 1 < len(ARGS):
                pairs.append((a, ARGS[i + 1]))
                i += 2
            else:
                sys.exit(2)
        for k, v in pairs:
            if k != "folder_icons" or v not in ("classic", "esports"):
                print("invalid %s=%r" % (k, v), file=sys.stderr)
                sys.exit(2)
            ex["folder_icons"] = v
        save("explorer.json", ex)
        print(json.dumps(ex["folder_icons"]))
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-settings":
    st = load("settings.json", {"icon_style": "line"})
    if "--get" in ARGS:
        key = opt("--get")
        if key == "icon_style":
            print(json.dumps(st.get("icon_style", "line")))
            sys.exit(0)
        print("unknown key %r" % key, file=sys.stderr)
        sys.exit(2)
    if "--set" in ARGS:
        if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
            print("refused: Claude session", file=sys.stderr)
            sys.exit(1)
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "settings":
            print("settings: could not write config", file=sys.stderr)
            sys.exit(1)
        pairs = []
        i = ARGS.index("--set") + 1
        while i < len(ARGS):
            a = ARGS[i]
            if "=" in a:
                k, v = a.split("=", 1)
                pairs.append((k, v))
                i += 1
            elif i + 1 < len(ARGS):
                pairs.append((a, ARGS[i + 1]))
                i += 2
            else:
                sys.exit(2)
        for k, v in pairs:
            if k != "icon_style" or v not in ("line", "sharp"):
                print("invalid %s=%r" % (k, v), file=sys.stderr)
                sys.exit(2)
            st["icon_style"] = v
        save("settings.json", st)
        print(json.dumps(st["icon_style"]))
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-frames":
    fr = load("frames.json", {"corner_radius": 0})
    if "--get" in ARGS:
        key = opt("--get")
        if key == "corner_radius":
            print(int(fr.get("corner_radius", 0)))
            sys.exit(0)
        print("unknown key %r" % key, file=sys.stderr)
        sys.exit(2)
    if "--set" in ARGS:
        if any(k.startswith(("CLAUDE", "ANTIGRAVITY_", "AGY_")) for k in os.environ):
            print("refused: Claude session", file=sys.stderr)
            sys.exit(1)
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "frames":
            print("frames: could not rebuild", file=sys.stderr)
            sys.exit(1)
        pairs = []
        i = ARGS.index("--set") + 1
        while i < len(ARGS):
            a = ARGS[i]
            if "=" in a:
                k, v = a.split("=", 1)
                pairs.append((k, v))
                i += 1
            elif i + 1 < len(ARGS):
                pairs.append((a, ARGS[i + 1]))
                i += 2
            else:
                sys.exit(2)
        for k, v in pairs:
            if k != "corner_radius":
                print("invalid key %r" % k, file=sys.stderr)
                sys.exit(2)
            try:
                n = int(v)
            except ValueError:
                sys.exit(2)
            if not 0 <= n <= 12:
                sys.exit(2)
            fr["corner_radius"] = n
        save("frames.json", fr)
        sys.exit(0)
    sys.exit(2)

if NAME == "nfua-network":
    save("network-opened.json", {"args": ARGS})
    sys.exit(0)

if NAME == "nfua-devmgr":
    save("devmgr-opened.json", {"args": ARGS})
    sys.exit(0)

if NAME == "nmcli":
    net = load("network.json", {
        "running": True,
        "state": "connected",
        "connectivity": "full",
        "wifi_available": True,
        "wifi_enabled": True,
        "networks": [{"in_use": False, "ssid": "HomeWiFi", "signal": 85, "security": "WPA2"}],
    })
    if not net.get("running", True):
        print("Error: NetworkManager is not running.", file=sys.stderr)
        sys.exit(1)
    if "general" in ARGS:
        fields = opt("-f", "")
        if "WIFI" in fields and "CONNECTIVITY" not in fields:
            print("enabled" if net.get("wifi_enabled", True) else "disabled")
        else:
            print("%s:%s" % (net.get("state", "connected"), net.get("connectivity", "full")))
        sys.exit(0)
    if ARGS[:2] == ["radio", "wifi"]:
        print("enabled" if net.get("wifi_enabled", True) else "disabled")
        sys.exit(0)
    if "device" in ARGS:
        if net.get("wifi_available", True):
            print("wlan0:wifi:%s" % ("connected" if net.get("state") == "connected" else "disconnected"))
        print("lo:loopback:connected (externally)")
        sys.exit(0)
    if "wifi" in ARGS and "rescan" in ARGS:
        sys.exit(0)
    if "wifi" in ARGS and "list" in ARGS:
        for n in net.get("networks", []):
            esc = str(n.get("ssid", "")).replace(":", "\\:")
            print("%s:%s:%s:%s" % ("*" if n.get("in_use") else "", esc, n.get("signal", 0), n.get("security", "WPA2")))
        sys.exit(0)
    if "wifi" in ARGS and "connect" in ARGS:
        if os.environ.get("NFUA_WELCOME_STANDIN_FAIL") == "network":
            print("Error: Connection activation failed.", file=sys.stderr)
            sys.exit(4)
        if net.get("connect_error"):
            print(net["connect_error"], file=sys.stderr)
            sys.exit(int(net.get("connect_rc", 4)))
        idx = ARGS.index("connect")
        ssid = ARGS[idx + 1] if idx + 1 < len(ARGS) else ""
        pw = opt("password")
        match = next((n for n in net.get("networks", []) if n.get("ssid") == ssid), None)
        if not match:
            print("Error: No network with SSID '%s' found." % ssid, file=sys.stderr)
            sys.exit(10)
        want_pw = match.get("password")
        if want_pw is not None and pw != want_pw:
            print("Error: Secrets were required, but not provided.", file=sys.stderr)
            sys.exit(4)
        for n in net.get("networks", []):
            n["in_use"] = (n.get("ssid") == ssid)
        net["state"] = "connected"
        net["connectivity"] = "full"
        save("network.json", net)
        print("Device 'wlan0' successfully activated.")
        sys.exit(0)
    sys.exit(2)

sys.exit("unknown stand-in %s" % NAME)
