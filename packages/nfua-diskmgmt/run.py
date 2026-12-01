#!/usr/bin/env python3
"""Disk Management.

    nfua-diskmgmt                   open Disk Management, or bring the open window to the front
    nfua-diskmgmt --properties X    open the Properties of disk or volume X (Disk 0, sdb, /dev/sdb1,
                                    a label, a letter such as G:, a UUID or a mount point)
    nfua-diskmgmt --list [--json]   print the disks and volumes (no window; read-only)
    nfua-diskmgmt --status          JSON: running or not, pid, counts (read-only, also when not running)
    nfua-diskmgmt --plan ACTION X [key=value ...] [--json]
                                    dry run: tier, warnings, the exact udisks calls, before / after
                                    (read only; nothing is sent). ACTION: format delete extend
                                    shrink paths active label mount unmount repair new initialize
                                    convert offline. Keys: fs= label= quick= size= amount= path= op= style=
    nfua-diskmgmt --ntfs-state X [--json]
                                    the state the other OS left NTFS volume X in (letter, label, device, UUID
                                    or mount point): hibernated / unclean (Fast Startup: mount it
                                    read-only) / dirty (offer Check and Repair) / clean, the message
                                    to show, the how-to text and the udisks Mount options to use.
                                    Read-only; exit 0, 1 when X is no volume. The Explorer's hook.
    nfua-diskmgmt --ntfs-driver [--json]
                                    which driver udisks mounts NTFS with (ntfs3 / ntfs-3g); read-only
    nfua-diskmgmt --format X        only the Format dialog for volume X (then the usual question,
                                    the password prompt and the change); no main window
    nfua-diskmgmt --write-image [IMAGE] [--to DISK]
                                    the USB image writer window (also `nfua-usbwriter`): write a
                                    hybrid ISO or a disk image (.iso .img .raw, also .xz .gz .bz2
                                    .zst) to a USB drive, read it back to verify, eject
    nfua-diskmgmt --image-info IMAGE [--sha256] [--json]
                                    what the image is (hybrid ISO / raw / ISO without a boot
                                    record), its size and label; read-only
    nfua-diskmgmt --targets [--json]
                                    the drives an image may be written to, and why the others not
    nfua-diskmgmt --write IMAGE --to DISK --dry-run [--json]
                                    the write as a plan (what is erased, the udisks calls); the
                                    command line never writes
    nfua-diskmgmt --do refresh      read the disks again in the running window
    nfua-diskmgmt --quit            close the open window

Exit codes: 0 done, 1 refused / failed, 2 usage.

Not resident. Every change goes through udisks over D-Bus (polkit asks for the administrator
password), only on the user's click in the window, after a dry run and the tier's warning:
A refused (the running system), B red warning + typed confirmation (other systems, kept backups),
C the usual warning (data volumes). Changes and refusals go to
~/.config/nfua/diskmgmt/changes.log. Never sudo, pkexec, parted, mkfs or wipefs. An automation session
never changes anything (the command line has no change command at all).
"""

import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import wire  # noqa: E402,F401  (finds the library)
from nfua_common import cli, embed, instance, scale          # standard library only: no Qt here

APP = wire.APP
SOCK = instance.socket_path(APP)
KEYS = {"refresh": cli.Action("read the disks again (Action > Refresh)")}


def stopped_state():
    import disks
    from nfua_common import theme
    st = {"visible": False}
    st.update(theme.status_fields("apps", has_light=True))
    try:
        st.update(disks.scan(read_smart=False).counts())
    except Exception as e:                 # a status must answer, whatever the disks say
        st["error"] = repr(e)
    return st


def plan_cli(rest):
    js = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if len(rest) < 2:
        print("nfua-diskmgmt: --plan ACTION DISK-OR-VOLUME [key=value ...] [--json]", file=sys.stderr)
        return 2
    action, target, params = rest[0], rest[1], {}
    for kv in rest[2:]:
        if "=" not in kv:
            print("nfua-diskmgmt: --plan options are key=value, not %r" % kv, file=sys.stderr)
            return 2
        k, v = kv.split("=", 1)
        params[k] = v
    import actions
    import disks
    if action not in actions.TITLES:
        print("nfua-diskmgmt: unknown action %r (%s)" % (action, " ".join(actions.TITLES)), file=sys.stderr)
        return 2
    lay = None
    try:
        lay = disks.scan(read_smart=False)
        p = actions.make_plan(lay, action, target, params)
    except actions.Refused as e:
        if js:
            it = lay.find(target) if lay is not None else None
            tier = (actions.tier_of(it, action) if it is not None and it.kind != "gap" else
                    getattr(it, "tier", None)) if it is not None else None
            print(json.dumps({"action": action, "target": target, "allowed": False, "tier": tier,
                              "reason": str(e), "refused": str(e)}, indent=1))
        else:
            print("Refused: %s" % e)
        return 1
    except Exception as e:
        print("nfua-diskmgmt: could not plan: %s" % e, file=sys.stderr)
        return 1
    if js:
        d = p.as_dict()
        d.update({"allowed": True, "reason": "; ".join(p.warnings) if p.tier == "B" else ""})
        print(json.dumps(d, indent=1, default=str))
    else:
        print(actions.plan_text(p))
    return 0


