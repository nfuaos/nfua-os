"""Stand-in for a sister app's outside front end (--status / --get / --set) in the test sandbox.
State lives in $W/hooks/<name>.json; every call is logged to $NFUA_SETTINGS_CALLS as "<name> args".
Refuses like the real apps: unknown key or bad value = one line on stderr, exit 2 (apps on the
common library exit 1: the pages only test for "not 0"); a file
$W/hooks/<name>.down = "not running", exit 1. Any other argument is only logged."""
import json
import os
import sys


def _path(name):
    return os.path.join(os.environ["W"], "hooks", name + ".json")


def _typed(key, cur, text, allowed):
    if key == "sort" and not text.startswith("["):
        col, _, d = text.partition(",")
        cols = ("name", "date", "type", "size")
        if col not in cols:
            raise ValueError("sort column must be one of: " + ", ".join(cols))
        return [cols.index(col), int(d == "desc")]
    if key == "new_size":
        try:
            w_, h_ = (int(x) for x in text.lower().split("x"))
        except ValueError:
            raise ValueError("new_size: WxH expected")
        return [w_, h_]
    if text == "null":                                  # a nullable key back to the app's own value
        return None
    if text == "auto" and (isinstance(cur, int) and not isinstance(cur, bool) or cur == "auto"):
        return "auto"
    if cur == "auto" and text.lstrip("-").isdigit():
        return int(text)
    if isinstance(cur, dict) and set(cur) == {"on", "until"}:
        if text not in ("on", "off"):
            raise ValueError("%s: on or off expected" % key)
        return {"on": text == "on", "until": 0}
    if isinstance(cur, bool):
        t = text.lower()
        if t in ("true", "1", "on", "yes"):
            return True
        if t in ("false", "0", "off", "no"):
            return False
        raise ValueError("%s: true or false expected" % key)
    if isinstance(cur, int):
        try:
            return int(text)
        except ValueError:
            raise ValueError("%s: a whole number is expected" % key)
    if isinstance(cur, float):
        return float(text)
    if isinstance(cur, (list, dict)):
        try:
            return json.loads(text)
        except ValueError:
            return [x.strip() for x in text.split(",") if x.strip()]
    if "!" in text:
        raise ValueError("%s: bad value" % key)
    if key in allowed and text not in allowed[key]:
        raise ValueError("%s: must be one of %s" % (key, ", ".join(allowed[key])))
    return text


def main(name, args):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("%s %s\n" % (name, " ".join(args)))
    try:
        with open(_path(name)) as f:
            st = json.load(f)
    except OSError:
        return 0                                   # a plain launcher stand-in
    word = args[0].lstrip("-") if args else ""
    s = st["settings"]
    if word == "status":
        out = dict(st.get("extra", {}), running=st.get("running", True), pid=4242)
        if st.get("where"):
            out[st["where"]] = s
        else:
            out.update(s)
        print(json.dumps(out, indent=1))
        print("%s: a line on stderr that is not JSON" % name, file=sys.stderr)
        return 0
    if word == "keys" and "--json" in args and "keys_json" in st:   # the newer key list (taskbar rework, 2026-11-20)
        print(json.dumps(st["keys_json"], indent=1))
        return 0
    if word == "keys" and "keys" in st:            # the app's own table of settings (Markdown, as nfua-taskbar)
        print("| key | values | default | what it does |\n|---|---|---|---|")
        for k, values, what in st["keys"]:
            print("| `%s` | %s | `%s` | %s |" % (k, values, json.dumps(s.get(k)), what))
        return 0
    if word == "get" and len(args) == 2:
        if args[1] not in s:
            print("unknown key %s" % args[1], file=sys.stderr)
            return 2
        print(json.dumps(s[args[1]]))
        return 0
    if word == "nightlight" and "nightlight" in st:     # the OSD's night light (nfua-osd): never the real gamma
        nl = st["nightlight"]
        if args[1:2] == ["status"]:
            print(json.dumps(dict(nl, strength=s.get("nightlight_strength"), schedule=s.get("nightlight_schedule"))))
            return 0
        if args[1:2] in (["on"], ["off"], ["toggle"]):
            nl["on"] = {"on": True, "off": False}.get(args[1], not nl.get("on"))
            nl["why"] = "manual"
            with open(_path(name) + ".tmp", "w") as f:
                json.dump(st, f, indent=1)
            os.replace(_path(name) + ".tmp", _path(name))
            return 0
        return 2
    if word == "set":
        if os.path.exists(_path(name)[:-5] + ".down"):
            print("%s is not running" % name, file=sys.stderr)
            return 1
        rest = args[1:]
        if all("=" in a for a in rest) and rest:
            pairs = [tuple(a.split("=", 1)) for a in rest]
        elif len(rest) >= 2 and len(rest) % 2 == 0:
            pairs = [(rest[i], rest[i + 1]) for i in range(0, len(rest), 2)]
        else:
            pairs = None
        if not pairs:
            print("usage: --set KEY VALUE", file=sys.stderr)
            return 2
        new = dict(s)
        for key, text in pairs:
            if key == "button_side" and "button_layout" in new and "title_alignment" in new:
                if text not in ("right", "left", "default"):
                    print("button_side: one of right, left", file=sys.stderr)
                    return 2
                side = "right" if text == "default" else text
                new["button_layout"] = "O|HMC" if side == "right" else "CHM|"
                new["title_alignment"] = "left" if side == "right" else "center"
                continue
            if key not in s or key in st.get("locked", []):
                print("unknown key %s" % key, file=sys.stderr)
                return 2
            if text == "default" and key == "title_active":
                new[key] = "#000000"
                continue
            try:
                new[key] = _typed(key, s[key], text, st.get("allowed", {}))
            except ValueError as e:
                print(str(e), file=sys.stderr)
                return 2
        st["settings"] = new
        if name == "startmenu" and any(k == "size_preset" for k, _ in pairs):
            _presets = {
                "compact": {"width": 407, "right_width": 151, "height": 443, "row_height": 28, "icon_size": 22, "font_px": 12},
                "normal": {"width": 407, "right_width": 151, "height": 490, "row_height": 32, "icon_size": 24, "font_px": 13},
                "large": {"width": 470, "right_width": 170, "height": 560, "row_height": 38, "icon_size": 30, "font_px": 15},
            }
            explicit = {k for k, _ in pairs}
            for dk, dv in _presets.get(new.get("size_preset"), {}).items():
                if dk not in explicit and dk in new:
                    new[dk] = dv
        if name == "nfua-frames" and "effective_title_active" in new:
            new["effective_title_active"] = "#0078d7" if new.get("title_follow_accent") else new.get("title_active", "#000000")
        tmp = _path(name) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, _path(name))
        return 0
    return 0
