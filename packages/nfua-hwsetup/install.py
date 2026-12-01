#!/usr/bin/env python3
"""Hardware setup (nfua-hwsetup): system defaults installed only where the hardware matches.

    python3 install.py --plan [--json]       what this computer has and what each part would do (changes nothing)
    python3 install.py --system              the root parts, run AS USER (it asks sudo itself for each file;
                                             its record stays in ~/.local/share/nfua-hwsetup):
                                               hybrid GPU sleep: /etc/X11/xorg.conf.d/31-nfua-hybrid-gpu-sleep.conf
                                               (AutoAddGPU off) + a udev rule that lets the PCIe port above the
                                               discrete GPU power down (power/control = auto);
                                               dual network route protection: /etc/sysctl.d/90-nfua-route-heal.conf
                                               (arp_ignore 1, arp_announce 2) + the NetworkManager dispatcher
                                               script 90-nfua-route-heal
                                               Wi-Fi country helper (only with a Wi-Fi adapter):
                                               io.github.nfuaos.HwSetup1 for Network Settings
                                               GRUB boot menu name (every computer with GRUB):
                                               /etc/default/grub.d/60-nfua-distributor.cfg
                                               (GRUB_DISTRIBUTOR="NFUA OS") + /etc/grub.d/06_nfua_menu_colors,
                                               then update-grub
    python3 install.py --system --skip ID[,ID] | --skip none
                                             opt out of parts (xconf, bridge, route, regdomain, distributor) whatever
                                             the hardware says; kept in the record; none = no opt-out
    python3 install.py --system --dry-run    every step it would take, no root, nothing changes
    python3 install.py --system --undo       puts back what it changed (backups in /var/backups/nfua-hwsetup)
    python3 install.py --system --status     what is installed (JSON)
    python3 install.py --user [--dry-run | --undo | --status]
                                             your part: Chromium-based browsers decode video on the GPU (VA-API
                                             features where the driver offers them); on a hybrid laptop
                                             Chromium-based apps render on the integrated GPU (environment.d +
                                             flags files + a sign-in refresh)
    python3 install.py --user --refresh      (the sign-in autostart) rewrite the render node if it moved
    python3 install.py --user --browser APP-ID=NAME-flags.conf [--dry-run]
                                             the user part + that sandboxed browser's own flags file
                                             (~/.var/app/APP-ID/config/NAME-flags.conf): video decoding on the
                                             GPU where its driver offers it, the integrated GPU's render node on
                                             a hybrid laptop (App Installer runs it after installing a
                                             Chromium-based browser); nothing on a computer without either
    python3 install.py --distro --target ROOT [--ram-bytes N] [--locale L] [--timezone TZ] [--dry-run [--json]]
                                             the installer (as root): the distro defaults into the installed
                                             system's root ROOT (never "/" or the running root's file system):
                                             RAM-scaled memory, zram, crash dump cap, NVIDIA units only with the
                                             driver, gpu-manager at the first start, the Wi-Fi country,
                                             the GRUB boot menu name
    python3 install.py --distro --target ROOT --undo [--dry-run]
    python3 install.py --boot [--root DIR] [--dry-run [--json] | --undo [--dry-run]]
                                             boot-time hardware and laptop quirks (run by nfua-gpu-firstboot):
                                             hybrid GPU sleep + bridge PM / runtime D3, NVIDIA sleep memory
                                             preservation, route-heal, dynamic /etc/skel VA-API flags
    python3 install.py --system --destdir DIR
                                             the package nfua-hwsetup (NFUA OS image, contract K1): writes only under
                                             DIR: this folder as /usr/lib/nfua/nfua-hwsetup (the installer's
                                             defaults step runs its --distro), the Wi-Fi country helper as
                                             /usr/libexec/nfua/nfua-hwsetup-helper with its D-Bus activation, bus
                                             policy (/usr/share/dbus-1/system.d) and polkit action, the first-boot
                                             script /usr/libexec/nfua/nfua-gpu-firstboot (--distro's unit then runs
                                             it), and /usr/bin/prime-run (NVIDIA PRIME render offload wrapper). Runs
                                             anywhere, also as root of the image build; changes nothing else

Every part first detects the hardware: on a computer where it does not match it changes nothing and
says why. An automation session may only use --plan, --dry-run, --status and --system --skip (the record
only). Under euid 0 only --distro (and --version) runs. Tests: $NFUA_SYSROOT = a fake
sysfs / proc tree to read, $NFUA_HWSETUP_ROOT = a fake root to install into (no sudo, commands logged).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)                     # also under python3 -I (the ISO: -I -B, cwd elsewhere, as root)


def _library_dir():
    """The development library ($NFUA_COMMON, else a sibling `nfua-common` checkout) when it exists;
    None = the installed one on the normal path (the ISO: /usr/lib/python3/dist-packages/nfua_common)."""
    d = os.environ.get("NFUA_COMMON")
    if not d:
        d = os.path.join(os.path.dirname(HERE), "nfua-common")
    return d if os.path.isdir(os.path.join(d, "nfua_common")) else None


if _library_dir():
    sys.path.insert(1, _library_dir())
import nfua_common                                 # noqa: E402
from nfua_common import automation, installer      # noqa: E402
from nfua_hwsetup import APP as APP_NAME, LIBRARY_VERSION, VERSION  # noqa: E402

USAGE = ("usage: install.py --plan [--json] | --system [--dry-run | --undo | --status] [--skip ID[,ID] | --skip none] | "
         "--system --destdir DIR | "
         "--user [--dry-run | --undo | --status | --refresh | --auto] [--browser APP-ID=NAME-flags.conf] | --version | "
         "--distro --target ROOT [--ram-bytes N] [--locale L] [--timezone TZ] [--dry-run [--json] | --undo [--dry-run]] | "
         "--boot [--root DIR] [--dry-run [--json] | --undo [--dry-run]]")
MODES = ("--plan", "--system", "--user", "--version", "--distro", "--boot")
MODIFIERS = {"--plan": ("--json",), "--system": ("--dry-run", "--undo", "--status", "--skip"),
             "--user": ("--dry-run", "--undo", "--status", "--refresh", "--auto", "--browser"), "--version": (),
             "--distro": ("--target", "--ram-bytes", "--locale", "--timezone", "--dry-run", "--json", "--undo"),
             "--boot": ("--root", "--dry-run", "--json", "--undo")}
VALUED = ("--skip", "--target", "--ram-bytes", "--locale", "--timezone", "--browser", "--root")


def parse(argv):
    """(mode, {flag: True | value}) or None. Valued options take `--opt VALUE` or `--opt=VALUE`."""
    modes, opts = [], {}
    it = iter(argv)
    for a in it:
        key, eq, val = a.partition("=")
        if a in MODES:
            modes.append(a)
            continue
        if key in VALUED:
            if not eq:
                val = next(it, None)
                if val is None or val.startswith("--"):
                    return None
            if key in opts or not val:
                return None
            opts[key] = val
            continue
        if eq or a in opts:
            return None
        opts[a] = True
    if len(modes) != 1 or any(k not in MODIFIERS[modes[0]] for k in opts):
        return None
    return modes[0], opts


def distro(opts):
    from nfua_hwsetup import distro as d
    dry, js, und = "--dry-run" in opts, "--json" in opts, "--undo" in opts
    if (js and not dry) or (und and (js or any(k in opts for k in ("--ram-bytes", "--locale", "--timezone")))):
        print(USAGE, file=sys.stderr)
        return 2
    ram = opts.get("--ram-bytes")
    if ram is not None:
        try:
            ram = int(ram)
            if ram <= 0:
                raise ValueError
        except ValueError:
            print("install.py --distro: --ram-bytes takes a positive whole number of bytes", file=sys.stderr)
            return 2
    return d.main(opts.get("--target"), ram, opts.get("--locale"), opts.get("--timezone"), dry, js, und)


def boot_cmd(opts, euid=None):
    from nfua_hwsetup import boot as b
    dry, js, und = "--dry-run" in opts, "--json" in opts, "--undo" in opts
    if (js and not dry) or (und and js):
        print(USAGE, file=sys.stderr)
        return 2
    return b.main(opts.get("--root"), dry=dry, js=js, do_undo=und, euid=euid)


def plan_all(as_json):
    from nfua_hwsetup import plan, system
    h, n, parts = system.gather()
    u = plan.user_plan(h)
    if as_json:
        rows = [dict({k: v for k, v in p.items() if k != "files"}, files=[f for f, _d, _m in p["files"]])
                for p in parts]
        print(json.dumps({"graphics": h, "network": n, "system": rows, "user": u}, indent=1, default=str))
        return 0
    for line in system.detected(h, n):
        print(line)
    print("\nRoot parts (install.py --system):")
    for p in parts:
        system.show_part(p, print)
    print("\nYour part (install.py --user):")
    system.show_part(u, print)
    return 0


BUS = "io.github.nfuaos.HwSetup1"
POLKIT_FILE = "io.github.nfuaos.hwsetup"           # /usr/share/polkit-1/actions/<this>.policy


def system_stage(st):
    """install.py --system --destdir DIR (contract K1): the package's files under DIR (see the module text)."""
    # ".git": in a git worktree it is a file (the library skips only a .git folder); LICENSE: the package's
    # copyright file carries the licence
    st.code(source=HERE, skip_globs=tuple(installer.CODE_SKIP_GLOBS) + (".git", "LICENSE"), extra_skip=("packaging",))
    # mode 755: helper.py starts with #!/usr/bin/python3 -I (lintian executable-not-elf-or-script satisfied),
    # matching every other root helper in /usr/libexec/nfua.
    helper_file = st.helper(os.path.basename(plan_names()[0]), source=os.path.join(HERE, "nfua_hwsetup", "helper.py"),
                            mode=0o755)
    st.helper(os.path.basename(plan_names()[1]), source=os.path.join(HERE, "system", "nfua-gpu-firstboot"))
    st.file("/usr/bin/prime-run", source=os.path.join(HERE, "system", "prime-run"), mode=0o755)
    st.dbus_system_service(BUS, "/usr/bin/python3 -I -B " + st.helper_path(os.path.basename(plan_names()[0])))
    st.dbus_policy(BUS, source=os.path.join(HERE, "system", BUS + ".conf"))
    st.polkit(POLKIT_FILE, source=os.path.join(HERE, "system", POLKIT_FILE + ".policy"))
    from nfua_hwsetup import distro as d
    st.system_unit("nfua-gpu-firstboot.service", d.firstboot_unit_text(
        st.helper_path(os.path.basename(plan_names()[1])),
        mark="# Packaged by nfua-hwsetup (enabled in target by install.py --distro).",
        undo=None,
    ))
    st.autostart(
        "nfua-hwsetup-user",
        Name="Hardware setup (video and hybrid GPU defaults)",
        Comment="Applies VA-API video decoding and hybrid GPU defaults at sign-in (nfua-hwsetup)",
        Exec="/usr/bin/python3 -I %s/install.py --user --auto" % st.app_dir(),
    )
    print("staged %d files under %s (code, helper %s, first-boot script + unit, autostart, prime-run, D-Bus + polkit)"
          % (len(st.files), st.destdir, helper_file[len(st.destdir):]))
    return 0


