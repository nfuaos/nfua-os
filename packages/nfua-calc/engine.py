"""Calculator engines without any GUI: Standard, Programmer and Converter.

Standard works on exact fractions (``fractions.Fraction``) like the classic calculator's rational
engine, so 0.1 + 0.2 is 0.3 and 1 / 3 × 3 is 1.  Square roots are taken with 64 decimal digits.
Numbers are shown with 16 significant digits the way the classic calculator shows them.

Programmer works on Python ints wrapped to the word size (two's complement), with operator
precedence and parentheses as in the classic calculator.

Converter holds the offline unit tables (exact factors) and an input state.
"""

import math
from decimal import Decimal, ROUND_HALF_UP, localcontext
from fractions import Fraction

MAX_DIGITS = 16
OVERFLOW_LIMIT = Fraction(10) ** 10000
HISTORY_MAX = 20
MEMORY_MAX = 100
CANCEL = Fraction(10) ** 58

ERR_DIV0 = "Cannot divide by zero"
ERR_UNDEF = "Result is undefined"
ERR_INVALID = "Invalid input"
ERR_OVERFLOW = "Overflow"

MINUS = "−"
TIMES = "×"
DIVIDE = "÷"
OP_SYMBOL = {"+": "+", "-": MINUS, "*": TIMES, "/": DIVIDE}


class CalcError(Exception):
    pass


# ------------------------------------------------------------------ number formatting

def to_decimal(fr, prec=80):
    with localcontext() as c:
        c.prec = prec
        return Decimal(fr.numerator) / Decimal(fr.denominator)


def group_int(digits, sep=",", size=3):
    """'1234567' -> '1,234,567'."""
    out = []
    while len(digits) > size:
        out.append(digits[-size:])
        digits = digits[:-size]
    out.append(digits)
    return sep.join(reversed(out))


def _fixed(d):
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _apply_grouping(s):
    neg = s.startswith("-")
    if neg:
        s = s[1:]
    if "e" in s:
        return ("-" if neg else "") + s
    ip, dot, fp = s.partition(".")
    return ("-" if neg else "") + group_int(ip) + dot + fp


def fmt_number(fr, sig=MAX_DIGITS, group=True):
    """Text of a number as the classic calculator shows it (16 significant digits,
    scientific notation above 10^16 and for small numbers that don't fit)."""
    fr = Fraction(fr)
    if fr == 0:
        return "0"
    neg = fr < 0
    d = to_decimal(abs(fr))
    with localcontext() as c:
        c.prec = 100
        c.rounding = ROUND_HALF_UP
        a = d.adjusted()
        r = d.quantize(Decimal(1).scaleb(a - sig + 1)).normalize()
        a = r.adjusted()
        if a >= sig:
            s = _sci(r)
        elif a >= 0:
            s = _fixed(r)
        else:
            zeros = -a - 1
            places = -r.as_tuple().exponent
            if Fraction(r) == abs(fr) and places <= sig:
                s = _fixed(r)
            elif zeros <= 2:
                s = _fixed(d.quantize(Decimal(1).scaleb(-sig)))
            else:
                s = _sci(r)
    if neg:
        s = "-" + s
    return _apply_grouping(s) if group else s


def _sci(r):
    t = r.as_tuple()
    digits = "".join(map(str, t.digits)).rstrip("0") or "0"
    e = r.adjusted()
    return "%s.%se%s%d" % (digits[0], digits[1:], "+" if e >= 0 else "-", abs(e))


def parse_number(text):
    """A pasted number ('1,234.5', '-3e5', '  42 ') as a Fraction, or None."""
    t = text.strip().replace(",", "").replace(" ", "").replace(" ", "").replace(MINUS, "-")
    if not t or len(t) > 200:
        return None
    try:
        d = Decimal(t)
    except Exception:
        return None
    if not d.is_finite():
        return None
    try:
        fr = Fraction(d)
    except (ValueError, OverflowError):
        return None
    if abs(fr) >= OVERFLOW_LIMIT:
        return None
    return fr


def _tidy(fr):
    """Keeps fractions from growing without bound (repeated division by primes)."""
    if fr.denominator > 10 ** 120 or fr.numerator > 10 ** 10200:
        with localcontext() as c:
            c.prec = 80
            fr = Fraction(Decimal(fr.numerator) / Decimal(fr.denominator))
    return fr


def check(fr):
    if abs(fr) >= OVERFLOW_LIMIT:
        raise CalcError(ERR_OVERFLOW)
    if fr != 0 and abs(fr) < Fraction(1, 10 ** 10000):
        return Fraction(0)
    return _tidy(fr)


def frac_sqrt(fr):
    if fr < 0:
        raise CalcError(ERR_INVALID)
    if fr == 0:
        return Fraction(0)
    n, d = fr.numerator, fr.denominator
    rn, rd = math.isqrt(n), math.isqrt(d)
    if rn * rn == n and rd * rd == d:
        return Fraction(rn, rd)
    with localcontext() as c:
        c.prec = 64
        return Fraction((Decimal(n) / Decimal(d)).sqrt())


def binary(a, op, b):
    if op in ("+", "-"):
        r = a + b if op == "+" else a - b
        # residue of a 64-digit square root cancelling out (√2² − 2): the classic calculator shows 0
        if r != 0 and r.denominator > 10 ** 30 and abs(r) * CANCEL < max(abs(a), abs(b)):
            r = Fraction(0)
    elif op == "*":
        r = a * b
    elif op == "/":
        if b == 0:
            raise CalcError(ERR_UNDEF if a == 0 else ERR_DIV0)
        r = a / b
    else:
        raise ValueError(op)
    return check(r)


UNARY = {
    "sqrt": "√(%s)",
    "sqr": "sqr(%s)",
    "recip": "1/(%s)",
    "negate": "negate(%s)",
}


def unary(kind, x):
    if kind == "sqrt":
        return check(frac_sqrt(x))
    if kind == "sqr":
        return check(x * x)
    if kind == "recip":
        if x == 0:
            raise CalcError(ERR_DIV0)
        return check(1 / x)
    if kind == "negate":
        return -x
    raise ValueError(kind)


# ------------------------------------------------------------------ memory and history

