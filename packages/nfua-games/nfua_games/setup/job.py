"""Running a plan's steps (setup.plan.make): make the folder, prepare the prefix, run the setup
(quietly or in its own window), find the game's program, write the game. Every line the
programs print goes to install.log; progress goes to `emit` (the command line prints it as JSON
lines for the install window). Cancel (SIGTERM / SIGINT, or cancel()) stops the running program
with its whole process group and removes what this job created; a failed setup does the same.

Only the job's own folder is ever removed (a fresh folder holding the job's record, under the
Games folder or the run-once cache), checked before every removal.
"""
import os
import shutil
import signal
import subprocess
import threading
import time

from nfua_common import automation, paths

from .. import SHORT, launch, local
from . import pick, sandbox, write

OK_CODES = {0, 3010}                 # 3010 = "done, restart needed" (MSI): nothing to restart here


Failed = write.Failed               # one failure type: a launcher refused by write.py stops the job the same way


class Cancelled(Exception):
    pass


def _removable(folder, environ=None):
    """True when folder is one this program may remove: under the Games folder or the run-once
    cache, not the root itself, holding our record."""
    if not folder:
        return False
    f = os.path.realpath(folder)
    roots = [os.path.realpath(local.games_dir(environ)), os.path.realpath(paths.cache_dir(SHORT, "run-once",
                                                                                         environ=environ))]
    inside = any(f != r and (f + os.sep).startswith(r + os.sep) for r in roots)
    return inside and os.path.isfile(write.record_path(f))


def remove_own(folder, environ=None):
    if not _removable(folder, environ):
        return False
    shutil.rmtree(os.path.realpath(folder), ignore_errors=True)
    return not os.path.exists(folder)


