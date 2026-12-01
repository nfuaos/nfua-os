"""Session profiles: Full / Low-RAM / Headless server (no Qt; used by run.py --profile and the window).

A profile is a whole state of the items any profile touches (`managed()`): an item a profile lists in
`off` is off under it, every other managed item is at its first-run default (`defaults` in
config.json, how the projects installed it; else on).  So "full" is today's default and choosing a
profile always gives the same result, whichever profile was on before.

Every apply first pushes the current state of the managed items (on disk + the saved choice, or its
absence) onto `profile_backups` in config.json; `undo` pops the newest one and puts exactly that state
back.  A profile is never applied by itself: the hardware recommendation (`recommend()`) is shown only.
Items the catalog marks essential / confirm / warn follow the same ask-first rule as --set
(engine.asks_first): without --yes (or the window's confirmation) nothing changes.

Footprints are measured read-only from /proc (PSS + swapped share of each item's processes and their
children); an item that is not running now falls back to the memory its unit had 30 s after login
(costs.json), else it counts as "not measured".
"""

import glob
import os
import time

import engine

# The profiles, in the order they are shown.  `off` = item ids turned off (absent ids are skipped: an
# optional item not installed here).  `keep` = ids shown as left alone on purpose.
PROFILES = {
    "full": dict(
        title="Full",
        desc="Everything as the projects installed it: today's default, for desktops and laptops with 8 GB "
             "of memory or more.",
        off=[], keep=[], notes=[]),
    "balanced": dict(
        title="Balanced",
        desc="Trim heavy standby preloaders (Photo Viewer, Search flyout, Sticky Notes, Presets, Steam watch) "
             "while keeping Start menu, Explorer, Task Manager, Snip and OSD warm.",
        off=["photoviewer", "searchflyout", "nfua-presets", "nfua-sticky", "nfua-games-steam-watch"],
        keep=[],
        notes=[]),
    "low-ram": dict(
        title="Low-RAM",
        desc="For computers with 4 GB of memory or less: the warm-standby helpers are not loaded at login; "
             "each one still starts on demand the first time it is used (a little slower once).",
        # every one starts on demand when used: Start press (the menu's front end becomes the menu),
        # Win+S (the client starts the flyout unit), Ctrl+Shift+Esc (a launch with no
        # instance starts it), the first volume key (starts the panel), Print (one-shot), Ctrl+Alt+Del,
        # middle-click (starts the Presets wheel), Sticky Notes / Game Library from Start menu
        off=["startmenu", "explorer", "photoviewer", "searchflyout", "taskmgr", "snipdaemon",
             "nfua-osd", "nfua-cad", "nfua-presets", "nfua-sticky", "nfua-games-steam-watch"],
        # turned off by the first version of this profile (2026-11-26, R2-15): the next apply of
        # Low-RAM (or any profile) puts it back at its default (on)
        was_off=["snipwatch"],
        keep=["nfua-phonelink", "snipwatch", "nfua-overlay"],
        notes=["Phone Link is left alone: with no paired phone it exits at once at login (H-40).",
               "The Snip Print watcher stays on (about 3 MB): without it Print does nothing while a menu, "
               "game or VM holds the keyboard. Only the pre-loaded screenshot tool is off; Print starts it.",
               "Overlay hotkeys stay on (~1.5 MB helper); the capture daemon only starts on demand.",
               "Search index memory cap: not set. NFUA Search has no setting for its memory or index size "
               "and no --set command; a follow-up for the search project.",
               "Target: an idle shell under 600 MB. The estimate is measured on this computer as it runs now "
               "(at its own screen scale); a 4 GB laptop at 100 % should need less, but that is not measured."]),
    "headless": dict(
        title="Headless server",
        desc="For a streaming or closet server without a monitor: the desktop-only residents do not start; "
             "the taskbar, the power-button handler and the lock screen stay.",
        off=["searchd", "searchflyout", "nfua-desktop", "photoviewer", "nfua-phonelink", "eventwatcher",
             "nfua-presets", "nfua-sticky", "nfua-games-steam-watch", "nfua-overlay"],
        keep=["nfua-taskbar", "nfua-power", "nfua-lockscreen"],
        notes=[]),
}
ORDER = list(PROFILES)
TARGET_MB = {"low-ram": 600}

