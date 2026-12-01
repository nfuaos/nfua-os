"""The distro's own small packages (README 3 step 3, 4.3): each folder of debs/ is a package tree
(DEBIAN/control + maintainer scripts + the files in their installed places), built with dpkg-deb into
build/debs/ (owners root:root, fixed modes and times, md5sums, conffiles, Installed-Size and the
changelog added; `Depends: @DEPENDS@` filled from config/meta/<package>.list) and checked by lint()
before they go into the build's local repository (nfua_iso/localrepo.py). Today: nfua-keyring, nfua-release, nfua-os-desktop (metapackage), nfua-os-nvidia (metapackage, NVIDIA ISO),
nfua-live and nfua-calamares-settings (live only).

lint() is shared with the NFUA repo packages (nfua_iso/packages.py): owners, modes, paths, conffiles,
maintainer scripts, development leftovers, ELF files and architecture, Python syntax, wrappers,
desktop entries, autostart keys, D-Bus services and bus policies, polkit files, the copyright file."""
import gzip
import hashlib
import io
import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ET

from . import config, paths, pkgtoml, runner

SRC = os.path.join(paths.REPO, "debs")
SCRIPTS = ("preinst", "postinst", "prerm", "postrm")
REQUIRED = ("Package", "Version", "Architecture", "Maintainer", "Description", "Installed-Size")
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
VERSION_RX = re.compile(r"^[0-9][A-Za-z0-9.+~-]*$")
# paths a distro package of ours may write (never /usr/local, /home, /root, /tmp, /var, /opt)
ALLOWED = ("usr/bin/", "usr/sbin/", "usr/lib/", "usr/libexec/", "usr/share/", "etc/")
# packages that may not ship a file under /etc (nfua-release copies base-files' conffiles in postinst)
NO_ETC = {"nfua-release"}
# live-only packages may put an autostart entry in the plain /etc/xdg/autostart (purged at install)
LIVE_ONLY = {"nfua-live", "nfua-calamares-settings"}
DEP5 = "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"
DESKTOP_DIRS = ("usr/share/applications/", "etc/xdg/autostart/", "etc/xdg/xdg-nfua/autostart/", "usr/share/xsessions/",
                "usr/share/xgreeters/")
NFUA_PREFIXES = ("/usr/lib/nfua/", "/usr/libexec/nfua/", "/usr/share/nfua/", "/usr/libexec/nfua-live/")


def names():
    """The package folders of debs/ (each with DEBIAN/control)."""
    if not os.path.isdir(SRC):
        return []
    return sorted(n for n in os.listdir(SRC) if os.path.isfile(os.path.join(SRC, n, "DEBIAN", "control")))


def control(text):
    """{field: value} of a control file's text (continuation lines joined with newlines)."""
    out, last = {}, None
    for line in text.splitlines():
        if line[:1] in (" ", "\t") and last:
            out[last] += "\n" + line
        elif ":" in line:
            k, v = line.split(":", 1)
            last = k.strip()
            out[last] = v.strip()
    return out


def epoch():
    """SOURCE_DATE_EPOCH, else the time of this repo's last commit (reproducible packages)."""
    env = os.environ.get("SOURCE_DATE_EPOCH", "")
    if env.isdigit():
        return int(env)
    try:
        r = subprocess.run(["git", "-C", paths.REPO, "log", "-1", "--format=%ct"], capture_output=True,
                           text=True, timeout=30)
        if r.returncode == 0 and r.stdout.strip().isdigit():
            return int(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return 1700000000


def meta_depends(name, list_name=None):
    """The package list of a meta package (config/meta/NAME.list)."""
    target = list_name or name
    try:
        return config.package_list(target, folder="meta")
    except FileNotFoundError:
        raise runner.BuildError("debs/%s: @DEPENDS@/@RECOMMENDS@ needs config/meta/%s.list" % (name, target))


def changelog_gz(pkg, version, when, note):
    stamp = time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime(when))
    text = ("%s (%s) resolute; urgency=medium\n\n  * %s\n\n -- NFUA OS <hinoobfromua@gmail.com>  %s\n"
            % (pkg, version, note, stamp))
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, compresslevel=9, mtime=0) as g:
        g.write(text.encode())
    return buf.getvalue()


