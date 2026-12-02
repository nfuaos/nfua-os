"""Command line of App Installer. Everything here only reads, except `--updates` (the update engine that
Settings > Update drives: each change through the root helper and its password prompt, refused from an
automation session); other changes are made in the window.

    nfua-install                              the window (Apps)
    nfua-install FILE.deb                     the window with that package file
    nfua-install --page browse|updates|extras|sources
    nfua-install --page extras --select ID [ID...]
                                              Components & Extras with those parts or bundles ticked (ids as in
                                              --extras --json; unknown ids are left out with a note). Nothing
                                              installs until you press Install there.
    nfua-install --list [--json]              the updates waiting (from the last check: nothing is downloaded),
                                              held packages, the time of the last check
    nfua-install --search TEXT... [--json]    search: well-known programs first (catalog/programs.json), then
                                              apps (the archive's AppStream data: display name, summary), other
                                              packages, developer packages (libraries, -dev, -doc, plugins,
                                              bindings); --json rows carry "kind": app | other | developer
    nfua-install --maker-updates [--check] [--json]
                                              programs installed as their maker's package (Discord, Zoom, VS
                                              Code) with a newer version: what the last check found; --check
                                              asks the makers now (version only, no download; not from an
                                              automation session)
    nfua-install --maker-updates --sync      the user timer that checks makers' versions on the automatic-
                                              updates schedule: there while automatic updates are on, else
                                              removed (--check --notify is what it runs: one notification,
                                              never a download)
    nfua-install --gaming [--json]            the Gaming tab: sections and their programs with route and state
    nfua-install --ge-proton [--check] [--json]
                                              installed GE-Proton builds and latest available version (--check
                                              asks GitHub now; refused from an automation session)
    nfua-install --install-ge-proton          open App Installer on Gaming/Updates to install or update GE-Proton
    nfua-install --programs TEXT... [--json]  only the well-known programs a search shows on top, with their
                                              route (archive / Flathub / the maker's .deb); no network
    nfua-install --alternatives TEXT... [--json]
                                              what search shows above the results for a program that is not
                                              made for Linux (catalog/alternatives.json), or nothing
    nfua-install --show NAME [--json]         details of a package
    nfua-install --plan OP [NAME... | FILE]   what apt would do (apt-get -s), JSON; OP: install remove purge
                                              update update-all deb autoremove
    nfua-install --inspect FILE [--json]      what is in a package file (.deb) or an AppImage (never run)
    nfua-install --appimages [--json]         the AppImages installed with App Installer
    nfua-install --extras [ID...] [--json]    Components & Extras and bundles with their state and a one-line
                                              about; with ids: what installing them would do (packages, commands)
    nfua-install --flatpak [--json]           Flatpak: on or off, Flathub added or not, the apps installed for you
    nfua-install --catalog [--json]           curated entries (with their state) and the featured apps by category
    nfua-install --page browse --entry ID     Browse apps with a curated entry shown (e.g. classic-web-fonts);
                                              nothing installs before Install
    nfua-install --page browse --package NAME Browse apps with that package's details open (a search for it when
                                              no package has exactly that name); nothing installs before Install
    nfua-install --history [--json]           the jobs this window ran
    nfua-install --updates ACTION ...         the update engine (Settings > Update drives it):
                                              check | list | install [NAME...] | undo SET | clean --plan|--run |
                                              auto --get|--set KEY=VALUE... | history | hooks;
                                              --json-progress for JSON lines (nfua-install --updates --help)
    nfua-install --packages --install A,B[:i386] --remove C,D [--accept-remove LIST] [--accept-downgrade LIST]
                 --reason TEXT --from APP [--plan] [--json-progress]
                                              one headless package job for other programs (a driver switch):
                                              installs and removals in ONE helper run, one password, red lines,
                                              its own update set (Undo), hooks; output as --updates install
    nfua-install --language list | add LOCALE | remove LOCALE [--plan|--run] [--json-progress]
                                              languages for Settings (locale + language-support packages;
                                              nfua-install --language --help)
    nfua-install --status                     JSON: version, helper installed, read-only or not, running
    nfua-install --version
"""

import json
import os
import re
import sys

from nfua_install import aptplan, gate, names

