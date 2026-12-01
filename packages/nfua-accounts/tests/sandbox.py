"""A throwaway world for User Accounts tests: a PRIVATE bus (its own dbus-daemon, socket in the
sandbox) with the stand-in AccountsService + logind (+ helper), a seeded user database, a
throwaway LightDM folder, HOME and XDG folders. Never the real system bus, /etc/passwd,
/etc/shadow, /etc/group, /etc/lightdm, the real keyring or ~/.local/bin/keyring-autounlock.

    sb = Sandbox(work, helper=False)        # starts everything, sets os.environ for this process
    sb.env                                  # the variables a child process needs
    sb.db() / sb.calls() / sb.set_polkit("deny")
    sb.stop()                               # kills its own processes by pid
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
ME_UID = os.getuid()
ME = "alice"


def seed(sb_dir):
    home = os.path.join(sb_dir, "home")
    os.makedirs(os.path.join(home, ME, "Desktop"), exist_ok=True)
    users = {
        ME: {"uid": ME_UID, "gid": ME_UID, "real_name": "alice", "home": os.path.join(home, ME), "shell": "/bin/bash",
             "type": 1, "icon": "", "locked": False, "mode": 0, "hint": "", "hash": "$y$seed",
             "min": 0, "max": 99999, "warn": 7, "inactive": -1, "expires": -1, "last_change": 20000,
             "login_time": 1794809322},
    }
    groups = {"root": {"gid": 0, "members": []}, "adm": {"gid": 4, "members": [ME]},
              "cdrom": {"gid": 24, "members": [ME]}, "sudo": {"gid": 27, "members": [ME]},
              "dip": {"gid": 30, "members": [ME]}, "plugdev": {"gid": 46, "members": [ME]},
              "users": {"gid": 100, "members": []}, "lpadmin": {"gid": 111, "members": [ME]},
              "messagebus": {"gid": 102, "members": []}, "sambashare": {"gid": 976, "members": [ME]},
              ME: {"gid": ME_UID, "members": []}}
    return {"users": users, "groups": groups, "sessions": [ME_UID]}


class Sandbox:
    def __init__(self, work, helper=False, db=None, lightdm_local=True):
        self.work = work
        self.sb = os.path.join(work, "sys")
        if os.path.isdir(self.sb):
            shutil.rmtree(self.sb)
        os.makedirs(self.sb)
        self.procs = []
        with open(os.path.join(self.sb, "db.json"), "w") as f:
            json.dump(db or seed(self.sb), f, indent=1)
        ld = os.path.join(self.sb, "lightdm")
        os.makedirs(os.path.join(ld, "lightdm.conf.d"))
        with open(os.path.join(ld, "lightdm.conf"), "w") as f:
            f.write("[Seat:*]\n#autologin-user=\n")
        if lightdm_local:
            with open(os.path.join(ld, "lightdm.conf.d", "50-local.conf"), "w") as f:
                f.write("[Seat:*]\nautologin-user=%s\nautologin-session=xfce\n" % ME)
        self.home = os.path.join(work, "apphome")
        for d in ("", ".config", ".cache", ".local/share"):
            os.makedirs(os.path.join(self.home, d), exist_ok=True)
        # a unix socket path must stay under 108 bytes: a short private folder, removed by stop()
        self.sockdir = tempfile.mkdtemp(prefix="nfua-acc-", dir=os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
        sock = os.path.join(self.sockdir, "bus")
        self.bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", "--nopidfile",
                                     "--address=unix:path=" + sock],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(self.bus)
        for _ in range(200):
            if os.path.exists(sock):
                break
            time.sleep(0.02)
        self.address = "unix:path=" + sock
        self.env = {"DBUS_SYSTEM_BUS_ADDRESS": self.address,
                    "NFUA_ACCOUNTS_LIGHTDM_DIR": ld,
                    "NFUA_ACCOUNTS_PASSWD_FILE": os.path.join(self.sb, "passwd"),
                    "NFUA_ACCOUNTS_GROUP_FILE": os.path.join(self.sb, "group"),
                    "HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
                    "XDG_CACHE_HOME": os.path.join(self.home, ".cache"),
                    "XDG_DATA_HOME": os.path.join(self.home, ".local/share")}
        os.environ.update(self.env)
        env = dict(os.environ)
        self.fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_system.py"), self.sb, self.address],
                                     stdout=subprocess.PIPE, text=True, env=env)
        self.procs.append(self.fake)
        line = self.fake.stdout.readline().strip()
        if line != "ready":
            self.stop()
            raise RuntimeError("stand-in did not start: %r" % line)
        self.helper = None
        if helper:
            self.start_helper()

    def start_helper(self, gate=True):
        """The REAL helper code on the private bus (tests/helper_main.py); callers below this process pass its
        CLAUDE* check (the walk stops at this test's pid, like the firewall's suite)."""
        args = [sys.executable, os.path.join(HERE, "helper_main.py"), self.sb, self.address, str(os.getpid())]
        if not gate:
            args.append("nogate")
        self.helper = subprocess.Popen(args, stdout=subprocess.PIPE, text=True, env=dict(os.environ))
        self.procs.append(self.helper)
        line = self.helper.stdout.readline().strip()
        if line != "ready":
            raise RuntimeError("helper did not start: %r" % line)

    def stop_helper(self):
        if self.helper is not None and self.helper.poll() is None:
            self.helper.terminate()
            self.helper.wait(5)
        self.helper = None

    def db(self):
        with open(os.path.join(self.sb, "db.json")) as f:
            return json.load(f)

    def put_db(self, db):
        with open(os.path.join(self.sb, "db.json"), "w") as f:
            json.dump(db, f, indent=1)

    def calls(self):
        try:
            with open(os.path.join(self.sb, "calls.log")) as f:
                return f.read().splitlines()
        except OSError:
            return []

    def clear_calls(self):
        open(os.path.join(self.sb, "calls.log"), "w").close()

    def set_polkit(self, answer, forget=True):
        """allow / deny / cancel; forget=True also drops polkit's kept (auth_admin_keep) grants."""
        with open(os.path.join(self.sb, "polkit"), "w") as f:
            f.write(answer)
        if forget:
            open(os.path.join(self.sb, "forget"), "w").close()
            open(os.path.join(self.sb, "forget-pk"), "w").close()

    def add_user(self, name, uid, real_name="", admin=False, signed_in=False, locked=False, mode=0):
        db = self.db()
        home = os.path.join(self.sb, "home", name)
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "notes.txt"), "w") as f:
            f.write("files of %s\n" % name)
        db["users"][name] = {"uid": uid, "gid": uid, "real_name": real_name or name, "home": home,
                             "shell": "/bin/bash", "type": 1 if admin else 0, "icon": "", "locked": locked,
                             "mode": mode, "hint": "", "hash": "$y$seed", "min": 0, "max": 99999, "warn": 7,
                             "inactive": -1, "expires": -1, "last_change": 20000}
        db["groups"][name] = {"gid": uid, "members": []}
        if admin:
            db["groups"]["sudo"]["members"].append(name)
        if signed_in:
            db["sessions"].append(uid)
        self.put_db(db)
        self._refresh()

    def _refresh(self):
        """Mirror files follow the database (the stand-in rewrites them on its next change; do it now)."""
        import fakedb
        fakedb.save(self.sb, self.db())

    def stop(self):
        for p in reversed(self.procs):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        self.procs = []
        if getattr(self, "sockdir", None) and os.path.basename(self.sockdir).startswith("nfua-acc-"):
            shutil.rmtree(self.sockdir, ignore_errors=True)