def _stage(src, dst, when):
    """Copy package tree SRC to DST with fixed modes (folders 0755, files 0755 when the source has an
    execute bit or is a maintainer script, else 0644), no links or special files, fixed times; add
    DEBIAN/md5sums, DEBIAN/conffiles (every file under /etc), Installed-Size, the changelog and the
    meta Depends."""
    sums, size, conf = [], 0, []
    for d, dirs, files in os.walk(src):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        rel = os.path.relpath(d, src)
        out = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(out, exist_ok=True)
        os.chmod(out, 0o755)
        for n in sorted(files):
            if n.endswith((".pyc", ".pyo")):
                continue
            p = os.path.join(d, n)
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                raise runner.BuildError("%s: only regular files in a package tree" % p)
            q = os.path.join(out, n)
            shutil.copyfile(p, q)
            r = os.path.relpath(q, dst)
            if r.startswith("DEBIAN/") and n not in SCRIPTS + ("control",):
                raise runner.BuildError("%s: DEBIAN/%s is written by the build, not kept in debs/" % (src, n))
            os.chmod(q, 0o755 if r in ["DEBIAN/" + s for s in SCRIPTS] or st.st_mode & 0o111 else 0o644)
            if not r.startswith("DEBIAN/"):
                with open(q, "rb") as f:
                    sums.append("%s  %s" % (hashlib.md5(f.read()).hexdigest(), r))
                size += (st.st_size + 1023) // 1024
                if r.startswith("etc/"):
                    conf.append("/" + r)
    cpath = os.path.join(dst, "DEBIAN", "control")
    with open(cpath, encoding="utf-8") as f:
        fields = control(f.read())
    name = fields.get("Package", "")
    doc = os.path.join(dst, "usr", "share", "doc", name)
    if name and NAME_RX.match(name) and not os.path.exists(os.path.join(doc, "changelog.gz")):
        os.makedirs(doc, exist_ok=True)
        os.chmod(os.path.join(dst, "usr"), 0o755)
        for d in (os.path.join(dst, "usr", "share"), os.path.join(dst, "usr", "share", "doc"), doc):
            os.chmod(d, 0o755)
        data = changelog_gz(name, fields.get("Version", "0"), when, "Built from the nfua-iso repository (debs/%s)." % name)
        with open(os.path.join(doc, "changelog.gz"), "wb") as f:
            f.write(data)
        os.chmod(os.path.join(doc, "changelog.gz"), 0o644)
        sums.append("%s  %s" % (hashlib.md5(data).hexdigest(), "usr/share/doc/%s/changelog.gz" % name))
        size += (len(data) + 1023) // 1024
    if conf:
        with open(os.path.join(dst, "DEBIAN", "conffiles"), "w") as f:
            f.write("".join(c + "\n" for c in sorted(conf)))
        os.chmod(os.path.join(dst, "DEBIAN", "conffiles"), 0o644)
    size += len(sums)                                       # dpkg counts each file at least once
    with open(os.path.join(dst, "DEBIAN", "md5sums"), "w") as f:
        f.write("".join(s + "\n" for s in sums))
    os.chmod(os.path.join(dst, "DEBIAN", "md5sums"), 0o644)
    with open(cpath, encoding="utf-8") as f:
        text = f.read()
    if "@DEPENDS@" in text:
        text = text.replace("@DEPENDS@", ", ".join(meta_depends(name)))
    if "@RECOMMENDS@" in text:
        text = text.replace("@RECOMMENDS@", ", ".join(meta_depends(name, name + "-recommends")))
    if "Installed-Size:" not in text:
        text = text.rstrip("\n").replace("\nDescription:", "\nInstalled-Size: %d\nDescription:" % size, 1) + "\n"
    with open(cpath, "w", encoding="utf-8") as f:
        f.write(text)
    for d, dirs, files in os.walk(dst):
        for n in dirs + files:
            os.utime(os.path.join(d, n), (when, when), follow_symlinks=False)
    os.utime(dst, (when, when))
    return control(text)


def build(name, out_dir, src_root=None):
    """Build debs/NAME into OUT_DIR; returns the .deb path."""
    src = os.path.join(src_root or SRC, name)
    paths.inside(out_dir)
    when = epoch()
    os.makedirs(paths.sub("tmp"), exist_ok=True)
    work = tempfile.mkdtemp(prefix="nfua-debs.", dir=paths.sub("tmp"))
    try:
        tree = os.path.join(work, name)
        fields = _stage(src, tree, when)
        if fields.get("Package") != name:
            raise runner.BuildError("debs/%s: Package is %r" % (name, fields.get("Package")))
        out = os.path.join(out_dir, "%s_%s_%s.deb" % (name, fields["Version"], fields["Architecture"]))
        env = dict(os.environ, SOURCE_DATE_EPOCH=str(when), LC_ALL="C")
        r = subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", tree, out],
                           capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise runner.BuildError("dpkg-deb failed for %s: %s" % (name, (r.stderr or r.stdout).strip()))
        return out
    finally:
        runner.remove_tree(work)


