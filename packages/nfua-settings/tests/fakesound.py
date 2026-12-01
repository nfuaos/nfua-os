"""Stand-ins for pactl and parec in the test sandbox (installed by fixtures.seed_sound as
$W/bin/pactl and $W/bin/parec). The devices live in $W/sound.json:

    {"server": "...", "default_sink": name, "default_source": name,
     "sinks": [{"name", "description", "volume" (per cent), "mute"}], "sources": [... + "monitor_of"]}

Every call is logged to $NFUA_SETTINGS_CALLS ("pactl <args>" / "parec <args>"). A change appends
the line pactl would print to $W/sound.events, which `pactl subscribe` passes on (a test adds
lines there too, for a device plugged in). $W/sound.fail = the server does not answer.
`parec` writes s16le blocks whose peak is the number in $W/sound.level (0..32767) until it is ended;
its pid is written to $W/sound.parec.pid, pactl subscribe's to $W/sound.subscribe.pid.
"""
import json
import os
import struct
import sys
import time

W = os.environ["W"]
STATE, EVENTS = W + "/sound.json", W + "/sound.events"


def load():
    with open(STATE) as f:
        return json.load(f)


def save(st):
    tmp = STATE + ".%d" % os.getpid()
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def event(line):
    with open(EVENTS, "a") as f:
        f.write(line + "\n")


def shape(i, d, kind):
    v = int(round(d["volume"] * 65536 / 100.0))
    out = {"index": i, "name": d["name"], "description": d.get("description", d["name"]), "mute": bool(d["mute"]),
           "volume": {"front-left": {"value": v, "value_percent": "%d%%" % d["volume"]},
                      "front-right": {"value": v, "value_percent": "%d%%" % d["volume"]}},
           "properties": {"device.class": "monitor" if d.get("monitor_of") else "sound"}}
    if kind == "sources":
        out["monitor_source"] = d.get("monitor_of", "")
    return out


def pactl(args):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("pactl %s\n" % " ".join(args))
    if os.path.exists(W + "/sound.fail"):
        print("Connection failure: Connection refused\npa_context_connect() failed: Connection refused", file=sys.stderr)
        return 1
    if args and args[0] == "subscribe":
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
    as_json = args[:2] == ["-f", "json"]
    if as_json:
        args = args[2:]
    st = load()
    if args == ["info"]:
        print(json.dumps({"server_name": st.get("server", "PulseAudio (on Fake 1.0)"),
                          "default_sink_name": st["default_sink"], "default_source_name": st["default_source"]}))
        return 0
    if args[:1] == ["list"] and args[1:] in (["sinks"], ["sources"]):
        print(json.dumps([shape(i + 50, d, args[1]) for i, d in enumerate(st[args[1]])]))
        return 0
    cmd = args[0] if args else ""
    for kind, plural in (("sink", "sinks"), ("source", "sources")):
        devs = {d["name"]: (i, d) for i, d in enumerate(st[plural])}
        if cmd in ("set-default-" + kind, "set-%s-volume" % kind, "set-%s-mute" % kind):
            if len(args) < 2 or args[1] not in devs:
                print("Failure: No such entity", file=sys.stderr)
                return 1
            i, d = devs[args[1]]
            if cmd.startswith("set-default"):
                st["default_" + kind] = args[1]
                save(st)
                event("Event 'change' on server #0")
                return 0
            if cmd.endswith("volume"):
                if not args[2].endswith("%"):
                    print("Invalid volume specification", file=sys.stderr)
                    return 1
                d["volume"] = int(args[2][:-1])
                d["writes"] = d.get("writes", 0) + 1
            else:
                d["mute"] = (not d["mute"]) if args[2] == "toggle" else args[2] == "1"
            save(st)
            event("Event 'change' on %s #%d" % (kind, i + 50))
            return 0
    print("pactl stand-in: unknown command %r" % (args,), file=sys.stderr)
    return 1


def parec(args):
    with open(os.environ["NFUA_SETTINGS_CALLS"], "a") as f:
        f.write("parec %s\n" % " ".join(args))
    with open(W + "/sound.parec.pid", "w") as f:
        f.write(str(os.getpid()))
    out = sys.stdout.buffer
    while True:
        try:
            with open(W + "/sound.level") as f:
                level = int(f.read().strip() or 0)
        except (OSError, ValueError):
            level = 0
        out.write(struct.pack("<400h", *([level, -level // 2] * 200)))      # 50 ms at 8000 samples a second
        out.flush()
        time.sleep(0.05)


if __name__ == "__main__":
    which, rest = sys.argv[1], sys.argv[2:]
    try:
        sys.exit(pactl(rest) if which == "pactl" else parec(rest))
    except (BrokenPipeError, KeyboardInterrupt):
        sys.exit(0)
