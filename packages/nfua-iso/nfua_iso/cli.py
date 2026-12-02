"""Command line: nfua-iso tools | builder | packages | debs | image | iso | gate | verify | qemu | build | sources | release | clean."""
import argparse
import os
import sys

from . import config, paths, runner


def _variant(args):
    return config.variant(args.variant)


def cmd_tools(args):
    from . import tools
    tools.ensure(_variant(args), force=args.force)


def cmd_builder(args):
    from . import builder
    builder.ensure(_variant(args), force=args.force)


def cmd_packages(args):
    from . import image
    have = image.packages_step(_variant(args), licence_report=args.licence_report)
    for name in sorted(have):
        print("%s %s" % (name, have[name]))


def cmd_image(args):
    from . import image, tools
    v = _variant(args)
    tools.ensure(v)
    image.build(v)


def cmd_debs(args):
    from . import debs
    for deb in debs.build_all():
        print(deb)


def _finalize_release(out_dir, fallback=None, collect_sources=True, sign=True, gnupg_home=None):
    from . import debs, gate, gplsources, image, iso, localrepo, release
    release.prune_stale_isos(out_dir)
    present = release.variants_present(out_dir, fallback=fallback)
    iso_names = [config.iso_name(var) for var in present]
    ver = present[0]["version"] if present else "beta1.3"
    for var in present:
        if gate.nvidia_variant(var) and os.path.isfile(image.tar_path(var)):
            release.write_nvidia_license(image.tar_path(var), out_dir)
    gdir = gnupg_home or release.default_gnupg_home()
    if sign or os.path.isdir(gdir):
        release.export_public_key(out_dir, gnupg_home=gdir)
    if collect_sources:
        built_v = [var for var in present if os.path.isfile(image.tar_path(var))]
        if built_v:
            gplsources.collect(variants=built_v, out_dir=os.path.join(out_dir, "sources"))
    rdir = localrepo.repo_dir()
    if os.path.isdir(rdir) and any(n.endswith(".deb") for n in os.listdir(rdir)):
        if sign or os.path.isdir(gdir):
            release.build_apt_repo(rdir, os.path.join(out_dir, "apt"), gnupg_home=gdir, sign=sign, exclude=debs.LIVE_ONLY)
        else:
            release.build_apt_repo(rdir, os.path.join(out_dir, "apt"), sign=False, exclude=debs.LIVE_ONLY)
    release.write_docs(out_dir, variants=present, version=ver)
    iso._sha256sums(out_dir)
    signed = []
    if sign:
        signed = release.sign_release(out_dir, gnupg_home=gnupg_home, names=iso_names)
    return signed


def cmd_iso(args):
    from . import iso, live, tools
    v = _variant(args)
    tools.ensure(v)
    live.make(v, quick=args.quick)
    out = iso.assemble(v)
    if args.sign:
        _finalize_release(paths.folder("out"), fallback=[v], gnupg_home=args.gnupg_home)
    runner.say("iso: %s" % out)


def cmd_gate(args):
    from . import gate
    if args.selftest:
        ok, lines = gate.selftest()
        print("\n".join(lines))
        print("gate self-check:", "PASSED" if ok else "FAILED")
        return 0 if ok else 1
    v = _variant(args)
    rep = gate.check_image(v)
    print(rep.text())
    if args.iso:
        rep2 = gate.check_iso(v)
        print(rep2.text())
        return 0 if rep.ok and rep2.ok else 1
    return 0 if rep.ok else 1


def cmd_verify(args):
    from . import image, verify
    v = _variant(args)
    src = args.source
    if src == "auto":
        if os.path.isfile(image.tar_path(v)):
            src = "rootfs"
        elif os.path.isdir(paths.sub("stage")):
            src = "stage"
        else:
            src = "repos"
    if src == "rootfs":
        ok, results = verify.verify_rootfs(image.tar_path(v))
    elif src == "stage":
        ok, results = verify.verify_staged()
    else:
        ok, results = verify.verify_repos()
    print(verify.format_report("verify M-152 (%s)" % src, results))
    return 0 if ok else 1