def lint(deb):
    """[problem] of a built package (empty = clean): control fields, owners, modes, paths, conffiles,
    maintainer scripts, and the content rules of content_problems()."""
    out = []
    r = subprocess.run(["dpkg-deb", "-f", deb], capture_output=True, text=True)
    if r.returncode != 0:
        return ["not a package: %s" % r.stderr.strip()]
    f = control(r.stdout)
    for k in REQUIRED:
        if not f.get(k):
            out.append("control: no %s" % k)
    if f.get("Package") and not NAME_RX.match(f["Package"]):
        out.append("control: bad Package %r" % f["Package"])
    if f.get("Version") and not VERSION_RX.match(f["Version"]):
        out.append("control: bad Version %r" % f["Version"])
    if f.get("Architecture") not in ("all", "amd64"):
        out.append("control: Architecture %r" % f.get("Architecture"))
    desc = f.get("Description", "").split("\n")
    if desc and (not desc[0] or len(desc[0]) > 80 or len(desc) < 2):
        out.append("control: Description needs a short line (<= 80) and a long text")
    name = f.get("Package", "")
    members = data_members(deb)
    for m, _data in members:
        rel = m.name[2:] if m.name.startswith("./") else m.name
        if rel in ("", "."):
            continue
        if (m.uid, m.gid) != (0, 0) or (m.uname or "root") != "root" or (m.gname or "root") != "root":
            out.append("%s: owner %s/%s" % (rel, m.uname or m.uid, m.gname or m.gid))
        if not (m.isdir() or m.isreg() or m.issym()):
            out.append("%s: not a file, folder or link" % rel)
        mode = m.mode & 0o7777
        if m.isreg() and mode not in (0o644, 0o755):
            out.append("%s: mode %04o" % (rel, mode))
        if m.isdir() and mode != 0o755:
            out.append("%s/: mode %04o" % (rel, mode))
        if (m.isreg() or m.issym()) and not rel.startswith(ALLOWED):
            out.append("%s: outside %s" % (rel, ", ".join(ALLOWED)))
        if m.isreg() and rel.startswith("etc/") and name in NO_ETC:
            out.append("%s: a file under /etc would be a conffile (copy it in postinst)" % rel)
    conffiles = None
    with tempfile.TemporaryDirectory(dir=paths.folder("tmp")) as ctl:
        r = subprocess.run(["dpkg-deb", "-e", deb, ctl], capture_output=True, text=True)
        if r.returncode != 0:
            out.append("control area: %s" % r.stderr.strip())
        else:
            for s in SCRIPTS:
                p = os.path.join(ctl, s)
                if not os.path.exists(p):
                    continue
                with open(p, encoding="utf-8") as fh:
                    text = fh.read()
                if not text.startswith("#!/bin/sh\n"):
                    out.append("%s: must start with #!/bin/sh" % s)
                if "\nset -e\n" not in text:
                    out.append("%s: no set -e" % s)
                c = subprocess.run(["sh", "-n", p], capture_output=True, text=True)
                if c.returncode != 0:
                    out.append("%s: %s" % (s, c.stderr.strip()))
            trg = os.path.join(ctl, "triggers")
            if os.path.exists(trg):
                trg_mode = stat.S_IMODE(os.stat(trg).st_mode)
                if trg_mode != 0o644:
                    out.append("triggers: must be mode 0644 (got %04o)" % trg_mode)
                with open(trg, encoding="utf-8") as fh:
                    ttext = fh.read()
                if ttext.startswith("#!"):
                    out.append("triggers: must not start with #!")
                for lineno, line in enumerate(ttext.splitlines(), 1):
                    body = line.split("#", 1)[0].strip()
                    if not body:
                        continue
                    parts = body.split()
                    if len(parts) != 2 or parts[0] not in pkgtoml.TRIGGER_DIRECTIVES:
                        out.append("triggers:%d: invalid directive %r" % (lineno, body))
            if not os.path.exists(os.path.join(ctl, "md5sums")):
                out.append("no md5sums")
            cf = os.path.join(ctl, "conffiles")
            conffiles = []
            if os.path.exists(cf):
                with open(cf, encoding="utf-8") as fh:
                    conffiles = [x.strip() for x in fh if x.strip()]
    if conffiles is not None:
        etc = sorted("/" + (m.name[2:] if m.name.startswith("./") else m.name) for m, _d in members
                     if m.isreg() and (m.name[2:] if m.name.startswith("./") else m.name).startswith("etc/"))
        if sorted(conffiles) != etc:
            out.append("conffiles must list exactly the files under /etc (%s, listed %s)" % (etc, sorted(conffiles)))
    out += content_problems(name, f.get("Architecture", ""), members)
    return out


