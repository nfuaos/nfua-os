"""The root helper's logic (no bus): /etc/environment, the boot menu (/etc/default/grub + the
stand-in update-grub, rollback), the computer name (/etc/hostname, /etc/hosts, the journal,
TidyHosts), backups and restores, the shared rules. Everything on a throwaway root; the real
files are compared before and after."""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "service"))
sys.path.insert(0, ROOT)
import wire                                            # noqa: E402,F401  (finds nfua_common)
from nfua_common import testing                       # noqa: E402
testing.require_harness()
from nfua_common.testing.check import Checks          # noqa: E402

import fixture                                         # noqa: E402
import spservice as sp                                 # noqa: E402

t = Checks("service")
before = fixture.host_checks()
work = tempfile.mkdtemp(prefix="nfua-sp-svc-", dir=os.environ.get("W") or None)


def fresh(name):
    w = os.path.join(work, name)
    os.makedirs(w)
    root = fixture.make_root(w)
    return root, sp.SysProp(fixture.paths(root))


def rd(p):
    with open(p) as f:
        return f.read()


def rules():
    t.eq(sp.risk("DISPLAY", "x"), "session", "DISPLAY is a session name")
    t.eq(sp.risk("XDG_DATA_DIRS", "/a"), "session", "XDG_* is a session name")
    t.eq(sp.risk("DBUS_SESSION_BUS_ADDRESS", "x"), "session", "DBUS_* is a session name")
    t.eq(sp.risk("LD_PRELOAD", "/x.so"), "loader", "LD_PRELOAD is a loader name")
    # H-32: interpreter / toolkit injection names are loader names too (red warning + typed name, password every time)
    for n in ("PYTHONPATH", "PYTHONSTARTUP", "BASH_ENV", "ENV", "GTK_MODULES", "GTK3_MODULES", "QT_PLUGIN_PATH",
              "GCONV_PATH", "PYTHONHOME", "PYTHONUSERBASE", "GTK_PATH", "GIO_EXTRA_MODULES", "QT_QPA_PLATFORM_PLUGIN_PATH",
              "PERL5LIB", "PERLLIB", "PERL5OPT", "RUBYLIB", "RUBYOPT", "NODE_OPTIONS", "JAVA_TOOL_OPTIONS",
              "LD_LIBRARY_PATH", "LD_AUDIT", "LD_BIND_NOT", "LD_DEBUG_OUTPUT"):
        t.eq(sp.risk(n, "/tmp/x"), "loader", "%s is a loader name" % n)
    for n in ("LDFLAGS", "PYTHONDONTWRITEBYTECODE", "GTK_THEME", "QT_STYLE_OVERRIDE", "ENVIRONMENT", "MY_ENV"):
        t.eq(sp.risk(n, "x"), None, "%s stays plain" % n)
    t.eq(sp.risk("PYTHONPATH", None), None, "removing PYTHONPATH is not risky (only removing PATH is)")
    root, s = fresh("loader")
    t.raises(sp.Invalid, lambda: s.check_env_request({"PYTHONPATH": "/tmp"}, [], []), "PYTHONPATH unconfirmed is refused")
    t.eq(s.check_env_request({"PYTHONPATH": "/tmp", "EDITOR": "nano"}, [], ["PYTHONPATH"]), {"PYTHONPATH": "loader"},
         "PYTHONPATH confirmed = a risky request (ACTION_ENV_RISKY)")
    t.eq(s.check_env_request({"EDITOR": "nano"}, [], []), {}, "a plain request stays the cached tier")
    for safe_name in ("LANG", "LC_ALL", "LC_CTYPE", "LC_NUMERIC", "LC_TIME", "LC_MESSAGES",
                      "TZ", "JAVA_HOME", "EDITOR", "VISUAL", "PAGER", "TERM", "COLORTERM", "NO_COLOR"):
        t.eq(s.env_action({safe_name: "v"}, [], []), sp.ACTION_ENV, "%s stays on cached system-env tier" % safe_name)
        t.eq(s.env_action({}, [safe_name], []), sp.ACTION_ENV, "removing %s stays on cached tier" % safe_name)
    for prot_name in ("LC_", "LC_all", "LC_ALL_x", "FOO", "CUSTOM_VAR", "PROMPT_COMMAND", "LESSOPEN",
                      "PYTHONPYCACHEPREFIX", "OPENSSL_CONF", "NODE_PATH", "GIT_SSH_COMMAND",
                      "HTTP_PROXY", "SSL_CERT_FILE"):
        t.eq(s.env_action({prot_name: "v"}, [], []), sp.ACTION_ENV_RISKY,
             "%s requires non-cached system-env-risky tier" % prot_name)
        t.eq(s.env_action({}, [prot_name], []), sp.ACTION_ENV_RISKY,
             "removing %s requires non-cached system-env-risky tier" % prot_name)
    t.eq(s.env_action({"EDITOR": "nano", "FOO": "1"}, [], []), sp.ACTION_ENV_RISKY,
         "mixed safe and non-safe variable requires non-cached tier")
    t.eq(s.env_action({"EDITOR": "nano"}, ["FOO"], []), sp.ACTION_ENV_RISKY,
         "safe set with non-safe removal requires non-cached tier")
    t.eq(s.env_action({"LD_PRELOAD": "/x.so"}, [], ["LD_PRELOAD"]), sp.ACTION_ENV_RISKY,
         "confirmed LD_PRELOAD requires non-cached tier")
    t.eq(s.env_action({}, ["LD_PRELOAD"], []), sp.ACTION_ENV_RISKY,
         "removing LD_PRELOAD requires non-cached tier")
    t.eq(sp.risk("PATH", "/usr/local/bin:/usr/bin:/bin"), None, "PATH with /usr/bin and /bin is plain")
    t.eq(sp.risk("PATH", "/usr/local/bin:/usr/bin/"), "path", "PATH without /bin is risky")
    t.eq(sp.risk("PATH", None), "path", "removing PATH is risky")
    t.eq(sp.risk("EDITOR", "nano"), None, "EDITOR is plain")
    t.raises(sp.Invalid, lambda: sp.check_name("1ABC"), "a name may not start with a digit")
    t.raises(sp.Invalid, lambda: sp.check_name("A-B"), "no hyphen in names")
    t.raises(sp.Invalid, lambda: sp.check_name("A B"), "no space in names")
    for bad_nl in ("PATH\n", "EDITOR\n", "A\nB"):
        t.raises(sp.Invalid, lambda b=bad_nl: sp.check_name(b), "trailing/embedded newline rejected in name: %r" % bad_nl)
    for bad in ("a$b", 'a"b', "a'b", "a\\b", "a`b", "a\nb", "a\x01b"):
        t.raises(sp.Invalid, lambda b=bad: sp.check_system_value("X", b), "system value refused: %r" % bad)
    t.eq(sp.check_system_value("X", "two words ok"), "two words ok", "spaces are fine in a system value")
    for good in ("example-pc", "GAMER", "a", "pc2", "x" * 63):
        t.eq(sp.check_hostname(good), good, "computer name allowed: %s" % good[:20])
    for bad in ("-pc", "pc-", "my pc", "pc.local", "123", "x" * 64, "", "tоss", "pc\n", "a\n"):      # Cyrillic о + trailing newline
        t.raises(sp.Invalid, lambda b=bad: sp.check_hostname(b), "computer name refused: %r" % bad[:20])
    t.raises(sp.Invalid, lambda: s.check_base(s.paths.environment, "\n", "/etc/environment"), "base rejects newline")
    t.raises(sp.Invalid, lambda: s.check_base(s.paths.environment, ("a" * 64) + "\n", "/etc/environment"),
             "base rejects trailing newline after sha256")
    t.raises(sp.Invalid, lambda: s.restore_backup("boot", "2026-11-17T10-00-00\n"),
             "restore_backup rejects trailing newline in backup name")
    t.eq(sp.grub_quote("0\n"), "'0\n'", "grub_quote does not treat trailing newline digits as unquoted")


