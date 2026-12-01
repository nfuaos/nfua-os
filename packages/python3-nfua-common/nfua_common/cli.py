"""`--status / --get KEY / --set KEY VALUE / --do ACTION` hooks: one key table, one front end, one wire format
(standard library only; made for a light run.py that must not load a toolkit).

    KEYS = {
        "history_size": cli.Int(25, 1, 500, "unpinned items kept"),
        "persistence":  cli.Bool(True, "keep history across restarts"),
        "position":     cli.Word("tray", ("tray", "screen", "window", "mouse"), "where it opens"),
    }
    rc = cli.run_hooks(sys.argv[1:], app="nfua-clipboard", keys=KEYS,
                       sock=instance.socket_path("nfua-clipboard"),
                       cfg=config.path("nfua-clipboard"))
    if rc is not None:
        sys.exit(rc)

and in the running app's socket handler:

    reply = cli.serve_hook(line, KEYS, settings=lambda: cfg.data, apply=apply_setting,
                           state=lambda: {"visible": win.isVisible()})
    if reply is not None:
        return reply

Rules (notes/hooks-round-2026-11-14.md): --status prints JSON, is read-only, answers also when
the app is not running; --set validates, goes through the app's own code path when it runs,
else writes the file (merge + atomic); exit 0 on success, 1 with a one-line reason on stderr
for an unknown key or a bad value, 2 for wrong usage.

`--keys` (0.2.5) prints the key table in the README form (`markdown_table`); `--keys --json`
prints `{key: {"kind", "default", "help", "takes", "min"/"max", "choices", ...}}` (`describe`), so
Settings and NFUA Studio build their editors from the app's own table. Both work without the
running app.

Model: nfua-actioncenter/run.py `settings_cli` + options.py (the one copy without a deviation
from the rules), nfua-clipboard/settings.py and nfua-taskbar/settings.py (key tables).
"""

import json
import os
import sys

from nfua_common import config as _config
from nfua_common import instance as _instance

HOOKS = ("--status", "--get", "--set", "--do", "--keys")
TRUE, FALSE = ("1", "true", "on", "yes"), ("0", "false", "off", "no")
# Exit codes of the hook words, the same in every app (Settings and nfua-shell rely on them):
OK = 0          # done; the value / status / result is on stdout
REFUSED = 1     # understood but not done: unknown key or action, value not allowed, read-only
                # key, the app is not running and the action needs it, the file cannot be written
USAGE = 2       # the command line itself is wrong (argument count or form); nothing was looked at


class Bad(ValueError):
    """A value or key that is not allowed; str(e) is the one-line reason."""


class Key:
    """One setting: `parse(text_or_value)` returns the typed value or raises Bad."""
    kind = "value"

    def __init__(self, default, help=""):
        self.default, self.help = default, help

    def parse(self, value):
        return value

    def takes(self):
        return self.kind

    def effective(self, value):
        """The value in force for what a file holds: itself when valid, else the default."""
        try:
            return self.parse(value)
        except (Bad, ValueError, TypeError):
            return self.default


class Bool(Key):
    kind = "bool"

    def parse(self, value):
        if isinstance(value, bool):
            return value
        word = str(value).strip().lower()
        if word in TRUE:
            return True
        if word in FALSE:
            return False
        raise Bad("needs on/off")

    def takes(self):
        return "on/off"