class Memory:
    """Memory list, newest first (MS inserts at the top, M+/M- change the top item)."""

    def __init__(self):
        self.items = []
        self.listeners = []

    def changed(self):
        for f in self.listeners:
            f()

    def store(self, v):
        self.items.insert(0, Fraction(v))
        del self.items[MEMORY_MAX:]
        self.changed()

    def add(self, v, index=0, sign=1):
        if not self.items:
            self.items.insert(0, Fraction(0))
            index = 0
        try:
            self.items[index] = check(self.items[index] + sign * Fraction(v))
        except CalcError:
            return False
        self.changed()
        return True

    def recall(self, index=0):
        return self.items[index] if 0 <= index < len(self.items) else None

    def clear(self, index=None):
        if index is None:
            self.items.clear()
        elif 0 <= index < len(self.items):
            del self.items[index]
        self.changed()


class HistoryItem:
    __slots__ = ("expr", "result", "value")

    def __init__(self, expr, result, value):
        self.expr, self.result, self.value = expr, result, value

    def __repr__(self):
        return "HistoryItem(%r, %r)" % (self.expr, self.result)


class History:
    def __init__(self):
        self.items = []
        self.listeners = []

    def changed(self):
        for f in self.listeners:
            f()

    def add(self, expr, result, value):
        self.items.insert(0, HistoryItem(expr, result, value))
        del self.items[HISTORY_MAX:]
        self.changed()

    def clear(self):
        self.items.clear()
        self.changed()


# ------------------------------------------------------------------ Standard

class StandardCalc:
    """Immediate-execution calculator with the classic Standard mode rules:
    chained operators evaluate left to right, a second operator replaces the first,
    repeated = repeats the last operation, % depends on the pending operator."""

    def __init__(self, history=None, memory=None):
        self.history = history or History()
        self.memory = memory or Memory()
        self.clear()

    # ---- state
    def clear(self):
        self.value = Fraction(0)
        self.entry = "0"             # digits being typed, or None when the display shows a result
        self.cur_text = None         # expression text of a computed operand ("√(9)")
        self.has_operand = True      # False right after an operator (display shows the left side)
        self.left = None
        self.op = None
        self.parts = []              # expression line tokens before the current operand
        self.last_op = None
        self.last_operand = None
        self.after_eq = False
        self.eq_expr = ""
        self.error = None

    def clear_entry(self):
        if self.error or self.after_eq:
            self.clear()
            return
        self.value = Fraction(0)
        self.entry = "0"
        self.cur_text = None
        self.has_operand = True

    # ---- views
    @property
    def display(self):
        if self.error:
            return self.error
        if self.entry is not None:
            return entry_text(self.entry)
        return fmt_number(self.value)

    @property
    def expression(self):
        if self.after_eq:
            return self.eq_expr
        parts = list(self.parts)
        if self.cur_text is not None:
            parts.append(self.cur_text)
        return " ".join(parts) + (" " if self.parts and self.cur_text is None else "")

    def _fail(self, msg, expr=None):
        self.error = msg
        self.entry = None
        self.value = Fraction(0)
        if expr is not None:
            self.eq_expr = expr
            self.after_eq = True

    # ---- input
    def _start_entry(self):
        if self.error:
            self.clear()
        if self.after_eq:
            keep = (self.last_op, self.last_operand)
            self.clear()
            self.last_op, self.last_operand = keep
        if self.entry is None or self.cur_text is not None:
            self.entry = "0"
            self.cur_text = None
        self.has_operand = True

    def digit(self, d):
        d = str(d)
        if self.error or self.after_eq or self.entry is None or self.cur_text is not None:
            self._start_entry()
        e = self.entry
        neg = e.startswith("-")
        body = e[1:] if neg else e
        ndig = sum(c.isdigit() for c in body.lstrip("0.")) if body.startswith("0") else sum(c.isdigit() for c in body)
        if body == "0":
            body = d
        else:
            if ndig >= MAX_DIGITS:
                return
            body += d
        self.entry = ("-" if neg else "") + body
        self.value = Fraction(Decimal(self.entry))

    def point(self):
        if self.error or self.after_eq or self.entry is None or self.cur_text is not None:
            self._start_entry()
        if "." not in self.entry:
            self.entry += "."

    def backspace(self):
        if self.error:
            self.clear()
            return
        if self.after_eq:
            self.eq_expr = ""
            return
        if self.entry is None:
            return
        e = self.entry[:-1]
        if e in ("", "-", "-0"):
            e = "0"
        self.entry = e
        self.value = Fraction(Decimal(e))

    def negate(self):
        if self.error:
            return
        if self.entry is not None and not self.after_eq:
            if self.entry.startswith("-"):
                self.entry = self.entry[1:]
            elif self.entry not in ("0",):
                self.entry = "-" + self.entry
            self.value = Fraction(Decimal(self.entry))
            return
        self.apply_unary("negate")

    def apply_unary(self, kind):
        if self.error:
            return
        x = self.value
        operand = self.cur_text if self.cur_text is not None else fmt_number(x, group=False)
        if self.after_eq:
            self.after_eq = False
            self.parts = []
            self.left = None
            self.op = None
        text = UNARY[kind] % operand
        try:
            r = unary(kind, x)
        except CalcError as e:
            prefix = " ".join(self.parts)
            self._fail(str(e), (prefix + " " if prefix else "") + text)
            return
        self.value = r
        self.entry = None
        self.cur_text = text
        self.has_operand = True

    def percent(self):
        if self.error:
            return
        if self.after_eq:
            self.after_eq = False
            self.parts = []
            self.op = None
        if self.op in ("+", "-"):
            r = self.left * self.value / 100
        elif self.op in ("*", "/"):
            r = self.value / 100
        else:
            r = Fraction(0)
        try:
            r = check(r)
        except CalcError as e:
            self._fail(str(e))
            return
        self.value = r
        self.entry = None
        self.cur_text = fmt_number(r, group=False)
        self.has_operand = True

    def operator(self, op):
        if self.error:
            return
        sym = OP_SYMBOL[op]
        if self.after_eq:
            self.after_eq = False
            self.left = self.value
            self.parts = [fmt_number(self.value, group=False), sym]
        elif self.op is not None and not self.has_operand:
            self.parts[-1] = sym
        else:
            operand = self.cur_text if self.cur_text is not None else fmt_number(self.value, group=False)
            if self.op is not None:
                try:
                    r = binary(self.left, self.op, self.value)
                except CalcError as e:
                    self._fail(str(e), " ".join(self.parts + [operand]))
                    return
                self.left = r
                self.value = r
            else:
                self.left = self.value
            self.parts = self.parts + [operand, sym]
        self.op = op
        self.entry = None
        self.cur_text = None
        self.has_operand = False

    def equals(self):
        if self.error:
            self.clear()
            return
        if self.op is not None:
            right = self.value
            rtext = self.cur_text if self.cur_text is not None else fmt_number(right, group=False)
            expr = " ".join(self.parts + [rtext]) + " ="
            try:
                r = binary(self.left, self.op, right)
            except CalcError as e:
                self._fail(str(e), expr)
                self.parts, self.op = [], None
                return
            self.last_op, self.last_operand = self.op, right
        elif self.last_op is not None:
            left = self.value
            expr = "%s %s %s =" % (self.cur_text if self.cur_text is not None and not self.after_eq else fmt_number(left, group=False),
                                   OP_SYMBOL[self.last_op], fmt_number(self.last_operand, group=False))
            try:
                r = binary(left, self.last_op, self.last_operand)
            except CalcError as e:
                self._fail(str(e), expr)
                return
        else:
            text = self.cur_text if self.cur_text is not None else fmt_number(self.value, group=False)
            expr = text + " ="
            r = self.value
            if self.cur_text is None:
                self.eq_expr = expr
                self.after_eq = True
                self.entry = None
                self.parts = []
                return
        self.history.add(expr, fmt_number(r), r)
        self.value = r
        self.entry = None
        self.cur_text = None
        self.parts = []
        self.op = None
        self.left = None
        self.eq_expr = expr
        self.after_eq = True
        self.has_operand = True

    def set_value(self, v, expr=None):
        """A value from memory, history or the clipboard becomes the current operand."""
        if self.error:
            self.clear()
        if expr is not None:
            keep = (self.last_op, self.last_operand)
            self.clear()
            self.last_op, self.last_operand = keep
            self.value = Fraction(v)
            self.entry = None
            self.eq_expr = expr
            self.after_eq = True
            return
        if self.after_eq:
            keep = (self.last_op, self.last_operand)
            self.clear()
            self.last_op, self.last_operand = keep
        self.value = Fraction(v)
        self.entry = None
        self.cur_text = None
        self.has_operand = True

    # ---- memory
    def mem_store(self):
        if not self.error:
            self.memory.store(self.value)
            self._mem_done()

    def mem_add(self, sign=1, index=0):
        if not self.error:
            self.memory.add(self.value, index, sign)
            self._mem_done()

    def mem_recall(self, index=0):
        v = self.memory.recall(index)
        if v is not None:
            self.set_value(v)

    def _mem_done(self):
        # the classic calculator: after MS / M+ the next digit starts a new number
        if self.entry is not None:
            self.entry = None

    # ---- generic key entry used by tests and the GUI
    def press(self, key):
        """One key by name: digits, '.', '+', '-', '*', '/', '=', '%', 'C', 'CE', 'BS',
        'neg', 'sqrt', 'sqr', 'recip'."""
        if key.isdigit() and len(key) == 1:
            self.digit(key)
        elif key == ".":
            self.point()
        elif key in OP_SYMBOL:
            self.operator(key)
        elif key == "=":
            self.equals()
        elif key == "%":
            self.percent()
        elif key == "C":
            self.clear()
        elif key == "CE":
            self.clear_entry()
        elif key == "BS":
            self.backspace()
        elif key == "neg":
            self.negate()
        elif key in ("sqrt", "sqr", "recip"):
            self.apply_unary(key)
        else:
            raise ValueError(key)

    def run(self, keys):
        """Space-separated keys; a number token ('12.5') is typed digit by digit."""
        for k in keys.split():
            if len(k) > 1 and all(c.isdigit() or c == "." for c in k):
                for c in k:
                    self.press(c)
            else:
                self.press(k)
        return self.display


