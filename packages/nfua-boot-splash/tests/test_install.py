#!/usr/bin/env python3
"""install.py --system into fake roots only ($NFUA_BOOT_SPLASH_ROOT: files below it, commands logged,
sudo never called), every refusal, and a dry run on this computer's real state (read only)."""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
LIB = os.environ.get("NFUA_COMMON") or os.path.join(os.path.dirname(REPO), "nfua-common")
sys.path.insert(0, REPO)
if LIB not in sys.path:
    sys.path.insert(1, LIB)
import install  # noqa: E402

BASELINE = "f625d34"          # main before the theme was split into its three folders (2026-11-27)

BGRT = "/usr/share/plymouth/themes/bgrt/bgrt.plymouth"


def tree(root):
    """{relative path: bytes | "-> link"} of everything below ROOT."""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = "-> " + os.readlink(p)
            elif os.path.isfile(p):
                with open(p, "rb") as f:
                    out[rel] = f.read()
    return out


class FakeRoot(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix="nfua-boot-splash-test-")
        self.root = os.path.join(self.base, "root")
        os.makedirs(self.root + "/usr/share/plymouth/themes/bgrt")
        with open(self.root + BGRT, "w") as f:
            f.write("[Plymouth Theme]\nModuleName=two-step\n")
        self.env = {"NFUA_BOOT_SPLASH_ROOT": self.root, "HOME": os.path.join(self.base, "home"),
                    "PATH": "/usr/bin:/bin"}
        self.lines = []

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def out(self, text):
        self.lines.append(text)

    def set_default(self, target):
        link = self.root + install.ALT_STATE
        os.makedirs(os.path.dirname(link), exist_ok=True)
        if os.path.lexists(link):
            os.unlink(link)
        os.symlink(target, link)

    def text(self, path):
        with open(self.root + path) as f:
            return f.read()

    def default(self):
        try:
            return os.readlink(self.root + install.ALT_STATE)
        except OSError:
            return None

    def commands(self):
        try:
            with open(self.root + install.COMMAND_LOG) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def old_theme(self):
        """This PC's state before: the earlier two-step theme with the 400 px picture drawn 1:1."""
        d = self.root + install.DST
        os.makedirs(d)
        files = {"nfua.plymouth": b"[Plymouth Theme]\nModuleName=two-step\n", "watermark.png": b"\x89PNG\r\n\x1a\nold400",
                 "animation-0001.png": b"\x89PNG\r\n\x1a\nanim"}
        for n, data in files.items():
            with open(os.path.join(d, n), "wb") as f:
                f.write(data)
        self.set_default(install.PLYMOUTH_FILE)
        return files

    def run_main(self, *args):
        self.lines = []
        return install.main(list(args), env=self.env, out=self.out)

    def installed(self):
        return {n: data for n, data in tree(self.root + install.DST).items()}

    def repo_theme(self):
        with install.theme_folder() as d:
            return {n: data for n, data in tree(d).items()}

    def test_fresh_install_then_undo(self):
        self.set_default(BGRT)
        before = tree(self.root)
        self.assertEqual(self.run_main("--system"), 0, "\n".join(self.lines))
        self.assertEqual(self.installed(), self.repo_theme())
        for n in os.listdir(self.root + install.DST):
            self.assertEqual(os.stat(os.path.join(self.root + install.DST, n)).st_mode & 0o777, 0o644, n)
        self.assertEqual(self.default(), install.PLYMOUTH_FILE)
        cmds = self.commands()
        self.assertIn("update-alternatives --install /usr/share/plymouth/themes/default.plymouth default.plymouth "
                      "/usr/share/plymouth/themes/nfua/nfua.plymouth 120", cmds)
        self.assertEqual(cmds[-1], "update-initramfs -u")
        self.assertFalse([c for c in cmds if c.startswith("tar -cpf")])          # nothing to save
        latest = self.text(install.BACKUP_DIR + "/latest").strip()
        state = json.loads(self.text(latest + "/state.json"))
        self.assertEqual(state["default_before"], BGRT)
        self.assertFalse(state["theme_before"])
        self.assertFalse(os.path.exists(self.root + install.STAGE))
        # a second run changes nothing
        n = len(cmds)
        self.assertEqual(self.run_main("--system"), 0)
        self.assertIn("Nothing to do", "\n".join(self.lines))
        self.assertEqual(len(self.commands()), n)
        # undo: the theme goes, the default is bgrt again, the boot image is rebuilt
        self.assertEqual(self.run_main("--system", "--undo"), 0, "\n".join(self.lines))
        self.assertFalse(os.path.exists(self.root + install.DST))
        self.assertEqual(self.default(), BGRT)
        self.assertIn("update-alternatives --remove default.plymouth /usr/share/plymouth/themes/nfua/nfua.plymouth",
                      self.commands())
        self.assertEqual(self.commands()[-1], "update-initramfs -u")
        after = tree(self.root)
        for rel in set(before) | set(after):
            if rel.startswith(("var/backups", "var/log")):
                continue
            self.assertEqual(after.get(rel), before.get(rel), rel)
        # undone once: a second undo has nothing to do
        self.assertEqual(self.run_main("--system", "--undo"), 0)
        self.assertIn("no backup of this installer", "\n".join(self.lines))

    def test_this_pc_update_keeps_the_old_theme_for_undo(self):
        old = self.old_theme()
        self.assertEqual(self.run_main("--system"), 0, "\n".join(self.lines))
        self.assertEqual(self.installed(), self.repo_theme())               # replaced as a whole: no stale files
        self.assertNotIn("watermark.png", self.installed())
        latest = self.text(install.BACKUP_DIR + "/latest").strip()
        with tarfile.open(self.root + latest + "/theme.tar") as t:
            saved = {m.name: t.extractfile(m).read() for m in t.getmembers() if m.isfile()}
        self.assertEqual(saved, {"nfua/" + n: d for n, d in old.items()})
        self.assertEqual(self.default(), install.PLYMOUTH_FILE)
        self.assertEqual(self.run_main("--system", "--undo"), 0, "\n".join(self.lines))
        self.assertEqual(self.installed(), old)
        self.assertEqual(self.default(), install.PLYMOUTH_FILE)
        self.assertFalse([c for c in self.commands() if c.startswith("update-alternatives --remove")])
        self.assertEqual(self.commands()[-1], "update-initramfs -u")

    def test_dry_run_changes_nothing(self):
        self.old_theme()
        before = tree(self.root)
        self.assertEqual(self.run_main("--system", "--dry-run"), 0)
        text = "\n".join(self.lines)
        self.assertIn("would run: update-initramfs -u", text)
        self.assertIn("would run: tar -cpf", text)
        self.assertEqual(tree(self.root), before)
        self.assertEqual(self.run_main("--system", "--undo", "--dry-run"), 0)
        self.assertEqual(tree(self.root), before)

    def test_status(self):
        self.lines = []
        install.main(["--system", "--status"], env=self.env, out=self.out)
        st = json.loads(self.lines[0])
        self.assertEqual(st["theme"], "not installed")
        self.run_main("--system")
        install.main(["--system", "--status"], env=self.env, out=self.out)
        st = json.loads(self.lines[-1])
        self.assertEqual((st["theme"], st["default_is_nfua"], st["check"]), ("installed", True, "ok"))
        with open(self.root + install.DST + "/nfua.script", "a") as f:
            f.write("# changed\n")
        install.main(["--system", "--status"], env=self.env, out=self.out)
        self.assertEqual(json.loads(self.lines[-1])["theme"], "older")

    def test_a_broken_theme_installs_nothing(self):
        bad = os.path.join(self.base, "bad")
        install.assemble(bad)
        os.remove(os.path.join(bad, "logo-200.png"))
        old = install.SRC
        install.SRC = bad
        try:
            self.assertEqual(self.run_main("--system"), 1)
        finally:
            install.SRC = old
        self.assertIn("logo-200.png", "\n".join(self.lines))
        self.assertFalse(os.path.exists(self.root + install.DST))
        self.assertEqual(self.commands(), [])

    # ---- the backup is noted as the newest one before the old theme goes ----
    def new_root(self):
        shutil.rmtree(self.base, ignore_errors=True)
        self.setUp()

    def crash_at(self, argv_start):
        """install.py --system that dies (as a power cut would) just before the first step whose argv
        starts with ARGV_START: nothing after it runs, nothing is cleaned up."""
        class Crash(BaseException):
            pass
        real = install.Root.sudo

        def sudo(root, argv, data=None):
            if list(argv[:len(argv_start)]) == list(argv_start):
                raise Crash()
            return real(root, argv, data)
        install.Root.sudo = sudo
        try:
            with self.assertRaises(Crash):
                self.run_main("--system")
        finally:
            install.Root.sudo = real

    def test_a_crash_after_the_backup_still_leaves_undo_its_backup(self):
        later = (["rm", "-rf", "--", install.STAGE], ["install", "-d", "-o"], ["install", "-o"],
                 ["rm", "-rf", "--", install.DST], ["mv", "-T", install.STAGE],
                 ["update-alternatives", "--install"], ["update-alternatives", "--set"], ["update-initramfs"])
        for point in later:
            self.new_root()
            old = self.old_theme()
            self.crash_at(point)
            latest = self.text(install.BACKUP_DIR + "/latest").strip()
            self.assertTrue(os.path.isfile(self.root + latest + "/state.json"), point)
            self.assertEqual(self.run_main("--system", "--undo"), 0, (point, "\n".join(self.lines)))
            self.assertEqual(self.installed(), old, point)                 # the earlier theme, byte for byte
            self.assertEqual(self.default(), install.PLYMOUTH_FILE, point)
            self.assertFalse(os.path.exists(self.root + install.STAGE), point)
        # the order itself: latest is written right after state.json, before anything is deleted
        self.new_root()
        self.old_theme()
        self.assertEqual(self.run_main("--system"), 0)
        cmds = self.commands()
        i_state = [i for i, c in enumerate(cmds) if c.startswith("tee ") and c.endswith("/state.json")][0]
        self.assertEqual(cmds[i_state + 1], "tee %s/latest" % install.BACKUP_DIR)
        self.assertLess(i_state + 1, cmds.index("rm -rf -- %s" % install.DST))

    def test_a_crash_in_a_second_run_undoes_to_that_run_s_backup(self):
        # a first run (backup 1: the two-step theme), the installed theme changed, a second run that dies
        # between its backup (2) and the delete: undo puts back what the second run found, not backup 1
        self.old_theme()
        self.assertEqual(self.run_main("--system"), 0)
        first = self.text(install.BACKUP_DIR + "/latest").strip()
        with open(self.root + install.DST + "/nfua.script", "a") as f:
            f.write("# a later local change\n")
        found = self.installed()
        self.crash_at(["rm", "-rf", "--", install.DST])
        second = self.text(install.BACKUP_DIR + "/latest").strip()
        self.assertNotEqual(second, first)                       # its own folder, even in the same second
        self.assertTrue(os.path.isfile(self.root + first + "/theme.tar"))
        self.assertEqual(self.run_main("--system", "--undo"), 0, "\n".join(self.lines))
        self.assertEqual(self.installed(), found)

    def test_a_tampered_latest_is_refused(self):
        bd = install.BACKUP_DIR
        # a folder outside BACKUP_DIR that looks like a backup (a theme the undo must never extract)
        evil = self.root + "/var/backups/evil"
        os.makedirs(evil + "/nfua")
        with open(evil + "/nfua/nfua.plymouth", "w") as f:
            f.write("evil\n")
        with tarfile.open(evil + "/theme.tar", "w") as t:
            t.add(evil + "/nfua", arcname="nfua")
        with open(evil + "/state.json", "w") as f:
            json.dump({"time": "x", "default_before": "/evil", "theme_before": True}, f)
        os.makedirs(self.root + bd)
        os.symlink("../evil", self.root + bd + "/20990101-000000")             # a link inside, to outside
        os.makedirs(self.root + bd + "/20990101-000001")                        # sound, but no state.json
        bad = [b"/var/backups/nfua-boot-splash/../evil\n", b"/var/backups/evil\n", b"../evil\n",
               b"20990101-000000\n", b"/var/backups/nfua-boot-splash/20990101-000000\n",
               b"/var/backups/nfua-boot-splash//../evil\n", b"/var/backups/nfua-boot-splash/./../evil\n",
               b"/var/backups/nfua-boot-splash/\n", b"/var/backups/nfua-boot-splash\n",
               b"/var/backups/nfua-boot-splash/latest\n", b"/var/backups/nfua-boot-splash/missing\n",
               b"/var/backups/nfua-boot-splash/20990101-000001/\n",
               b"/var/backups/nfua-boot-splash/a\n/var/backups/evil\n", b"\xff\xfe\n", b"\n"]
        self.set_default(BGRT)
        for data in bad:
            with open(self.root + bd + "/latest", "wb") as f:
                f.write(data)
            before = tree(self.root)
            rc = self.run_main("--system", "--undo")
            self.assertIn(rc, (0, 1), data)
            text = "\n".join(self.lines)
            self.assertIn("nothing changed", text, data)
            self.assertEqual(self.commands(), [], data)
            self.assertEqual(tree(self.root), before, data)
            self.assertFalse(os.path.exists(self.root + install.DST), data)
            self.lines = []
            install.main(["--system", "--status"], env=self.env, out=self.out)
            self.assertIsNone(json.loads(self.lines[-1])["latest_backup"], data)
        # a sound one directly below BACKUP_DIR still works
        with open(self.root + bd + "/latest", "wb") as f:
            f.write(b"/var/backups/nfua-boot-splash/20990101-000001\n")
        with open(self.root + bd + "/20990101-000001/state.json", "w") as f:
            json.dump({"time": "x", "default_before": BGRT, "theme_before": False}, f)
        self.assertEqual(self.run_main("--system", "--undo"), 0, "\n".join(self.lines))
        self.assertIn("update-initramfs -u", self.commands())
        self.assertTrue(os.path.isfile(self.root + bd + "/20990101-000001/undone"))

    def test_this_pc_s_real_latest_is_sound(self):
        # read only: the backup the user's run of 2026-11-26 noted passes the new check
        real = install.Root("", True, lambda *_a: None, {})
        if not os.path.exists(install.BACKUP_DIR + "/latest"):
            self.skipTest("no backup on this computer")
        with open(install.BACKUP_DIR + "/latest") as f:
            self.assertEqual(install.latest_backup(real), f.read().strip())

    def test_usage(self):
        for args in ([], ["--system", "--bogus"], ["--system", "--status", "--undo"], ["--check", "--system"],
                     ["--system", "--system"]):
            err = io.StringIO()
            old, sys.stderr = sys.stderr, err
            try:
                self.assertEqual(install.main(args, env=self.env, out=self.out), 2, args)
            finally:
                sys.stderr = old