class Int(Key):
    kind = "int"

    def __init__(self, default, lo, hi, help="", also=(), clamp=False):
        """also: allowed values outside lo..hi. clamp=True: a number OUT OF RANGE found in the
        settings file counts as the nearest bound (apps that clamp when they load); without it
        the default is in force. `--set` refuses an out-of-range value either way."""
        super().__init__(default, help)
        self.lo, self.hi, self.also = lo, hi, tuple(also)
        self.clamp = bool(clamp)

    def effective(self, value):
        try:
            return self.parse(value)
        except (Bad, ValueError, TypeError):
            if self.clamp:
                try:
                    n = self._number(value)
                except (Bad, ValueError, TypeError):
                    return self.default
                return self.lo if n < self.lo else self.hi
            return self.default

    def _number(self, value):
        if isinstance(value, bool):
            raise Bad("needs a whole number")
        if isinstance(value, int):
            return value
        try:
            return int(str(value).strip())
        except ValueError:
            raise Bad("needs a whole number %s" % self.takes()) from None

    def parse(self, value):
        n = self._number(value)
        if n in self.also or self.lo <= n <= self.hi:
            return n
        raise Bad("must be %s" % self.takes())

    def takes(self):
        extra = "".join("%s or " % a for a in self.also)
        return "%s%s..%s" % (extra, self.lo, self.hi)


class Num(Int):
    """A number with a fraction. When the DEFAULT is a whole number (`Num(10, 0, 60)`), whole
    values stay whole (10, not 10.0, in the file and in --status); with a float default
    (`Num(1.0, ...)`) every value is a float, as before 0.1.7."""
    kind = "num"

    def _number(self, value):
        if isinstance(value, bool):
            raise Bad("needs a number")
        if isinstance(self.default, int) and not isinstance(self.default, bool):
            if isinstance(value, int):
                return value
            if isinstance(value, float) and value == int(value) and abs(value) < 2 ** 53:
                return int(value)
            if isinstance(value, str):
                try:
                    return int(value.strip())
                except ValueError:
                    pass
        try:
            n = float(value if isinstance(value, (int, float)) else str(value).strip())
        except ValueError:
            raise Bad("needs a number %s" % self.takes()) from None
        if n != n or n in (float("inf"), float("-inf")):
            raise Bad("needs a number %s" % self.takes())
        if isinstance(self.default, int) and not isinstance(self.default, bool) and n == int(n) and abs(n) < 2 ** 53:
            return int(n)
        return n


class Word(Key):
    kind = "word"

    def __init__(self, default, choices, help=""):
        super().__init__(default, help)
        self.choices = tuple(choices)

    def parse(self, value):
        """Matched without regard to case; the choice is returned as the table writes it
        ("qword" -> "QWORD")."""
        if isinstance(value, str):
            word = value.strip().lower()
            for c in self.choices:
                if isinstance(c, str) and c.lower() == word:
                    return c
        elif value in self.choices:
            return value
        raise Bad("must be one of: %s" % self.takes())

    def takes(self):
        return ", ".join(str(c) for c in self.choices)


class Text(Key):
    kind = "text"

    def __init__(self, default, help="", max=200, empty=True):
        super().__init__(default, help)
        self.max, self.empty = max, empty

    def parse(self, value):
        if not isinstance(value, str) or len(value) > self.max or any(ord(c) < 32 for c in value) \
                or (not value and not self.empty):
            raise Bad("needs text of up to %d characters, one line" % self.max)
        return value

    def takes(self):
        return "text"


class Names(Key):
    """A list of short strings: a JSON array or comma separated words on the command line."""
    kind = "names"

    def __init__(self, default, help="", most=100, max=100):
        super().__init__(default, help)
        self.most, self.max = most, max

    def parse(self, value):
        if isinstance(value, str):
            t = value.strip()
            if t.startswith("["):
                try:
                    value = json.loads(t)
                except ValueError:
                    raise Bad("bad JSON list") from None
            else:
                value = t.split(",")
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise Bad("needs a list of names")
        out = [x.strip() for x in value if x.strip()]
        if len(out) > self.most or any(len(x) > self.max or any(ord(c) < 32 for c in x) for x in out):
            raise Bad("at most %d names of up to %d characters" % (self.most, self.max))
        return list(dict.fromkeys(out))

    def takes(self):
        return "a list: a,b,c or a JSON array"


