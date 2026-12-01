"""Calculator: Standard, Scientific, Programmer, Currency and Converter modes (PyQt6)."""

import json
import os
import sys
import threading
import time
from fractions import Fraction

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import (QApplication, QGridLayout, QHBoxLayout, QLineEdit, QMenu, QStackedWidget,
                             QVBoxLayout, QWidget)

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import wire  # noqa: F401  (finds the shared library)
from nfua_common import cli, config, fmt, instance, scale, theme
from nfua_common.qt import leave, widgets
from nfua_common.qt import mode as qmode
from nfua_common.qt import winstate as qws
from nfua_common.qt.instance import QtLineServer

import appicon
import engine as E
import scientific as SC
import currency as CUR


def loc(text):
    """Machine text ('1,234.5', engine form) in the Region's number format (nfua_common.fmt):
    the region's digit-group and decimal characters. Copy and the engine keep the machine form."""
    r = fmt.current()
    if r.decimal == "." and r.group == ",":
        return text
    return text.translate(str.maketrans({",": r.group, ".": r.decimal}))


def loc_dec(text):
    """Programmer DEC: only the group character follows the region (no fractions there)."""
    r = fmt.current()
    return text if r.group == "," else text.replace(",", r.group)


def parse_pasted(text):
    """A pasted number in machine form ('1234.5', '1,234.5') or the region's ('1 234,5')."""
    r = fmt.current()
    t = text.strip().replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    if r.group and r.group != ".":
        t = t.replace(r.group, "")
    if r.decimal != "." and r.decimal in t:
        if r.decimal == "," and "." in t:
            if t.rfind(",") < t.rfind("."):
                t = t.replace(",", "")
            else:
                t = t.replace(".", "").replace(",", ".")
        elif r.decimal == "," and t.count(",") > 1:
            t = t.replace(",", "")
        else:
            t = t.replace(".", "") if r.group == "." else t
            t = t.replace(r.decimal, ".")
    return E.parse_number(t)
import hooks
import ui
from ui import KeyButton, Display, ItemList, Popup, Shade, px, font

HERE = os.path.dirname(os.path.realpath(__file__))
config_path = hooks.config_file


def load_settings():
    """The settings file as a dict; {} when it is missing or broken (then defaults are used and
    the broken file is replaced at the next save, as before)."""
    return config.read(config_path())


def leaves(d, prefix=""):
    """{"programmer.word": "QWORD", ...}: nested settings as dotted keys, so a save names only
    the leaves that changed (an outside change of a sibling key stays)."""
    out = {}
    for k, v in d.items():
        if isinstance(v, dict) and v and k in ("programmer", "units"):
            out.update(leaves(v, prefix + k + "."))
        else:
            out[prefix + k] = v
    return out


def save_settings(d, since=None):
    """Write what changed since `since` (the baseline: what the file held, plus this window's
    own values for keys the file did not have) into the file; every other key stays as the file
    has it now, so a value changed from outside while the calculator runs is never put back.
    A file that is not readable JSON is replaced by the whole state (the old policy)."""
    now = leaves(d)
    old = leaves(since) if since is not None else {}
    changes = {k: v for k, v in now.items() if since is None or old.get(k, _NONE) != v}
    try:
        if config.read_checked(config_path())[1]:
            raise ValueError("broken")         # replaced even when nothing changed
        if changes:
            config.merge_write(config_path(), changes)
    except ValueError:
        try:
            config.atomic_write(config_path(), d)
        except OSError:
            pass
    except OSError:
        pass


_NONE = object()


# ------------------------------------------------------------------ keyboard

# X keycodes (evdev) of the US layout: lets letter and symbol keys work in the Ukrainian layout
SCAN = {24: "q", 25: "w", 26: "e", 27: "r", 28: "t", 29: "y", 30: "u", 31: "i", 32: "o", 33: "p",
        38: "a", 39: "s", 40: "d", 41: "f", 42: "g", 43: "h", 44: "j", 45: "k", 46: "l",
        52: "z", 53: "x", 54: "c", 55: "v", 56: "b", 57: "n", 58: "m"}
SCAN_SYM = {10: "1!", 11: "2@", 12: "3#", 13: "4$", 14: "5%", 15: "6^", 16: "7&", 17: "8*", 18: "9(",
            19: "0)", 20: "-_", 21: "=+", 49: "`~", 51: "\\|", 59: ",<", 60: ".>", 61: "/?"}


class Key:
    """What a key event means, independent of the keyboard layout."""

    def __init__(self, ev):
        m = ev.modifiers()
        self.ctrl = bool(m & Qt.KeyboardModifier.ControlModifier)
        self.alt = bool(m & Qt.KeyboardModifier.AltModifier)
        self.shift = bool(m & Qt.KeyboardModifier.ShiftModifier)
        self.code = ev.key()
        t = ev.text()
        self.text = t if len(t) == 1 and 32 <= ord(t) < 127 else ""
        sc = ev.nativeScanCode()
        k = self.code
        if Qt.Key.Key_A.value <= k <= Qt.Key.Key_Z.value:
            self.letter = chr(k).lower()
        else:
            self.letter = SCAN.get(sc, "")
        sym = SCAN_SYM.get(sc)
        self.scan_char = (sym[1] if self.shift else sym[0]) if sym else ""
        if self.letter and not self.scan_char:
            self.scan_char = self.letter
        self.digit_key = ""
        if Qt.Key.Key_0.value <= k <= Qt.Key.Key_9.value:
            self.digit_key = chr(k)
        elif 10 <= sc <= 19:
            self.digit_key = "1234567890"[sc - 10]

    def chars(self):
        """Candidate characters, the typed one first, then the US-layout one."""
        out = []
        if self.text:
            out.append(self.text)
        if self.scan_char and self.scan_char not in out:
            out.append(self.scan_char)
        return out

    def is_(self, *keys):
        return self.code in [k.value for k in keys]


# ------------------------------------------------------------------ pages

class Page(QWidget):
    title = ""
    has_history = False
    can_dock = False

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.buttons = {}

    def key(self, name, text="", kind="op", icon=None, ratio=0.36, maxpx=None):
        b = KeyButton(text, kind, name, icon, ratio, maxpx)
        b.clicked.connect(lambda _=False, n=name: self.act(n))
        self.buttons[name] = b
        return b

    def grid(self, rows, kinds, labels, ratios=None):
        g = QGridLayout()
        g.setSpacing(px(2))
        g.setContentsMargins(px(2), 0, px(2), px(2))
        for r, row in enumerate(rows):
            for c, name in enumerate(row):
                if not name:
                    continue
                lab = labels.get(name, name)
                icon = None
                if lab.startswith("icon:"):
                    icon, lab = lab[5:], ""
                ratio = (ratios or {}).get(name, 0.36 if len(lab) <= 1 else 0.30)
                b = self.key(name, lab, kinds(name), icon, ratio, maxpx=40 if len(lab) <= 1 else 30)
                g.addWidget(b, r, c)
            g.setRowStretch(r, 1)
        for c in range(len(rows[0])):
            g.setColumnStretch(c, 1)
        return g

    def press(self, name):
        """Keyboard: flash the button and act."""
        b = self.buttons.get(name)
        if b is not None:
            if not b.isEnabled():
                return True
            b.flash()
        self.act(name)
        return True

    def overlay_top(self):
        return 0

    def min_size(self):
        return QSize(px(320), px(500))


DIGIT_LABELS = {str(i): str(i) for i in range(10)}


class StandardPage(Page):
    title = "Standard"
    has_history = True
    can_dock = True

    def __init__(self, win):
        super().__init__(win)
        self.calc = E.StandardCalc()
        self.memory = self.calc.memory
        self.history = self.calc.history
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.display = Display(46, 14)
        self.display.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.display.customContextMenuRequested.connect(lambda pt: self.win.copy_menu(self.display, pt))
        v.addWidget(self.display, 3)
        self.memrow = QWidget()
        h = QHBoxLayout(self.memrow)
        h.setContentsMargins(px(2), 0, px(2), px(2))
        h.setSpacing(px(2))
        for name, lab in (("mc", "MC"), ("mr", "MR"), ("mplus", "M+"), ("mminus", "M−"), ("ms", "MS"),
                          ("mlist", "M˅")):
            b = self.key(name, lab, "flat", ratio=0.42, maxpx=14)
            h.addWidget(b, 1)
        self.memrow.setFixedHeight(px(34))
        v.addWidget(self.memrow)
        labels = dict(DIGIT_LABELS, pct="%", ce="CE", clr="C", bs="icon:backspace", recip="1/x", sqr="x²",
                      sqrt="²√x", div=E.DIVIDE, mul=E.TIMES, sub=E.MINUS, add="+", neg="±",
                      point=".", eq="=")
        rows = [["pct", "ce", "clr", "bs"],
                ["recip", "sqr", "sqrt", "div"],
                ["7", "8", "9", "mul"],
                ["4", "5", "6", "sub"],
                ["1", "2", "3", "add"],
                ["neg", "0", "point", "eq"]]
        num = set("0123456789") | {"neg", "point"}
        self.keypad = QWidget()
        g = self.grid(rows, lambda n: "num" if n in num else "eq" if n == "eq" else "op", labels,
                      {"recip": 0.30, "sqr": 0.32, "sqrt": 0.32, "pct": 0.32, "ce": 0.28, "clr": 0.30})
        self.keypad.setLayout(g)
        v.addWidget(self.keypad, 10)
        self.memory.listeners.append(self.refresh)

    def overlay_top(self):
        return self.memrow.y()

    def set_compact(self, on):
        self.memrow.setVisible(not on)

    ACTIONS = {"add": "+", "sub": "-", "mul": "*", "div": "/"}

    def act(self, name):
        c = self.calc
        if name.isdigit():
            c.digit(name)
        elif name == "point":
            c.point()
        elif name in self.ACTIONS:
            c.operator(self.ACTIONS[name])
        elif name == "eq":
            c.equals()
        elif name == "pct":
            c.percent()
        elif name == "ce":
            c.clear_entry()
        elif name == "clr":
            c.clear()
        elif name == "bs":
            c.backspace()
        elif name == "neg":
            c.negate()
        elif name in ("sqrt", "sqr", "recip"):
            c.apply_unary(name)
        elif name == "ms":
            c.mem_store()
        elif name == "mplus":
            c.mem_add(1)
        elif name == "mminus":
            c.mem_add(-1)
        elif name == "mr":
            c.mem_recall()
        elif name == "mc":
            c.memory.clear()
        elif name == "mlist":
            self.win.show_panel("memory")
        self.refresh()

    def refresh(self):
        c = self.calc
        self.display.set_texts(loc(c.display) if c.error is None else c.display, loc(c.expression))
        err = c.error is not None
        for n in ("pct", "recip", "sqr", "sqrt", "div", "mul", "sub", "add", "neg", "point", "ms", "mplus",
                  "mminus"):
            self.buttons[n].setEnabled(not err)
        has_mem = bool(c.memory.items)
        for n in ("mc", "mr"):
            self.buttons[n].setEnabled(has_mem and not err)
        self.buttons["mlist"].setEnabled(has_mem and not self.win.docked())

    def key_action(self, k):
        if k.ctrl and not k.alt:
            return {"m": "ms", "r": "mr", "p": "mplus", "q": "mminus", "l": "mc"}.get(k.letter)
        if k.alt:
            return None
        if k.is_(Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return "eq"
        if k.is_(Qt.Key.Key_Backspace):
            return "bs"
        if k.is_(Qt.Key.Key_Delete):
            return "ce"
        if k.is_(Qt.Key.Key_Escape):
            return "clr"
        if k.is_(Qt.Key.Key_F9):
            return "neg"
        for ch in k.chars():
            if ch.isdigit():
                return ch
            a = {".": "point", ",": "point", "+": "add", "-": "sub", "*": "mul", "/": "div", "=": "eq",
                 "%": "pct", "@": "sqrt", "q": "sqr", "Q": "sqr", "r": "recip", "R": "recip"}.get(ch)
            if a:
                return a
        return None

    def copy_text(self):
        c = self.calc
        if c.error:
            return c.error
        if c.entry is not None:
            return c.entry
        return E.fmt_number(c.value, group=False)

    def paste(self, text):
        v = parse_pasted(text)
        if v is None:
            return False
        self.calc.set_value(v)
        self.refresh()
        return True


# ---- programmer

class BaseRows(QWidget):
    """HEX / DEC / OCT / BIN values at once; click picks the active base. A BIN value that does
    not fit the width is shown on two lines (the row gets taller), as in the classic calculator."""

    ORDER = ("HEX", "DEC", "OCT", "BIN")

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.row_h = px(26)
        self.bin_lines = 1
        self.setFixedHeight(self.row_h * 4 + px(6))
        self.setMouseTracking(True)
        self.hover = -1

    def row_rect(self, i):
        h = self.row_h * (self.bin_lines if i == 3 else 1)
        return QRect(0, px(3) + i * self.row_h, self.width(), h)

    def value_rect(self, r):
        return QRect(r.left() + px(60), r.top(), r.width() - px(70), r.height())

    def relayout(self):
        calc = self.page.calc
        txt = "" if calc.error else calc.in_base("BIN")
        avail = self.width() - px(70)
        lines = 2 if ui.text_width(txt, int(ui.quantize(10 * ui.S))) > avail else 1
        if lines != self.bin_lines:
            self.bin_lines = lines
            self.setFixedHeight(self.row_h * (3 + lines) + px(6))
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.relayout()

    def row_at(self, pt):
        for i in range(4):
            if self.row_rect(i).contains(pt):
                return i
        return -1

    def mouseMoveEvent(self, e):
        h = self.row_at(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mouseReleaseEvent(self, e):
        i = self.row_at(e.position().toPoint())
        if i >= 0:
            self.page.set_base(self.ORDER[i])

    def texts(self):
        """What each row shows: (base, font size, text) — text may hold one line break."""
        calc = self.page.calc
        out = []
        for i, b in enumerate(self.ORDER):
            txt = "" if calc.error else calc.in_base(b)
            if b == "DEC":
                txt = loc_dec(txt)
            vr = self.value_rect(self.row_rect(i))
            if i == 3 and self.bin_lines == 2:
                size, txt = ui.wrap_fit(txt, vr.width(), vr.height(), 15 * ui.S, 10 * ui.S)
            else:
                size = ui.fit_size(txt, vr.width(), 15 * ui.S, 7 * ui.S)
            out.append((b, size, txt))
        return out

    def paintEvent(self, e):
        p = QPainter(self)
        calc = self.page.calc
        for i, (b, size, txt) in enumerate(self.texts()):
            r = self.row_rect(i)
            active = calc.base == b
            if i == self.hover:
                p.fillRect(r, QColor(ui.FLAT_HOVER))
            if active:
                p.fillRect(QRect(r.left() + px(4), r.top() + px(5), px(3), r.height() - px(10)), QColor(ui.ACCENT))
            p.setFont(font(13 * ui.S, bold=active))
            p.setPen(QColor(ui.TEXT if active else ui.DIM))
            p.drawText(QRect(r.left() + px(14), r.top(), px(44), self.row_h),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), b)
            p.setFont(font(size))
            p.setPen(QColor(ui.TEXT))
            p.drawText(self.value_rect(r), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), txt)
        p.end()


