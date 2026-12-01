#!/usr/bin/env python3
"""Rename waves (old app names -> nfua-*): every shell row is found before AND after the renames.

The catalog is written with the new names; the old ones come from the library's rename table.
For each naming ("old": nothing renamed yet, "new": every app folder, file in it, ~/.local/bin
command and autostart file renamed) a throwaway tree is built: app folders with the scripts,
~/.local/bin commands, autostart files whose Exec uses that naming.  Checked for every shell row:
  - its autostart file, script and quit command resolve to the files that exist;
  - a process started under either naming is matched (a resident started before a rename keeps
    running under the old path until it is restarted).
Nothing outside the throwaway tree is written; the engine is read-only and runs only `systemctl show`."""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import catalog  # noqa: E402
import engine  # noqa: E402
from nfua_common import brand  # noqa: E402  (engine imported wire: the library is on the path)

PASS = 0
FAIL = []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)
        print("FAIL:", what)


TABLE = catalog.rename_table()
if not TABLE:
    print("rename: the library has no rename table; skipped")
    print("rename: 0 passed, 0 failed")
    sys.exit(0)


def pick(name, naming):
    """NAME under NAMING: the new name (first variant) or the old one (last variant)."""
    v = catalog.name_variants(name, TABLE)
    return v[0] if naming == "new" else v[-1]


def rename_path(p, naming):
    return "/".join(pick(x, naming) if x else x for x in p.split("/"))


RULES = brand.load(machine=False, local=False)                    # the library's banned-word list
SHELL = [d for d in catalog.ITEMS if d["kind"] == "xdg" and d.get("file")]
renamed = [d for d in SHELL if len(catalog.name_variants(os.path.basename(d["file"]), TABLE)) > 1]
ok(len(renamed) >= 15, "the rename table covers the shell's autostart files (%d)" % len(renamed))
for d in catalog.ITEMS:
    for k in ("file", "script", "unit"):
        v = d.get(k) or ""
        old = [x for x in v.split("/") if x and catalog.name_variants(x, TABLE)[0] != x]
        ok(not old, "%s: %s is written with the new names: %s %s" % (d["id"], k, v, old))
    ok(catalog.name_variants(d["id"], TABLE)[0] == d["id"], "%s: the id is the new name" % d["id"])
    for k in ("name", "owner", "desc"):
        v = d.get(k) or ""
        ok(not brand.terms_in(v, RULES), "%s: %s has no banned brand word: %r %s" % (d["id"], k, v, brand.terms_in(v, RULES)))


