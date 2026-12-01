"""The model on the stand-in machine: inventory, protected set, simulation, refusals, the exact
command lines, the Trash fence, repair, the log. No screen. Every package tool here is a
stand-in (tests/fakebin.py); nothing outside the scratch folder is touched."""

import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))
import fixture   # noqa: E402

work = tempfile.mkdtemp(prefix="programs-model-", dir=os.environ.get("W") or None)
ROOT, HOME = os.path.join(work, "root"), os.path.join(work, "home")
fixture.build(ROOT, HOME)
os.environ.update(NFUA_PROGRAMS_ROOT=ROOT, NFUA_PROGRAMS_BIN=ROOT + "/bin", NFUA_PROGRAMS_SHELL_DIR=HOME + "/shell", HOME=HOME,
                  XDG_DATA_HOME=HOME + "/.local/share", XDG_CONFIG_HOME=HOME + "/.config")
os.environ.pop("NFUA_PROGRAMS_READONLY", None)

import wire      # noqa: E402,F401
from nfua_common.testing.check import Checks   # noqa: E402
import aptlog    # noqa: E402
import inventory  # noqa: E402
import protect   # noqa: E402
import tools     # noqa: E402
import uninstall  # noqa: E402

t = Checks("model")
t.section = lambda name: print("# " + name, flush=True)


def db():
    with open(ROOT + "/fakedb.json") as f:
        return json.load(f)


def set_db(**kw):
    d = db()
    d.update(kw)
    with open(ROOT + "/fakedb.json", "w") as f:
        json.dump(d, f)


def calls(tool=None):
    out = []
    with open(ROOT + "/calls.log") as f:
        for line in f:
            c = json.loads(line)
            if tool is None or c["tool"] == tool:
                out.append(c)
    return out


def fresh():
    inv = inventory.scan()
    pr = protect.Protection(inv)
    pr.read_session()
    pr.mark()
    return inv, pr


def run(step):
    r = subprocess.run(step.argv, capture_output=True, text=True, env=tools.read_env())
    return r.returncode, r.stdout + r.stderr


# ------------------------------------------------------------------ the fence
t.section("fence")
t.ok(tools.SANDBOX and tools.tool("apt-get") == ROOT + "/bin/apt-get", "sandbox: apt-get is the stand-in")
t.ok(tools.tool("sudo") == ROOT + "/bin/sudo", "sandbox: sudo is the stand-in")
t.ok(tools.tool("pkexec") == ROOT + "/bin/pkexec", "sandbox: pkexec is the stand-in (never the real one)")
t.eq(tools.REAL.get("pkexec"), "/usr/bin/pkexec", "outside a sandbox root steps use the fixed pkexec path")
t.ok("sudo" not in tools.REAL, "outside a sandbox sudo is not one of the tools at all (X1: polkit, not sudo -n)")
os.rename(ROOT + "/bin/snap", ROOT + "/bin/snap.off")
t.ok(tools.tool("snap") is None, "a tool missing from the stand-in folder is 'not installed', never the real one")
os.rename(ROOT + "/bin/snap.off", ROOT + "/bin/snap")
os.environ["NFUA_PROGRAMS_READONLY"] = "1"
t.eq(tools.may_change()[0], False, "read-only run: no change allowed")
del os.environ["NFUA_PROGRAMS_READONLY"]
t.eq(tools.may_change()[0], True, "sandbox without the read-only mark: stand-in changes allowed")


def gate(extra):
    """may_change() of a fresh process on the REAL system side (no sandbox root): only asked,
    nothing is run or changed."""
    env = {"PATH": "/usr/bin:/bin", "HOME": HOME, "NFUA_COMMON": os.environ.get("NFUA_COMMON", "")}
    env.update(extra)
    r = subprocess.run([sys.executable, "-c", "import tools; a, why = tools.may_change(); print(a, why)"],
                       cwd=HERE, env=env, capture_output=True, text=True, timeout=30)
    return r.stdout.strip() or r.stderr.strip()


out = gate({"CLAUDECODE": "1"})
t.ok(out.startswith("False") and ("%s (CLAUDECODE)" % tools.automation.label()) in out,
     "the real system from an automation session: no change allowed", out)
out = gate({"CLAUDE_ANYTHING": "x"})
t.ok(out.startswith("False"), "... any CLAUDE* variable closes the gate", out)
for k, v in (("ANTIGRAVITY_AGENT", "1"), ("AGY_ACCOUNT", "x")):
    out = gate({k: v})
    t.ok(out.startswith("False") and ("%s (%s)" % (tools.automation.label(), k)) in out,
         "... %s closes the gate identically" % k, out)
out = gate({"NFUA_PROGRAMS_READONLY": "1"})
t.ok(out.startswith("False") and "read-only" in out, "the real system with the read-only mark: no change allowed", out)
t.ok(gate({}).startswith("True"), "the real system started from the desktop (no CLAUDE* variable): the user may change")

# ------------------------------------------------------------------ inventory
t.section("inventory")
inv, pr = fresh()
rows = {p.name: p for p in inv.programs if not p.system}
t.eq(sorted(rows), sorted([
    "Big Suite", "Calculator", "Claude", "Counter-Strike 2", "Example Browser", "Example Paint", "Example Viewer",
    "Fail App", "Hand Tool", "Held App", "Hello Snap", "Local Deb", "Media Player (mine)", "Notes", "Old Game", "Sketch",
    "Swapper", "Theme Pack", "Vendor Suite", "Taskbar", "cli-tool", "Video Tool", "nolauncher"]),
     "exactly the programs a user would recognise")
c = inv.counts()
t.eq(c["by_kind"], {"deb": 10, "snap": 1, "flatpak": 2, "appimage": 1, "folder": 5, "shell": 2, "steam": 1},
     "counts by kind")
sysnames = {p.name for p in inv.programs if p.system}
t.ok({"libc6", "xfwm4", "base-cli", "libdev-thing-dev", "nolauncher-auto", "bigsuite-part01", "python3-pyqt6",
      "snapd", "core22", "Freedesktop Platform", "Proton Experimental", "libmulti1"} <= sysnames,
     "libraries, base packages, the installer's packages, -dev packages and runtimes are system components")