def cmd_qemu(args):
    from . import qemu
    v = _variant(args)
    keys = list(qemu.grub_serial_edit(extra=args.kernel_args)) if args.serial_edit else []
    for item in args.key:                      # "SECONDS:qcode[+qcode]" or "SECONDS:'text'"
        at, _, spec = item.partition(":")
        if spec.startswith("'") and spec.endswith("'"):
            for i, combo in enumerate(qemu.text_keys(spec[1:-1])):
                keys.append((float(at) + 0.15 * i, combo))
        else:
            keys.append((float(at), spec.split("+")))
    clicks = []
    for item in args.click:                    # "SECONDS:X,Y"
        at, _, pos = item.partition(":")
        xs, _, ys = pos.partition(",")
        clicks.append((float(at), (int(xs), int(ys))))
    shots = sorted({int(x) for x in args.shots.split(",")}) if args.shots else None
    res = qemu.boot(v, firmware=args.firmware, seconds=args.seconds, gpu=args.gpu,
                    size=args.size, direct=args.direct, name=args.name, keys=sorted(keys),
                    clicks=sorted(clicks), shots=shots, memory=args.memory, disk_gb=args.disk_gb,
                    from_disk=args.from_disk, reuse_disk=args.reuse_disk, iso=args.iso, net=args.net)
    print(res)
    return 0 if res.get("ok") else 1


def cmd_build(args):
    from . import gate, image, iso, live, release, tools, verify
    if args.licence_report and not args.quick:
        raise runner.BuildError("--licence-report is for quick test images only (build --quick --licence-report)")
    v = _variant(args)
    tools.ensure(v)
    image.build(v, licence_report=args.licence_report)
    rep = gate.check_image(v)
    print(rep.text())
    if not rep.ok:
        raise runner.BuildError("image gate failed: no ISO made")
    verify.check_variant(v)
    live.make(v, quick=args.quick)
    out = iso.assemble(v)
    rep = gate.check_iso(v)
    print(rep.text())
    if not rep.ok:
        os.replace(out, out + ".refused")
        raise runner.BuildError("ISO gate failed: the ISO was renamed *.refused")
    if args.sign:
        _finalize_release(paths.folder("out"), fallback=[v], gnupg_home=args.gnupg_home)
    runner.say("done: %s" % out)


def cmd_sources(args):
    from . import gplsources, image
    if args.variant == "all":
        all_v = [config.variant(n) for n in ("standard", "nvidia")
                 if os.path.isfile(os.path.join(paths.CONFIG, "variants", n + ".toml"))]
        variants = [v for v in all_v if os.path.isfile(image.tar_path(v))]
    else:
        variants = [config.variant(args.variant)]
    res = gplsources.collect(
        variants=variants,
        out_dir=args.out,
        download=not args.no_download,
        workers=args.workers,
        strict=args.strict,
    )
    runner.say("sources: nfua=%d ubuntu=%d mozilla=%d proprietary=%d unresolved=%d -> %s" % (
        res["nfua"], res["ubuntu"], res["mozilla"], res["proprietary"], res["unresolved"], res["out_dir"]
    ))


def cmd_release(args):
    out_dir = paths.folder("out")
    for sig in _finalize_release(
        out_dir, collect_sources=not args.no_sources, sign=not args.no_sign, gnupg_home=args.gnupg_home
    ):
        print(sig)
    runner.say("release metadata ready in %s" % out_dir)


def cmd_clean(args):
    for leftover in os.listdir(paths.folder("tmp")):
        runner.remove_tree(os.path.join(paths.sub("tmp"), leftover))
    runner.say("tmp cleaned")


