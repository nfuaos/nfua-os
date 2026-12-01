"""The system image: mmdebstrap with the variant's package lists and the customize hooks
(config/hooks/*.sh, in name order) -> build/<variant>/rootfs.tar + its package manifest.

Before it (README 3 steps 1-3): the NFUA sources are exported, gate A checks them, every repo is
staged and packaged, the distro's own packages of debs/ are built, every package is linted (own rules
+ lintian from the tool tree) and the build's local repository build/repo is written; mmdebstrap
reads it as one more (copy://, trusted) source."""
import glob
import os
import tarfile

from . import config, debs, gatea, localrepo, mmdeb, packages, paths, runner, sources


def hooks():
    return sorted(glob.glob(os.path.join(paths.CONFIG, "hooks", "*.sh")))


def tar_path(v):
    return paths.sub(v["variant"], "rootfs.tar")


def hook_env(v):
    return {
        "NFUA_ISO_CONFIG": paths.CONFIG,
        "NFUA_ISO_BUILD": paths.build_dir(),
        "NFUA_ISO_VARIANT": v["variant"],
        "NFUA_ISO_VERSION": v["version"],
        "NFUA_ISO_SUITE": v["suite"],
    }


def gate_a(rs, licence_report=False):
    """Gate A on the exported sources (gatea.check_all: the shell's shipped / release check). Always
    fatal: personal details, the brand budget, the two icon budgets (licence classes of M3, hard 0 at
    M5: an icon source outside every source root; an icon slot the user has not assigned a source to). Fatal unless LICENCE_REPORT (quick test images only: printed):
    every other licence problem. Returns the report rows."""
    rows = gatea.check_all(rs)
    budget = gatea.budgets()
    icons = gatea.budgets(table="icon_source")
    unassigned = gatea.budgets(table="icon_unassigned")
    for n, x in rows.items():
        soft, hard = gatea.split_licence(x["licence"])
        free, hard = gatea.split_unassigned(hard)
        x.update(budget=budget.get(n, 0), icon_source=len(soft), icon_budget=icons.get(n, 0),
                 icon_unassigned=len(free), unassigned_budget=unassigned.get(n, 0), licence=hard)
    print("gate A%s:\n%s" % (" (licence: report only, quick test image)" if licence_report else "",
                              "\n".join(gatea.report(rows))), flush=True)
    fatal = []
    for n, x in sorted(rows.items()):
        fatal += ["%s: personal: %s" % (n, p) for p in x["personal"]]
        if not licence_report:
            fatal += ["%s: licence: %s" % (n, p) for p in x["licence"]]
    fatal += gatea.over_budget(rows, budget)
    fatal += gatea.over_budget(rows, icons, "icon_source", "icon slots with a source outside every source root",
                               "icon_source")
    fatal += gatea.over_budget(rows, unassigned, "icon_unassigned",
                               "icon slots with no source assigned by the user yet", "icon_unassigned")
    if fatal:
        raise runner.BuildError("gate A failed:\n  " + "\n  ".join(fatal[:60]))
    if licence_report and any(x["licence"] for x in rows.values()):
        runner.say("gate A: LICENCE PROBLEMS NOT ENFORCED (--licence-report): this image is a test image only")
    return rows


def packages_step(v, licence_report=False):
    """Sources, gate A, staging + packaging, debs/, lint + lintian, the local repo. Returns the
    {package: version} of build/repo."""
    from . import lintian, tools
    rs = sources.export_all()
    gate_a(rs, licence_report)
    out_dir = paths.sub("pkgs")
    runner.remove_tree(out_dir)
    os.makedirs(out_dir)
    built = [deb for _r, _c, deb in packages.build_all(v, rs, out_dir)]
    built += debs.build_all()
    bad = []
    for deb in built:
        bad += ["%s: %s" % (os.path.basename(deb), p) for p in debs.lint(deb)]
    if bad:
        raise runner.BuildError("package lint:\n  " + "\n  ".join(bad))
    packages.check_file_overlaps(built)
    have = localrepo.write(built)
    tools.ensure(v)
    log = runner.log_path("lintian")
    if os.path.exists(log):
        os.unlink(log)
    lintian.check(runner.tree_dir(), localrepo.repo_dir(), log)
    for name in config.package_list("nfua") + config.package_list("live-only") + (
            config.package_list("nvidia") if "nvidia" in v["lists"] else []):
        if packages.own(name) and name not in have:
            raise runner.BuildError("%s is listed but the build made no such package" % name)
    return have


# Divert update-initramfs during initial apt-get install (nvidia-kernel-common-595.postinst calls
# `update-initramfs -u` before initramfs-tools is configured; 02-restore-initramfs.sh removes the
# diversion and 50-live.sh builds the initramfs for every installed kernel).
INITRAMFS_DIVERT_HOOK = (
    'chroot "$1" dpkg-divert --local --rename --add /usr/sbin/update-initramfs'
    ' && mkdir -p "$1/usr/sbin"'
    ' && printf \'#!/bin/sh\\nexit 0\\n\' > "$1/usr/sbin/update-initramfs"'
    ' && chmod 0755 "$1/usr/sbin/update-initramfs"'
)


def build(v, licence_report=False):
    pkgs = config.packages(v)
    packages_step(v, licence_report)
    paths.folder(v["variant"])
    out = tar_path(v)
    log = runner.log_path("image-" + v["variant"])
    if os.path.exists(log):
        os.unlink(log)
    runner.say("image %s: %d packages listed (log %s)" % (v["variant"], len(pkgs), log))
    pool = paths.sub(v["variant"], "nfua-pool")
    runner.remove_tree(pool)
    late = ["copy-out /var/cache/nfua-pool %s" % paths.sub(v["variant"]),
            'rm -rf "$1"/var/cache/nfua-pool']
    mmdeb.run(v, pkgs, out, "image", log, hooks=hooks(), essential_hooks=[INITRAMFS_DIVERT_HOOK],
              env_extra=hook_env(v), late_hooks=late, extra_sources=[localrepo.source_line()])
    man = write_manifest(v, out)
    runner.say("image %s: %s, %d packages installed" % (v["variant"], _size(out), len(man)))
    return out


def installed(tar):
    """{package: version} from /var/lib/dpkg/status inside the image tar."""
    with tarfile.open(tar) as t:
        f = t.extractfile("./var/lib/dpkg/status")
        text = f.read().decode("utf-8", "replace")
    out = {}
    for block in text.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            if line[:1] in (" ", "\t") or ":" not in line:
                continue
            k, val = line.split(":", 1)
            fields[k] = val.strip()
        if fields.get("Status", "").endswith(" installed") and "Package" in fields:
            out[fields["Package"]] = fields.get("Version", "")
    return out


def write_manifest(v, tar):
    man = installed(tar)
    with open(paths.sub(v["variant"], "filesystem.manifest"), "w", encoding="utf-8") as f:
        for name in sorted(man):
            f.write("%s\t%s\n" % (name, man[name]))
    return man


def _size(path):
    return "%.2f GB" % (os.path.getsize(path) / 1e9)