def environment():
    root, s = fresh("env")
    p = s.paths.environment
    with open(p, "a") as f:
        f.write("# a comment kept\n\nexport EDITOR=vim\nODD LINE\n")
    base = sp.sha256_file(p)
    bk = s.set_system_env({"JAVA_HOME": "/usr/lib/jvm/default", "EDITOR": "nano"}, [], [], base)
    text = rd(p)
    t.ok(bk.startswith("environment/"), "a backup is made first", bk)
    t.ok('JAVA_HOME="/usr/lib/jvm/default"' in text and 'EDITOR="nano"' in text, "set and changed", text)
    t.ok("# a comment kept" in text and "ODD LINE" in text and text.startswith("PATH="), "other lines kept", text)
    t.eq(text.count("EDITOR"), 1, "the changed line replaced in place")
    t.eq(sp.environment_values(text)["PATH"].split(":")[0], "/usr/local/sbin", "PATH untouched")
    t.raises(sp.Changed, lambda: s.set_system_env({"A": "1"}, [], [], base), "a stale base is refused")
    base = sp.sha256_file(p)
    t.raises(sp.Invalid, lambda: s.set_system_env({"LD_PRELOAD": "/x.so"}, [], [], base), "risky without confirmation")
    t.raises(sp.Invalid, lambda: s.set_system_env({}, ["PATH"], [], base), "removing PATH needs confirmation")
    t.raises(sp.Invalid, lambda: s.set_system_env({"PATH": "/opt/x"}, [], [], base), "PATH without /usr/bin needs confirmation")
    t.raises(sp.Invalid, lambda: s.set_system_env({"X": "a$HOME"}, [], [], base), "$ refused in a system value")
    t.eq(rd(p), text, "refused requests changed nothing")
    s.set_system_env({"LD_PRELOAD": "/x.so"}, [], ["LD_PRELOAD"], base)
    t.ok('LD_PRELOAD="/x.so"' in rd(p), "risky with confirmation is written")
    base = sp.sha256_file(p)
    s.set_system_env({}, ["LD_PRELOAD", "EDITOR"], [], base)
    t.ok("LD_PRELOAD" not in rd(p) and "EDITOR" not in rd(p), "removing (LD_PRELOAD removal is not risky)")
    base = sp.sha256_file(p)
    t.eq(s.set_system_env({}, [], [], base), "", "nothing to do = no backup")
    path = sp.environment_values(rd(p))["PATH"] + ":/opt/tools/bin"
    os.chmod(p, 0o640)
    s.set_system_env({"PATH": path}, [], [], sp.sha256_file(p))
    t.eq(sp.environment_values(rd(p))["PATH"], path, "PATH list written")
    t.eq(oct(os.stat(p).st_mode & 0o777), "0o640", "the file's mode kept")
    os.chmod(p, 0o644)
    t.eq(len(s.list_backups()["environment"]), 4, "one backup per change", s.list_backups()["environment"])


