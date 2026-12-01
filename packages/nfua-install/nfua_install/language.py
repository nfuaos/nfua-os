"""`nfua-install --language ...`: add or remove a language for Settings > Time & language (user side).

    --language list [--json]                  generated locales, the ones in use, every locale glibc supports
    --language add LOCALE [--plan|--run]      generate the locale + install its language-support packages
    --language remove LOCALE [--plan|--run]   remove its packages (when no other locale of the language stays),
                                              comment it out of /etc/locale.gen, delete it from the archive
    [--accept-remove A,B] [--json-progress]   as with --updates: removals are red and must be accepted (exit 3)
LOCALE: de_DE, de_DE.UTF-8 or de_DE.utf8 (UTF-8 locales only). A locale in use is never removed (exit 4,
kind InUse). Changes go through the helper's Language method (password every time); refused from an automation
session; --plan works anywhere.
"""

import json
import os
import re
import sys

from nfua_common import paths
from nfua_install import aptplan, aptread, locales, names


def root():
    return paths.test_env("NFUA_INSTALL_ROOT")


def in_use():
    use = locales.in_use(root())
    for k in ("LANG", "LC_ALL", "LC_MESSAGES", "LC_TIME", "LC_NUMERIC", "LC_MONETARY", "LC_CTYPE", "LANGUAGE"):
        for item in re.split(r"[:\s]+", os.environ.get(k, "")):
            if item and item not in locales.NEVER:
                try:
                    key = locales.normalize(item, root())
                except ValueError:
                    continue
                use.setdefault(key, []).append("%s of this session" % k)
    return use


def state():
    gen = locales.generated(root())
    return {"generated": gen, "in_use": in_use(), "supported": sorted(locales.supported(root())),
            "read_only": bool(__import__("nfua_install.gate", fromlist=["gate"]).refusal())}


def _known(pkgs):
    """Only packages apt can install (a mapping may name ones that do not exist here)."""
    info = aptread.show(pkgs) if pkgs else {}
    return [p for p in pkgs if p in info]


def plan(op, locale):
    name = locales.normalize(locale, root())
    gen = locales.generated(root())
    inst = aptread.installed()
    out = {"op": op, "locale": name, "generated": name in gen, "packages": [], "source": None, "red": [],
           "apt": None, "nothing": False, "problem": None, "kind": None}
    if op == "add":
        cands, out["source"] = locales.support_packages(name)
        out["packages"] = [p for p in _known(cands) if p not in inst]
    else:
        use = in_use()
        if name in use:
            out["problem"], out["kind"] = "%s is in use (%s); it is never removed" % (name, "; ".join(use[name][:3])), \
                "InUse"
            return out
        if not locales.same_language(name, gen):
            cands, out["source"] = locales.support_packages(name, installed_too=True)
            out["packages"] = [p for p in cands if p in inst and not names.critical([p])]
        packs = locales.in_supported_d(name, root())
        if packs and not out["packages"]:
            out["problem"], out["kind"] = ("%s comes with a language pack's own list (%s) and other %s locales keep "
                                           "that pack; remove the whole language instead" %
                                           (name, ", ".join(packs), locales.language(name))), "Invalid"
            return out
    if out["packages"]:
        req = {"op": "install" if op == "add" else "remove", "packages": out["packages"],
               "accept": {"remove": [], "downgrade": []}}
        p = aptplan.simulate(req)
        out["apt"] = {"install": [e["name"] for e in p["install"]], "remove": p["remove"], "errors": p["errors"],
                      "ok": p["ok"]}
        out["red"] = aptplan.red_lines(p)
        if not p["ok"]:
            out["problem"], out["kind"] = "; ".join(p["errors"]) or "apt-get could not plan this", "Failed"
    out["nothing"] = not out["packages"] and ((op == "add") == out["generated"])
    return out


def main(argv):
    from nfua_install import client, updates
    args = list(argv)
    js = "--json-progress" in args or "--json" in args
    args = [a for a in args if a not in ("--json-progress", "--json", "--run")]
    out = updates.Out(js)
    accept = []
    plan_only = False
    pos = []
    it = iter(args)
    for x in it:
        if x == "--accept-remove":
            accept += [n for n in re.split(r"[,\s]+", next(it, "")) if n]
        elif x == "--plan":
            plan_only = True
        elif x.startswith("-"):
            print(__doc__, file=sys.stderr)
            return updates.EXIT_USAGE
        else:
            pos.append(x)
    if pos == ["list"]:
        st = state()
        if js:
            print(json.dumps(st, indent=1))
        else:
            for g in st["generated"]:
                print("%-20s%s" % (g, "  in use: " + "; ".join(st["in_use"][g]) if g in st["in_use"] else ""))
        return updates.EXIT_OK
    if len(pos) != 2 or pos[0] not in ("add", "remove"):
        print(__doc__, file=sys.stderr)
        return updates.EXIT_USAGE
    op = pos[0]
    try:
        p = plan(op, pos[1])
    except ValueError as e:
        out("error", "", None, str(e), kind="Invalid")
        return updates.EXIT_USAGE
    if p["problem"]:
        out("error", "", None, p["problem"], kind=p["kind"], plan=p)
        return updates.EXIT_REFUSED if p["kind"] in ("InUse", "Invalid") else updates.EXIT_FAILED
    out("plan", "", 100, "%s %s: %d package(s)%s" % (op, p["locale"], len(p["packages"]), "" if op == "remove" or
                                                     not p["generated"] else ", already generated"), plan=p)
    if plan_only:
        out("done", "", 100, "Plan only: nothing was changed", ok=True, plan=p)
        return updates.EXIT_OK
    if p["nothing"]:
        out("done", "", 100, "Nothing to do", ok=True, nothing=True, plan=p)
        return updates.EXIT_OK
    rm = [r[1] for r in p["red"] if r[0] in ("remove", "purge")]
    dn = [r[1] for r in p["red"] if r[0] == "downgrade"]
    unacc = {"remove": [n for n in rm if n not in accept], "downgrade": dn}
    if unacc["remove"] or unacc["downgrade"]:
        out("confirm", "", None, "These packages will be removed; confirm them first", kind="NeedsConfirmation",
            unaccepted=unacc, red=p["red"], plan=p)
        return updates.EXIT_CONFIRM
    rc = updates.refused_here(out)
    if rc is not None:
        return rc
    if not client.at_least(client.helper_version(), names.HELPER_FOR["language"]):
        out("error", "", None, client.WORDS["Outdated"], kind="Outdated")
        return updates.EXIT_REFUSED
    r = updates.Runner(out)
    out("start", "", None, "%s %s" % ("Adding" if op == "add" else "Removing", p["locale"]))
    try:
        res = r.run("Language", {"op": op, "locale": p["locale"], "packages": p["packages"],
                                 "accept": {"remove": [n for n in rm if n in accept], "downgrade": []}})
    except Exception as e:
        return updates._error(out, e)
    return updates.finish(out, "language-" + op, p["packages"] or [p["locale"]], res,
                          r.installing and bool(p["packages"]), {"locale": p["locale"]}, runner=r)