class Refusals(unittest.TestCase):
    def test_who_may_change_the_real_system(self):
        import pwd
        from nfua_common import automation
        own = pwd.getpwuid(os.getuid()).pw_dir
        clean = {"HOME": own, "PATH": "/usr/bin:/bin", "NFUA_COMMON": LIB}
        prefixes = automation.prefixes()
        self.assertTrue(prefixes)
        self.assertIn("not with sudo", install.refusal("", False, clean, euid=0))
        for prefix in prefixes:
            var = prefix + "TEST"
            self.assertIn("automation session", install.refusal("", False, dict(clean, **{var: "1"}), euid=1000))
        first_var = prefixes[0] + "TEST"
        self.assertIn("test harness", install.refusal("", False, dict(clean, NFUA_HARNESS="noscreen"), euid=1000))
        self.assertIn("test harness", install.refusal("", False, dict(clean, HOME="/tmp/x"), euid=1000))
        self.assertIsNone(install.refusal("", True, dict(clean, **{first_var: "1"}), euid=0))       # dry run
        self.assertIsNone(install.refusal("/tmp/fake", False, dict(clean, **{first_var: "1"})))      # fake root
        self.assertIn("not /", install.refusal("/", False, clean))
        self.assertIn("not /", install.refusal("relative", False, clean))

    def test_ancestor_walk_and_importerror_fail_closed(self):
        import builtins, pwd
        from nfua_common import automation
        own = pwd.getpwuid(os.getuid()).pw_dir
        clean = {"HOME": own, "PATH": "/usr/bin:/bin", "NFUA_COMMON": LIB}
        prefixes = automation.prefixes()
        with tempfile.TemporaryDirectory(prefix="nfua-bs-proc-") as pr:
            def mkp(pid, ppid, env=b"PATH=/bin\0"):
                d = os.path.join(pr, str(pid)); os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, "environ"), "wb") as f:
                    f.write(env)
                with open(os.path.join(d, "stat"), "wb") as f:
                    f.write(b"%d (sh) S %d 0 0" % (pid, ppid))
            mkp(10, 1)
            self.assertIsNone(install.agent_ancestor_problem(pr, 10, env=clean))
            for idx, prefix in enumerate(prefixes, 11):
                var = prefix + "TEST"
                mkp(idx, 10, ("%s=1\0" % var).encode())
                self.assertIn(var, install.agent_ancestor_problem(pr, idx, env=clean))
            self.assertIn("invalid", install.agent_ancestor_problem(pr, 0, env=clean))
            self.assertIn("invalid", install.agent_ancestor_problem(pr, -5, env=clean))
            mkp(20, 21); mkp(21, 20)
            self.assertIn("loops", install.agent_ancestor_problem(pr, 20, env=clean))
            mkp(22, 0)
            self.assertIn("invalid parent pid 0", install.agent_ancestor_problem(pr, 22, env=clean))
        sample_var = prefixes[1] + "TEST" if len(prefixes) > 1 else prefixes[0] + "TEST"
        orig_walk = install.agent_ancestor_problem
        try:
            install.agent_ancestor_problem = lambda *a, **k: "parent 10 (node) has " + sample_var
            self.assertIn("automation session", install.refusal("", False, clean, euid=1000))
            with self.assertRaises(install.Refused):
                install.Root("", dry=False, out=lambda *_: None, env=clean).sudo(["true"])
        finally:
            install.agent_ancestor_problem = orig_walk
        orig_imp = builtins.__import__
        def no_nfua_common(name, *a, **k):
            if name == "nfua_common" or name.startswith("nfua_common."):
                raise ImportError("blocked")
            return orig_imp(name, *a, **k)
        builtins.__import__ = no_nfua_common
        try:
            self.assertIn("refusing (fail closed)", install.automation_problem({sample_var: "1"}))
            self.assertIn("refusing (fail closed)", install.refusal("", False, clean, euid=1000))
        finally:
            builtins.__import__ = orig_imp

    def test_nfua_common_env_wins_over_sibling(self):
        with tempfile.TemporaryDirectory(prefix="nfua-bs-lib-") as d:
            sib = os.path.join(d, "nfua-common", "nfua_common")
            ov = os.path.join(d, "override", "nfua_common")
            app_dir = os.path.join(d, "nfua-boot-splash")
            os.makedirs(sib)
            os.makedirs(ov)
            os.makedirs(app_dir)
            for p, tag in ((sib, "sibling"), (ov, "override")):
                with open(os.path.join(p, "__init__.py"), "w") as f:
                    f.write("TAG = %r\n" % tag)
                with open(os.path.join(p, "automation.py"), "w") as f:
                    f.write("TAG = %r\n" % tag)
                with open(os.path.join(p, "installer.py"), "w") as f:
                    f.write("TAG = %r\nclass Stage:\n    def __init__(self, *a, **k): raise RuntimeError(TAG)\n" % tag)
            ov_root = os.path.join(d, "override")
            code_auto = (
                "import sys; sys.path.insert(0, %r)\n"
                "import install\n"
                "install.HERE = %r\n"
                "mod = install._import_automation({'NFUA_COMMON': %r})\n"
                "print(mod.TAG)\n" % (REPO, app_dir, ov_root)
            )
            r1 = subprocess.run([sys.executable, "-I", "-B", "-c", code_auto], capture_output=True, text=True)
            self.assertEqual((r1.returncode, r1.stdout.strip()), (0, "override"), r1.stdout + r1.stderr)
            code_stage = (
                "import os, sys; sys.path.insert(0, %r)\n"
                "import install\n"
                "install.HERE = %r\n"
                "try:\n"
                "    install.stage_package('/tmp/unused')\n"
                "except RuntimeError as e:\n"
                "    print(e)\n" % (REPO, app_dir)
            )
            r2 = subprocess.run([sys.executable, "-I", "-B", "-c", code_stage],
                                env={"PATH": "/usr/bin:/bin", "NFUA_COMMON": ov_root},
                                capture_output=True, text=True)
            self.assertEqual((r2.returncode, r2.stdout.strip()), (0, "override"), r2.stdout + r2.stderr)

    def test_this_session_cannot_install_for_real(self):
        # the suite runs with a test HOME / harness variables: a real run refuses before any step
        env = dict(os.environ)
        env.pop("NFUA_BOOT_SPLASH_ROOT", None)
        lines = []
        rc = install.main(["--system"], env=env, out=lines.append)
        self.assertEqual(rc, 2, "\n".join(lines))
        lines = []
        rc = install.main(["--system", "--undo"], env=env, out=lines.append)
        self.assertIn(rc, (0, 2))                          # no backup here (0) or refused (2): never a change