USAGE = __doc__
PAGES = ("browse", "apps", "updates", "extras", "sources", "appimages", "flatpak", "history", "gaming")
SELECT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:+-]{0,63}")


def clean_id(x):
    """An id from --select as it may travel to a running window (one line, tab-separated) and be shown in a
    note: printable, no tab or line break, at most 64 characters. Real ids pass unchanged."""
    if SELECT_ID.fullmatch(x):
        return x
    x = "".join(ch if ch.isprintable() and ch != "\t" else "?" for ch in x)
    return (x[:63] + "\u2026") if len(x) > 64 else (x or "?")


def fmt_size(n):
    try:
        from nfua_common import fmt
        return fmt.size(n)
    except Exception:
        return "%d bytes" % n


def fmt_time(t):
    if not t:
        return "never"
    try:
        from nfua_common import fmt
        return fmt.datetime(t)
    except Exception:
        import time
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def parse(argv):
    a = {"mode": None, "json": False, "args": [], "page": None, "file": None, "select": None, "entry": None,
         "package": None, "install_ge_proton": False}
    it = iter(argv)
    taking = False                      # after --select: the ids that follow
    for x in it:
        if taking and not x.startswith("-"):
            a["select"].append(clean_id(x))
            continue
        taking = False
        if x == "--package":
            p = next(it, None)
            if p is None or a["package"] is not None or not names.valid_package(p):
                raise SystemExit(2)
            a["package"] = p
            continue
        if x == "--entry":
            e = next(it, None)
            if e is None or a["entry"] is not None or not SELECT_ID.fullmatch(e):
                raise SystemExit(2)
            a["entry"] = e
            continue
        if x == "--select":
            if a["select"] is not None:
                raise SystemExit(2)
            a["select"], taking = [], True
        elif x == "--install-ge-proton":
            if a["mode"] or a["file"] or a["entry"] is not None or a["package"] is not None or a["select"] is not None:
                raise SystemExit(2)
            a["install_ge_proton"] = True
            a["page"] = a["page"] or "gaming"
        elif x in ("--list", "--search", "--programs", "--maker-updates", "--gaming", "--ge-proton", "--resolve",
                   "--winboat", "--alternatives", "--show", "--plan", "--status", "--version", "--catalog", "--history",
                   "--help", "--inspect", "--appimages", "--extras", "--flatpak"):
            if a["mode"] or a["install_ge_proton"]:
                raise SystemExit(2)
            a["mode"] = x[2:]
        elif x == "--json":
            a["json"] = True
        elif x in ("--check", "--notify", "--sync") and a["mode"] == "maker-updates":
            a["args"].append(x)
        elif x == "--check" and a["mode"] == "ge-proton":
            a["args"].append(x)
        elif x == "--page":
            p = next(it, None)
            if p not in PAGES:
                raise SystemExit(2)
            a["page"] = p
        elif x.startswith("--page="):
            if x[7:] not in PAGES:
                raise SystemExit(2)
            a["page"] = x[7:]
        elif x.startswith("-") and x != "-":
            raise SystemExit(2)
        elif a["mode"] in ("search", "programs", "alternatives", "show", "plan", "inspect", "extras", "resolve"):
            a["args"].append(x)
        elif a["mode"] is None and a["file"] is None and not a["install_ge_proton"]:
            a["file"] = x
        else:
            raise SystemExit(2)
    if a["entry"] is not None or a["package"] is not None:
        if a["mode"] or a["file"] or a["select"] is not None or a["install_ge_proton"] or a["page"] not in (None, "browse", "apps") or \
                (a["entry"] is not None and a["package"] is not None):
            raise SystemExit(2)
        a["page"] = "browse"
    if a["select"] is not None:
        if not a["select"] or a["mode"] or a["file"] or a["install_ge_proton"] or a["page"] not in (None, "extras"):
            raise SystemExit(2)
        a["page"] = "extras"
    return a


