"""The GRUB boot menu name "NFUA OS" (/etc/default/grub.d/60-nfua-distributor.cfg + the menu colour keeper
/etc/grub.d/06_nfua_menu_colors): --system on fake roots (this PC's case: GRUB_DISTRIBUTOR='Kubuntu' and
mitigations=off in /etc/default/grub), --distro on fake targets, and the proof that the kernel command line
stays byte for byte: the files are read the way grub-mkconfig reads them (/etc/default/grub, then
grub.d/*.cfg) before and after, and only GRUB_DISTRIBUTOR differs."""
import json
import os
import subprocess

from common import check, env_for, read, root_runner, run, runner_env, summary, workdir
import fakesys

from nfua_hwsetup import distro, plan, system

D = workdir("grubname")
DROPIN, COLORS = plan.DISTRIBUTOR_FILE, plan.COLORS_SCRIPT
THIS_PC_GRUB = ("GRUB_DEFAULT=0\nGRUB_TIMEOUT_STYLE=menu\nGRUB_TIMEOUT=2\nGRUB_DISTRIBUTOR='Kubuntu'\n"
                "GRUB_CMDLINE_LINUX_DEFAULT='quiet splash mitigations=off'\nGRUB_CMDLINE_LINUX=\"\"\n"
                "GRUB_DISABLE_OS_PROBER=false\n")


def f(root, path):
    return os.path.join(root, path.lstrip("/"))


def setup(name, grub=THIS_PC_GRUB, profile="this-pc"):
    d = os.path.join(D, name)
    os.makedirs(d)
    root = fakesys.build(d, profile)
    if grub is not None:
        fakesys.w(f(root, plan.GRUB_DEFAULT), grub.rstrip("\n"))
    return d, root, env_for(d, sysroot=root, fake=root)


def cmds(root):
    return (read(f(root, system.COMMAND_LOG)) or "").splitlines()


def grub_vars(root):
    """Every GRUB_* variable after reading ROOT's files the way grub-mkconfig does."""
    script = ('set -a; . "$1/etc/default/grub"; for x in "$1"/etc/default/grub.d/*.cfg; do '
              'if [ -e "$x" ]; then . "$x"; fi; done; env')
    r = subprocess.run(["sh", "-c", script, "sh", root], env={"PATH": "/usr/bin:/bin"}, capture_output=True,
                       text=True, timeout=30)
    return {k: v for k, v in (l.split("=", 1) for l in r.stdout.splitlines() if "=" in l) if k.startswith("GRUB_")}


# ---------------------------------------------------------------- --system: this PC's case in a fake root
d, root, env = setup("pc")
grub_before = read(f(root, plan.GRUB_DEFAULT), "rb")
vars_before = grub_vars(root)
before = fakesys.tree(root)
rc, out = run(["--system", "--dry-run", "--skip", "route"], env)
check(rc == 0 and fakesys.tree(root) == before and "would write " + DROPIN in out and "would run: update-grub" in out,
      "this PC (stand-in): --dry-run lists the drop-in, the colour script and update-grub, changes nothing", out)
check('GRUB_DISTRIBUTOR="NFUA OS" (now: Kubuntu)' in out, "the plan names the name now and the new one", out)
rc, out = run(["--system", "--skip", "route"], env)
text = read(f(root, DROPIN)) or ""
check(rc == 0 and text.endswith('\nGRUB_DISTRIBUTOR="NFUA OS"\n'), "--system: the drop-in written", out + text)
assign = [l for l in text.splitlines() if l and not l.startswith("#")]
check(assign == ['GRUB_DISTRIBUTOR="NFUA OS"'], "the drop-in sets exactly one variable: GRUB_DISTRIBUTOR", assign)
check(oct(os.stat(f(root, DROPIN)).st_mode & 0o777) == "0o644" and
      oct(os.stat(f(root, COLORS)).st_mode & 0o777) == "0o755", "modes: drop-in 644, colour script 755")
check(cmds(root).count("update-grub") == 1, "update-grub ran once after the files", cmds(root))
check(read(f(root, plan.GRUB_DEFAULT), "rb") == grub_before, "/etc/default/grub itself is not touched")
vars_after = grub_vars(root)
changed = sorted(k for k in set(vars_before) | set(vars_after) if vars_before.get(k) != vars_after.get(k))
check(changed == ["GRUB_DISTRIBUTOR"] and vars_after["GRUB_DISTRIBUTOR"] == "NFUA OS" and
      vars_before["GRUB_DISTRIBUTOR"] == "Kubuntu", "read as grub-mkconfig reads it: only GRUB_DISTRIBUTOR differs "
      "(Kubuntu -> NFUA OS)", (changed, vars_before, vars_after))
