"""The read-only views for other programs and agent sessions: --list --json and --plan."""
from . import devices, gioio, plan as planmod, safety, scan, settings, state as statemod


def everything():
    s = settings.load()
    st = statemod.State()
    try:
        devs = devices.discover()
        err = None
    except (gioio.GioError, safety.Refused) as e:
        devs, err = [], str(e)
    out = []
    for d in devs:
        p = devices.public(d)
        p["last_import"] = st.last_import(d["id"])
        p["imported_before"] = len(st.imported_keys(d["id"]))
        out.append(p)
    known = [{"id": k, "name": v.get("name", ""), "kind": v.get("kind", ""), "last_import": v.get("last_import"),
              "imported": len(v.get("imported") or [])} for k, v in sorted(st.devices.items())]
    return {"devices": out, "error": err, "remembered": known, "settings": s,
            "destinations": settings.destinations(s), "gate": safety.gate(), "state_folder": statemod.folder()}


def pick(spec):
    """The device for --device SPEC, or the only one connected. Returns (device, why)."""
    try:
        devs = devices.discover()
    except (gioio.GioError, safety.Refused) as e:
        devs = []
        if not spec:
            return None, str(e)
    if spec:
        d = devices.resolve(spec, devs)
        return (d, None) if d else (None, "no device %r (see --list --json)" % spec)
    if len(devs) == 1:
        return devs[0], None
    if not devs:
        return None, "no phone, camera or memory card with photos is connected"
    return None, "several devices are connected: name one with --device (%s)" % ", ".join(d["id"] for d in devs)


def make_plan(dev, all_items=False, s=None):
    """(plan, why): why = 'locked' or an error text when the device cannot be read."""
    state = devices.probe(dev)
    if state != "ready":
        return None, state
    files = scan.scan(dev)
    return planmod.build(dev, files, s=s, all_items=all_items), None


def plan_json(spec, all_items=False):
    dev, why = pick(spec)
    if not dev:
        return {"done": False, "why": why}
    try:
        p, why = make_plan(dev, all_items)
    except gioio.GioError as e:
        p, why = None, str(e)
    if not p:
        if why == "locked":
            return {"done": False, "why": devices.LOCKED_TEXT, "locked": True, "device": devices.public(dev)}
        return {"done": False, "why": why, "device": devices.public(dev)}
    out = planmod.summary(p)
    out["done"] = True
    out["gate"] = safety.gate()
    return out