def entry_text(entry):
    neg = entry.startswith("-")
    body = entry[1:] if neg else entry
    mant, e, ex = body.partition("e")
    ip, dot, fp = mant.partition(".")
    return ("-" if neg else "") + group_int(ip) + dot + fp + (("e" + ex) if e else "")


# ------------------------------------------------------------------ Programmer

WORD_BITS = {"QWORD": 64, "DWORD": 32, "WORD": 16, "BYTE": 8}
BASES = {"HEX": 16, "DEC": 10, "OCT": 8, "BIN": 2}
SHIFT_MODES = ("arithmetic", "logical", "rotate", "rotate_carry")
# Classic calculator precedence (CalcEngine rgbPrec): OR XOR NOR < AND NAND < + - < shifts, Mod, × ÷
PREC = {"OR": 0, "XOR": 0, "NOR": 0, "AND": 1, "NAND": 1, "+": 2, "-": 2,
        "LSH": 3, "RSH": 3, "MOD": 3, "*": 3, "/": 3}
PROG_SYMBOL = {"+": "+", "-": MINUS, "*": TIMES, "/": DIVIDE, "MOD": "Mod", "AND": "AND", "OR": "OR",
               "XOR": "XOR", "NAND": "NAND", "NOR": "NOR", "LSH": "Lsh", "RSH": "Rsh"}


def wrap(v, bits):
    m = 1 << bits
    v &= m - 1
    return v - m if v >> (bits - 1) else v


def to_unsigned(v, bits):
    return v & ((1 << bits) - 1)


def fmt_base(v, base, bits, group=True):
    """Value in a base: DEC is signed with commas, the others show the bit pattern."""
    if base == 10:
        s = str(v)
        if group:
            neg = s.startswith("-")
            s = ("-" if neg else "") + group_int(s.lstrip("-"))
        return s
    u = to_unsigned(v, bits)
    if base == 16:
        s = "%X" % u
        return group_int(s, " ", 4) if group else s
    if base == 8:
        s = "%o" % u
        return group_int(s, " ", 3) if group else s
    s = bin(u)[2:]
    return group_int(s, " ", 4) if group else s


def prog_binary(a, op, b, bits, shift_mode="arithmetic"):
    if op == "+":
        r = a + b
    elif op == "-":
        r = a - b
    elif op == "*":
        r = a * b
    elif op in ("/", "MOD"):
        if b == 0:
            raise CalcError(ERR_DIV0)
        q = abs(a) // abs(b)
        if (a < 0) != (b < 0):
            q = -q
        r = q if op == "/" else a - b * q
    elif op == "AND":
        r = a & b
    elif op == "OR":
        r = a | b
    elif op == "XOR":
        r = a ^ b
    elif op == "NAND":
        r = ~(a & b)
    elif op == "NOR":
        r = ~(a | b)
    elif op in ("LSH", "RSH"):
        n = to_unsigned(b, bits)
        if op == "LSH":
            r = 0 if n >= bits else a << n
        elif shift_mode == "logical":
            r = 0 if n >= bits else to_unsigned(a, bits) >> n
        else:
            r = (-1 if a < 0 else 0) if n >= bits else a >> n
    else:
        raise ValueError(op)
    return wrap(r, bits)


