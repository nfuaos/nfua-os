"""The featured apps (catalog/featured.json): package names from the distribution's repositories, grouped
by category. A name apt does not know, or one that only wraps another package format, is left out.

Curated entries ("curated"): one archive package under a title and subtitle in NFUA's own words, with an optional
archive component it needs (turned on in the same install, on the user's click) and the files it must leave
behind (`expect`: e.g. fonts the package downloads while it is set up; missing = a failed install, with Retry)."""

import json
import os

from nfua_common import paths

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
FILE = os.path.join(REPO, "catalog", "featured.json")
PROG_PREFIX = "program:"
_SRC_BADGE = {"archive": "Archive", "flathub": "Flathub", "deb": "Official"}


def raw(path=None):
    with open(path or paths.test_env("NFUA_INSTALL_FEATURED") or FILE, encoding="utf-8") as f:
        return json.load(f)


def _program_entry_dict(pr, cat_id, with_details, info, fp_state):
    r = pr.get("route") or {}
    if with_details:
        from nfua_install import programs
        pst = programs.state(pr, show=lambda _names: info, flatpak_state=lambda: fp_state)
    else:
        pst = {
            "id": pr["id"], "title": pr["title"], "about": pr["about"], "publisher": pr["publisher"],
            "via": r.get("via", ""), "badge": "", "where": "", "available": True, "installed": None,
            "how": "", "note": pr.get("note", ""), "checked": pr.get("checked"),
            "source": r.get("source", ""),
        }
        if r.get("package"):
            pst["package"] = r["package"]
        if r.get("via") == "flathub" and r.get("id"):
            pst["flatpak"] = r["id"]
    pkg_or_id = pst.get("package") or pst.get("flatpak") or pr["id"]
    return {
        "name": pkg_or_id,
        "program_id": pr["id"],
        "title": pr["title"],
        "summary": pr["about"],
        "display_summary": pr["about"],
        "installed": pst.get("installed"),
        "source": _SRC_BADGE.get(pst.get("via"), "Official"),
        "category_id": cat_id,
        "program": pst,
    }


def load(with_details=True, path=None):
    """[{"id", "name", "apps": [details...], "left_out": [{"name", "why"}]}]"""
    data = raw(path)
    from nfua_install import aptread
    raw_items = [p for c in data["categories"] for p in c["packages"]]
    pkg_names = sorted({p for p in raw_items if not p.startswith(PROG_PREFIX)})
    prog_ids = {p[len(PROG_PREFIX):] for p in raw_items if p.startswith(PROG_PREFIX)}
    meta = data.get("meta") or {}
    prog_by_id, prog_by_pkg, prog_pkgs, need_fp = {}, {}, set(), False
    try:
        from nfua_install import programs
        for pr in programs.load().get("programs", []):
            prog_by_id[pr["id"]] = pr
            r = pr.get("route") or {}
            if r.get("via") in ("archive", "deb") and r.get("package"):
                prog_by_pkg.setdefault(r["package"], pr)
                if pr["id"] in prog_ids:
                    prog_pkgs.add(r["package"])
            elif pr["id"] in prog_ids and r.get("via") == "flathub":
                need_fp = True
                if r.get("package"):
                    prog_pkgs.add(r["package"])
    except Exception:
        pass
    info = aptread.show(sorted(set(pkg_names) | prog_pkgs)) if with_details else {}
    fp_state = (False, False, set())
    if with_details and need_fp:
        try:
            from nfua_install import programs
            fp_state = programs.flatpak_state()
        except Exception:
            fp_state = (False, False, set())
    as_ix = {}
    if with_details:
        try:
            from nfua_install import appstream
            as_ix = appstream.index()
        except Exception:
            as_ix = {}
    out = []
    for c in data["categories"]:
        apps, left = [], []
        for p in c["packages"]:
            if p.startswith(PROG_PREFIX):
                pid = p[len(PROG_PREFIX):]
                pr = prog_by_id.get(pid)
                if pr is None:
                    if with_details:
                        left.append({"name": p, "why": "unknown program %s" % pid})
                    continue
                apps.append(_program_entry_dict(pr, c["id"], with_details, info, fp_state))
                continue
            d = info.get(p)
            if with_details and d is None:
                left.append({"name": p, "why": "not in the package lists"})
            elif with_details and d["snap_wrapper"]:
                left.append({"name": p, "why": "only a wrapper for a snap"})
            else:
                entry_d = dict(d) if d else {"name": p, "summary": "", "installed": None}
                m = meta.get(p) or {}
                pr = prog_by_pkg.get(p) or {}
                ax = as_ix.get(p) or {}
                entry_d["title"] = m.get("title") or pr.get("title") or ax.get("title") or p
                entry_d["display_summary"] = (
                    m.get("summary") or ax.get("summary") or pr.get("about") or entry_d.get("summary") or ""
                )
                entry_d["source"] = m.get("source") or "Archive"
                entry_d["category_id"] = c["id"]
                if ax.get("icon"):
                    entry_d["appstream_icon"] = ax["icon"]
                if m.get("flathub"):
                    entry_d["flathub_id"] = m["flathub"]
                apps.append(entry_d)
        out.append({"id": c["id"], "name": c["name"], "apps": apps, "left_out": left})
    return out


def curated(path=None):
    return list(raw(path).get("curated", []))


def entry(eid, path=None):
    return next((e for e in curated(path) if e["id"] == eid), None)


def expect_ok(e, root_=None):
    """(ok, found): the entry's expected files are there (no expectation: ok)."""
    import fnmatch
    ex = e.get("expect")
    if not ex:
        return True, None
    r = paths.test_env("NFUA_INSTALL_ROOT") if root_ is None else root_
    try:
        found = [n for n in os.listdir(r + ex["folder"]) if fnmatch.fnmatch(n, ex.get("glob", "*"))]
    except OSError:
        found = []
    return len(found) >= ex.get("min", 1), len(found)


def entry_state(e):
    """What a curated entry's page shows: installed version, available or not, component on or not, files there."""
    from nfua_install import aptread
    d = aptread.show([e["package"]]).get(e["package"])
    inst = aptread.installed().get(e["package"])
    comp = e.get("component")
    on = comp is None or comp in aptread.components()
    ok, found = expect_ok(e) if inst else (None, None)
    return {"id": e["id"], "title": e["title"], "subtitle": e.get("subtitle", ""), "note": e.get("note", ""),
            "package": e["package"], "available": d is not None, "candidate": d["version"] if d else None,
            "summary": d["summary"] if d else "", "installed": (inst or {}).get("version"),
            "status": (inst or {}).get("status"), "component": comp, "component_on": on,
            "files_ok": ok, "files_found": found, "failed_words": e.get("failed", "")}
