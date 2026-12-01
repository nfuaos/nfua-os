"""The ISO tree and the hybrid ISO (BIOS + UEFI El Torito, MBR + GPT, ESP appended), laid out
the way casper and the archive's signed GRUB expect:

    casper/{vmlinuz,initrd,filesystem.squashfs,filesystem.manifest,filesystem.size}
    .disk/info                       (the signed GRUB finds the medium by this file)
    boot/grub/grub.cfg, fonts/, i386-pc/ (BIOS modules + eltorito.img)
    EFI/boot/{bootx64.efi = shim, grubx64.efi = signed CD GRUB, mmx64.efi}
    md5sum.txt                       (casper's "check for errors")
"""
import hashlib
import os
import shutil
import time

from . import config, gate, image, live, paths, release, runner

BIOS_MODULES = ["biosdisk", "iso9660", "part_msdos", "part_gpt", "normal", "configfile", "search",
                "search_fs_file", "search_fs_uuid", "search_label", "linux", "ls", "cat", "echo",
                "test", "true", "font", "gfxterm", "all_video", "boot", "chain"]
ESP_GUID = "28732ac11ff8d211ba4b00a0c93ec93b"          # EFI system partition, as xorriso writes it
ISO_MBR_TYPE = "a2a0d0ebe5b9334487c068b6b72699c7"      # basic data (the ISO 9660 partition)


def _copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)


def _date(v):
    sde = os.environ.get("SOURCE_DATE_EPOCH")
    return time.gmtime(int(sde)) if sde else time.gmtime()


def grub_cfg(v):
    with open(os.path.join(paths.CONFIG, "grub", "grub.cfg"), encoding="utf-8") as f:
        text = f.read()
    extra = "\n".join(v.get("grub_entries", []))
    return (text.replace("@EXTRA@", extra)
            .replace("@TITLE@", v["title"]).replace("@VERSION@", v["version"]))