class ProgrammerCalc:
    """Integer calculator with word sizes, bases, precedence and parentheses."""

    def __init__(self, memory=None, history=None):
        self.word = "QWORD"
        self.base = "DEC"
        self.shift_mode = "arithmetic"
        self.carry = 0
        self.memory = memory or Memory()
        self.history = history or History()
        self.clear()

    @property
    def bits(self):
        return WORD_BITS[self.word]

    @property
    def radix(self):
        return BASES[self.base]

    def clear(self):
        self.value = 0
        self.entry = "0"
        self.cur_text = None
        self.has_operand = True
        self.frames = [([], [])]       # (values, ops) per open parenthesis level
        self.active = False            # an operator or parenthesis was used since the last =
        self.parts = []
        self.last_op = None
        self.last_operand = None
        self.after_eq = False
        self.eq_expr = ""
        self.error = None
        self.carry = 0

    def clear_entry(self):
        if self.error or self.after_eq:
            self.clear()
            return
        self.value = 0
        self.entry = "0"
        self.cur_text = None
        self.has_operand = True

    @property
    def entering(self):
        """True while a number is being typed (the C key shows CE then)."""
        return self.entry is not None and self.entry != "0" and not self.after_eq

    # ---- views
    @property
    def display(self):
        if self.error:
            return self.error
        return fmt_base(self.value, self.radix, self.bits)

    def in_base(self, base):
        return fmt_base(self.value, BASES[base], self.bits)

    @property
    def expression(self):
        if self.after_eq:
            return self.eq_expr
        parts = list(self.parts)
        if self.cur_text is not None:
            parts.append(self.cur_text)
        t = " ".join(parts) + (" " if self.parts and self.cur_text is None and self.parts[-1] != "(" else "")
        return t.replace("( ", "(")

    def _num(self, v):
        return fmt_base(v, self.radix, self.bits, group=False)

    def _fail(self, msg, expr=None):
        self.error = msg
        self.entry = None
        self.value = 0
        if expr is not None:
            self.eq_expr = expr
            self.after_eq = True

    # ---- input
    def digit_allowed(self, d):
        return int(d, 16) < self.radix

    def digit(self, d):
        d = d.upper()
        if not self.digit_allowed(d):
            return False
        if self.error or self.after_eq:
            self.clear()
        if self.entry is None or self.cur_text is not None:
            self.entry = "0"
            self.cur_text = None
        neg = self.entry.startswith("-")
        body = self.entry.lstrip("-")
        body = d if body == "0" else body + d
        n = int(body, self.radix)
        if self.base == "DEC":
            if n > (1 << (self.bits - 1)) - 1 + (1 if neg else 0):
                return False
            v = -n if neg else n
        else:
            if n >> self.bits:
                return False
            v = wrap(n, self.bits)
        self.entry = ("-" if neg else "") + body
        self.value = v
        self.has_operand = True
        return True

    def backspace(self):
        if self.error:
            self.clear()
            return
        if self.after_eq:
            self.eq_expr = ""
            return
        if self.entry is None:
            return
        neg = self.entry.startswith("-")
        body = self.entry.lstrip("-")[:-1] or "0"
        if body == "0":
            neg = False
        self.entry = ("-" if neg else "") + body
        n = int(body, self.radix)
        self.value = wrap(-n if neg else n, self.bits)

    def _unary_apply(self, name, fn):
        if self.error:
            return
        operand = self.cur_text if self.cur_text is not None else self._num(self.value)
        if self.after_eq:
            self.after_eq = False
            self.parts = []
            self.frames = [([], [])]
        self.value = wrap(fn(self.value), self.bits)
        self.entry = None
        self.cur_text = "%s(%s)" % (name, operand)
        self.has_operand = True

    def negate(self):
        if self.error:
            return
        if self.entry is not None and not self.after_eq and self.cur_text is None:
            if self.base == "DEC":
                if self.entry.startswith("-"):
                    self.entry = self.entry[1:]
                elif self.entry != "0":
                    self.entry = "-" + self.entry
                self.value = wrap(-self.value, self.bits)
                return
        self._unary_apply("negate", lambda v: -v)

    def bit_not(self):
        self._unary_apply("NOT", lambda v: ~v)

    def rotate(self, left):
        bits = self.bits
        mode = self.shift_mode

        def rot(v):
            u = to_unsigned(v, bits)
            if mode == "rotate_carry":
                if left:
                    c = u >> (bits - 1)
                    u = ((u << 1) | self.carry) & ((1 << bits) - 1)
                else:
                    c = u & 1
                    u = (u >> 1) | (self.carry << (bits - 1))
                self.carry = c
                return u
            if left:
                return ((u << 1) | (u >> (bits - 1))) & ((1 << bits) - 1)
            return (u >> 1) | ((u & 1) << (bits - 1))
        self._unary_apply("RoL" if left else "RoR", rot)

    def toggle_bit(self, i):
        if self.error:
            self.clear()
        if i >= self.bits:
            return
        if self.after_eq:
            keep = (self.last_op, self.last_operand)
            self.clear()
            self.last_op, self.last_operand = keep
        self.value = wrap(self.value ^ (1 << i), self.bits)
        self.entry = None
        self.cur_text = None
        self.has_operand = True

    def _reduce(self, vals, ops, min_prec=-1):
        while ops and PREC[ops[-1]] >= min_prec:
            op = ops.pop()
            b = vals.pop()
            a = vals.pop()
            r = prog_binary(a, op, b, self.bits, self.shift_mode)
            self.last_op, self.last_operand = op, b
            vals.append(r)

    def operator(self, op):
        if self.error:
            return
        sym = PROG_SYMBOL[op]
        vals, ops = self.frames[-1]
        if self.after_eq:
            self.after_eq = False
            self.frames = [([self.value], [op])]
            self.parts = [self._num(self.value), sym]
            self.active = True
        elif ops and not self.has_operand and len(vals) == len(ops):
            ops[-1] = op
            self.parts[-1] = sym
        else:
            operand = self.cur_text if self.cur_text is not None else self._num(self.value)
            vals.append(self.value)
            try:
                self._reduce(vals, ops, PREC[op])
            except CalcError as e:
                self._fail(str(e), " ".join(self.parts + [operand]))
                return
            ops.append(op)
            self.value = vals[-1]
            self.parts = self.parts + [operand, sym]
            self.active = True
        self.entry = None
        self.cur_text = None
        self.has_operand = False

    def open_paren(self):
        if self.error:
            return
        if self.after_eq:
            self.clear()
        if self.has_operand and (self.entry not in (None, "0") or self.cur_text is not None):
            # a number was typed: the classic calculator starts the group anyway and drops the number
            self.entry = "0"
            self.cur_text = None
        self.frames.append(([], []))
        self.parts.append("(")
        self.active = True
        self.value = 0
        self.entry = "0"
        self.has_operand = True

    @property
    def open_parens(self):
        return len(self.frames) - 1

    def close_paren(self):
        if self.error or len(self.frames) < 2:
            return
        vals, ops = self.frames[-1]
        operand = self.cur_text if self.cur_text is not None else self._num(self.value)
        vals.append(self.value)
        try:
            self._reduce(vals, ops)
        except CalcError as e:
            self._fail(str(e), " ".join(self.parts + [operand, ")"]))
            return
        self.frames.pop()
        inner = []
        depth = 0
        # the group's text becomes the current operand: "( 1 + 2 )"
        for i in range(len(self.parts) - 1, -1, -1):
            if self.parts[i] == ")":
                depth += 1
            elif self.parts[i] == "(":
                if depth == 0:
                    inner = self.parts[i:]
                    self.parts = self.parts[:i]
                    break
                depth -= 1
        self.value = vals[-1]
        self.entry = None
        self.cur_text = "(" + " ".join(inner[1:] + [operand]) + ")"
        self.has_operand = True

    def equals(self):
        if self.error:
            self.clear()
            return
        has_ops = self.active
        if has_ops:
            while len(self.frames) > 1:
                self.close_paren()
                if self.error:
                    return
            vals, ops = self.frames[0]
            operand = self.cur_text if self.cur_text is not None else self._num(self.value)
            expr = " ".join(self.parts + [operand]) + " ="
            vals.append(self.value)
            try:
                self._reduce(vals, ops)
            except CalcError as e:
                self._fail(str(e), expr)
                self.frames = [([], [])]
                self.parts = []
                return
            r = vals[-1]
        elif self.last_op is not None:
            left = self.value
            expr = "%s %s %s =" % (self._num(left), PROG_SYMBOL[self.last_op], self._num(self.last_operand))
            try:
                r = prog_binary(left, self.last_op, self.last_operand, self.bits, self.shift_mode)
            except CalcError as e:
                self._fail(str(e), expr)
                return
        else:
            text = self.cur_text if self.cur_text is not None else self._num(self.value)
            expr = text + " ="
            r = self.value
        if has_ops or self.last_op is not None or self.cur_text is not None:
            self.history.add(expr, fmt_base(r, self.radix, self.bits), r)
        self.value = r
        self.frames = [([], [])]
        self.parts = []
        self.active = False
        self.entry = None
        self.cur_text = None
        self.eq_expr = expr
        self.after_eq = True
        self.has_operand = True

    def set_base(self, base):
        self.base = base
        if self.entry is not None:
            self.entry = None if self.value else "0"
            if self.value:
                self.cur_text = None

    def set_word(self, word):
        self.word = word
        b = self.bits
        self.value = wrap(self.value, b)
        for vals, _ops in self.frames:
            vals[:] = [wrap(v, b) for v in vals]
        if self.last_operand is not None:
            self.last_operand = wrap(self.last_operand, b)
        self.memory.items[:] = [Fraction(wrap(int(v), b)) for v in self.memory.items]
        if self.entry is not None:
            self.entry = None if self.value else "0"
        self.carry = 0

    def set_value(self, v, expr=None):
        if self.error:
            self.clear()
        v = wrap(int(v), self.bits)
        if expr is not None:
            keep = (self.last_op, self.last_operand)
            self.clear()
            self.last_op, self.last_operand = keep
            self.value = v
            self.entry = None
            self.eq_expr = expr
            self.after_eq = True
            return
        if self.after_eq:
            keep = (self.last_op, self.last_operand)
            self.clear()
            self.last_op, self.last_operand = keep
        self.value = v
        self.entry = None
        self.cur_text = None
        self.has_operand = True

    def parse(self, text):
        """Pasted text in the current base (spaces, commas, 0x / h, 0b, 0o accepted)."""
        t = text.strip().replace(" ", "").replace(",", "").replace("_", "").replace(MINUS, "-")
        neg = t.startswith("-")
        t = t.lstrip("-+")
        radix = self.radix
        low = t.lower()
        if low.startswith("0x"):
            radix, t = 16, t[2:]
        elif low.startswith("0b") and self.base != "HEX":
            radix, t = 2, t[2:]
        elif low.startswith("0o"):
            radix, t = 8, t[2:]
        elif low.endswith("h") and self.base == "HEX":
            t = t[:-1]
        if not t or len(t) > 70:
            return None
        try:
            n = int(t, radix)
        except ValueError:
            return None
        if n >> self.bits:
            return None
        return wrap(-n if neg else n, self.bits)

    # ---- memory
    def mem_store(self):
        if not self.error:
            self.memory.store(self.value)
            if self.entry is not None:
                self.entry = None

    def mem_add(self, sign=1, index=0):
        if not self.error:
            if not self.memory.items:
                self.memory.items.insert(0, Fraction(0))
                index = 0
            self.memory.items[index] = Fraction(wrap(int(self.memory.items[index]) + sign * self.value, self.bits))
            self.memory.changed()

    def mem_recall(self, index=0):
        v = self.memory.recall(index)
        if v is not None:
            self.set_value(int(v))

    def press(self, key):
        """Key names: hex digits, + - * / MOD AND OR XOR NAND NOR LSH RSH, NOT, neg, ( ) = CLR CE BS,
        ROL ROR (C is the hex digit; CLR is the C key)."""
        k = key.upper()
        if k == "CLR":
            self.clear()
        elif k == "CE":
            self.clear_entry()
        elif len(k) == 1 and k in "0123456789ABCDEF":
            self.digit(k)
        elif k in PROG_SYMBOL:
            if k in ("LSH", "RSH") and self.shift_mode in ("rotate", "rotate_carry"):
                self.rotate(k == "LSH")
            else:
                self.operator(k)
        elif k == "NOT":
            self.bit_not()
        elif k == "NEG":
            self.negate()
        elif k == "ROL":
            self.rotate(True)
        elif k == "ROR":
            self.rotate(False)
        elif k == "(":
            self.open_paren()
        elif k == ")":
            self.close_paren()
        elif k == "=":
            self.equals()
        elif k == "BS":
            self.backspace()
        else:
            raise ValueError(key)

    def run(self, keys):
        """Space-separated keys; a token of digits ('FF', '1010') is typed digit by digit."""
        for k in keys.split():
            if len(k) > 1 and all(c in "0123456789ABCDEFabcdef" for c in k) and k.upper() not in ("CE",):
                for c in k:
                    self.press(c)
            else:
                self.press(k)
        return self.display


