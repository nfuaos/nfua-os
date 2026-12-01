"""Scientific mode without any GUI: high-precision functions and the Scientific calculator.

Values are exact fractions (``Fraction``) like Standard; + − × ÷ mod and integer powers stay
exact. Transcendental functions are computed with ``decimal`` at WORK digits (60) and rounded to
KEEP (44) significant digits, so the display's 32 digits are right and textbook values come out
exact (sin 30° = 0.5, asin 0.5 = 30°, tan 45° = 1, log 1000 = 3). Standard library only.

The classic rules kept: real operator precedence and parentheses (unlike Standard's immediate
execution); errors "Cannot divide by zero", "Result is undefined", "Invalid input", "Overflow";
angles in DEG / RAD / GRAD; up to 32 significant digits; F-E forces scientific notation.
"""

import math
import random
from decimal import Decimal, DecimalException, Overflow, ROUND_FLOOR, localcontext
from fractions import Fraction

from engine import (CalcError, ERR_DIV0, ERR_INVALID, ERR_OVERFLOW, ERR_UNDEF, History, Memory, MINUS,
                    TIMES, DIVIDE, check, fmt_number, frac_sqrt, group_int, to_decimal, _sci)

WORK = 60
KEEP = 44
SCI_DIGITS = 32
ANGLES = ("DEG", "RAD", "GRAD")
FACT_MAX = 3249                   # 3249! < 10^10000 <= 3250!


# ------------------------------------------------------------------ decimal helpers

def _ctx(c, extra=0):
    c.prec = WORK + extra
    c.Emax = 999999
    c.Emin = -999999


def _D(fr):
    return to_decimal(Fraction(fr), WORK + 10)


def _F(d):
    """Decimal result -> Fraction rounded to KEEP significant digits; tiny residues -> 0."""
    if not d.is_finite():
        raise CalcError(ERR_OVERFLOW)
    if d == 0:
        return Fraction(0)
    with localcontext() as c:
        c.prec = KEEP
        c.Emax = 999999
        c.Emin = -999999
        r = +d
    return check(Fraction(r))


_PI = None


def pi_dec():
    global _PI
    if _PI is None:
        with localcontext() as c:
            _ctx(c, 15)

            def atan_inv(n):          # atan(1/n), Taylor
                x = Decimal(1) / n
                x2 = x * x
                term, s, k = x, x, 1
                eps = Decimal(10) ** -(WORK + 15)
                while abs(term) > eps:
                    term *= -x2
                    k += 2
                    s += term / k
                return s
            _PI = +(16 * atan_inv(5) - 4 * atan_inv(239))
    return _PI


PI = None


def pi_frac():
    global PI
    if PI is None:
        PI = _F(pi_dec())
    return PI


def e_frac():
    with localcontext() as c:
        _ctx(c)
        return _F(Decimal(1).exp())


def _sin_series(x):
    """sin(x) for |x| <= pi (Decimal, current context)."""
    x2 = x * x
    term, s, k = x, x, 1
    eps = Decimal(10) ** -(WORK + 8)
    while abs(term) > eps:
        term = -term * x2 / ((k + 1) * (k + 2))
        k += 2
        s += term
    return s


def _cos_series(x):
    x2 = x * x
    term, s, k = Decimal(1), Decimal(1), 0
    eps = Decimal(10) ** -(WORK + 8)
    while abs(term) > eps:
        term = -term * x2 / ((k + 1) * (k + 2))
        k += 2
        s += term
    return s


def _atan(x):
    """atan(x) for any x (Decimal, current context)."""
    if x < 0:
        return -_atan(-x)
    if x > 1:
        return pi_dec() / 2 - _atan(1 / x)
    halvings = 0
    while x > Decimal("0.1"):
        x = x / (1 + (1 + x * x).sqrt())
        halvings += 1
    x2 = x * x
    term, s, k = x, x, 1
    eps = Decimal(10) ** -(WORK + 8)
    while abs(term) > eps:
        term *= -x2
        k += 2
        s += term / k
    return s * (2 ** halvings)


# ------------------------------------------------------------------ angles

