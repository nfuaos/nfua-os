"""Helpers shared by the pages."""

import store
from model import SetError

_MISSING = object()


def dig(d, keys, default=_MISSING):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


class JsonApp:
    """An app whose user file holds only the changed keys on top of a DEFAULTS table in its
    source, and which re-reads the file by itself (file watcher / poll / read at use)."""

    def __init__(self, config, defaults_py=None, fallbacks=None, create=True):
        self._config, self._defaults_py = config, defaults_py
        self.fallbacks = fallbacks or {}
        self.create = create          # False: the app must have made its file first

    @property
    def path(self):
        return self._config()

    @property
    def shown(self):
        return store.tilde(self.path)

    def defaults(self):
        if not self._defaults_py:
            return {}
        return store.py_defaults(self._defaults_py())

    def get(self, *keys):
        """Value in force: the user's key, else the app's built-in default."""
        try:
            user = store.read_json(self.path)
        except store.Missing as e:
            if "does not exist" not in str(e):
                raise
            user = {}
        v = dig(user, keys)
        if v is not _MISSING:
            return v
        try:
            v = dig(self.defaults(), keys)
        except store.Missing:
            v = _MISSING
        if v is _MISSING:
            dotted = ".".join(keys)
            if dotted in self.fallbacks:
                return self.fallbacks[dotted]
            raise store.Missing("no value and no default for %s (is %s installed?)" % (dotted, self.shown))
        return v

    def set(self, keys, value):
        try:
            store.json_set(self.path, list(keys), value, create=self.create)
        except OSError as e:
            raise SetError("could not write %s: %s" % (self.shown, e))

    def stored(self, *keys):
        return "%s → %s" % (self.shown, ".".join(keys))

    def toggle(self, label, *keys, **kw):
        from model import toggle
        kw.setdefault("stored", self.stored(*keys))
        kw.setdefault("key", ".".join(keys))
        return toggle(label, self.getter(*keys), self.bool_setter(*keys), **kw)

    def choice(self, label, options, *keys, **kw):
        from model import choice
        kw.setdefault("stored", self.stored(*keys))
        kw.setdefault("key", ".".join(keys))
        return choice(label, options, self.getter(*keys), self.setter(*keys), **kw)

    def number(self, label, minmax, *keys, **kw):
        from model import number
        kw.setdefault("stored", self.stored(*keys))
        kw.setdefault("key", ".".join(keys))
        return number(label, self.getter(*keys), self.int_setter(*keys), minmax=minmax, **kw)

    # item factories -------------------------------------------------------
    def getter(self, *keys):
        return lambda: self.get(*keys)

    def setter(self, *keys, cast=None):
        return lambda v: self.set(keys, cast(v) if cast else v)

    def bool_setter(self, *keys):
        return lambda v: self.set(keys, bool(v))

    def int_setter(self, *keys):
        return lambda v: self.set(keys, int(v))


def first_tool(*names):
    """The first of these commands that is installed (a renamed app: its new name, then its old one); None."""
    for n in names:
        exe = store.tool(n)
        if exe:
            return exe
    return None


def on_path(name, *older):
    """Command of an app that has a launcher on PATH / in ~/.local/bin (older names tried after it)."""
    def cmd():
        exe = first_tool(name, *older)
        if not exe:
            raise store.Missing("%s is not installed" % name)
        return [exe]
    cmd.shown = name
    return cmd


def py_script(project, script):
    """Command of a sister project started as `python3 <apps>/<project>/<script>`."""
    def cmd():
        import os
        path = store.project(project, script)
        if not os.path.isfile(path):
            raise store.Missing("%s is not installed" % store.tilde(path))
        return ["/usr/bin/python3", path]
    cmd.shown = "python3 %s/%s" % (project, script)
    return cmd


def app_cmd(new, script):
    """Command of another shell app: its command (new name first, then old ones: store.tool), else
    `python3 <apps>/<its folder>/<script>` (its folder found new-first too: store.project)."""
    def cmd():
        exe = store.tool(new)
        if exe:
            return [exe]
        return py_script(new, script)()
    cmd.shown = new
    return cmd