def data_members(deb):
    """[(TarInfo, bytes or None)] of a package's data part (files are read)."""
    p = subprocess.run(["dpkg-deb", "--fsys-tarfile", deb], capture_output=True)
    if p.returncode != 0:
        raise runner.BuildError("%s: %s" % (deb, p.stderr.decode(errors="replace").strip()))
    out = []
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
        for m in t:
            out.append((m, t.extractfile(m).read() if m.isreg() else None))
    return out


def _desktop_keys(text):
    keys, group = {}, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            group = line
        elif group == "[Desktop Entry]" and "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            keys[k.strip()] = v.strip()
    return keys


def _section_keys(text, section):
    keys, group = {}, None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            group = line
        elif group == section and "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            keys[k.strip()] = v.strip()
    return keys


def exec_program(cmdline):
    """The program of an Exec / ExecStart line (an `env VAR=x` prefix skipped, quotes taken off)."""
    words = cmdline.replace('"', " ").replace("'", " ").split()
    while words and (words[0] in ("env", "/usr/bin/env") or "=" in words[0]):
        words = words[1:]
    return words[0] if words else ""


def _leaked_dev_markers():
    """Host home and workspace checkout prefixes that must never appear inside packaged payloads."""
    import pwd
    out = []
    try:
        home = pwd.getpwuid(os.getuid()).pw_dir.rstrip("/")
        if home and len(os.path.basename(home)) >= 3 and home not in ("/", "/root"):
            out.append(("personal home path", home + "/"))
    except KeyError:
        pass
    ws = os.path.dirname(os.path.realpath(paths.REPO)).rstrip("/")
    if ws and len(os.path.basename(ws)) >= 3 and ws not in ("/", "/usr", "/etc", "/opt"):
        out.append(("development workspace path", ws + "/"))
    return out


