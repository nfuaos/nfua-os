"""All categories, scanned for one drive. Read only: nothing here changes anything.

    report = scan.run(ctx, drive=None, system=False)     # the dict `--scan --json` prints
"""

import os
import time

from nfua_cleanup import drives as drv
from nfua_cleanup import system, user

APP = "nfua-cleanup"
NAME = "Disk Cleanup"


def categories(system_too=True):
    return list(user.CATEGORIES) + (list(system.CATEGORIES) if system_too else [])


def by_id(cid):
    return next((c for c in categories() if c.id == cid), None)


def home_of(cat, ctx):
    """The folder that decides the category's drive (its first existing root)."""
    try:
        roots = cat.roots(ctx)
    except Exception:
        roots = []
    for r in roots:
        if os.path.exists(r):
            return r
    if cat.id == "journal":
        return ctx.at("/var/log/journal")
    if cat.id == "kernels":
        return ctx.at("/boot")
    if cat.id == "snaps":
        return ctx.at("/var/lib/snapd")
    if cat.id == "flatpak":
        return ctx.at("/var/lib/flatpak")
    return roots[0] if roots else ctx.at("/")


def run(ctx, drive=None, system_too=False, only=None, progress=None):
    """Scan every category on `drive` (a dict from drives.drives, a mount point, or None = the drive
    of the home folder). `progress(i, n, name)` is called before each category."""
    ds = drv.drives(ctx)
    if isinstance(drive, str):
        d = drv.find(ds, drive)
        if d is None:
            raise ValueError("no such drive: %s" % drive)
        drive = d
    if drive is None:
        drive = drv.drive_for_path(ds, ctx.home or ctx.at("/")) if ds else None
    cats = [c for c in categories(system_too) if only is None or c.id in only]
    out = []
    t0 = time.time()
    for i, c in enumerate(cats):
        if progress:
            progress(i, len(cats), c.name)
        if drive is not None and ds and drv.drive_for_path(ds, home_of(c, ctx))["dev"] != drive["dev"]:
            continue
        try:
            s = c.scan(ctx)
        except Exception as e:                       # one broken category never stops the scan
            from nfua_cleanup.base import Scan
            s = Scan(available=False, reason="could not be read: %s" % e)
        if c.hidden_when_absent and s.extra.get("absent"):
            continue
        if c.id.startswith("browser-") and not s.files and not os.path.isdir(c.roots(ctx)[0]):
            continue
        out.append(dict(c.meta(), **s.json()))
    if progress:
        progress(len(cats), len(cats), "")
    total = sum(e["size"] for e in out if e["default"] and e["available"])
    return {"app": APP, "drive": {k: v for k, v in (drive or {}).items() if k != "dev"} or None,
            "drives": [{k: v for k, v in d.items() if k != "dev"} for d in ds],
            "system": system_too, "categories": out, "total_default": total,
            "total": sum(e["size"] for e in out if e["available"]), "seconds": round(time.time() - t0, 2)}