def as_text(v):
    """A value as the apps' --set commands take it."""
    import json
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, dict)):
        return json.dumps(v)
    return str(v)


class Hook:
    """An app with the common outside front end (notes/hooks-round-2026-11-14.md):
    `<cmd> --status` prints JSON with every setting, `<cmd> --set KEY VALUE` checks the value,
    changes the running app at once and saves. Settings reads only the status and writes only
    through --set; a refused value shows the app's own error line. Never edits the app's file."""

    CACHE = 1.0     # seconds one status answer is reused (a page asks once per item)

    def __init__(self, cmd, where="settings", eq=False, status=("--status",), setw=("--set",), prefix="",
                 live="applied by the app at once"):
        self.cmd, self.where, self.eq = cmd, where, eq
        self.status_args, self.set_args = list(status), list(setw)
        self.prefix, self.live = prefix, live
        self._at, self._data, self._err = 0.0, None, None
        import threading
        self._lock = threading.RLock()

    @property
    def shown(self):
        return self.cmd.shown

    def status(self, fresh=False):
        """The whole --status answer (a dict). Raises store.Missing with the reason."""
        import json
        import time
        with self._lock:                 # the search index builds pages in a worker thread: one answer at a time,
            now = time.monotonic()       # and the cache is never seen half written (it gave None, 2026-11-20)
            if not fresh and now - self._at < self.CACHE and (self._data is not None or self._err):
                if self._err:
                    raise store.Missing(self._err)
                return self._data
            try:
                argv = self.cmd()
                rc, out, err = store.run_split(argv + self.status_args, timeout=5)
                try:
                    data = json.loads(out)
                except ValueError:
                    data = None
                if not isinstance(data, dict):
                    line = (err or out).strip().splitlines()
                    raise store.Missing("%s %s gave no answer (%s)" % (self.shown, " ".join(self.status_args),
                                                                       line[-1] if line else "exit code %s" % rc))
            except store.Missing as e:
                self._at, self._data, self._err = time.monotonic(), None, str(e)
                raise
            self._at, self._data, self._err = time.monotonic(), data, None
            return data

    def settings(self):
        """The app's settings from --status; {} when the answer has none (missing key, null, not an object): a page
        then shows each row's own "no value" line instead of crashing."""
        d = self.status()
        if not isinstance(d, dict):
            return {}
        s = d.get(self.where) if self.where else d
        return s if isinstance(s, dict) else {}

    def get(self, *keys):
        s = self.settings()
        dotted = ".".join(keys)
        if isinstance(s, dict) and dotted in s:
            return s[dotted]
        v = dig(s, keys)
        if v is _MISSING:
            raise store.Missing("%s --status has no \"%s\"" % (self.shown, dotted))
        return v

    def running(self):
        try:
            return bool(self.status().get("running"))
        except store.Missing:
            return False

    def set(self, keys, value):
        key = ".".join(keys) if isinstance(keys, (tuple, list)) else keys
        try:
            argv = self.cmd()
        except store.Missing as e:
            raise SetError(str(e))
        val = as_text(value)
        try:
            old = as_text(self.get(key))
        except store.Missing:
            old = "?"
        rc, out, err = store.run_split(argv + self.set_args + (["%s=%s" % (key, val)] if self.eq else [key, val]),
                                       timeout=60)
        self._at = 0.0                                   # the next read asks the app again
        if rc != 0:
            line = (err or out).strip().splitlines()
            raise SetError(line[-1] if line else "%s refused the change (exit code %s)" % (self.shown, rc))
        store.log_change("%s %s" % (self.shown, key), old, val, " ".join(self.set_args))

    def stored(self, *keys):
        return "%s %s %s" % (self.shown, " ".join(self.set_args), ".".join(keys))

    def _kw(self, keys, kw):
        kw.setdefault("stored", self.stored(*keys))
        kw.setdefault("key", self.prefix + ".".join(keys))
        kw.setdefault("reload", self.live)
        return kw

    def toggle(self, label, *keys, **kw):
        from model import toggle
        return toggle(label, lambda: bool(self.get(*keys)), lambda v: self.set(keys, bool(v)), **self._kw(keys, kw))

    def choice(self, label, options, *keys, **kw):
        from model import choice
        return choice(label, options, self.getter(*keys), self.setter(*keys), **self._kw(keys, kw))

    def number(self, label, minmax, *keys, **kw):
        from model import number
        return number(label, self.getter(*keys), lambda v: self.set(keys, int(v)), minmax=minmax,
                      **self._kw(keys, kw))

    def text(self, label, *keys, **kw):
        from model import text
        return text(label, lambda: str(self.get(*keys)), self.setter(*keys), **self._kw(keys, kw))

    def names(self, label, *keys, **kw):
        """A list of plain names, typed as a, b, c."""
        from model import text
        norm = lambda s: ", ".join(x.strip() for x in s.split(",") if x.strip())
        return text(label, lambda: ", ".join(str(x) for x in (self.get(*keys) or [])),
                    lambda v: self.set(keys, [x.strip() for x in v.split(",") if x.strip()]), norm=norm,
                    **self._kw(keys, kw))

    def getter(self, *keys):
        return lambda: self.get(*keys)

    def setter(self, *keys):
        return lambda v: self.set(keys, v)

    def list_spec(self, key, **kw):
        """A model.ListSpec of one of the app's list keys: read from --status, the whole list written
        with --set KEY '<JSON list>' (the app checks it and applies it)."""
        from model import ListSpec
        kw.setdefault("stored", self.stored(key))
        kw.setdefault("reload", self.live)
        return ListSpec(lambda: list(self.get(key) or []), lambda v: self.set(key, list(v)), **kw)

    def state(self):
        """'Running' / 'Not running' line for a page."""
        return lambda: "Running" if self.status().get("running") else "Not running"