t.ok("oldconf" not in sysnames and "oldconf" not in rows, "a package with only configuration files left is not listed")
t.ok("Window Manager" not in rows, "a settings page of the desktop does not make its package a program")
t.ok("Hidden Helper" not in rows, "NoDisplay launchers make no row")
n = rows["Notes"]
t.eq((n.kind, n.packages, n.version), ("deb", ["notes-app"], "2:4.5.1-0ubuntu2"), "deb row: package and version as dpkg says")
t.eq(n.size, 5400 * 1024, "deb size from Installed-Size")
t.eq(n.installed, os.stat(ROOT + "/var/lib/dpkg/info/notes-app.list").st_mtime, "Installed On = time of the dpkg file list")
t.eq(n.homepage, "https://notes.example/help", "homepage for the help link")
t.eq(rows["Media Player (mine)"].packages, ["media-player"], "a user launcher over a packaged one keeps the package as owner")
t.eq((c["programs"], c["tools"]), (22, 1), "22 applications in the default view, 1 tool the user installed")
t.ok(rows["cli-tool"].tool and not rows["cli-tool"].system, "a package installed by name without a launcher is a 'tool', not an application")
t.ok(not rows["Notes"].tool and not rows["Hand Tool"].tool and not rows["Calculator"].tool, "programs with a launcher, folders and shell apps are applications")
x = inv.find("deb:xdotool")
t.ok(x.system and not x.tool and x.protected, "a protected package without a launcher, even installed by name, is a system component")
t.eq(rows["cli-tool"].launchers, [], "a package without launcher, installed on purpose (apt history), is a row")
pub = inventory.publishers([p.packages[0] for p in rows.values() if p.kind == "deb"])
t.eq(pub.get("browser-stable"), "Example LLC", "publisher = Origin of the repository (apt-cache policy)")
t.eq(pub.get("notes-app"), "Ubuntu", "archive packages: Ubuntu")
t.ok("localdeb" not in pub, "a package from a local file has no repository")
t.eq(rows["Local Deb"].publisher, "Parsnip Cloud, Inc.", "... its publisher is the maintainer's name")
t.eq(inventory.maintainer_name("Ubuntu Developers <ubuntu-devel-discuss@lists.ubuntu.com>"), "Ubuntu", "maintainer in human form")
h = rows["Hand Tool"]
t.eq((h.kind, h.path), ("folder", HOME + "/.local/opt/handtool"), "hand-installed folder found through its start script")
t.eq([w for p, w in h.files], ["the program folder", "launcher", "start script", "icon"],
     "its launcher, start script and icon go with it")
t.ok(inventory.folder_size(h.path) >= 300000, "folder size is counted")
s = rows["Sketch"]
t.eq((s.kind, s.version, s.size), ("appimage", "1.2.3", os.path.getsize(HOME + "/Applications/Sketch-1.2.3.AppImage")),
     "AppImage: version from the file name, size of the file")
og = rows["Old Game"]
t.eq(og.path, HOME + "/Downloads/Old Game", "a program unpacked inside ~/Downloads is its own folder, never ~/Downloads")
pg = uninstall.plan(og, inv, pr, 10)
t.ok(pg.ok and pg.trash[0][0] == HOME + "/Downloads/Old Game" and not any(p == HOME + "/Downloads" for p, w in pg.trash),
     "... and only that folder would go to the Trash", pg.trash)
t.ok(inventory.Places().program_folder(HOME + "/Downloads/loose-file.txt") is None, "a loose file in ~/Downloads is no program")
t.eq(rows["nolauncher"].launchers, [], "a folder in ~/.local/opt without launcher is listed by its folder name")
v = rows["Vendor Suite"]
t.eq(v.extra.get("uninstaller"), [ROOT + "/opt/vendorsuite/uninstall"], "a vendor program's own uninstaller is found")
t.ok(not any(p.path == ROOT + "/opt/example" for p in inv.programs), "a package's folder in /opt is not a hand-installed program")
t.eq((rows["Hello Snap"].kind, rows["Hello Snap"].publisher, rows["Hello Snap"].size), ("snap", "example-dev", 12345678), "snap row")
t.eq((rows["Example Paint"].size, rows["Example Paint"].publisher), (310500000, "flathub"), "flatpak row")
g = rows["Counter-Strike 2"]
t.eq((g.kind, g.size, g.version, g.icon), ("steam", 73652209307, "Build 26598758", "steam_icon_730"), "Steam game from its manifest")
t.eq((rows["Calculator"].kind, rows["Calculator"].publisher), ("shell", "the user"), "shell apps: Publisher the user")
t.eq(inv.find("notes-app").name, "Notes", "find by package name")
t.eq(inv.find("sketch").name, "Sketch", "find by name, any case")
t.ok(inv.find("no such program") is None, "find: None for nothing")

t.section("apt history")
es = aptlog.parse()
t.eq(len(es), 5, "five history entries")
t.eq(aptlog.on_purpose(es), {"cli-tool", "libdev-thing-dev", "xdotool"}, "on purpose = named in a user's install command")
t.eq(aptlog.on_purpose([]), None, "no history: None")
ups = aptlog.updates(es)
t.eq([(u["name"], u["old"], u["new"]) for u in ups],
     [("browser-stable:amd64", "157.0.8103.50-1", "157.0.8103.78-1"), ("libc6:amd64", "2.42-9", "2.43-1"),
      ("notes-app:amd64", "2:4.5.0-0ubuntu1", "2:4.5.1-0ubuntu2")], "installed updates, newest first")

# ------------------------------------------------------------------ protected set
t.section("protected set")
t.ok(pr.error is None and len(pr.patterns) > 50, "the list file loads")
for name, word in (("xfwm4", "Xfce core"), ("lightdm", "login screen"), ("linux-image-7.0.0-43-generic", "kernel"),
                   ("nvidia-driver-595-open", "NVIDIA"), ("network-manager", "network"), ("pipewire", "sound"),
                   ("grub-efi-amd64", "boot loader"), ("python3-pyqt6", "PyQt6"), ("sudo", "sudo"), ("apt", "package tools"),
                   ("claude-desktop", "Claude"), ("systemd", "systemd"), ("xserver-xorg-core", "X server")):
    t.ok(word in (pr.why(name) or ""), "%s is protected (%s)" % (name, word), pr.why(name))
t.ok("Essential" in pr.why("sed") and "required" in pr.why("tar"), "Essential / required packages from dpkg")
t.ok("nfua-calc has it loaded" in (pr.why("libshellonly1") or ""), "a library only the running shell app has loaded is protected")
t.ok("xfsettingsd" in (pr.why("xfce4-settings") or "") or "Xfce core" in (pr.why("xfce4-settings") or ""),
     "a service of the running session is protected")
t.ok(pr.why("notes-app") is None, "a running APPLICATION does not protect its package")
t.ok(pr.why("media-player") is None and pr.why("cli-tool") is None, "ordinary programs are not protected")
t.ok(pr.why("libmulti1:i386") is None, "an unrelated library is not protected")
# Lockscreen, accounts, and polkit packages must be statically protected even when not running as user UID
_crit_inv = inventory.Inventory()
for _cname in ("xsecurelock", "nfua-lockscreen", "accountsservice", "libaccountsservice0", "nfua-accounts",
               "polkitd", "pkexec", "policykit-1", "polkit-1-auth-agent", "mate-polkit", "libpolkit-agent-1-0",
               "nfua-polkit-agent"):
    _crit_inv.pkgs[_cname] = inventory.Pkg(_cname, "1.0", 100, "optional", "no", "admin", "Maint", "", "")
_crit_pr = protect.Protection(_crit_inv)
for _cname in list(_crit_inv.pkgs):
    t.ok(_crit_pr.why(_cname) is not None, "critical package %s is protected in protected.toml" % _cname)
    _prog = inventory.Program("deb:" + _cname, "deb", _cname, packages=[_cname])
    _pl = uninstall.plan(_prog, _crit_inv, _crit_pr, 10, {}, [])
    t.ok(_prog.protected and not _pl.ok, "uninstalling %s is refused" % _cname)
t.ok(rows["Calculator"].protected and rows["Taskbar"].protected, "the user's shell apps are protected rows")
t.ok(rows["Claude"].protected, "the Claude app is a protected row")
t.ok(rows["Video Tool"].protected and "Video Tool" in rows["Video Tool"].protected[0], "a protected folder from the user's own list file")
sm = pr.summary()
t.ok(sm["user_file"] == HOME + "/.config/nfua/programs/protected.toml" and (sm["user_patterns"], sm["user_paths"]) == (2, 1) and not sm["error"],
     "the user's untracked list is merged in", sm)
