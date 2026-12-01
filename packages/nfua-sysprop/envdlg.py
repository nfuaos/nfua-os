"""Environment Variables (sysdm.cpl > Advanced > Environment Variables…), the New / Edit variable
dialog, a list editor for PATH-like values, and the view of where every variable of
the session comes from.

Nothing is written before OK. User variables: the user's environment.d files (backups first, no
password). System variables: /etc/environment through the root helper (red warning + polkit).
Names that can break the next sign-in need the typed name (session names, loader names: LD_*,
PYTHONPATH, BASH_ENV, GTK_MODULES, QT_PLUGIN_PATH and the like (spservice.LOADER_NAMES), a PATH without
/usr/bin and /bin, a system PATH with a folder in front of the system's own: spservice.path_prepends);
the helper checks the system ones again."""

import os
import pwd

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLineEdit, QListWidget,
                             QListWidgetItem, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

import envd
import envmodel
import sysbus
import ui
from nfua_common.qt import filedialog     # Browse: the shell's own dialog (portal), Qt's as fallback
from sysbus import sp

AFTER_SIGN_IN = "New values apply to programs started after you sign out and back in."
RISK_WORDS = {
    "session": ("%s is set by the sign-in itself (LightDM, systemd, your account).",
                "If it is wrong, the next sign-in may show no windows at all or lose your files' places."),
    "loader": ("%s makes programs load or run extra code first (a library, module, plugin or start-up script).",
               "Wrong code there can stop programs, sudo and the sign-in from starting, and it runs with the "
               "rights of every account that signs in."),
    "path": ("%s decides where every command is found.",
             "Without /usr/bin and /bin the sign-in, sudo and most commands are not found; a folder in front "
             "of the system's own (or a relative one) runs its programs instead of the real commands, also "
             "for root sign-ins."),
}


def user_name():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return os.environ.get("USER", "you")


def session_env():
    try:
        from nfua_common import scale
        e = scale.original_env()
        if e:
            return dict(e)
    except Exception:
        pass
    return dict(os.environ)


def etc_environment():
    return sysbus.real_path(envmodel.ETC_ENVIRONMENT)


# --------------------------------------------------------------------------- one variable
class EditVar(ui.Base):
    """New / Edit User / System Variable: name and value, Browse Directory… / Browse File…"""

    def __init__(self, look, parent, scope, name="", value="", new=True, taken=()):
        title = "%s %s Variable" % ("New" if new else "Edit", "User" if scope == "user" else "System")
        super().__init__(look, parent, title, "editVar",
                         (("dir", "Browse Directory..."), ("file", "Browse File..."), ("ok", "OK"), ("cancel", "Cancel")))
        self.scope = scope
        self.taken = set(taken)
        px = look.px
        grid = QVBoxLayout()
        row1 = QHBoxLayout()
        self.name = QLineEdit(name)
        row1.addWidget(ui.buddy(ui.label("Variable &name:"), self.name))
        self.name.setObjectName("varName")
        self.name.setMinimumWidth(px(300))
        row1.addWidget(self.name, 1)
        row2 = QHBoxLayout()
        self.value = QLineEdit(value)
        row2.addWidget(ui.buddy(ui.label("Variable &value:"), self.value))
        self.value.setObjectName("varValue")
        row2.addWidget(self.value, 1)
        w = max(ui.label("Variable &name:").sizeHint().width(), ui.label("Variable &value:").sizeHint().width())
        for r in (row1, row2):
            r.itemAt(0).widget().setFixedWidth(w + px(8))
            grid.addLayout(r)
        self.bl.addLayout(grid)
        hint = ("Use ${NAME} (or %NAME%) for another variable's value; $$ for a dollar sign." if scope == "user"
                else "A system variable is read by the sign-in as it is: no $, quotes or backslashes.")
        self.hint = ui.label(hint, "dim", wrap=True)
        self.bl.addWidget(self.hint)
        self.problem = ui.label("", "warnText", wrap=True)
        self.problem.setObjectName("warnText")
        self.bl.addWidget(self.problem)
        self.strip.buttons["ok"].clicked.connect(self.ok)
        self.strip.buttons["dir"].clicked.connect(lambda: self.browse(True))
        self.strip.buttons["file"].clicked.connect(lambda: self.browse(False))
        self.name.textChanged.connect(self.check)
        self.value.textChanged.connect(self.check)
        (self.value if name else self.name).setFocus()
        self.check()

    def result_value(self):
        v = self.value.text()
        return envd.percent_to_template(v) if self.scope == "user" else v

    def problems(self):
        n = self.name.text().strip()
        v = self.result_value()
        if not n or not v:
            return ""
        if not envd.name_ok(n):
            return "A variable name has letters, digits and _ only, and does not start with a digit."
        if n in self.taken:
            return "%s already exists: use Edit." % n
        if self.scope == "system":
            try:
                sp.check_system_value(n, v)
            except sp.Invalid as e:
                return str(e)
        return ""

    def check(self, *_):
        p = self.problems()
        self.problem.setText(p)
        self.problem.setVisible(bool(p))
        self.strip.buttons["ok"].setEnabled(bool(self.name.text().strip() and self.result_value()) and not p)

    def browse(self, folder):
        start = self.value.text() if os.path.exists(self.value.text()) else envd.home()
        where = start if os.path.isdir(start) else os.path.dirname(start)     # a file's value: its folder
        if folder:
            p = filedialog.folder(self, "Browse For Folder", folder=where)
        else:
            p = filedialog.open(self, "Browse For File", folder=where)
        if p:
            self.value.setText(p)

    def ok(self):
        if not self.problems():
            self.accept()


