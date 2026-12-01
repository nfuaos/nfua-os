#!/usr/bin/env python3
"""Catalog entries for Helpers: nfua-edge-grab (edge-grab.desktop + nfua-edge-grab.desktop)
and nfua-polkit-agent (nfua-polkit-agent.desktop)."""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import catalog  # noqa: E402
import engine  # noqa: E402

PASS = 0
FAIL = []


def ok(cond, what, detail=""):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL:", what, detail)


items = catalog.ITEMS
ids = [d["id"] for d in items]
ok(len(ids) == len(set(ids)), "catalog ids are unique")

by_id = {d["id"]: d for d in items}
files = {os.path.basename(d.get("file", "")) for d in items}

# ---- nfua-edge-grab
eg = by_id.get("nfua-edge-grab")
ok(eg is not None, "nfua-edge-grab is in catalog.ITEMS")
if eg:
    ok(eg.get("group") == "Helpers", "nfua-edge-grab is in Helpers", eg.get("group"))
    ok(eg.get("kind") == "xdg" and eg.get("optional") is True, "nfua-edge-grab is optional xdg", eg)
    fn = os.path.basename(eg.get("file", ""))
    pkg_fn = os.path.basename((eg.get("packaged") or {}).get("file", ""))
    variants = catalog.name_variants(fn)
    ok(fn == "nfua-edge-grab.desktop" and pkg_fn == "nfua-edge-grab.desktop",
       "nfua-edge-grab file and packaged file use nfua-edge-grab.desktop", (fn, pkg_fn))
    ok("edge-grab.desktop" in variants and "nfua-edge-grab.desktop" in variants,
       "nfua-edge-grab matches both edge-grab.desktop and nfua-edge-grab.desktop", variants)
    ok("nfua-edge-grab.desktop" in files, "nfua-edge-grab.desktop is in catalog.ITEMS files")
    ok(eg.get("match") == ["nfua-edge-grab"], "nfua-edge-grab matches the edge-grab binary", eg.get("match"))

# ---- nfua-polkit-agent
pa = by_id.get("nfua-polkit-agent")
ok(pa is not None, "nfua-polkit-agent is in catalog.ITEMS")
if pa:
    ok(pa.get("group") == "Helpers", "nfua-polkit-agent is in Helpers", pa.get("group"))
    ok(pa.get("kind") == "xdg" and pa.get("optional") is True and pa.get("essential") is True,
       "nfua-polkit-agent is optional + essential xdg", pa)
    ok(pa.get("file") == "{config}/autostart/nfua-polkit-agent.desktop",
       "nfua-polkit-agent autostart file matches install.py", pa.get("file"))
    ok("nfua-polkit-agent.desktop" in files, "nfua-polkit-agent.desktop is in catalog.ITEMS files")
    ok(pa.get("script") == "{projects}/nfua-polkit-agent/run.py" and pa.get("match_args") == ["--daemon"],
       "nfua-polkit-agent matches run.py --daemon", (pa.get("script"), pa.get("match_args")))