t.ok(rows["Held App"].protected and "hold" in rows["Held App"].protected[0], "a held package shows as protected")
t.ok(not rows["Notes"].protected and not rows["Hand Tool"].protected, "plain programs carry no shield")
t.eq(inv.counts()["protected"], 5, "five protected programs before any simulation")

# ------------------------------------------------------------------ simulation and refusals
t.section("old folder names (during the move to the new names)")
olds = {n: fixture.old_name(n) for n in ("nfua-shell", "nfua-calc", "nfua-taskbar")}
if all(olds.values()):
    sh = HOME + "/shell/"
    try:
        for n in ("nfua-calc", "nfua-shell"):         # the shell and one app back under their old names
            os.rename(sh + n, sh + olds[n])
        inv2, pr2 = fresh()
        r2 = {p.name: p for p in inv2.programs if not p.system}
        t.ok(r2.get("Calculator") and r2["Calculator"].kind == "shell" and r2["Calculator"].path == sh + olds["nfua-calc"],
             "apps.toml names the new folder, the old one on disk is found (the shell folder too)",
             r2.get("Calculator") and r2["Calculator"].path)
        t.ok(r2.get("Taskbar") and r2["Taskbar"].kind == "shell", "an app already under its new folder is found as well")
        t.ok(r2["Calculator"].protected and r2["Taskbar"].protected, "... both are protected rows")
    finally:
        for n in ("nfua-calc", "nfua-shell"):
            if os.path.isdir(sh + olds[n]):
                os.rename(sh + olds[n], sh + n)
else:
    t.ok(True, "transition table retired: old folder names test skipped")
if wire.old_names():
    olduser = HOME + "/.config/" + wire.old_names()[0]
    newdir = HOME + "/.config/nfua/programs"
    os.rename(newdir, newdir + ".away")
    try:
        os.makedirs(olduser)
        with open(olduser + "/protected.toml", "w") as f:
            f.write('[[packages]]\nwhy = "only in the old folder"\nnames = ["media-player"]\n')
        t.eq(protect.user_list_file(), olduser + "/protected.toml", "not migrated yet: the old folder's protected.toml is read where it is")
        inv3, pr3 = fresh()
        t.ok("only in the old folder" in (pr3.why("media-player") or ""), "... and its entries protect", pr3.why("media-player"))
        r = wire.migrate()
        t.ok(r.get("config", {}).get("done") and os.path.isfile(newdir + "/protected.toml"), "the first start copies the old folder", r)
        t.eq(protect.user_list_file(), newdir + "/protected.toml", "... and from then on the new file is read")
        t.ok(os.path.isfile(olduser + "/protected.toml"), "... the old copy stays")
        t.eq(wire.migrate().get("config", {}).get("why"), "new exists", "a second start copies nothing")
    finally:
        import shutil
        for d in (newdir, olduser):
            if os.path.isdir(d) and d.startswith(HOME + "/.config/"):
                shutil.rmtree(d)
        os.rename(newdir + ".away", newdir)

t.section("processor: what a program needs that this processor lacks")
import cpucheck  # noqa: E402
import elfstub   # noqa: E402
from nfua_common import cpu, elf   # noqa: E402
cpu_dir = os.path.join(work, "cpu")
for lv in (None, 1, 2, 3, 4):
    f = elfstub.write(os.path.join(cpu_dir, "v%s" % lv), lv)
    t.eq(elf.isa_needed(f), lv, "ELF marker read: %s" % ("none" if lv is None else "level %d" % lv))
    if os.path.exists("/usr/bin/readelf"):          # the binutils tool reads the same note the same way
        out = subprocess.run(["/usr/bin/readelf", "-n", f], capture_output=True, text=True).stdout
        want = {None: None, 1: "x86-64-baseline"}.get(lv, "x86-64-v%s" % lv)
        t.ok((want is None and "ISA needed" not in out) or (want and "ISA needed: %s" % want in out),
             "readelf agrees on the stand-in file (%s)" % want)
t.eq(elf.isa_needed(elfstub.write(os.path.join(cpu_dir, "arm"), 3, machine=183)), None, "not x86-64: not read")
t.eq(elf.isa_needed(elfstub.write(os.path.join(cpu_dir, "i386"), 3, cls=1)), None, "32-bit: not read")
fixture.write(os.path.join(cpu_dir, "script"), "#!/bin/sh\n", 0o755)
t.eq(elf.isa_needed(os.path.join(cpu_dir, "script")), None, "a script: no marker")
with open(os.path.join(cpu_dir, "torn"), "wb") as f:
    f.write(elfstub.elf(3)[:150])
t.eq(elf.isa_needed(os.path.join(cpu_dir, "torn")), None, "a cut-off file: nothing claimed")

V3, OLD = set(fixture.CPU_V3.split()), set(fixture.CPU_OLD.split())
t.eq((cpu.x86_level(V3), cpu.x86_level(OLD)), (3, 2), "processor levels: with AVX2 v3, without v2")
t.eq(cpucheck.cpu_flags(), V3, "the stand-in processor's flags (all processors share them)")
inv5 = inventory.scan()
here = cpucheck.Checker()
t.ok(here.known() and here.level == 3, "the stand-in processor: like this PC (AVX2, no AVX-512)")
gaps = {p.key: here.gap(p) for p in inv5.programs}
t.eq(sorted(k for k, g in gaps.items() if g), ["folder:%s/Downloads/Old Game" % HOME],
     "with AVX2: only the program built for x86-64-v4 gets a badge")
t.eq(gaps["folder:%s/Downloads/Old Game" % HOME]["text"], "needs AVX-512: this processor doesn't have it", "... and it says AVX-512")

fixture.write(ROOT + "/proc/cpuinfo", fixture.cpuinfo(fixture.CPU_OLD, fixture.CPU_OLD))
old = cpucheck.Checker()
gaps = {p.key: old.gap(p) for p in inv5.programs}
mp = gaps["deb:media-player"]
t.eq(mp and mp["text"], "needs AVX2: this processor doesn't have it", "no AVX2: the x86-64-v3 package gets the badge")
t.ok(mp and "/usr/bin/media-player" in mp["why"] and "x86-64-v3" in mp["why"], "... and says which file is marked", mp)
t.ok(mp and "AVX2" in mp["missing"] and "FMA3" in mp["missing"], "... and every missing feature", mp)
t.eq(gaps["deb:notes-app"], None, "a baseline file and a v3 library copy in glibc-hwcaps: no badge")
t.eq(gaps["folder:%s/Downloads/Old Game" % HOME]["needs"], "AVX-512", "no AVX2: the v4 game names its highest need (AVX-512), AVX2 among the missing")
sk = [p for p in inv5.programs if p.kind == "appimage"][0]
t.eq((gaps[sk.key], gaps["steam:730"]), (None, None), "AppImage and Steam game: no file marker read, no data entry: nothing guessed")
t.eq(sorted(k for k, g in gaps.items() if g and inv5.by_key[k].system), [], "system components are never badged")
t.eq(sorted(k for k, g in gaps.items() if g), ["deb:media-player", "folder:%s/Downloads/Old Game" % HOME],
     "no AVX2: exactly the two marked programs")