# --------------------------------------------------------------------------- list editor
class ListEdit(ui.Base):
    """The "Edit environment variable" list: New, Edit, Browse…, Delete, Move Up / Down,
    Edit text…; the existing value (${PATH} in a user Path) is one greyed row that moves too."""

    def __init__(self, look, parent, scope, name, template, session=None, extra_before=()):
        super().__init__(look, parent, "Edit environment variable", "listEdit")
        self.scope = scope
        self.var = name
        self.marker = "${%s}" % name
        self.session = session or {}
        px = look.px
        row = QHBoxLayout()
        row.setSpacing(px(8))
        self.list = QListWidget()
        self.list.setObjectName("entries")
        self.list.setMinimumSize(px(330), px(300))
        self.list.itemChanged.connect(lambda *_: self.sync())
        self.list.currentRowChanged.connect(lambda *_: self.sync())
        self.list.itemDoubleClicked.connect(lambda *_: self.edit())
        row.addWidget(self.list, 1)
        col = QVBoxLayout()
        col.setSpacing(px(6))
        self.btn = {}
        for key, text in (("new", "&New"), ("edit", "&Edit"), ("browse", "&Browse..."), ("delete", "&Delete"),
                          (None, None), ("up", "Move &Up"), ("down", "Move D&own"), (None, None),
                          ("text", "Edit &text...")):
            if key is None:
                col.addSpacing(px(14))
                continue
            b = ui.button(look, text, "btn_" + key, width=88)
            col.addWidget(b)
            self.btn[key] = b
        col.addStretch(1)
        row.addLayout(col)
        self.bl.addLayout(row, 1)
        self.note = ui.label("", "dim", wrap=True)
        self.bl.addWidget(self.note)
        self.btn["new"].clicked.connect(self.new)
        self.btn["edit"].clicked.connect(self.edit)
        self.btn["browse"].clicked.connect(self.browse)
        self.btn["delete"].clicked.connect(self.delete)
        self.btn["up"].clicked.connect(lambda: self.move(-1))
        self.btn["down"].clicked.connect(lambda: self.move(1))
        self.btn["text"].clicked.connect(self.edit_text)
        self.strip.buttons["ok"].clicked.connect(self.accept)
        self.fill(template)

    def parts(self, template):
        out = []
        for p in template.split(":"):
            if p in ("${%s}" % self.var, "$%s" % self.var):
                out.append(self.marker)
            elif p:
                out.append(p)
        if self.scope == "user" and self.var == "PATH" and self.marker not in out:
            out.insert(0, self.marker)
        return out

    def _item(self, text):
        it = QListWidgetItem()
        self._set(it, text)
        return it

    def _set(self, it, text):
        it.setData(Qt.ItemDataRole.UserRole, text)
        if text == self.marker:
            n = len([p for p in self.session.get(self.var, "").split(":") if p])
            it.setText("%s   (system + sign-in: %d folders)" % (text, n))
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            f = QFont(it.font())
            f.setItalic(True)
            it.setFont(f)
            it.setForeground(self.palette().color(self.palette().ColorGroup.Disabled, self.palette().ColorRole.Text))
            it.setToolTip("Your folders above this row come before it, the ones below come after it.")
            return
        it.setText(text)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable)
        exp = os.path.expanduser(envd.expand(text, {}, self.session))
        missing = not os.path.isdir(exp)
        f = QFont(it.font())
        f.setItalic(missing)
        it.setFont(f)
        it.setToolTip("This folder does not exist (it is kept in the list)" if missing else exp)

    def fill(self, template):
        self.list.blockSignals(True)
        self.list.clear()
        for p in self.parts(template):
            self.list.addItem(self._item(p))
        self.list.blockSignals(False)
        if self.list.count():
            self.list.setCurrentRow(0)
        self.sync()

    def entries(self):
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            out.append(self.marker if it.data(Qt.ItemDataRole.UserRole) == self.marker else it.text().strip())
        return out

    def template(self):
        return ":".join(e for e in self.entries() if e)

    def value_now(self):
        return envd.expand(self.template(), {}, self.session)

    def sync(self):
        r = self.list.currentRow()
        it = self.list.currentItem()
        is_marker = it is not None and it.data(Qt.ItemDataRole.UserRole) == self.marker
        self.btn["edit"].setEnabled(it is not None and not is_marker)
        self.btn["delete"].setEnabled(it is not None and not is_marker)
        self.btn["browse"].setEnabled(True)
        self.btn["up"].setEnabled(r > 0)
        self.btn["down"].setEnabled(0 <= r < self.list.count() - 1)
        for i in range(self.list.count()):
            x = self.list.item(i)
            if x.data(Qt.ItemDataRole.UserRole) != self.marker and x.text() != x.data(Qt.ItemDataRole.UserRole):
                self.list.blockSignals(True)
                self._set(x, x.text().strip())
                self.list.blockSignals(False)
        if self.scope == "user" and self.var == "PATH":
            self.note.setText("Folders below the greyed row are searched after the system's.")
        elif self.scope == "system" and self.var == "PATH":
            bad = [e for e in sp.ESSENTIAL_PATH if e not in [x.rstrip("/") or "/" for x in self.entries()]]
            self.note.setText(("Missing: %s. Without them the sign-in, sudo and most commands are not found."
                               % ", ".join(bad)) if bad else "")
        self.strip.buttons["ok"].setEnabled(bool(self.template()))

    def new(self):
        it = self._item("")
        r = self.list.currentRow()
        self.list.insertItem(r + 1 if r >= 0 else self.list.count(), it)
        self.list.setCurrentItem(it)
        self.list.editItem(it)

    def edit(self):
        it = self.list.currentItem()
        if it is not None and it.data(Qt.ItemDataRole.UserRole) != self.marker:
            self.list.editItem(it)

    def browse(self):
        it = self.list.currentItem()
        start = envd.home()
        if it is not None and os.path.isdir(it.text()):
            start = it.text()
        p = filedialog.folder(self, "Browse For Folder", folder=start)
        if not p:
            return
        if it is None or it.data(Qt.ItemDataRole.UserRole) == self.marker:
            it = self._item(p)
            self.list.addItem(it)
            self.list.setCurrentItem(it)
        else:
            self._set(it, p)
        self.sync()

    def delete(self):
        r = self.list.currentRow()
        it = self.list.currentItem()
        if it is None or it.data(Qt.ItemDataRole.UserRole) == self.marker:
            return
        self.list.takeItem(r)
        self.sync()

    def move(self, d):
        r = self.list.currentRow()
        if r < 0 or not 0 <= r + d < self.list.count():
            return
        it = self.list.takeItem(r)
        self.list.insertItem(r + d, it)
        self.list.setCurrentRow(r + d)
        self.sync()

    def edit_text(self):
        d = EditVar(self.look, self, self.scope, self.var, self.template(), new=False)
        d.name.setReadOnly(True)
        if d.exec():
            self.fill(d.result_value())