def boot():
    root, s = fresh("boot")
    st = s.boot_state()
    osn = [e["path"] for e in st["entries"] if e["os"]]
    t.eq(osn[0], "Kubuntu GNU/Linux", "first OS entry")
    t.ok("Windows Boot Manager (on /dev/sdc3)" in osn and "Ubuntu 26.04 LTS (on /dev/sdb2)" in osn, "Windows and the second Linux listed", osn)
    t.ok(any(p.startswith("Advanced options for Kubuntu GNU/Linux > ") for p in osn), "kernels under Advanced options")
    t.ok(not any("Memory test" in p or "UEFI" in p for p in osn), "memtest and firmware settings are not OSes")
    t.ok(not any(e["title"] == "gfxmode" for e in st["entries"]), "functions are not entries")
    t.eq(st["default_entry"], "0", "GRUB_DEFAULT=0 is the first entry")
    t.eq(st["values"]["GRUB_TIMEOUT"], "2", "timeout read")
    t.ok(st["menu_forced"], "os-prober's forced menu is seen", st.get("menu_forced"))
    win = [e for e in st["entries"] if e["title"].startswith("Windows")][0]
    other = [e for e in st["entries"] if "/dev/sdb2" in e["title"]][0]
    k42 = [e for e in st["entries"] if e["title"] == "Kubuntu GNU/Linux, with Linux 7.0.0-42-generic"][0]
    t.eq(win["value"], "osprober-efi-0000-3846", "Windows is written by its id")
    t.eq(other["value"], "Ubuntu 26.04 LTS (on /dev/sdb2)", "the second Linux (no id) by its title")
    t.eq(k42["value"], "gnulinux-advanced-11111111-2222-3333-4444-555555555555>gnulinux-7.0.0-42-generic-advanced-"
         "11111111-2222-3333-4444-555555555555", "a submenu entry by ids joined with >")
    t.eq(sp.match_default(st["entries"], "Advanced options for Kubuntu GNU/Linux>Kubuntu GNU/Linux, with Linux "
                          "7.0.0-42-generic")["id"], k42["id"], "titles match too")
    diff = s.preview_boot({"default": win["value"], "timeout": 10, "menu": True})
    t.ok("-GRUB_DEFAULT=0" in diff and "+GRUB_DEFAULT='osprober-efi-0000-3846'" in diff and "+GRUB_TIMEOUT=10" in diff,
         "preview is the diff of /etc/default/grub", diff)
    t.ok(not os.path.exists(os.path.join(root, "update-grub.calls")), "preview runs no update-grub")
    old = rd(s.paths.default_grub)
    r = s.set_boot({"default": win["value"], "timeout": 10, "menu": True, "recordfail_timeout": 15,
                    "base": st["base"]})
    new = rd(s.paths.default_grub)
    cfg = rd(s.paths.grub_cfg)
    t.ok(r["changed"] and r["backup"].startswith("boot/"), "changed with a backup", r)
    t.ok("GRUB_DEFAULT='osprober-efi-0000-3846'" in new and "GRUB_TIMEOUT=10" in new and "GRUB_RECORDFAIL_TIMEOUT=15" in new,
         "/etc/default/grub written", new)
    t.ok(new.index("GRUB_RECORDFAIL_TIMEOUT") > new.index("GRUB_TIMEOUT=10"), "the new key goes after GRUB_TIMEOUT")
    t.eq([ln for ln in new.splitlines() if not ln.startswith(("GRUB_DEFAULT", "GRUB_TIMEOUT", "GRUB_RECORDFAIL",
                                                                  "# Time to display recovery"))],
         [ln for ln in old.splitlines() if not ln.startswith(("GRUB_DEFAULT", "GRUB_TIMEOUT"))],
         "every other line as it was")
    t.ok('set default="osprober-efi-0000-3846"' in cfg, "update-grub (stand-in) ran", cfg[:0])
    t.eq(len(rd(os.path.join(root, "update-grub.calls")).splitlines()), 1, "update-grub ran once")
    t.eq(r["entries_before"], r["entries_after"], "the menu kept its entries")
    t.raises(sp.Changed, lambda: s.set_boot({"timeout": 3, "menu": True, "base": st["base"]}), "stale base refused")
    st = s.boot_state()
    t.eq(st["default_entry"], "osprober-efi-0000-3846", "the default is now Windows")
    # rollback
    good_default, good_cfg = rd(s.paths.default_grub), rd(s.paths.grub_cfg)
    for mode in ("fail", "bad", "nodefault"):
        with open(os.path.join(root, "update-grub.mode"), "w") as f:
            f.write(mode)
        try:
            s.set_boot({"default": other["value"], "base": s.boot_state()["base"]})
            t.ok(False, "update-grub %s must fail the change" % mode)
        except sp.Failed as e:
            t.ok("put back" in str(e), "update-grub %s: Failed with the rollback said" % mode, str(e)[:120])
        t.eq((rd(s.paths.default_grub), rd(s.paths.grub_cfg)), (good_default, good_cfg),
             "update-grub %s: /etc/default/grub and grub.cfg back as they were" % mode)
    os.unlink(os.path.join(root, "update-grub.mode"))
    st = s.boot_state()
    r = s.set_boot({"timeout": 0, "menu": False, "base": st["base"]})
    t.ok("GRUB_TIMEOUT_STYLE=hidden" in rd(s.paths.default_grub) and "GRUB_TIMEOUT=0" in rd(s.paths.default_grub),
         "list off = hidden + 0")
    st = s.boot_state()
    s.set_boot({"recordfail_timeout": -1, "default": "0", "timeout": 2, "menu": True, "base": st["base"]})
    d = rd(s.paths.default_grub)
    t.ok("GRUB_RECORDFAIL_TIMEOUT" not in d and "Time to display recovery" not in d,
         "recovery time back to Ubuntu's default = line and its comment removed", d)
    t.ok("GRUB_DEFAULT=0" in d and "GRUB_TIMEOUT_STYLE=menu" in d, "back to the first entry")
    st = s.boot_state()
    for bad in ({"default": "memtest86+"}, {"default": "uefi-firmware"}, {"default": "nope"},
                {"timeout": 1000, "menu": True}, {"timeout": -1, "menu": True}, {"timeout": True, "menu": True},
                {"recordfail_timeout": 5000}, {}):
        bad = dict(bad, base=st["base"])
        t.raises(sp.Invalid, lambda b=bad: s.set_boot(b), "refused: %s" % sorted(bad.items())[:2])
    # an override in grub.d is reported
    with open(os.path.join(root, "etc/default/grub.d/50-x.cfg"), "w") as f:
        f.write("GRUB_TIMEOUT=7\n")
    t.eq(s.boot_state()["overrides"], {"GRUB_TIMEOUT": os.path.join(root, "etc/default/grub.d/50-x.cfg")},
         "a grub.d file that sets a key is reported")
    # restore
    bks = s.list_backups()["boot"]
    t.ok(len(bks) >= 3, "boot backups listed", len(bks))
    first = bks[0]["name"]
    s.restore_backup("boot", first)
    t.eq(rd(s.paths.default_grub), old, "restore puts the first /etc/default/grub back")
    t.raises(sp.Invalid, lambda: s.restore_backup("boot", "../../etc"), "a backup name with a path is refused")
    t.raises(sp.Invalid, lambda: s.restore_backup("shadow", first), "an unknown kind is refused")