def desktop_names(entry):
    """Name= of a launcher id, or the id itself."""
    import os
    for d in (store.data_home("applications"), "/usr/local/share/applications", "/usr/share/applications",
              "/var/lib/flatpak/exports/share/applications"):
        p = os.path.join(d, entry if entry.endswith(".desktop") else entry + ".desktop")
        try:
            with open(p, errors="replace") as f:
                in_main = False
                for line in f:
                    line = line.strip()
                    if line.startswith("["):
                        in_main = line == "[Desktop Entry]"
                    elif in_main and line.startswith("Name="):
                        return line[5:].strip()
        except OSError:
            continue
    return entry[:-8] if entry.endswith(".desktop") else entry


def launcher_id(text, suffix=True):
    """The id of an installed launcher from what was typed ("name" or "name.desktop"), with or
    without ".desktop" as the owning app keeps it. SetError when no such launcher is installed."""
    import os
    name = text.strip()
    name = name[:-8] if name.endswith(".desktop") else name
    if not name or "/" in name:
        raise SetError("Type the name of a launcher, e.g. firefox (its file is firefox.desktop).")
    for d in (store.data_home("applications"), "/usr/local/share/applications", "/usr/share/applications",
              "/var/lib/flatpak/exports/share/applications"):
        if os.path.isfile(os.path.join(d, name + ".desktop")):
            return name + ".desktop" if suffix else name
    raise SetError("No launcher named %s.desktop is installed." % name)


_ORIG_SPAWN = store.spawn


def open_url(url):
    """Open an external https:// URL safely via xdg-open. Refuses non-https URLs and never starts
    the real system xdg-open inside a test run (only a sandbox stand-in or a test-patched store.spawn)."""
    import os
    import netedit
    if not isinstance(url, str) or not url.startswith("https://"):
        raise SetError("only https:// links can be opened")
    exe = store.which("xdg-open")
    if not exe:
        raise SetError("xdg-open is not installed")
    if (os.environ.get("NFUA_SETTINGS_CALLS") or store.harness()) and not netedit.sandboxed(exe):
        if store.spawn is _ORIG_SPAWN:
            raise SetError("test run: the real xdg-open is never started")
    if not store.spawn([exe, url]):
        raise SetError("could not open %s" % url)
    return "Opened."