def _reduce_angle(x, unit):
    """(radians as Decimal, exact turn fraction or None). DEG and GRAD reduce exactly first, so
    multiples of 90° are recognised exactly."""
    if unit == "DEG":
        full = Fraction(360)
    elif unit == "GRAD":
        full = Fraction(400)
    else:
        full = None
    if full is not None:
        if abs(x) > 10 ** 400:
            raise CalcError(ERR_INVALID)
        r = x - full * math.floor(x / full)
        turn = r / full                                  # 0 <= turn < 1
        return pi_dec() * 2 * _D(turn), turn
    d = _D(x)
    if abs(d) > Decimal(10) ** 40:
        raise CalcError(ERR_INVALID)
    tp = pi_dec() * 2
    d = d - tp * (d / tp).to_integral_value(rounding=ROUND_FLOOR)
    return d, None


def _to_unit(rad, unit):
    """Radians (Decimal) -> the angle unit, as Fraction."""
    if unit == "DEG":
        return _F(rad * 180 / pi_dec())
    if unit == "GRAD":
        return _F(rad * 200 / pi_dec())
    return _F(rad)


def _sin_cos(x, unit):
    with localcontext() as c:
        _ctx(c, 10)
        rad, turn = _reduce_angle(Fraction(x), unit)
        if turn is not None and (turn * 4).denominator == 1:          # multiples of 90°
            q = int(turn * 4)
            return [(Fraction(0), Fraction(1)), (Fraction(1), Fraction(0)),
                    (Fraction(0), Fraction(-1)), (Fraction(-1), Fraction(0))][q]
        if rad > pi_dec():
            rad -= pi_dec() * 2
        s, co = _sin_series(rad), _cos_series(rad)
        return s, co


def _snap(d):
    """Residues of a 60-digit computation (sin π in RAD) -> 0."""
    if isinstance(d, Fraction):
        return d
    return Decimal(0) if abs(d) < Decimal(10) ** -(WORK - 8) else d


def trig(name, x, unit="DEG"):
    """sin cos tan sec csc cot of x in `unit`."""
    s, co = _sin_cos(x, unit)
    s, co = _snap(s), _snap(co)
    exact = isinstance(s, Fraction)
    one = Fraction(1) if exact else Decimal(1)
    num, den = {"sin": (s, one), "cos": (co, one), "tan": (s, co), "sec": (one, co), "csc": (one, s),
                "cot": (co, s)}[name]
    if den == 0:
        raise CalcError(ERR_INVALID)
    if exact:
        return check(num / den)
    with localcontext() as c:
        _ctx(c, 10)
        return _F(num / den)


def atrig(name, x, unit="DEG"):
    """Inverse: asin acos atan asec acsc acot -> angle in `unit`."""
    x = Fraction(x)
    if name in ("asec", "acsc"):
        if x == 0:
            raise CalcError(ERR_INVALID)
        x = 1 / x
        name = "acos" if name == "asec" else "asin"
    with localcontext() as c:
        _ctx(c, 10)
        if name == "acot":
            if x == 0:
                return _to_unit(pi_dec() / 2, unit)
            r = _atan(1 / _D(x))
            if x < 0:
                r += pi_dec()                      # the classic calculator: acot in (0, π)
            return _to_unit(r, unit)
        if name == "atan":
            return _to_unit(_atan(_D(x)), unit)
        if abs(x) > 1:
            raise CalcError(ERR_INVALID)
        if abs(x) == 1:
            a = pi_dec() / 2 * (1 if x > 0 else -1)
        else:
            d = _D(x)
            radicand = 1 - d * d
            if radicand <= 0:
                a = pi_dec() / 2 * (1 if x > 0 else -1)
            else:
                a = _atan(d / radicand.sqrt())
        if name == "acos":
            a = pi_dec() / 2 - a
        return _to_unit(a, unit)


