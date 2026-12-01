""""What to play?": a few games drawn at random from the library for someone who cannot choose.

From the games the window shows now (its filter and search), installed ones only unless asked:
- left out: hidden and running games, games played in the last few days, games the user said
  "Not this one" to (for a while: `snooze_days`), and the ones on the card right now when
  shuffling again (as long as enough others are left);
- weighted: never played and started-but-left games come up more often, games played to death
  (far more hours than the rest of the library) seldom, games not installed a bit less (x0.6);
- with games not installed included (the default; often most of an owned library), the first
  pick is one that is installed, when there is one: something to play right now.
Each pick says why in plain words. A seed makes the draw repeatable (tests: $NFUA_GAMES_PICK_SEED).
Snoozed games: ~/.config/nfua/games/picks.json {id: until (epoch)}."""
import json
import os
import random
import time

from nfua_common import config, paths

from . import SHORT

RECENT_DAYS = 3
SNOOZE_DAYS = 30
DAY = 86400


def snooze_file():
    return os.path.join(paths.config_dir(SHORT), "picks.json")


def snoozed(now=None):
    now = time.time() if now is None else now
    d = config.read(snooze_file()) or {}
    items = d.get("snoozed") if isinstance(d.get("snoozed"), dict) else {}
    return {k: v for k, v in items.items() if isinstance(v, (int, float)) and v > now}


def snooze(gid, days=SNOOZE_DAYS, now=None):
    now = time.time() if now is None else now
    items = snoozed(now)
    items[gid] = int(now + days * DAY)
    config.atomic_write(snooze_file(), json.dumps({"format": 1, "snoozed": items}, indent=1) + "\n")
    return items[gid]


def forget_snoozed():
    try:
        os.remove(snooze_file())
    except FileNotFoundError:
        pass


def _ago(days):
    if days >= 365:
        y = int(days // 365)
        return "a year" if y == 1 else "%d years" % y
    if days >= 60:
        return "%d months" % int(days // 30)
    if days >= 14:
        return "%d weeks" % int(days // 7)
    return "%d days" % int(days)


def _hours(minutes):
    h = minutes / 60.0
    return "%d min" % minutes if h < 1 else ("%.0f h" % h if h >= 10 else "%.1f h" % h)


def heavy_limit(games):
    """Hours above which a game counts as played to death here: 100 h, or the library's top tenth."""
    hours = sorted((g.get("playtime") or 0) / 60.0 for g in games if g.get("playtime"))
    top = hours[int(len(hours) * 0.9)] if len(hours) >= 10 else 0
    return max(100.0, top)


def weigh(g, now, heavy):
    """(weight, reason) for one game; weight 0 = never picked."""
    pt = g.get("playtime") or 0
    last = g.get("last_played") or 0
    days = (now - last) / DAY if last else None
    installed = g.get("installed", True) is not False
    if not pt and not last:
        w, why = 1.6, "Never played"
    elif pt / 60.0 >= heavy:
        w, why = 0.15, "Played %s, last %s ago" % (_hours(pt), _ago(days)) if days is not None else \
            "Played %s" % _hours(pt)
    elif pt and pt < 5 * 60 and days is not None and days >= 60:
        w, why = 1.4, "Started (%s), left %s ago" % (_hours(pt), _ago(days))
    elif days is not None and days >= 365:
        w, why = 1.2, "Not played for %s" % _ago(days)
    elif days is not None:
        w, why = 1.0, "Last played %s ago" % _ago(days)
    else:
        w, why = 1.0, "Played %s" % _hours(pt) if pt else "Never played"
    if not installed:
        w *= 0.6
        why += " · not installed"
    return w, why


def pick(games, n=4, seed=None, include_not_installed=False, exclude=(), now=None):
    """[{"id", "name", "why"}] of up to n games, drawn by weight without repeats."""
    now = time.time() if now is None else now
    if seed is None and os.environ.get("NFUA_GAMES_PICK_SEED") and paths.in_test():
        seed = os.environ["NFUA_GAMES_PICK_SEED"]
    rng = random.Random(seed)
    sn = snoozed(now)
    heavy = heavy_limit(games)

    def pool(skip_recent, skip_shown):
        out = []
        for g in games:
            if g.get("hidden") or g.get("running") or g["id"] in sn:
                continue
            if g.get("installed", True) is False and not include_not_installed:
                continue
            if g.get("available") is False and g.get("installed", True) is not False:
                continue                     # installed on a drive that is not connected
            if skip_shown and g["id"] in exclude:
                continue
            last = g.get("last_played") or 0
            if skip_recent and last and (now - last) < RECENT_DAYS * DAY:
                continue
            w, why = weigh(g, now, heavy)
            if w > 0:
                out.append((w, why, g))
        return out

    cands = pool(True, True)
    if len(cands) < n:                      # a small library: shown ones may come again, then recent ones
        cands = pool(True, False)
    if len(cands) < n:
        cands = pool(False, False)
    picked = []
    cands = sorted(cands, key=lambda c: c[2]["id"])        # the same seed gives the same draw
    if include_not_installed and n >= 2:
        # games not installed included (most of an owned library often is): the first pick is one
        # that can be played right now, when there is one
        ready = [c for c in cands if c[2].get("installed", True) is not False]
        if ready and len(ready) < len(cands):
            first = _draw(rng, ready)
            cands.remove(first)
            picked.append(_entry(first))
    while cands and len(picked) < n:
        c = _draw(rng, cands)
        cands.remove(c)
        picked.append(_entry(c))
    return picked


def _draw(rng, cands):
    """One candidate by weight."""
    total = sum(c[0] for c in cands)
    x = rng.random() * total
    acc = 0.0
    for c in cands:
        acc += c[0]
        if x <= acc:
            return c
    return cands[-1]


def _entry(c):
    _w, why, g = c
    return {"id": g["id"], "name": g.get("name") or g["id"], "why": why,
            "installed": g.get("installed", True) is not False}