LOW_RAM_KB = int(4.5 * 1024 * 1024)        # MemTotal at or below 4.5 GiB: Low-RAM is recommended
STREAM_HOST_PACKAGES = ("sunshine",)       # a game-streaming host package: the machine is used remotely
BACKUPS_KEPT = 20


class ProfileError(Exception):
    """Unknown profile, nothing to undo, ..."""


def title(name):
    return PROFILES[name]["title"] if name in PROFILES else name


def resolve(name):
    """A profile id from what a user typed (id or title, any case, "low_ram" / "lowram")."""
    if not isinstance(name, str):
        raise ProfileError("no profile named")
    k = name.strip().lower().replace("_", "-").replace(" ", "-")
    alias = {"lowram": "low-ram", "low": "low-ram", "lite": "low-ram",
             "headless-server": "headless", "server": "headless", "minimal": "headless"}
    k = alias.get(k, k)
    if k in PROFILES:
        return k
    raise ProfileError(f"unknown profile {name!r} (known: {', '.join(ORDER)})")


# ===================================================================================== state
def managed(e):
    """The ids any profile touches that this engine lists and that are installed here (a user unit
    systemd does not know is left out: there is nothing to switch), in catalog order.  An id an
    earlier version of a profile turned off (`was_off`) stays managed, so the next apply puts it back
    at its default instead of leaving it off for good."""
    want = {i for p in PROFILES.values() for i in p["off"] + p.get("was_off", [])}
    return [it["id"] for it in e.items if it["id"] in want and e.installed(it)]


def default_of(e, iid):
    d = e.cfg["defaults"].get(iid)
    return d if isinstance(d, bool) else True


def target(e, name):
    """{id: on} the profile NAME wants for every managed item here."""
    off = set(PROFILES[name]["off"])
    return {iid: (False if iid in off else default_of(e, iid)) for iid in managed(e)}


def disk_state(e):
    return {iid: bool(e.enabled_on_disk(e.item(iid))) for iid in managed(e)}


def changes_for(e, name, disk=None):
    disk = disk_state(e) if disk is None else disk
    return {iid: on for iid, on in target(e, name).items() if disk.get(iid) != on}


def current(e, disk=None):
    """The profile the managed items match now: the one last applied if it still matches, else the
    first that matches, else "custom"."""
    disk = disk_state(e) if disk is None else disk
    applied = e.cfg.get("profile")
    cands = ([applied] if applied in PROFILES else []) + ORDER
    for n in cands:
        if all(disk.get(i) == on for i, on in target(e, n).items()):
            return n
    return "custom"


def outdated(e, disk=None):
    """{"profile", "items"} when the last applied profile no longer matches only because the
    profile definition changed since it was applied (items moved to `was_off`, or newly added
    to `off` that the user never manually overrode): re-applying reconciles them cleanly.
    None otherwise."""
    disk = disk_state(e) if disk is None else disk
    applied = e.cfg.get("profile")
    if applied not in PROFILES:
        return None
    ch = changes_for(e, applied, disk)
    if not ch:
        return None
    was = set(PROFILES[applied].get("was_off", []))
    off = set(PROFILES[applied]["off"])
    choices = e.cfg.get("choices", {})
    prev_tgt = e.cfg.get("profile_target")
    prev_tgt = prev_tgt if isinstance(prev_tgt, dict) else {}
    for iid, want_on in ch.items():
        if want_on:
            if iid not in was or prev_tgt.get(iid) is True:
                return None
        else:
            if iid not in off or prev_tgt.get(iid) is False or iid in choices:
                return None
    return {"profile": applied, "items": sorted(ch)}