# ------------------------------------------------------------------ Converter

def F(expr):
    """Exact factor from a small expression of decimal numbers: '28.4130625*5/24'."""
    total = None
    op = "*"
    num = ""
    for ch in expr.replace(" ", "") + "\0":
        if ch in "*/\0":
            v = Fraction(num)
            if total is None:
                total = v
            elif op == "*":
                total *= v
            else:
                total /= v
            op = ch
            num = ""
        else:
            num += ch
    return total


with localcontext() as _c:
    _c.prec = 60
    _PI = Fraction(Decimal("3.14159265358979323846264338327950288419716939937510582097494"))

_LB = F("0.45359237")
_G0 = F("9.80665")
_IN = F("0.0254")

# Each category: list of (unit name, factor to the base unit). Temperature is handled apart.
UNITS = {
    "Volume": [
        ("Milliliters", F("1")),
        ("Cubic centimeters", F("1")),
        ("Liters", F("1000")),
        ("Cubic meters", F("1000000")),
        ("Teaspoons (US)", F("3785.411784/768")),
        ("Tablespoons (US)", F("3785.411784/256")),
        ("Fluid ounces (US)", F("3785.411784/128")),
        ("Cups (US)", F("3785.411784/16")),
        ("Pints (US)", F("3785.411784/8")),
        ("Quarts (US)", F("3785.411784/4")),
        ("Gallons (US)", F("3785.411784")),
        ("Cubic inches", F("16.387064")),
        ("Cubic feet", F("28316.846592")),
        ("Cubic yards", F("764554.857984")),
        ("Teaspoons (UK)", F("28.4130625*5/24")),
        ("Tablespoons (UK)", F("28.4130625*5/8")),
        ("Fluid ounces (UK)", F("28.4130625")),
        ("Pints (UK)", F("568.26125")),
        ("Quarts (UK)", F("1136.5225")),
        ("Gallons (UK)", F("4546.09")),
    ],
    "Length": [
        ("Nanometers", F("0.000000001")),
        ("Microns", F("0.000001")),
        ("Millimeters", F("0.001")),
        ("Centimeters", F("0.01")),
        ("Meters", F("1")),
        ("Kilometers", F("1000")),
        ("Inches", _IN),
        ("Feet", F("0.3048")),
        ("Yards", F("0.9144")),
        ("Miles", F("1609.344")),
        ("Nautical miles", F("1852")),
    ],
    "Weight and mass": [
        ("Carats", F("0.0002")),
        ("Milligrams", F("0.000001")),
        ("Centigrams", F("0.00001")),
        ("Decigrams", F("0.0001")),
        ("Grams", F("0.001")),
        ("Dekagrams", F("0.01")),
        ("Hectograms", F("0.1")),
        ("Kilograms", F("1")),
        ("Metric tonnes", F("1000")),
        ("Ounces", _LB / 16),
        ("Pounds", _LB),
        ("Stone", _LB * 14),
        ("Short tons (US)", _LB * 2000),
        ("Long tons (UK)", _LB * 2240),
    ],
    "Temperature": [
        ("Celsius", None),
        ("Fahrenheit", None),
        ("Kelvin", None),
    ],
    "Energy": [
        ("Electron volts", F("0.0000000000000000001602176634")),
        ("Joules", F("1")),
        ("Kilojoules", F("1000")),
        ("Thermal calories", F("4.184")),
        ("Food calories", F("4184")),
        ("Foot-pounds", F("0.3048") * _LB * _G0),
        ("British thermal units", F("1055.05585262")),
        ("Kilowatt-hours", F("3600000")),
    ],
    "Area": [
        ("Square millimeters", F("0.000001")),
        ("Square centimeters", F("0.0001")),
        ("Square meters", F("1")),
        ("Hectares", F("10000")),
        ("Square kilometers", F("1000000")),
        ("Square inches", _IN * _IN),
        ("Square feet", F("0.3048*0.3048")),
        ("Square yards", F("0.9144*0.9144")),
        ("Acres", F("4046.8564224")),
        ("Square miles", F("1609.344*1609.344")),
    ],
    "Speed": [
        ("Centimeters per second", F("0.01")),
        ("Meters per second", F("1")),
        ("Kilometers per hour", F("1000/3600")),
        ("Feet per second", F("0.3048")),
        ("Miles per hour", F("1609.344/3600")),
        ("Knots", F("1852/3600")),
        ("Mach", F("340.3")),
    ],
    "Time": [
        ("Microseconds", F("0.000001")),
        ("Milliseconds", F("0.001")),
        ("Seconds", F("1")),
        ("Minutes", F("60")),
        ("Hours", F("3600")),
        ("Days", F("86400")),
        ("Weeks", F("604800")),
        ("Years", F("31536000")),
    ],
    "Power": [
        ("Watts", F("1")),
        ("Kilowatts", F("1000")),
        ("Horsepower (US)", F("550*0.3048") * _LB * _G0),
        ("Foot-pounds/minute", F("0.3048/60") * _LB * _G0),
        ("BTUs/minute", F("1055.05585262/60")),
    ],
    "Data": [
        ("Bits", F("1")), ("Nibble", F("4")), ("Bytes", F("8")),
        ("Kilobits", F("1000")), ("Kibibits", F("1024")),
        ("Kilobytes", F("8000")), ("Kibibytes", F("8192")),
        ("Megabits", F("1000") ** 2), ("Mebibits", F("1024") ** 2),
        ("Megabytes", 8 * F("1000") ** 2), ("Mebibytes", 8 * F("1024") ** 2),
        ("Gigabits", F("1000") ** 3), ("Gibibits", F("1024") ** 3),
        ("Gigabytes", 8 * F("1000") ** 3), ("Gibibytes", 8 * F("1024") ** 3),
        ("Terabits", F("1000") ** 4), ("Tebibits", F("1024") ** 4),
        ("Terabytes", 8 * F("1000") ** 4), ("Tebibytes", 8 * F("1024") ** 4),
        ("Petabits", F("1000") ** 5), ("Pebibits", F("1024") ** 5),
        ("Petabytes", 8 * F("1000") ** 5), ("Pebibytes", 8 * F("1024") ** 5),
        ("Exabits", F("1000") ** 6), ("Exbibits", F("1024") ** 6),
        ("Exabytes", 8 * F("1000") ** 6), ("Exbibytes", 8 * F("1024") ** 6),
        ("Zetabits", F("1000") ** 7), ("Zebibits", F("1024") ** 7),
        ("Zetabytes", 8 * F("1000") ** 7), ("Zebibytes", 8 * F("1024") ** 7),
        ("Yottabits", F("1000") ** 8), ("Yobibits", F("1024") ** 8),
        ("Yottabytes", 8 * F("1000") ** 8), ("Yobibytes", 8 * F("1024") ** 8),
    ],
    "Pressure": [
        ("Atmospheres", F("101325")),
        ("Bars", F("100000")),
        ("Kilopascals", F("1000")),
        ("Millimeters of mercury", F("101325/760")),
        ("Pascals", F("1")),
        ("Pounds per square inch", _LB * _G0 / (_IN * _IN)),
    ],
    "Angle": [
        ("Degrees", F("1")),
        ("Radians", 180 / _PI),
        ("Gradians", F("0.9")),
    ],
}