# --------------------------------------------------------------------------- where it comes from
class Sources(ui.Base):
    def __init__(self, look, parent, env):
        super().__init__(look, parent, "Variables of this session", "sources", (("close", "Close"),))
        self.bl.addWidget(ui.label("Every variable programs started from the desktop get now, and the files or "
                                   "programs that set it. Greyed in the lists = set by the sign-in or another app.",
                                   wrap=True))
        t = QTreeWidget()
        t.setObjectName("sourcesTable")
        t.setColumnCount(3)
        t.setHeaderLabels(["Variable", "Value", "Comes from"])
        t.setRootIsDecorated(False)
        t.setUniformRowHeights(True)
        t.setMinimumSize(look.px(700), look.px(380))
        src = envmodel.sources(env)
        for name in sorted(env, key=str.upper):
            it = QTreeWidgetItem([name, env[name], "; ".join(src.get(name, []))])
            it.setToolTip(1, env[name])
            it.setToolTip(2, "\n".join(src.get(name, [])))
            t.addTopLevelItem(it)
        t.setColumnWidth(0, look.px(190))
        t.setColumnWidth(1, look.px(260))
        self.table = t
        self.bl.addWidget(t, 1)
        self.strip.buttons["close"].clicked.connect(self.accept)
        self.strip.buttons["close"].setDefault(True)


