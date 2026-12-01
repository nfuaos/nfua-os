"""The update engine's user side: `nfua-install --updates ...` (Settings > Update drives it; App Installer's
own Updates page shows the same state). Every change goes through the root helper and its password prompt;
from an automation session everything that changes something is refused here (and again by the helper).

    check                     Check now: the package lists through the helper (password), then the list
    list                      the state: updates by channel (NFUA OS / Ubuntu), held, phased, last check,
                              automatic updates, update sets
    install [NAME...]         update those packages (none: everything that can be updated without removing
                              anything); --only security|nfua|ubuntu picks from the list; the plan comes first:
                              removals / downgrades not accepted with --accept-remove / --accept-downgrade
                              stop with exit 3 and the plan (phase "confirm")
    history                   update sets + App Installer's jobs + apt's own history.log
    hooks                     run the after-change hooks an automatic run left pending

With --json-progress every line on stdout is one JSON object:
    {"phase", "package", "percent", "message", "overall", ...}
phase: start, plan, confirm, authorize, check, download, install, question, restore, hooks, done, error.
"restore" (after a job that changed packages, only when nfua-restore is installed): {"restore": "made", "id",
"point"} for the point nfua-restore's apt hook made for this job, else {"restore": "none", "id": null,
"last_point"}.
A package that asks something while it is set up (debconf, e.g. a licence to accept; helper 1.2) gives a
"question" line {"qid", "questions": [{"name", "type" boolean|note|error|select|multiselect|string|password,
"description", "extended", "choices", "default", "licence"}]}; the answer is one JSON line on stdin:
{"answers": {name: value}} ("true" / "false" for boolean, a choice, "a, b" for multiselect). No answer (EOF,
an empty object) keeps the package's own default: a licence is then declined and the install stops cleanly
(its half-installed part removed again; the end line carries "declined"). `percent` is the
phase's own, `overall` the whole job's (0-100). The last line is "done" or "error" ("kind" says why).
Exit: 0 done, 1 failed, 2 usage, 3 needs confirmation (red lines or the plan changed), 4 refused / not
authorized / dismissed / helper missing or too old / busy. SIGTERM or SIGINT asks the helper to stop while
it is still downloading (once packages are being unpacked it is too late; the job ends normally).
"""

import json
import os
import re
import signal
import sys
import threading
import time

from nfua_install import aptplan, gate, names

SPAN = {"start": (0, 0), "plan": (0, 2), "confirm": (2, 2), "authorize": (2, 4), "check": (4, 6),
        "download": (6, 46), "install": (46, 94), "hooks": (94, 99), "done": (100, 100), "error": (100, 100)}
EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_CONFIRM, EXIT_REFUSED = 0, 1, 2, 3, 4
REFUSED_KINDS = ("ReadOnly", "AutomationSession", "NotAuthorized", "Dismissed", "NotInstalled", "Outdated", "Busy", "Invalid")

_PM_PKG = re.compile(r"^(?:Preparing to configure|Preparing for removal of|Preparing|Unpacking|Installing|"
                     r"Configuring|Removing|Installed|Configured|Removed|Completely removed|Purging)\s+"
                     r"([a-z0-9][a-z0-9+.\-]*)", re.I)
_GET = re.compile(r"(\S+) (?:amd64|all|i386|arm64|armhf|riscv64|ppc64el|s390x) (\S+) \[[^\]]*\]$")
_OLD_SPLIT = re.compile(r"^(\d+(?:\.\d+)?):(.*)$")


def package_of(text):
    """The package an apt status text or a `Get:` line names, or ""."""
    m = _PM_PKG.match(text or "")
    if m:
        return m.group(1).split(":", 1)[0]
    if (text or "").startswith("Get:"):
        m = _GET.search(text)
        if m:
            return m.group(1).split(":", 1)[0]
    return ""