class ReadOnly(Key):
    """A value the app shows but nobody sets from outside (a path it works with, a version, a
    state it derives): in "settings" of --status and answered by --get with the value the
    settings hold (the default when they hold none); `--set` is refused (exit 1) with `why`.

        "log_dir": cli.ReadOnly("~/.local/share/x", "the folder is fixed", "where events are kept")
    """
    kind = "read-only"

    def __init__(self, default, why="", help=""):
        super().__init__(default, help)
        self.why = why or "is read-only"

    def parse(self, value):
        raise Bad(self.why)

    def effective(self, value):
        return value

    def takes(self):
        return "read-only"


class Action(Key):
    """Something to DO, not a value to store ("clear_history"). In the key table next to the
    settings; never part of "settings" in the status (listed under "actions"), refused by
    --get / --set, run by `<app> --do NAME [ARGUMENT]`.

        "clear_history": cli.Action("forget every remembered command")
        "open_page":     cli.Action("show a page", arg=cli.Word("home", PAGES))

    `arg`: a key spec that checks the argument (None = the action takes none)."""
    kind = "action"

    def __init__(self, help="", arg=None):
        super().__init__(None, help)
        self.arg = arg

    def parse(self, value):
        raise Bad("is an action: use --do")

    def check_arg(self, value):
        if self.arg is None:
            if value not in (None, ""):
                raise Bad("takes no argument")
            return None
        if value is None:
            raise Bad("needs an argument: %s" % self.arg.takes())
        return self.arg.parse(value)

    def takes(self):
        return "action" + ("" if self.arg is None else " (%s)" % self.arg.takes())


def settings_of(keys):
    """The key table without its actions."""
    return {k: s for k, s in keys.items() if not isinstance(s, Action)}


def actions_of(keys):
    return {k: s for k, s in keys.items() if isinstance(s, Action)}


class Custom(Key):
    """A key with its own parser: fn(text_or_value) -> value, raising ValueError('reason').
    The parser gets command-line TEXT from --set and the STORED value (a list, a dict, a number:
    whatever the file holds) from effective(), so it must take both. One that only takes text
    is not a crash: a stored non-text value then counts as not allowed (the default is in force)."""
    kind = "custom"

    def __init__(self, default, fn, help="", takes="see the README"):
        super().__init__(default, help)
        self.fn, self._takes = fn, takes

    def parse(self, value):
        try:
            return self.fn(value)
        except Bad:
            raise
        except (ValueError, TypeError) as e:
            raise Bad(str(e) or "not allowed") from None
        except AttributeError:                          # a text-only parser met a stored list / dict
            if isinstance(value, str):
                raise
            raise Bad("needs text") from None

    def takes(self):
        return self._takes


# ------------------------------------------------------------------ the table
def parse(keys, key, value):
    """The checked, typed value; Bad('key: one-line reason') when the key is unknown or the
    value is not allowed."""
    if key not in keys:
        raise Bad("unknown key %r (known: %s)" % (key, ", ".join(keys)))
    try:
        return keys[key].parse(value)
    except Bad as e:
        raise Bad("%s: %s" % (key, e)) from None


def effective(keys, data):
    """key -> value in force, from a settings dict (dotted keys reach into nested objects)."""
    out = {}
    for k, spec in settings_of(keys).items():
        v = _config.get_in(data, k, _MISSING)
        out[k] = spec.default if v is _MISSING else spec.effective(v)
    return out


_MISSING = object()


def table(keys):
    """Rows for the README: (key, takes, default as JSON, help)."""
    return [(k, s.takes(), json.dumps(s.default), s.help) for k, s in keys.items()]


def describe(spec):
    """One key as plain data (0.2.5, `--keys --json`): kind, default, help, what it takes, and
    the limits of its kind (min / max, choices, length), read_only / action flags."""
    d = {"kind": type(spec).__name__.lower(), "default": None if isinstance(spec, Action) else spec.default,
         "help": spec.help, "takes": spec.takes()}
    if isinstance(spec, Int):
        d.update(min=spec.lo, max=spec.hi)
        if spec.also:
            d["also"] = list(spec.also)
    if isinstance(spec, Word):
        d["choices"] = list(spec.choices)
    if isinstance(spec, Text):
        d.update(max_length=spec.max, empty=spec.empty)
    if isinstance(spec, Names):
        d.update(most=spec.most, max_length=spec.max)
    if isinstance(spec, ReadOnly):
        d["read_only"] = True
    if isinstance(spec, Action):
        d["action"] = True
        if spec.arg is not None:
            d["argument"] = describe(spec.arg)
    return d