check(vars_after.get("GRUB_CMDLINE_LINUX_DEFAULT") == "quiet splash mitigations=off" and
      vars_after.get("GRUB_CMDLINE_LINUX") == "", "the kernel command line is byte for byte the same "
      "(mitigations=off kept)", vars_after)
rc, out = run(["--system", "--skip", "route"], env)
check(rc == 0 and out.count("is current") >= 2 and cmds(root).count("update-grub") == 1,
      "a second run: both files current, no second update-grub", out)
rc, out = run(["--system", "--status"], env)
check('"%s": "installed"' % DROPIN in out and '"%s": "installed"' % COLORS in out, "--status: both installed", out)
rc, out = run(["--system", "--undo"], env)
check(rc == 0 and not os.path.exists(f(root, DROPIN)) and not os.path.exists(f(root, COLORS)),
      "--undo removes both files", out)
check(cmds(root).count("update-grub") == 2 and cmds(root)[-1] == "update-grub", "--undo runs update-grub again",
      cmds(root))
check(grub_vars(root) == vars_before and read(f(root, plan.GRUB_DEFAULT), "rb") == grub_before,
      "after --undo the GRUB settings are as before", grub_vars(root))
check(not os.path.exists(os.path.join(d, "sudo-called")), "sudo never called")

# a file someone else left at our name: backed up first, put back by --undo
d, root, env = setup("foreign")
fakesys.w(f(root, DROPIN), "# an older file at this name\nGRUB_DISTRIBUTOR=\"Something\"")
foreign = read(f(root, DROPIN), "rb")
rc, out = run(["--system", "--skip", "route"], env)
check(rc == 0 and "copy %s to %s/" % (DROPIN, system.BACKUP_DIR) in out, "an existing file at our name is backed up first",
      out)
rc, out = run(["--system", "--undo"], env)
check(rc == 0 and read(f(root, DROPIN), "rb") == foreign, "--undo puts it back", out)

# update-grub failing: the install stops (exit 1) and keeps it pending, so the next run (files current)
# still runs it; the same for --undo (the record stays until update-grub ran)
RUNNER = root_runner(D)
d, root, env = setup("ugfail")
rc, out = run(["--system", "--skip", "route"], runner_env(d, env, RUNNER, fail=["run update-grub"]))
rec = json.loads(read(os.path.join(d, "home/.local/share/nfua-hwsetup/system-record.json")) or "{}")
check(rc == 1 and "`update-grub` failed" in out and rec.get("pending") == [["update-grub"]] and DROPIN in rec["files"],
      "--system: update-grub failing: exit 1, the files recorded, update-grub kept pending", (out, rec))
rc, out = run(["--system", "--skip", "route"], runner_env(d, env, RUNNER))
rec = json.loads(read(os.path.join(d, "home/.local/share/nfua-hwsetup/system-record.json")) or "{}")
check(rc == 0 and out.count("is current") == 2 and cmds(root).count("update-grub") == 2 and "pending" not in rec,
      "... the next --system: both files current, update-grub still runs (no longer pending)", (out, cmds(root)))
rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER, fail=["run update-grub"]))
rec = json.loads(read(os.path.join(d, "home/.local/share/nfua-hwsetup/system-record.json")) or "{}")
check(rc == 1 and not os.path.exists(f(root, DROPIN)) and rec.get("files") == {} and rec.get("pending") == [["update-grub"]],
      "--undo: update-grub failing: the files are gone, the record stays with update-grub pending, exit 1", (out, rec))
rc, out = run(["--system", "--undo"], runner_env(d, env, RUNNER))
rec = json.loads(read(os.path.join(d, "home/.local/share/nfua-hwsetup/system-record.json")) or "{}")
check(rc == 0 and cmds(root)[-1] == "update-grub" and cmds(root).count("update-grub") == 4 and
      rec.get("files") == {} and "pending" not in rec and rec.get("skip") == ["route"],
      "... the next --undo runs update-grub; nothing left in the record but the opt-out", (out, cmds(root), rec))

# the opt-out, a later drop-in that sets the name itself, an earlier one, no GRUB at all
d, root, env = setup("skip")
rc, out = run(["--system", "--dry-run", "--skip", "route,distributor"], env)
check(rc == 0 and "would write" not in out and "skipped by your choice (install.py --system --skip distributor"
      in out, "--skip distributor: nothing planned", out)