def dualboot():
    """Show other operating systems at startup (GRUB_DISABLE_OS_PROBER) and the os-prober probe."""
    t.eq([sp.os_prober_on(v, c) for v, c in (("false", ""), ("true", "osprober-x"), (None, "osprober-x"), (None, ""),
                                             ("auto", "osprober-efi"), ("auto", "nothing"), ("", None))],
         [True, False, True, False, True, False, False], "Ubuntu's rules: true = off, false = on, unset = auto")
    root, s = fresh("dualboot")
    st = s.boot_state()
    o = st["os_prober"]
    t.eq((o["setting"], o["on"], o["installed"]), ("false", True, True), "os-prober: setting, on, installed", o)
    t.eq(o["in_menu"], ["Windows Boot Manager (on /dev/sdc3)"], "os-prober's entries in the menu (the id osprober-...)")
    t.ok("Ubuntu 26.04 LTS (on /dev/sdb2)" not in o["in_menu"], "an entry another script made is not os-prober's")
    diff = s.preview_boot({"os_prober": False})
    t.ok("-GRUB_DISABLE_OS_PROBER=false" in diff and "+GRUB_DISABLE_OS_PROBER=true" in diff, "preview: off", diff)
    r = s.set_boot({"os_prober": False, "base": st["base"]})
    t.ok(r["changed"] and "Windows Boot Manager (on /dev/sdc3)" not in r["entries_after"] and
         "Windows Boot Manager (on /dev/sdc3)" in r["entries_before"], "off: Windows leaves the menu", r["entries_after"])
    st = s.boot_state()
    t.eq((st["os_prober"]["on"], st["os_prober"]["in_menu"], st["menu_forced"]), (False, [], False),
         "off: nothing in the menu, no forced 10 s list")
    t.eq([ln for ln in rd(s.paths.default_grub).splitlines() if ln.startswith("GRUB_DISABLE_OS_PROBER")],
         ["GRUB_DISABLE_OS_PROBER=true"], "the line changed in place, no second one")
    r = s.set_boot({"os_prober": True, "base": st["base"]})
    t.ok("Windows Boot Manager (on /dev/sdc3)" in r["entries_after"], "on again: Windows back in the menu")
    # a file without the key: unset = auto = off when the menu has no os-prober entry
    d = "\n".join(ln for ln in rd(s.paths.default_grub).splitlines() if "OS_PROBER=" not in ln.split("#")[0]) + "\n"
    with open(s.paths.default_grub, "w") as f:
        f.write(d)
    st = s.boot_state()
    t.eq((st["os_prober"]["setting"], st["os_prober"]["on"]), (None, True), "unset + os-prober entries = on (auto)")
    s.set_boot({"os_prober": False, "base": st["base"]})
    d = rd(s.paths.default_grub)
    t.ok("GRUB_DISABLE_OS_PROBER=true" in d and d.index("GRUB_DISABLE_OS_PROBER") > d.index("GRUB_TIMEOUT=")
         and "Show other operating systems at startup" in d, "a missing key is added after GRUB_TIMEOUT with a comment", d)
    st = s.boot_state()
    s.set_boot({"os_prober": True, "base": st["base"]})
    t.ok("GRUB_DISABLE_OS_PROBER=false" in rd(s.paths.default_grub), "and switched on: false")
    # update-grub that keeps the entries: rollback
    st = s.boot_state()
    good = (rd(s.paths.default_grub), rd(s.paths.grub_cfg))
    with open(os.path.join(root, "update-grub.mode"), "w") as f:
        f.write("keepprober")
    t.raises(sp.Failed, lambda: s.set_boot({"os_prober": False, "base": st["base"]}),
             "off, but update-grub still lists the other systems: Failed")
    t.eq((rd(s.paths.default_grub), rd(s.paths.grub_cfg)), good, "and both files are back")
    os.unlink(os.path.join(root, "update-grub.mode"))
    for bad in ({"os_prober": "yes"}, {"os_prober": 1}):
        t.raises(sp.Invalid, lambda b=bad: s.set_boot(dict(b, base=st["base"])), "refused: %r" % bad)
    # a grub.d override
    with open(os.path.join(root, "etc/default/grub.d/60-osp.cfg"), "w") as f:
        f.write("GRUB_DISABLE_OS_PROBER=true\n")
    t.ok("GRUB_DISABLE_OS_PROBER" in s.boot_state()["overrides"], "a grub.d override of the key is reported")
    os.unlink(os.path.join(root, "etc/default/grub.d/60-osp.cfg"))
    # the probe
    found = s.probe_other_systems()
    t.eq(found[0], {"device": "/dev/sdc3", "loader": "/efi/Microsoft/Boot/bootmgfw.efi", "name": "Windows Boot Manager",
                    "short": "Windows", "kind": "efi"}, "probe: the Windows loader parsed", found)
    t.eq((found[1]["device"], found[1]["name"], found[1]["kind"]), ("/dev/sdb2", "Ubuntu 26.04 LTS", "linux"),
         "probe: a Linux")
    t.eq(len(rd(os.path.join(root, "os-prober.calls")).splitlines()), 1, "os-prober ran once (stand-in)")
    t.eq(sp.parse_os_prober("garbage\n\n/dev/sda1:Windows 10:Windows:chain\n"),
         [{"device": "/dev/sda1", "loader": "", "name": "Windows 10", "short": "Windows", "kind": "chain"}],
         "odd lines skipped")
    os.chmod(s.paths.os_prober, 0o644)
    t.eq(s.boot_state()["os_prober"]["installed"], False, "os-prober missing: installed false")
    t.raises(sp.Invalid, s.probe_other_systems, "os-prober missing: the probe says so")