def kind_of(path):
    """"deb", "appimage" or None, by the file's first bytes (the name does not decide)."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return "deb" if path.endswith(".deb") else ("appimage" if path.lower().endswith(".appimage") else None)
    if head.startswith(b"!<arch>\ndebian"):
        return "deb"
    if head[:4] == b"\x7fELF" and head[8:10] == b"AI":
        return "appimage"
    return None


def inspect_file(path):
    k = kind_of(path)
    if k == "deb":
        from nfua_install import debfile
        info = debfile.inspect(path)
        f = info.get("fields", {})
        info.update(kind="deb", name=f.get("Package"), version=f.get("Version"))
        return info
    if k == "appimage":
        from nfua_install import appimage
        info = appimage.inspect(path)
        appimage.cleanup(info)
        info.pop("work", None)
        info["icon"] = bool(info.get("icon"))
        return info
    return {"path": path, "kind": None, "problems": ["This is neither a package file (.deb) nor an AppImage."]}


def plan_request(args):
    if not args or args[0] not in names.CHANGE_OPS:
        raise ValueError("--plan needs an operation: %s" % " ".join(names.CHANGE_OPS))
    op, rest = args[0], args[1:]
    req = {"op": op, "packages": [], "accept": {"remove": [], "downgrade": []}, "token": "0" * 32}
    if op == "deb":
        if len(rest) != 1:
            raise ValueError("--plan deb needs one package file")
        req["deb"] = os.path.realpath(rest[0])
        req["sha256"] = "0" * 64
    elif op in names.NEEDS_PACKAGES:
        req["packages"] = rest
    elif rest:
        raise ValueError("%s takes no names" % op)
    req = names.check_request(req)
    return req


def main(argv):
    if argv[:1] == ["--updates"]:
        from nfua_install import updates
        return updates.main(argv[1:])
    if argv[:1] == ["--packages"]:
        from nfua_install import packages
        return packages.main(argv[1:])
    if argv[:1] == ["--language"]:
        from nfua_install import language
        return language.main(argv[1:])
    try:
        a = parse(argv)
    except SystemExit:
        print(USAGE, file=sys.stderr)
        return 2
    if a["mode"] is None:
        return None                                    # the window
    if a["mode"] == "help":
        print(USAGE)
        return 0
    if a["mode"] == "version":
        print(names.VERSION)
        return 0
    from nfua_install import aptread
    try:
        if a["mode"] == "status":
            from nfua_install import client
            pid = None
            try:
                from nfua_common import instance
                pid = instance.lock_pid(names.APP)
            except Exception:
                pass
            print(json.dumps({"app": names.APP, "name": names.NAME, "version": names.VERSION,
                              "read_only": bool(gate.refusal()), "helper": client.installed(),
                              "running": bool(pid), "pid": pid, "auto_updates": False}, indent=1))
            return 0
        if a["mode"] == "list":
            u = aptread.updates()
            p = u["plan"]
            if a["json"]:
                print(json.dumps({"last_checked": u["last_checked"], "updates": p["upgrade"], "new": p["install"],
                                  "kept_back": p["kept_back"], "phased": p["phased"], "held": u["held"],
                                  "autoremovable": p["autoremovable"], "errors": p["errors"]}, indent=1))
                return 0 if p["ok"] else 1
            print("Last checked: %s" % fmt_time(u["last_checked"]))
            for e in p["upgrade"]:
                print("  %-40s %s -> %s%s" % (e["name"], e["from"], e["version"], "  (security)" if e["security"]
                                              else ""))
            for e in p["install"]:
                print("  %-40s new %s" % (e["name"], e["version"]))
            if p["kept_back"] or p["phased"]:
                print("Not now: %s" % ", ".join(p["kept_back"] + p["phased"]))
            if u["held"]:
                print("Held (stay as they are): %s" % ", ".join(u["held"]))
            print("%d update(s) waiting" % (len(p["upgrade"]) + len(p["install"])))
            return 0 if p["ok"] else 1
        if a["mode"] == "alternatives":
            from nfua_install import alternatives, flatpak
            text = " ".join(a["args"])
            rows = aptread.search(text) if text else []
            c = alternatives.card(text, [r["name"] for r in rows],
                                  flatpak_on=lambda: flatpak.available() and flatpak.has_flathub())
            if a["json"]:
                print(json.dumps(c, indent=1))
            elif c:
                print(c["text"])
                for it in c["items"]:
                    print("  %-28s %-24s %s" % (it["title"], it["badge"], it.get("url", it.get("about", ""))))
            return 0 if c else 1
        if a["mode"] == "maker-updates":
            from nfua_install import makerauto, programs
            if "--sync" in a["args"]:
                r = makerauto.sync()
                if r.get("refused"):
                    print("nfua-install: %s" % gate.refusal(), file=sys.stderr)
                    return 4
                print(json.dumps(r) if a["json"] else "makers' update checks: %s" % ("on (with automatic updates)"
                                                                                      if r["on"] else "off"))
                return 0
            if "--notify" in a["args"]:                   # the user timer: only while automatic updates are on
                from nfua_install import autoconf
                st = autoconf.state()
                if not (st.get("enabled") and (st.get("timer") or {}).get("enabled")):
                    makerauto.sync(st)
                    print("Automatic updates are off: the makers' check timer was removed.")
                    return 0
            if "--check" in a["args"]:
                try:
                    d = programs.check_updates()
                except programs.Problem as e:
                    print("nfua-install: %s" % e, file=sys.stderr)
                    return 4
                if "--notify" in a["args"]:
                    makerauto.notify(d["rows"])
            else:
                d = programs.saved_updates()
            if a["json"]:
                print(json.dumps(d, indent=1))
            else:
                for r in d["rows"]:
                    print("%-24s %-16s -> %s" % (r["title"], r["installed"], r["new"] or "can't check (%s)" %
                                                 r.get("why", "")))
                for pr in d.get("problems", []):
                    print("could not ask: %s" % pr)
                if not any(r["new"] for r in d["rows"]):
                    print("No newer version found%s." % ("" if d["checked"] else " (not checked yet)"))
            return 0
        if a["mode"] == "gaming":
            from nfua_install import programs
            data = programs.load()
            secs = programs.gaming()
            entries = [programs.entry(i, data) for sec in secs for i in sec["programs"]]
            pkgs = sorted({pk for p in entries if p for pk in programs.route_packages(p.get("route"))})
            inst_map = aptread.installed()
            batch = programs._call_show(pkgs, inst=inst_map) if pkgs else {}
            show_fn = lambda ps, _b=batch: {k: _b[k] for k in ps if k in _b}
            fp = programs.flatpak_state()
            fp_fn = lambda fp=fp: fp
            out = []
            for sec in secs:
                out.append({"id": sec["id"], "name": sec["name"],
                            "programs": [programs.state(programs.entry(i, data), show=show_fn,
                                                        installed=inst_map, flatpak_state=fp_fn)
                                         for i in sec["programs"]]})
            if a["json"]:
                print(json.dumps(out, indent=1))
            else:
                for sec in out:
                    print("%s:" % sec["name"])
                    for p in sec["programs"]:
                        print("%s %-22s %-24s %s" % ("*" if p["installed"] else " ", p["title"], p["badge"],
                                                     p["where"]))
            return 0
        if a["mode"] == "ge-proton":
            from nfua_install import geproton
            if "--check" in a["args"]:
                try:
                    st = geproton.check_updates()
                except geproton.Problem as e:
                    print("nfua-install: %s" % e, file=sys.stderr)
                    return 4 if gate.refusal() else 1
            else:
                st = geproton.status()
            if a["json"]:
                print(json.dumps(st, indent=1))
            else:
                inst = st["installed"]
                print("GE-Proton compatibility tools dir: %s" % st["compat_dir"])
                if inst:
                    for b in inst:
                        print("  * %s (%s)" % (b["tag"], b["path"]))
                else:
                    print("  (none installed)")
                avail = st.get("latest_available")
                if avail:
                    print("Latest release: %s%s" % (
                        avail["tag"], " (update available)" if st["update_available"] else " (up to date)"))
                else:
                    print("Latest release: not checked yet (run with --check)")
            return 0
        if a["mode"] == "resolve":
            from nfua_install import resolve_setup
            if len(a["args"]) > 1:
                print("nfua-install --resolve: pass at most one local .zip path", file=sys.stderr)
                return 2
            try:
                plan = resolve_setup.plan_install(zip_path=a["args"][0] if a["args"] else None)
            except resolve_setup.Problem as e:
                print("nfua-install: %s" % e, file=sys.stderr)
                return 1
            if a["json"]:
                print(json.dumps(plan, indent=1))
            else:
                st = plan["status"]
                print("DaVinci Resolve: %s" % ("installed (%s)" % st["edition"] if st["installed"] else "not installed"))
                print("GPU OpenCL ICD: %s" % plan["packages"]["opencl_icd"])
                if plan["archive"]:
                    print("Archive: %s %s (%s)" % (plan["archive"]["edition"], plan["archive"]["version"],
                                                   plan["archive"]["run_name"]))
            return 0
        if a["mode"] == "winboat":
            from nfua_install import winboat
            st = winboat.check_prereqs()
            if a["json"]:
                print(json.dumps(st, indent=1))
            else:
                for line in st["summary_lines"]:
                    print(line)
                if st["guidance"]:
                    print(st["guidance"])
            return 0
        if a["mode"] == "programs":
            from nfua_install import programs
            c = programs.card(" ".join(a["args"]))
            if a["json"]:
                print(json.dumps(c, indent=1))
            else:
                for p in c:
                    print("%-24s %-26s %s" % (p["title"], p["badge"], p["where"]))
            return 0 if c else 1
        if a["mode"] == "search":
            from nfua_install import appstream, programs
            text = " ".join(a["args"])
            rows = aptread.search(text)
            try:
                g = appstream.group(rows, text)
            except Exception:                             # the AppStream data is only a help
                g = {"apps": [], "other": [dict(r, kind="other") for r in rows], "developer": []}
            try:
                progs = programs.card(text)
            except Exception:
                progs = []
            if a["json"]:
                print(json.dumps(g["apps"] + g["other"] + g["developer"], indent=1))
            else:
                printed = bool(progs)
                if progs:
                    print("Programs:")
                    for p in progs:
                        print("%s %-36s %s · %s" % ("*" if p["installed"] else " ", p["title"], p["about"],
                                                    p["where"]))
                for title, key in (("Apps", "apps"), ("Other packages", "other"),
                                   ("Developer packages (%d)" % len(g["developer"]), "developer")):
                    if not g[key]:
                        continue
                    if printed:
                        print()
                    printed = True
                    print("%s:" % title)
                    for r in g[key]:
                        name = r["name"] if key != "apps" or r["title"] == r["name"] else \
                            "%s (%s)" % (r["title"], r["name"])
                        print("%s %-36s %s" % ("*" if r["installed"] else " ", name,
                                               r.get("app_summary") or r["summary"]))
            return 0 if rows or progs else 1
        if a["mode"] == "show":
            if len(a["args"]) != 1 or not names.valid_package(a["args"][0]):
                print("nfua-install --show: name one package", file=sys.stderr)
                return 2
            d = aptread.show(a["args"]).get(a["args"][0])
            if d is None:
                print("nfua-install: no package %s" % a["args"][0], file=sys.stderr)
                return 1
            if a["json"]:
                print(json.dumps(d, indent=1))
            else:
                for k in ("name", "version", "installed", "summary", "section", "homepage"):
                    print("%-10s %s" % (k + ":", d[k] or "-"))
                print("download:  %s, on disk %s" % (fmt_size(d["size"]), fmt_size(d["installed_size"])))
                print()
                print(d["description"])
            return 0
        if a["mode"] == "plan":
            req = plan_request(a["args"])
            plan = aptplan.simulate(req, deb_path=req.get("deb"))
            plan["red"] = aptplan.red_lines(plan)
            print(json.dumps(plan, indent=1))
            return 0 if plan["ok"] else 1
        if a["mode"] == "catalog":
            from nfua_install import catalog, programs
            feat_raw = catalog.raw()
            cur_raw = list(feat_raw.get("curated", []))
            pdata = programs.load()
            all_pkgs = {e["package"] for e in cur_raw if e.get("package")}
            for c in feat_raw.get("categories", ()):
                for p in c.get("packages", ()):
                    if not p.startswith(catalog.PROG_PREFIX):
                        all_pkgs.add(p)
            for pr in pdata.get("programs", ()):
                all_pkgs.update(programs.route_packages(pr.get("route")))
            inst_map = aptread.installed()
            batch = programs._call_show(sorted(all_pkgs), inst=inst_map) if all_pkgs else {}
            show_fn = lambda ps, _b=batch: {k: _b[k] for k in ps if k in _b}
            comps = aptread.components()
            cats = catalog.load(with_details=True, show=show_fn, installed=inst_map, programs_data=pdata)
            cur = [catalog.entry_state(e, show=show_fn, installed=inst_map, components=comps) for e in cur_raw]
            if a["json"]:
                print(json.dumps({"curated": cur, "categories": cats}, indent=1))
            else:
                for e in cur:
                    print("* %s: %s [%s%s]" % (e["title"], e["subtitle"], e["package"],
                                              ", installed %s" % e["installed"] if e["installed"] else ""))
                for c in cats:
                    print(c["name"])
                    for e in c["apps"]:
                        print("  %s %-24s %s" % ("*" if e["installed"] else " ", e["name"], e["summary"]))
            return 0
        if a["mode"] == "inspect":
            if len(a["args"]) != 1:
                print("nfua-install --inspect: name one file", file=sys.stderr)
                return 2
            info = inspect_file(os.path.abspath(a["args"][0]))
            if a["json"]:
                print(json.dumps(info, indent=1))
            else:
                for k in ("kind", "name", "version", "size", "sha256", "update"):
                    if info.get(k) not in (None, ""):
                        print("%-8s %s" % (k + ":", info[k]))
                for p in info.get("problems", []):
                    print("problem: %s" % p)
            return 1 if info.get("problems") else 0
        if a["mode"] == "appimages":
            from nfua_install import appimage
            rows = appimage.installed()
            if a["json"]:
                print(json.dumps(rows, indent=1))
            else:
                for r in rows:
                    print("%-24s %-10s %s%s" % (r["name"], r.get("version") or "", r["file"],
                                               "" if r["present"] else "  (missing)"))
            return 0
        if a["mode"] == "flatpak":
            from nfua_install import flatpak
            on = flatpak.available()
            out = {"on": on, "flathub": on and flatpak.has_flathub(), "remotes": flatpak.remotes() if on else [],
                   "installed": flatpak.installed() if on else []}
            if a["json"]:
                print(json.dumps(out, indent=1))
            else:
                print("Flatpak: %s; Flathub: %s" % ("on" if on else "off (not installed)",
                                                     "added" if out["flathub"] else "not added"))
                for r in out["installed"]:
                    print("  %-36s %s" % (r["name"], r["version"]))
            return 0
        if a["mode"] == "extras":
            from nfua_install import extras
            data = extras.load()
            inst = aptread.installed()
            if a["args"]:
                out = extras.plan(a["args"], inst, data)
            else:
                comps = []
                for c in data["components"]:
                    st = extras.state(c, inst)
                    comps.append(dict(id=c["id"], name=c["name"], about=c.get("about", ""), state=st[0],
                                      detail=st[1]))
                out = {"components": comps,
                       "bundles": [dict(id=b["id"], name=b["name"], about=b.get("about", ""), parts=b["parts"])
                                   for b in data["bundles"]]}
            if a["json"]:
                print(json.dumps(out, indent=1))
            elif a["args"]:
                print("packages: %s" % (" ".join(out["apt"]) or "none"))
                for s_ in out["steps"]:
                    print("then: %s" % " ".join(s_["argv"]))
                for u in out["unavailable"]:
                    print("not available: %s" % u)
            else:
                for c in out["components"]:
                    print("%-36s %s%s" % (c["name"], c["state"], "  (%s)" % c["detail"] if c["detail"] else ""))
                for b in out["bundles"]:
                    print("bundle %-29s %s" % (b["name"], ", ".join(b["parts"])))
            return 0
        if a["mode"] == "history":
            from nfua_install import history
            rows = history.read()
            if a["json"]:
                print(json.dumps(rows, indent=1))
            else:
                for r in rows:
                    print("%s  %-10s %-6s %s" % (fmt_time(r["t"]), r["op"], "ok" if r["ok"] else "failed",
                                                " ".join(r["packages"])))
            return 0
    except (ValueError, names.Invalid) as e:
        print("nfua-install: %s" % e, file=sys.stderr)
        return 1
    return 2