# --------------------------------------------------------------------------- output
class Out:
    """Progress lines: JSON (Settings) or short text (a terminal)."""

    def __init__(self, json_mode=False, stream=None):
        self.json = json_mode
        self.stream = stream or sys.stdout
        self.lock = threading.Lock()
        self.last_text = None
        self.floor = 0.0                                  # overall never goes back

    def __call__(self, phase, package="", percent=None, message="", **extra):
        lo, hi = SPAN.get(phase, (0, 100))
        pct = None if percent is None else max(0.0, min(100.0, float(percent)))
        overall = extra.pop("overall", None)
        if overall is None:
            overall = lo + (hi - lo) * (pct or 0) / 100.0
        overall = max(self.floor, overall)
        self.floor = overall
        d = {"phase": phase, "package": package or "", "percent": None if pct is None else round(pct, 1),
             "message": message or "", "overall": round(overall, 1)}
        d.update(extra)
        with self.lock:
            if self.json:
                self.stream.write(json.dumps(d) + "\n")
            else:
                text = "[%3d%%] %s%s%s" % (int(d["overall"]), phase, (" " + package) if package else "",
                                          (": " + message) if message else "")
                if text != self.last_text:
                    self.stream.write(text + "\n")
                    self.last_text = text
            self.stream.flush()
        return d


# --------------------------------------------------------------------------- reading
def channel_of(entry):
    """"nfua" when the candidate comes from the NFUA OS repository (its Release file's Origin), else
    "ubuntu"."""
    for o in (entry.get("origin") or "").split(","):
        if o.strip().startswith(names.NFUA_ORIGIN + ":"):
            return "nfua"
    return "ubuntu"


def _row(e, new=False):
    r = {"name": e["name"].split(":", 1)[0], "arch": e.get("arch", ""), "from": e.get("from"),
         "version": e["version"], "security": bool(e.get("security")), "origin": e.get("origin", ""),
         "new": new}
    r["channel"] = channel_of(e)
    return r


def helper_state():
    from nfua_install import client
    v = client.helper_version()
    return {"installed": v is not None, "version": v,
            "can": {"check": v is not None, "install": v is not None,
                    "auto": client.at_least(v, names.HELPER_FOR["auto"]),
                    "undo": client.at_least(v, names.HELPER_FOR["undo"]),
                    "clean": client.at_least(v, names.HELPER_FOR["clean"])}}


def state():
    """Everything Settings' Update page shows, read only (nothing downloaded, nothing started as root)."""
    from nfua_install import aptread
    u = aptread.updates()
    p = u["plan"]
    rows = [_row(e) for e in p["upgrade"]] + [_row(e, True) for e in p["install"]]
    sections = []
    try:
        from nfua_install import channel
        nf = channel.info()
    except ImportError:
        nf = {"id": "nfua", "name": "NFUA OS"}
    nf = dict(nf, updates=[r for r in rows if r["channel"] == "nfua"])
    if nf.get("dev_install"):
        nf["note"] = nf.get("message", "")
    sections.append(nf)
    sections.append({"id": "ubuntu", "name": "Ubuntu", "updates": [r for r in rows if r["channel"] == "ubuntu"]})
    out = {"read_only": bool(gate.refusal()), "read_only_reason": gate.refusal(), "helper": helper_state(),
           "last_checked": u["last_checked"], "sections": sections, "updates": rows,
           "counts": {"total": len(rows), "security": sum(1 for r in rows if r["security"]),
                      "nfua": len(nf["updates"]), "ubuntu": len(rows) - len(nf["updates"])},
           "kept_back": p["kept_back"], "phased": p["phased"], "held": u["held"], "autoremovable": p["autoremovable"],
           "errors": p["errors"], "ok": p["ok"]}
    try:
        from nfua_install import autoconf
        out["auto"] = autoconf.state()
    except ImportError:
        out["auto"] = {"enabled": False, "installed": False}
    try:
        from nfua_install import sets
        out["sets"] = sets.summary()
        out["hooks_pending"] = sets.hooks_pending()
    except ImportError:
        out["sets"], out["hooks_pending"] = [], []
    return out


def pick(only, st=None):
    """The names of the updates in one group: security, nfua, ubuntu."""
    st = st or state()
    if only == "security":
        return [r["name"] for r in st["updates"] if r["security"] and not r["new"]]
    if only in ("nfua", "ubuntu"):
        return [r["name"] for r in st["updates"] if r["channel"] == only and not r["new"]]
    raise ValueError("--only takes security, nfua or ubuntu")