def hostname():
    root, s = fresh("host")
    base = s.host_base()
    r = s.set_computer_name("gamer-pc", base)
    t.ok(r["changed"] and r["pending"], "renamed, pending until the restart", r)
    t.eq(rd(s.paths.hostname), "gamer-pc\n", "/etc/hostname")
    t.eq(sp.hosts_names(rd(s.paths.hosts)), ["gamer-pc", "example-pc"], "127.0.1.1: new name first, the running one kept")
    t.ok("127.0.0.1  localhost" in rd(s.paths.hosts) and "ff02::2" in rd(s.paths.hosts), "other lines kept")
    j = json.loads(rd(s.paths.hostname_journal))
    t.eq((j["old"], j["new"]), ("example-pc", "gamer-pc"), "journal for the sign-in step")
    t.eq(oct(os.stat(s.paths.hostname_journal).st_mode & 0o777), "0o644", "journal readable by the user")
    t.eq(rd(s.paths.kernel_hostname).strip(), "example-pc", "the running name is not touched")
    t.raises(sp.Changed, lambda: s.set_computer_name("other", base), "stale base refused")
    t.eq(s.tidy_hosts(), False, "no tidy before the restart")
    s.set_computer_name("gamer2", s.host_base())
    t.eq(sp.hosts_names(rd(s.paths.hosts)), ["gamer2", "example-pc"], "a second rename before the restart drops the first")
    s.set_computer_name("example-pc", s.host_base())
    t.eq(sp.hosts_names(rd(s.paths.hosts)), ["example-pc"], "renaming back: one name")
    t.ok(not os.path.exists(s.paths.hostname_journal), "renaming back: no journal")
    s.set_computer_name("gamer-pc", s.host_base())
    # the restart
    with open(s.paths.kernel_hostname, "w") as f:
        f.write("gamer-pc\n")
    with open(s.paths.boot_id, "w") as f:
        f.write("22222222-0000-0000-0000-000000000002\n")
    t.eq(s.tidy_hosts(), True, "after the restart the old name leaves /etc/hosts")
    t.eq(sp.hosts_names(rd(s.paths.hosts)), ["gamer-pc"], "127.0.1.1 gamer-pc")
    t.eq(s.tidy_hosts(), False, "tidy twice: nothing more")
    # a hosts file without the line
    with open(s.paths.hosts, "w") as f:
        f.write("127.0.0.1 localhost\n::1 localhost ip6-localhost\n")
    s.set_computer_name("newbox", s.host_base())
    t.eq(rd(s.paths.hosts).splitlines()[1], "127.0.1.1\tnewbox gamer-pc", "missing 127.0.1.1 line added after localhost")
    t.eq(sp.hosts_with_name("127.0.1.1 old.lan old extra\n", "new", ["old"], replace="old"),
         "127.0.1.1\tnew old old.lan extra\n", "running name (and its .lan form) kept until the restart, other aliases kept")
    t.eq(sp.hosts_without("127.0.1.1\tnew old old.lan extra\n", "old"), ("127.0.1.1\tnew extra\n", True),
         "tidy drops the old name and its .lan form")
    t.eq(sp.hosts_with_name("127.0.1.1 pend old.lan extra\n", "new", ["kern"], replace="pend"),
         "127.0.1.1\tnew kern old.lan extra\n", "the replaced pending name leaves")
    t.raises(sp.Invalid, lambda: s.set_computer_name("bad name", s.host_base()), "bad name refused")
    t.ok(len(s.list_backups()["hostname"]) >= 5, "backups of both files", len(s.list_backups()["hostname"]))


