"""Stand-ins for pactl, parec and paplay in the test sandbox. Never talks to a sound server.

    python3 tests/fakepactl.py install DIR     writes DIR/bin/{pactl,parec,paplay} and the state
                                               DIR/sound.json (three cards like this PC's)

The state lives in $W/sound.json (guarded by $W/sound.json.lock, one call at a time). Every call
is appended to $W/sound.calls. A change appends the line pactl would print to $W/sound.events,
which `pactl subscribe` passes on (a test appends lines there too, for a jack plugged in).
$W/sound.fail = the server does not answer. parec writes s16le blocks whose peak is
$W/levels.json[<source>] (0..32767) and records its pid in $W/parec.pids; paplay records its call
and ends after 0.1 s.
"""
import copy
import fcntl
import json
import os
import struct
import sys
import time

W = os.environ.get("W", "")
STATE = os.path.join(W, "sound.json")
EVENTS = os.path.join(W, "sound.events")
CALLS = os.path.join(W, "sound.calls")


def vol(chans, pct):
    v = int(round(pct * 65536 / 100.0))
    return {c: {"value": v, "value_percent": "%d%%" % pct, "db": "0.00 dB"} for c in chans}


def port(name, desc, typ, avail, profiles, prio=100, props=None):
    return name, {"description": desc, "type": typ, "priority": prio, "latency_offset": "0 usec",
                  "availability_group": "", "availability": avail, "properties": props or {},
                  "profiles": profiles}


def prof(desc, sinks, sources, prio, avail=True):
    return {"description": desc, "sinks": sinks, "sources": sources, "priority": prio, "available": avail}