own = os.path.join(HOME, ".config/nfua/programs/cpu-needs.toml")
fixture.write(own, '[[program]]\nmatch = "appimage:sketch-*.appimage"\nneeds = "avx2"\nsource = "the makers\' requirements page"\n\n'
                   '[[program]]\nmatch = "steam:730"\nneeds = "avx2"\n\n'                       # no source: ignored
                   '[[program]]\nmatch = "deb:notes-app"\nneeds = "a fast one"\nsource = "x"\n')   # unknown need: ignored
entries, ignored = cpucheck.load_needs(cpucheck.DATA_FILES[:1] + (own,))
t.eq(([e["match"] for e in entries], ignored), (["appimage:sketch-*.appimage"], 2),
     "data file: only entries with a source and a known need count")
withdata = cpucheck.Checker(entries=entries)
g = withdata.gap(sk)
t.ok(g and g["needs"] == "AVX2" and "the makers' requirements page" in g["why"], "data file: the AppImage badge names its source", g)
t.eq(withdata.gap(inv5.by_key["steam:730"]), None, "data file: an entry without a source gives no badge")
t.eq(cpucheck.Checker(flags=V3, entries=entries).gap(sk), None, "data file: a processor with AVX2 gets no badge")
t.eq(cpucheck.load_needs(cpucheck.DATA_FILES[:1]), ([], 0), "the shipped cpu-needs.toml: no unchecked entries")
# Wave C: the flags, the level and the ELF marker are nfua_common 0.2.37's (cpu / elf); no copy left here
import ast  # noqa: E402
_tree = ast.parse(open(cpucheck.__file__, encoding="utf-8").read())
_defs = {n.name for n in ast.walk(_tree) if isinstance(n, ast.FunctionDef)}
_vars = {tg.id for n in ast.walk(_tree) if isinstance(n, ast.Assign) for tg in n.targets if isinstance(tg, ast.Name)}
t.eq(sorted(_defs & {"cpu_level", "level_flags", "isa_needed", "_isa_needed", "_notes"}) +
     sorted(_vars & {"LEVELS", "PT_NOTE", "GNU_PROPERTY_X86_ISA_1_NEEDED", "MAX_NOTES"}), [],
     "cpucheck.py has no level / ELF copy of its own")