def logging():
    t.eq(sp.log_args("SetSystemEnvironment", ({"TOKEN": "secret-value"}, ["X"], ["TOKEN"], "b")),
         {"set": ["TOKEN"], "remove": ["X"], "confirmed": ["TOKEN"]}, "the log keeps names, never values")
    long_str = "A" * 120
    la_env = sp.log_args("SetSystemEnvironment", ({long_str: "val"}, [long_str], [long_str], "b"))
    t.eq(la_env, {"set": ["A" * 40], "remove": ["A" * 40], "confirmed": ["A" * 40]},
         "log_args truncates SetSystemEnvironment names to 40 chars")
    t.eq(sp.log_args("SetComputerName", (long_str, "b")), {"name": "A" * 40},
         "log_args truncates SetComputerName to 40 chars")
    t.eq(sp.log_args("RestoreBackup", (long_str, "B" * 100)), {"kind": "A" * 40, "name": "B" * 40},
         "log_args truncates RestoreBackup args to 40 chars")
    t.eq(sp.log_args("SetBootSettings", ({long_str: "B" * 100, "base": "0" * 64},)), {"A" * 40: "B" * 40},
         "log_args truncates SetBootSettings keys/values to 40 chars")
    for fn in (lambda: sp.check_name(long_str + "!"), lambda: sp.check_hostname(long_str + "!"),
               lambda: sp.boot_values({"default": long_str}, [])):
        try:
            fn()
            t.ok(False, "expected Invalid")
        except sp.Invalid as e:
            t.ok("A" * 41 not in str(e), "error message truncates caller value to 40 chars", str(e))
    import types
    _root, s = fresh("logcap")
    os.makedirs(s.paths.state_dir, exist_ok=True)
    with open(s.paths.log_file, "w") as f:
        f.write("x" * sp.MAX_LOG_BYTES)
    sp.Service.log(types.SimpleNamespace(sp=s), 1000, 123, "SetComputerName", (long_str, "b"), "done")
    t.ok(os.path.isfile(s.paths.log_file + ".1"), "changes.log rotates at MAX_LOG_BYTES")
    new_log = rd(s.paths.log_file)
    t.ok("A" * 40 in new_log and "A" * 41 not in new_log, "Service.log truncates caller name to 40 chars", new_log)