def build(naming):
    root = tempfile.mkdtemp(prefix="nfua-startup-rename-")
    home = os.path.join(root, "home")
    projects = os.path.join(home, "Claude")
    cfg = os.path.join(home, ".config")
    os.makedirs(os.path.join(cfg, "autostart"))
    os.makedirs(os.path.join(home, ".local", "bin"))
    os.makedirs(projects)
    sub = {"{home}": home, "{projects}": projects, "{config}": cfg}

    def real(s):
        for a, b in sub.items():
            s = s.replace(a, b)
        return s
    argvs = {}
    for d in SHELL:
        argv = None
        if d.get("script"):
            sp = real(rename_path(d["script"], naming))
            os.makedirs(os.path.dirname(sp), exist_ok=True)
            open(sp, "w").write("#!/bin/sh\n")
            os.chmod(sp, 0o755)
            argv = ([sp] if "/.local/bin/" in sp else ["python3", sp]) + list(d.get("match_args") or [])
        elif d.get("match"):
            m = list(d["match"])
            argv = [pick(m[0], naming)] + m[1:]
        if argv:
            argvs[d["id"]] = argv
        f = real(rename_path(d["file"], naming))
        exe = " ".join(argv) if argv else "true"
        open(f, "w").write("[Desktop Entry]\nType=Application\nName=x\nExec=%s\n" % exe)
    os.makedirs(os.path.join(cfg, engine.OLD_NAME))      # the settings folder under its old name (not migrated yet)
    with open(os.path.join(cfg, engine.OLD_NAME, "config.json"), "w") as f:    # saved under ids from before the renames
        f.write('{"version": 1, "choices": {%s: false}, "defaults": {%s: true}}'
                % tuple('"%s"' % catalog.name_variants("nfua-keys", TABLE)[-1] for _ in range(2)))
    env = {"HOME": home, "XDG_CONFIG_HOME": cfg, "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
           "XDG_CACHE_HOME": os.path.join(home, ".cache"), "NFUA_STARTUP_PROJECTS": projects,
           "XDG_CURRENT_DESKTOP": "XFCE", "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    return root, env, argvs


trees = {}
try:
    for naming in ("old", "new"):
        trees[naming] = build(naming)
    for naming in ("old", "new"):
        root, env, argvs = trees[naming]
        e = engine.Engine(env=env, readonly=True)
        items = {it["id"]: it for it in e.items}
        for d in SHELL:
            it = items.get(d["id"])
            ok(it is not None, "%s: %s: listed" % (naming, d["id"]))
            if it is None:
                continue
            ok(os.path.exists(it["file"]) and os.path.basename(it["file"]) == pick(os.path.basename(d["file"]), naming),
               "%s: %s: autostart file found: %s" % (naming, d["id"], os.path.basename(it["file"])))
            if d.get("script"):
                ok(os.path.exists(it["script"]), "%s: %s: script found: %s" % (naming, d["id"], it["script"]))
            if it.get("quit"):
                q = [a for a in it["quit"] if a.startswith("/")]
                ok(all(os.path.exists(a) for a in q), "%s: %s: quit command found: %s" % (naming, d["id"], q))
            for started in ("old", "new"):        # a process started under either naming
                argv = trees[started][2].get(d["id"])
                if not argv:
                    continue
                argv = [a.replace(trees[started][0], root) for a in argv]
                pids = e.matching_pids(it, [(4242, argv)], loose=True)
                ok(pids == [4242], "%s files, process started under the %s names: %s matched (%s)"
                   % (naming, started, d["id"], " ".join(argv).replace(root, "~")))
        old_keys = catalog.name_variants("nfua-keys", TABLE)[-1]
        ok(e.cfg["choices"].get("nfua-keys") is False and e.cfg["defaults"].get("nfua-keys") is True
           and old_keys not in e.cfg["choices"], "%s: a choice saved under the old id counts for the new one: %r" % (naming, e.cfg["choices"]))
        ok(e.item(old_keys)["id"] == "nfua-keys", "%s: the old id still finds the row (callers not moved yet)" % naming)
        old_dir = os.path.join(env["XDG_CONFIG_HOME"], engine.OLD_NAME)
        new_dir = os.path.join(env["XDG_CONFIG_HOME"], "nfua", "startup")
        ok(e.p.app_config == old_dir and not os.path.exists(new_dir),
           "%s: read-only, the old settings folder is read in place and nothing is made" % naming)
        p = engine.Paths(env)
        p.settle(migrate=True)                          # what a writing engine / install.sh does
        ok(p.app_config == new_dir and os.path.isfile(os.path.join(new_dir, "config.json"))
           and os.path.isfile(os.path.join(new_dir, ".migrated-from")) and os.path.isdir(old_dir),
           "%s: migrate copies the settings to ~/.config/nfua/startup, the old folder stays" % naming)
        e2 = engine.Engine(env=env, readonly=True)
        ok(e2.p.app_config == new_dir and e2.cfg["choices"].get("nfua-keys") is False,
           "%s: after the copy the new folder is used, with the saved choices" % naming)
        ok(all(c["argv"][:3] in (["systemctl", "--user", "show"], ["systemctl", "--system", "show"]) for c in e.run.log),
           "%s: the engine ran only `systemctl show`: %r" % (naming, [c["argv"][:3] for c in e.run.log]))
finally:
    for root, _env, _a in trees.values():
        if os.path.basename(root).startswith("nfua-startup-rename-"):
            shutil.rmtree(root)

print("rename: %d passed, %d failed" % (PASS, len(FAIL)))
sys.exit(1 if FAIL else 0)