def plan_names():
    from nfua_hwsetup import plan
    return plan.PACKAGED_HELPER, plan.PACKAGED_FIRSTBOOT


def main(argv, euid=None):
    if "--system" in argv and any(a == "--destdir" or a.startswith("--destdir=") for a in argv):
        # the package stage comes before every other rule here (the image build runs it as root of its own
        # user namespace); main_flags refuses DIR "/" and any other word
        def other(*_a):
            print(USAGE, file=sys.stderr)
            return 2
        return installer.main_flags(list(argv), other, other, system=system_stage, app=APP_NAME)
    got = parse(list(argv))
    if got is None:
        print(USAGE, file=sys.stderr)
        return 2
    mode, opts = got
    if mode == "--version":
        print(VERSION)
        return 0
    if (os.geteuid() if euid is None else euid) == 0 and mode not in ("--distro", "--boot"):
        print("install.py %s: not as root. Under euid 0 only --distro and --boot run; "
              "run %s as your own user (it asks sudo itself where it needs root)" % (mode, mode),
              file=sys.stderr)
        return 2
    nfua_common.require(1, LIBRARY_VERSION)
    if mode == "--distro":
        return distro(opts)
    if mode == "--boot":
        return boot_cmd(opts, euid=euid)
    if mode == "--plan":
        return plan_all("--json" in opts)
    acts = set(opts) & {"--undo", "--status", "--refresh", "--auto"}
    if len(acts) > 1 or ("--dry-run" in opts and acts & {"--status", "--refresh"}):
        print(USAGE, file=sys.stderr)
        return 2
    if mode == "--system":
        from nfua_hwsetup import system
        skip = None
        if "--skip" in opts:
            if acts:
                print(USAGE, file=sys.stderr)
                return 2
            skip, err = system.parse_skip(opts["--skip"])
            if err:
                print(err, file=sys.stderr)
                return 2
        return system.main(opts, skip=skip)
    from nfua_hwsetup import user
    dry = "--dry-run" in opts
    if "--browser" in opts and acts:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if "--status" in opts:
            print(json.dumps(user.status(HERE), indent=1))
            return 0
        if "--undo" in opts:
            return installer.exit_code(user.undo(HERE, dry))
        if "--refresh" in opts:
            return user.refresh(HERE)
        if "--auto" in opts:
            return user.auto(HERE, dry)
        return user.install(HERE, dry, browser=opts.get("--browser"))
    except automation.Refused as e:
        return e.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