def ntfs_state_cli(rest):
    js = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if not rest:
        print("nfua-diskmgmt: --ntfs-state DRIVE [--json]", file=sys.stderr)
        return 2
    import disks
    import ntfs
    try:
        lay = disks.scan(read_smart=False)
        out = ntfs.explorer_hook(lay, " ".join(rest))
    except Exception as e:
        print("nfua-diskmgmt: could not read the disks: %s" % e, file=sys.stderr)
        return 1
    if out is None:
        if js:
            print(json.dumps({"target": " ".join(rest), "error": "no such volume"}))
        else:
            print("nfua-diskmgmt: %s is not a volume" % " ".join(rest), file=sys.stderr)
        return 1
    if js:
        print(json.dumps(out, indent=1))
    else:
        print("%s (%s): %s%s" % (out["name"], out["device"], out["state"], " - read-only" if out.get("read_only") else ""))
        for k in ("message", "how_to", "error"):
            if out.get(k):
                print(out[k])
    return 0


def _opt(rest, name):
    if name in rest:
        i = rest.index(name)
        if i + 1 < len(rest):
            v = rest[i + 1]
            del rest[i:i + 2]
            return v
        del rest[i]
        return ""
    return None


def image_info_cli(rest):
    js = "--json" in rest
    want_sha = "--sha256" in rest
    rest = [a for a in rest if a not in ("--json", "--sha256")]
    if len(rest) != 1:
        print("nfua-diskmgmt: --image-info IMAGE [--sha256] [--json]", file=sys.stderr)
        return 2
    import imagewriter
    try:
        info = imagewriter.inspect(rest[0])
        if want_sha:
            info["sha256"] = imagewriter.sha256(rest[0])
    except imagewriter.Refused as e:
        print(json.dumps({"image": rest[0], "error": str(e)}) if js else "nfua-diskmgmt: %s" % e,
              file=sys.stdout if js else sys.stderr)
        return 1
    if js:
        print(json.dumps(info, indent=1))
    else:
        import disks
        print("%s: %s, %s%s%s" % (info["name"], info["kind_text"], disks.gb(info["size"]) if info["size"]
                                  else "size unknown", (", label " + info["label"]) if info["label"] else "",
                                  ", EFI boot" if info["efi"] else ""))
        if want_sha:
            print("SHA-256 %s" % info["sha256"])
    return 0


def targets_cli(rest):
    if rest not in ([], ["--json"]):
        print("nfua-diskmgmt: --targets takes only --json", file=sys.stderr)
        return 2
    import disks
    import imagewriter
    try:
        lay = disks.scan(read_smart=False)
    except Exception as e:
        print("nfua-diskmgmt: could not read the disks: %s" % e, file=sys.stderr)
        return 1
    rows = [{"device": d.path, "name": d.name, "model": d.display_model, "size": d.size, "bus": d.device_type,
             "ok": not why, "why": why or None, "volumes": imagewriter.volume_lines(d)}
            for d, why in imagewriter.targets(lay)]
    if rest:
        print(json.dumps(rows, indent=1))
    else:
        for r in rows:
            print("%-4s %s - %s (%s)%s" % ("yes" if r["ok"] else "no", r["device"], r["model"],
                                          disks.gb(r["size"]), "" if r["ok"] else ": " + r["why"]))
    return 0