# --------------------------------------------------------------------------- running a job
class Runner:
    """One helper job with progress lines; SIGTERM / SIGINT ask the helper to stop (while it is safe)."""

    def __init__(self, out, address=None):
        self.out = out
        self.address = address
        self.token = None
        self.installing = False
        self.package = ""
        self.stop_asked = False
        self.pct = {}
        self.ask = None                                   # questions -> answers (set by the caller)

    def _on_progress(self, phase, pct, text):
        m = _OLD_SPLIT.match(text or "")
        if m and not pct:                                 # helper 1.0 split "name:arch:pct:text" one field early
            pct, text = float(m.group(1)), m.group(2)
        if phase == "install":
            self.installing = True
        pk = package_of(text)
        if pk:
            self.package = pk
        if phase in ("download", "install", "authorize", "check"):
            self.pct[phase] = pct
            self.out(phase, pk or (self.package if phase in ("download", "install") else ""), pct, text)

    def _on_output(self, line):
        pk = package_of(line)
        if pk:
            self.package = pk
            if line.startswith("Get:") and not self.installing:
                self.out("download", pk, self.pct.get("download", 0), line[:200])

    def _on_step(self, phase, package, pct, text):
        if phase == "install":
            self.installing = True
        if package:
            self.package = package.split(":", 1)[0]

    def run(self, method, request):
        """The result dict, or raises client.ServiceError."""
        from nfua_install import client
        if method in ("Run", "Undo", "Clean", "Language") and not hasattr(self, "restore_before"):
            self.restore_before = restore_last()
        req = dict(request)
        req.setdefault("token", client.new_token())
        self.token = req["token"]
        box = {}

        def work():
            try:
                c = client.Client(self.address)
                box["r"] = c.job(method, req, self._on_progress, self._on_output, self._on_step,
                                 self.ask if method == "Run" else None)
            except client.ServiceError as e:
                box["e"] = e
            except Exception as e:                        # never leave the caller without an end
                box["e"] = client.ServiceError("Failed", "%s: %s" % (type(e).__name__, e))
        th = threading.Thread(target=work, daemon=True)
        old = {}

        def stop(*_a):
            if self.stop_asked:
                return
            self.stop_asked = True
            threading.Thread(target=self._cancel, daemon=True).start()
        if threading.current_thread() is threading.main_thread():
            for s in (signal.SIGTERM, signal.SIGINT):
                old[s] = signal.signal(s, stop)
        try:
            th.start()
            while th.is_alive():
                th.join(0.2)
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        if "e" in box:
            raise box["e"]
        return box["r"]

    def _cancel(self):
        from nfua_install import client
        try:
            ok = client.Client(self.address).cancel(self.token)
        except Exception:
            ok = False
        self.out("download" if not self.installing else "install", "", None,
                 "Stopping..." if ok else "Too late to stop: packages are being installed; the job finishes first",
                 overall=None, cancel=bool(ok))