def reconcile(e, live=False):
    """Auto-reapply an applied named profile when only newly-added or retired items differ
    (`outdated()` is non-null) so `current` stays the named profile instead of turning into `custom`.
    Updates the active backup without stacking another undo step. Returns reconciled item ids."""
    od = outdated(e)
    if not od:
        return []
    name = od["profile"]
    tgt = target(e, name)
    ch = {iid: tgt[iid] for iid in od["items"]}
    disk = disk_state(e)
    b = backups(e)
    pre = {iid: {"on": disk[iid], "choice": e.cfg["choices"].get(iid), "had_choice": iid in e.cfg["choices"]}
           for iid in ch}
    report = e._apply(ch, live=live)
    failed = {i for i, m in report if m.startswith("failed")}
    done = [iid for iid in ch if iid not in failed]
    if done:
        if b:
            items = b[-1].setdefault("items", {})
            for iid in done:
                items.setdefault(iid, pre[iid])
        prev_tgt = dict(e.cfg.get("profile_target") or {})
        for iid in done:
            prev_tgt[iid] = tgt[iid]
        e.cfg["profile_target"] = prev_tgt
        e.note(f"Session profile {title(name)} reconciled ({len(done)} item(s): {', '.join(done)})")
        e.save_config()
    return done


def asks(e, changes):
    """[(id, [lines])] of the changes the window would ask about first (engine.asks_first)."""
    out = []
    for iid, on in changes.items():
        lines = engine.asks_first(e.item(iid), on, False)
        if lines:
            out.append((iid, lines))
    return out


def backups(e):
    b = e.cfg.get("profile_backups")
    return b if isinstance(b, list) else []


# ===================================================================================== hardware
def _read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None


def mem_total_kb(sysroot="/"):
    text = _read(os.path.join(sysroot, "proc/meminfo")) or ""
    for line in text.splitlines():
        if line.startswith("MemTotal:"):
            try:
                return int(line.split()[1])
            except (IndexError, ValueError):
                return None
    return None


def outputs(sysroot="/"):
    """{connector: status} of the DRM connectors (card0-HDMI-A-1: connected / disconnected)."""
    out = {}
    for p in sorted(glob.glob(os.path.join(sysroot, "sys/class/drm/card*-*/status"))):
        out[os.path.basename(os.path.dirname(p))] = (_read(p) or "").strip()
    return out


def stream_host(sysroot="/"):
    """The streaming-host package installed here (dpkg's file list or the program), else None."""
    for name in STREAM_HOST_PACKAGES:
        for rel in (f"var/lib/dpkg/info/{name}.list", f"usr/bin/{name}", f"usr/local/bin/{name}"):
            if os.path.exists(os.path.join(sysroot, rel)):
                return name
    return None


def recommend(sysroot="/"):
    """{"profile", "reasons", "mem_kb", "outputs", "stream_host"}: a recommendation only, never
    applied by itself.  Headless hints (connectors present but none connected, a streaming host
    installed) win over the memory size; no connector files at all says nothing (a driver without
    kernel mode setting)."""
    kb = mem_total_kb(sysroot)
    outs = outputs(sysroot)
    host = stream_host(sysroot)
    reasons = []
    headless = False
    if outs and not any(v == "connected" for v in outs.values()):
        headless = True
        reasons.append(f"no display connected ({len(outs)} outputs, none connected)")
    if host:
        headless = True
        reasons.append("a game-streaming host is installed")
    low = kb is not None and kb <= LOW_RAM_KB
    if kb is not None:
        reasons.append(f"{kb / 1024 / 1024:.1f} GB of memory" + (" (4.5 GB or less)" if low else ""))
    if not headless and outs:
        reasons.append("a display is connected")
    prof = "headless" if headless else ("low-ram" if low else "full")
    return {"profile": prof, "reasons": reasons, "mem_kb": kb, "outputs": outs, "stream_host": host}


# ===================================================================================== footprint
def _children(pid):
    out = []
    for p in glob.glob(f"/proc/{pid}/task/*/children"):
        out += [int(x) for x in (_read(p) or "").split() if x.isdigit()]
    return out


