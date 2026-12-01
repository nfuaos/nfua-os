#!/usr/bin/env python3
"""Scientific engine (no display): known values of every function in DEG / RAD / GRAD, 32
significant digits, precedence and brackets, the classic errors, F-E, exp entry, --eval grammar."""

import os
import subprocess
import sys
from fractions import Fraction as F

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import engine as E  # noqa: E402
import scientific as S  # noqa: E402

PASS, FAIL = 0, []


def eq(got, want, what):
    global PASS
    if got == want:
        PASS += 1
    else:
        FAIL.append("%s: got %r, want %r" % (what, got, want))


def val(name, x, unit="DEG"):
    try:
        return S.fmt_sci_number(S.unary(name, F(x), unit))
    except E.CalcError as e:
        return "ERR " + str(e)


# reference digits: mpmath / Wolfram, rounded to 32 significant digits (as the classic calculator shows them)
TABLE = [
    # trig, all three units
    ("sin", "30", "DEG", "0.5"), ("sin", "45", "DEG", "0.70710678118654752440084436210485"),
    ("sin", "180", "DEG", "0"), ("sin", "-90", "DEG", "-1"), ("sin", "390", "DEG", "0.5"),
    ("cos", "60", "DEG", "0.5"), ("cos", "90", "DEG", "0"), ("tan", "45", "DEG", "1"),
    ("tan", "60", "DEG", "1.7320508075688772935274463415059"), ("tan", "90", "DEG", "ERR Invalid input"),
    ("sec", "60", "DEG", "2"), ("csc", "30", "DEG", "2"), ("cot", "45", "DEG", "1"),
    ("csc", "0", "DEG", "ERR Invalid input"), ("cot", "0", "DEG", "ERR Invalid input"),
    ("sin", "1", "RAD", "0.8414709848078965066525023216303"), ("cos", "1", "RAD", "0.54030230586813971740093660744298"),
    ("tan", "1", "RAD", "1.5574077246549022305069748074584"), ("sin", "30", "RAD", "-0.98803162409286178998774890729446"),
    ("sec", "1", "RAD", "1.8508157176809256179117532413987"), ("csc", "1", "RAD", "1.1883951057781212162615994523746"),
    ("cot", "1", "RAD", "0.64209261593433070300641998659427"),
    ("sin", "100", "GRAD", "1"), ("cos", "200", "GRAD", "-1"), ("tan", "50", "GRAD", "1"),
    ("tan", "100", "GRAD", "ERR Invalid input"), ("sin", "50", "GRAD", "0.70710678118654752440084436210485"),
    ("sec", "0", "GRAD", "1"), ("csc", "100", "GRAD", "1"), ("cot", "50", "GRAD", "1"),
    # inverse trig, all three units
    ("asin", "0.5", "DEG", "30"), ("acos", "0.5", "DEG", "60"), ("atan", "1", "DEG", "45"),
    ("asin", "1", "RAD", "1.5707963267948966192313216916398"), ("atan", "1", "RAD", "0.78539816339744830961566084581988"),
    ("acos", "-1", "RAD", "3.1415926535897932384626433832795"), ("asin", "1", "GRAD", "100"),
    ("atan", "1", "GRAD", "50"), ("acos", "0", "GRAD", "100"), ("asec", "2", "DEG", "60"),
    ("acsc", "2", "DEG", "30"), ("acot", "1", "DEG", "45"), ("acot", "-1", "DEG", "135"),
    ("asec", "1", "RAD", "0"), ("acsc", "1", "GRAD", "100"), ("acot", "0", "RAD", "1.5707963267948966192313216916398"),
    ("asin", "2", "DEG", "ERR Invalid input"), ("acos", "-1.5", "RAD", "ERR Invalid input"),
    ("asec", "0", "DEG", "ERR Invalid input"),
    # hyperbolic (no angle unit) and inverses
    ("sinh", "1", "DEG", "1.1752011936438014568823818505956"), ("cosh", "1", "RAD", "1.5430806348152437784779056207571"),
    ("tanh", "1", "GRAD", "0.76159415595576488811945828260479"), ("sech", "1", "DEG", "0.64805427366388539957497735322615"),
    ("csch", "1", "DEG", "0.85091812823932154513384276328718"), ("coth", "1", "DEG", "1.3130352854993313036361612469308"),
    ("asinh", "1", "DEG", "0.88137358701954302523260932497979"), ("acosh", "2", "DEG", "1.316957896924816708625046347308"),
    ("atanh", "0.5", "DEG", "0.54930614433405484569762261846126"), ("asech", "0.5", "DEG", "1.316957896924816708625046347308"),
    ("acsch", "1", "DEG", "0.88137358701954302523260932497979"), ("acoth", "2", "DEG", "0.54930614433405484569762261846126"),
    ("acosh", "0.5", "DEG", "ERR Invalid input"), ("atanh", "1", "DEG", "ERR Invalid input"),
    ("csch", "0", "DEG", "ERR Invalid input"), ("sinh", "0", "DEG", "0"),
    # powers, roots, logs
    ("sqr", "12", "DEG", "144"), ("cube", "-3", "DEG", "-27"), ("sqrt", "2", "DEG", "1.4142135623730950488016887242097"),
    ("sqrt", "-4", "DEG", "ERR Invalid input"), ("cbrt", "-27", "DEG", "-3"),
    ("cbrt", "2", "DEG", "1.2599210498948731647672106072782"), ("exp10", "3", "DEG", "1,000"),
    ("exp10", "-2", "DEG", "0.01"), ("pow2", "10", "DEG", "1,024"), ("pow2", "0.5", "DEG", "1.4142135623730950488016887242097"),
    ("powe", "1", "DEG", "2.7182818284590452353602874713527"), ("powe", "0", "DEG", "1"),
    ("log", "1000", "DEG", "3"), ("log", "0.001", "DEG", "-3"), ("log", "2", "DEG", "0.30102999566398119521373889472449"),
    ("log", "0", "DEG", "ERR Invalid input"), ("ln", "10", "DEG", "2.3025850929940456840179914546844"),
    ("ln", "1", "DEG", "0"), ("ln", "-1", "DEG", "ERR Invalid input"),
    ("recip", "8", "DEG", "0.125"), ("recip", "0", "DEG", "ERR Cannot divide by zero"),
    ("abs", "-2.5", "DEG", "2.5"), ("negate", "4", "DEG", "-4"),
    # n!, gamma for non-integers
    ("fact", "0", "DEG", "1"), ("fact", "5", "DEG", "120"), ("fact", "20", "DEG", "2,432,902,008,176,640,000"),
    ("fact", "0.5", "DEG", "0.88622692545275801364908374167057"), ("fact", "-0.5", "DEG", "1.7724538509055160272981674833411"),
    ("fact", "-1", "DEG", "ERR Invalid input"), ("fact", "3250", "DEG", "ERR Overflow"),
    ("fact", "3.5", "DEG", "11.631728396567448929144224109426"),
    # Function flyout
    ("floor", "-2.5", "DEG", "-3"), ("ceil", "-2.5", "DEG", "-2"), ("floor", "7", "DEG", "7"),
    ("dms", "2.5", "DEG", "2.3"), ("dms", "10.7625", "DEG", "10.4545"), ("degrees", "2.3", "DEG", "2.5"),
    ("degrees", "10.4545", "DEG", "10.7625"), ("dms", "-1.5", "DEG", "-1.3"),
]
for name, x, unit, want in TABLE:
    eq(val(name, x, unit), want, "%s(%s) %s" % (name, x, unit))