def launcher(*cmd, missing="is not installed", older=()):
    """Action that starts a program (first word looked up on PATH / ~/.local/bin; `older`: its old names)."""
    def go():
        exe = first_tool(cmd[0], *older)
        if not exe:
            raise SetError("%s %s" % (cmd[0], missing))
        if not store.spawn([exe] + list(cmd[1:])):
            raise SetError("could not start %s" % cmd[0])
        return "Opened."
    return go


def app_launcher(new, *args):
    """Action that starts another shell app by its NEW name through nfua_common.apps.run_args (old names
    are found during the rename waves)."""
    def go():
        import wire  # noqa: F401  (finds the library)
        from nfua_common import apps
        argv = apps.run_args(new, *args)
        if not argv:
            raise SetError("%s is not installed" % new)
        if not store.spawn(argv):
            raise SetError("could not start %s" % new)
        return "Opened."
    return go


def app_link(label, new, *args, title=None, **kw):
    """A link that starts another shell app through nfua_common.apps.run_args; greyed with
    "<title> (<new>) is not installed" while its command is missing."""
    from model import link
    import wire  # noqa: F401
    from nfua_common import apps
    if apps.run_args(new) is None:
        kw["readonly"] = "%s is not installed" % ("%s (%s)" % (title, new) if title else new)
    return link(label, app_launcher(new, *args), **kw)


def hook_installed(hook):
    """True when HOOK's backing command or script exists on this system."""
    try:
        hook.cmd()
        return True
    except store.Missing:
        return False


def not_installed_card(title, app_id, select=None, desc="", key=None):
    """One clean 'Not installed' card with an 'Install in App Installer' button instead of dead rows."""
    from model import custom

    install_args = ("--page", "extras", "--select", select) if select else ("--page", "extras")

    def factory(_win):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout
        import look

        card = QFrame()
        card.setObjectName("notInstalledCard")
        look.styled(card, "QFrame#notInstalledCard { background:%(s_card)s; border:1px solid %(s_popup_border)s; "
                          "border-radius:4px; }")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        heading = QLabel("Not installed")
        heading.setStyleSheet("font-size:16px; font-weight:600; background:transparent;")
        lay.addWidget(heading)
        body = QLabel(desc or "%s is not installed on this computer." % title)
        body.setObjectName("dim")
        body.setWordWrap(True)
        body.setStyleSheet("background:transparent;")
        lay.addWidget(body)
        btn = QPushButton("Install in App Installer")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        msg = QLabel("")
        msg.setObjectName("err")
        msg.setWordWrap(True)
        msg.setStyleSheet("background:transparent;")
        msg.hide()
        lay.addWidget(msg)

        def _install():
            try:
                app_launcher("nfua-install", *install_args)()
            except SetError as e:
                msg.setText(str(e))
                msg.show()

        btn.clicked.connect(_install)
        return card

    return custom("Not installed", factory, key=key or ("not-installed." + app_id),
                  keywords="not installed install app installer " + title.lower())


def daemon_status(name, pattern):
    """'Running' / 'Not running' for a resident app, by its command line."""
    return "Running" if store.running(pattern) else "Not running"


def py_launcher(script, *args):
    """Action that starts a sister project's Python program (path given as a callable)."""
    def go():
        import os
        path = script()
        if not os.path.isfile(path):
            raise SetError("%s is not installed" % store.tilde(path))
        if not store.spawn(["/usr/bin/python3", path] + list(args)):
            raise SetError("could not start %s" % store.tilde(path))
        return "Opened."
    return go


def root(path):
    """A system file to READ (tests point NFUA_SETTINGS_ROOT at a fake tree)."""
    import os
    return os.environ.get("NFUA_SETTINGS_ROOT", "") + path


def read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        raise store.Missing("%s cannot be read (%s)" % (store.tilde(path), e.strerror or e))