def esp_image(v, boot, out):
    """A FAT image with EFI/boot/{bootx64,grubx64,mmx64}.efi (made with the tool tree)."""
    files = [(boot["shim"], "bootx64.efi"), (boot["grub_efi"], "grubx64.efi"), (boot["mm"], "mmx64.efi")]
    need = sum(os.path.getsize(s) for s, _n in files)
    kib = max(4096, (need // 1024) + 2048)
    if os.path.exists(out):
        os.unlink(out)
    log = runner.log_path("iso-" + v["variant"])
    runner.run(runner.tool("mkfs.vfat", "-C", "-n", "ESP", out, str(kib)), log)
    runner.run(runner.tool("mmd", "-i", out, "::/EFI", "::/EFI/boot"), log)
    for src, name in files:
        runner.run(runner.tool("mcopy", "-i", out, src, "::/EFI/boot/" + name), log)
    return out


def md5sums(root):
    lines = []
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(d, n)
            rel = "./" + os.path.relpath(p, root)
            if rel in ("./md5sum.txt", "./boot.catalog"):
                continue
            h = hashlib.md5()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            lines.append("%s  %s\n" % (h.hexdigest(), rel))
    with open(os.path.join(root, "md5sum.txt"), "w") as f:
        f.writelines(lines)


def tree(v, boot):
    vd = paths.sub(v["variant"])
    root = paths.sub(v["variant"], "iso")
    runner.remove_tree(root)
    os.makedirs(os.path.join(root, "casper"))
    os.link(os.path.join(vd, "filesystem.squashfs"), os.path.join(root, "casper", "filesystem.squashfs"))
    _copy(boot["kernel"], os.path.join(root, "casper", "vmlinuz"))
    _copy(boot["initrd"], os.path.join(root, "casper", "initrd"))
    for n in ("filesystem.manifest", "filesystem.size"):
        _copy(os.path.join(vd, n), os.path.join(root, "casper", n))
    stamp = time.strftime("%Y%m%d", _date(v))
    os.makedirs(os.path.join(root, ".disk"))
    with open(os.path.join(root, ".disk", "info"), "w") as f:
        f.write('%s %s "%s" - amd64 (%s)\n' % (v["title"], v["version"], v["suite"].capitalize(), stamp))
    g = os.path.join(root, "boot", "grub")
    os.makedirs(os.path.join(g, "i386-pc"))
    with open(os.path.join(g, "grub.cfg"), "w", encoding="utf-8") as f:
        f.write(grub_cfg(v))
    _copy(boot["font"], os.path.join(g, "fonts", "unicode.pf2"))
    for n in os.listdir(boot["pc_dir"]):
        if n.endswith((".mod", ".lst")):
            _copy(os.path.join(boot["pc_dir"], n), os.path.join(g, "i386-pc", n))
    log = runner.log_path("iso-" + v["variant"])
    runner.run(runner.tool("grub-mkimage", "-O", "i386-pc-eltorito", "-d", boot["pc_dir"], "-p", "/boot/grub",
                           "-o", os.path.join(g, "i386-pc", "eltorito.img"), *BIOS_MODULES), log)
    pool = os.path.join(vd, "nfua-pool")
    if os.path.isdir(pool):
        for n in sorted(os.listdir(pool)):
            if n.endswith(".deb"):
                _copy(os.path.join(pool, n), os.path.join(root, "pool", n))
    efi = os.path.join(root, "EFI", "boot")
    _copy(boot["shim"], os.path.join(efi, "bootx64.efi"))
    _copy(boot["grub_efi"], os.path.join(efi, "grubx64.efi"))
    _copy(boot["mm"], os.path.join(efi, "mmx64.efi"))
    release.write_docs(root, variants=[v], version=v["version"])
    if gate.nvidia_variant(v):
        release.write_nvidia_license(image.tar_path(v), root)
    md5sums(root)
    return root


def assemble(v):
    vd = paths.sub(v["variant"])
    boot = _boot_from_dir(v)
    root = tree(v, boot)
    esp = esp_image(v, boot, os.path.join(vd, "esp.img"))
    out_dir = paths.folder("out")
    out = os.path.join(out_dir, config.iso_name(v))
    part = out + ".part"
    for p in (part, out):
        if os.path.exists(p):
            os.unlink(p)
    volid = ("%s %s amd64" % (v["title"], v["version"]))[:32]
    log = runner.log_path("iso-" + v["variant"])
    cmd = runner.tool(
        "xorriso", "-as", "mkisofs", "-r", "-V", volid,
        "--modification-date=" + time.strftime("%Y%m%d%H%M%S00", _date(v)),
        "-o", part,
        "--grub2-mbr", os.path.join(boot["pc_dir"], "boot_hybrid.img"),
        "--protective-msdos-label", "-partition_cyl_align", "off", "-partition_offset", "16",
        "--mbr-force-bootable",
        "-append_partition", "2", ESP_GUID, esp, "-appended_part_as_gpt",
        "-iso_mbr_part_type", ISO_MBR_TYPE,
        "-c", "/boot.catalog",
        "-b", "/boot/grub/i386-pc/eltorito.img", "-no-emul-boot", "-boot-load-size", "4",
        "-boot-info-table", "--grub2-boot-info",
        "-eltorito-alt-boot", "-e", "--interval:appended_partition_2:all::", "-no-emul-boot",
        root)
    runner.say("iso: xorriso -> %s" % out)
    runner.run(live.NICE + cmd, log)
    os.replace(part, out)
    man = os.path.join(vd, "filesystem.manifest")
    if os.path.isfile(man):
        _copy(man, out + ".manifest")
    if gate.nvidia_variant(v):
        release.write_nvidia_license(image.tar_path(v), out_dir)
    present = release.variants_present(out_dir, fallback=[v])
    _sha256sums(out_dir, names=[config.iso_name(var) for var in present])
    return out


def _boot_from_dir(v):
    """The boot files live.extract_boot left in build/<variant>/boot."""
    d = live.boot_dir(v)
    if not os.path.isdir(d):
        raise runner.BuildError("no boot files yet (run: nfua-iso iso)")
    res = {"pc_dir": os.path.join(d, "i386-pc")}
    for role in live.WANT:
        cands = sorted(n for n in os.listdir(d) if n.startswith(role + "."))
        if not cands:
            raise runner.BuildError("boot file %s missing" % role)
        res[role] = os.path.join(d, cands[0])
    kernels = sorted((n for n in os.listdir(d) if n.startswith("vmlinuz-")), key=lambda n: live._vkey(n[8:]))
    if not kernels:
        raise runner.BuildError("no kernel in %s" % d)
    ver = kernels[-1][8:]
    res.update(kernel=os.path.join(d, "vmlinuz-" + ver), initrd=os.path.join(d, "initrd.img-" + ver))
    return res


def _sha256sums(out_dir, names=None):
    lines = []
    if names is not None:
        targets = sorted(names)
    else:
        targets = sorted(
            n for n in os.listdir(out_dir)
            if os.path.isfile(os.path.join(out_dir, n))
            and not n.endswith((".iso.asc", ".part"))
            and n not in ("SHA256SUMS", "SHA256SUMS.asc")
        )
    for n in targets:
        p = os.path.join(out_dir, n)
        if not os.path.isfile(p):
            continue
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        lines.append("%s  %s\n" % (h.hexdigest(), n))
    with open(os.path.join(out_dir, "SHA256SUMS"), "w") as f:
        f.writelines(lines)