class BitPad(QWidget):
    """Bit-toggling keypad: 64 bits in four rows of 16, groups of 4 with bit numbers."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.hover = -1
        self.setMouseTracking(True)

    def bit_rect(self, i):
        w, h = self.width(), self.height()
        row = 3 - i // 16
        col = 15 - i % 16
        group = col // 4
        gap = max(px(10), w // 24)
        cell = (w - px(16) - 3 * gap) // 16
        x0 = (w - (16 * cell + 3 * gap)) // 2
        rh = self.row_height()
        y0 = max(0, (h - 4 * rh) // 2)          # a tall pad keeps its rows together, centred
        x = x0 + col * cell + group * gap
        return QRect(x, y0 + row * rh + px(6), cell, max(px(16), min(rh // 2, px(36))))

    def row_height(self):
        return min(self.height() // 4, px(80))

    def bit_at(self, pos):
        for i in range(64):
            if self.bit_rect(i).contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, e):
        h = self.bit_at(e.position().toPoint())
        if h != self.hover:
            self.hover = h
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mouseReleaseEvent(self, e):
        i = self.bit_at(e.position().toPoint())
        if i >= 0 and i < self.page.calc.bits:
            self.page.toggle_bit(i)

    def paintEvent(self, e):
        p = QPainter(self)
        calc = self.page.calc
        u = E.to_unsigned(calc.value, calc.bits)
        fb = font(ui.quantize(min(self.row_height() * 0.32, 20 * ui.S)))
        fl = font(ui.quantize(min(self.row_height() * 0.2, 11 * ui.S)))
        for i in range(64):
            r = self.bit_rect(i)
            enabled = i < calc.bits
            if i == self.hover and enabled:
                p.fillRect(r, QColor(ui.FLAT_HOVER))
            p.setFont(fb)
            on = (u >> i) & 1 if enabled else 0
            p.setPen(QColor(ui.TEXT if enabled else ui.DISABLED))
            p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), "1" if on else "0")
            if i % 4 == 0:
                p.setFont(fl)
                p.setPen(QColor(ui.DIM if enabled else ui.DISABLED))
                lr = QRect(r.right() - px(30) + 1, r.bottom() + px(1), px(30), px(16))
                p.drawText(lr, int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop), str(i))
        p.end()


WORD_ORDER = ("QWORD", "DWORD", "WORD", "BYTE")
BITWISE = ("AND", "OR", "NOT", "NAND", "NOR", "XOR")
SHIFT_KEYS = (("arithmetic", "Arithmetic\nshift"), ("logical", "Logical\nshift"),
              ("rotate", "Rotate\ncircular"), ("rotate_carry", "Rotate\nthrough carry"))
# Programmer layouts: minimum page width (logical px) of each; "auto" picks the widest that fits
PROG_LAYOUTS = ("auto", "narrow", "wide", "bits")
PROG_LAYOUT_MIN = {"narrow": 340, "wide": 560, "bits": 960}
PROG_MIN_H = 520
PROG_LAYOUT_LABELS = (("auto", "Automatic (by width)"), ("narrow", "Narrow (compact)"),
                      ("wide", "Wide: bitwise and shift keys"), ("bits", "Wide with bit keypad"))
SHIFT_LABELS = (("arithmetic", "Arithmetic shift"), ("logical", "Logical shift"),
                ("rotate", "Rotate circular shift"), ("rotate_carry", "Rotate through carry circular shift"))


class RadioRow(KeyButton):
    def __init__(self, text, name, checked):
        super().__init__(text, "flat", name, ratio=0.4, maxpx=14)
        self.checked = checked
        self.align = Qt.AlignmentFlag.AlignLeft

    def paintEvent(self, e):
        p = QPainter(self)
        bg, fg = self.colors()
        if bg:
            p.fillRect(self.rect(), QColor(bg))
        d = px(14)
        cr = QRect(px(10), (self.height() - d) // 2, d, d)
        p.setPen(QPen(QColor(fg), max(1, int(ui.S))))
        p.drawEllipse(cr)
        if self.checked:
            p.setBrush(QColor(fg))
            p.drawEllipse(cr.adjusted(px(4), px(4), -px(4), -px(4)))
        p.setFont(font(14 * ui.S))
        p.drawText(self.rect().adjusted(px(34), 0, 0, 0),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.text())
        p.end()


class ProgrammerPage(Page):
    title = "Programmer"
    can_dock = True

    def __init__(self, win):
        super().__init__(win)
        self.calc = E.ProgrammerCalc()
        self.memory = self.calc.memory
        self.history = self.calc.history
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.display = Display(42, 14)
        self.display.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.display.customContextMenuRequested.connect(lambda pt: self.win.copy_menu(self.display, pt))
        v.addWidget(self.display, 2)
        self.bases = BaseRows(self)
        v.addWidget(self.bases)
        # tool row: keypads, word size (cycle button, or all four in the wide layouts), memory
        self.tool = QWidget()
        h = QHBoxLayout(self.tool)
        h.setContentsMargins(px(2), 0, px(2), 0)
        h.setSpacing(px(2))
        h.addWidget(self.key("keypad_full", "", "flat", icon="keypad"), 1)
        h.addWidget(self.key("keypad_bits", "", "flat", icon="bits"), 1)
        h.addWidget(self.key("word", "QWORD", "flat", ratio=0.42, maxpx=14), 2)
        for wd in WORD_ORDER:
            h.addWidget(self.key("wsel_" + wd, wd, "flat", ratio=0.42, maxpx=14), 2)
        h.addWidget(self.key("ms", "MS", "flat", ratio=0.42, maxpx=14), 1)
        h.addWidget(self.key("mlist", "M˅", "flat", ratio=0.42, maxpx=14), 1)
        self.tool.setFixedHeight(px(34))
        v.addWidget(self.tool)
        self.tool2 = QWidget()
        h2 = QHBoxLayout(self.tool2)
        h2.setContentsMargins(px(2), 0, px(2), px(2))
        h2.setSpacing(px(2))
        for name, lab in (("bitwise", "Bitwise"), ("bitshift", "Bit shift")):
            b = DropButton(lab, name, "bitwise" if name == "bitwise" else "bitshift")
            b.clicked.connect(lambda _=False, n=name: self.act(n))
            self.buttons[name] = b
            h2.addWidget(b)
        h2.addStretch(1)
        self.tool2.setFixedHeight(px(36))
        v.addWidget(self.tool2)
        self.tool_bottom = self.tool2
        # keys: one grid of 12 half rows, so the shift-mode column (4 keys of 1.5 rows) lines up
        # with the 6 keypad rows; the wide layouts put bitwise and shift keys in front of it
        self.padrow = QWidget()
        ph = QHBoxLayout(self.padrow)
        ph.setContentsMargins(0, 0, 0, 0)
        ph.setSpacing(px(2))
        self.keypad = QWidget()
        self.kgrid = QGridLayout(self.keypad)
        self.kgrid.setSpacing(px(2))
        self.kgrid.setContentsMargins(px(2), 0, px(2), px(2))
        labels = dict(DIGIT_LABELS, A="A", B="B", C="C", D="D", E="E", F="F", lsh="<<", rsh=">>", clr="C",
                      bs="icon:backspace", lpar="(", rpar=")", mod="%", div=E.DIVIDE, mul=E.TIMES, sub=E.MINUS,
                      add="+", neg="±", point=".", eq="=")
        self.rows = [["A", "lsh", "rsh", "clr", "bs"],
                     ["B", "lpar", "rpar", "mod", "div"],
                     ["C", "7", "8", "9", "mul"],
                     ["D", "4", "5", "6", "sub"],
                     ["E", "1", "2", "3", "add"],
                     ["F", "neg", "0", "point", "eq"]]
        num = set("0123456789ABCDEF") | {"neg", "point"}
        ratios = {"lsh": 0.30, "rsh": 0.30, "clr": 0.30}
        for row in self.rows:
            for name in row:
                lab = labels.get(name, name)
                icon = None
                if lab.startswith("icon:"):
                    icon, lab = lab[5:], ""
                kind = "num" if name in num else "eq" if name == "eq" else "op"
                self.key(name, lab, kind, icon, ratios.get(name, 0.36 if len(lab) <= 1 else 0.30),
                         maxpx=40 if len(lab) <= 1 else 30)
        self.ops = [self.key(n, n, "op", ratio=0.30, maxpx=16) for n in BITWISE]
        for b in self.ops:
            b.fit_ref = "NAND"
        self.shifts = []
        for mode, lab in SHIFT_KEYS:
            b = KeyButton(lab, "op", "shift_" + mode, ratio=0.26, maxpx=14)
            b.fit_ref = "Rotate\nthrough carry"
            b.clicked.connect(lambda _=False, m=mode: self.set_shift(m))
            self.buttons["shift_" + mode] = b
            self.shifts.append(b)
        ph.addWidget(self.keypad, 7)
        self.bitpad = BitPad(self)
        ph.addWidget(self.bitpad, 6)
        v.addWidget(self.padrow, 10)
        self.memory.listeners.append(self.refresh)
        self.popup = None
        self.pad_index = 0          # narrow/wide: 0 = number keys, 1 = bit keypad
        self.layout_pref = "auto"   # auto, narrow, wide, bits
        self.cur_layout = None
        self.fixed = dict(self.buttons)
        self.set_layout("narrow")

    # ---- layouts
    def min_width(self, layout):
        return px(PROG_LAYOUT_MIN[layout])

    def min_size(self):
        lay = "narrow" if self.layout_pref == "auto" else self.layout_pref
        return QSize(self.min_width(lay), px(PROG_MIN_H))

    def auto_layout(self, width):
        lay = "narrow"
        for name in ("wide", "bits"):
            if width >= self.min_width(name):
                lay = name
        return lay

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.layout_pref == "auto":
            lay = self.auto_layout(self.width())
            if lay != self.cur_layout:
                self.set_layout(lay)

    def set_layout_pref(self, pref):
        if pref not in PROG_LAYOUTS:
            return
        self.layout_pref = pref
        self.set_layout(self.auto_layout(self.width()) if pref == "auto" else pref)
        if self.win.mode == "programmer":
            self.win.apply_min_size()
        self.win.state_changed()

    def set_layout(self, lay):
        g = self.kgrid
        for b in [self.buttons[n] for row in self.rows for n in row] + self.ops + self.shifts:
            g.removeWidget(b)
        wide = lay != "narrow"
        off = 2 if wide else 0
        for r, row in enumerate(self.rows):
            for c, name in enumerate(row):
                g.addWidget(self.buttons[name], 2 * r, c + off, 2, 1)
        for i, b in enumerate(self.ops):
            b.setVisible(wide)
            if wide:
                g.addWidget(b, 2 * i, 0, 2, 1)
        for i, b in enumerate(self.shifts):
            b.setVisible(wide)
            if wide:
                g.addWidget(b, 3 * i, 1, 3, 1)
        for c in range(7):
            g.setColumnStretch(c, 1 if (wide or c < 5) else 0)
        for r in range(12):
            g.setRowStretch(r, 1)
        self.cur_layout = lay
        self.buttons["word"].setVisible(not wide)
        for wd in WORD_ORDER:
            self.buttons["wsel_" + wd].setVisible(wide)
        for n in ("keypad_full", "keypad_bits"):
            self.buttons[n].setVisible(lay != "bits")
        self.tool2.setVisible(not wide)
        if self.popup is not None:
            self.popup.close()
        self.show_pads()
        self.refresh()

    def show_pads(self):
        both = self.cur_layout == "bits"
        self.keypad.setVisible(both or self.pad_index == 0)
        self.bitpad.setVisible(both or self.pad_index == 1)

    def open_layouts(self, anchor):
        pop = self._popup_at(anchor, px(300), px(len(PROG_LAYOUT_LABELS) * 40 + 8))
        v = QVBoxLayout(pop)
        v.setContentsMargins(px(4), px(4), px(4), px(4))
        v.setSpacing(0)
        for pref, lab in PROG_LAYOUT_LABELS:
            b = RadioRow(lab, "layout_" + pref, self.layout_pref == pref)
            b.clicked.connect(lambda _=False, p=pref: (self.popup and self.popup.close(), self.set_layout_pref(p)))
            self.register_popup_button(pop, "layout_" + pref, b)
            v.addWidget(b)
        pop.show()

    def overlay_top(self):
        return self.bases.y() + self.bases.height()

    def set_base(self, b):
        self.calc.set_base(b)
        self.refresh()
        self.win.state_changed()

    def set_word(self, w):
        self.calc.set_word(w)
        self.refresh()
        self.win.state_changed()

    def set_shift(self, mode):
        self.calc.shift_mode = mode
        self.calc.carry = 0
        self.refresh()
        self.win.state_changed()

    def toggle_bit(self, i):
        self.calc.toggle_bit(i)
        self.refresh()

    OPS = {"add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "MOD", "AND": "AND", "OR": "OR",
           "XOR": "XOR", "NAND": "NAND", "NOR": "NOR"}

    def act(self, name):
        c = self.calc
        if len(name) == 1 and name in "0123456789ABCDEF":
            c.digit(name)
        elif name in self.OPS:
            c.operator(self.OPS[name])
        elif name in ("lsh", "rsh"):
            if c.shift_mode in ("rotate", "rotate_carry"):
                c.rotate(name == "lsh")
            else:
                c.operator("LSH" if name == "lsh" else "RSH")
        elif name == "NOT":
            c.bit_not()
        elif name == "neg":
            c.negate()
        elif name == "lpar":
            c.open_paren()
        elif name == "rpar":
            c.close_paren()
        elif name == "eq":
            c.equals()
        elif name == "clr":
            if c.entering:
                c.clear_entry()
            else:
                c.clear()
        elif name == "ce":
            c.clear_entry()
        elif name == "clear":
            c.clear()
        elif name == "bs":
            c.backspace()
        elif name == "keypad_full":
            self.pad_index = 0
            self.show_pads()
        elif name == "keypad_bits":
            self.pad_index = 1
            self.show_pads()
        elif name == "word":
            self.set_word(WORD_ORDER[(WORD_ORDER.index(c.word) + 1) % 4])
        elif name.startswith("wsel_"):
            self.set_word(name[5:])
        elif name == "ms":
            c.mem_store()
        elif name == "mlist":
            self.win.show_panel("memory")
        elif name == "bitwise":
            self.open_bitwise()
        elif name == "bitshift":
            self.open_bitshift()
        self.refresh()

    def _popup_at(self, anchor, w, h):
        if self.popup is not None:
            self.popup.close()
        pop = Popup(self)
        pt = anchor.mapToGlobal(QPoint(0, anchor.height()))
        pop.setGeometry(pt.x(), pt.y(), w, h)
        self.popup = pop
        pop.names = []

        def gone(*_):
            if self.popup is pop:
                self.popup = None
            for n, b in pop.names:
                if self.buttons.get(n) is b:
                    if n in self.fixed:
                        self.buttons[n] = self.fixed[n]
                    else:
                        del self.buttons[n]
        pop.destroyed.connect(gone)
        return pop

    def register_popup_button(self, pop, name, b):
        """Popup keys are reachable under their name while the popup is open (keyboard flash,
        tests); the permanent key of the wide layout comes back when it closes."""
        pop.names.append((name, b))
        self.buttons[name] = b

    def open_bitwise(self):
        pop = self._popup_at(self.buttons["bitwise"], px(300), px(100))
        g = QGridLayout(pop)
        g.setContentsMargins(px(4), px(4), px(4), px(4))
        g.setSpacing(px(2))
        for i, name in enumerate(BITWISE):
            b = KeyButton(name, "op", name, ratio=0.36, maxpx=15)
            b.clicked.connect(lambda _=False, n=name: (self.popup and self.popup.close(), self.act(n)))
            self.register_popup_button(pop, name, b)
            g.addWidget(b, i // 3, i % 3)
        pop.show()

    def open_bitshift(self):
        pop = self._popup_at(self.buttons["bitshift"], px(320), px(4 * 40 + 8))
        v = QVBoxLayout(pop)
        v.setContentsMargins(px(4), px(4), px(4), px(4))
        v.setSpacing(0)
        for mode, lab in SHIFT_LABELS:
            b = RadioRow(lab, "shift_" + mode, self.calc.shift_mode == mode)
            b.clicked.connect(lambda _=False, m=mode: (self.popup and self.popup.close(), self.set_shift(m)))
            self.register_popup_button(pop, "shift_" + mode, b)
            v.addWidget(b)
        pop.show()

    def refresh(self):
        c = self.calc
        self.display.set_texts(loc_dec(c.display) if c.radix == 10 and c.error is None else c.display,
                               c.expression)
        err = c.error is not None
        for d in "23456789ABCDEF":
            self.buttons[d].setEnabled(c.digit_allowed(d))
        self.buttons["point"].setEnabled(False)
        for n in ("lsh", "rsh", "lpar", "rpar", "mod", "div", "mul", "sub", "add", "neg", "ms", "bitwise",
                  "bitshift", "word") + BITWISE + tuple("wsel_" + wd for wd in WORD_ORDER):
            if n in self.buttons:
                self.buttons[n].setEnabled(not err)
        for b in self.shifts:
            b.checked_bar = b.key_name == "shift_" + c.shift_mode
        for wd in WORD_ORDER:
            self.buttons["wsel_" + wd].checked_bar = wd == c.word
        rot = c.shift_mode in ("rotate", "rotate_carry")
        self.buttons["lsh"].setText("RoL" if rot else "<<")
        self.buttons["rsh"].setText("RoR" if rot else ">>")
        self.buttons["clr"].setText("CE" if c.entering else "C")
        self.buttons["lpar"].setText("(" if not c.open_parens else "(%d" % c.open_parens)
        self.buttons["word"].setText(c.word)
        self.buttons["mlist"].setEnabled(bool(c.memory.items) and not self.win.docked())
        self.buttons["keypad_full"].checked_bar = self.pad_index == 0
        self.buttons["keypad_bits"].checked_bar = self.pad_index == 1
        for b in self.buttons.values():
            b.update()
        self.bases.relayout()
        self.bitpad.update()

    def key_action(self, k):
        if k.ctrl and not k.alt:
            return {"m": "ms"}.get(k.letter)
        if k.alt:
            return None
        F = Qt.Key
        fmap = {F.Key_F2: "w:DWORD", F.Key_F3: "w:WORD", F.Key_F4: "w:BYTE", F.Key_F12: "w:QWORD",
                F.Key_F5: "b:HEX", F.Key_F6: "b:DEC", F.Key_F7: "b:OCT", F.Key_F8: "b:BIN",
                F.Key_F9: "neg", F.Key_Return: "eq", F.Key_Enter: "eq", F.Key_Backspace: "bs",
                F.Key_Delete: "ce", F.Key_Escape: "clear"}
        for kk, a in fmap.items():
            if k.code == kk.value:
                return a
        for ch in k.chars():
            if ch.isdigit():
                return ch
            if ch.upper() in "ABCDEF" and len(ch) == 1 and ch.isalpha():
                return ch.upper()
            a = {"+": "add", "-": "sub", "*": "mul", "/": "div", "%": "mod", "=": "eq", "(": "lpar", ")": "rpar",
                 "&": "AND", "|": "OR", "^": "XOR", "~": "NOT", "<": "lsh", ">": "rsh"}.get(ch)
            if a:
                return a
        return None

    def press(self, name):
        if name.startswith("w:"):
            self.set_word(name[2:])
            return True
        if name.startswith("b:"):
            self.set_base(name[2:])
            return True
        return super().press(name)

    def copy_text(self):
        c = self.calc
        return c.error or E.fmt_base(c.value, c.radix, c.bits, group=False)

    def paste(self, text):
        v = self.calc.parse(text)
        if v is None:
            return False
        self.calc.set_value(v)
        self.refresh()
        return True


class DropButton(KeyButton):
    """'Bitwise ⌄' style button with an icon in front."""

    def __init__(self, text, name, icon):
        super().__init__(text, "flat", name, ratio=0.4, maxpx=14)
        self.lead_icon = icon

    def sizeHint(self):
        fm = QFontMetrics(font(14 * ui.S))
        return QSize(fm.horizontalAdvance(self.text()) + px(64), px(34))

    def paintEvent(self, e):
        p = QPainter(self)
        bg, fg = self.colors()
        if bg:
            p.fillRect(self.rect(), QColor(bg))
        h = self.height()
        ui.draw_icon(p, self.lead_icon, QRect(px(4), 0, px(24), h), fg)
        p.setFont(font(14 * ui.S))
        p.setPen(QColor(fg))
        tw = QFontMetrics(font(14 * ui.S)).horizontalAdvance(self.text())
        p.drawText(QRect(px(32), 0, tw + px(2), h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                   self.text())
        ui.draw_icon(p, "chevron", QRect(px(32) + tw + px(6), 0, px(16), h), fg)
        p.end()


# ---- scientific

SCI_2ND = {"sqr": ("x²", "cube", "x³"), "sqrt": ("²√x", "cbrt", "∛x"), "pow": ("xʸ", "root", "ʸ√x"),
           "exp10": ("10ˣ", "pow2", "2ˣ"), "log": ("log", "logb", "logᵧx"), "ln": ("ln", "powe", "eˣ")}
SCI_MIN = (340, 620)                   # logical px, as the classic calculator's smallest Scientific window
SUBSCRIPT = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
TRIG_LABEL = {"": "%s", "2nd": "%s⁻¹", "hyp": "%sh", "2ndhyp": "%sh⁻¹"}
FUNC_KEYS = (("abs", "|x|"), ("floor", "⌊x⌋"), ("ceil", "⌈x⌉"), ("rand", "rand"), ("dms", "→dms"),
             ("degrees", "→deg"))


class ScientificPage(Page):
    """Scientific mode: function grid with 2nd, Trigonometry and Function flyouts,
    DEG / RAD / GRAD, F-E, memory row; precedence and parentheses (scientific.ScientificCalc)."""
    title = "Scientific"
    has_history = True
    can_dock = True

    def __init__(self, win):
        super().__init__(win)
        self.calc = SC.ScientificCalc()
        self.memory = self.calc.memory
        self.history = self.calc.history
        self.second = False
        self.trig_second = False
        self.trig_hyp = False
        self.popup = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.display = Display(46, 14)
        self.display.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.display.customContextMenuRequested.connect(lambda pt: self.win.copy_menu(self.display, pt))
        v.addWidget(self.display, 3)
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(px(2), 0, px(2), 0)
        h.setSpacing(px(2))
        h.addWidget(self.key("angle", "DEG", "flat", ratio=0.42, maxpx=14), 1)
        h.addWidget(self.key("fe", "F-E", "flat", ratio=0.42, maxpx=14), 1)
        h.addStretch(4)
        row.setFixedHeight(px(34))
        v.addWidget(row)
        self.memrow = QWidget()
        h = QHBoxLayout(self.memrow)
        h.setContentsMargins(px(2), 0, px(2), px(2))
        h.setSpacing(px(2))
        for name, lab in (("mc", "MC"), ("mr", "MR"), ("mplus", "M+"), ("mminus", "M−"), ("ms", "MS"),
                          ("mlist", "M˅")):
            h.addWidget(self.key(name, lab, "flat", ratio=0.42, maxpx=14), 1)
        self.memrow.setFixedHeight(px(34))
        v.addWidget(self.memrow)
        tools = QWidget()
        h2 = QHBoxLayout(tools)
        h2.setContentsMargins(px(2), 0, px(2), px(2))
        h2.setSpacing(px(2))
        for name, lab, icon in (("trig", "Trigonometry", "trig"), ("func", "Function", "function")):
            b = DropButton(lab, name, icon)
            b.clicked.connect(lambda _=False, n=name: self.act(n))
            self.buttons[name] = b
            h2.addWidget(b)
        h2.addStretch(1)
        tools.setFixedHeight(px(36))
        v.addWidget(tools)
        labels = dict(DIGIT_LABELS, second="2nd", pi="π", e="e", clr="C", bs="icon:backspace",
                      sqr="x²", recip="1/x", abs="|x|", exp="exp", mod="mod", sqrt="²√x", lpar="(",
                      rpar=")", fact="n!", div=E.DIVIDE, pow="xʸ", mul=E.TIMES, exp10="10ˣ", sub=E.MINUS,
                      log="log", add="+", ln="ln", neg="±", point=".", eq="=")
        rows = [["second", "pi", "e", "clr", "bs"],
                ["sqr", "recip", "abs", "exp", "mod"],
                ["sqrt", "lpar", "rpar", "fact", "div"],
                ["pow", "7", "8", "9", "mul"],
                ["exp10", "4", "5", "6", "sub"],
                ["log", "1", "2", "3", "add"],
                ["ln", "neg", "0", "point", "eq"]]
        num = set("0123456789") | {"neg", "point"}
        self.keypad = QWidget()
        self.keypad.setLayout(self.grid(rows, lambda n: "num" if n in num else "eq" if n == "eq" else "op",
                                        labels, {"exp10": 0.30, "recip": 0.30}))
        v.addWidget(self.keypad, 10)
        self.fixed = dict(self.buttons)
        self.memory.listeners.append(self.refresh)

    _popup_at = ProgrammerPage._popup_at
    register_popup_button = ProgrammerPage.register_popup_button

    def min_size(self):
        return QSize(px(SCI_MIN[0]), px(SCI_MIN[1]))

    def overlay_top(self):
        return self.memrow.y()

    def set_compact(self, on):
        pass

    OPS = {"add": "+", "sub": "-", "mul": "*", "div": "/", "mod": "MOD", "pow": "POW", "root": "ROOT",
           "logb": "LOGB"}

    def act(self, name):
        c = self.calc
        if name in SCI_2ND and self.second:
            name = SCI_2ND[name][1]
            self.second = False
        if name.isdigit():
            c.digit(name)
        elif name == "point":
            c.point()
        elif name in self.OPS:
            c.operator(self.OPS[name])
        elif name == "eq":
            c.equals()
        elif name == "clr":
            if c.entering:
                c.clear_entry()
            else:
                c.clear()
        elif name == "ce":
            c.clear_entry()
        elif name == "clear":
            c.clear()
        elif name == "bs":
            c.backspace()
        elif name == "neg":
            c.negate()
        elif name == "exp":
            c.exp_key()
        elif name == "lpar":
            c.open_paren()
        elif name == "rpar":
            c.close_paren()
        elif name in ("pi", "e", "rand"):
            c.constant(name)
        elif name == "second":
            self.second = not self.second
        elif name == "angle":
            c.angle = SC.ANGLES[(SC.ANGLES.index(c.angle) + 1) % 3]
            self.win.state_changed()
        elif name in ("DEG", "RAD", "GRAD"):
            c.angle = name
            self.win.state_changed()
        elif name == "fe":
            c.fe = not c.fe
        elif name == "trig":
            self.open_trig()
        elif name == "func":
            self.open_func()
        elif name == "trig_2nd":
            self.trig_second = not self.trig_second
            self.open_trig()
        elif name == "trig_hyp":
            self.trig_hyp = not self.trig_hyp
            self.open_trig()
        elif name == "ms":
            c.mem_store()
        elif name == "mplus":
            c.mem_add(1)
        elif name == "mminus":
            c.mem_add(-1)
        elif name == "mr":
            c.mem_recall()
        elif name == "mc":
            c.memory.clear()
        elif name == "mlist":
            self.win.show_panel("memory")
        elif name in SC.UNARY_TEXT:
            c.apply(name)
        self.refresh()

    def trig_name(self, base):
        return ("a" if self.trig_second else "") + base + ("h" if self.trig_hyp else "")

    def open_trig(self):
        pop = self._popup_at(self.buttons["trig"], px(330), px(3 * 46 + 8))
        g = QGridLayout(pop)
        g.setContentsMargins(px(4), px(4), px(4), px(4))
        g.setSpacing(px(2))
        mode = ("2nd" if self.trig_second else "") + ("hyp" if self.trig_hyp else "")
        for i, (name, lab) in enumerate((("trig_2nd", "2nd"), ("trig_hyp", "hyp"))):
            b = KeyButton(lab, "op", name, ratio=0.32, maxpx=15)
            b.checked_bar = self.trig_second if name == "trig_2nd" else self.trig_hyp
            b.clicked.connect(lambda _=False, n=name: self.act(n))
            self.register_popup_button(pop, name, b)
            g.addWidget(b, 0, i)
        for i, base in enumerate(SC.TRIG):
            name = self.trig_name(base)
            b = KeyButton(TRIG_LABEL[mode] % base, "op", name, ratio=0.30, maxpx=15)
            b.clicked.connect(lambda _=False, n=name: (self.popup and self.popup.close(), self.act(n)))
            self.register_popup_button(pop, name, b)
            g.addWidget(b, 1 + i // 3, i % 3)
        pop.show()

    def open_func(self):
        pop = self._popup_at(self.buttons["func"], px(300), px(2 * 46 + 8))
        g = QGridLayout(pop)
        g.setContentsMargins(px(4), px(4), px(4), px(4))
        g.setSpacing(px(2))
        for i, (name, lab) in enumerate(FUNC_KEYS):
            b = KeyButton(lab, "op", "f_" + name, ratio=0.32, maxpx=15)
            b.clicked.connect(lambda _=False, n=name: (self.popup and self.popup.close(), self.act(n)))
            self.register_popup_button(pop, "f_" + name, b)
            g.addWidget(b, i // 3, i % 3)
        pop.show()

    def refresh(self):
        c = self.calc
        self.display.set_texts(loc(c.display) if c.error is None else c.display, loc(c.expression))
        err = c.error is not None
        for n in ("sqr", "recip", "abs", "exp", "mod", "sqrt", "lpar", "rpar", "fact", "div", "pow", "mul",
                  "exp10", "sub", "log", "add", "ln", "neg", "point", "ms", "mplus", "mminus", "trig", "func",
                  "second", "pi", "e"):
            self.buttons[n].setEnabled(not err)
        for base, (lab, _alt, lab2) in SCI_2ND.items():
            self.buttons[base].setText(lab2 if self.second else lab)
            self.buttons[base].update()
        self.buttons["second"].checked_bar = self.second
        self.buttons["fe"].checked_bar = c.fe
        self.buttons["angle"].setText(c.angle)
        n = c.open_parens
        self.buttons["lpar"].setText("(" + (str(n).translate(SUBSCRIPT) if n else ""))
        self.buttons["clr"].setText("CE" if c.entering else "C")
        has_mem = bool(c.memory.items)
        for k in ("mc", "mr"):
            self.buttons[k].setEnabled(has_mem and not err)
        self.buttons["mlist"].setEnabled(has_mem and not self.win.docked())
        for b in self.buttons.values():
            b.update()

    def key_action(self, k):
        """The classic Scientific keys (letters by position, so the Ukrainian layout works too)."""
        L = k.letter
        if k.ctrl and not k.alt:
            mem = {"m": "ms", "r": "mr", "p": "mplus", "q": "mminus", "l": "mc"}
            if L in mem and not k.shift:
                return mem[L]
            trig = {"s": "sin", "o": "cos", "t": "tan"}
            if L in trig:
                return ("a" if k.shift else "") + trig[L] + "h"
            return {"y": "root", "g": "exp10", "b": "cbrt"}.get(L)
        if k.alt:
            return None
        if k.is_(Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return "eq"
        if k.is_(Qt.Key.Key_Backspace):
            return "bs"
        if k.is_(Qt.Key.Key_Delete):
            return "ce"
        if k.is_(Qt.Key.Key_Escape):
            return "clear"
        if k.is_(Qt.Key.Key_F9):
            return "neg"
        if k.is_(Qt.Key.Key_F3):
            return "DEG"
        if k.is_(Qt.Key.Key_F4):
            return "RAD"
        if k.is_(Qt.Key.Key_F5):
            return "GRAD"
        if L in ("s", "o", "t") and k.shift:
            return "a" + {"s": "sin", "o": "cos", "t": "tan"}[L]
        if L == "n" and k.shift:
            return "powe"
        for ch in k.chars():
            if ch.isdigit():
                return ch
            a = {".": "point", ",": "point", "+": "add", "-": "sub", "*": "mul", "/": "div", "=": "eq",
                 "%": "mod", "@": "sqrt", "#": "cube", "q": "sqr", "r": "recip", "y": "pow", "^": "pow",
                 "!": "fact", "p": "pi", "e": "e", "x": "exp", "l": "log", "n": "ln", "s": "sin", "o": "cos",
                 "t": "tan", "(": "lpar", ")": "rpar", "|": "abs", "v": "fe"}.get(ch)
            if a:
                return a
        return None

    def press(self, name):
        if name in SC.UNARY_TEXT and name not in self.buttons:      # trig / functions: no flash
            self.act(name)
            return True
        return super().press(name)

    def copy_text(self):
        c = self.calc
        if c.error:
            return c.error
        if c.entry is not None and c.cur_text is None and not c.after_eq:
            return SC.entry_value_text(c.entry) if "e" in c.entry else c.entry
        return SC.fmt_sci_number(c.value, c.fe).replace(",", "")

    def paste(self, text):
        v = parse_pasted(text)
        if v is None:
            return False
        self.calc.set_value(v)
        self.refresh()
        return True


# ---- converter

class ValueField(QWidget):
    """A big converter value (input or result)."""

    def __init__(self, page, which):
        super().__init__()
        self.page = page
        self.which = which
        self.text = "0"
        self.active = which == 0
        self.setMinimumHeight(px(52))

    def set_text(self, t):
        if t != self.text:
            self.text = t
            self.update()

    def mouseReleaseEvent(self, e):
        if self.which == 1:
            self.page.act("swap")

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect().adjusted(px(16), 0, -px(16), 0)
        size = min(46 * ui.S, self.height() * 0.8)
        f = ui.fit_font(self.text, r.width(), size, 14 * ui.S, bold=self.active)
        p.setFont(f)
        p.setPen(QColor(ui.TEXT))
        p.drawText(r, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.text)
        p.end()


class UnitButton(KeyButton):
    def __init__(self, name):
        super().__init__("", "flat", name, ratio=0.4, maxpx=15)

    def sizeHint(self):
        fm = QFontMetrics(font(15 * ui.S))
        return QSize(fm.horizontalAdvance(self.text()) + px(44), px(34))

    def paintEvent(self, e):
        p = QPainter(self)
        bg, fg = self.colors()
        if bg:
            p.fillRect(self.rect(), QColor(bg))
        f = font(15 * ui.S)
        p.setFont(f)
        p.setPen(QColor(fg))
        tw = QFontMetrics(f).horizontalAdvance(self.text())
        p.drawText(QRect(px(8), 0, tw + px(2), self.height()),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.text())
        ui.draw_icon(p, "chevron", QRect(px(8) + tw + px(6), 0, px(16), self.height()), fg)
        p.end()


class ConverterPage(Page):
    """Unit converter; the header shows the category."""

    def __init__(self, win):
        super().__init__(win)
        self.state = E.ConverterState("Length")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, px(4), 0, 0)
        v.setSpacing(0)
        self.fields = [ValueField(self, 0), ValueField(self, 1)]
        self.units = [UnitButton("unit_src"), UnitButton("unit_dst")]
        for i in range(2):
            self.units[i].clicked.connect(lambda _=False, w=i: self.open_units(w))
            self.buttons[self.units[i].key_name] = self.units[i]
            row = QHBoxLayout()
            row.setContentsMargins(px(8), 0, px(8), 0)
            row.addWidget(self.units[i])
            row.addStretch(1)
            if i == 0:
                row.addWidget(self.key("swap", "", "flat", icon="swap"))
                self.buttons["swap"].setFixedSize(px(40), px(34))
            v.addWidget(self.fields[i], 2)
            v.addLayout(row)
            v.addSpacing(px(10))
        self.fields[0].setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.fields[0].customContextMenuRequested.connect(lambda pt: self.win.copy_menu(self.fields[0], pt))
        labels = dict(DIGIT_LABELS, ce="CE", bs="icon:backspace", neg="±", point=".")
        rows = [["", "ce", "bs"],
                ["7", "8", "9"],
                ["4", "5", "6"],
                ["1", "2", "3"],
                ["neg", "0", "point"]]
        self.keypad = QWidget()
        g = self.grid(rows, lambda n: "op" if n in ("ce", "bs") else "num", labels, {"ce": 0.28})
        self.keypad.setLayout(g)
        v.addWidget(self.keypad, 8)
        self.popup = None

    @property
    def title(self):
        return self.state.category

    def set_category(self, cat):
        self.state.set_category(cat)
        self.refresh()

    def act(self, name):
        s = self.state
        if name.isdigit():
            s.digit(name)
        elif name == "point":
            s.point()
        elif name == "bs":
            s.backspace()
        elif name == "ce":
            s.clear_entry()
        elif name == "neg":
            s.negate()
        elif name == "swap":
            s.swap()
            self.win.state_changed()
        self.refresh()

    def open_units(self, which):
        names = E.unit_names(self.state.category)
        current = self.state.units[self.state.category][which]
        if self.popup is not None:
            self.popup.close()
        pop = Popup(self)
        anchor = self.units[which]
        row_h = px(36)
        h = min(len(names), 10) * row_h + px(8)
        w = max(px(240), min(self.width() - px(16), px(320)))
        top = anchor.mapToGlobal(QPoint(0, 0))
        idx = names.index(current)
        win_top = self.mapToGlobal(QPoint(0, 0)).y()
        y = max(win_top, top.y() - min(idx, 4) * row_h)
        pop.setGeometry(top.x(), y, w, h)

        def paint(p, i, r, hover, mouse, parts):
            if hover:
                p.fillRect(r, QColor(ui.PANEL_HOVER))
            if names[i] == current:
                p.fillRect(QRect(r.left() + px(4), r.top() + px(8), px(3), r.height() - px(16)), QColor(ui.ACCENT))
            p.setFont(font(15 * ui.S))
            p.setPen(QColor(ui.TEXT))
            p.drawText(r.adjusted(px(16), 0, -px(8), 0),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), names[i])

        lst = ItemList(paint, lambda i: row_h, lambda: len(names), "PANEL")
        lay = QVBoxLayout(pop)
        lay.setContentsMargins(px(1), px(4), px(1), px(4))
        lay.addWidget(lst)

        def chosen(i, _part):
            if which == 0:
                self.state.set_units(src=names[i])
            else:
                self.state.set_units(dst=names[i])
            pop.close()
            self.refresh()
            self.win.state_changed()
        lst.canvas.clicked.connect(chosen)
        self.popup = pop
        self.unit_list = lst
        pop.destroyed.connect(lambda *_: setattr(self, "popup", None))
        pop.show()
        lst.relayout()
        lst.verticalScrollBar().setValue(max(0, idx - 4) * row_h)

    def refresh(self):
        s = self.state
        self.fields[0].set_text(loc(s.input_text))
        self.fields[1].set_text(loc(s.output_text))
        self.units[0].setText(s.src)
        self.units[1].setText(s.dst)
        for u in self.units:
            u.updateGeometry()
            u.update()
        self.buttons["neg"].setEnabled(s.negative_allowed)
        self.buttons["neg"].setText("±" if s.negative_allowed else "")

    def key_action(self, k):
        if k.ctrl or k.alt:
            return None
        if k.is_(Qt.Key.Key_Backspace):
            return "bs"
        if k.is_(Qt.Key.Key_Delete, Qt.Key.Key_Escape):
            return "ce"
        if k.is_(Qt.Key.Key_F9):
            return "neg"
        for ch in k.chars():
            if ch.isdigit():
                return ch
            if ch in ".,":
                return "point"
        return None

    def copy_text(self):
        return self.state.entry

    def paste(self, text):
        v = parse_pasted(text)
        if v is None or (v < 0 and not self.state.negative_allowed):
            return False
        self.state.set_value(v)
        self.refresh()
        return True


# ---- currency

class LinkButton(KeyButton):
    """'Update rates': accent text, underlined on hover."""

    def __init__(self, text, name):
        super().__init__(text, "flat", name, ratio=0.4, maxpx=14)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(QFontMetrics(font(14 * ui.S)).horizontalAdvance(self.text()) + px(4), px(26))

    def paintEvent(self, e):
        p = QPainter(self)
        f = QFont(font(14 * ui.S))
        f.setUnderline(self.underMouse() and self.isEnabled())
        p.setFont(f)
        p.setPen(QColor(ui.ACCENT_LIGHT if self.isEnabled() else ui.DISABLED))
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.text())
        p.end()


class InfoLine(QWidget):
    """One line of small text (rate, updated, error)."""

    def __init__(self, dim=True, lines=1):
        super().__init__()
        self.text = ""
        self.dim = dim
        self.lines = lines
        self.setFixedHeight(px(22))

    def set_text(self, t):
        if t != self.text:
            self.text = t
            n = 1
            if self.lines > 1 and t and self.width() > 0:
                br = QFontMetrics(font(13 * ui.S)).boundingRect(QRect(0, 0, self.width(), 10000),
                                                                 int(Qt.TextFlag.TextWordWrap), t)
                n = min(self.lines, max(1, -(-br.height() // QFontMetrics(font(13 * ui.S)).height())))
            self.setFixedHeight(px(22) * n)
            self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.lines > 1 and e.oldSize().width() != e.size().width():
            t, self.text = self.text, None
            self.set_text(t)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setFont(font(13 * ui.S))
        p.setPen(QColor(ui.DIM if self.dim else ui.TEXT))
        p.drawText(self.rect(), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter |
                                    Qt.TextFlag.TextWordWrap), self.text or "")
        p.end()


class CurrencyPage(Page):
    """Currency converter: NBU rates (currency.py), cache, offline."""
    title = "Currency"

    def __init__(self, win):
        super().__init__(win)
        self.state = CUR.CurrencyState()
        self.state.set_rates(CUR.load_cache())
        self.job = None
        self.popup = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, px(4), 0, 0)
        v.setSpacing(0)
        self.fields = [ValueField(self, 0), ValueField(self, 1)]
        self.units = [UnitButton("cur_src"), UnitButton("cur_dst")]
        for i in range(2):
            self.units[i].clicked.connect(lambda _=False, w=i: self.open_picker(w))
            self.buttons[self.units[i].key_name] = self.units[i]
            row = QHBoxLayout()
            row.setContentsMargins(px(8), 0, px(8), 0)
            row.addWidget(self.units[i])
            row.addStretch(1)
            if i == 0:
                row.addWidget(self.key("swap", "", "flat", icon="swap"))
                self.buttons["swap"].setFixedSize(px(40), px(34))
            v.addWidget(self.fields[i], 2)
            v.addLayout(row)
            v.addSpacing(px(6))
        info = QVBoxLayout()
        info.setContentsMargins(px(16), 0, px(16), px(4))
        info.setSpacing(0)
        self.rate_line = InfoLine(dim=False)
        self.updated_line = InfoLine()
        self.error_line = InfoLine(lines=2)
        self.update_btn = LinkButton("Update rates", "update")
        self.update_btn.clicked.connect(lambda: self.act("update"))
        self.buttons["update"] = self.update_btn
        for wdg in (self.rate_line, self.updated_line, self.error_line):
            info.addWidget(wdg)
        lr = QHBoxLayout()
        lr.addWidget(self.update_btn)
        lr.addStretch(1)
        info.addLayout(lr)
        v.addLayout(info)
        self.fields[0].setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.fields[0].customContextMenuRequested.connect(lambda pt: self.win.copy_menu(self.fields[0], pt))
        labels = dict(DIGIT_LABELS, ce="CE", bs="icon:backspace", point=".")
        rows = [["", "ce", "bs"],
                ["7", "8", "9"],
                ["4", "5", "6"],
                ["1", "2", "3"],
                ["", "0", "point"]]
        self.keypad = QWidget()
        self.keypad.setLayout(self.grid(rows, lambda n: "op" if n in ("ce", "bs") else "num", labels, {"ce": 0.28}))
        v.addWidget(self.keypad, 8)
        self.poll = QTimer(self)
        self.poll.setInterval(50)
        self.poll.timeout.connect(self.check_job)

    def min_size(self):
        return QSize(px(320), px(560))

    # ---- rates
    def shown(self):
        """The mode was opened: fetch when the cache is missing or older than today."""
        if CUR.due(self.state.rec):
            self.update_rates()

    def update_rates(self):
        if self.job is not None:
            return
        box = {}

        def work():
            try:
                box["rec"] = CUR.fetch()
            except Exception as err:          # any failure keeps the cached rates
                box["err"] = err
        self.job = (threading.Thread(target=work, daemon=True), box)
        self.state.status = "updating"
        self.job[0].start()
        self.poll.start()
        self.refresh()

    def check_job(self):
        if self.job is None or self.job[0].is_alive():
            return
        box = self.job[1]
        self.job = None
        self.poll.stop()
        if "rec" in box:
            try:
                CUR.save_cache(box["rec"])
            except OSError:
                pass
            self.state.set_rates(box["rec"])
            self.state.status = ""
            self.win.state_changed()
        else:
            self.state.status = "failed"
        self.refresh()

    def wait_rates(self, timeout=15.0):
        """Tests: block until a running update has finished."""
        t0 = time.monotonic()
        while self.job is not None and time.monotonic() - t0 < timeout:
            QApplication.processEvents()
            time.sleep(0.01)
            self.check_job()

    # ---- keys
    def act(self, name):
        s = self.state
        if name.isdigit():
            s.digit(name)
        elif name == "point":
            s.point()
        elif name == "bs":
            s.backspace()
        elif name == "ce":
            s.clear_entry()
        elif name == "swap":
            s.swap()
            self.win.state_changed()
        elif name == "update":
            self.update_rates()
        self.refresh()

    def set_pair(self, src=None, dst=None):
        if src:
            self.state.src = src
        if dst:
            self.state.dst = dst
        self.refresh()
        self.win.state_changed()

    def symbol_text(self, code, amount):
        sym = CUR.SYMBOLS.get(code, "")
        if sym and not all(QFontMetrics(font(20 * ui.S)).inFontUcs4(ord(ch)) for ch in sym):
            sym = ""
        if not sym:
            return amount
        return sym + ("" if len(sym) == 1 else " ") + amount

    def refresh(self):
        s = self.state
        self.fields[0].set_text(self.symbol_text(s.src, loc(s.input_text)))
        self.fields[1].set_text(self.symbol_text(s.dst, loc(s.output_text)) if s.available else "")
        for u, code in zip(self.units, (s.src, s.dst)):
            u.setText(CUR.name(code))
            u.updateGeometry()
            u.update()
            u.setEnabled(bool(s.rec))
        self.rate_line.set_text(loc(s.rate_line()))
        if s.rec:
            self.updated_line.set_text("Updated %s" % fmt.datetime(s.rec["fetched"]))
        else:
            self.updated_line.set_text("")
        self.error_line.set_text({"updating": "Updating rates...",
                                  "failed": CUR.ERR_UPDATE if s.rec else CUR.ERR_NONE}.get(s.status, "")
                                 if s.status or s.rec else CUR.ERR_NONE)
        self.update_btn.setEnabled(s.status != "updating")
        self.buttons["swap"].setEnabled(s.available)

    # ---- searchable list of currencies
    def open_picker(self, which):
        codes = self.state.codes()
        if not codes:
            return
        if self.popup is not None:
            self.popup.close()
        current = self.state.src if which == 0 else self.state.dst
        pop = Popup(self)
        anchor = self.units[which]
        row_h = px(36)
        h = 10 * row_h + px(48)
        w = max(px(280), min(self.width() - px(16), px(360)))
        top = anchor.mapToGlobal(QPoint(0, 0))
        win_top = self.mapToGlobal(QPoint(0, 0)).y()
        pop.setGeometry(top.x(), max(win_top, top.y() - 3 * row_h), w, h)
        search = QLineEdit(pop)
        search.setPlaceholderText("Search")
        search.setObjectName("currency_search")
        search.setFont(font(15 * ui.S))
        search.setFixedHeight(px(36))
        search.setStyleSheet("QLineEdit { background:%s; color:%s; border:none; border-bottom:%dpx solid %s;"
                             " padding:0 %dpx; }" % (ui.BG, ui.TEXT, px(2), ui.ACCENT, px(8)))
        shown = {"codes": list(codes)}

        def paint(p, i, r, hover, mouse, parts):
            c = shown["codes"][i]
            if hover:
                p.fillRect(r, QColor(ui.PANEL_HOVER))
            if c == current:
                p.fillRect(QRect(r.left() + px(4), r.top() + px(8), px(3), r.height() - px(16)), QColor(ui.ACCENT))
            p.setFont(font(15 * ui.S))
            p.setPen(QColor(ui.TEXT))
            p.drawText(r.adjusted(px(16), 0, -px(8), 0),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), CUR.name(c))

        lst = ItemList(paint, lambda i: row_h, lambda: len(shown["codes"]), "PANEL")
        lay = QVBoxLayout(pop)
        lay.setContentsMargins(px(1), px(4), px(1), px(4))
        lay.setSpacing(px(4))
        lay.addWidget(search)
        lay.addWidget(lst)

        def filt(text):
            t = text.strip().lower()
            shown["codes"] = [c for c in codes if not t or t in CUR.name(c).lower() or t == c.lower()]
            lst.relayout()
            lst.canvas.update()

        def chosen(i, _part):
            if i >= len(shown["codes"]):
                return
            c = shown["codes"][i]
            pop.close()
            self.set_pair(src=c) if which == 0 else self.set_pair(dst=c)

        def enter():
            if shown["codes"]:
                chosen(0, None)
        search.textChanged.connect(filt)
        search.returnPressed.connect(enter)
        lst.canvas.clicked.connect(chosen)
        self.popup = pop
        self.picker_list, self.picker_search, self.picker_codes = lst, search, shown
        pop.destroyed.connect(lambda *_: setattr(self, "popup", None))
        pop.show()
        lst.relayout()
        idx = codes.index(current) if current in codes else 0
        lst.verticalScrollBar().setValue(max(0, idx - 3) * row_h)
        search.setFocus()

    def key_action(self, k):
        if k.ctrl or k.alt:
            return None
        if k.is_(Qt.Key.Key_Backspace):
            return "bs"
        if k.is_(Qt.Key.Key_Delete, Qt.Key.Key_Escape):
            return "ce"
        for ch in k.chars():
            if ch.isdigit():
                return ch
            if ch in ".,":
                return "point"
        return None

    def copy_text(self):
        return self.state.entry

    def paste(self, text):
        v = parse_pasted(text)
        if v is None or not self.state.set_value(v):
            return False
        self.refresh()
        return True


# ------------------------------------------------------------------ side panel (history / memory)

class SidePanel(QWidget):
    def __init__(self, win, docked):
        super().__init__(win)
        self.win = win
        self.docked = docked
        self.tab = "history"
        self.tabs_shown = ["history", "memory"]
        self.setAutoFillBackground(True)
        ui.fill(self, "BG" if docked else "PANEL")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.tabbar = QWidget()
        th = QHBoxLayout(self.tabbar)
        th.setContentsMargins(px(8), 0, px(8), 0)
        th.setSpacing(px(16))
        self.tab_buttons = {}
        for name, lab in (("history", "History"), ("memory", "Memory")):
            b = KeyButton(lab, "flat", "tab_" + name, ratio=0.36, maxpx=15)
            b.setFixedHeight(px(40))
            fm = QFontMetrics(font(15 * ui.S))
            b.setFixedWidth(fm.horizontalAdvance(lab) + px(16))
            b.clicked.connect(lambda _=False, n=name: self.set_tab(n))
            self.tab_buttons[name] = b
            th.addWidget(b)
        th.addStretch(1)
        v.addWidget(self.tabbar)
        bg = "BG" if docked else "PANEL"
        self.list = ItemList(self.paint_item, self.item_height, self.count, bg)
        self.list.canvas.clicked.connect(self.item_clicked)
        v.addWidget(self.list, 1)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, px(8), px(6))
        bottom.addStretch(1)
        self.trash = KeyButton("", "flat", "trash", icon="trash")
        self.trash.setFixedSize(px(40), px(40))
        self.trash.clicked.connect(self.clear_current)
        bottom.addWidget(self.trash)
        v.addLayout(bottom)

    # data
    def page(self):
        return self.win.page

    def items(self):
        pg = self.page()
        if self.tab == "history":
            return pg.history.items if pg.has_history else []
        return pg.memory.items if hasattr(pg, "memory") else []

    def count(self):
        n = len(self.items())
        return n if n else 1

    def item_height(self, i):
        if not self.items():
            return px(48)
        return px(70) if self.tab == "history" else px(72)

    def set_tabs(self, tabs):
        self.tabs_shown = tabs
        for n, b in self.tab_buttons.items():
            b.setVisible(n in tabs)
        if self.tab not in tabs:
            self.tab = tabs[0]
        self.refresh()

    def set_tab(self, name):
        self.tab = name
        self.refresh()

    def refresh(self):
        for n, b in self.tab_buttons.items():
            b.checked_bar = n == self.tab
            b.text_color = "TEXT" if n == self.tab else "DIM"
            b.update()
        self.trash.setVisible(bool(self.items()))
        self.list.relayout()

    def fmt_mem(self, v):
        pg = self.page()
        if isinstance(pg, ScientificPage):
            return loc(SC.fmt_sci_number(v))
        if isinstance(pg, ProgrammerPage):
            t = E.fmt_base(int(v), pg.calc.radix, pg.calc.bits)
            return loc_dec(t) if pg.calc.radix == 10 else t
        return loc(E.fmt_number(v))

    def paint_item(self, p, i, r, hover, mouse, parts):
        items = self.items()
        if not items:
            p.setFont(font(14 * ui.S))
            p.setPen(QColor(ui.TEXT))
            msg = "There's no history yet" if self.tab == "history" else "There's nothing saved in memory"
            p.drawText(r.adjusted(px(16), px(12), -px(8), 0),
                       int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop), msg)
            return
        if hover:
            p.fillRect(r, QColor(ui.PANEL_HOVER))
        inner = r.adjusted(px(12), px(8), -px(16), -px(6))
        if self.tab == "history":
            it = items[i]
            std = not isinstance(self.page(), ProgrammerPage)
            expr, result = (loc(it.expr), loc(it.result)) if std else (it.expr, it.result)
            fs = font(14 * ui.S)
            p.setFont(fs)
            p.setPen(QColor(ui.DIM))
            fm = QFontMetrics(fs)
            p.drawText(QRect(inner.left(), inner.top(), inner.width(), fm.height()),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop),
                       ui.elide_left(expr, fm, inner.width()))
            fb = ui.fit_font(result, inner.width(), 20 * ui.S, 10 * ui.S)
            p.setFont(fb)
            p.setPen(QColor(ui.TEXT))
            p.drawText(QRect(inner.left(), inner.top() + fm.height(), inner.width(), inner.height() - fm.height()),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), result)
        else:
            txt = self.fmt_mem(items[i])
            fb = ui.fit_font(txt, inner.width(), 20 * ui.S, 10 * ui.S)
            p.setFont(fb)
            p.setPen(QColor(ui.TEXT))
            p.drawText(QRect(inner.left(), inner.top(), inner.width(), px(28)),
                       int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), txt)
            names = [("mc", "MC"), ("mplus", "M+"), ("mminus", "M−")]
            if isinstance(self.page(), ProgrammerPage):
                names = [("mc", "MC"), ("mplus", "M+"), ("mminus", "M−")]
            bw, bh = px(36), px(26)
            x = inner.right() - len(names) * (bw + px(2)) + px(2)
            for name, lab in names:
                br = QRect(x, inner.bottom() - bh, bw, bh)
                parts[(i, name)] = br
                if hover:
                    if br.contains(mouse):
                        p.fillRect(br, QColor(ui.MEM_BUTTON_HOVER))
                    p.setFont(font(12 * ui.S))
                    p.setPen(QColor(ui.TEXT))
                    p.drawText(br, int(Qt.AlignmentFlag.AlignCenter), lab)
                x += bw + px(2)

    def item_clicked(self, i, part):
        items = self.items()
        if not items or i >= len(items):
            return
        pg = self.page()
        if self.tab == "history":
            it = items[i]
            pg.calc.set_value(it.value, it.expr)
        else:
            if part == "mc":
                pg.memory.clear(i)
            elif part in ("mplus", "mminus"):
                pg.calc.mem_add(1 if part == "mplus" else -1, i)
            else:
                pg.calc.mem_recall(i)
        pg.refresh()
        self.refresh()
        if not self.docked and not part:
            self.win.hide_panel()

    def clear_current(self):
        pg = self.page()
        if self.tab == "history":
            pg.history.clear()
        else:
            pg.memory.clear()
        pg.refresh()
        self.refresh()
        if not self.docked:
            self.win.hide_panel()


# ------------------------------------------------------------------ navigation pane

NAV_ITEMS = ([("head", "Calculator", None), ("mode", "Standard", "calc"), ("mode", "Scientific", "sci"),
              ("mode", "Programmer", "code"),
              ("head", "Converter", None), ("mode", "Currency", "money")] +
             [("conv", c, "ruler") for c in E.CATEGORIES])


class NavPane(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        ui.fill(self, "NAV")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(px(2), px(2), 0, 0)
        self.menu_btn = KeyButton("", "flat", "nav_menu", icon="menu")
        self.menu_btn.setFixedSize(px(40), px(40))
        self.menu_btn.clicked.connect(win.hide_nav)
        top.addWidget(self.menu_btn)
        top.addStretch(1)
        v.addLayout(top)
        self.list = ItemList(self.paint_item, self.item_height, lambda: len(NAV_ITEMS), "NAV")
        self.list.canvas.clicked.connect(self.clicked)
        v.addWidget(self.list, 1)

    def item_height(self, i):
        return px(36) if NAV_ITEMS[i][0] == "head" else px(40)

    def selected(self, i):
        kind, label, _ = NAV_ITEMS[i]
        w = self.win
        if kind == "mode":
            return w.mode == label.lower()
        if kind == "conv":
            return w.mode == "converter" and w.conv.state.category == label
        return False

    def paint_item(self, p, i, r, hover, mouse, parts):
        kind, label, icon = NAV_ITEMS[i]
        if kind == "head":
            p.setFont(font(14 * ui.S, bold=True))
            p.setPen(QColor(ui.TEXT))
            p.drawText(r.adjusted(px(14), 0, 0, 0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                       label)
            return
        if hover:
            p.fillRect(r, QColor(ui.PANEL_HOVER))
        if self.selected(i):
            p.fillRect(QRect(r.left(), r.top() + px(8), px(4), r.height() - px(16)), QColor(ui.ACCENT))
        ui.draw_icon(p, icon, QRect(r.left() + px(8), r.top(), px(32), r.height()), ui.TEXT)
        p.setFont(font(15 * ui.S))
        p.setPen(QColor(ui.TEXT))
        p.drawText(r.adjusted(px(52), 0, 0, 0), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)

    def clicked(self, i, _part):
        kind, label, _ = NAV_ITEMS[i]
        if kind == "mode":
            self.win.set_mode(label.lower())
        elif kind == "conv":
            self.win.set_mode("converter", label)
        else:
            return
        self.win.hide_nav()


class TitleLabel(QWidget):
    def __init__(self):
        super().__init__()
        self.text = ""

    def set_text(self, t):
        self.text = t
        f = font(20 * ui.S)
        self.setFixedWidth(QFontMetrics(f).horizontalAdvance(t) + px(12))
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setFont(font(20 * ui.S))
        p.setPen(QColor(ui.TEXT))
        p.drawText(self.rect().adjusted(px(6), 0, 0, 0),
                   int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self.text)
        p.end()


# ------------------------------------------------------------------ main window

MODES = ("standard", "scientific", "programmer", "converter", "currency")


def maxed_now(w):
    return bool(w.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen))


class MainWindow(QWidget):
    def __init__(self, settings=None):
        super().__init__()
        self.mode_sizes = {}
        self.settings = settings if settings is not None else load_settings()
        self.saved = dict(self.settings)
        self.setWindowTitle("Calculator")
        self.setWindowIcon(app_icon())
        ui.fill(self, "BG")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.compact = False
        self.normal_geometry = None
        self.std = StandardPage(self)
        self.sci = ScientificPage(self)
        self.prog = ProgrammerPage(self)
        self.conv = ConverterPage(self)
        self.cur = CurrencyPage(self)
        self.pages = {"standard": self.std, "scientific": self.sci, "programmer": self.prog, "converter": self.conv,
                      "currency": self.cur}
        fmt.on_change(self.region_changed)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.main_col = QWidget()
        col = QVBoxLayout(self.main_col)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.header = QWidget()
        hh = QHBoxLayout(self.header)
        hh.setContentsMargins(px(2), px(2), px(2), 0)
        hh.setSpacing(px(2))
        self.menu_btn = KeyButton("", "flat", "menu", icon="menu")
        self.menu_btn.setFixedSize(px(40), px(40))
        self.menu_btn.clicked.connect(self.show_nav)
        self.title = TitleLabel()
        self.ontop_btn = KeyButton("", "flat", "ontop", icon="ontop")
        self.ontop_btn.setFixedSize(px(40), px(40))
        self.ontop_btn.clicked.connect(lambda: self.set_compact(not self.compact))
        self.history_btn = KeyButton("", "flat", "history", icon="history")
        self.history_btn.setFixedSize(px(40), px(40))
        self.history_btn.clicked.connect(lambda: self.toggle_panel("history"))
        hh.addWidget(self.menu_btn)
        hh.addWidget(self.title)
        hh.addWidget(self.ontop_btn)
        self.layout_btn = KeyButton("", "flat", "layouts", icon="layouts")
        self.layout_btn.setFixedSize(px(40), px(40))
        self.layout_btn.setToolTip("Layout")
        self.layout_btn.clicked.connect(lambda: self.prog.open_layouts(self.layout_btn))
        hh.addWidget(self.layout_btn)
        hh.addStretch(1)
        hh.addWidget(self.history_btn)
        self.header.setFixedHeight(px(44))
        col.addWidget(self.header)
        self.stack = QStackedWidget()
        for m in MODES:
            self.stack.addWidget(self.pages[m])
        col.addWidget(self.stack, 1)
        root.addWidget(self.main_col, 1)
        self.dock = SidePanel(self, docked=True)
        root.addWidget(self.dock, 0)
        self.dock.hide()
        self.panel = SidePanel(self, docked=False)
        self.panel_shade = Shade(self, 0)
        self.panel_shade.clicked.connect(self.hide_panel)
        self.panel.hide()
        self.panel_shade.hide()
        self.nav_shade = Shade(self, 90)
        self.nav_shade.clicked.connect(self.hide_nav)
        self.nav = NavPane(self)
        self.nav.hide()
        self.nav_shade.hide()
        for pg in (self.std, self.sci, self.prog):
            pg.history.listeners.append(self.history_changed)
            pg.memory.listeners.append(self.history_changed)
        self.mode = None
        self.start_maximized = False
        self.normal_rect = None
        self.normal_hist = []
        self.restore_target = None
        self._dock_state = None
        self.restore_state()
        # baseline for saving: the file's values, plus what this window would write for keys
        # the file does not have (library PROOF.md, "what the suite caught" 2)
        self.saved = merged(self.collect_state(), self.settings)

    # ---- state
    @property
    def page(self):
        return self.pages[self.mode]

    def restore_state(self):
        s = self.settings
        prog = s.get("programmer") or {}
        if prog.get("word") in E.WORD_BITS:
            self.prog.calc.set_word(prog["word"])
        if prog.get("base") in E.BASES:
            self.prog.calc.set_base(prog["base"])
        if prog.get("shift") in E.SHIFT_MODES:
            self.prog.calc.shift_mode = prog["shift"]
        if prog.get("layout") in PROG_LAYOUTS:
            self.prog.layout_pref = prog["layout"]
            if prog["layout"] != "auto":
                self.prog.set_layout(prog["layout"])
        units = s.get("units") or {}
        for cat, pair in units.items():
            if cat in E.UNITS and isinstance(pair, list) and len(pair) == 2:
                names = E.unit_names(cat)
                if pair[0] in names and pair[1] in names:
                    self.conv.state.units[cat] = list(pair)
        cur = s.get("currency") or {}
        if isinstance(cur.get("from"), str) and isinstance(cur.get("to"), str):
            self.cur.state.src, self.cur.state.dst = cur["from"], cur["to"]
            self.cur.state.set_rates(self.cur.state.rec)
        sci = s.get("scientific") or {}
        if sci.get("angle") in SC.ANGLES:
            self.sci.calc.angle = sci["angle"]
        sizes = s.get("sizes") or {}
        self.mode_sizes = {m: tuple(v) for m, v in sizes.items() if m in MODES and isinstance(v, list)
                           and len(v) == 2 and all(isinstance(x, int) and x > 0 for x in v)}
        if s.get("category") in E.UNITS:
            self.conv.state.set_category(s["category"])
        mode = s.get("mode") if s.get("mode") in MODES else "standard"
        self.set_mode(mode, save=False)
        g = s.get("geometry")
        w, h = px(340), px(560)
        if mode == "programmer":
            h = px(640)
        if not (isinstance(g, list) and len(g) == 4 and all(isinstance(x, int) for x in g)
                and qws.restore(self, g, maximize=False)):
            self.resize(w, h)
        self.start_maximized = s.get("maximized") is True
        if self.start_maximized and isinstance(g, list) and len(g) == 4:
            self.restore_target = (g[0], g[1])
        self.dock_tab = s.get("dock_tab") if s.get("dock_tab") in ("history", "memory") else "history"
        self.dock.set_tab(self.dock_tab)

    def collect_state(self):
        s = dict(self.settings)
        s["mode"] = self.mode
        s["category"] = self.conv.state.category
        s["units"] = {c: list(u) for c, u in self.conv.state.units.items()}
        c = self.prog.calc
        s["programmer"] = {"word": c.word, "base": c.base, "shift": c.shift_mode}
        s["programmer"]["layout"] = self.prog.layout_pref
        s["scientific"] = {"angle": self.sci.calc.angle}
        s["currency"] = {"from": self.cur.state.src, "to": self.cur.state.dst}
        sizes = dict(getattr(self, "mode_sizes", {}))
        if self.mode and not self.compact and self.isVisible() and not maxed_now(self):
            sizes[self.mode] = (self.width(), self.height())
        s["sizes"] = {m: list(v) for m, v in sorted(sizes.items())}
        maxed = bool(self.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen))
        if self.compact and self.normal_geometry is not None:
            s["geometry"] = list(self.normal_geometry)
        elif maxed and self.normal_rect is not None:
            s["geometry"] = list(self.normal_rect)     # the size to come back to, as in the classic calculator
        else:
            s["geometry"] = [self.x(), self.y(), self.width(), self.height()]
        s["maximized"] = maxed and not self.compact
        s["dock_tab"] = self.dock.tab
        return s

    def state_changed(self):
        self.settings = self.collect_state()

    def save(self):
        self.settings = self.collect_state()
        save_settings(self.settings, self.saved)
        self.saved = dict(self.settings)

    # ---- hooks (nfua-calc --status / --get / --set)
    def hook_settings(self):
        return self.collect_state()

    def apply_setting(self, key, value):
        """`--set` while running: the same calls the window's own buttons and menus make, then
        only this key is saved."""
        if key == "mode":
            self.set_mode(value)
        elif key == "category":
            if self.mode == "converter":
                self.set_mode("converter", value)
            else:
                self.conv.set_category(value)
                self.state_changed()
        elif key == "programmer.word":
            self.prog.set_word(value)
        elif key == "programmer.base":
            self.prog.set_base(value)
        elif key == "programmer.shift":
            self.prog.set_shift(value)
        elif key == "programmer.layout":
            self.prog.set_layout_pref(value)
        elif key in ("currency.from", "currency.to"):
            self.cur.set_pair(**{("src" if key.endswith("from") else "dst"): value})
        elif key == "scientific.angle":
            self.sci.act(value)
        elif key == "dock_tab":
            self.dock.set_tab(value)
        elif key == "maximized":
            if self.compact:
                raise ValueError("not in the compact view")
            if value:
                self.showMaximized()
            else:
                self.showNormal()
        elif key == "geometry":
            if self.compact:
                raise ValueError("not in the compact view")
            if self.isMaximized():
                self.showNormal()
            x, y, w, h = value
            self.resize(max(w, self.minimumWidth()), max(h, self.minimumHeight()))
            self.move(x, y)
            self.normal_rect = (x, y, self.width(), self.height())
        self.settings = self.collect_state()
        if key == "geometry":
            v = list(self.normal_rect)
        elif key == "maximized":
            v = value                          # the window manager answers a little later
        else:
            v = config.get_in(self.settings, key)
        self._save_key(key, v)
        config.set_in(self.saved, key, v)

    def _save_key(self, key, value):
        try:
            config.merge_write(config_path(), {key: value})
        except ValueError:
            save_settings(self.collect_state())
        except OSError:
            pass

    def closeEvent(self, e):
        self.save()
        super().closeEvent(e)

    # ---- modes
    def set_mode(self, mode, category=None, save=True):
        old = getattr(self, "mode", None)
        if old and old != mode and not self.compact and self.isVisible() and not maxed_now(self):
            self.mode_sizes[old] = (self.width(), self.height())     # each mode keeps its own size
        if mode == "converter" and category:
            self.conv.set_category(category)
        if self.compact and mode != "standard":
            self.set_compact(False)
        self.hide_panel()
        self.mode = mode
        self.stack.setCurrentWidget(self.page)
        self.title.set_text(self.page.title)
        self.history_btn.setVisible(self.page.has_history)
        self.ontop_btn.setVisible(mode == "standard")
        self.layout_btn.setVisible(mode == "programmer")
        want = self.mode_sizes.get(mode) if old and old != mode and not self.compact and not maxed_now(self) \
            else None
        if want:
            self.setMinimumSize(self.page.min_size())   # the old mode's minimum must not hold it
            self.resize(want[0], want[1])          # apply_min_size grows it if it is too small now
        self.apply_min_size()
        self.update_dock(force=True)
        self.page.refresh()
        if mode == "currency":
            self.cur.shown()
        if save:
            self.state_changed()

    # ---- compact (keep on top)
    def set_compact(self, on):
        if on == self.compact or (on and self.mode != "standard"):
            return
        if on:
            self.normal_geometry = (self.x(), self.y(), self.width(), self.height())
        self.compact = on
        self.hide_panel()
        self.title.setVisible(not on)
        self.menu_btn.setVisible(not on)
        self.history_btn.setVisible(not on and self.page.has_history)
        self.ontop_btn.icon_name = "offtop" if on else "ontop"
        self.std.set_compact(on)
        self.apply_min_size(keep_on_screen=False)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        if on:
            self.resize(px(322), px(394))
        elif self.normal_geometry is not None:
            x, y, w, h = self.normal_geometry
            self.resize(w, h)
            self.move(x, y)
        self.show()
        self.update_dock(force=True)
        self.page.refresh()

    # ---- size limits
    def apply_min_size(self, keep_on_screen=True):
        """Minimum size of the current mode (and Programmer layout) in device pixels. It never
        includes the docked panel: the panel only appears when there is room for it, so the
        window can always be made narrow again."""
        if self.compact:
            self.setMinimumSize(px(240), px(320))
            return
        ms = self.page.min_size()
        self.setMinimumSize(ms)
        if self.width() < ms.width() or self.height() < ms.height():
            self.resize(max(self.width(), ms.width()), max(self.height(), ms.height()))
        if keep_on_screen and self.isVisible():
            QTimer.singleShot(0, self.keep_on_screen)

    def keep_on_screen(self):
        """A mode or layout with a bigger minimum grew the window: move it back into the
        work area instead of letting it hang over the screen edge."""
        qws.keep_on_screen(self)

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.WindowStateChange:
            if self.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen):
                # xfwm4 sends the new size before the new state: drop what was recorded at the
                # maximised size and keep the last normal geometry
                big = (self.width(), self.height())
                now = time.monotonic()
                while self.normal_hist and self.normal_hist[-1][1][2:] == big and now - self.normal_hist[-1][0] < 0.3:
                    self.normal_hist.pop()
                self.normal_rect = self.normal_hist[-1][1] if self.normal_hist else self.normal_rect
            elif self.restore_target is not None:
                # first restore of a window that started maximised: Qt placed it before it had
                # a frame, so put the frame back exactly where it was saved
                x, y = self.restore_target
                self.restore_target = None
                QTimer.singleShot(60, lambda: self.move(x, y))
            self.update_dock()

    def moveEvent(self, e):
        super().moveEvent(e)
        self.remember_normal()

    def remember_normal(self):
        if not (self.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen)) \
                and not self.compact and self.isVisible():
            r = (self.x(), self.y(), self.width(), self.height())
            if not self.normal_hist or self.normal_hist[-1][1] != r:
                self.normal_hist = (self.normal_hist + [(time.monotonic(), r)])[-6:]
            self.normal_rect = r

    def debug_state(self):
        """For the window-manager test (over the instance socket): what is shown and the limits."""
        return {"mode": self.mode, "docked": self.dock.isVisible(), "layout": self.prog.cur_layout,
                "layout_pref": self.prog.layout_pref, "compact": self.compact,
                "min": [self.minimumWidth(), self.minimumHeight()], "size": [self.width(), self.height()],
                "page_width": self.page.width(), "maximized": self.isMaximized(),
                "normal": list(self.normal_rect) if self.normal_rect else None}

    def show_initial(self):
        if self.start_maximized:
            self.showMaximized()
        else:
            self.show()

    # ---- dock / overlay panel
    def dock_width(self, width=None):
        """Docked History/Memory: about a third of the window, 260–380 logical px."""
        w = self.width() if width is None else width
        return max(px(260), min(px(380), int(w * 0.32)))

    def docked(self):
        if self.compact or getattr(self, "mode", None) not in ("standard", "scientific", "programmer"):
            return False
        w = self.width()
        return w >= px(600) and w - self.dock_width() >= self.page.min_size().width()

    def update_dock(self, force=False):
        if self.mode is None:
            return
        d = self.docked()
        dw = self.dock_width() if d else 0
        state = (d, dw, self.mode, self.compact)
        if state == self._dock_state and not force:
            return
        changed = force or self._dock_state is None or self._dock_state[0] != d or self._dock_state[2] != self.mode
        self._dock_state = state
        if d:
            tabs = ["history", "memory"] if self.page.has_history else ["memory"]
            if changed:
                self.dock.set_tabs(tabs)
            self.dock.setFixedWidth(dw)
            self.hide_panel()
        self.dock.setVisible(d)
        self.history_btn.setVisible(not self.compact and self.page.has_history and not d)
        if changed:
            self.page.refresh()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.update_dock()
        self.place_overlays()
        self.remember_normal()

    def place_overlays(self):
        r = self.main_col.geometry()
        if self.panel.isVisible():
            top = self.header.height() + self.page.overlay_top()
            self.panel_shade.setGeometry(r.left(), r.top(), r.width(), top)
            self.panel.setGeometry(r.left(), r.top() + top, r.width(), r.height() - top)
        if self.nav.isVisible():
            w = min(px(256), self.width())
            self.nav.setGeometry(0, 0, w, self.height())
            self.nav_shade.setGeometry(self.rect())

    def region_changed(self):
        """The Region file changed: redraw every number at once."""
        for pg in self.pages.values():
            pg.refresh()
        for panel in self.findChildren(SidePanel):
            panel.refresh()
        for w in self.findChildren(QWidget):
            w.update()

    def show_panel(self, tab):
        if self.docked():
            self.dock.set_tab(tab)
            return
        self.panel.set_tabs([tab])
        self.panel.tabbar.setVisible(False)
        self.panel.show()
        self.panel_shade.show()
        self.panel_shade.raise_()
        self.panel.raise_()
        self.place_overlays()
        self.panel.refresh()

    def hide_panel(self):
        self.panel.hide()
        self.panel_shade.hide()

    def toggle_panel(self, tab):
        if self.panel.isVisible() and self.panel.tab == tab:
            self.hide_panel()
        else:
            self.show_panel(tab)

    def history_changed(self):
        if self.dock.isVisible():
            self.dock.refresh()
        if self.panel.isVisible():
            self.panel.refresh()

    def show_nav(self):
        self.hide_panel()
        self.nav.show()
        self.nav_shade.show()
        self.nav_shade.raise_()
        self.nav.raise_()
        self.place_overlays()
        self.nav.list.relayout()

    def hide_nav(self):
        self.nav.hide()
        self.nav_shade.hide()

    # ---- clipboard
    def copy(self):
        QGuiApplication.clipboard().setText(self.page.copy_text())

    def paste(self):
        return self.page.paste(QGuiApplication.clipboard().text() or "")

    def copy_menu(self, widget, pt):
        m = QMenu(self)
        m.addAction("Copy", self.copy)
        a = m.addAction("Paste", self.paste)
        a.setEnabled(bool(QGuiApplication.clipboard().text()))
        m.exec(widget.mapToGlobal(pt))

    # ---- keyboard
    def keyPressEvent(self, ev):
        if self.handle_key(ev):
            ev.accept()
        else:
            super().keyPressEvent(ev)

    def handle_key(self, ev):
        k = Key(ev)
        if k.is_(Qt.Key.Key_Escape) and (self.nav.isVisible() or self.panel.isVisible()):
            self.hide_nav()
            self.hide_panel()
            return True
        if k.alt and not k.ctrl:
            d = k.digit_key
            if d == "1":
                self.set_mode("standard")
                return True
            if d == "2":
                self.set_mode("scientific")
                return True
            if d in ("3", "4"):
                self.set_mode("programmer")
                return True
            if k.is_(Qt.Key.Key_Up):
                self.set_compact(True)
                return True
            if k.is_(Qt.Key.Key_Down):
                self.set_compact(False)
                return True
        if k.ctrl and not k.alt:
            if k.letter == "c":
                self.copy()
                return True
            if k.letter == "v":
                self.paste()
                return True
            if k.letter == "h" and self.page.has_history:
                if self.docked():
                    self.dock.set_tab("history")
                else:
                    self.toggle_panel("history")
                return True
            if k.letter == "d" and k.shift and self.page.has_history:
                self.page.history.clear()
                return True
        if self.nav.isVisible():
            return False
        a = self.page.key_action(k)
        if a:
            self.page.press(a)
            return True
        return False


# ------------------------------------------------------------------ icon

def icon_image(size):
    """The Calculator icon at one size: the user's set picture carried in icons/app (appicon.py,
    slot calc.app), the exact PNG for that size."""
    return appicon.image(size)


def app_icon():
    return appicon.qicon()


# ------------------------------------------------------------------ app

STYLE = """
QMenu { background:%(MENU)s; color:%(TEXT)s; border:1px solid %(POPUP_BORDER)s; padding:%(p)dpx 0; font-family:'%(fam)s';
        font-size:%(fs)dpx; }