def seed():
    """Three cards as on this PC: NVIDIA HDMI (output only), USB (speakers + mic), on-board
    (line out / headphones, mics unplugged)."""
    hd = "alsa_card.pci-0000_2b_00.1"
    usb = "alsa_card.usb-C-Media_Electronics_Inc._USB_Audio_Device-00"
    onb = "alsa_card.pci-0000_2d_00.4"
    cards = [
        {"index": 48, "name": hd, "description": "AD104 High Definition Audio Controller",
         "props": {"sysfs.path": "/devices/pci0000:00/0000:00:03.1/0000:2b:00.1/sound/card0",
                   "device.vendor.name": "NVIDIA Corporation", "device.bus": "pci", "alsa.card_name": "HDA NVidia"},
         "active": "output:hdmi-stereo",
         "profiles": {"off": prof("Off", 0, 0, 0),
                      "output:hdmi-stereo": prof("Digital Stereo (HDMI) Output", 1, 0, 5900),
                      "output:hdmi-stereo-extra1": prof("Digital Stereo (HDMI 2) Output", 1, 0, 5700, False),
                      "pro-audio": prof("Pro Audio", 4, 0, 1)},
         "ports": dict([port("hdmi-output-0", "HDMI / DisplayPort", "HDMI", "available", ["output:hdmi-stereo"], 5900,
                             {"device.product.name": "MON27Q"}),
                        port("hdmi-output-1", "HDMI / DisplayPort 2", "HDMI", "not available", ["output:hdmi-stereo-extra1"], 5700)]),
         "make": {"output:hdmi-stereo": {"suffix": "hdmi-stereo", "desc": "Digital Stereo (HDMI)", "ports": ["hdmi-output-0"],
                                         "spec": "s32le 2ch 48000Hz", "nick": "MON27Q"},
                  "output:hdmi-stereo-extra1": {"suffix": "hdmi-stereo-extra1", "desc": "Digital Stereo (HDMI 2)", "ports": ["hdmi-output-1"],
                                                "spec": "s32le 2ch 48000Hz"},
                  "pro-audio": {"suffix": "pro-output-3", "desc": "Pro 3", "ports": [], "spec": "s32le 2ch 48000Hz"}}},
        {"index": 49, "name": usb, "description": "USB Audio Device",
         "props": {"sysfs.path": "/devices/pci0000:00/0000:00:08.1/0000:2d:00.3/usb3/3-4/3-4.1/3-4.1:1.0/sound/card1",
                   "device.vendor.name": "C-Media Electronics, Inc.", "device.bus": "usb", "alsa.card_name": "USB Audio Device"},
         "active": "output:analog-stereo+input:mono-fallback",
         "profiles": {"off": prof("Off", 0, 0, 0),
                      "output:analog-stereo+input:mono-fallback": prof("Analog Stereo Output + Mono Input", 1, 1, 6500),
                      "output:analog-stereo": prof("Analog Stereo Output", 1, 0, 6000),
                      "output:iec958-stereo+input:mono-fallback": prof("Digital Stereo (IEC958) Output + Mono Input", 1, 1, 5600),
                      "input:mono-fallback": prof("Mono Input", 0, 1, 1),
                      "pro-audio": prof("Pro Audio", 1, 1, 1)},
         "ports": dict([port("analog-input-mic", "Microphone", "Mic", "availability unknown",
                             ["input:mono-fallback", "output:analog-stereo+input:mono-fallback"]),
                        port("analog-output-speaker", "Speakers", "Speaker", "availability unknown",
                             ["output:analog-stereo", "output:analog-stereo+input:mono-fallback"], 10000),
                        port("iec958-stereo-output", "Digital Output (S/PDIF)", "SPDIF", "availability unknown",
                             ["output:iec958-stereo+input:mono-fallback"])]),
         "make": {"output:analog-stereo": {"suffix": "analog-stereo", "desc": "Analog Stereo", "ports": ["analog-output-speaker"],
                                           "spec": "s16le 2ch 48000Hz"},
                  "output:iec958-stereo": {"suffix": "iec958-stereo", "desc": "Digital Stereo (IEC958)", "ports": ["iec958-stereo-output"],
                                           "spec": "s16le 2ch 48000Hz"},
                  "input:mono-fallback": {"suffix": "mono-fallback", "desc": "Mono", "ports": ["analog-input-mic"],
                                          "spec": "s16le 1ch 48000Hz", "chans": ["mono"]},
                  "pro-audio": {"suffix": "pro-output-0", "desc": "Pro", "ports": [], "spec": "s16le 2ch 48000Hz"}}},
        {"index": 50, "name": onb, "description": "Starship/Matisse HD Audio Controller",
         "props": {"sysfs.path": "/devices/pci0000:00/0000:00:08.1/0000:2d:00.4/sound/card2",
                   "device.vendor.name": "Advanced Micro Devices, Inc. [AMD]", "device.bus": "pci", "alsa.card_name": "HD-Audio Generic"},
         "active": "output:analog-stereo+input:analog-stereo",
         "profiles": {"off": prof("Off", 0, 0, 0),
                      "output:analog-stereo+input:analog-stereo": prof("Analog Stereo Duplex", 1, 1, 6565),
                      "output:analog-stereo": prof("Analog Stereo Output", 1, 0, 6500),
                      "output:analog-surround-51": prof("Analog Surround 5.1 Output", 1, 0, 1300),
                      "input:analog-stereo": prof("Analog Stereo Input", 0, 1, 65, False),
                      "pro-audio": prof("Pro Audio", 2, 2, 1)},
         "ports": dict([port("analog-input-front-mic", "Front Microphone", "Mic", "not available", ["input:analog-stereo"], 8500),
                        port("analog-input-rear-mic", "Rear Microphone", "Mic", "not available", ["input:analog-stereo"], 8200),
                        port("analog-input-linein", "Line In", "Line", "not available", ["input:analog-stereo"], 8100),
                        port("analog-output-lineout", "Line Out", "Line", "available", ["output:analog-stereo"], 9000),
                        port("analog-output-headphones", "Headphones", "Headphones", "not available", ["output:analog-stereo"], 9900)]),
         "make": {"output:analog-stereo": {"suffix": "analog-stereo", "desc": "Analog Stereo", "nick": "ALCS1200A Analog",
                                           "ports": ["analog-output-lineout", "analog-output-headphones"], "spec": "s32le 2ch 48000Hz"},
                  "output:analog-surround-51": {"suffix": "analog-surround-51", "desc": "Analog Surround 5.1",
                                                "ports": ["analog-output-lineout"], "spec": "s32le 6ch 48000Hz",
                                                "chans": ["front-left", "front-right", "rear-left", "rear-right", "front-center", "lfe"]},
                  "input:analog-stereo": {"suffix": "analog-stereo", "desc": "Analog Stereo",
                                          "ports": ["analog-input-front-mic", "analog-input-rear-mic", "analog-input-linein"],
                                          "spec": "s32le 2ch 48000Hz"},
                  "pro-audio": {"suffix": "pro-output-0", "desc": "Pro", "ports": [], "spec": "s32le 2ch 48000Hz"}}},
    ]
    st = {"server": "PulseAudio (on PipeWire 1.6.2)", "spec": "float32le 2ch 48000Hz",
          "default_sink": "alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo",
          "default_source": "alsa_input.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.mono-fallback",
          "cards": cards, "sinks": [], "sources": [], "next_index": 57, "next_module": 536870920,
          "modules": [{"index": 536870913, "name": "module-device-manager", "argument": ""},
                      {"index": 536870915, "name": "module-stream-restore", "argument": ""},
                      {"index": 536870917, "name": "module-loopback", "argument": "source=foreign sink=elsewhere"}],
          "remember": {"alsa_output.pci-0000_2b_00.1.hdmi-stereo": {"volume": [40, 40]},
                       "alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo": {"volume": [30, 30]},
                       "alsa_input.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.mono-fallback": {"volume": [94]},
                       "alsa_input.pci-0000_2d_00.4.analog-stereo": {"volume": [100, 100]},
                       "alsa_output.pci-0000_2d_00.4.analog-stereo": {"volume": [40, 40]}}}
    for c in cards:
        build_devices(st, c)
    return st