# ---- Engine resolution: absent (optional), user install, and packaged distro install
tmp = tempfile.mkdtemp(prefix="nfua-startup-catalog-")
try:
    def make_env(home, cfg, sysroot, projects):
        return {
            "HOME": home,
            "XDG_CONFIG_HOME": cfg,
            "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
            "XDG_CACHE_HOME": os.path.join(home, ".cache"),
            "XDG_CONFIG_DIRS": "/etc/xdg/xdg-nfua:/etc/xdg",
            "XDG_CURRENT_DESKTOP": "XFCE",
            "NFUA_STARTUP_SYSROOT": sysroot,
            "NFUA_STARTUP_PROJECTS": projects,
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        }

    # 1. Absent -> optional items are hidden and not in Other
    for sub in ("empty", "user", "pkg"):
        os.makedirs(os.path.join(tmp, sub, "home", ".config", "autostart"))
        os.makedirs(os.path.join(tmp, sub, "sysroot", "etc", "xdg", "xdg-nfua", "autostart"))
        os.makedirs(os.path.join(tmp, sub, "projects"))

    e0 = engine.Engine(env=make_env(
        os.path.join(tmp, "empty", "home"),
        os.path.join(tmp, "empty", "home", ".config"),
        os.path.join(tmp, "empty", "sysroot"),
        os.path.join(tmp, "empty", "projects"),
    ), readonly=True)
    e0_ids = {it["id"] for it in e0.items}
    ok("nfua-edge-grab" not in e0_ids and "nfua-polkit-agent" not in e0_ids,
       "absent optional items are omitted from inventory", sorted(e0_ids))

    # 2. User install (this PC): edge-grab.desktop + nfua-polkit-agent.desktop
    uhome = os.path.join(tmp, "user", "home")
    ucfg = os.path.join(uhome, ".config")
    uproj = os.path.join(tmp, "user", "projects")
    with open(os.path.join(ucfg, "autostart", "edge-grab.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Edge grab\n"
                "Exec=sh -c 'exec \"$HOME/.local/bin/edge-grab-start\" --start'\n")
    with open(os.path.join(ucfg, "autostart", "nfua-polkit-agent.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=NFUA Authentication Agent\n"
                "Exec=%s/.local/bin/nfua-polkit-agent --daemon\n" % uhome)
    eu = engine.Engine(env=make_env(uhome, ucfg, os.path.join(tmp, "user", "sysroot"), uproj), readonly=True)
    eg_u = eu.item("nfua-edge-grab")
    pa_u = eu.item("nfua-polkit-agent")
    ok(os.path.basename(eg_u["file"]) == "edge-grab.desktop" and eu.installed(eg_u),
       "user install resolves edge-grab.desktop", eg_u["file"])
    ok(os.path.basename(pa_u["file"]) == "nfua-polkit-agent.desktop" and eu.installed(pa_u) and pa_u.get("essential"),
       "user install resolves nfua-polkit-agent.desktop as essential", pa_u["file"])
    ok(eu.matching_pids(eg_u, [(101, [os.path.join(uproj, "nfua-edge-grab", "edge-grab")])]) == [101],
       "user edge-grab process matched")
    ok(eu.matching_pids(pa_u, [(102, ["/usr/bin/python3", os.path.join(uproj, "nfua-polkit-agent", "run.py"), "--daemon"])]) == [102],
       "user nfua-polkit-agent process matched")

    # 3. Packaged install: nfua-edge-grab.desktop + nfua-polkit-agent.desktop under /etc/xdg/xdg-nfua/autostart
    phome = os.path.join(tmp, "pkg", "home")
    pcfg = os.path.join(phome, ".config")
    psys = os.path.join(tmp, "pkg", "sysroot")
    pproj = os.path.join(tmp, "pkg", "projects")
    pauto = os.path.join(psys, "etc", "xdg", "xdg-nfua", "autostart")
    with open(os.path.join(pauto, "nfua-edge-grab.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=Edge grab\nExec=nfua-edge-grab --start\n")
    with open(os.path.join(pauto, "nfua-polkit-agent.desktop"), "w") as f:
        f.write("[Desktop Entry]\nType=Application\nName=NFUA Authentication Agent\nExec=nfua-polkit-agent --daemon\n")
    ep = engine.Engine(env=make_env(phome, pcfg, psys, pproj), readonly=True)
    eg_p = ep.item("nfua-edge-grab")
    pa_p = ep.item("nfua-polkit-agent")
    ok(os.path.basename(eg_p["file"]) == "nfua-edge-grab.desktop" and ep.installed(eg_p) and bool(eg_p.get("sys_file")),
       "packaged install resolves nfua-edge-grab.desktop", (eg_p["file"], eg_p.get("sys_file")))
    ok(os.path.basename(pa_p["file"]) == "nfua-polkit-agent.desktop" and ep.installed(pa_p) and bool(pa_p.get("sys_file")),
       "packaged install resolves nfua-polkit-agent.desktop", (pa_p["file"], pa_p.get("sys_file")))
    ok(ep.matching_pids(eg_p, [(201, ["/usr/lib/nfua/nfua-edge-grab/edge-grab"])]) == [201],
       "packaged edge-grab process matched")
    ok(ep.matching_pids(pa_p, [(202, ["/usr/bin/python3", os.path.join(pproj, "nfua-polkit-agent", "run.py"), "--daemon"])]) == [202],
       "packaged nfua-polkit-agent process matched")

    # 4. M4 Helpers (nfua-presets, nfua-sticky, nfua-overlay)
    for m4 in ("nfua-presets", "nfua-sticky", "nfua-overlay"):
        d = by_id.get(m4)
        ok(d is not None and d.get("group") == "Helpers" and d.get("optional") is True,
           "%s is optional Helpers item" % m4, d)
    ov = by_id.get("nfua-overlay")
    if ov:
        ok(ep.matching_pids(ov, [(301, ["/usr/lib/nfua/nfua-overlay/nfua-overlay-x", "--bind", "panel=8:z", "--corner", "top-right"])]) == [301],
           "nfua-overlay-x process matched with variable arguments")
finally:
    if os.path.basename(tmp).startswith("nfua-startup-catalog-"):
        shutil.rmtree(tmp, ignore_errors=True)

print("catalog: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