def hardening():
    """Audit wave B0 / H5: a system PATH folder in front of /usr/bin is the risky tier, a boot restore runs
    update-grub inside (under the lock) with a rollback, the parent walk fails closed past MAX_DEPTH."""
    # PATH prepends (system scope only; the user's own PATH keeps its plain tier)
    for v in ("/opt/evil:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
              "/home/someone/bin:/usr/bin:/bin", ":/usr/bin:/bin", ".:/usr/bin:/bin", "/usr/bin:/bin:bin",
              "/tmp:/usr/bin:/bin"):
        t.eq(sp.risk("PATH", v, system=True), "path", "a system PATH %r is risky (folder in front / relative)" % v[:30])
    for v in ("/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin",
              "/usr/local/bin:/usr/bin:/bin:/opt/tools/bin", "/usr/bin/:/bin/"):
        t.eq(sp.risk("PATH", v, system=True), None, "a system PATH %r stays plain (standard folders first)" % v[:30])
    t.eq(sp.risk("PATH", "/home/someone/bin:/usr/bin:/bin"), None, "a user PATH with a folder in front stays plain")
    root, s = fresh("prepend")
    base = sp.sha256_file(s.paths.environment)
    evil = "/opt/x/bin:" + sp.environment_values(rd(s.paths.environment))["PATH"]
    t.raises(sp.Invalid, lambda: s.set_system_env({"PATH": evil}, [], [], base),
             "a system PATH prepend without the typed name is refused")
    t.eq(s.check_env_request({"PATH": evil}, [], ["PATH"]), {"PATH": "path"},
         "a system PATH prepend confirmed = a risky request (ACTION_ENV_RISKY, password every time)")
    t.eq(s.check_env_request({"PATH": evil.split(":", 1)[1] + ":/opt/x/bin"}, [], []), {},
         "the same folder appended needs no typed confirmation")
    t.eq(s.env_action({"PATH": evil.split(":", 1)[1] + ":/opt/x/bin"}, [], []), sp.ACTION_ENV_RISKY,
         "system PATH always requires non-cached ACTION_ENV_RISKY even when appended")
    # RestoreBackup of a boot backup: update-grub inside, a failure puts the files back
    root, s = fresh("restore")
    st = s.boot_state()
    s.set_boot({"timeout": 10, "menu": True, "base": st["base"]})
    first = s.list_backups()["boot"][0]["name"]
    calls = os.path.join(root, "update-grub.calls")
    n0 = len(rd(calls).splitlines())
    s.restore_backup("boot", first)
    t.eq(len(rd(calls).splitlines()), n0 + 1, "restoring a boot backup runs update-grub itself")
    t.ok("GRUB_TIMEOUT=2" in rd(s.paths.default_grub), "the restored /etc/default/grub is back")
    s.set_boot({"timeout": 10, "menu": True, "base": s.boot_state()["base"]})
    good = (rd(s.paths.default_grub), rd(s.paths.grub_cfg))
    for mode in ("fail", "bad"):
        with open(os.path.join(root, "update-grub.mode"), "w") as f:
            f.write(mode)
        nb = len(s.list_backups()["boot"])
        try:
            s.restore_backup("boot", first)
            t.ok(False, "update-grub %s must fail the restore" % mode)
        except sp.Failed as e:
            t.ok("as they were" in str(e), "update-grub %s: the restore fails and says the files are back" % mode,
                 str(e)[:100])
        t.eq((rd(s.paths.default_grub), rd(s.paths.grub_cfg)), good,
             "update-grub %s: /etc/default/grub and grub.cfg as before the restore" % mode)
        t.eq(len(s.list_backups()["boot"]), nb + 1, "update-grub %s: the pre-restore backup is kept" % mode)
    os.unlink(os.path.join(root, "update-grub.mode"))
    t.ok(s.lock.acquire(blocking=False), "the lock is free again after a failed restore")
    s.lock.release()
    held = []
    real = s._update_grub
    s._update_grub = lambda: (held.append(not s.lock.acquire(blocking=False)), real())[1]
    s.restore_backup("boot", first)
    t.eq(held, [True], "update-grub runs while the restore holds the lock")
    # the parent walk: fail closed past MAX_DEPTH
    proc = os.path.join(work, "proc")

    def chain(start, n, env=b"HOME=/x\0"):
        for i in range(n):
            pid = start + i
            os.makedirs(os.path.join(proc, str(pid)), exist_ok=True)
            with open(os.path.join(proc, str(pid), "environ"), "wb") as f:
                f.write(env)
            with open(os.path.join(proc, str(pid), "stat"), "w") as f:
                f.write("%d (sh) S %d 0 0\n" % (pid, pid + 1 if i < n - 1 else 1))
    chain(1000, 50)
    t.eq(sp.agent_in_tree(1000, 1, proc=proc), None, "a clean chain of 50 parents passes")
    chain(5000, sp.MAX_DEPTH + 20)
    t.eq(sp.agent_in_tree(5000, 1, proc=proc), -1, "a chain deeper than MAX_DEPTH is refused (fail closed)")
    chain(9000, sp.MAX_DEPTH)
    t.eq(sp.agent_in_tree(9000, 1, proc=proc), None, "exactly MAX_DEPTH clean parents still pass")
    t.eq(sp.agent_in_tree(0, 1, proc=proc), -1, "pid=0 fails closed")
    t.eq(sp.agent_in_tree(-5, 1, proc=proc), -1, "pid=-5 fails closed")
    t.eq(sp.agent_in_tree(True, 1, proc=proc), -1, "pid=True fails closed")
    for pid, ppid in ((9900, 9901), (9901, 9900), (9902, 0), (9903, -2)):
        os.makedirs(os.path.join(proc, str(pid)), exist_ok=True)
        with open(os.path.join(proc, str(pid), "environ"), "wb") as f:
            f.write(b"HOME=/x\0")
        with open(os.path.join(proc, str(pid), "stat"), "w") as f:
            f.write("%d (sh) S %d 0 0\n" % (pid, ppid))
    t.eq(sp.agent_in_tree(9900, 1, proc=proc), -1, "parent cycle fails closed")
    t.eq(sp.agent_in_tree(9902, 1, proc=proc), -1, "ppid=0 fails closed")
    t.eq(sp.agent_in_tree(9903, 1, proc=proc), -1, "ppid=-2 fails closed")
    t.eq(sp.MAX_CALLS, 16, "16 calls at once at most (Busy beyond)")