def hyp(name, x):
    """sinh cosh tanh sech csch coth and their inverses (asinh ...)."""
    x = Fraction(x)
    with localcontext() as c:
        _ctx(c, 10)
        if name in ("sinh", "cosh", "tanh", "sech", "csch", "coth"):
            if abs(x) > 23100:
                if name in ("tanh", "coth"):
                    return Fraction(1 if x > 0 else -1)
                if name in ("sech", "csch"):
                    return Fraction(0)
                raise CalcError(ERR_OVERFLOW)
            d = _D(x)
            ep, em = d.exp(), (-d).exp()
            sh, ch = (ep - em) / 2, (ep + em) / 2
            if x == 0:
                sh = Decimal(0)
            num, den = {"sinh": (sh, 1), "cosh": (ch, 1), "tanh": (sh, ch), "sech": (1, ch),
                        "csch": (1, sh), "coth": (ch, sh)}[name]
            if den == 0:
                raise CalcError(ERR_INVALID)
            return _F(Decimal(num) / Decimal(den))
        if name in ("asech", "acsch", "acoth"):
            if x == 0:
                raise CalcError(ERR_INVALID)
            x = 1 / x
            name = {"asech": "acosh", "acsch": "asinh", "acoth": "atanh"}[name]
        d = _D(x)
        if name == "asinh":
            a = abs(d)
            r = (a + (a * a + 1).sqrt()).ln()
            return _F(r if x >= 0 else -r)
        if name == "acosh":
            if x < 1:
                raise CalcError(ERR_INVALID)
            return _F((d + (d * d - 1).sqrt()).ln())
        if name == "atanh":
            if abs(x) >= 1:
                raise CalcError(ERR_INVALID)
            if 1 - d == 0 or 1 + d == 0:
                raise CalcError(ERR_INVALID)
            return _F(((1 + d) / (1 - d)).ln() / 2)
    raise ValueError(name)


def ln(x):
    x = Fraction(x)
    if x <= 0:
        raise CalcError(ERR_INVALID)
    if x == 1:
        return Fraction(0)
    with localcontext() as c:
        _ctx(c, 10)
        return _F(_D(x).ln())


def log10(x):
    x = Fraction(x)
    if x <= 0:
        raise CalcError(ERR_INVALID)
    # exact powers of ten
    n, d = x.numerator, x.denominator
    if d == 1 and str(n).rstrip("0") == "1":
        return Fraction(len(str(n)) - 1)
    if n == 1 and str(d).rstrip("0") == "1":
        return Fraction(-(len(str(d)) - 1))
    with localcontext() as c:
        _ctx(c, 10)
        return _F(_D(x).log10())


def log_base(x, b):
    x, b = Fraction(x), Fraction(b)
    if x <= 0 or b <= 0 or b == 1:
        raise CalcError(ERR_INVALID)
    with localcontext() as c:
        _ctx(c, 10)
        den = _D(b).ln()
        if den == 0:
            raise CalcError(ERR_INVALID)
        return _F(_D(x).ln() / den)


def exp(x):
    x = Fraction(x)
    if x > 23100:
        raise CalcError(ERR_OVERFLOW)
    if x == 0:
        return Fraction(1)
    if x < -23100:
        return Fraction(0)
    with localcontext() as c:
        _ctx(c, 10)
        return _F(_D(x).exp())


def power(a, b):
    """a^b. Integer b exact; b = p/q with odd q on a negative base gives the real root."""
    a, b = Fraction(a), Fraction(b)
    if b.denominator == 1:
        e = b.numerator
        if a == 0:
            if e < 0:
                raise CalcError(ERR_DIV0)
            return Fraction(1) if e == 0 else Fraction(0)
        if a in (1, -1):
            return a ** (e % 2) if a == -1 else Fraction(1)
        digits = max(len(str(abs(a.numerator))), len(str(a.denominator)))
        if abs(e) * (digits - 1) > 10010:
            if (e > 0) == (abs(a) > 1):
                raise CalcError(ERR_OVERFLOW)
            return Fraction(0)
        return check(a ** e)
    if a == 0:
        if b < 0:
            raise CalcError(ERR_DIV0)
        return Fraction(0)
    neg = a < 0
    if neg:
        if b.denominator % 2 == 0:
            raise CalcError(ERR_INVALID)
        a = -a
    if b.denominator == 2:
        r = power(frac_sqrt(a), Fraction(b.numerator))
        return -r if neg and b.numerator % 2 else r
    with localcontext() as c:
        _ctx(c, 10)
        la = _D(a).ln() * _D(b)
        if la > 23100:
            raise CalcError(ERR_OVERFLOW)
        r = _F(la.exp())
        if b.numerator == 1 and b.denominator <= 1000:          # an exact root: 8 ^ (1/3) = 2
            k = r.limit_denominator(10 ** 12)
            if k ** b.denominator == a:
                r = k
        if neg and b.numerator % 2:
            r = -r
        return r