def short(card_name):
    return card_name.replace("alsa_card.", "", 1)


def build_devices(st, card):
    """(Re)create the sinks and sources the card's active profile gives."""
    for plural in ("sinks", "sources"):
        for d in [d for d in st[plural] if d.get("card") == card["name"]]:
            st["remember"][d["name"]] = {"volume": d["vol"], "mute": d["mute"], "port": d["active_port"]}
        st[plural] = [d for d in st[plural] if d.get("card") != card["name"]]
    active = card["active"]
    parts = ["pro-audio"] if active == "pro-audio" else [p for p in active.split("+") if p and active != "off"]
    for part in parts:
        mk = card["make"].get(part)
        if mk is None:
            continue
        is_out = part.startswith("output:") or part == "pro-audio"
        prefix = "alsa_output." if is_out else "alsa_input."
        name = prefix + short(card["name"]) + "." + mk["suffix"]
        chans = mk.get("chans") or ["front-left", "front-right"]
        rem = st["remember"].get(name, {})
        v = rem.get("volume") or [100] * len(chans)
        if len(v) != len(chans):
            v = [max(v)] * len(chans)
        ports = [p for p in mk["ports"] if p in card["ports"]]
        dev = {"index": st["next_index"], "name": name, "card": card["name"], "desc": card["description"] + " " + mk["desc"],
               "nick": mk.get("nick", card["description"]), "spec": mk["spec"], "chans": chans, "vol": v,
               "mute": bool(rem.get("mute", False)), "ports": ports,
               "active_port": rem.get("port") if rem.get("port") in ports else
               (sorted(ports, key=lambda p: (card["ports"][p]["availability"] == "not available",
                                             -card["ports"][p]["priority"]))[0] if ports else "")}
        st["next_index"] += 1
        st["sinks" if is_out else "sources"].append(dev)
        if is_out:
            mon = dict(dev, name=name + ".monitor", monitor_of=name, index=st["next_index"], desc="Monitor of " + dev["desc"])
            st["next_index"] += 1
            st["sources"].append(mon)


def card_of(st, name):
    for c in st["cards"]:
        if c["name"] == name:
            return c
    return None


