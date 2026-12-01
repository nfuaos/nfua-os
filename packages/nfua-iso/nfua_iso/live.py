"""From the image tar: the squashfs (sqfstar keeps the tar's owners, so nothing is unpacked
on disk) and the boot files the ISO needs (kernel, initrd, signed EFI loaders, GRUB's BIOS
modules), all taken from the image itself so they match its packages."""
import os
import re
import shutil
import tarfile

from . import image, paths, runner

NICE = ["nice", "-n", "19", "ionice", "-c3"]
WANT = {
    "shim": ("usr/lib/shim/shimx64.efi.signed.latest", "usr/lib/shim/shimx64.efi.signed"),
    "mm": ("usr/lib/shim/mmx64.efi.signed", "usr/lib/shim/mmx64.efi"),
    "grub_efi": ("usr/lib/grub/x86_64-efi-signed/gcdx64.efi.signed",),
    "font": ("usr/share/grub/unicode.pf2",),
}
KERNEL = re.compile(r"^boot/vmlinuz-(\d[^/]*)$")
INITRD = re.compile(r"^boot/initrd\.img-(\d[^/]*)$")
PC_DIR = "usr/lib/grub/i386-pc/"


def boot_dir(v):
    return paths.sub(v["variant"], "boot")


def _vkey(ver):
    return [int(x) if x.isdigit() else x for x in re.split(r"[.-]", ver)]


def extract_boot(v, tar):
    """Copy the boot files out of TAR into build/<variant>/boot. Returns {role: path}."""
    out = boot_dir(v)
    runner.remove_tree(out)
    os.makedirs(os.path.join(out, "i386-pc"))
    found, kernels, initrds = {}, {}, {}
    wanted = {path: (role, i) for role, opts in WANT.items() for i, path in enumerate(opts)}
    total = 0
    with tarfile.open(tar) as t:
        for m in t:
            name = m.name[2:] if m.name.startswith("./") else m.name
            if m.isreg():
                total += m.size
            if not m.isreg():
                continue
            km, im = KERNEL.match(name), INITRD.match(name)
            dest = None
            if km:
                dest = os.path.join(out, "vmlinuz-" + km.group(1))
                kernels[km.group(1)] = dest
            elif im:
                dest = os.path.join(out, "initrd.img-" + im.group(1))
                initrds[im.group(1)] = dest
            elif name.startswith(PC_DIR) and "/" not in name[len(PC_DIR):]:
                dest = os.path.join(out, "i386-pc", os.path.basename(name))
            elif name in wanted:
                role, rank = wanted[name]
                dest = os.path.join(out, "%s.%d" % (role, rank))
                if role not in found or rank < found[role][0]:
                    found[role] = (rank, dest)
            if dest:
                with t.extractfile(m) as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    missing = [r for r in WANT if r not in found]
    if missing or not kernels:
        raise runner.BuildError("boot files missing in the image: %s" % ", ".join(missing or ["kernel"]))
    ver = max(kernels, key=_vkey)
    if ver not in initrds:
        raise runner.BuildError("no initrd for kernel %s" % ver)
    res = {role: dest for role, (_r, dest) in found.items()}
    res.update(kernel=kernels[ver], initrd=initrds[ver], kernel_version=ver,
               pc_dir=os.path.join(out, "i386-pc"))
    with open(paths.sub(v["variant"], "filesystem.size"), "w") as f:
        f.write("%d\n" % total)
    return res


def squashfs(v, tar, quick=False):
    from . import gate
    out = paths.sub(v["variant"], "filesystem.squashfs")
    if os.path.exists(out):
        os.unlink(out)
    comp = v["quick_compression"] if quick else v["compression"]
    opts = {"xz": ["-comp", "xz", "-Xbcj", "x86"],
            "zstd": ["-comp", "zstd", "-Xcompression-level", "15"]}[comp]
    log = runner.log_path("squashfs-" + v["variant"])
    runner.say("squashfs: %s (%s)" % (out, comp))
    with open(tar, "rb") as src:
        runner.run(NICE + runner.tool("sqfstar", "-b", "1M", "-no-progress",
                                       "-root-uid", "0", "-root-gid", "0", "-root-mode", "0755",
                                       *opts, out + ".part"),
                   log, stdin=src)
    os.replace(out + ".part", out)
    probs = gate.check_squashfs(out)
    if probs:
        raise runner.BuildError("squashfs root check failed (%s): %s" % (out, "; ".join(probs)))
    return out


def make(v, quick=False):
    tar = image.tar_path(v)
    if not os.path.isfile(tar):
        raise runner.BuildError("no image tar yet (run: nfua-iso image)")
    boot = extract_boot(v, tar)
    squashfs(v, tar, quick=quick)
    return boot
