"""How a check reads the system: run a read-only command, read a system file, find another app.

Everything a check touches goes through one `Probe`, so a test points it somewhere else:

* commands are looked up on `$PATH` only (a stand-in tool folder, or a PATH without a tool,
  pretends the machine); another app's command through `nfua_common.apps` (its `--list
  --json`), which also looks in `~/.local/bin` of the (throwaway) home;
* system files (/sys, /proc, /run, /var, /etc) go through `$NFUA_SYSROOT` (`nfua_common.hw`);
* nothing is ever written; a command that hangs is stopped after its time limit.
"""
import json
import os
import shutil
import subprocess
import time

from nfua_common import fmt, hw

DEFAULT_TIMEOUT = 15.0


class Result:
    """What a command gave: rc (None = could not start / timed out), out, err, why."""

    def __init__(self, rc, out="", err="", why=""):
        self.rc, self.out, self.err, self.why = rc, out, err, why

    @property
    def ok(self):
        return self.rc == 0

    def json(self):
        """The first JSON value in the output (some tools print text after it), else None."""
        t = (self.out or "").lstrip()
        if not t:
            return None
        try:
            v, _ = json.JSONDecoder().raw_decode(t)
            return v
        except ValueError:
            return None

    def __repr__(self):
        return "Result(rc=%r, why=%r)" % (self.rc, self.why)


class Probe:
    def __init__(self, env=None, timeout=DEFAULT_TIMEOUT):
        self.env = dict(os.environ if env is None else env)
        self.timeout = timeout
        try:                                    # tests: a lower ceiling for every time limit
            self.cap = float(self.env.get("NFUA_SECURITY_TIMEOUT") or 0) or None
        except ValueError:
            self.cap = None
        self.now = time.time()

    # ---------------------------------------------------------------- commands
    def which(self, name):
        return shutil.which(name, path=self.env.get("PATH", os.defpath))

    def app_argv(self, new_name, *args):
        """[command, args...] of another shell app (its new name, nfua-<app>), or None when it is
        not installed. Found through nfua_common.apps (old command names during the rename)."""
        from nfua_common import apps
        try:
            cmd = apps.command(new_name, environ=self.env)
        except TypeError:                       # an older library without environ=
            cmd = apps.command(new_name)
        except Exception:
            cmd = None
        return [cmd] + list(args) if cmd else None

    def run(self, argv, timeout=None, stdin=None):
        """Run a read-only command. Never raises."""
        if not argv:
            return Result(None, why="not installed")
        exe = argv[0] if os.sep in argv[0] else self.which(argv[0])
        timeout = timeout or self.timeout
        if self.cap:
            timeout = min(timeout, self.cap)
        if not exe:
            return Result(None, why="%s is not installed" % argv[0])
        env = dict(self.env)                    # unchanged: a reader started from an automation session keeps its gate
        env["LC_ALL"] = "C.UTF-8"               # tools' own words (systemctl, fwupdmgr) in one language
        try:
            p = subprocess.run([exe] + list(argv[1:]), capture_output=True, text=True, env=env,
                               timeout=timeout, stdin=subprocess.DEVNULL if stdin is None else None,
                               input=stdin, errors="replace")
        except subprocess.TimeoutExpired:
            return Result(None, why="%s did not answer in %s s" % (os.path.basename(exe), fmt.num(timeout)))
        except OSError as e:
            return Result(None, why="%s could not start: %s" % (os.path.basename(exe), e.strerror or e))
        return Result(p.returncode, p.stdout, p.stderr)

    def app_json(self, new_name, *args, timeout=None):
        """(data, why) of another app's read-only JSON command; data None with a reason."""
        argv = self.app_argv(new_name, *args)
        if not argv:
            return None, "not installed"
        r = self.run(argv, timeout=timeout)
        if r.rc is None:
            return None, r.why
        d = r.json()
        if d is None:
            first = (r.err or r.out or "").strip().splitlines()
            return None, (first[0][:200] if first else "no answer (exit %s)" % r.rc)
        return d, ""

    # ---------------------------------------------------------------- files
    def path(self, p):
        return hw.path(p)

    def read(self, p, default=None):
        return hw.read(p, default)

    def read_bytes(self, p):
        try:
            with open(hw.path(p), "rb") as f:
                return f.read()
        except OSError:
            return None

    def exists(self, p):
        return os.path.exists(hw.path(p))

    def entries(self, p):
        return hw.entries(p)

    def mtime(self, p):
        try:
            return os.stat(hw.path(p)).st_mtime
        except OSError:
            return None

    def systemd_active(self, unit, user=False):
        """'active' / 'inactive' / 'failed' / ... or '' when systemctl is missing (read-only call)."""
        r = self.run(["systemctl"] + (["--user"] if user else []) + ["is-active", unit], timeout=5)
        return (r.out or "").strip().splitlines()[0] if (r.out or "").strip() else ""

    def systemd_enabled(self, unit, user=False):
        r = self.run(["systemctl"] + (["--user"] if user else []) + ["is-enabled", unit], timeout=5)
        return (r.out or "").strip().splitlines()[0] if (r.out or "").strip() else ""