QMenu::item { padding:%(ip)dpx %(ih)dpx; }
QMenu::item:selected { background:%(MENU_HOVER)s; }
QMenu::item:disabled { color:%(MENU_DISABLED)s; }
QToolTip { background:%(MENU)s; color:%(TEXT)s; border:1px solid %(POPUP_BORDER)s; font-size:%(fs)dpx; }
"""


def restyle(_colours=None, mode="dark"):
    """THE one place colours are applied (shell-wide dark / light, key "apps"): the paint-time
    table, the style sheet, the built-once backgrounds and scroll areas; then everything repaints.
    State (numbers, history, mode, layout) is untouched."""
    ui.apply_mode(mode)
    app = QApplication.instance()
    app.setStyleSheet(STYLE % dict(ui.colours(), p=px(4), fam=ui.FAMILY, fs=px(14), ip=px(6), ih=px(20)))
    for top in app.topLevelWidgets():
        for w in [top] + top.findChildren(QWidget):
            if getattr(w, "_fill_role", None):
                ui.fill(w, w._fill_role)
            if isinstance(w, ui.ItemList):
                w.restyle()
            w.update()


def server_path():
    return instance.socket_path("nfua-calc")


def detect_scale(app):
    """NFUA_CALC_SCALE (run.py stores the session's factor there), else 2 on a screen at least
    3000 px wide (no xfconf query: the window would wait for it)."""
    if os.environ.get("NFUA_CALC_SCALE"):
        return scale.app_scale("nfua-calc", ask_xfconf=False)
    scr = app.primaryScreen()
    return scale.guess_from_screen(scr.geometry().width()) if scr is not None else 1.0


def merged(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = merged(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def make_app(argv=None):
    QApplication.setDesktopFileName("nfua-calc")
    with widgets.plain_platform_theme():
        app = QApplication(argv or ["nfua-calc"])
    app.setApplicationName("nfua-calc")
    app.setApplicationDisplayName("Calculator")
    app.setStyle("Fusion")
    ui.set_scale(detect_scale(app))
    app.setFont(font(13 * ui.S))
    app.setWindowIcon(app_icon())
    restyle(None, theme.mode("apps"))
    return app


def main(mode=None, value=None):
    request = "SHOW\t%s" % ((mode or "") + ("\t" + value if value else ""))
    lock = instance.lock("nfua-calc")          # held for the whole run: two racing starts never both serve
    if lock is None:                           # another calculator is starting: give it the request
        return 0 if instance.hand_over(server_path(), request, wait=8) else 1
    app = make_app()
    win = MainWindow()
    qmode.follow(app, restyle, which="apps")       # now, and live when theme.json changes
    if mode:
        apply_mode_arg(win, mode)
    if value:
        apply_value_arg(win, value)

    def command(line, pid):
        r = cli.serve_hook(line, hooks.KEYS, settings=win.hook_settings, apply=win.apply_setting,
                           state=lambda: dict({"visible": win.isVisible(), "mode": win.mode},
                                                  **theme.status_fields("apps", has_light=True)), pid=os.getpid())
        if r is not None:
            return r
        cmd, _, arg = line.partition("\t")
        if cmd == "QUIT":
            return "OK", win.close             # the reply goes out first, then the window closes
        if cmd == "STATE":
            return json.dumps(win.debug_state())
        if cmd == "SHOW":
            mode_arg, _, value_arg = arg.partition("\t")
            if mode_arg:
                apply_mode_arg(win, mode_arg)
            if value_arg:
                apply_value_arg(win, value_arg)
            raise_window(win)
            return "OK"
        return "ERR unknown command"

    server = QtLineServer(server_path(), command, parent=app)
    if not server.listen():                    # someone answers on the socket after all
        return 0 if instance.hand_over(server_path(), request, wait=3) else 1
    win.show_initial()
    raise_window(win)
    rc = app.exec()
    win.save()                                 # all that must reach the disk: before leaving
    server.close()
    return leave.leave(rc)                     # os._exit after atexit: Qt is never taken apart


def apply_value_arg(win, value):
    """'<fraction>\t<expression or empty>' (nfua-calc --value / --expr) into Standard."""
    num, _, expr = value.partition("\t")
    try:
        v = E.check(Fraction(num))
    except (ValueError, ZeroDivisionError, E.CalcError):
        return False
    win.set_mode("standard")
    win.std.calc.set_value(v, expr or None)
    win.std.refresh()
    return True


def apply_mode_arg(win, mode):
    m = mode.lower()
    if m in ("standard", "scientific", "programmer", "currency"):
        win.set_mode(m)
        return True
    for c in E.CATEGORIES:
        if c.lower() == m or c.lower().split()[0] == m:
            win.set_mode("converter", c)
            return True
    return False


def raise_window(win):
    widgets.raise_window(win)