# --------------------------------------------------------------------------- the dialog
class EnvVars(ui.Base):
    def __init__(self, look, parent, app):
        super().__init__(look, parent, "Environment Variables", "envvars")
        self.app = app
        px = look.px
        self.session = session_env()
        self.gate = sysbus.gate()
        self.helper = app.helper
        self.helper_ok = self.helper.installed()
        self.result_text = None
        if self.gate:
            box = QWidget()
            box.setObjectName("noteBox")
            bl = QHBoxLayout(box)
            bl.setContentsMargins(px(8), px(6), px(8), px(6))
            bl.addWidget(ui.label(self.gate, "gateNote", wrap=True), 1)
            self.bl.addWidget(box)
        g, lay = ui.group(look, "&User variables for %s" % ui.amp(user_name()))
        self.user_table = self._table("userTable")
        lay.addWidget(self.user_table)
        self.user_btn = self._buttons(lay, "user")
        self.bl.addWidget(g, 1)
        g, lay = ui.group(look, "&System variables")
        self.sys_table = self._table("systemTable")
        lay.addWidget(self.sys_table)
        self.sys_btn = self._buttons(lay, "system")
        self.bl.addWidget(g, 1)
        self.note = ui.label(AFTER_SIGN_IN, "dim", wrap=True)
        self.bl.addWidget(self.note)
        self.extra_note = ui.label("", "dim", wrap=True)
        self.bl.addWidget(self.extra_note)
        link = ui.link_button("Where does each variable come from?", "btn_sources")
        link.clicked.connect(self.show_sources)
        self.bl.addWidget(link, 0, Qt.AlignmentFlag.AlignLeft)
        self.strip.buttons["ok"].clicked.connect(self.ok)
        self.setMinimumWidth(px(620))
        self.load()

    def _table(self, name):
        t = QTreeWidget()
        t.setObjectName(name)
        t.setColumnCount(2)
        t.setHeaderLabels(["Variable", "Value"])
        t.setRootIsDecorated(False)
        t.setUniformRowHeights(True)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.header().setStretchLastSection(True)
        t.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        t.setColumnWidth(0, self.look.px(205))
        t.setMinimumHeight(self.look.px(150))
        t.itemSelectionChanged.connect(self.sync)
        t.itemDoubleClicked.connect(lambda *_: self.edit(name == "userTable" and "user" or "system"))
        return t

    def _buttons(self, lay, scope):
        row = QHBoxLayout()
        row.addStretch(1)
        out = {}
        shield = scope == "system"
        for key, text in (("new", "N&ew..." if scope == "system" else "&New..."),
                          ("edit", "Ed&it..." if scope == "system" else "&Edit..."),
                          ("delete", "De&lete" if scope == "system" else "&Delete")):
            b = ui.button(self.look, text, "btn_%s_%s" % (scope, key), shield=shield)
            row.addWidget(b)
            out[key] = b
        out["new"].clicked.connect(lambda: self.new(scope))
        out["edit"].clicked.connect(lambda: self.edit(scope))
        out["delete"].clicked.connect(lambda: self.delete(scope))
        lay.addLayout(row)
        return out

    # ---- data
    def load(self):
        self.user0 = {r["name"]: r for r in envmodel.user_rows(self.session)}
        self.sys0 = {r["name"]: r for r in envmodel.system_rows(self.session, environment=etc_environment())}
        self.user = {k: dict(v) for k, v in self.user0.items()}
        self.sys = {k: dict(v) for k, v in self.sys0.items()}
        self.base = sp.sha256_file(etc_environment())
        others = sorted(os.path.basename(r["path"]) for r in self.user0.values()
                        if r["editable"] and not envd.is_own(r["path"]))
        try:
            import signin
            all_on = signin.settings().get("import_all", True) is not False
        except Exception:
            all_on = True
        if others and all_on:
            self.extra_note.setText("At the next sign-in your own files (%s) also reach programs started from the "
                                    "desktop, not only services." % ", ".join(sorted(set(others))))
        self.extra_note.setVisible(bool(self.extra_note.text()))
        self.fill()

    def fill(self):
        for table, rows in ((self.user_table, self.user), (self.sys_table, self.sys)):
            sel = table.currentItem().text(0) if table.currentItem() else None
            table.clear()
            for name in sorted(rows, key=str.upper):
                r = rows[name]
                it = QTreeWidgetItem([name, r["template"]])
                tip = r.get("why") or ("%s\nNext sign-in: %s" % (r.get("source") or r.get("path", ""), r["value"]))
                if r.get("note"):
                    tip += "\n" + r["note"]
                it.setToolTip(0, tip)
                it.setToolTip(1, tip)
                if not r["editable"]:
                    it.setDisabled(True)
                table.addTopLevelItem(it)
                if name == sel:
                    table.setCurrentItem(it)
        self.sync()

    def rows(self, scope):
        return self.user if scope == "user" else self.sys

    def table(self, scope):
        return self.user_table if scope == "user" else self.sys_table

    def current(self, scope):
        it = self.table(scope).currentItem()
        if it is None:
            return None
        return self.rows(scope).get(it.text(0))

    def system_reason(self):
        if self.gate:
            return self.gate
        if not self.helper_ok:
            return sysbus.INSTALL_HINT
        return None

    def sync(self):
        for scope, btns in (("user", self.user_btn), ("system", self.sys_btn)):
            reason = self.gate if scope == "user" else self.system_reason()
            r = self.current(scope)
            ui.gate(btns["new"], reason)
            for k in ("edit", "delete"):
                if reason:
                    ui.gate(btns[k], reason)
                elif r is None:
                    btns[k].setEnabled(False)
                    btns[k].setToolTip("")
                elif not r["editable"]:
                    btns[k].setEnabled(False)
                    btns[k].setToolTip(r.get("why", ""))
                else:
                    ui.gate(btns[k], None)

    # ---- edits (kept until OK)
    def new(self, scope):
        rows = self.rows(scope)
        taken = [n for n, r in rows.items() if r["editable"] or scope == "user"]
        d = EditVar(self.look, self, scope, taken=taken)
        self.app.dialogs.append(d)
        if d.exec():
            name, value = d.name.text().strip(), d.result_value()
            self._put(scope, name, value, None)
        self.app.dialogs.remove(d)

    def edit(self, scope):
        r = self.current(scope)
        if r is None or not r["editable"] or (self.gate if scope == "user" else self.system_reason()):
            return
        if envmodel.is_list(r["name"], r["template"]):
            d = ListEdit(self.look, self, scope, r["name"], r["template"], session=self.session)
            self.app.dialogs.append(d)
            if d.exec():
                self._put(scope, r["name"], d.template(), r)
            self.app.dialogs.remove(d)
            return
        taken = [n for n, x in self.rows(scope).items() if n != r["name"] and (x["editable"] or scope == "user")]
        d = EditVar(self.look, self, scope, r["name"], r["template"], new=False, taken=taken)
        self.app.dialogs.append(d)
        if d.exec():
            name, value = d.name.text().strip(), d.result_value()
            if name != r["name"]:
                self.rows(scope).pop(r["name"], None)
            self._put(scope, name, value, r)
        self.app.dialogs.remove(d)

    def _put(self, scope, name, template, old):
        rows = self.rows(scope)
        path = old["path"] if old and old.get("editable") else (rows[name]["path"] if name in rows and
                                                               rows[name].get("editable") else None)
        if scope == "user":
            path = path or envd.own_path()
        else:
            path = etc_environment()
        value = envd.expand(template, {}, self.session) if scope == "user" else template
        rows[name] = dict(name=name, template=template, value=value, path=path, scope=scope,
                          source=old.get("source", "") if old else "", editable=True, why="", shadowed=[])
        self.fill()
        for i in range(self.table(scope).topLevelItemCount()):
            if self.table(scope).topLevelItem(i).text(0) == name:
                self.table(scope).setCurrentItem(self.table(scope).topLevelItem(i))

    def delete(self, scope):
        r = self.current(scope)
        if r is None or not r["editable"]:
            return
        self.rows(scope).pop(r["name"], None)
        self.fill()

    # ---- OK
    def changes(self):
        """(user changes {name: template or None}, system set {name: value}, system remove [names])."""
        uc = {}
        for n in set(self.user0) | set(self.user):
            a, b = self.user0.get(n), self.user.get(n)
            if b is None and a is not None and a["editable"]:
                uc[n] = None
            elif b is not None and b["editable"] and (a is None or a["template"] != b["template"] or not a["editable"]):
                uc[n] = b["template"]
        sset, srem = {}, []
        for n in set(self.sys0) | set(self.sys):
            a, b = self.sys0.get(n), self.sys.get(n)
            if b is None and a is not None and a["editable"]:
                srem.append(n)
            elif b is not None and b["editable"] and (a is None or a["template"] != b["template"] or not a["editable"]):
                sset[n] = b["template"]
        return uc, sset, sorted(srem)

    def plan(self):
        uc, sset, srem = self.changes()
        plan = envmodel.Plan()
        for n, t in uc.items():
            old = self.user0.get(n)
            if t is None:
                plan.remove_user(n, (old.get("shadowed") or []) + [old["path"]])
            else:
                plan.set_user(n, t, path=self.user[n]["path"])
        for n, v in sset.items():
            plan.set_system(n, v)
        for n in srem:
            plan.remove_system(n)
        return plan, uc, sset, srem

    def risky(self, uc, sset, srem):
        out = []
        for n, t in uc.items():
            r = sp.risk(n, None if t is None else envd.expand(t, {}, self.session))
            if r:
                out.append(("user", n, r))
        for n, v in sset.items():
            r = sp.risk(n, v, system=True)          # a system PATH folder in front of /usr/bin is risky too
            if r:
                out.append(("system", n, r))
        for n in srem:
            r = sp.risk(n, None)
            if r:
                out.append(("system", n, r))
        return out

    def recovery(self, scope, name):
        if scope == "user":
            return "rm ~/.config/environment.d/%s   (or put back a copy from ~/.local/share/nfua/sysprop/backups/)" \
                   % os.path.basename(envd.own_path())
        return ("/usr/bin/sudo /usr/bin/cp /var/lib/nfua-sysprop/backups/environment/<newest>/environment "
                "/etc/environment   (or: sudo nano /etc/environment)")

    def ok(self):
        plan, uc, sset, srem = self.plan()
        if plan.empty():
            self.accept()
            return
        confirmed = []
        for scope, name, kind in self.risky(uc, sset, srem):
            a, b = RISK_WORDS[kind]
            where = ("your user variables (%s)" % ("only systemd services get it: programs started from the "
                                                   "desktop keep the session's own value" if kind == "session"
                                                   else "every program you start")
                     if scope == "user" else "/etc/environment: every account, sudo and ssh sign-ins")
            w = ui.Warning(self.look, self, "Environment Variables", "Changing %s can break the next sign-in" % name,
                           (a % name) + " " + b, points=["Where: " + where, "It takes effect at the next sign-in."],
                           typed=name, recovery=self.recovery(scope, name), go="Change it", name="riskWarning")
            self.app.dialogs.append(w)
            ok = w.exec()
            self.app.dialogs.remove(w)
            if not ok:
                return
            if scope == "system":
                confirmed.append(name)
        if sset or srem:
            if not confirmed:
                names = sorted(list(sset) + list(srem))
                w = ui.Warning(self.look, self, "Environment Variables", "Change the system environment variables?",
                               "System variables are in /etc/environment: every account on this PC gets them at "
                               "sign-in, and so do sudo and ssh sign-ins (system services keep their own).",
                               points=["Variables: " + ", ".join(names),
                                       "A copy of the file is kept first (/var/lib/nfua-sysprop/backups).",
                                       "You are asked for your password next."],
                               go="Change", name="systemWarning")
                self.app.dialogs.append(w)
                ok = w.exec()
                self.app.dialogs.remove(w)
                if not ok:
                    return
            self.busy(True)
            ui.Job(lambda: self.helper.set_system_env(plan.sys_set, plan.sys_remove, confirmed, self.base),
                   lambda r, e: self.system_done(plan, r, e), "system-env", owner=self)
            return
        self.write_user(plan)

    def busy(self, on):
        for b in list(self.strip.buttons.values()) + list(self.user_btn.values()) + list(self.sys_btn.values()):
            b.setEnabled(not on)
        self.note.setText("Waiting for your permission..." if on else AFTER_SIGN_IN)
        if not on:
            self.sync()

    def system_done(self, plan, r, e):
        self.busy(False)
        if e is not None:
            kind = getattr(e, "kind", "Failed")
            if kind == "Dismissed":
                self.note.setText("Nothing was changed: the password window was closed.")
                return
            text = getattr(e, "message", str(e))
            if kind == "Changed":
                self.load()
            self.app.message("Environment Variables", "The system variables were not changed.\n\n" + text,
                             "error" if kind in ("Failed", "Invalid", "Bus") else "warning", parent=self)
            return
        self.result_text = r
        self.write_user(plan)

    def write_user(self, plan):
        ch = plan.user_changes()
        try:
            envmodel.fence(ch)
            envmodel.write_user(ch)
        except OSError as e:
            self.app.message("Environment Variables", "Your user variables were not saved:\n\n%s" % e, "error",
                             parent=self)
            return
        self.app.log_change("environment", sorted(set(n for n in self.changes()[0])), sorted(plan.sys_set),
                            plan.sys_remove)
        self.accept()

    def show_sources(self):
        d = Sources(self.look, self, self.session)
        self.app.dialogs.append(d)
        d.exec()
        self.app.dialogs.remove(d)