def mitigations():
    root, s = fresh("mit")
    st_ext = s.mitigations_state()
    t.ok((st_ext["current_boot"], st_ext["next_boot"]) == (True, False) and st_ext["external_off"],
         "default-grub fixture with mitigations=off detected as external_off", st_ext)
    # Clean GRUB default without external mitigations=off (fresh install default)
    clean_grub = rd(s.paths.default_grub).replace(" mitigations=off", "")
    with open(s.paths.default_grub, "w") as f:
        f.write(clean_grub)
    st = s.mitigations_state()
    t.eq((st["current_boot"], st["next_boot"], st["pending_reboot"], st["managed_exists"]),
         (True, True, False, False), "fresh root: Current Boot & Next Boot On — Safe Default")
    t.eq(st["summary"], {"total": 3, "mitigated": 2, "vulnerable": 0, "not_affected": 1, "unknown": 0},
         "vulnerabilities parsed", st["summary"])
    old_grub = rd(s.paths.default_grub)
    res_off = s.set_mitigations(False, st["base"])
    t.ok(res_off["changed"] and res_off["backup"].startswith(os.path.join(root, "var/backups/nfua-sysprop")),
         "off: atomic backup in /var/backups/nfua-sysprop/", res_off["backup"])
    t.eq(rd(s.paths.default_grub), old_grub, "/etc/default/grub untouched")
    t.ok(os.path.exists(s.paths.mitigations_cfg) and "mitigations=off" in rd(s.paths.mitigations_cfg),
         "60-nfua-mitigations.cfg written")
    t.eq(len(rd(os.path.join(root, "update-grub.calls")).splitlines()), 1, "update-grub ran")
    st2 = s.mitigations_state()
    t.eq((st2["current_boot"], st2["next_boot"], st2["pending_reboot"]), (True, False, True),
         "pending reboot until /proc/cmdline reflects next boot")
    t.raises(sp.Changed, lambda: s.set_mitigations(True, st["base"]), "stale base refused")
    # Rollback on update-grub failure while keeping 60-nfua-mitigations.cfg
    good_cfg = rd(s.paths.grub_cfg)
    good_mit = rd(s.paths.mitigations_cfg)
    for mode in ("fail", "bad"):
        with open(os.path.join(root, "update-grub.mode"), "w") as f:
            f.write(mode)
        t.raises(sp.Failed, lambda: s.set_mitigations(True, st2["base"]), "rollback on %s" % mode)
        t.eq((rd(s.paths.grub_cfg), rd(s.paths.mitigations_cfg)), (good_cfg, good_mit),
             "rollback restored 60-nfua-mitigations.cfg and grub.cfg on %s" % mode)
    os.unlink(os.path.join(root, "update-grub.mode"))
    res_on = s.set_mitigations(True, st2["base"])
    t.ok(res_on["changed"] and not os.path.exists(s.paths.mitigations_cfg), "on removes 60-nfua-mitigations.cfg")
    t.eq(rd(s.paths.default_grub), old_grub, "/etc/default/grub still untouched")
    with open(s.paths.proc_cmdline, "w") as f:
        f.write("BOOT_IMAGE=/vmlinuz root=UUID=x mitigations=off quiet\n")
    t.eq(s.mitigations_state()["current_boot"], False, "cmdline mitigations=off parsed as Off")
    # Last token wins in /proc/cmdline
    with open(s.paths.proc_cmdline, "w") as f:
        f.write("BOOT_IMAGE=/vmlinuz root=UUID=x mitigations=off mitigations=auto quiet\n")
    t.eq(s.mitigations_state()["current_boot"], True, "last token wins: mitigations=off mitigations=auto -> On")
    # Comments with apostrophes + # mitigations=off in /etc/default/grub & 90-custom.cfg override
    with open(s.paths.default_grub, "w") as f:
        f.write("GRUB_DEFAULT=0\nGRUB_CMDLINE_LINUX_DEFAULT='quiet splash' # don't change # mitigations=off\n")
    t.eq(s.mitigations_state()["next_boot"], True, "# comments & apostrophes ignored")
    # 90-custom.cfg overriding 60-nfua-mitigations.cfg
    st_clean = s.mitigations_state()
    s.set_mitigations(False, st_clean["base"])
    t.eq(s.mitigations_state()["next_boot"], False, "60-nfua-mitigations.cfg disables mitigations in grub.cfg")
    t.ok("mitigations=off" in rd(s.paths.grub_cfg), "stand-in update-grub propagated 60-nfua-mitigations.cfg into grub.cfg")
    c90 = os.path.join(s.paths.default_grub_d, "90-custom.cfg")
    with open(c90, "w") as f:
        f.write('GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT} mitigations=auto"\n')
    t.eq(s.mitigations_state()["next_boot"], True, "90-custom.cfg mitigations=auto overrides 60-nfua-mitigations.cfg")
    os.unlink(c90)
    # Symlink rejection when disabling & dangling symlink removal when enabling
    s.set_mitigations(True, s.mitigations_state()["base"])
    os.symlink("/nonexistent/evil-target", s.paths.mitigations_cfg)
    t.raises(sp.Invalid, lambda: s.set_mitigations(False, "symlink"), "refuses symlink 60-nfua-mitigations.cfg")
    st_link = s.mitigations_state()
    t.eq((st_link["managed_is_link"], st_link["base"]), (True, "symlink"), "dangling symlink reported as symlink")
    res_unlink = s.set_mitigations(True, st_link["base"])
    t.ok(res_unlink["changed"] and not os.path.lexists(s.paths.mitigations_cfg),
         "enabling mitigations cleanly unlinks dangling symlink")
    # Verification catches dropmit (update-grub failed to write mitigations=off into grub.cfg)
    with open(os.path.join(root, "update-grub.mode"), "w") as f:
        f.write("dropmit")
    t.raises(sp.Failed, lambda: s.set_mitigations(False, s.mitigations_state()["base"]),
             "dropmit fails verification and rolls back")
    t.ok(not os.path.lexists(s.paths.mitigations_cfg), "rollback removed 60-nfua-mitigations.cfg after dropmit")
    os.unlink(os.path.join(root, "update-grub.mode"))


for fn in (rules, environment, boot, dualboot, hostname, logging, hardening, mitigations):
    t.section(fn)
t.eq(fixture.host_checks(), before, "the real /etc/environment, /etc/default/grub, /etc/hostname, /etc/hosts, "
     "/boot/grub and ~/.config/environment.d did not change")
sys.exit(t.finish())