def proc_mem(pid):
    """Bytes the process holds: its proportional share of resident pages + of swapped pages
    (smaps_rollup Pss + SwapPss); VmRSS / statm when smaps_rollup can't be read or lacks Pss."""
    text = _read(f"/proc/{pid}/smaps_rollup")
    if text:
        kb = 0
        found = False
        for line in text.splitlines():
            if line.startswith(("Pss:", "SwapPss:")):
                try:
                    kb += int(line.split()[1])
                    found = True
                except (IndexError, ValueError):
                    pass
        if found:
            return kb * 1024
    for line in (_read(f"/proc/{pid}/status") or "").splitlines():
        if line.startswith("VmRSS:"):
            try:
                return int(line.split()[1]) * 1024
            except (IndexError, ValueError):
                return 0
    statm = (_read(f"/proc/{pid}/statm") or "").split()
    if len(statm) >= 2:
        try:
            return int(statm[1]) * os.sysconf("SC_PAGESIZE")
        except (ValueError, OSError):
            pass
    return 0


def footprints(e, status=None):
    """{id: {"mem": bytes or None, "how": "measured" | "login record" | "not running", "pids": [..]}} for
    every item (read-only).  A process counted for one item is not counted again (children included)."""
    st = e.status() if status is None else status
    costs = e.load_costs().get("items", {})
    seen = set()
    out = {}
    for it in e.items:
        pids = [p["pid"] for p in st[it["id"]]["pids"]]
        todo, mine = list(pids), []
        while todo:
            p = todo.pop()
            if p in seen:
                continue
            seen.add(p)
            mine.append(p)
            todo += _children(p)
        if mine:
            out[it["id"]] = {"mem": sum(proc_mem(p) for p in mine), "how": "measured", "pids": mine}
        elif not it.get("oneshot") and isinstance(costs.get(it["id"], {}).get("mem"), int):
            out[it["id"]] = {"mem": costs[it["id"]]["mem"], "how": "login record", "pids": []}
        else:
            out[it["id"]] = {"mem": None, "how": "not running", "pids": []}
    return out


def shell_items(e):
    """The shell's own items (not the user's catalog, not unknown "Other" entries)."""
    return [it for it in e.items if not it.get("user") and not it["id"].startswith("other:")]


def estimate(e, name, fp=None, disk=None):
    """{"mb", "now_mb", "unmeasured": [ids on under NAME with no figure], "saved_mb"} for the shell's
    own items: the items on under profile NAME (managed ones at the profile's target, the rest as on
    disk now) times what each holds now."""
    fp = footprints(e) if fp is None else fp
    tgt = target(e, name)
    total = now = 0
    unmeasured = []
    for it in shell_items(e):
        iid = it["id"]
        on_now = bool(e.enabled_on_disk(it)) if disk is None or iid not in disk else disk[iid]
        on = tgt.get(iid, on_now)
        m = fp.get(iid, {}).get("mem")
        if on_now and m:
            now += m
        if on:
            if m is None and not it.get("oneshot"):
                unmeasured.append(iid)
            total += m or 0
    mb = round(total / 1048576)
    return {"mb": mb, "now_mb": round(now / 1048576), "saved_mb": round((now - total) / 1048576),
            "unmeasured": unmeasured, "target_mb": TARGET_MB.get(name)}


# ===================================================================================== describe
def describe(e, name, fp=None):
    """The `show` data of one profile (read-only)."""
    p = PROFILES[name]
    disk = disk_state(e)
    fp = footprints(e) if fp is None else fp
    tgt = target(e, name)
    rows = []
    for iid in managed(e):
        it = e.item(iid)
        rows.append({"id": iid, "name": it["name"], "now": disk[iid], "profile": tgt[iid],
                     "essential": bool(it.get("essential")), "mem": fp.get(iid, {}).get("mem"),
                     "how": fp.get(iid, {}).get("how"),
                     "asks": engine.asks_first(it, tgt[iid], False) if tgt[iid] != disk[iid] else []})
    present = {it["id"] for it in e.items}
    return {"id": name, "title": p["title"], "desc": p["desc"], "items": rows,
            "not_here": [i for i in p["off"] if i not in present],
            "keep": [{"id": i, "name": e.name_of(i)} for i in p["keep"] if i in present],   # left alone on purpose
            "notes": list(p["notes"]), "changes": changes_for(e, name, disk),
            "estimate": estimate(e, name, fp, disk)}