CATEGORIES = list(UNITS)

# default (from, to) per category, as the classic calculator opens them
DEFAULT_UNITS = {
    "Volume": ("Milliliters", "Cups (US)"),
    "Length": ("Inches", "Centimeters"),
    "Weight and mass": ("Pounds", "Kilograms"),
    "Temperature": ("Fahrenheit", "Celsius"),
    "Energy": ("Food calories", "Kilojoules"),
    "Area": ("Square feet", "Square meters"),
    "Speed": ("Miles per hour", "Kilometers per hour"),
    "Time": ("Hours", "Minutes"),
    "Power": ("Kilowatts", "Horsepower (US)"),
    "Data": ("Gigabytes", "Megabytes"),
    "Pressure": ("Atmospheres", "Bars"),
    "Angle": ("Degrees", "Radians"),
}


def unit_names(category):
    return [u for u, _f in UNITS[category]]


def _factor(category, unit):
    for u, f in UNITS[category]:
        if u == unit:
            return f
    raise KeyError(unit)


def _to_kelvin(unit, v):
    if unit == "Celsius":
        return v + F("273.15")
    if unit == "Fahrenheit":
        return (v + F("459.67")) * 5 / 9
    if unit == "Kelvin":
        return v
    raise KeyError(unit)


def _from_kelvin(unit, k):
    if unit == "Celsius":
        return k - F("273.15")
    if unit == "Fahrenheit":
        return k * 9 / 5 - F("459.67")
    if unit == "Kelvin":
        return k
    raise KeyError(unit)