# every trig name in every unit gives a number or the classic error, never a crash
for unit in S.ANGLES:
    for base in S.TRIG:
        for name in (base, "a" + base, base + "h", "a" + base + "h"):
            for x in ("0", "0.5", "1", "2", "-3", "90"):
                r = val(name, x, unit)
                eq(r.startswith("ERR ") and r[4:] not in (E.ERR_INVALID, E.ERR_OVERFLOW, E.ERR_DIV0), False,
                   "%s(%s) %s gives a number or a classic error (%s)" % (name, x, unit, r))

# binary operators
for a, op, b, want in [("2", "POW", "10", "1,024"), ("2", "POW", "-1", "0.5"), ("-8", "POW", "1/3", "-2"),
                       ("-4", "POW", "1/2", "ERR Invalid input"), ("0", "POW", "-1", "ERR Cannot divide by zero"),
                       ("10", "POW", "20000", "ERR Overflow"), ("27", "ROOT", "3", "3"), ("-8", "ROOT", "3", "-2"),
                       ("-8", "ROOT", "2", "ERR Invalid input"), ("16", "ROOT", "-4", "0.5"), ("8", "ROOT", "0", "ERR Invalid input"),
                       ("8", "LOGB", "2", "3"), ("100", "LOGB", "10", "2"), ("8", "LOGB", "1", "ERR Invalid input"),
                       ("7", "MOD", "3", "1"), ("-7", "MOD", "3", "2"), ("7", "MOD", "-3", "-2"), ("7", "MOD", "0", "ERR Cannot divide by zero"),
                       ("5", "/", "0", "ERR Cannot divide by zero"), ("0", "/", "0", "ERR Result is undefined")]:
    try:
        r = S.fmt_sci_number(S.binary(F(a), op, F(b)))
    except E.CalcError as e:
        r = "ERR " + str(e)
    eq(r, want, "%s %s %s" % (a, op, b))