def shape(st, d, plural):
    card = card_of(st, d.get("card"))
    ports = [{"name": p, "description": card["ports"][p]["description"], "type": card["ports"][p]["type"],
              "priority": card["ports"][p]["priority"], "availability_group": "",
              "availability": card["ports"][p]["availability"]} for p in d["ports"]] if card else []
    props = {"device.description": card["description"] if card else d["desc"], "node.nick": d.get("nick", ""),
             "device.id": str(card["index"]) if card else "", "device.name": d.get("card", ""),
             "device.class": "monitor" if d.get("monitor_of") else "sound",
             "device.bus": (card or {}).get("props", {}).get("device.bus", "")}
    out = {"index": d["index"], "state": "SUSPENDED", "name": d["name"], "description": d["desc"], "driver": "PipeWire",
           "sample_specification": d["spec"], "channel_map": ",".join(d["chans"]), "mute": d["mute"],
           "volume": {c: {"value": int(round(v * 65536 / 100.0)), "value_percent": "%d%%" % v}
                      for c, v in zip(d["chans"], d["vol"])},
           "balance": 0.0, "flags": ["HARDWARE", "DECIBEL_VOLUME"], "properties": props, "ports": ports,
           "active_port": d["active_port"] or None, "formats": ["pcm"]}
    if plural == "sinks":
        out["monitor_source"] = d["name"] + ".monitor"
    else:
        out["monitor_source"] = d.get("monitor_of", "")
    return out


def card_shape(c):
    props = dict(c["props"], **{"device.description": c["description"], "device.name": c["name"]})
    return {"index": c["index"], "name": c["name"], "driver": "alsa", "properties": props,
            "profiles": copy.deepcopy(c["profiles"]), "active_profile": c["active"],
            "ports": copy.deepcopy(c["ports"])}


def event(line):
    with open(EVENTS, "a") as f:
        f.write(line + "\n")


def say(text, err=False):
    print(text, file=sys.stderr if err else sys.stdout)