class Package(unittest.TestCase):
    """The package stage (install.py --system --destdir DIR, contract K1) and the user installer next to a
    packaged theme (the fake-root helpers of FakeRoot, not its tests)."""
    setUp, tearDown, out, set_default, commands, old_theme, run_main, repo_theme = (
        FakeRoot.setUp, FakeRoot.tearDown, FakeRoot.out, FakeRoot.set_default, FakeRoot.commands, FakeRoot.old_theme,
        FakeRoot.run_main, FakeRoot.repo_theme)

    def test_stage(self):
        from nfua_common.testing import stage
        from nfua_common.testing.check import Checks
        t = Checks("nfua-boot-splash stage", out=io.StringIO())
        with install.theme_folder() as d:
            want = {n: data for n, data in tree(d).items()}
        must = [install.DST + "/" + n for n in sorted(want)]
        run = stage.run(os.path.join(REPO, "install.py"))
        try:
            stage.check(t, run, arch="all", must=must, allow_warnings=False)
            self.assertEqual(t.failures, [], t.out.getvalue())
            self.assertEqual(sorted(run.staged), must)                  # the theme and nothing else
            got = tree(run.dest + install.DST)
            self.assertEqual(got, want)                                 # byte for byte the checked theme
            self.assertEqual(len(got), 67)
            for n in got:
                self.assertEqual(os.stat(os.path.join(run.dest + install.DST, n)).st_mode & 0o777, 0o644, n)
            self.assertFalse(os.path.lexists(os.path.join(run.dest, ".nfua-build")))
        finally:
            run.cleanup()

    def test_stage_usage(self):
        for args in (["--system", "--destdir"], ["--system", "--destdir", "a", "b"], ["--system", "--destdir", "x", "--undo"]):
            with self.subTest(args=args):
                self.assertEqual(install.main(args, env=self.env, out=self.out), 2)

    def test_stage_refuses_root(self):
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(REPO, "install.py"), "--system", "--destdir", "/"],
                           capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "NFUA_COMMON": LIB,
                                                                 "HOME": os.path.join(self.base, "home")})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("refusing", r.stdout + r.stderr)

    def test_a_packaged_theme_is_left_to_dpkg(self):
        os.makedirs(os.path.dirname(self.root + install.PACKAGE_LIST))
        with open(self.root + install.PACKAGE_LIST, "w") as f:
            f.write(install.DST + "\n")
        self.set_default(BGRT)
        before = tree(self.root)
        for args in (["--system"], ["--system", "--dry-run"], ["--system", "--undo"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_main(*args), 2, "\n".join(self.lines))
                self.assertIn("the package nfua-boot-splash owns", "\n".join(self.lines))
        self.assertEqual(tree(self.root), before)
        self.assertEqual(self.commands(), [])
        install.main(["--system", "--status"], env=self.env, out=self.out)
        self.assertTrue(json.loads(self.lines[-1])["packaged"])

    def test_the_user_install_matches_baseline_behaviour(self):
        """install.py --system of this tree and of BASELINE (the commit before the split) in two fake roots with
        this PC's starting state (the old two-step theme, set as the default): the same install/undo flow,
        backup, default and commands (times, private folder names, and the replaced spinner PNGs normalized)."""
        try:
            r = subprocess.run(["git", "-C", REPO, "archive", "--format=tar", BASELINE], capture_output=True)
        except OSError:
            r = None
        if r is None or r.returncode != 0:
            self.skipTest("NOT TESTED: no git history of %s here" % BASELINE)
        old = os.path.join(self.base, "baseline")
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tf:
            tf.extractall(old, filter="data")
        spinner_rels = {"usr/share/plymouth/themes/nfua/" + n
                        for n in os.listdir(os.path.join(REPO, "theme", "spinner")) if n.endswith(".png")}
        results = []
        repo_installed = None
        for repo in (old, REPO):
            root = os.path.join(self.base, "root-" + os.path.basename(repo))
            self.root = root
            os.makedirs(root + "/usr/share/plymouth/themes/bgrt")
            with open(root + BGRT, "w") as f:
                f.write("[Plymouth Theme]\nModuleName=two-step\n")
            self.old_theme()
            env = {"NFUA_BOOT_SPLASH_ROOT": root, "HOME": os.path.join(self.base, "home"), "PATH": "/usr/bin:/bin",
                   "NFUA_COMMON": LIB}
            outs = []
            for args in (["--system"], ["--system", "--undo"]):
                p = subprocess.run([sys.executable, "-I", "-B", os.path.join(repo, "install.py")] + args, env=env,
                                   capture_output=True, text=True)
                outs.append((p.returncode, norm((p.stdout + p.stderr).replace(root, "<root>"))))
                if args == ["--system"] and repo == REPO:
                    repo_installed = tree(root + install.DST)
                snap = snapshot(root)
                for k in list(snap):
                    if k in spinner_rels:
                        snap[k] = b"<spinner>"
                outs.append(snap)
            results.append((outs, [norm(c.replace(root, "<root>")) for c in self.commands()]))
        self.assertEqual(results[1], results[0])
        self.assertEqual(results[1][0][0][0], 0)
        self.assertEqual(repo_installed, self.repo_theme())
        self.assertEqual(len(repo_installed), 67)


def norm(text):
    """Times of backups and private temporary folders taken out of an output, command or file name."""
    text = re.sub(r"\d{8}-\d{6}(-\d+)?", "<time>", text)
    return re.sub(re.escape(tempfile.gettempdir()) + r"/nfua-boot-splash-[^/ ]+", "<tmp>", text)


def snapshot(root):
    """tree(root) with the backup times taken out and each tar by its members' names and contents."""
    out = {}
    for rel, data in tree(root).items():
        if rel.endswith(".tar") and isinstance(data, bytes):
            with tarfile.open(fileobj=io.BytesIO(data)) as tf:
                data = sorted((m.name, tf.extractfile(m).read() if m.isfile() else None) for m in tf.getmembers())
        elif isinstance(data, bytes) and not data.startswith(b"\x89PNG"):
            try:
                data = norm(data.decode())          # state.json, latest, undone, the command log
            except UnicodeDecodeError:
                pass
        out[norm(rel)] = data
    return out


class RealDryRun(unittest.TestCase):
    """This computer, read only: the plan for the real theme folder; nothing may change."""

    def snapshot(self):
        out = {}
        for p in (install.DST, install.ALT_STATE, install.BACKUP_DIR):
            if os.path.islink(p):
                out[p] = "-> " + os.readlink(p)
            elif os.path.isdir(p):
                out[p] = sorted((n, os.path.getsize(os.path.join(p, n)) if os.path.isfile(os.path.join(p, n)) else -1,
                                 int(os.path.getmtime(os.path.join(p, n)))) for n in os.listdir(p))
            else:
                out[p] = os.path.exists(p)
        return out

    def test_real_dry_run(self):
        env = dict(os.environ)
        env.pop("NFUA_BOOT_SPLASH_ROOT", None)
        before = self.snapshot()
        lines = []
        self.assertEqual(install.main(["--system", "--dry-run"], env=env, out=lines.append), 0, "\n".join(lines))
        text = "\n".join(lines)
        if "Nothing to do" not in text:
            self.assertIn("would run: update-initramfs -u", text)
            self.assertIn("(sudo)", text)
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import runner
    sys.exit(runner.run())