def content_problems(name, arch, members):
    """The content rules of an NFUA package (README 4.3 + 5.8, plan 2.3 step 6). MEMBERS =
    [(TarInfo, bytes or None)] of the data part."""
    out = []
    markers = _leaked_dev_markers()
    files = {}
    for m, data in members:
        rel = m.name[2:] if m.name.startswith("./") else m.name
        if rel in ("", "."):
            continue
        files[rel.rstrip("/")] = (m, data)
    have = set("/" + k for k in files)
    elf = []

    def exists(p):
        return p in have

    for rel, (m, data) in sorted(files.items()):
        parts = rel.split("/")
        if m.mode & 0o6000:
            out.append("%s: set-id bit" % rel)
        if rel.startswith(("usr/local/", "home/", "root/", "tmp/", "var/", "opt/", "srv/")) or rel in ("usr/local",):
            out.append("%s: a package of ours never ships here" % rel)
        if "tests" in parts[:-1] or ".git" in parts or rel.endswith("/.git"):
            out.append("%s: development leftover (tests / .git)" % rel)
        if "__pycache__" in parts or rel.endswith((".pyc", ".pyo")):
            out.append("%s: byte code in the package (postinst makes it: Q10)" % rel)
        if m.isreg() and rel.endswith(".md") and not rel.startswith("usr/share/doc/"):
            out.append("%s: a repo document outside /usr/share/doc" % rel)
        if m.issym():
            t = m.linkname
            if t.startswith(("/home/", "/root/", "/tmp/")) or "/.cache/" in t or t == "":
                out.append("%s: link to %s" % (rel, t))
        if rel.startswith("usr/bin/nfua-") and m.issym():
            out.append("%s: a command is a wrapper script, not a link (README 4.3)" % rel)
        if not m.isreg():
            continue
        if data[:4] == b"\x7fELF":
            elf.append(rel)
            if len(data) > 20 and int.from_bytes(data[18:20], "little") != 62:
                out.append("%s: ELF file that is not x86-64" % rel)
        if rel.endswith(".py"):
            try:
                compile(data, rel, "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as e:
                out.append("%s: Python syntax error: %s" % (rel, e))
        text = data.decode("utf-8", "replace") if b"\0" not in data[:8192] else None
        if text is not None:
            for what, prefix in markers:
                if prefix in text:
                    out.append("%s: leaked %s" % (rel, what))
        if rel.startswith("usr/bin/") and text is not None and text.startswith("#!"):
            for tok in re.findall(r"(/usr/(?:lib|libexec|share)/nfua[^\s\"';]*)", text):
                if tok.startswith(NFUA_PREFIXES) and ("/usr/lib/nfua/%s/" % name in tok or tok.startswith("/usr/libexec/")) \
                        and not exists(tok.rstrip("/")):
                    out.append("%s: runs %s, which the package does not have" % (rel, tok))
        # menu / login entries (a file manager's service menu, e.g. usr/share/kio/servicemenus, has its own form)
        if rel.endswith(".desktop") and text is not None and rel.startswith(DESKTOP_DIRS):
            k = _desktop_keys(text)
            if not k.get("Name") or not k.get("Type"):
                out.append("%s: a desktop entry needs Name and Type" % rel)
            prog = exec_program(k.get("Exec", ""))
            hidden = k.get("Hidden", "").strip().lower() == "true"
            if k.get("Type") == "Application" and not prog and not hidden:
                out.append("%s: no Exec" % rel)
            if prog.startswith(NFUA_PREFIXES) and not exists(prog):
                out.append("%s: Exec %s is not in the package" % (rel, prog))
            if rel.startswith("etc/xdg/autostart/") and name not in LIVE_ONLY:
                out.append("%s: an NFUA login entry belongs in /etc/xdg/xdg-nfua/autostart (plan 2.4)" % rel)
            if rel.startswith("etc/xdg/xdg-nfua/autostart/"):
                shows = [x for x in k.get("OnlyShowIn", "").split(";") if x]
                if "XFCE" not in shows:
                    out.append("%s: OnlyShowIn must name XFCE (xfce4-session starts only those)" % rel)
        if rel.startswith(("usr/share/dbus-1/services/", "usr/share/dbus-1/system-services/")) \
                and rel.endswith(".service") and text is not None:
            k = _section_keys(text, "[D-BUS Service]")
            prog = exec_program(k.get("Exec", ""))
            if not k.get("Name") or not prog:
                out.append("%s: a D-Bus service needs Name and Exec" % rel)
            elif prog.startswith(NFUA_PREFIXES) and not exists(prog):
                out.append("%s: Exec %s is not in the package" % (rel, prog))
            for tok in re.findall(r"(/usr/(?:lib|libexec)/nfua[^\s\"']*)", k.get("Exec", "")):
                if not exists(tok):
                    out.append("%s: Exec names %s, which the package does not have" % (rel, tok))
            if "system-services" in rel:
                if not k.get("User"):
                    out.append("%s: a system service needs User=" % rel)
                own = '<allow own="%s"/>' % k.get("Name", "")
                confs = [d.decode("utf-8", "replace") for r2, (m2, d) in files.items()
                         if r2.startswith("usr/share/dbus-1/system.d/") and m2.isreg()]
                if not any(own in re.sub(r"\s+", " ", c).replace(" />", "/>").replace("own= ", "own=") for c in confs):
                    out.append("%s: no bus policy in /usr/share/dbus-1/system.d lets it own %s" % (rel, k.get("Name")))
        if rel.startswith("etc/dbus-1/"):
            out.append("%s: bus policies go to /usr/share/dbus-1 (Q13)" % rel)
        if rel.startswith(("usr/share/polkit-1/actions/", "usr/share/dbus-1/system.d/")) and text is not None:
            try:
                ET.fromstring(data)
            except ET.ParseError as e:
                out.append("%s: not well-formed XML: %s" % (rel, e))
    if elf and arch != "amd64":
        out.append("ELF files in an Architecture: %s package (%s)" % (arch, ", ".join(elf[:5])))
    cr = files.get("usr/share/doc/%s/copyright" % name)
    if not cr or not cr[0].isreg() or not cr[1].startswith(DEP5.encode()):
        out.append("usr/share/doc/%s/copyright: missing or not a DEP-5 file" % name)
    return out


def build_all():
    """Every package of debs/ into build/debs/ (emptied first), linted; returns the .deb paths."""
    out_dir = paths.sub("debs")
    runner.remove_tree(out_dir)
    os.makedirs(out_dir)
    built = []
    for name in names():
        deb = build(name, out_dir)
        bad = lint(deb)
        if bad:
            raise runner.BuildError("%s: %s" % (os.path.basename(deb), "; ".join(bad)))
        runner.say("debs: %s" % os.path.basename(deb))
        built.append(deb)
    return built