def convert(category, value, src, dst):
    value = Fraction(value)
    if category == "Temperature":
        return _from_kelvin(dst, _to_kelvin(src, value))
    return value * _factor(category, src) / _factor(category, dst)


CONV_DIGITS = 15


def fmt_conv(fr):
    return fmt_number(fr, sig=CONV_DIGITS)


class ConverterState:
    """Input value (top) and result (bottom) of one category."""

    def __init__(self, category="Length"):
        self.units = {c: list(DEFAULT_UNITS[c]) for c in CATEGORIES}
        self.set_category(category)

    def set_category(self, category):
        self.category = category
        self.entry = "0"

    @property
    def src(self):
        return self.units[self.category][0]

    @property
    def dst(self):
        return self.units[self.category][1]

    def set_units(self, src=None, dst=None):
        u = self.units[self.category]
        if src is not None:
            u[0] = src
        if dst is not None:
            u[1] = dst

    @property
    def value(self):
        return Fraction(Decimal(self.entry))

    @property
    def result(self):
        return convert(self.category, self.value, self.src, self.dst)

    @property
    def input_text(self):
        return entry_text(self.entry)

    @property
    def output_text(self):
        return fmt_conv(self.result)

    @property
    def negative_allowed(self):
        return self.category == "Temperature"

    def digit(self, d):
        if "e" in self.entry:
            self.entry = str(d)
            return
        neg = self.entry.startswith("-")
        body = self.entry.lstrip("-")
        ndig = sum(c.isdigit() for c in body.lstrip("0.")) if body.startswith("0") else sum(c.isdigit() for c in body)
        if body == "0":
            body = str(d)
        elif ndig >= MAX_DIGITS:
            return
        else:
            body += str(d)
        self.entry = ("-" if neg else "") + body

    def point(self):
        if "e" in self.entry:
            self.entry = "0."
            return
        if "." not in self.entry:
            self.entry += "."

    def backspace(self):
        e = self.entry[:-1]
        if e.endswith(("e+", "e-", "e")):
            e = e.rpartition("e")[0]
        if e in ("", "-", "-0"):
            e = "0"
        self.entry = e

    def clear_entry(self):
        self.entry = "0"

    def negate(self):
        if not self.negative_allowed:
            return
        if self.entry.startswith("-"):
            self.entry = self.entry[1:]
        elif self.entry != "0":
            self.entry = "-" + self.entry

    def swap(self):
        """The result becomes the input with the units swapped (the classic calculator: click the other value)."""
        r = self.result
        u = self.units[self.category]
        u[0], u[1] = u[1], u[0]
        self.entry = entry_from_value(r)

    def set_value(self, fr):
        self.entry = entry_from_value(fr)


def entry_from_value(fr):
    s = fmt_number(fr, sig=CONV_DIGITS, group=False)
    if "e" in s:
        with localcontext() as c:
            c.prec = 40
            fixed = format(to_decimal(Fraction(fr)).normalize(), "f")
        if "." in fixed:
            fixed = fixed.rstrip("0").rstrip(".") or "0"
        if fixed != "0" and len(fixed.replace("-", "").replace(".", "")) <= MAX_DIGITS:
            return fixed
    return s


# ------------------------------------------------------------------ expression (nfua-calc --eval)

import re as _re

_TOKEN = _re.compile(r"""\s*(?:
    (?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<word>[A-Za-z]+)
  | (?P<op>\*\*|[-+*/^%()×÷−·√∛xX!π|])
)""", _re.X)
EVAL_MAX = 300