d, root, env = setup("later")
fakesys.w(f(root, plan.GRUB_D + "/90-own-name.cfg"), "GRUB_DISTRIBUTOR=\"My system\"")
rc, out = run(["--system", "--dry-run", "--skip", "route"], env)
check(rc == 0 and "would write " + DROPIN not in out and "90-own-name.cfg sets the name itself" in out,
      "a grub.d file read after ours sets the name: left alone", out)
d, root, env = setup("earlier")
fakesys.w(f(root, plan.GRUB_D + "/10-early.cfg"), "GRUB_DISTRIBUTOR=\"Early\"\nGRUB_TIMEOUT=3")
rc, out = run(["--system", "--skip", "route"], env)
check(rc == 0 and grub_vars(root).get("GRUB_DISTRIBUTOR") == "NFUA OS" and grub_vars(root).get("GRUB_TIMEOUT") == "3",
      "a grub.d file read before ours: ours wins the name, its other settings stay", grub_vars(root))
d, root, env = setup("nogrub", grub=None)
rc, out = run(["--system", "--dry-run", "--skip", "route"], env)
check(rc == 0 and "GRUB is not set up here" in out and "would write " + DROPIN not in out,
      "no GRUB on the computer: nothing planned", out)

# ---------------------------------------------------------------- the colour script and GRUB's own scripts
sc = plan.colors_script_text("# mark", "undo").decode()
p = os.path.join(D, "06_colors")
with open(p, "w") as fh:
    fh.write(sc)
r = subprocess.run(["sh", "-n", p], capture_output=True, text=True)
check(r.returncode == 0, "the colour script parses (sh -n)", r.stderr)
r = subprocess.run(["sh", p], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
check(r.returncode == 0 and r.stdout == "set menu_color_normal=white/black\nset menu_color_highlight=black/light-gray\n",
      "the colour script prints only the two monochrome menu colours", r.stdout + r.stderr)
theme = read("/etc/grub.d/05_debian_theme") or ""
if theme:
    check("Ubuntu|Kubuntu)" in theme and "menu_color_normal=cyan/blue" in theme,
          "this PC's 05_debian_theme gives other names cyan on blue (why the colour script exists)")
linux = read("/etc/grub.d/10_linux") or ""
if linux:
    uses = [l for l in linux.splitlines() if "GRUB_DISTRIBUTOR" in l]
    check(uses and not any("CMDLINE" in l or l.lstrip().startswith("linux") for l in uses),
          "this PC's 10_linux uses GRUB_DISTRIBUTOR only for the entry title and class, never on the kernel line", uses)

# ---------------------------------------------------------------- --distro: the installer's target
def target(name, grub=True):
    t = os.path.join(D, "denv", name, "target")             # below the test's fence (env_for's folder)
    os.makedirs(os.path.join(t, "etc"))
    if grub:
        fakesys.w(os.path.join(t, "etc/default/grub"), "GRUB_DEFAULT=0\nGRUB_DISTRIBUTOR=`( . /etc/os-release; echo "
                  "${NAME:-Ubuntu} ) 2>/dev/null || echo Ubuntu`\nGRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"")
    return t


os.makedirs(os.path.join(D, "denv"))
denv = env_for(os.path.join(D, "denv"))
t = target("distro")
rc, out = run(["--distro", "--target", t, "--ram-bytes", str(8 << 30)], denv)
text = read(f(t, DROPIN)) or ""
check(rc == 0 and distro.MARK in text and text.endswith('\nGRUB_DISTRIBUTOR="NFUA OS"\n') and os.path.exists(f(t, COLORS)),
      "--distro: the drop-in (distro mark) and the colour script in the target", out)
check("update-grub" not in out and "would run" not in out,
      "--distro runs no update-grub (the installer's boot loader step makes grub.cfg afterwards)", out)
t = target("distro-later")
fakesys.w(f(t, plan.GRUB_D + "/99-own.cfg"), "export GRUB_DISTRIBUTOR='Own name'")
rc, out = run(["--distro", "--target", t, "--ram-bytes", str(8 << 30), "--dry-run"], denv)
check(rc == 0 and "99-own.cfg sets the name itself" in out, "--distro: a later own drop-in keeps its name", out)
t = target("distro-nogrub", grub=False)
rc, out = run(["--distro", "--target", t, "--ram-bytes", str(8 << 30), "--dry-run"], denv)
check(rc == 0 and "GRUB is not set up here" in out, "--distro: a target without GRUB gets no drop-in", out)

raise SystemExit(summary())