# --------------------------------------------------------------------------- restore points (nfua-restore)
def restore_last():
    """nfua-restore's newest point ({"id", "time", "type", "description"}), False when nfua-restore is not
    installed, None when it has none or does not answer. Read only (no password)."""
    import shutil
    import subprocess
    from nfua_common import paths
    exe = shutil.which(paths.test_env("NFUA_INSTALL_RESTORE") or "nfua-restore")
    if not exe:
        return False
    try:
        r = subprocess.run([exe, "--status", "--json"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True, timeout=30)
        p = json.loads(r.stdout or "{}").get("last_point")
        return p if isinstance(p, dict) and p.get("id") else None
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return None


def restore_line(out, before):
    """After a package job: the point nfua-restore's apt hook made for it (Device Manager reads "id")."""
    if before is False:
        return
    after = restore_last()
    if after and (not before or after["id"] != before.get("id")):
        out("restore", "", 100, "Restore point made: %s" % (after.get("description") or after["id"]),
            restore="made", id=after["id"], point=after)
    else:
        out("restore", "", None, "No new restore point for this change (nfua-restore made none: one made shortly "
            "before, system protection off, or no package changed)", restore="none", id=None,
            last_point=after or None)


def stdin_answers(out):
    """How the command line answers a package's question: a JSON "question" line, then one JSON line read from
    stdin (Settings writes it); in a terminal without --json-progress the questions are asked as text."""
    def ask(questions):
        if out.json:
            out("question", "", None, "A package asks a question", qid="", questions=questions)
            line = sys.stdin.readline()
            try:
                d = json.loads(line) if line.strip() else {}
                a = d.get("answers", {}) if isinstance(d, dict) else {}
                return {k: str(v) for k, v in a.items() if isinstance(k, str)}
            except ValueError:
                return {}
        if not sys.stdin.isatty():
            return {}
        answers = {}
        for q in questions:
            print("\n%s\n%s\n" % (q["description"], q["extended"]))
            if q["type"] == "boolean":
                r = input("%s [y/N] " % ("Accept?" if q["licence"] else "Yes?")).strip().lower()
                answers[q["name"]] = "true" if r in ("y", "yes") else "false"
            elif q["type"] in ("select", "string"):
                r = input("%s%s: " % (" / ".join(q["choices"]) + " " if q["choices"] else "", q["default"]))
                answers[q["name"]] = r.strip() or q["default"]
            elif q["type"] in ("note", "error"):
                input("(Enter) ")
        return answers
    return ask


def can_ask(address=None):
    from nfua_install import client
    return client.at_least(client.helper_version(), names.HELPER_FOR["debconf"])


def _error(out, e):
    from nfua_install import client
    kind = getattr(e, "kind", "Failed")
    msg = e.words() if isinstance(e, client.ServiceError) else str(e)
    extra = {}
    if kind == "PlanChanged":
        unacc, plan = e.plan()
        extra = {"unaccepted": unacc, "plan": plan, "red": aptplan.red_lines(plan) if plan else []}
        out("confirm", "", None, msg, kind=kind, **extra)
        return EXIT_CONFIRM
    out("error", "", None, msg, kind=kind, detail=getattr(e, "message", "")[:2000])
    return EXIT_REFUSED if kind in REFUSED_KINDS else EXIT_FAILED


def run_hooks(out):
    from nfua_install import hooks
    planned = hooks.planned()
    res = []
    for i, (label, argv) in enumerate(planned):
        out("hooks", "", 100.0 * i / max(1, len(planned)), "Running %s" % label)
        r = hooks.run_one(label, argv)
        res.append(r)
        out("hooks", "", 100.0 * (i + 1) / max(1, len(planned)), "%s: %s" % (label, "done" if r["rc"] == 0 else
                                                                               "exit %s" % r["rc"]),
            hook=r["name"], rc=r["rc"], output=r["output"][-4000:])
    return res


def refused_here(out, address=None, need_helper=True):
    """Exit 4 with its line when this cannot change anything: an automation session, or no helper."""
    why = gate.refusal()
    if why:
        out("error", "", None, why, kind="AutomationSession")
        return EXIT_REFUSED
    from nfua_install import client
    if need_helper and not client.installed(address):
        out("error", "", None, client.WORDS["NotInstalled"], kind="NotInstalled")
        return EXIT_REFUSED
    return None


def check(out, address=None):
    """Check now: the package lists (helper, refresh), then the new list."""
    rc = refused_here(out, address)
    if rc is not None:
        return rc
    out("start", "", None, "Checking for updates")
    r = Runner(out, address)
    try:
        res = r.run("Run", {"op": "refresh", "packages": [], "accept": {"remove": [], "downgrade": []}})
    except Exception as e:
        return _error(out, e)
    if not res.get("ok"):
        out("error", "", None, "Checking for updates did not finish (apt-get exit %s)%s" % (
            res.get("rc"), ", stopped" if res.get("cancelled") else ""), kind="Cancelled" if res.get("cancelled")
            else "Failed", tail=res.get("tail", [])[-20:])
        return EXIT_FAILED
    st = state()
    out("done", "", 100, "%d update(s) waiting" % st["counts"]["total"], ok=True, state=st)
    return EXIT_OK


def build_request(pkgs, accept_remove=(), accept_downgrade=(), full_upgrade=False):
    if full_upgrade and pkgs:
        raise ValueError("--full-upgrade takes no package names")
    op = "full-upgrade" if full_upgrade else ("update" if pkgs else "update-all")
    req = {"op": op, "packages": list(pkgs),
           "accept": {"remove": list(accept_remove), "downgrade": list(accept_downgrade)},
           "token": "0" * 32}
    return names.check_request(req)


def _refresh_once(out, address=None):
    out("check", "", 0, "Refreshing package catalog...")
    r = Runner(out, address)
    try:
        res = r.run("Run", {"op": "refresh", "packages": [], "accept": {"remove": [], "downgrade": []}})
    except Exception as e:
        return False, _error(out, e)
    if not res.get("ok"):
        out("error", "", None, "Refreshing package catalog did not finish (apt-get exit %s)%s" % (
            res.get("rc"), ", stopped" if res.get("cancelled") else ""), kind="Cancelled" if res.get("cancelled")
            else "Failed", tail=res.get("tail", [])[-20:])
        return False, EXIT_FAILED
    return True, None


def install(out, pkgs=(), only=None, accept_remove=(), accept_downgrade=(), plan_only=False, address=None,
            full_upgrade=False):
    from nfua_install import aptread
    if full_upgrade and (only or pkgs):
        out("error", "", None, "--full-upgrade cannot be combined with package names or --only", kind="Invalid")
        return EXIT_USAGE
    if only == "nfua" and not plan_only:
        from nfua_install import channel
        if channel.dev_install():
            out("error", "", None, channel.DEV_WORDS, kind="ReadOnly")
            return EXIT_REFUSED
    if not plan_only:
        rc = refused_here(out, address)
        if rc is not None:
            return rc
    did_update_once = False
    if not plan_only and aptread.lists_empty():
        ok, err_rc = _refresh_once(out, address)
        if not ok:
            return err_rc
        did_update_once = True
    try:
        if only:
            pkgs = pick(only)
            if not pkgs:
                out("done", "", 100, "No %s updates waiting" % only, ok=True, nothing=True)
                return EXIT_OK
        req = build_request(pkgs, accept_remove, accept_downgrade, full_upgrade=full_upgrade)
    except (ValueError, names.Invalid) as e:
        out("error", "", None, str(e), kind="Invalid")
        return EXIT_USAGE
    out("plan", "", 0, "Checking what will change")
    plan = aptplan.simulate(req)
    if not plan["ok"] and not plan_only and not did_update_once and aptplan.has_missing_candidate(plan):
        ok, err_rc = _refresh_once(out, address)
        if not ok:
            return err_rc
        did_update_once = True
        out("plan", "", 0, "Checking what will change")
        plan = aptplan.simulate(req)
    red = aptplan.red_lines(plan)
    summary = {"upgrade": [_row(e) for e in plan["upgrade"]], "new": [_row(e, True) for e in plan["install"]],
               "remove": plan["remove"], "downgrade": [_row(e) for e in plan["downgrade"]], "red": red,
               "kept_back": plan["kept_back"], "phased": plan["phased"], "autoremovable": plan["autoremovable"],
               "errors": plan["errors"], "command": plan["command"]}
    if not plan["ok"]:
        out("error", "", None, "; ".join(plan["errors"]) or "apt-get could not plan this", kind="Failed", plan=summary)
        return EXIT_FAILED
    out("plan", "", 100, "%d to update, %d new, %d to remove" % (len(plan["upgrade"]), len(plan["install"]),
                                                                len(plan["remove"])), plan=summary)
    if plan_only:
        out("done", "", 100, "Plan only: nothing was changed", ok=True, plan=summary)
        return EXIT_OK
    if not (plan["upgrade"] or plan["install"] or plan["remove"] or plan["downgrade"]):
        out("done", "", 100, "Nothing to update", ok=True, nothing=True)
        return EXIT_OK
    bad = aptplan.unaccepted(plan, req)
    if bad["remove"] or bad["downgrade"]:
        out("confirm", "", None, "These changes remove or downgrade packages; confirm them first",
            kind="NeedsConfirmation", unaccepted=bad, red=red, plan=summary)
        return EXIT_CONFIRM
    req.pop("token", None)
    r = Runner(out, address)
    if can_ask():
        r.ask = stdin_answers(out)
    out("start", "", None, "Updating %d package(s)" % (len(plan["upgrade"]) + len(plan["install"])))
    try:
        res = r.run("Run", req)
    except Exception as e:
        return _error(out, e)
    return finish(out, req["op"], req["packages"] or [e["name"] for e in plan["upgrade"]], res, r.installing,
                  runner=r)


def finish(out, op, pkgs, res, changed, extra=None, runner=None):
    """History, hooks and the last line after a job that may have changed packages."""
    from nfua_install import history
    if runner is not None and hasattr(runner, "restore_before") and (changed or res.get("ok")):
        restore_line(out, runner.restore_before)
    hook_res = []
    if res.get("ok") or changed:
        hook_res = run_hooks(out)
    try:
        history.add(op, pkgs, res, dict({"source": "updates", "set": res.get("set")}, **(extra or {})))
    except OSError:
        pass
    fix = any(h["name"] == "check-patches" and h["rc"] == 1 for h in hook_res)
    if res.get("declined"):
        out("error", "", None, res.get("note") or "The licence was not accepted; nothing was installed.",
            kind="Declined", declined=res["declined"], cleaned=res.get("cleaned", []), broken=res.get("broken", []),
            rc=res.get("rc"),
            hooks=hook_res, tail=res.get("tail", [])[-20:])
        return EXIT_FAILED
    if res.get("ok"):
        out("done", "", 100, "Finished", ok=True, rc=res.get("rc"), set=res.get("set"), hooks=hook_res,
            fix_patches=fix, tail=res.get("tail", [])[-20:])
        return EXIT_OK
    out("error", "", None, "Stopped before anything was installed" if res.get("cancelled") and not changed else
        "The job did not finish (apt-get exit %s)" % res.get("rc"), kind="Cancelled" if res.get("cancelled")
        else "Failed", rc=res.get("rc"), set=res.get("set"), hooks=hook_res, fix_patches=fix,
        tail=res.get("tail", [])[-20:])
    return EXIT_FAILED


# --------------------------------------------------------------------------- history
APT_HISTORY = "/var/log/apt/history.log"


def apt_history(limit=50, path=None):
    """apt's own history.log (newest first): [{"start", "end", "command", "requested_by", "install", "upgrade",
    "remove", "purge", "downgrade", "error"}]. Only the current file (rotated ones are compressed)."""
    from nfua_common import paths
    path = path or (paths.test_env("NFUA_INSTALL_ROOT") + APT_HISTORY)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    out = []
    for block in text.split("\n\n"):
        d = {}
        for line in block.strip().splitlines():
            k, _s, v = line.partition(": ")
            d[k.strip()] = v.strip()
        if "Start-Date" not in d:
            continue
        e = {"start": d.get("Start-Date"), "end": d.get("End-Date"), "command": d.get("Commandline", ""),
             "requested_by": d.get("Requested-By", ""), "error": d.get("Error", "")}
        for k in ("Install", "Upgrade", "Remove", "Purge", "Downgrade", "Reinstall"):
            e[k.lower()] = _apt_pkgs(d.get(k, ""))
        out.append(e)
    return out[::-1][:limit]


def _apt_pkgs(text):
    """"a:amd64 (1, 2), b:amd64 (3, automatic)" -> [{"name", "from", "to"}]."""
    out = []
    for m in re.finditer(r"([a-z0-9][a-z0-9+.\-]*)(?::\S+)? \(([^)]*)\)", text):
        vers = [v.strip() for v in m.group(2).split(",") if v.strip() != "automatic"]
        out.append({"name": m.group(1), "from": vers[0] if len(vers) > 1 else None, "to": vers[-1] if vers else ""})
    return out


def history_all():
    from nfua_install import history
    out = {"jobs": history.read()[::-1][:100], "apt": apt_history()}
    try:
        from nfua_install import sets
        out["sets"] = sets.summary()
    except ImportError:
        out["sets"] = []
    return out


# --------------------------------------------------------------------------- command line
USAGE = __doc__


def _names_arg(v):
    return [x for x in re.split(r"[,\s]+", v or "") if x]


def main(argv):
    """`nfua-install --updates ...`; returns the exit code."""
    args = list(argv)
    js = "--json-progress" in args or "--json" in args
    args = [a for a in args if a not in ("--json-progress", "--json")]
    out = Out(js)
    if not args or args[0] in ("-h", "--help", "help"):
        print(USAGE)
        return EXIT_OK if args else EXIT_USAGE
    action, rest = args[0], args[1:]
    opts = {"only": None, "accept_remove": [], "accept_downgrade": [], "plan": False, "full_upgrade": False}
    pos = []
    it = iter(rest)
    try:
        for x in it:
            if x == "--only":
                opts["only"] = next(it)
            elif x.startswith("--only="):
                opts["only"] = x[7:]
            elif x == "--accept-remove":
                opts["accept_remove"] += _names_arg(next(it))
            elif x == "--accept-downgrade":
                opts["accept_downgrade"] += _names_arg(next(it))
            elif x == "--plan":
                opts["plan"] = True
            elif x == "--full-upgrade":
                opts["full_upgrade"] = True
            elif x.startswith("-"):
                pos.append(x)                             # action-specific options (auto, clean)
            else:
                pos.append(x)
    except StopIteration:
        print(USAGE, file=sys.stderr)
        return EXIT_USAGE
    if action == "list":
        if pos or opts["only"]:
            return _usage()
        st = state()
        if js:
            print(json.dumps(st, indent=1))
        else:
            _print_state(st)
        return EXIT_OK if st["ok"] else EXIT_FAILED
    if action == "check":
        return _usage() if pos else check(out)
    if action == "install":
        if (opts["only"] and pos) or (opts["full_upgrade"] and (opts["only"] or pos)):
            return _usage()
        return install(out, pos, opts["only"], opts["accept_remove"], opts["accept_downgrade"], opts["plan"],
                       full_upgrade=opts["full_upgrade"])
    if action == "history":
        h = history_all()
        if js:
            print(json.dumps(h, indent=1))
        else:
            for s_ in h["sets"]:
                print("set %s  %s  %s  %d package(s)%s" % (s_["id"], _t(s_.get("time")), s_.get("source", ""),
                                                          len(s_.get("changes", [])),
                                                          "  (can be undone)" if s_.get("undoable") else ""))
            for e in h["apt"][:20]:
                print("apt %s  %s" % (e["start"], e["command"][:100]))
        return EXIT_OK
    if action == "hooks":
        rc = refused_here(out, need_helper=False)
        if rc is not None:
            return rc
        res = run_hooks(out)
        try:
            from nfua_install import sets
            sets.hooks_done()
        except ImportError:
            pass
        out("done", "", 100, "After-change hooks ran", ok=True, hooks=res,
            fix_patches=any(h["name"] == "check-patches" and h["rc"] == 1 for h in res))
        return EXIT_OK
    if action == "auto":
        try:
            from nfua_install import autoconf
        except ImportError:
            return _usage()
        return autoconf.main(pos, out, js)
    if action == "undo":
        try:
            from nfua_install import sets
        except ImportError:
            return _usage()
        if len(pos) != 1:
            return _usage()
        return sets.undo(out, pos[0], opts["accept_remove"], opts["accept_downgrade"], opts["plan"])
    if action == "clean":
        try:
            from nfua_install import clean
        except ImportError:
            return _usage()
        return clean.main(pos, out, js, opts["accept_remove"], opts["plan"])
    if action == "notify":
        return notify_main(pos, out, js)
    return _usage()


# --------------------------------------------------------------------------- daily update notice (I-1)
def _notify_paths():
    try:
        from nfua_common import paths
        cfg_d = paths.config_dir("install")
        st_d = paths.state_dir("install")
    except Exception:
        cfg_d = os.path.join(os.path.expanduser("~"), ".config", "nfua", "install")
        st_d = os.path.join(os.path.expanduser("~"), ".local", "state", "nfua", "install")
    return os.path.join(cfg_d, "notify.json"), os.path.join(st_d, "notify-state.json")


def notify_state():
    """Optional daily update-available notification settings (Fable I-1; off by default)."""
    cfg_p, st_p = _notify_paths()
    out = {"enabled": False, "interval_hours": 24, "last_notified": None}
    try:
        with open(cfg_p, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            if isinstance(d.get("enabled"), bool):
                out["enabled"] = d["enabled"]
            ih = d.get("interval_hours")
            if isinstance(ih, int) and not isinstance(ih, bool) and 1 <= ih <= 168:
                out["interval_hours"] = ih
    except (OSError, ValueError):
        pass
    try:
        with open(st_p, encoding="utf-8") as f:
            sd = json.load(f)
        if isinstance(sd, dict) and sd.get("time"):
            out["last_notified"] = sd["time"]
    except (OSError, ValueError):
        pass
    return out


def set_notify(enabled=None, interval_hours=None):
    """Persist optional daily update-available notification preference (refused in automation sessions)."""
    why = gate.refusal()
    if why:
        raise ValueError(why)
    st = notify_state()
    if enabled is not None:
        st["enabled"] = bool(enabled)
    if interval_hours is not None:
        ih = int(interval_hours)
        if not 1 <= ih <= 168:
            raise ValueError("interval_hours must be 1-168")
        st["interval_hours"] = ih
    cfg_p, _st_p = _notify_paths()
    os.makedirs(os.path.dirname(cfg_p), exist_ok=True)
    with open(cfg_p + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"enabled": st["enabled"], "interval_hours": st["interval_hours"]}, f, indent=1)
    os.replace(cfg_p + ".tmp", cfg_p)
    return st


def _in_test_env():
    if any(os.environ.get(k) for k in ("NFUA_HARNESS", "NFUA_TEST", "PYTEST_CURRENT_TEST")):
        return True
    try:
        from nfua_common import paths
        return paths.in_test()
    except Exception:
        return False


def _send_notice(title, body):
    import subprocess
    try:
        subprocess.run(["notify-send", "--app-name=App Installer", "--icon=nfua-install", title, body],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def daily_notify_check(notify=None, now=None, force=False):
    """Check cached APT update state and notify once per day if security/regular updates are waiting.
    Strictly gated by automation/test checks; never downloads or installs packages."""
    why = gate.refusal()
    if why:
        return {"ran": False, "refused": True, "reason": why}
    if notify is None and _in_test_env():
        return {"ran": False, "refused": True, "reason": "disabled in test session"}
    cfg = notify_state()
    if not cfg["enabled"]:
        return {"ran": False, "reason": "disabled"}
    now = time.time() if now is None else float(now)
    cfg_p, st_p = _notify_paths()
    del cfg_p
    try:
        with open(st_p, encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        prev = {}
    st = state()
    if not st.get("ok"):
        return {"ran": False, "reason": "could not read updates"}
    total = st["counts"]["total"]
    sec = st["counts"]["security"]
    if not total:
        return {"ran": True, "notified": False, "total": 0, "security": 0}
    interval = cfg["interval_hours"] * 3600
    if not force and (now - float(prev.get("time") or 0)) < interval and prev.get("total") == total and \
            prev.get("security") == sec:
        return {"ran": True, "notified": False, "reason": "cooldown", "total": total, "security": sec}
    title = "Security updates are available" if sec else "Updates are available"
    body = ("%d security update%s (%d total) waiting. Open App Installer > Updates to install." %
            (sec, "" if sec == 1 else "s", total) if sec else
            "%d update%s waiting. Open App Installer > Updates to install." % (total, "" if total == 1 else "s"))
    send = notify or _send_notice
    ok = bool(send(title, body))
    if ok:
        os.makedirs(os.path.dirname(st_p), exist_ok=True)
        with open(st_p + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"time": now, "total": total, "security": sec}, f)
        os.replace(st_p + ".tmp", st_p)
    return {"ran": True, "notified": ok, "title": title, "body": body, "total": total, "security": sec}


def notify_main(pos, out, js):
    if gate.refusal() and pos:
        out("error", "", None, gate.refusal(), kind="AutomationSession")
        return EXIT_REFUSED
    if not pos:
        st = notify_state()
        if js:
            print(json.dumps(st, indent=1))
        else:
            print("Daily update notifications: %s (every %dh)" % ("on" if st["enabled"] else "off",
                                                                   st["interval_hours"]))
        return EXIT_OK
    if pos in (["--on"], ["--off"]):
        try:
            st = set_notify(enabled=(pos == ["--on"]))
        except ValueError as e:
            out("error", "", None, str(e), kind="AutomationSession" if gate.refusal() else "Invalid")
            return EXIT_REFUSED if gate.refusal() else EXIT_USAGE
        if js:
            print(json.dumps(st, indent=1))
        else:
            print("Daily update notifications: %s" % ("on" if st["enabled"] else "off"))
        return EXIT_OK
    if pos == ["--check"]:
        res = daily_notify_check()
        if res.get("refused"):
            out("error", "", None, res["reason"], kind="AutomationSession")
            return EXIT_REFUSED
        if js:
            print(json.dumps(res, indent=1))
        else:
            print("Checked daily notice: %s" % (res.get("title") or res.get("reason") or "ok"))
        return EXIT_OK
    return _usage()


def fmt_size(n):
    try:
        from nfua_common import fmt
        return fmt.size(n)
    except Exception:
        return "%d bytes" % n


def _usage():
    print(USAGE, file=sys.stderr)
    return EXIT_USAGE


def _t(t):
    if not t:
        return "never"
    try:
        from nfua_common import fmt
        return fmt.datetime(t)
    except Exception:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


def _print_state(st):
    print("Last checked: %s" % _t(st["last_checked"]))
    for s_ in st["sections"]:
        print("%s:" % s_["name"])
        if s_.get("note"):
            print("  %s" % s_["note"])
        for r in s_["updates"]:
            print("  %-40s %s -> %s%s" % (r["name"], r["from"] or "new", r["version"], "  (security)" if r["security"]
                                          else ""))
    if st["phased"] or st["kept_back"]:
        print("Not offered now: %s" % ", ".join(st["kept_back"] + st["phased"]))
    if st["held"]:
        print("Held (stay as they are): %s" % ", ".join(st["held"]))
    a = st.get("auto") or {}
    print("Automatic updates: %s" % ("on" if a.get("enabled") else "off"))
    print("%d update(s) waiting, %d security" % (st["counts"]["total"], st["counts"]["security"]))