def root(x, y):
    """x yroot y = the y-th root of x; an odd integer y takes roots of negatives."""
    x, y = Fraction(x), Fraction(y)
    if y == 0:
        raise CalcError(ERR_INVALID)
    if x < 0:
        if y.denominator != 1 or y.numerator % 2 == 0:
            raise CalcError(ERR_INVALID)
        return -root(-x, y)
    if x == 0:
        if y < 0:
            raise CalcError(ERR_DIV0)
        return Fraction(0)
    if y.denominator == 1 and abs(y.numerator) <= 1000:
        n = abs(y.numerator)
        p, q = x.numerator, x.denominator
        rp, rq = _iroot(p, n), _iroot(q, n)
        if rp ** n == p and rq ** n == q:
            r = Fraction(rp, rq)
            return r if y > 0 else 1 / r
    with localcontext() as c:
        _ctx(c, 10)
        la = _D(x).ln() / _D(y)
        if la > 23100:
            raise CalcError(ERR_OVERFLOW)
        if la < -23100:
            return Fraction(0)
        return _F(la.exp())


def _iroot(n, k):
    if n < 2:
        return n
    lo, hi = 0, 1 << ((n.bit_length() + k - 1) // k)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if mid ** k <= n:
            lo = mid
        else:
            hi = mid - 1
    return lo


# Bernoulli numbers B2, B4 ... for the Stirling series (Akiyama–Tanigawa)
_BERN = None


def _bernoulli(n_terms=40):
    global _BERN
    if _BERN is None:
        m_max = 2 * n_terms
        a = [Fraction(0)] * (m_max + 1)
        out = {}
        for m in range(m_max + 1):
            a[m] = Fraction(1, m + 1)
            for j in range(m, 0, -1):
                a[j - 1] = j * (a[j - 1] - a[j])
            out[m] = a[0]
        _BERN = [out[2 * k] for k in range(1, n_terms + 1)]
    return _BERN


def gamma(x):
    """Γ(x) for non-integers (Stirling series after shifting x up by N)."""
    x = Fraction(x)
    if x.denominator == 1 and x <= 0:
        raise CalcError(ERR_INVALID)
    if x > FACT_MAX + 2:
        raise CalcError(ERR_OVERFLOW)
    if x < -3000:
        raise CalcError(ERR_OVERFLOW)
    N = 60
    with localcontext() as c:
        _ctx(c, 20)
        d = _D(x)
        z = d + N
        lg = (z - Decimal("0.5")) * z.ln() - z + (2 * pi_dec()).ln() / 2
        zp = z
        z2 = z * z
        for k, b in enumerate(_bernoulli(30), start=1):
            term = _D(b) / (2 * k * (2 * k - 1) * zp)
            lg += term
            zp *= z2
            if abs(term) < Decimal(10) ** -(WORK + 15):
                break
        prod = Decimal(1)
        for i in range(N):
            prod *= d + i
        if prod == 0:
            raise CalcError(ERR_INVALID)
        return _F(lg.exp() / prod)


def factorial(x):
    """n! exact for whole n; Γ(x + 1) otherwise (as the classic calculator)."""
    x = Fraction(x)
    if x.denominator == 1:
        n = x.numerator
        if n < 0:
            raise CalcError(ERR_INVALID)
        if n > FACT_MAX:
            raise CalcError(ERR_OVERFLOW)
        return Fraction(math.factorial(n))
    return gamma(x + 1)


def to_dms(x):
    """Degrees -> D.MMSS (2.5 -> 2.3)."""
    x = Fraction(x)
    sign = -1 if x < 0 else 1
    a = abs(x)
    d = math.floor(a)
    rem = (a - d) * 60
    m = math.floor(rem)
    s = (rem - m) * 60
    return check(sign * (d + Fraction(m, 100) + s / 10000))


def to_deg(x):
    """D.MMSS -> degrees (2.3 -> 2.5)."""
    x = Fraction(x)
    sign = -1 if x < 0 else 1
    a = abs(x)
    d = math.floor(a)
    rest = (a - d) * 100
    m = math.floor(rest)
    s = (rest - m) * 100
    return check(sign * (d + Fraction(m, 60) + s / 3600))


def rand():
    return Fraction(random.SystemRandom().randrange(10 ** SCI_DIGITS), 10 ** SCI_DIGITS)


# ------------------------------------------------------------------ one place for every function

UNARY_TEXT = {      # name -> (expression text pattern)
    "sqr": "sqr(%s)", "cube": "cube(%s)", "sqrt": "√(%s)", "cbrt": "cuberoot(%s)", "recip": "1/(%s)",
    "abs": "abs(%s)", "fact": "fact(%s)", "exp10": "10^(%s)", "pow2": "2^(%s)", "log": "log(%s)",
    "ln": "ln(%s)", "powe": "e^(%s)", "negate": "negate(%s)", "floor": "floor(%s)", "ceil": "ceil(%s)",
    "dms": "dms(%s)", "degrees": "degrees(%s)",
}
TRIG = ("sin", "cos", "tan", "sec", "csc", "cot")
for _t in TRIG:
    UNARY_TEXT[_t] = _t + "%s(%s)"                        # first %s = angle mark (₀ ᵣ g)
    UNARY_TEXT["a" + _t] = _t + "⁻¹%s(%s)"
    UNARY_TEXT[_t + "h"] = _t + "h(%s)"
    UNARY_TEXT["a" + _t + "h"] = _t + "h⁻¹(%s)"
ANGLE_MARK = {"DEG": "₀", "RAD": "ᵣ", "GRAD": "g"}


def _decimal_error(exc):
    return CalcError(ERR_OVERFLOW if isinstance(exc, Overflow) else ERR_INVALID)


def unary(name, x, unit="DEG"):
    x = Fraction(x)
    try:
        return _unary_raw(name, x, unit)
    except DecimalException as exc:
        raise _decimal_error(exc)


def _unary_raw(name, x, unit="DEG"):
    if name == "sqr":
        return check(x * x)
    if name == "cube":
        return check(x * x * x)
    if name == "sqrt":
        if x < 0:
            raise CalcError(ERR_INVALID)
        return check(frac_sqrt(x))
    if name == "cbrt":
        return root(x, 3)
    if name == "recip":
        if x == 0:
            raise CalcError(ERR_DIV0)
        return 1 / x
    if name == "abs":
        return abs(x)
    if name == "negate":
        return -x
    if name == "fact":
        return factorial(x)
    if name == "exp10":
        return power(10, x)
    if name == "pow2":
        return power(2, x)
    if name == "powe":
        return exp(x)
    if name == "log":
        return log10(x)
    if name == "ln":
        return ln(x)
    if name == "floor":
        return Fraction(math.floor(x))
    if name == "ceil":
        return Fraction(math.ceil(x))
    if name == "dms":
        return to_dms(x)
    if name == "degrees":
        return to_deg(x)
    if name in TRIG:
        return trig(name, x, unit)
    if name.startswith("a") and name[1:] in TRIG:
        return atrig(name, x, unit)
    if name.endswith("h") and (name[:-1] in TRIG or (name.startswith("a") and name[1:-1] in TRIG)):
        return hyp(name, x)
    raise ValueError(name)


# operators: precedence as the classic calculator (+ − < × ÷ Mod < ^ yroot log base)
SCI_PREC = {"+": 0, "-": 0, "*": 1, "/": 1, "MOD": 1, "POW": 2, "ROOT": 2, "LOGB": 2}
SCI_SYMBOL = {"+": "+", "-": MINUS, "*": TIMES, "/": DIVIDE, "MOD": "Mod", "POW": "^", "ROOT": "yroot",
              "LOGB": "log base"}


def binary(a, op, b):
    a, b = Fraction(a), Fraction(b)
    try:
        return _binary_raw(a, op, b)
    except DecimalException as exc:
        raise _decimal_error(exc)


def _binary_raw(a, op, b):
    if op in ("+", "-"):
        r = a + b if op == "+" else a - b
        # residue of a rounded root or function cancelling out (√2² − 2): the classic calculator shows 0
        if r != 0 and r.denominator > 10 ** 30 and abs(r) * 10 ** KEEP < max(abs(a), abs(b)):
            r = Fraction(0)
        return check(r)
    if op == "*":
        return check(a * b)
    if op == "/":
        if b == 0:
            raise CalcError(ERR_UNDEF if a == 0 else ERR_DIV0)
        return check(a / b)
    if op == "MOD":
        if b == 0:
            raise CalcError(ERR_DIV0)
        return check(a - b * math.floor(a / b))           # classic Scientific: sign of the divisor
    if op == "POW":
        return power(a, b)
    if op == "ROOT":
        return root(a, b)
    if op == "LOGB":
        return log_base(a, b)
    raise ValueError(op)


# ------------------------------------------------------------------ display

def fmt_sci_number(fr, fe=False):
    """32 significant digits; F-E on: always scientific notation ('1.5e+3')."""
    fr = Fraction(fr)
    if not fe or fr == 0:
        if fe:
            return "0.e+0"
        return fmt_number(fr, sig=SCI_DIGITS)
    with localcontext() as c:
        c.prec = SCI_DIGITS
        c.Emax = 999999
        c.Emin = -999999
        d = +to_decimal(abs(fr), 120)
        s = _sci(d.normalize())
    return ("-" if fr < 0 else "") + s


def entry_text(entry):
    """Entry being typed ('-1234.5e+12') with grouping of the mantissa."""
    mant, e, ex = entry.partition("e")
    neg = mant.startswith("-")
    body = mant[1:] if neg else mant
    ip, dot, fp = body.partition(".")
    return ("-" if neg else "") + group_int(ip) + dot + fp + (("e" + ex) if e else "")


def entry_value_text(entry):
    t = entry + ("0" if entry.endswith(("e+", "e-")) else "")
    return t if "." in t.partition("e")[0] else t.replace("e", ".e", 1)


def entry_value(entry):
    t = entry
    if t.endswith(("e+", "e-")):
        t += "0"
    if t.endswith("."):
        t = t[:-1]
    if ".e" in t:
        t = t.replace(".e", "e")
    try:
        v = Fraction(Decimal(t))
    except (ArithmeticError, ValueError):
        raise CalcError(ERR_OVERFLOW)
    return check(v)


# ------------------------------------------------------------------ the calculator

class ScientificCalc:
    """Scientific mode: precedence and parentheses, functions, DEG/RAD/GRAD, F-E."""

    def __init__(self, memory=None, history=None):
        self.angle = "DEG"
        self.fe = False
        self.memory = memory or Memory()
        self.history = history or History()
        self.clear()

    def clear(self):
        self.value = Fraction(0)
        self.entry = "0"
        self.cur_text = None
        self.has_operand = True
        self.frames = [([], [])]
        self.active = False
        self.parts = []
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

    @property
    def entering(self):
        return self.entry is not None and self.entry != "0" and not self.after_eq and self.error is None

    # ---- views
    @property
    def display(self):
        if self.error:
            return self.error
        if self.entry is not None and not self.after_eq and self.cur_text is None:
            return entry_text(self.entry)
        return fmt_sci_number(self.value, self.fe)

    @property
    def expression(self):
        if self.after_eq or self.error:
            return self.eq_expr
        parts = list(self.parts)
        if self.cur_text is not None:
            parts.append(self.cur_text)
        t = " ".join(parts) + (" " if self.parts and self.cur_text is None and self.parts[-1] != "(" else "")
        return t.replace("( ", "(")

    @property
    def open_parens(self):
        return len(self.frames) - 1

    def _num(self, v):
        return fmt_sci_number(v, self.fe).replace(",", "")

    def _operand(self):
        """Text of the current operand in the expression line: a function's text, a number
        typed in e-notation as typed (2.e+3), else the value."""
        if self.cur_text is not None:
            return self.cur_text
        if self.entry is not None and "e" in self.entry and not self.after_eq:
            return entry_value_text(self.entry)
        return self._num(self.value)

    def _fail(self, msg, expr=None):
        self.error = msg
        self.entry = None
        self.value = Fraction(0)
        self.eq_expr = expr if expr is not None else self.expression
        self.frames = [([], [])]
        self.parts = []
        self.after_eq = False

    def _fresh(self):
        """A new number starts: after = or an error the old calculation is gone."""
        if self.error:
            self.clear()
        elif self.after_eq:
            keep = (self.last_op, self.last_operand)
            self.clear()
            self.last_op, self.last_operand = keep

    # ---- input
    def digit(self, d):
        self._fresh()
        if self.entry is None or self.cur_text is not None:
            self.entry = "0"
            self.cur_text = None
        mant, e, ex = self.entry.partition("e")
        if e:
            digits = ex[1:]
            if len(digits.lstrip("0")) >= 4 and digits != "0":
                return
            digits = d if digits == "0" else digits + d
            self.entry = mant + "e" + ex[0] + digits
        else:
            neg = mant.startswith("-")
            body = mant.lstrip("-")
            nd = sum(ch.isdigit() for ch in body.lstrip("0.")) if body.startswith("0") else \
                sum(ch.isdigit() for ch in body)
            if body == "0":
                body = d
            elif nd >= SCI_DIGITS:
                return
            else:
                body += d
            self.entry = ("-" if neg else "") + body
        self._take_entry()

    def _take_entry(self):
        try:
            self.value = entry_value(self.entry)
        except CalcError as err:
            self._fail(str(err))
            return
        self.has_operand = True

    def point(self):
        self._fresh()
        if self.entry is None or self.cur_text is not None:
            self.entry = "0"
            self.cur_text = None
        if "." not in self.entry and "e" not in self.entry:
            self.entry += "."
        self.has_operand = True

    def exp_key(self):
        """'exp': the following digits are the power of ten (2 exp 3 = 2000)."""
        if self.error:
            return
        self._fresh()
        if self.entry is None or self.cur_text is not None:
            t = self._num(self.value)
            self.entry = "0" if "e" in t else t             # a value in e-notation: start from 0
            self.cur_text = None
        if "e" not in self.entry:
            self.entry += ("" if "." in self.entry else ".") + "e+0"
        self._take_entry()

    def backspace(self):
        if self.error:
            self.clear()
            return
        if self.after_eq:
            self.eq_expr = ""
            return
        if self.entry is None or self.cur_text is not None:
            return
        e = self.entry[:-1]
        if e.endswith(("e+", "e-")):
            e = e[:-2]
        if e in ("", "-", "-0"):
            e = "0"
        self.entry = e
        self._take_entry()

    def negate(self):
        if self.error:
            return
        if self.entry is not None and not self.after_eq and self.cur_text is None:
            mant, e, ex = self.entry.partition("e")
            if e:
                self.entry = mant + "e" + ("-" if ex[0] == "+" else "+") + ex[1:]
            elif mant.startswith("-"):
                self.entry = mant[1:]
            elif mant != "0":
                self.entry = "-" + mant
            self._take_entry()
            return
        self.apply("negate")

    def constant(self, name):
        """π, e, rand: a value like a typed number."""
        if self.error:
            self.clear()
        self._fresh()
        self.value = {"pi": pi_frac, "e": e_frac, "rand": rand}[name]()
        self.entry = None
        self.cur_text = None
        self.has_operand = True

    def set_value(self, v, expr=None):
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
        self._fresh()
        self.value = Fraction(v)
        self.entry = None
        self.cur_text = None
        self.has_operand = True

    def apply(self, name):
        """A function of the current operand (sin, x², n! ...)."""
        if self.error:
            return
        operand = self._operand()
        if self.after_eq:
            self.after_eq = False
            self.parts = []
            self.frames = [([], [])]
        pat = UNARY_TEXT[name]
        text = pat % ((ANGLE_MARK[self.angle], operand) if pat.count("%s") == 2 else operand)
        try:
            self.value = unary(name, self.value, self.angle)
        except CalcError as err:
            self._fail(str(err), " ".join(self.parts + [text]))
            return
        except DecimalException as err:
            self._fail(str(_decimal_error(err)), " ".join(self.parts + [text]))
            return
        self.entry = None
        self.cur_text = text
        self.has_operand = True

    def _reduce(self, vals, ops, min_prec=-1):
        while ops and SCI_PREC[ops[-1]] >= min_prec:
            op = ops.pop()
            b = vals.pop()
            a = vals.pop()
            r = binary(a, op, b)
            self.last_op, self.last_operand = op, b
            vals.append(r)

    def operator(self, op):
        if self.error:
            return
        sym = SCI_SYMBOL[op]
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
            operand = self._operand()
            vals.append(self.value)
            try:
                self._reduce(vals, ops, SCI_PREC[op])
            except CalcError as err:
                self._fail(str(err), " ".join(self.parts + [operand, sym]))
                return
            except DecimalException as err:
                self._fail(str(_decimal_error(err)), " ".join(self.parts + [operand, sym]))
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
        self.frames.append(([], []))
        self.parts.append("(")
        self.active = True
        self.value = Fraction(0)
        self.entry = "0"
        self.cur_text = None
        self.has_operand = True

    def close_paren(self):
        if self.error or len(self.frames) < 2:
            return
        vals, ops = self.frames[-1]
        operand = self._operand()
        vals.append(self.value)
        try:
            self._reduce(vals, ops)
        except CalcError as err:
            self._fail(str(err), " ".join(self.parts + [operand, ")"]))
            return
        except DecimalException as err:
            self._fail(str(_decimal_error(err)), " ".join(self.parts + [operand, ")"]))
            return
        self.frames.pop()
        inner = []
        depth = 0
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
            operand = self._operand()
            expr = " ".join(self.parts + [operand]) + " ="
            vals.append(self.value)
            try:
                self._reduce(vals, ops)
            except CalcError as err:
                self._fail(str(err), expr)
                return
            except DecimalException as err:
                self._fail(str(_decimal_error(err)), expr)
                return
            r = vals[-1]
        elif self.last_op is not None:
            left = self.value
            expr = "%s %s %s =" % (self._num(left), SCI_SYMBOL[self.last_op], self._num(self.last_operand))
            try:
                r = binary(left, self.last_op, self.last_operand)
            except CalcError as err:
                self._fail(str(err), expr)
                return
            except DecimalException as err:
                self._fail(str(_decimal_error(err)), expr)
                return
        else:
            text = self._operand()
            expr = text + " ="
            r = self.value
        if has_ops or self.last_op is not None or self.cur_text is not None:
            self.history.add(expr, fmt_sci_number(r, self.fe), r)
        self.value = r
        self.frames = [([], [])]
        self.parts = []
        self.active = False
        self.entry = None
        self.cur_text = None
        self.eq_expr = expr
        self.after_eq = True

    # ---- memory (as Standard)
    def mem_store(self):
        if self.error:
            return
        self.memory.store(self.value)
        self.entry = None
        self.cur_text = None

    def mem_add(self, sign=1, index=0):
        if self.error:
            return
        self.memory.add(self.value, index, sign)
        self.entry = None
        self.cur_text = None

    def mem_recall(self, index=0):
        if self.memory.items:
            self.set_value(self.memory.recall(index))

    # ---- keys by name (tests)
    def press(self, key):
        ops = {"+": "+", "-": "-", "*": "*", "/": "/", "mod": "MOD", "^": "POW", "yroot": "ROOT",
               "logb": "LOGB"}
        if key in ops:
            self.operator(ops[key])
        elif key.isdigit() and len(key) == 1:
            self.digit(key)
        elif key == ".":
            self.point()
        elif key == "=":
            self.equals()
        elif key == "(":
            self.open_paren()
        elif key == ")":
            self.close_paren()
        elif key == "exp":
            self.exp_key()
        elif key == "±":
            self.negate()
        elif key in ("pi", "e", "rand"):
            self.constant(key)
        elif key == "C":
            self.clear()
        elif key == "CE":
            self.clear_entry()
        elif key == "bs":
            self.backspace()
        elif key in ANGLES:
            self.angle = key
        else:
            self.apply(key)

    def run(self, keys):
        for k in keys.split():
            self.press(k)
        return self.display