def locked(fn):
    with open(STATE + ".lock", "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        with open(STATE) as f:
            st = json.load(f)
        rc, changed = fn(st)
        if changed:
            tmp = STATE + ".%d" % os.getpid()
            with open(tmp, "w") as f:
                json.dump(st, f)
            os.replace(tmp, STATE)
        return rc


def subscribe():
    with open(W + "/sound.subscribe.pid", "w") as f:
        f.write(str(os.getpid()))
    open(EVENTS, "a").close()
    with open(EVENTS) as f:
        f.seek(0, 2)
        while not os.path.exists(W + "/sound.fail"):
            line = f.readline()
            if line:
                sys.stdout.write(line)
                sys.stdout.flush()
            else:
                time.sleep(0.03)
    return 1


def pactl(args):
    with open(CALLS, "a") as f:
        f.write("pactl %s\n" % " ".join(args))
    if os.path.exists(W + "/sound.fail"):
        say("Connection failure: Connection refused", True)
        return 1
    if args[:1] == ["subscribe"]:
        return subscribe()
    if args[:2] == ["-f", "json"]:
        args = args[2:]
    return locked(lambda st: command(st, args))


def command(st, args):
    cmd = args[0] if args else ""
    if args == ["info"]:
        say(json.dumps({"server_name": st["server"], "default_sink_name": st["default_sink"],
                        "default_source_name": st["default_source"], "default_sample_specification": st["spec"]}))
        return 0, False
    if args in (["list", "sinks"], ["list", "sources"]):
        say(json.dumps([shape(st, d, args[1]) for d in st[args[1]]]))
        return 0, False
    if args == ["list", "cards"]:
        say(json.dumps([card_shape(c) for c in st["cards"]]))
        return 0, False
    if args == ["list", "short", "modules"]:
        for m in st["modules"]:
            say("%d\t%s\t%s\t" % (m["index"], m["name"], m["argument"]))
        return 0, False
    for kind, plural in (("sink", "sinks"), ("source", "sources")):
        devs = {d["name"]: d for d in st[plural]}
        if cmd in ("set-default-" + kind, "set-%s-volume" % kind, "set-%s-mute" % kind, "set-%s-port" % kind):
            if len(args) < 2 or args[1] not in devs:
                say("Failure: No such entity", True)
                return 1, False
            d = devs[args[1]]
            if cmd.startswith("set-default"):
                st["default_" + kind] = args[1]
                event("Event 'change' on server #0")
            elif cmd.endswith("volume"):
                vals = args[2:]
                if not vals or not all(v.endswith("%") and v[:-1].isdigit() for v in vals) \
                        or len(vals) not in (1, len(d["chans"])):
                    say("Invalid volume specification", True)
                    return 1, False
                nums = [int(v[:-1]) for v in vals]
                d["vol"] = nums * len(d["chans"]) if len(nums) == 1 else nums
                event("Event 'change' on %s #%d" % (kind, d["index"]))
            elif cmd.endswith("mute"):
                d["mute"] = (not d["mute"]) if args[2] == "toggle" else args[2] == "1"
                event("Event 'change' on %s #%d" % (kind, d["index"]))
            else:
                if len(args) < 3 or args[2] not in d["ports"]:
                    say("Failure: No such entity", True)
                    return 1, False
                d["active_port"] = args[2]
                event("Event 'change' on %s #%d" % (kind, d["index"]))
            return 0, True
    if cmd == "set-card-profile":
        c = card_of(st, args[1] if len(args) > 1 else "")
        if c is None or len(args) < 3 or args[2] not in c["profiles"]:
            say("Failure: No such entity", True)
            return 1, False
        c["active"] = args[2]
        build_devices(st, c)
        for kind in ("sink", "source"):                       # the server falls back to another default
            names = [d["name"] for d in st[kind + "s"] if not d.get("monitor_of")]
            if st["default_" + kind] not in names:
                st["default_" + kind] = names[0] if names else ""
        event("Event 'change' on card #%d" % c["index"])
        event("Event 'change' on server #0")
        return 0, True
    if cmd == "load-module":
        if args[1:2] != ["module-loopback"]:
            say("Failure: Module initialization failed", True)
            return 1, False
        idx = st["next_module"]
        st["next_module"] += 1
        st["modules"].append({"index": idx, "name": "module-loopback", "argument": " ".join(
            a if " " not in a else a.split("=", 1)[0] + "=\"" + a.split("=", 1)[1] + "\"" for a in args[2:])})
        event("Event 'new' on module #%d" % idx)
        say(str(idx))
        return 0, True
    if cmd == "unload-module":
        n = len(st["modules"])
        st["modules"] = [m for m in st["modules"] if str(m["index"]) != (args[1] if len(args) > 1 else "")]
        if len(st["modules"]) == n:
            say("Failure: No such entity", True)
            return 1, False
        event("Event 'remove' on module #%s" % args[1])
        return 0, True
    say("pactl stand-in: unknown command %r" % (args,), True)
    return 1, False


def parec(args):
    with open(CALLS, "a") as f:
        f.write("parec %s\n" % " ".join(args))
    with open(W + "/parec.pids", "a") as f:
        f.write("%d\n" % os.getpid())
    dev = ([a.split("=", 1)[1] for a in args if a.startswith("--device=")] or [""])[0]
    out = sys.stdout.buffer
    while True:
        try:
            with open(W + "/levels.json") as f:
                level = int(json.load(f).get(dev, 0))
        except (OSError, ValueError):
            level = 0
        out.write(struct.pack("<400h", *([level, -level // 2] * 200)))
        out.flush()
        time.sleep(0.05)


def paplay(args):
    with open(CALLS, "a") as f:
        f.write("paplay %s\n" % " ".join(args))
    time.sleep(0.1)
    return 0


def install(folder):
    b = os.path.join(folder, "bin")
    os.makedirs(b, exist_ok=True)
    me = os.path.realpath(__file__)
    for name in ("pactl", "parec", "paplay"):
        p = os.path.join(b, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexec python3 %s %s \"$@\"\n" % (me, name))
        os.chmod(p, 0o755)
    with open(os.path.join(folder, "sound.json"), "w") as f:
        json.dump(seed(), f)
    for n in ("sound.events", "sound.calls"):
        open(os.path.join(folder, n), "w").close()
    return b


if __name__ == "__main__":
    which, rest = sys.argv[1], sys.argv[2:]
    if which == "install":
        print(install(rest[0]))
        sys.exit(0)
    if not W:
        sys.exit("fake %s: W is not set" % which)
    try:
        sys.exit({"pactl": pactl, "parec": parec, "paplay": paplay}[which](rest))
    except (BrokenPipeError, KeyboardInterrupt):
        sys.exit(0)