t.ok(cpucheck.cpu is cpu and cpucheck.elf is elf, "cpucheck uses nfua_common.cpu / nfua_common.elf")
_req = [n for n in ast.walk(_tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "require"
        and getattr(getattr(n.func, "value", None), "id", "") == "nfua_common"]
t.ok(any(len(c.args) == 2 and getattr(c.args[1], "value", "") == "0.2.37" for c in _req),
     "cpucheck.py asks for nfua_common 0.2.37 (nfua_common.require)")
t.eq(cpucheck.NEEDS["x86-64-v3"][1], cpu.level_flags(3), "the data file's x86-64-v3 means the library's level flags")
os.remove(own)
os.remove(ROOT + "/proc/cpuinfo")
t.eq((cpucheck.Checker().known(), cpucheck.Checker().gap(inv5.by_key["deb:media-player"])), (False, None),
     "processor unknown (no cpuinfo): nothing claimed")
fixture.write(ROOT + "/proc/cpuinfo", fixture.cpuinfo(fixture.CPU_V3, fixture.CPU_V3))

t.section("simulation")
base = uninstall.baseline_orphans()
t.eq(base, [], "nothing is unneeded before")
before = len(calls("apt-get"))
pl = uninstall.plan(rows["Media Player (mine)"], inv, pr, 10, {}, base)
t.ok(pl.ok, "Media Player may be uninstalled", pl.refused)
t.eq([a[0] for a in pl.also], ["media-player-plugins"], "'This will also remove' lists the package that depends on it")
t.eq(pl.freed, (3600 + 800) * 1024, "space freed = both packages")
t.eq(pl.orphans, ["libmedia1"], "the library nothing needs afterwards is only listed")
t.ok(pl.can_purge, "debs offer 'Also delete its settings'")
real_text = ("Solving dependencies...\nThe following additional packages will be installed:\n  ninja-build:i386\n"
             "Suggested packages:\n  python3:i386\nE: Unable to fetch some archives, maybe run apt update or try with --fix-missing?\n")
sm = uninstall.Sim(100, real_text, "", [])
t.eq(sm.install, [("ninja-build:i386", "")], "a replacement apt would install is read from the simulation text (as seen on the real machine)")
sim_calls = calls("apt-get")[before:]
t.ok(sim_calls and all("-s" in c["argv"] and not c["root"] for c in sim_calls), "planning runs only simulations, never as root")
t.eq(db()["packages"]["media-player"].get("status", "ii"), "ii", "the simulation changed nothing")

pl = uninstall.plan(rows["Theme Pack"], inv, pr, 10, {}, base)
t.ok(not pl.ok, "the program whose removal takes the desktop with it is refused")
detail = " ".join(d for h, ds in pl.refused for d in ds)
t.ok("xfwm4" in detail and "xfce4-session" in detail and "Xfce core" in detail, "... naming xfwm4 and xfce4-session and why", pl.refused)
try:
    uninstall.steps(pl)
    t.ok(False, "a refused plan gives no command")
except uninstall.Refused:
    t.ok(True, "a refused plan gives no command")

pl = uninstall.plan(rows["Big Suite"], inv, pr, 10, {}, base)
t.ok(not pl.ok and "12 other packages" in pl.refused[0][0] and "limit is 10" in pl.refused[0][0], "more than the limit of other packages: refused with the count", pl.refused)
t.ok(uninstall.plan(rows["Big Suite"], inv, pr, 12, {}, base).ok, "... and allowed when the limit is 12")
pl = uninstall.plan(rows["Swapper"], inv, pr, 10, {}, base)
t.ok(not pl.ok and "install" in pl.refused[0][0] and "swapper-alt" in pl.refused[0][1][0], "a removal that would install something is refused", pl.refused)
pl = uninstall.plan(rows["Held App"], inv, pr, 10, {}, base)
t.ok(not pl.ok and any("hold" in d for h, ds in pl.refused for d in ds), "a held package is refused", pl.refused)
pl = uninstall.plan(rows["Calculator"], inv, pr, 10, {}, base)
t.ok(not pl.ok and "shell" in pl.refused[0][1][0], "a shell app is refused")
pl = uninstall.plan(rows["Claude"], inv, pr, 10, {}, base)
t.ok(not pl.ok, "the Claude app is refused")
pl = uninstall.plan(inv.find("deb:libqt6core6t64"), inv, pr, 10, {}, base)
t.ok(not pl.ok and any("python3-pyqt6" in d for h, ds in pl.refused for d in ds), "a library under PyQt6 is refused through the simulation")
pl = uninstall.plan(rows["Example Browser"], inv, pr, 10, uninstall.patched_packages(), base)
t.ok(pl.ok and pl.notes and "Local patches" in pl.notes[0] and "Browser pop-ups off" in pl.notes[0], "a patched package gets the note", pl.notes)

# ------------------------------------------------------------------ command lines
t.section("command lines")
pl = uninstall.plan(rows["Media Player (mine)"], inv, pr, 10, {}, base)
st = uninstall.steps(pl, purge=False)
t.eq(len(st), 1, "one command without 'delete settings'")
a = st[0].argv
t.eq(a[:7], [ROOT + "/bin/pkexec", "--disable-internal-agent", "/usr/bin/env", "DEBIAN_FRONTEND=noninteractive",
             "LC_ALL=C.UTF-8", ROOT + "/bin/apt-get", "remove"], "pkexec (polkit), noninteractive, apt-get remove")
t.ok(st[0].root and "sudo" not in " ".join(a) and "-n" not in a, "a root step: no sudo, no sudo -n")
t.eq(a[-2:], ["media-player", "media-player-plugins"], "exactly the packages of the simulation, by name")
t.ok("APT::Get::AutomaticRemove=false" in a and not any("autoremove" in x.lower().replace("automaticremove=false", "") for x in a),
     "automatic removal is switched off explicitly; no autoremove")
t.ok(not any(x in ("purge", "--purge") for x in a), "purge is off by default")
st2 = uninstall.steps(pl, purge=True)
t.eq([uninstall.apt_verb(s) for s in st2], ["remove", "purge"], "with 'delete settings': remove, then purge")
t.eq(st2[1].argv[-1:], ["media-player"], "... the purge names only the program's own package")
for bad in ("foo*", "-o", "foo bar", "foo;rm", "../x", "Foo", "foo=1", "", "$(id)", "a/b", "htop\n", "htop:amd64\n"):
    try:
        uninstall.apt_argv("remove", [bad])
        t.ok(False, "bad package name %r refused" % bad)
    except uninstall.Refused:
        t.ok(True, "bad package name %r refused" % bad)
for rx, good, bad in (
    (uninstall.PKG_NAME, "htop", "htop\n"),
    (uninstall.PKG_VERSION, "1.0-1", "1.0-1\n"),
    (uninstall.SNAP_NAME, "hello-snap", "hello-snap\n"),
    (uninstall.FLATPAK_REF, "app/org.example.Paint/x86_64/stable", "app/org.example.Paint/x86_64/stable\n"),
    (uninstall.STEAM_ID, "730", "730\n"),
):
    t.ok(rx.fullmatch(good) is not None and rx.match(good) is not None, "validator accepts %r" % good)
    t.ok(rx.fullmatch(bad) is None and rx.match(bad) is None, "validator rejects trailing newline %r" % bad)
try:
    uninstall.apt_argv("install", ["htop=1.0-1\n"])
    t.ok(False, "bad repair version with trailing newline refused")
except uninstall.Refused:
    t.ok(True, "bad repair version with trailing newline refused")
try:
    uninstall.simulate("remove", ["htop\n"])
    t.ok(False, "simulate refuses package name with trailing newline")
except uninstall.Refused:
    t.ok(True, "simulate refuses package name with trailing newline")
for kind, key, extra in (
    ("snap", "snap:hello-snap\n", {}),
    ("flatpak", "flatpak:app/org.example.Paint/x86_64/stable\n",
     {"ref": "app/org.example.Paint/x86_64/stable\n", "installation": "user"}),
    ("steam", "steam:730\n", {"appid": "730\n"}),
):
    bad_prog = inventory.Program(key, kind, "Bad " + kind, extra=extra)
    t.ok(not uninstall.plan(bad_prog, inv, pr, 10).ok, "plan refuses %s id with trailing newline" % kind)
for verb in ("autoremove", "upgrade", "dist-upgrade", "update", "full-upgrade"):
    try:
        uninstall.apt_argv(verb, ["htop"])
        t.ok(False, "apt-get %s cannot be built" % verb)
    except uninstall.Refused:
        t.ok(True, "apt-get %s cannot be built" % verb)


def tampered(change, text, purge=False):
    s = uninstall.steps(pl, purge=purge)[0]
    change(s)
    try:
        uninstall.check_step(s, pl, purge)
        t.ok(False, "tampered command refused: " + text)
    except uninstall.Refused:
        t.ok(True, "tampered command refused: " + text)


tampered(lambda s: s.argv.append("xfwm4"), "an extra package")
tampered(lambda s: s.argv.pop(), "a missing package")
tampered(lambda s: s.argv.insert(8, "--auto-remove"), "--auto-remove")
tampered(lambda s: s.argv.__setitem__(6, "autoremove"), "the verb autoremove")
tampered(lambda s: s.argv.__setitem__(6, "purge"), "purge when not asked")
tampered(lambda s: s.argv.pop(1), "pkexec with its text agent")
tampered(lambda s: s.argv.__setitem__(slice(0, 2), [ROOT + "/bin/sudo", "-n", "--"]), "a root step through sudo -n")
tampered(lambda s: (setattr(s, "root", False), s.argv.__setitem__(slice(0, 2), []))[0], "a root step that skips pkexec")
tampered(lambda s: s.argv.__setitem__(5, "/usr/bin/apt"), "another program")
tampered(lambda s: s.argv.__setitem__(len(s.argv) - 1, "media-player*"), "a pattern")
tampered(lambda s: s.argv.remove("APT::Get::AutomaticRemove=false"), "a missing fixed option")

# ------------------------------------------------------------------ the real run against the stand-ins
t.section("real run (stand-ins)")
rc, out = run(st2[0])
t.eq(rc, 0, "the remove command runs", out)
t.ok("Removing media-player (0.41.0-2ubuntu4) ..." in out and "Removing media-player-plugins" in out, "... with dpkg's lines")
d = db()["packages"]
t.eq(d["media-player"]["status"], "rc", "removed, configuration kept")
t.ok("media-player-plugins" not in d, "the dependent package is gone")
t.ok("libmedia1" in d, "the automatic library was NOT removed (no autoremove)")
ok, msg = uninstall.purge_check(pl)
t.ok(ok and msg == "", "the purge check passes (only the program's own package)", msg)
# Multi-package purge where one package has conffiles (rc) and another had none (already gone)
_mix_pl = uninstall.Plan(inventory.Program("group:media-player,already-gone", "deb", "mix",
                                           packages=["media-player", "already-gone"]))
_mix_pl.main = ["media-player", "already-gone"]
ok_mix, msg_mix = uninstall.purge_check(_mix_pl)
t.ok(ok_mix and msg_mix == "", "multi-package purge_check succeeds when subset has rc conffiles", msg_mix)
_mix_step = uninstall.purge_step(_mix_pl)
t.ok(_mix_step is not None and _mix_step.argv[-1:] == ["media-player"],
     "purge_step narrows purge to remaining rc packages", _mix_step.argv if _mix_step else None)
_bad_step = uninstall.Step("Purge", uninstall.apt_argv("purge", ["media-player", "xfwm4"]), root=True, expect=["media-player", "xfwm4"])
try:
    uninstall.check_step(_bad_step, _mix_pl, purge=True)
    t.ok(False, "check_step refuses purge naming non-plan package")
except uninstall.Refused:
    t.ok(True, "check_step refuses purge naming non-plan package")
# Simulated purge touching an unrelated package is still refused
_orig_sim = uninstall.simulate
try:
    uninstall.simulate = lambda verb, names, extra=(): uninstall.Sim(
        0, "Purg media-player [1.0]\nPurg unrelated-pkg [1.0]\n", "", ["apt-get"])
    ok_extra, msg_extra = uninstall.purge_check(pl)
    t.ok(not ok_extra and "unrelated-pkg" in msg_extra, "purge_check refuses when another package would be touched", msg_extra)
finally:
    uninstall.simulate = _orig_sim
rc, out = run(st2[1])
t.ok(rc == 0 and "Purging configuration files for media-player" in out and "media-player" not in db()["packages"], "the purge step deletes the settings", out)
# Package with no conffiles left after remove (91.8% of real .deb packages): purge_check skips cleanly without false error
_noconf_pl = uninstall.Plan(inventory.Program("deb:media-player", "deb", "Media Player", packages=["media-player"]))
_noconf_pl.main = ["media-player"]
ok_none, msg_none = uninstall.purge_check(_noconf_pl)
t.ok(ok_none and bool(msg_none), "purge_check returns ok=True with skip note when no conffiles remain", (ok_none, msg_none))
last = [c for c in calls("pkexec")][-1]
t.eq(last["argv"][:2], ["--disable-internal-agent", "/usr/bin/env"], "the root steps ran through pkexec (polkit)")
t.eq(calls("sudo"), [], "sudo was never called")
t.ok(not os.path.exists(ROOT + "/FORBIDDEN-CALL"), "no forbidden call reached the package tools")
inv, pr = fresh()
rows = {p.name: p for p in inv.programs if not p.system}
t.ok("Media Player (mine)" not in rows and "Media Player" not in rows, "after a refresh the program is gone from the list")
t.eq(uninstall.baseline_orphans(), ["libmedia1"], "the unneeded library is listed afterwards")
pl = uninstall.plan(inv.find("deb:libmedia1"), inv, pr, 10, {}, [])
t.ok(pl.ok and not pl.also, "the leftover can be removed in a separate, simulated step")

pl = uninstall.plan(rows["Fail App"], inv, pr, 10, {}, [])
rc, out = run(uninstall.steps(pl)[0])
t.ok(rc == 100 and "dpkg: error processing package failapp" in out, "a failing removal ends with dpkg's message", out)
t.eq(db()["packages"]["failapp"].get("status", "ii"), "ii", "... and the package is still installed")

set_db(lock=True)
pl = uninstall.plan(rows["Notes"], inv, pr, 10, {}, [])
rc, out = run(uninstall.steps(pl)[0])
t.ok(rc == 100 and uninstall.lock_message(out), "a locked dpkg: the lock message is recognised", out)
t.eq(db()["packages"]["notes-app"].get("status", "ii"), "ii", "... nothing changed")
set_db(lock=False)
fixture.proc(ROOT, 900, "apt-get", 1, 0, "", cmdline=("apt-get", "-s", "remove", "x"))
t.eq(uninstall.package_tool_running(), None, "an apt-get that holds no lock (a simulation) is no reason to refuse")
fixture.hold_lock(ROOT, "/var/lib/dpkg/lock-frontend", 900)
t.eq(uninstall.package_tool_running(), "apt-get (pid 900)", "a held dpkg frontend lock refuses and names its holder")
fixture.hold_lock(ROOT, None, None)
fixture.hold_lock(ROOT, "/var/cache/apt/archives/lock", 901)
t.eq(uninstall.package_tool_running(), "lock (pid 901)", "a held archives lock whose holder is gone from /proc: still refused, pid named")
fixture.hold_lock(ROOT, None, None)
fixture.hold_lock(ROOT, "/var/lib/apt/lists/lock", -1)
t.ok((uninstall.package_tool_running() or "").startswith("a program holding /var/lib/apt/lists/lock"), "an OFD lock (no pid): refused, file named")
fixture.hold_lock(ROOT, None, None)
me = uninstall.protect.self_pid()
fixture.proc(ROOT, 902, "apt-get", me, 0, "")
fixture.hold_lock(ROOT, "/var/lib/dpkg/lock", 902)
t.eq(uninstall.package_tool_running(), None, "a lock held by this app's own child is ignored")
fixture.hold_lock(ROOT, None, None)
import shutil   # noqa: E402
shutil.rmtree(ROOT + "/proc/900")
shutil.rmtree(ROOT + "/proc/902")
t.eq(uninstall.package_tool_running(), None, "no lock held: None")
step = uninstall.steps(pl)[0]
set_db(pkexec_answer="dismissed")
rc, out = run(step)
t.ok(rc == uninstall.PKEXEC_DISMISSED and "Request dismissed" in out, "the password window closed: pkexec ends with 126", out)
t.ok("closed" in (uninstall.root_failure(step, rc) or "") and "nothing was changed" in uninstall.root_failure(step, rc),
     "... and the app says so in a sentence", uninstall.root_failure(step, rc))
set_db(pkexec_answer="denied")
rc, out = run(step)
t.ok(rc == uninstall.PKEXEC_REFUSED and "Not authorized" in out, "polkit says no: pkexec ends with 127", out)
t.ok("did not allow" in (uninstall.root_failure(step, rc) or ""), "... and the app says so in a sentence")
t.eq(uninstall.root_failure(step, 100), None, "apt-get's own failure (100) is not taken for polkit's")
t.eq(db()["packages"]["notes-app"].get("status", "ii"), "ii", "... nothing changed either way")
set_db(pkexec_answer="yes")

t.section("repair")
rp = uninstall.repair_plan(rows["Notes"], inv, pr, {})
t.ok(rp.ok and rp.repair_names == ["notes-app=2:4.5.1-0ubuntu2"], "Repair: the cached file of the same version is found", rp.refused)
rs = uninstall.repair_steps(rp)
t.ok(uninstall.apt_verb(rs[0]) == "install" and "--reinstall" in rs[0].argv and "--no-download" in rs[0].argv, "reinstall, no download")
rc, out = run(rs[0])
t.ok(rc == 0 and db()["packages"]["notes-app"].get("repaired") == 1, "the repair runs against the stand-in", out)
rp = uninstall.repair_plan(rows["Example Browser"], inv, pr, {})
t.ok(not rp.ok and "not in the local cache" in rp.refused[0][0], "Repair without a cached file: says so, does nothing")
rp = uninstall.repair_plan(rows["Claude"], inv, pr, {})
t.ok(not rp.ok, "Repair of a protected program is refused")

t.section("snap, flatpak, Steam, hand-installed")
pl = uninstall.plan(rows["Hello Snap"], inv, pr, 10)
st = uninstall.steps(pl, purge=False)
t.eq(st[0].argv, [ROOT + "/bin/pkexec", "--disable-internal-agent", ROOT + "/bin/snap", "remove", "hello-snap"],
     "snap: pkexec snap remove NAME")
rc, out = run(st[0])
t.ok(rc == 0 and "hello-snap" not in db()["snaps"], "the snap is removed (stand-in)", out)
t.ok(not uninstall.plan(inv.find("snap:core22"), inv, pr, 10).ok, "a snap base is refused")
pl = uninstall.plan(rows["Example Paint"], inv, pr, 10)
st = uninstall.steps(pl, purge=True)
t.eq(st[0].argv, [ROOT + "/bin/flatpak", "uninstall", "--noninteractive", "-y", "--user", "--delete-data",
                  "app/org.example.Paint/x86_64/stable"], "flatpak (user): its own uninstall, no sudo")
rc, out = run(st[0])
t.ok(rc == 0 and not any(f["application"] == "org.example.Paint" for f in db()["flatpaks"]), "the flatpak is removed (stand-in)", out)
st = uninstall.steps(uninstall.plan(rows["Example Viewer"], inv, pr, 10))
t.ok(st[0].root and st[0].argv[:2] == [ROOT + "/bin/pkexec", "--disable-internal-agent"] and "--system" in st[0].argv,
     "flatpak (system): through pkexec")
pl = uninstall.plan(rows["Counter-Strike 2"], inv, pr, 10)
t.eq(pl.handoff, [ROOT + "/bin/steam", "steam://uninstall/730"], "Steam games are handed to Steam's own uninstall")
pl = uninstall.plan(rows["Vendor Suite"], inv, pr, 10)
t.ok(pl.ok and pl.handoff == [ROOT + "/opt/vendorsuite/uninstall"] and not pl.trash, "a program that is not yours to move: its own uninstaller")
pl = uninstall.plan(rows["Video Tool"], inv, pr, 10)
t.ok(not pl.ok, "a protected folder is refused")

pl = uninstall.plan(rows["Hand Tool"], inv, pr, 10)
t.ok(pl.ok and [p for p, w in pl.trash] == [HOME + "/.local/opt/handtool", HOME + "/.local/share/applications/handtool.desktop",
                                            HOME + "/.local/bin/handtool", HOME + "/.local/share/icons/hicolor/48x48/apps/handtool.png"],
     "hand-installed: folder, launcher, start script and icon are listed for the Trash", pl.trash)
st = uninstall.steps(pl)
t.eq(st[0].argv[:3], [ROOT + "/bin/gio", "trash", "--"], "moved with the Trash tool, never rm")
for bad, text in ((HOME, "the home folder"), (HOME + "/shell", "the shell folder"), ("/etc/passwd", "a system file"),
                  (HOME + "/.local/opt/handtool/../nolauncher", "a path with .."), (HOME + "/.local/opt/nolauncher", "another program's folder")):
    try:
        uninstall.check_trash(bad, rows["Hand Tool"])
        t.ok(False, "Trash fence refuses " + text)
    except uninstall.Refused:
        t.ok(True, "Trash fence refuses " + text)
tampered_pl = pl
s = uninstall.steps(pl)[0]
s.argv.append(HOME + "/shell")
try:
    uninstall.check_step(s, tampered_pl)
    t.ok(False, "a Trash command with an extra path is refused")
except uninstall.Refused:
    t.ok(True, "a Trash command with an extra path is refused")
rc, out = run(st[0])
t.eq(rc, 0, "the Trash command runs", out)
t.ok(not os.path.exists(HOME + "/.local/opt/handtool") and not os.path.exists(HOME + "/.local/share/applications/handtool.desktop"),
     "folder and launcher are gone from their places")
trash = HOME + "/.local/share/Trash/files"
t.ok(os.path.isdir(trash) and "handtool" in os.listdir(trash) and os.path.isfile(trash + "/handtool/data/big.bin"),
     "... and are in the Trash, restorable", os.listdir(trash) if os.path.isdir(trash) else "no Trash")
t.ok(os.path.isdir(HOME + "/shell/nfua-calc") and os.path.isdir(HOME + "/.local/opt/nolauncher"), "nothing else was touched")

t.section("log")
pl = uninstall.plan(rows["Notes"], inv, pr, 10, {}, [])
log = uninstall.JobLog("uninstall", pl, purge=False)
step = uninstall.steps(pl)[0]
log.command(step)
log.output("Removing notes-app (2:4.5.1-0ubuntu2) ...\n")
log.result("Notes was uninstalled.")
log.close()
text = open(log.path).read()
t.ok(log.path.startswith(HOME + "/.local/share/nfua/programs/log/") and "uninstall-Notes" in log.path, "the log is under ~/.local/share/nfua/programs/log")
t.ok("uninstall: Notes" in text and "command: " + " ".join(step.argv) in text and "simulation output" in text
     and "Remv notes-app" in text and "result: Notes was uninstalled." in text, "it holds what, when, the simulation, the exact command, the output and the result")

t.section("address bar paths")
import navbar   # noqa: E402
R = navbar.resolve
for text, want in (("Control Panel\\Programs\\Uninstall a program", ("place", "programs")),
                   ("control panel > programs > installed programs > installed updates", ("place", "updates")),
                   ("Control Panel/Programs", ("place", "cp:programs")), ("  appwiz.cpl ", ("place", "programs")),
                   ("Programs and Features", ("place", "programs")), ("Installed Programs", ("place", "programs")), ("Control Panel", ("place", "cp:home")),
                   ("All Control Panel Items", ("place", "cp:all")), ("Control Panel\\Hardware and Sound", ("place", "cp:hardware")),
                   ("Programs\\Default Programs", ("place", "cp:item:defaults")), (HOME, ("folder", HOME)),
                   ("", None), ("nonsense", None), ("Installed Updates\\Control Panel", None),
                   ("Control Panel\\Installed Updates", None), (HOME + "/no-such-folder", None)):
    t.eq(R(text), want, "address %r" % text)
t.eq(navbar.path("updates"), [("Control Panel", "cp:home"), ("Programs", "cp:programs"), ("Uninstall a program", "programs"),
                              ("Installed Updates", "updates")], "the crumbs of Installed Updates")
t.eq([navbar.control_args(p) for p in ("cp:home", "cp:programs", "cp:item:defaults", "programs")],
     [["--control", "home"], ["--control", "programs"], ["--control", "--item", "defaults"], None], "Control Panel places -> Settings arguments")
h = navbar.History("programs")
h.visit("updates")
h.visit("updates")
t.eq((h.items, h.i, h.can_back(), h.can_forward()), (["programs", "updates"], 1, True, False), "history: a repeated place is one step")
t.eq((h.back(), h.can_forward(), h.back()), ("programs", True, "programs"), "history: Back stops at the first place")
h.visit("updates")
t.eq(h.items, ["programs", "updates"], "history: a new step drops the forward entries")
t.eq(h.recent(), [(1, "updates"), (0, "programs")], "Recent locations: newest first")

t.ok(not os.path.exists(ROOT + "/FORBIDDEN-CALL"), "no forbidden call in the whole run")
t.ok(not any(c["tool"] == "apt-get" and c["root"] and "-s" in c["argv"] for c in calls()), "simulations never ran as root")

# ------------------------------------------------------------------ deb vs .desktop dedup & core OS shell hiding (M-84)
t.section("deb vs desktop dedup & core shell hiding")
import shutil as _shutil  # noqa: E402
work2 = tempfile.mkdtemp(prefix="programs-deb-shell-", dir=os.environ.get("W") or None)
try:
    root2, home2 = os.path.join(work2, "root"), os.path.join(work2, "home")
    shell2 = os.path.join(root2, "usr", "lib", "nfua")
    core_pkgs = [
        "nfua-accounts", "nfua-actioncenter", "nfua-alttab", "nfua-clipboard", "nfua-cad",
        "nfua-desktop", "nfua-taskbar", "nfua-startmenu", "nfua-explorer",
        "nfua-session", "nfua-lockscreen", "nfua-greeter", "nfua-polkit-agent", "nfua-power",
        "nfua-osd", "nfua-keys", "nfua-search", "nfua-frames", "nfua-theme",
        "nfua-cursors", "nfua-backgrounds", "nfua-hwsetup", "nfua-boot-splash",
        "nfua-filedialog", "nfua-shell", "nfua-release", "nfua-os-desktop",
        "python3-nfua-common",
    ]
    P2 = {}
    for cp in core_pkgs:
        files = ["/usr/lib/nfua/%s/run.py" % cp]
        if cp in ("nfua-accounts", "nfua-explorer", "nfua-power", "nfua-search", "nfua-taskbar", "nfua-startmenu"):
            files.append("/usr/share/applications/%s.desktop" % cp)
        P2[cp] = fixture.pkg("1.0-1", 500, section="x11", origin="NFUA OS",
                             maintainer="NFUA OS Maintainers <dev@nfua.example>", files=files)
    P2["nfua-calc"] = fixture.pkg("1.0-1", 400, section="utils", origin="NFUA OS",
                                  maintainer="NFUA OS Maintainers <dev@nfua.example>",
                                  files=["/usr/share/applications/nfua-calc.desktop", "/usr/lib/nfua/nfua-calc/run.py"])
    P2["example-app"] = fixture.pkg("2.0-1", 800, section="utils", origin="Ubuntu",
                                    files=["/usr/share/applications/example-app.desktop", "/usr/bin/example-app"])
    for n, p in P2.items():
        fixture.write(root2 + "/var/lib/dpkg/info/%s.list" % n, "\n".join(p["files"]) + "\n", mtime=fixture.T0)
        for f in p["files"]:
            if f.endswith(".desktop"):
                title = n.replace("-", " ").title()
                fixture.write(root2 + f, fixture.desktop(title, "/usr/lib/nfua/%s/run.py" % n if n.startswith("nfua-") else "/usr/bin/" + n, n))
            else:
                fixture.write(root2 + f, "#!/bin/sh\n", 0o755)
    fixture.write(root2 + "/fakedb.json", json.dumps({"packages": P2, "lock": False, "patches": {}, "snaps": {}, "flatpaks": []}))
    fixture.write(root2 + "/calls.log", "")
    os.makedirs(root2 + "/bin", exist_ok=True)
    for tname in fixture.TOOLS:
        os.symlink(os.path.join(HERE, "tests", "fakebin.py"), os.path.join(root2, "bin", tname))
    fixture.write(root2 + "/var/log/apt/history.log",
                  "Start-Date: 2026-10-12  10:00:00\nCommandline: apt-get install -y nfua-desktop nfua-startmenu\n"
                  "Install: nfua-desktop:amd64 (1.0-1), nfua-startmenu:amd64 (1.0-1)\nEnd-Date: 2026-10-12  10:00:05\n")
    fixture.write(root2 + "/var/lib/apt/extended_states", "")
    fixture.write(root2 + "/proc/cpuinfo", fixture.cpuinfo(fixture.CPU_V3, fixture.CPU_V3))
    fixture.proc(root2, 1, "systemd", 0, 0, "/usr/lib/systemd/systemd")
    os.symlink("1", root2 + "/proc/self")
    fixture.write(shell2 + "/nfua-shell/apps.toml",
                  "".join('[[app]]\nid = "%s"\nname = "%s"\ndir = "%s"\nkind = "ondemand"\n' % (cp, cp.title(), cp)
                          for cp in ("nfua-calc", "nfua-taskbar", "nfua-startmenu", "nfua-explorer", "nfua-desktop", "nfua-common", "nfua-frames")))
    fixture.write(shell2 + "/nfua-common/run.py", "print(1)\n")
    fixture.write(shell2 + "/nfua-frames/run.py", "print(1)\n")
    # Also simulate user desktop overrides pointing into the deb-owned shell directory
    fixture.write(home2 + "/.local/share/applications/nfua-calc.desktop",
                  fixture.desktop("Calculator", "/usr/bin/python3 %s/nfua-calc/run.py" % shell2, "nfua-calc"))
    fixture.write(home2 + "/.local/share/applications/custom-taskbar.desktop",
                  fixture.desktop("Taskbar", "/usr/bin/python3 %s/nfua-taskbar/run.py" % shell2, "nfua-taskbar"))

    probe = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        "import inventory, protect, uninstall; "
        "inv = inventory.scan(); pr = protect.Protection(inv); pr.read_session(); pr.mark(); "
        "rows = [{'key': p.key, 'kind': p.kind, 'name': p.name, 'publisher': p.publisher, "
        "'system': p.system, 'tool': p.tool, 'packages': p.packages, 'protected': bool(p.protected), "
        "'plan_ok': uninstall.plan(p, inv, pr, 10, {}, []).ok if p.kind == 'deb' else None} "
        "for p in inv.programs]; "
        "print(json.dumps(rows))"
    )
    env2 = {
        "PATH": "/usr/bin:/bin",
        "HOME": home2,
        "XDG_DATA_HOME": home2 + "/.local/share",
        "XDG_CONFIG_HOME": home2 + "/.config",
        "NFUA_COMMON": os.environ.get("NFUA_COMMON", ""),
        "NFUA_PROGRAMS_ROOT": root2,
        "NFUA_PROGRAMS_BIN": root2 + "/bin",
        "NFUA_PROGRAMS_SHELL_DIR": shell2,
    }
    r2 = subprocess.run([sys.executable, "-c", probe, HERE], capture_output=True, text=True, env=env2, timeout=30)
    t.eq(r2.returncode, 0, "deb-vs-desktop probe exits 0", r2.stderr)
    rows2 = json.loads(r2.stdout) if r2.returncode == 0 else []
    user_visible = [r for r in rows2 if not r["system"] and not r["tool"]]
    t.eq([r for r in rows2 if r["publisher"] == "the user"], [],
         "0 rows with 'Publisher: the user' when entries are .deb-owned", [r for r in rows2 if r["publisher"] == "the user"])
    calc_rows = [r for r in rows2 if "nfua-calc" in r["packages"] or r["key"].endswith("nfua-calc")]
    t.eq(len(calc_rows), 1, "nfua-calc appears once (0 duplicate deb+shell rows)", calc_rows)
    t.ok(calc_rows and calc_rows[0]["kind"] == "deb" and calc_rows[0]["publisher"] != "the user",
         "nfua-calc is a deb row, never Publisher: the user", calc_rows)
    t.ok(any("nfua-calc" in r["packages"] for r in user_visible) and any("example-app" in r["packages"] for r in user_visible),
         "optional deb apps (nfua-calc, example-app) stay in user Uninstall list", user_visible)
    visible_pkgs = {pkg for r in rows2 if not r["system"] for pkg in r["packages"]}
    leaked = sorted(set(core_pkgs) & visible_pkgs)
    t.eq(leaked, [], "0 core OS shell components in user Uninstall list", leaked)
    core_rows = [r for r in rows2 if set(r["packages"]) & set(core_pkgs)]
    t.eq(len(core_rows), len(core_pkgs), "every core OS shell package is still accounted for as a system component")
    t.ok(all(r["system"] and not r["tool"] and r["protected"] and not r["plan_ok"] for r in core_rows),
         "0 core OS shell daemons are uninstallable (all system=True, protected=True, plan_ok=False)",
         [r for r in core_rows if not (r["system"] and r["protected"] and not r["plan_ok"])])
finally:
    _shutil.rmtree(work2, ignore_errors=True)

sys.exit(t.finish())