def _tokens(text):
    out, pos = [], 0
    text = text.rstrip()
    if text.endswith("="):
        text = text[:-1]
    while pos < len(text.rstrip()):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ValueError("unexpected %r" % text[pos:].strip()[:10])
        pos = m.end()
        if m.group("num"):
            out.append(("num", Fraction(Decimal(m.group("num").replace(",", "")))))
        elif m.group("word"):
            w = m.group("word").lower()
            if w in ("x",):
                out.append(("op", "*"))
            elif w in ("sqrt", "of", "mod") or w in EVAL_FUNCS or w in ("pi", "e"):
                out.append(("word", w))
            else:
                raise ValueError("unknown word %r" % m.group("word"))
        else:
            o = m.group("op")
            out.append(("op", {"×": "*", "·": "*", "X": "*", "x": "*", "÷": "/", "−": "-", "**": "^"}.get(o, o)))
    return out


def _power(a, b):
    if b.denominator == 1:
        e = b.numerator
        if a == 0 and e < 0:
            raise CalcError(ERR_DIV0)
        if abs(e) > 100000 or (a != 0 and abs(e) * max(1, math.log10(max(abs(a.numerator), abs(a.denominator), 1))) > 20000):
            raise CalcError(ERR_OVERFLOW)
        return check(a ** e)
    if b.denominator == 2 and a >= 0:
        return _power(frac_sqrt(a), Fraction(b.numerator))
    if a < 0:
        raise CalcError(ERR_INVALID)
    if a == 0:
        return Fraction(0)
    with localcontext() as c:
        c.prec = 64
        try:
            return check(Fraction(to_decimal(a, 70) ** to_decimal(b, 70)))
        except ArithmeticError:
            raise CalcError(ERR_OVERFLOW)


def _sc():
    import scientific
    return scientific


# --eval function words -> scientific.unary names (angles in DEG unless --angle says otherwise)
EVAL_FUNCS = {"ln": "ln", "log": "log", "lg": "log", "exp": "powe", "abs": "abs", "floor": "floor",
              "ceil": "ceil", "fact": "fact", "cbrt": "cbrt"}
for _t in ("sin", "cos", "tan", "sec", "csc", "cot"):
    EVAL_FUNCS[_t] = _t
    EVAL_FUNCS["a" + _t] = EVAL_FUNCS["arc" + _t] = "a" + _t
    EVAL_FUNCS[_t + "h"] = _t + "h"
    EVAL_FUNCS["a" + _t + "h"] = EVAL_FUNCS["arc" + _t + "h"] = "a" + _t + "h"


class _Parser:
    def __init__(self, toks, angle="DEG"):
        self.t, self.i = toks, 0
        self.angle = angle

    def peek(self, kind=None, val=None):
        if self.i >= len(self.t):
            return False
        k, v = self.t[self.i]
        return (kind is None or k == kind) and (val is None or v == val)

    def take(self, kind, val=None):
        if not self.peek(kind, val):
            raise ValueError("expected %s" % (val or kind))
        self.i += 1
        return self.t[self.i - 1][1]

    def expr(self):
        v = self.term()
        while self.peek("op", "+") or self.peek("op", "-"):
            op = self.take("op")
            r = self.term()
            v = binary(v, op, r)
        return v

    def term(self):
        v = self.unary()
        while True:
            if self.peek("op", "*") or self.peek("op", "/"):
                op = self.take("op")
                v = binary(v, op, self.unary())
            elif self.peek("word", "mod"):
                self.take("word")
                b = self.unary()
                if b == 0:
                    raise CalcError(ERR_DIV0)
                v = check(v - b * math.trunc(v / b))          # sign of the dividend, as Mod in the classic calculator
            else:
                return v

    def unary(self):
        if self.peek("op", "-"):
            self.take("op")
            return -self.unary()
        if self.peek("op", "+"):
            self.take("op")
            return self.unary()
        return self.power()

    def power(self):
        v = self.postfix()
        if self.peek("op", "^"):
            self.take("op")
            v = _power(v, self.unary())          # right associative: 2^3^2 = 2^9
        return v

    def postfix(self):
        v = self.primary()
        while self.peek("op", "!"):
            self.take("op")
            v = _sc().factorial(v)
        while self.peek("op", "%"):
            self.take("op")
            if self.peek("word", "of"):              # 15% of 80
                self.take("word")
                return check(v / 100 * self.unary())
            v = v / 100
        return v

    def primary(self):
        if self.peek("num"):
            return self.take("num")
        if self.peek("word", "pi") or self.peek("op", "π"):
            self.i += 1
            return _sc().pi_frac()
        if self.peek("word", "e"):
            self.i += 1
            return _sc().e_frac()
        if self.peek("op", "∛"):
            self.i += 1
            return _sc().unary("cbrt", self.power())
        if self.peek("op", "|"):                     # |x|
            self.i += 1
            v = self.expr()
            self.take("op", "|")
            return abs(v)
        if self.peek("word") and self.t[self.i][1] in EVAL_FUNCS:
            name = EVAL_FUNCS[self.t[self.i][1]]
            self.i += 1
            return _sc().unary(name, self.power(), self.angle)
        if self.peek("op", "("):
            self.take("op")
            v = self.expr()
            self.take("op", ")")
            return v
        if self.peek("word", "sqrt") or self.peek("op", "√"):
            self.i += 1
            return unary("sqrt", self.power())
        raise ValueError("expected a number")


def evaluate(text, angle="DEG"):
    """A pure arithmetic expression -> exact Fraction (Standard engine: same digits, same errors).
    Numbers: 12, 1.5, .5, 1,234.5 (comma only as thousands groups), 1e3. Operators: + - * / ^ (**)
    × ÷ − ·, x between numbers, parentheses, % (postfix = /100; 'A% of B'), mod, sqrt(..) or √.
    Precedence: ^ > unary minus > * / mod > + -, so -2^2 = -4. ValueError: does not parse;
    CalcError: the Standard messages (Cannot divide by zero, Overflow, ...)."""
    if not text or len(text) > EVAL_MAX:
        raise ValueError("empty or too long")
    p = _Parser(_tokens(text), angle)
    if not p.t:
        raise ValueError("empty")
    v = p.expr()
    if p.i != len(p.t):
        raise ValueError("unexpected %s" % (p.t[p.i][1],))
    return check(v)


def eval_text(text):
    """evaluate() as the machine-form text of the display: '1234.5', '1.e+16' style, no grouping."""
    return fmt_number(evaluate(text), group=False)