# the calculator: precedence, brackets, functions inside, exp entry, F-E, errors, history
c = S.ScientificCalc()
for keys, disp, expr in [
        ("2 + 3 * 4 =", "14", "2 + 3 × 4 ="), ("2 * 3 + 4 =", "10", "2 × 3 + 4 ="),
        ("2 + 3 *", "3", "2 + 3 × "), ("2 * 3 +", "6", "2 × 3 + "),
        ("( 2 + 3 ) * 4 =", "20", "(2 + 3) × 4 ="), ("2 * ( 3 + 4 ) =", "14", "2 × (3 + 4) ="),
        ("( ( 1 + 2 ) * ( 3 + 4 ) ) ^ 2 =", "441", "((1 + 2) × (3 + 4)) ^ 2 ="),
        ("( 1 + ( 2 * 3", "3", "(1 + (2 × "), ("( 1 + ( 2 * 3 =", "7", "(1 + (2 × 3)) ="),
        ("2 * 3 ^ 2 =", "18", "2 × 3 ^ 2 ="), ("2 ^ 3 ^ 2 =", "64", "2 ^ 3 ^ 2 ="),
        ("1 0 - 2 mod 3 =", "8", "10 − 2 Mod 3 ="), ("2 7 yroot 3 =", "3", "27 yroot 3 ="),
        ("8 logb 2 =", "3", "8 log base 2 ="), ("3 0 sin =", "0.5", "sin₀(30) ="),
        ("1 + 3 0 sin =", "1.5", "1 + sin₀(30) ="), ("RAD pi cos =", "-1", "cosᵣ(3.1415926535897932384626433832795) ="),
        ("GRAD 1 0 0 sin =", "1", "sing(100) ="), ("5 fact =", "120", "fact(5) ="),
        ("2 exp 3 =", "2,000", "2.e+3 ="), ("1 . 5 exp ± 2 =", "0.015", "1.5e-2 ="),
        ("1 / 3 =", "0.33333333333333333333333333333333", "1 ÷ 3 ="),
        ("2 sqrt sqr - 2 =", "0", "sqr(√(2)) − 2 ="),
        ("1 / 0 =", "Cannot divide by zero", "1 ÷ 0 ="), ("0 / 0 =", "Result is undefined", "0 ÷ 0 ="),
        ("1 ± sqrt", "Invalid input", "√(-1)"), ("1 0 ^ 2 0 0 0 0 =", "Overflow", "10 ^ 20000 ="),
        ("2 + 3 = =", "8", "5 + 3 ="), ("4 sqr sqr", "256", "sqr(sqr(4))"),
]:
    c.clear()
    c.angle = "DEG"
    c.run(keys)
    eq((c.display, c.expression), (disp, expr), "keys %r" % keys)
c.clear()
c.run("9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9 9")
eq(c.display.replace(",", ""), "9" * 32, "32 digits typed, no more")
c.clear()
c.fe = True
c.run("1 2 3 4 5 =")
eq(c.display, "1.2345e+4", "F-E")
c.fe = False
c.run("C 5 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 * 1 0 =")
eq(c.display, "5.e+32", "e-notation from 10^32")
c = S.ScientificCalc()
c.run("1 + 2 =")
eq((len(c.history.items), c.history.items[0].expr, c.history.items[0].result), (1, "1 + 2 =", "3"), "history")
c.run("C 7 ( 8")
eq((c.open_parens, c.display), (1, "8"), "bracket counter")
c.run(") =")
eq(c.display, "8", "a number before ( is dropped (as the classic calculator)")
c.clear()
c.run("5 ( (")
eq(c.open_parens, 2, "two open brackets")
c.run("C")
eq(c.open_parens, 0, "C closes them")
c.clear()
c.run("rand")
v = c.value
eq(0 <= v < 1 and v.denominator <= 10 ** 32, True, "rand in [0, 1)")
c.clear()
c.run("2 . 5 dms")
eq(c.display, "2.3", "dms key")
c.run("degrees")
eq(c.display, "2.5", "degrees key")