def main(argv):
    ap = argparse.ArgumentParser(prog="nfua-iso", description="Build the NFUA OS ISO (README).")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sp.add_parser(name, help=help_)
        p.add_argument("--variant", default="standard")
        p.set_defaults(fn=fn)
        return p

    p = add("tools", cmd_tools, "build / refresh the tool tree")
    p.add_argument("--force", action="store_true")
    p = add("builder", cmd_builder, "build / refresh the builder tree (compilers for the NFUA packages)")
    p.add_argument("--force", action="store_true")
    p = add("packages", cmd_packages, "sources + gate A + every NFUA package + lintian -> build/repo")
    p.add_argument("--licence-report", action="store_true", help="licence problems reported, not fatal (tests)")
    add("debs", cmd_debs, "build + lint the distro packages of debs/ into build/debs")
    add("image", cmd_image, "build the image tar")
    p = add("iso", cmd_iso, "squashfs + ISO from the image tar")
    p.add_argument("--quick", action="store_true", help="zstd instead of xz (test builds, not releases)")
    p.add_argument("--sign", action="store_true", help="write release docs and sign output artifacts")
    p.add_argument("--gnupg-home", default=None, help="signing GNUPGHOME override")
    p = add("gate", cmd_gate, "leak gate on the image (and --iso)")
    p.add_argument("--iso", action="store_true")
    p.add_argument("--selftest", action="store_true", help="prove the gate stops planted leaks")
    p = add("verify", cmd_verify, "M-152 real-entrypoint offscreen GUI launch smoke check")
    p.add_argument("--source", choices=("auto", "rootfs", "stage", "repos"), default="auto")
    p = add("qemu", cmd_qemu, "boot the ISO in QEMU without a display, take screenshots")
    p.add_argument("--firmware", choices=("bios", "uefi", "secureboot"), default="uefi")
    p.add_argument("--gpu", choices=("std", "virtio", "qxl"), default="std")
    p.add_argument("--size", default="1920x1080")
    p.add_argument("--seconds", type=int, default=150)
    p.add_argument("--direct", action="store_true", help="kernel + initrd directly, serial console")
    p.add_argument("--name", default=None)
    p.add_argument("--serial-edit", action="store_true",
                   help="edit the GRUB entry over QMP to add a serial console (kernel log in serial.log)")
    p.add_argument("--kernel-args", default="", help="more kernel arguments for --serial-edit (start with a space)")
    p.add_argument("--key", action="append", default=[], help="SECONDS:qcode[+qcode] or SECONDS:'text', into the VM")
    p.add_argument("--click", action="append", default=[], help="SECONDS:X,Y left-click into the VM")
    p.add_argument("--shots", default="", help="comma list of seconds for screenshots")
    p.add_argument("--memory", type=int, default=4096)
    p.add_argument("--disk-gb", type=int, default=0, help="add a fresh throwaway disk of this size")
    p.add_argument("--from-disk", action="store_true", help="boot the disk of the run NAME (no ISO)")
    p.add_argument("--reuse-disk", action="store_true", help="boot the ISO with the disk of the run NAME")
    p.add_argument("--iso", default=None, help="ISO file to boot (default: build/out/<variant>.iso)")
    p.add_argument("--net", choices=("none", "user"), default="none", help="VM networking mode")
    p = add("build", cmd_build, "tools + image + gate + ISO + gate")
    p.add_argument("--quick", action="store_true", help="zstd instead of xz (test builds, not releases)")
    p.add_argument("--licence-report", action="store_true",
                   help="with --quick only: gate A's licence problems are reported, not fatal (personal stays hard)")
    p.add_argument("--sign", action="store_true", help="write release docs and sign output artifacts")
    p.add_argument("--gnupg-home", default=None, help="signing GNUPGHOME override")
    p = add("sources", cmd_sources, "collect NFUA + Ubuntu (incl. Built-Using) GPL corresponding sources")
    p.set_defaults(variant="all")
    p.add_argument("--out", default=None, help="output sources directory (default: build/out/sources)")
    p.add_argument("--workers", type=int, default=8, help="parallel download workers")
    p.add_argument("--no-download", action="store_true", help="skip Ubuntu Sources.xz fetch (NFUA + manifest only)")
    p.add_argument("--strict", action="store_true", help="fail if any non-external source is missing from Sources.xz")
    p = add("release", cmd_release, "write release docs and sign built ISOs + SHA256SUMS")
    p.add_argument("--no-sign", action="store_true", help="write README.txt and GPL-SOURCE-OFFER.txt only")
    p.add_argument("--no-sources", action="store_true", help="skip collecting corresponding GPL sources")
    p.add_argument("--gnupg-home", default=None, help="signing GNUPGHOME override")
    add("clean", cmd_clean, "remove leftovers of stopped builds in build/tmp")

    args = ap.parse_args(argv)
    try:
        rc = args.fn(args)
    except (runner.BuildError, config.ConfigError, paths.PathError) as e:
        print("nfua-iso: %s" % e, file=sys.stderr)
        return 2
    return rc or 0