def keys_json(keys):
    """{key: describe(spec)} in the table's order."""
    return {k: describe(s) for k, s in keys.items()}


def markdown_table(keys):
    rows = ["| key | values | default | what it does |", "|---|---|---|---|"]
    rows += ["| `%s` | %s | `%s` | %s |" % r for r in table(keys)]
    return "\n".join(rows)


# ------------------------------------------------------------------ in the running app
def serve_hook(line, keys, settings, apply, state=None, pid=None, do=None, apply_many=None):
    """Answer a hook line inside the running app, or return None when `line` is not one.

    settings() -> the app's current settings dict;  apply(key, value) -> None: the app's own
    code path for changing that option (applies at once AND saves);  state() -> extra status
    fields (visible, open windows...). Wire format, one line each way:

        STATUS            -> {"running": true, "pid": N, ..state.., "settings": {...}}
        GET key           -> OK <json>          | ERR reason
        SET key <json>    -> OK <json of the value now in force> | ERR reason
        DO name [<json>]  -> OK [<json result>] | ERR reason      (do(name, argument) -> result)
        SETMANY <json object key -> value> -> OK <json object of the values now in force> | ERR reason
    SETMANY is all or nothing: every value is checked first; then `apply_many({key: value})`
    is called once when given (one write, one change notice), else `apply` once per key.
    The SET argument is JSON: a string holds command-line text, anything else a typed value."""
    verb, _, rest = line.partition(" ")
    if verb == "STATUS" and not rest:
        st = {"running": True, "pid": pid or os.getpid()}
        if state:
            st.update(state() or {})
        st["settings"] = effective(keys, settings())
        if actions_of(keys):
            st["actions"] = list(actions_of(keys))
        return json.dumps(st, ensure_ascii=False)
    if verb == "DO":
        name, _, text = rest.partition(" ")
        spec = keys.get(name)
        if not isinstance(spec, Action):
            return "ERR unknown action %r (known: %s)" % (name, ", ".join(actions_of(keys)) or "none")
        try:
            arg = spec.check_arg(json.loads(text) if text.strip() else None)
            result = do(name, arg) if do else None
        except (Bad, ValueError) as e:
            return "ERR %s: %s" % (name, str(e).replace("\n", " "))
        return "OK" if result is None else "OK " + json.dumps(result, ensure_ascii=False)
    if verb == "GET":
        key = rest.strip()
        if key not in settings_of(keys):
            return "ERR unknown key %r (known: %s)" % (key, ", ".join(keys))
        return "OK " + json.dumps(effective(keys, settings())[key], ensure_ascii=False)
    if verb == "SET":
        key, _, text = rest.partition(" ")
        try:
            raw = json.loads(text)
        except ValueError:
            return "ERR usage: SET key <json>"
        try:
            value = parse(keys, key, raw)
            apply(key, value)
        except (Bad, ValueError) as e:
            return "ERR %s" % str(e).replace("\n", " ")
        return "OK " + json.dumps(effective(keys, settings()).get(key, value), ensure_ascii=False)
    if verb == "SETMANY":
        try:
            raw = json.loads(rest)
        except ValueError:
            raw = None
        if not isinstance(raw, dict) or not raw:
            return "ERR usage: SETMANY <json object>"
        try:
            values = parse_many(keys, raw)
            if apply_many:
                apply_many(values)
            else:
                for key, value in values.items():
                    apply(key, value)
        except (Bad, ValueError) as e:
            return "ERR %s" % str(e).replace("\n", " ")
        now = effective(keys, settings())
        return "OK " + json.dumps({k: now.get(k, v) for k, v in values.items()}, ensure_ascii=False)
    return None