# --eval grammar
for expr, angle, want in [("sin(30)", "DEG", "0.5"), ("sin 30", "DEG", "0.5"), ("cos(pi)", "RAD", "-1"),
                          ("sin(100)", "GRAD", "1"), ("asin(1)", "DEG", "90"), ("arctan(1)", "RAD", "0.7853981633974483"),
                          ("ln(e)", "DEG", "1"), ("log(1000)", "DEG", "3"), ("5!", "DEG", "120"), ("3!!", "DEG", "720"),
                          ("fact(0.5)", "DEG", "0.886226925452758"), ("|-3| + 2", "DEG", "5"), ("∛27", "DEG", "3"),
                          ("cbrt(-8)", "DEG", "-2"), ("π*2", "DEG", "6.283185307179586"), ("e^2", "DEG", "7.38905609893065"),
                          ("exp(1)", "DEG", "2.718281828459045"), ("tanh(1)", "DEG", "0.7615941559557649"),
                          ("floor(-2.5)+ceil(2.1)", "DEG", "0"), ("2^10", "DEG", "1024"), ("15% of 80", "DEG", "12")]:
    try:
        r = E.fmt_number(E.evaluate(expr, angle), group=False)
    except Exception as e:
        r = "ERR %r" % e
    eq(r, want, "eval %r %s" % (expr, angle))
for expr in ("tan(90)", "ln(0)", "sin()", "2pi", "foo(1)", "(-1)!"):
    try:
        E.evaluate(expr)
        FAIL.append("eval %r should fail" % expr)
    except (E.CalcError, ValueError):
        eq(1, 1, "eval %r fails" % expr)
run = [sys.executable, os.path.join(ROOT, "run.py")]
r = subprocess.run(run + ["--eval", "cos(pi)", "--angle", "rad"], capture_output=True, text=True, timeout=20)
eq((r.returncode, r.stdout), (0, '{"ok": true, "value": -1.0, "exact": "-1"}\n'), "--eval --angle rad")
r = subprocess.run(run + ["--eval", "tan(90)"], capture_output=True, text=True, timeout=20)
eq((r.returncode, r.stdout), (1, '{"ok": false}\n'), "--eval tan(90) in DEG")

# P1-06: DecimalException boundaries (DivisionByZero / InvalidOperation / Overflow never escape)
c.clear()
c.set_value(F(1) - F(1, 10 ** 75))
c.apply("asin")
eq((c.error, c.display), (None, "90"), "asin(1 - 1e-75) returns 90 without DivisionByZero")

c.clear()
c.set_value(F(1) - F(1, 10 ** 75))
c.apply("acos")
eq((c.error, c.display), (None, "0"), "acos(1 - 1e-75) returns 0 without DivisionByZero")

c.clear()
c.set_value(F(1) - F(1, 10 ** 75))
c.apply("atanh")
eq(c.error, S.ERR_INVALID, "atanh(1 - 1e-75) sets Invalid input cleanly")

c.clear()
c.set_value(F(10))
c.operator("LOGB")
c.set_value(F(1) + F(1, 10 ** 80))
c.equals()
eq(c.error, S.ERR_INVALID, "log_base(10, 1 + 1e-80) sets Invalid input cleanly")

c.clear()
c.set_value(F(10))
c.operator("ROOT")
c.set_value(F(1, 10 ** 10))
c.equals()
eq(c.error, S.ERR_OVERFLOW, "10 yroot 1e-10 sets Overflow cleanly without decimal.Overflow")

c.clear()
c.set_value(F(10) ** 30)
c.apply("powe")
eq(c.error, S.ERR_OVERFLOW, "exp(1e30) sets Overflow cleanly")

c.clear()
c.set_value(F(10) ** 30)
c.apply("sinh")
eq(c.error, S.ERR_OVERFLOW, "sinh(1e30) sets Overflow cleanly")

c.clear()
c.set_value(F(10) ** 9999)
c.apply("dms")
eq(c.error, None, "dms(1e9999) stays valid without error")
try:
    S.unary("dms", F(10) ** 10000)
    FAIL.append("unary dms(1e10000) should overflow")
except S.CalcError as _err:
    eq(str(_err), S.ERR_OVERFLOW, "unary dms(1e10000) raises CalcError(ERR_OVERFLOW)")

from decimal import InvalidOperation as _DecInv, Overflow as _DecOvf  # noqa: E402
_orig_unary_raw = S._unary_raw
try:
    S._unary_raw = lambda *_a: (_ for _ in ()).throw(_DecOvf())
    c.clear()
    c.apply("sin")
    eq(c.error, S.ERR_OVERFLOW, "ScientificCalc.apply maps decimal.Overflow to ERR_OVERFLOW")
    S._unary_raw = lambda *_a: (_ for _ in ()).throw(_DecInv())
    c.clear()
    c.apply("sin")
    eq(c.error, S.ERR_INVALID, "ScientificCalc.apply maps decimal.InvalidOperation to ERR_INVALID")
finally:
    S._unary_raw = _orig_unary_raw

print("scientific: %d passed, %d failed" % (PASS, len(FAIL)))
for f in FAIL[:60]:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