def status(e, sysroot=None, fp=None):
    """--profile status data (read-only)."""
    disk = disk_state(e)
    rec = recommend(e.p.sysroot if sysroot is None else sysroot)
    b = backups(e)
    out = {"current": current(e, disk), "applied": e.cfg.get("profile"), "recommended": rec["profile"],
           "reasons": rec["reasons"], "undo": ({"to": b[-1].get("from"), "time": b[-1].get("time"),
                                                 "profile": b[-1].get("profile")} if b else None),
           "backups": len(b), "outdated": outdated(e, disk)}
    if fp is not None:
        out["estimates"] = {n: estimate(e, n, fp, disk) for n in ORDER}
    return out


# ===================================================================================== apply / undo
def plan_undo(e):
    """(backup, {id: on}) of the newest backup; raises ProfileError when there is none."""
    b = backups(e)
    if not b:
        raise ProfileError("no profile backup: nothing to undo")
    last = b[-1]
    disk = disk_state(e)
    present = {it["id"] for it in e.items}
    ch = {iid: rec["on"] for iid, rec in last.get("items", {}).items()
          if iid in present and disk.get(iid, e.enabled_on_disk(e.item(iid))) != rec["on"]}
    return last, ch


def apply(e, name, live=False):
    """Back up the managed items' state, then switch them to profile NAME.  Returns (report, changes).
    The caller has asked first (asks()); nothing here asks."""
    why = e._agent_readonly_guard()
    if why:
        raise ProfileError(why)
    name = resolve(name)
    with e.locked():
        disk = disk_state(e)
        tgt = target(e, name)
        ch = {iid: on for iid, on in tgt.items() if disk.get(iid) != on}
        if not ch:
            if e.cfg.get("profile") != name or e.cfg.get("profile_target") != tgt:
                e.cfg["profile"] = name
                e.cfg["profile_target"] = tgt
                e.save_config()
            return [], ch
        prev = current(e, disk)
        rec = {iid: {"on": disk[iid], "choice": e.cfg["choices"].get(iid), "had_choice": iid in e.cfg["choices"]}
               for iid in disk}
        b = backups(e)
        b.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "profile": name, "from": prev,
                  "from_applied": e.cfg.get("profile"), "from_target": e.cfg.get("profile_target"),
                  "items": rec})
        e.cfg["profile_backups"] = b[-BACKUPS_KEPT:]
        e.cfg["profile"] = name
        e.cfg["profile_target"] = tgt
        e.save_config()                 # the backup is on disk before anything is switched
        report = e._apply(ch, live=live)
        e.note(f"Session profile {title(name)} applied ({len(ch)} change(s); undo: nfua-startup --profile undo)")
        e.save_config()
        return report, ch


def undo(e, live=False):
    """Back to the state saved by the newest apply: on disk and the saved choices exactly (a choice
    that was not saved before is removed again).  Returns (report, changes, backup)."""
    why = e._agent_readonly_guard()
    if why:
        raise ProfileError(why)
    with e.locked():
        last, ch = plan_undo(e)
        report = e._apply(ch, live=live) if ch else []
        failed = [i for i, m in report if m.startswith("failed")]
        present = {it["id"] for it in e.items}
        for iid, rec in last.get("items", {}).items():
            if iid not in present or iid in failed:
                continue
            if rec.get("had_choice"):
                e.cfg["choices"][iid] = rec.get("choice")
            else:
                e.cfg["choices"].pop(iid, None)
        if not failed:
            e.cfg["profile_backups"] = backups(e)[:-1]
            e.cfg["profile"] = last.get("from_applied")
            if e.cfg["profile"] is None:
                e.cfg.pop("profile", None)
            if last.get("from_target") is not None:
                e.cfg["profile_target"] = last["from_target"]
            else:
                e.cfg.pop("profile_target", None)
        e.note(f"Session profile {title(last.get('profile'))} undone ({len(ch)} change(s))" +
               (f"; {len(failed)} failed, the backup is kept" if failed else ""))
        e.save_config()
        return report, ch, last