def parse_many(keys, pairs):
    """{key: text or value} -> {key: typed value}; Bad naming EVERY wrong key when any is wrong."""
    values, wrong = {}, []
    for key, raw in pairs.items():
        try:
            values[key] = parse(keys, key, raw)
        except Bad as e:
            wrong.append(str(e))
    if wrong:
        raise Bad("; ".join(wrong))
    return values


# ------------------------------------------------------------------ the command line
def wants_hook(args, strict=False):
    """True when a hook word is among the arguments; strict=True: only as the FIRST argument
    (for apps whose other arguments are free text: `nfua-run echo --status` is not a hook)."""
    return args[:1] != [] and args[0] in HOOKS if strict else any(a in HOOKS for a in args)


def _ask(sock, line, timeout=2.5):
    """One line to the running app, its answer back: None nobody there, "" taken but no
    answer, else the reply. `sock` is the socket path, or (0.1.16) the app's own transport: a
    function `send(line, timeout)` with the same three answers, for an app whose instance is
    not a nfua_common socket (a D-Bus name, a socket with another wire)."""
    if callable(sock):
        r = sock(line, timeout)
        return r if r is None or isinstance(r, str) else str(r)
    return _instance.ask(sock, line, timeout=timeout)


STARTING_SECONDS = 10.0        # a lock holder younger than this that does not listen yet is "starting"