def write_cli(rest):
    rest = list(rest)
    js = "--json" in rest
    dry = "--dry-run" in rest
    rest = [a for a in rest if a not in ("--json", "--dry-run")]
    to = _opt(rest, "--to")
    if len(rest) != 1 or not to:
        print("nfua-diskmgmt: --write IMAGE --to DISK --dry-run [--json]", file=sys.stderr)
        return 2
    if not dry:
        print("nfua-diskmgmt: the command line only plans (add --dry-run); write from the window: "
              "nfua-diskmgmt --write-image IMAGE", file=sys.stderr)
        return 2
    import disks
    import imagewriter
    try:
        info = imagewriter.inspect(rest[0])
        p = imagewriter.plan(disks.scan(read_smart=False), info, to)
    except imagewriter.Refused as e:
        print(json.dumps({"image": rest[0], "target": to, "refused": str(e)}, indent=1) if js else "Refused: %s" % e)
        return 1
    print(json.dumps(p.as_dict(), indent=1, default=str) if js else imagewriter.plan_text(p))
    return 0


def main():
    try:
        spec = embed.parse(sys.argv)           # Computer Management: --embed-into SLOT --embed-top TOP
    except ValueError as e:
        print("nfua-diskmgmt: %s" % e, file=sys.stderr)
        return 2
    args = sys.argv[1:]
    if args[:1] in (["--help"], ["-h"]):
        print(__doc__.strip())
        return 0
    wire.migrate()                             # once: the old settings folder copied to the new one
    if args[:1] and args[0] in cli.HOOKS:
        return cli.run_hooks(args, APP, KEYS, SOCK, None, stopped=stopped_state, strict=True)
    if args[:1] == ["--list"]:
        rest = args[1:]
        if rest not in ([], ["--json"]):
            print("nfua-diskmgmt: --list takes only --json", file=sys.stderr)
            return 2
        import disks
        try:
            lay = disks.scan()
        except Exception as e:
            print("nfua-diskmgmt: could not read the disks: %s" % e, file=sys.stderr)
            return 1
        if rest == ["--json"]:
            print(json.dumps(lay.as_dict(), indent=1, default=str))
        else:
            print(disks.text_list(lay))
        return 0
    if args[:1] == ["--plan"]:
        return plan_cli(args[1:])
    if args[:1] == ["--ntfs-state"]:
        return ntfs_state_cli(args[1:])
    if args[:1] == ["--ntfs-driver"]:
        rest = args[1:]
        if rest not in ([], ["--json"]):
            print("nfua-diskmgmt: --ntfs-driver takes only --json", file=sys.stderr)
            return 2
        import ntfs
        info = ntfs.driver_info()
        if rest:
            print(json.dumps(info, indent=1))
        else:
            print("NTFS volumes mount with %s%s (%s)." % (info["driver"], "" if info.get("ntfs3g") else
                                                          "; ntfs-3g is not installed", info["file"]))
        return 0
    if args[:1] == ["--image-info"]:
        return image_info_cli(args[1:])
    if args[:1] == ["--targets"]:
        return targets_cli(args[1:])
    if args[:1] == ["--write"]:
        return write_cli(args[1:])
    if args[:1] == ["--write-image"]:
        rest = args[1:]
        to = _opt(rest, "--to")
        if len(rest) > 1 or to == "":
            print("nfua-diskmgmt: --write-image [IMAGE] [--to DISK]", file=sys.stderr)
            return 2
        scale.qt_scaling_off(APP)
        import writerwin
        return writerwin.main(os.path.abspath(rest[0]) if rest else "", to or "")
    if args[:1] == ["--format"]:
        if len(args) != 2:
            print("nfua-diskmgmt: --format VOLUME", file=sys.stderr)
            return 2
        scale.qt_scaling_off(APP)
        sys.argv[0] = APP
        import app
        return app.format_only(args[1])
    if args[:1] == ["--quit"]:
        instance.ask(SOCK, "QUIT", timeout=3)
        return 0
    target = None
    if args[:1] == ["--properties"]:
        if len(args) < 2:
            print("nfua-diskmgmt: --properties needs a disk or a volume", file=sys.stderr)
            return 2
        target = " ".join(args[1:])
    elif args:
        print("nfua-diskmgmt: unknown argument %s (see --help)" % args[0], file=sys.stderr)
        return 2
    reply = None if spec else instance.ask(SOCK, ("PROPERTIES\t" + target) if target else "SHOW", timeout=5)
    if reply:
        if reply.startswith("ERR"):
            print("nfua-diskmgmt: %s" % reply[4:], file=sys.stderr)
            return 1
        return 0
    if reply == "":
        print("nfua-diskmgmt: the open Disk Management does not answer", file=sys.stderr)
        return 1
    scale.qt_scaling_off(APP)
    sys.argv[0] = APP
    import app
    return app.main(target, embed=spec)


if __name__ == "__main__":
    sys.exit(main())