class Job:
    def __init__(self, plan, emit=None, environ=None):
        self.plan = plan
        self.emit = emit or (lambda d: None)
        self.env = dict(os.environ if environ is None else environ)
        self.proc = None
        self._cancel = threading.Event()
        self.log = None
        self.created = []
        self.record = None
        self.before = set()

    # ------------------------------------------------------------------------------- output
    def say(self, **d):
        self.emit(d)

    def logline(self, text):
        if self.log:
            self.log.write(text if text.endswith("\n") else text + "\n")
            self.log.flush()

    def cancel(self):
        self._cancel.set()
        p = self.proc
        if p and p.poll() is None:
            _kill_group(p)

    # -------------------------------------------------------------------------------- steps
    def _run(self, step):
        argv = list(step["argv"])
        if step.get("sandbox"):
            sb = self.plan["sandbox"]
            wrapped = sandbox.wrap(
                argv, sb["writable"],
                network=bool(sb.get("network")),
                tool_path=(self.plan.get("tool") or {}).get("path"),
                steam_root=step.get("env", {}).get("STEAM_COMPAT_CLIENT_INSTALL_PATH"),
                environ=self.env,
                installer_path=self.plan.get("file"),
            )
            if wrapped is None:
                raise Failed("the sandbox needs bwrap, which is not installed")
            argv = wrapped
        why = launch.fenced(argv, self.env)
        if why:
            raise Failed("refused in the test harness: %s" % why)
        env = dict(self.env)
        env.update(step.get("env") or {})
        for k in automation.keys(env):
            env.pop(k)
        self.logline("$ " + " ".join(argv))
        if self._cancel.is_set():
            raise Cancelled()
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     env=env, start_new_session=True, cwd=step.get("cwd") or None)
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            self.logline(line)
            self.say(log=line[:500])
        rc = self.proc.wait()
        self.proc = None
        if self._cancel.is_set():
            raise Cancelled()
        self.logline("(ended with code %d)" % rc)
        if rc not in OK_CODES:
            raise Failed("%s ended with code %d" % ("The setup" if step.get("setup") else "The program", rc))

    def _mkdir(self, step):
        folder = step["path"]
        if os.path.exists(folder) and os.listdir(folder):
            raise Failed("the folder %s is not empty" % folder)
        existed = os.path.isdir(folder)
        os.makedirs(folder, exist_ok=True)
        if not existed:
            self.created.append(folder)
        p = self.plan
        self.record = write.write_record(folder, {
            "name": p["name"], "file": p["file"], "mode": p["mode"], "kind": p["kind"], "folder": folder,
            "prefix": p["prefix"], "game_dir": p["game_dir"], "tool": p["tool"], "sandbox": p["sandbox"],
            "steam_root": (p["steps"][1].get("env") or {}).get("STEAM_COMPAT_CLIENT_INSTALL_PATH")
            if len(p["steps"]) > 1 else None,
            "created": list(self.created), "state": "installing", "started": int(time.time())})
        for d in (p["prefix"], p["game_dir"]):
            if (d + os.sep).startswith(folder.rstrip(os.sep) + os.sep):
                os.makedirs(d, exist_ok=True)
        self.log = open(self.plan["log"], "a", encoding="utf-8")
        self.logline("== %s: %s (%s), %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), p["file"], p["kind_label"],
                                             p["mode"]))

    # ---------------------------------------------------------------------------------- run
    def run(self, exe=None, write_game=True):
        """Run every step. Returns {"ok", "cancelled", "error", "folder", "candidates", "record"}.
        exe: the game's program chosen beforehand; write_game False = stop after finding the
        candidates (the window lets the user choose, then finish())."""
        p = self.plan
        res = {"ok": False, "cancelled": False, "error": "", "folder": p["folder"], "candidates": [], "record": None}
        if p["problems"]:
            res["error"] = "; ".join(p["problems"])
            return res
        steps = p["steps"]
        try:
            for i, st in enumerate(steps):
                if self._cancel.is_set():
                    raise Cancelled()
                self.say(step=i + 1, of=len(steps), what=st["what"], op=st["op"])
                op = st["op"]
                if op == "mkdir":
                    self._mkdir(st)
                elif op == "run":
                    if st.get("setup"):
                        self.before = pick.snapshot(p["game_dir"], p["prefix"])
                    self._run(st)
                elif op == "pick":
                    cands = pick.candidates(self.before, p["game_dir"], p["prefix"], p["name"])
                    res["candidates"] = cands
                    self.say(candidates=[{k: c[k] for k in ("path", "rel", "score", "size", "arch", "product")}
                                         for c in cands])
                    self.record = write.write_record(p["folder"], dict(self.record, state="picking",
                                                                       candidates=[c["path"] for c in cands]))
                    if not write_game:
                        res.update(ok=True, record=self.record)
                        return res
                    exe = exe or (cands[0]["path"] if cands else None)
                    if not exe:
                        raise Failed("the setup made no program to start (choose it with --exe)")
                elif op == "write":
                    exe = exe or p.get("exe")
                    if not exe or not os.path.isfile(exe):
                        raise Failed("no program to start: %s" % (exe or "none chosen"))
                    self.record = write.write_game(self.record, exe, p["shortcuts"]["desktop"],
                                                   p["shortcuts"]["menu"], self.env)
                    self.logline("Game written: %s" % exe)
                elif op == "shortcut":
                    pass                                       # written together with the game
                elif op == "remove":
                    if self.log:
                        self.log.close()
                        self.log = None
                    remove_own(st["path"], self.env)
            res.update(ok=True, record=self.record)
            self.say(done=True, folder=p["folder"], game=(self.record or {}).get("game_id"))
            return res
        except Cancelled:
            res["cancelled"] = True
            res["error"] = "cancelled"
            self.logline("Cancelled: removing what was made")
            self._undo()
            self.say(cancelled=True)
            return res
        except (Failed, OSError) as e:
            res["error"] = str(e)
            self.logline("Failed: %s" % e)
            self._undo()
            self.say(failed=str(e))
            return res
        finally:
            if self.log:
                self.log.close()
                self.log = None

    def _undo(self):
        if self.log:
            self.log.close()
            self.log = None
        for folder in reversed(self.created):
            remove_own(folder, self.env)


def finish(folder, exe=None, desktop=True, menu=True, environ=None):
    """After the user chose the program (the window's picker): write the game."""
    rec = write.read_record(folder)
    if not rec:
        raise Failed("no setup record in %s" % folder)
    exe = exe or (rec.get("candidates") or [None])[0]
    if not exe or not os.path.isfile(exe):
        raise Failed("no program to start: %s" % (exe or "none chosen"))
    return write.write_game(rec, exe, desktop, menu, environ)


def _kill_group(p, wait=5.0):
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    end = time.time() + wait
    while time.time() < end and p.poll() is None:
        time.sleep(0.05)
    if p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