def _process_age(pid):
    """Seconds since process `pid` started, or None (gone, or /proc unreadable)."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            ticks = int(f.read().rsplit(")", 1)[1].split()[19])      # field 22: starttime
        with open("/proc/uptime") as f:
            up = float(f.read().split()[0])
        return max(0.0, up - ticks / float(os.sysconf("SC_CLK_TCK")))
    except (OSError, ValueError, IndexError):
        return None


def status(keys, sock, cfg, timeout=0.8, stopped=None, running=None):
    """The status dict: the running app's answer, else built here from the settings file
    (read-only). `stopped()` gives extra fields for the status built here. `running()` is for
    an app that has NO command socket (found by its lock file: `instance.lock_pid`): it returns
    the pid or None, and the status built here then says "running": true with that pid.

    Since 0.1.13 `running()` is also asked when a copy holds the socket but gave no status (a
    busy or hung copy): an app with a lifetime lock passes `running=lambda:
    instance.lock_pid(app)` next to its socket and the status then reads "running": true,
    "pid": N, "answering": false, "note": "running but did not answer". Without `running=`
    it stays "running": false with the note, as before.

    Since 0.1.20: an app takes its lifetime lock BEFORE its socket listens, so for a moment
    of every start the lock names a pid while nobody listens. With `running=` next to a
    socket the status of that moment reads "running": true, "pid": N, "starting": true (plus
    the `stopped()` fields, so "visible": false is true to the screen). It is said only
    while that process is younger than STARTING_SECONDS; an older one that does not listen
    is reported as before, without the field. A script that waits for an app polls until
    "starting" is gone."""
    r = _ask(sock, "STATUS", timeout=timeout) if sock else None
    if r and r.startswith("{"):
        try:
            return json.loads(r)
        except ValueError:
            pass
    st = {"running": False, "pid": 0}
    pid = None
    if running:
        try:
            pid = running()
        except OSError:
            pid = None
    if pid is not None and pid is not False:
        st = {"running": True, "pid": int(pid) if isinstance(pid, int) and pid > 0 else 0}
        if r is not None:                    # 0.1.13: the lock says it lives, the socket is silent
            st["answering"] = False
            st["note"] = "running but did not answer"
        elif sock and st["pid"]:             # 0.1.20: the lock is held, nobody listens yet
            age = _process_age(st["pid"])
            if age is not None and age < STARTING_SECONDS:
                st["starting"] = True
    elif r is not None:                      # something holds the socket but gave no status
        st["note"] = "an instance holds the socket but did not answer"
    if stopped:
        st.update(stopped() or {})
    st["settings"] = effective(keys, _settings_of(cfg))
    if actions_of(keys):
        st["actions"] = list(actions_of(keys))
    return st


def _settings_of(cfg):
    """cfg: a settings file path, a function returning the settings dict, or None (an app
    with status only)."""
    if cfg is None:
        return {}
    return _config.read(cfg) if isinstance(cfg, str) else cfg()


def run_hooks(args, app, keys, sock, cfg, write=None, stopped=None, out=None, err=None,
              strict=False, do=None, write_many=None, running=None):
    """Handle --status / --get / --set when one is in `args`; returns the exit code, or None
    when there is no hook among the arguments (the caller goes on with its normal start).

    sock: the instance socket path (None: the app has no instance, files only), or since
    0.1.16 a function `send(line, timeout)` -> None (not running) / "" (no answer) / reply:
    the app's own transport (a D-Bus call, another socket). The lines it gets are the same
    `STATUS`, `SET key "value"`, `SETMANY {...}`, `DO name ["arg"]` that `serve_hook`
    answers, so the running app passes them to `cli.serve_hook` and returns its text.
    cfg:  the settings file path, or a function returning the settings dict. write(key, value):
    how to store a value when the app is not running (default: config.merge_write(cfg, ...)).
    stopped(): extra status fields for the not-running answer (visible: False ...).

    `--set K1=V1 K2=V2 ...` (0.1.6) sets several keys, all or nothing: every value is checked
    first, then they are written once (running app: one SETMANY line; not running:
    write_many({key: value}) when given, else one config.merge_write, else write() per key).
    It prints one JSON object. A running copy older than 0.1.6 answers the SETMANY line with
    an error: nothing is changed then.

    strict=True: a hook word counts only as the first argument (see wants_hook).
    do(name, argument): runs an Action when the app is NOT running (clear a file...); without
    it `--do` needs the running app.

    An app WITHOUT a command socket (a watcher found by its lock file) passes `sock=None` and
    `running=lambda: instance.lock_pid("<app>")` (pid or None): `--status` then reports
    "running" and "pid" from it, with the fields of `stopped()` added (despite its name it is
    called whenever the status is built here, running or not); `--set` writes the file, which
    such an app must watch (`qt.config.ConfigWatcher`); `--do` uses `do=`.

    Exit codes (cli.OK / REFUSED / USAGE): 0 done; 1 refused (unknown key or action, value not
    allowed, read-only, cannot be done now); 2 the command line is wrong.

    An app with status only (no settings of its own) passes `keys={}` and `cfg=None`:
    `--status` works as usual with `"settings": {}`; `--get` / `--set` exit 1 with
    "<app> has no settings"."""
    out, err = out or sys.stdout, err or sys.stderr
    i = next((n for n, a in enumerate(args) if a in HOOKS), None)
    if i is None or (strict and i != 0):
        return None
    op, rest = args[i], args[i + 1:]

    def fail(code, text):
        print("%s: %s" % (app, text), file=err)
        return code

    if op == "--status":
        print(json.dumps(status(keys, sock, cfg, stopped=stopped, running=running), indent=1, ensure_ascii=False), file=out)
        return 0
    if op == "--keys":                    # 0.2.5: the key table (README form; --json: for editors)
        if rest not in ([], ["--json"]):
            return fail(2, "usage: %s --keys [--json]" % app)
        print(json.dumps(keys_json(keys), indent=1, ensure_ascii=False) if rest else markdown_table(keys), file=out)
        return 0
    if op == "--do":
        if not 1 <= len(rest) <= 2:
            return fail(2, "usage: %s --do ACTION [ARGUMENT]" % app)
        name, text = rest[0], (rest[1] if len(rest) == 2 else None)
        spec = keys.get(name)
        if not isinstance(spec, Action):
            return fail(1, "unknown action %r (known: %s)" % (name, ", ".join(actions_of(keys)) or "none"))
        try:
            arg = spec.check_arg(text)
        except Bad as e:
            return fail(1, "%s: %s" % (name, e))
        r = _ask(sock, "DO %s%s" % (name, "" if text is None else " " + json.dumps(text)),
                          timeout=10) if sock else None
        if r is None:
            if not do:
                return fail(1, "%s is not running: %s needs the running app" % (app, name))
            try:
                result = do(name, arg)
            except (Bad, ValueError, OSError) as e:
                return fail(1, "%s: %s" % (name, e))
            r = "OK" if result is None else "OK " + json.dumps(result, ensure_ascii=False)
        if not r.startswith("OK"):
            return fail(1, r.strip().removeprefix("ERR ").strip() or "the running app did not answer")
        if r[2:].strip():
            print(r[2:].strip(), file=out)
        return 0
    if not settings_of(keys) and op in ("--get", "--set"):
        return fail(1, "%s has no settings (only --status)" % app)
    if op == "--get":
        if len(rest) != 1:
            return fail(2, "usage: %s --get KEY" % app)
        if isinstance(keys.get(rest[0]), Action):
            return fail(1, "%s is an action: use --do" % rest[0])
        if rest[0] not in keys:
            return fail(1, "unknown key %r (known: %s)" % (rest[0], ", ".join(settings_of(keys))))
        print(json.dumps(status(keys, sock, cfg, running=running)["settings"][rest[0]], ensure_ascii=False), file=out)
        return 0
    if len(rest) >= 2 and all("=" in a for a in rest):
        pairs = dict(a.split("=", 1) for a in rest)
        if len(pairs) != len(rest):
            return fail(2, "--set: a key is given twice")
        try:
            values = parse_many(keys, pairs)
        except Bad as e:
            return fail(1, "%s (nothing was changed)" % e)
        r = _ask(sock, "SETMANY " + json.dumps(pairs), timeout=5) if sock else None
        if r is None:
            try:
                if write_many:
                    write_many(values)
                elif write:
                    for key, value in values.items():
                        write(key, value)
                elif isinstance(cfg, str):
                    _config.merge_write(cfg, values)
                else:
                    return fail(1, "%s is not running and has no settings file to change" % app)
            except (OSError, ValueError) as e:
                return fail(1, "cannot write the settings: %s" % e)
            print(json.dumps(values, ensure_ascii=False), file=out)
            return 0
        if not r.startswith("OK"):
            return fail(1, (r.strip().removeprefix("ERR ").strip() or "the running app did not answer") + " (nothing was changed)")
        print(r[2:].strip() or json.dumps(values, ensure_ascii=False), file=out)
        return 0
    if len(rest) == 1 and "=" in rest[0]:
        rest = rest[0].split("=", 1)
    if len(rest) != 2 or "=" in rest[0]:
        return fail(2, "usage: %s --set KEY VALUE   (or KEY=VALUE, or K1=V1 K2=V2 ... all or nothing)" % app)
    key, text = rest
    try:
        value = parse(keys, key, text)
    except Bad as e:
        return fail(1, str(e))
    r = _ask(sock, "SET %s %s" % (key, json.dumps(text)), timeout=5) if sock else None
    if r is None:                            # not running: the file is the setting
        try:
            if write:
                write(key, value)
            elif isinstance(cfg, str):
                _config.merge_write(cfg, {key: value})
            else:
                return fail(1, "%s is not running and has no settings file to change" % app)
        except (OSError, ValueError) as e:
            return fail(1, "cannot write the settings: %s" % e)
        print(json.dumps(value, ensure_ascii=False), file=out)
        return 0
    if not r.startswith("OK"):
        return fail(1, r.strip().removeprefix("ERR ").strip() or "the running app did not answer")
    print(r[2:].strip() or json.dumps(value, ensure_ascii=False), file=out)
    return 0
