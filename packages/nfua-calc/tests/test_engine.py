#!/usr/bin/env python3
"""GUI-free engine test: Standard, Programmer and every Converter category, checked against
known results (hand-written tables plus generated cases with an independent reference)."""

import os
import random
import sys
from decimal import Decimal
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))
import engine as E  # noqa: E402

PASS = 0
FAIL = []


def ok(cond, what):
    global PASS
    if cond:
        PASS += 1
    else:
        FAIL.append(what)


def eq(got, want, what):
    ok(got == want, "%s: got %r, want %r" % (what, got, want))


# ------------------------------------------------------------------ Standard
STD = [
    # keys, display, expression
    ("0.1 + 0.2 =", "0.3", "0.1 + 0.2 ="),
    ("0.3 - 0.1 =", "0.2", None),
    ("1 / 3 * 3 =", "1", "1 ÷ 3 × 3 ="),
    ("2 / 3 =", "0.6666666666666667", None),
    ("1 / 3 =", "0.3333333333333333", None),
    ("1 / 30 =", "0.0333333333333333", None),
    ("1 / 3000 =", "3.333333333333333e-4", None),
    ("1 / 7 =", "0.1428571428571429", None),
    ("1 / 1000 =", "0.001", None),
    ("1 / 10000 =", "0.0001", None),
    ("1 / 4 =", "0.25", None),
    ("5 + 3 =", "8", "5 + 3 ="),
    ("5 + 3 = =", "11", "8 + 3 ="),
    ("5 + 3 = = =", "14", "11 + 3 ="),
    ("5 + =", "10", "5 + 5 ="),
    ("5 * =", "25", "5 × 5 ="),
    ("5 * = =", "125", "25 × 5 ="),
    ("2 - = =", "-2", "0 − 2 ="),
    ("5 + 3 * 2 =", "16", "5 + 3 × 2 ="),
    ("5 + 3 *", "8", "5 + 3 × "),
    ("5 + *", "5", "5 × "),
    ("5 + - * / 2 =", "2.5", "5 ÷ 2 ="),
    ("10 - 4 - 3 =", "3", None),
    ("2 * 3 + 4 * 5 =", "50", None),
    ("100 / 4 / 5 =", "5", None),
    ("5 + 3 = 2 =", "5", "2 + 3 ="),
    ("5 * 3 = 4 =", "12", "4 × 3 ="),
    ("5 + 3 = + 1 =", "9", "8 + 1 ="),
    ("50 + 10 %", "5", "50 + 5"),
    ("50 + 10 % =", "55", "50 + 5 ="),
    ("50 - 10 % =", "45", None),
    ("50 * 10 %", "0.1", "50 × 0.1"),
    ("50 * 10 % =", "5", None),
    ("50 / 10 % =", "500", None),
    ("200 + 15 % =", "230", None),
    ("10 %", "0", "0"),
    ("1 / 0 =", "Cannot divide by zero", "1 ÷ 0 ="),
    ("0 / 0 =", "Result is undefined", "0 ÷ 0 ="),
    ("0 recip", "Cannot divide by zero", "1/(0)"),
    ("9 sqrt", "3", "√(9)"),
    ("81 sqrt sqrt", "3", "√(√(81))"),
    ("2 sqrt", "1.414213562373095", None),
    ("2 sqrt sqr", "2", None),
    ("0.25 sqrt", "0.5", None),
    ("2 neg sqrt", "Invalid input", "√(-2)"),
    ("3 sqr", "9", "sqr(3)"),
    ("4 recip", "0.25", "1/(4)"),
    ("3 recip", "0.3333333333333333", None),
    ("3 recip * 3 =", "1", None),
    ("5 + 9 sqrt", "3", "5 + √(9)"),
    ("5 + 9 sqrt =", "8", "5 + √(9) ="),
    ("9 sqrt + 1 =", "4", "√(9) + 1 ="),
    ("5 + sqrt", "2.23606797749979", "5 + √(5)"),
    ("5 + 3 = sqrt", "2.82842712474619", "√(8)"),
    ("5 + 3 = neg", "-8", "negate(8)"),
    ("5 neg", "-5", ""),
    ("5 neg neg", "5", ""),
    ("0 neg", "0", ""),
    ("5 + 9 sqrt 4 =", "9", "5 + 4 ="),
    ("12345 BS", "1,234", None),
    ("12345 BS BS BS BS BS", "0", None),
    ("1.5 BS BS", "1", None),
    ("5 neg BS", "0", None),
    ("5 + 3 = BS", "8", ""),
    ("5 + 3 CE 4 =", "9", None),
    ("5 + 3 C", "0", ""),
    ("5 + 3 = CE", "0", ""),
    ("1234567", "1,234,567", None),
    ("1234567.890", "1,234,567.890", None),
    (".5", "0.5", None),
    ("..5", "0.5", None),
    ("0 0 0 7", "7", None),
    ("1234567890123456789", "1,234,567,890,123,456", None),
    ("0.12345678901234567", "0.1234567890123456", None),
    ("9999999999999999 + 1 =", "1.e+16", None),
    ("9999999999999999 * 10 =", "9.999999999999999e+16", None),
    ("1000000 * 1000000 * 1000000 =", "1.e+18", None),
    ("1 / 3 / 1000 / 1000 =", "3.333333333333333e-7", None),
    ("1 / 1000 / 1000 / 1000 / 1000 / 1000 / 1000 =", "1.e-18", None),
    ("0.1 * 0.1 =", "0.01", None),
    ("0.1 * 3 =", "0.3", None),
    ("1.1 * 1.1 =", "1.21", None),
    ("4.35 * 100 =", "435", None),
    ("1.005 * 1000 =", "1,005", None),
    ("0.7 + 0.1 =", "0.8", None),
    ("3 * 1.1 =", "3.3", None),
    ("1 - 0.9 =", "0.1", None),
    ("1 / 3 + 1 / 3 =", "0.4444444444444444", None),
    ("2 sqrt sqr - 2 =", "0", None),
    ("1 / 3 * 3 - 1 =", "0", None),
    ("10 / 4 =", "2.5", None),
    ("7 - 10 =", "-3", None),
    ("1 neg - 1 =", "-2", None),
    ("999999999999 * 999999999999 =", "9.99999999998e+23", None),
    ("123456789 * 987654321 =", "121,932,631,112,635,269", None) if False else
    ("123456789 * 98765432 =", "12,193,262,222,374,638", None) if False else
    ("12345678 * 87654321 =", "1,082,152,022,374,638", None),
    ("1 + 3 = C 2 =", "2", "2 ="),
    ("1 / 0 = 5", "5", ""),
    ("1 / 0 = C", "0", ""),
]

for keys, disp, expr in STD:
    c = E.StandardCalc()
    got = c.run(keys)
    eq(got, disp, "std %r display" % keys)
    if expr is not None:
        eq(c.expression, expr, "std %r expression" % keys)

# overflow
c = E.StandardCalc()
c.set_value(Fraction(10) ** 5000)
c.run("sqr")
eq(c.display, "Overflow", "std overflow")
c = E.StandardCalc()
c.set_value(Fraction(10) ** 4999)
c.run("sqr")
eq(c.display, "1.e+9998", "std near overflow")

# repeated = keeps operand after unary
c = E.StandardCalc()
c.run("5 + 3 = sqrt =")
ok(c.display.startswith("5.828427124746"), "std unary then repeat =")

# generated: a op b against an independent Fraction reference
rnd = random.Random(1234)
for i in range(240):
    a = Fraction(rnd.randint(-99999, 99999), rnd.choice([1, 10, 100, 1000]))
    b = Fraction(rnd.randint(1, 99999), rnd.choice([1, 10, 100]))
    op = rnd.choice("+-*/")
    c = E.StandardCalc()
    c.set_value(a)
    c.operator(op)
    c.set_value(b)
    c.equals()
    want = {"+": a + b, "-": a - b, "*": a * b, "/": a / b}[op]
    ok(c.value == want, "std gen %s %s %s exact" % (a, op, b))
    # display text parses back to the value rounded to 16 significant digits
    shown = Decimal(c.display.replace(",", ""))
    ref = Decimal(want.numerator) / Decimal(want.denominator)
    ok(abs(shown - ref) <= abs(ref) * Decimal("1e-15") + Decimal("1e-16"), "std gen %s %s %s display %s" % (a, op, b, c.display))

# formatting table
FMT = [
    (Fraction(0), "0"), (Fraction(1), "1"), (Fraction(-1), "-1"), (Fraction(1000), "1,000"),
    (Fraction(-1234567), "-1,234,567"), (Fraction(1, 8), "0.125"), (Fraction(1, 3), "0.3333333333333333"),
    (Fraction(10) ** 15, "1,000,000,000,000,000"), (Fraction(10) ** 16, "1.e+16"),
    (Fraction(123456789012345678), "1.234567890123457e+17"), (Fraction(1, 10 ** 5), "0.00001"),
    (Fraction(1, 3 * 10 ** 5), "3.333333333333333e-6"), (Fraction(-2, 3), "-0.6666666666666667"),
    (Fraction(5, 10 ** 17), "5.e-17"), (Fraction(99999999999999995, 10), "9,999,999,999,999,999.5") if False else
    (Fraction(9999999999999999), "9,999,999,999,999,999"),
    (Fraction(99999999999999999), "1.e+17"),
]
for v, want in FMT:
    eq(E.fmt_number(v), want, "fmt %s" % v)
eq(E.fmt_number(Fraction(1234567), group=False), "1234567", "fmt no group")

# parse (paste)
for text, want in [("1,234.5", Fraction(2469, 2)), ("-3e2", Fraction(-300)), (" 42 ", Fraction(42)),
                   ("abc", None), ("", None), ("1e100000", None), ("−12", Fraction(-12)), ("nan", None)]:
    eq(E.parse_number(text), want, "parse %r" % text)

# memory
c = E.StandardCalc()
c.run("5")
c.mem_store()
c.run("3")
eq(c.display, "3", "MS then digit starts new number")
c.mem_add(1)
eq(c.memory.items, [Fraction(8)], "M+")
c.mem_add(-1)
c.mem_add(-1)
eq(c.memory.items, [Fraction(2)], "M- twice")
c.run("C 7")
c.mem_store()
eq(c.memory.items, [Fraction(7), Fraction(2)], "MS inserts at top")
c.mem_add(1, index=1)
eq(c.memory.items, [Fraction(7), Fraction(9)], "per-item M+")
c.run("C")
c.mem_recall()
eq(c.display, "7", "MR")
c.run("+")
c.mem_recall(1)
c.equals()
eq(c.display, "16", "MR as second operand")
c.memory.clear(0)
eq(c.memory.items, [Fraction(9)], "per-item MC")
c.memory.clear()
eq(c.memory.items, [], "MC")
c2 = E.StandardCalc()
c2.run("4")
c2.mem_add(-1)
eq(c2.memory.items, [Fraction(-4)], "M- on empty memory")

# history
c = E.StandardCalc()
c.run("1 + 2 = 9 sqrt =")
eq([(h.expr, h.result) for h in c.history.items], [("√(9) + 2 =", "5"), ("1 + 2 =", "3")], "history items (= after a unary repeats the last operation)")
c.run("C 7 =")
eq(len(c.history.items), 2, "plain = adds no history")
for i in range(30):
    c.run("C 1 + %d =" % i)
eq(len(c.history.items), E.HISTORY_MAX, "history capped")
h = c.history.items[0]
c.set_value(h.value, h.expr)
eq((c.display, c.expression), ("30", "1 + 29 ="), "history recall")
c.run("+ 1 =")
eq(c.display, "31", "continue after history recall")
c.history.clear()
eq(c.history.items, [], "history clear")

# ------------------------------------------------------------------ Programmer
PROG = [
    # word, base, keys, display (in that base)
    ("QWORD", "DEC", "2 + 3 * 4 =", "14"),
    ("QWORD", "DEC", "2 * 3 + 4 =", "10"),
    ("QWORD", "DEC", "( 2 + 3 ) * 4 =", "20"),
    ("QWORD", "DEC", "( ( 1 + 2 ) * ( 3 + 4 ) ) =", "21"),
    ("QWORD", "DEC", "( 1 + 2 =", "3"),
    ("QWORD", "DEC", "2 + 3 *", "3"),
    ("QWORD", "DEC", "2 * 3 +", "6"),
    ("QWORD", "DEC", "7 / 2 =", "3"),
    ("QWORD", "DEC", "7 neg / 2 =", "-3"),
    ("QWORD", "DEC", "7 MOD 3 =", "1"),
    ("QWORD", "DEC", "7 neg MOD 3 =", "-1"),
    ("QWORD", "DEC", "7 MOD 3 neg =", "1"),
    ("QWORD", "DEC", "5 / 0 =", "Cannot divide by zero"),
    ("QWORD", "DEC", "5 MOD 0 =", "Cannot divide by zero"),
    ("QWORD", "DEC", "5 AND 3 =", "1"),
    ("QWORD", "DEC", "5 OR 3 =", "7"),
    ("QWORD", "DEC", "5 XOR 3 =", "6"),
    ("QWORD", "DEC", "5 NAND 3 =", "-2"),
    ("QWORD", "DEC", "5 NOR 3 =", "-8"),
    ("QWORD", "DEC", "0 NOT", "-1"),
    ("QWORD", "DEC", "1 OR 2 AND 3 =", "3"),
    ("QWORD", "DEC", "1 + 1 AND 3 =", "2"),
    ("QWORD", "DEC", "1 LSH 4 + 1 =", "17"),
    ("QWORD", "DEC", "1 + 1 LSH 4 =", "17"),
    ("QWORD", "DEC", "1 LSH 63 =", "-9,223,372,036,854,775,808"),
    ("QWORD", "DEC", "1 LSH 64 =", "0"),
    ("QWORD", "DEC", "9223372036854775807 + 1 =", "-9,223,372,036,854,775,808"),
    ("QWORD", "DEC", "9223372036854775807 * 2 =", "-2"),
    ("QWORD", "DEC", "92233720368547758079", "9,223,372,036,854,775,807"),
    ("QWORD", "DEC", "9223372036854775808", "922,337,203,685,477,580"),
    ("QWORD", "DEC", "9223372036854775808 neg", "-922,337,203,685,477,580"),
    ("QWORD", "DEC", "16 neg RSH 2 =", "-4"),
    ("QWORD", "HEX", "FF", "FF"),
    ("QWORD", "HEX", "FFFFFFFFFFFFFFFF", "FFFF FFFF FFFF FFFF"),
    ("QWORD", "HEX", "FFFFFFFFFFFFFFFFF", "FFFF FFFF FFFF FFFF"),
    ("QWORD", "HEX", "1 neg", "FFFF FFFF FFFF FFFF"),
    ("QWORD", "HEX", "A + 6 =", "10"),
    ("QWORD", "HEX", "DEAD AND FF00 =", "DE00"),
    ("QWORD", "HEX", "1 LSH 3F =", "8000 0000 0000 0000"),
    ("QWORD", "OCT", "777 + 1 =", "1 000"),
    ("QWORD", "OCT", "8", "0"),
    ("QWORD", "BIN", "1010 XOR 0110 =", "1100"),
    ("QWORD", "BIN", "1012", "101"),
    ("DWORD", "DEC", "2147483647 + 1 =", "-2,147,483,648"),
    ("DWORD", "DEC", "1 neg", "-1"),
    ("DWORD", "HEX", "1 neg", "FFFF FFFF"),
    ("DWORD", "HEX", "FFFFFFFF + 1 =", "0"),
    ("DWORD", "HEX", "123456789", "1234 5678"),
    ("DWORD", "DEC", "1 LSH 31 =", "-2,147,483,648"),
    ("DWORD", "DEC", "65536 * 65536 =", "0"),
    ("WORD", "DEC", "32767 + 1 =", "-32,768"),
    ("WORD", "DEC", "40000", "4,000"),
    ("WORD", "HEX", "FFFF + 2 =", "1"),
    ("WORD", "BIN", "1 neg", "1111 1111 1111 1111"),
    ("WORD", "OCT", "1 neg", "177 777"),
    ("BYTE", "DEC", "127 + 1 =", "-128"),
    ("BYTE", "DEC", "128", "12"),
    ("BYTE", "DEC", "128 neg", "-12"),
    ("BYTE", "DEC", "100 * 3 =", "44"),
    ("BYTE", "DEC", "1 neg", "-1"),
    ("BYTE", "HEX", "1 neg", "FF"),
    ("BYTE", "HEX", "80 RSH 1 =", "C0"),
    ("BYTE", "BIN", "1 neg", "1111 1111"),
    ("BYTE", "OCT", "1 neg", "377"),
    ("BYTE", "DEC", "0 NOT", "-1"),
    ("BYTE", "DEC", "5 NOT", "-6"),
    ("BYTE", "HEX", "F0 NOT", "F"),
    ("QWORD", "DEC", "5 + 3 = =", "11"),
    ("QWORD", "DEC", "5 + =", "10"),
    ("QWORD", "DEC", "5 + * 2 =", "10"),
    ("QWORD", "DEC", "12 BS", "1"),
    ("QWORD", "DEC", "12 BS BS BS", "0"),
    ("QWORD", "DEC", "5 + 3 CE 1 =", "6"),
    ("QWORD", "DEC", "5 + 3 CLR", "0"),
    ("QWORD", "HEX", "C + C =", "18"),
    ("QWORD", "HEX", "C CE", "0"),
    ("QWORD", "DEC", "( 1 + 2 ) )", "3"),
]
for word, base, keys, disp in PROG:
    p = E.ProgrammerCalc()
    p.set_word(word)
    p.set_base(base)
    eq(p.run(keys), disp, "prog %s %s %r" % (word, base, keys))

p = E.ProgrammerCalc()
p.run("( 2 + 3 ) * 4 =")
eq(p.expression, "(2 + 3) × 4 =", "prog expression with parentheses")
p = E.ProgrammerCalc()
p.run("( 2 + 3")
eq((p.open_parens, p.expression, p.display), (1, "(2 + ", "3"), "prog open paren count")

# shift modes
def shift(word, mode, keys, base="BIN"):
    p = E.ProgrammerCalc()
    p.set_word(word)
    p.set_base(base)
    p.shift_mode = mode
    return p.run(keys)


eq(shift("BYTE", "arithmetic", "10000000 RSH 1 ="), "1100 0000", "arith rsh sign")
eq(shift("BYTE", "logical", "10000000 RSH 1 ="), "100 0000", "logical rsh")
eq(shift("BYTE", "logical", "1 LSH 111 ="), "1000 0000", "logical lsh")
eq(shift("BYTE", "arithmetic", "10000000 RSH 9 ="), "1111 1111", "arith rsh past width")
eq(shift("BYTE", "logical", "10000000 RSH 9 ="), "0", "logical rsh past width")
eq(shift("BYTE", "rotate", "10000001 LSH"), "11", "rotate left")
eq(shift("BYTE", "rotate", "10000001 RSH"), "1100 0000", "rotate right")
eq(shift("BYTE", "rotate", "1 ROL ROL ROL ROL ROL ROL ROL ROL"), "1", "rotate full circle")
eq(shift("WORD", "rotate", "1 ROR"), "1000 0000 0000 0000", "rotate word")
eq(shift("QWORD", "rotate", "1 ROR", "HEX"), "8000 0000 0000 0000", "rotate qword")
eq(shift("BYTE", "rotate_carry", "10000000 ROL"), "0", "rotate carry out")
eq(shift("BYTE", "rotate_carry", "10000000 ROL ROL"), "1", "rotate carry back in")
eq(shift("BYTE", "rotate_carry", "1 ROR"), "0", "rotate carry right out")
eq(shift("BYTE", "rotate_carry", "1 ROR ROR"), "1000 0000", "rotate carry right in")
for n in range(9):
    eq(shift("BYTE", "rotate_carry", "1" + " ROL" * n), E.fmt_base((1 << n) & 0xFF, 2, 8),
       "rotate carry left %d" % n)

# word size changes wrap the value
p = E.ProgrammerCalc()
p.run("1 neg")
for word, dec in [("DWORD", "-1"), ("WORD", "-1"), ("BYTE", "-1"), ("QWORD", "-1")]:
    p.set_word(word)
    eq(p.display, dec, "word change keeps -1 at %s" % word)
p = E.ProgrammerCalc()
p.run("300")
p.set_word("BYTE")
eq(p.display, "44", "QWORD 300 -> BYTE 44")
p.set_word("QWORD")
eq(p.display, "44", "back to QWORD keeps 44")
p = E.ProgrammerCalc()
p.run("65535")
p.set_word("WORD")
eq(p.display, "-1", "65535 -> WORD -1")
p.set_word("BYTE")
eq(p.in_base("HEX"), "FF", "-> BYTE FF")

# all bases at once
p = E.ProgrammerCalc()
p.run("255")
eq([p.in_base(b) for b in ("HEX", "DEC", "OCT", "BIN")], ["FF", "255", "377", "1111 1111"], "all bases 255")
p = E.ProgrammerCalc()
p.set_word("WORD")
p.run("1000 neg")
eq([p.in_base(b) for b in ("HEX", "DEC", "OCT", "BIN")],
   ["FC18", "-1,000", "176 030", "1111 1100 0001 1000"], "all bases -1000 WORD")

# bit toggling
p = E.ProgrammerCalc()
p.toggle_bit(0)
p.toggle_bit(63)
eq(p.in_base("HEX"), "8000 0000 0000 0001", "toggle bits 0 and 63")
p.toggle_bit(63)
eq(p.display, "1", "toggle 63 back")
p.set_word("BYTE")
p.toggle_bit(7)
eq(p.display, "-127", "toggle sign bit in BYTE")
p.toggle_bit(9)
eq(p.display, "-127", "bit outside BYTE ignored")

# base switch keeps value, digits checked per base
p = E.ProgrammerCalc()
p.set_base("HEX")
ok(p.digit_allowed("F"), "F allowed in HEX")
p.set_base("OCT")
ok(not p.digit_allowed("8"), "8 not allowed in OCT")
p.set_base("BIN")
ok(not p.digit_allowed("2"), "2 not allowed in BIN")
p.set_base("DEC")
ok(not p.digit_allowed("A"), "A not allowed in DEC")

# paste parsing
p = E.ProgrammerCalc()
p.set_base("HEX")
for text, want in [("FF", 255), ("0x10", 16), ("ff h", 255), ("1 0000", 65536), ("zz", None),
                   ("10000000000000000", None)]:
    eq(p.parse(text), want, "prog parse %r" % text)
p.set_base("DEC")
eq(p.parse("-5"), -5, "prog parse -5")
eq(p.parse("1,000"), 1000, "prog parse 1,000")
p.set_word("BYTE")
eq(p.parse("255"), -1, "prog parse 255 into BYTE wraps")
eq(p.parse("256"), None, "prog parse 256 into BYTE refused")

# generated programmer cases against an independent reference
def ref_wrap(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >= 1 << (bits - 1) else v


rnd = random.Random(99)
for i in range(300):
    word = rnd.choice(list(E.WORD_BITS))
    bits = E.WORD_BITS[word]
    a = rnd.randint(-(1 << (bits - 1)), (1 << (bits - 1)) - 1)
    b = rnd.randint(-(1 << (bits - 1)), (1 << (bits - 1)) - 1) or 1
    op = rnd.choice(["+", "-", "*", "/", "MOD", "AND", "OR", "XOR", "NAND", "NOR", "LSH", "RSH"])
    if op in ("LSH", "RSH"):
        b = rnd.randint(0, bits + 2)
    p = E.ProgrammerCalc()
    p.set_word(word)
    p.set_value(a)
    p.operator(op)
    p.set_value(b)
    p.equals()
    if op == "+":
        r = a + b
    elif op == "-":
        r = a - b
    elif op == "*":
        r = a * b
    elif op == "/":
        r = int(Fraction(a, b))           # truncates toward zero
    elif op == "MOD":
        r = a - b * int(Fraction(a, b))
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
    elif op == "LSH":
        r = a << b if b < bits else 0
    else:
        r = a >> b if b < bits else (-1 if a < 0 else 0)
    eq(p.value, ref_wrap(r, bits), "prog gen %s %d %s %d" % (word, a, op, b))
    # hex text is the two's-complement pattern
    eq(p.in_base("HEX").replace(" ", ""), "%X" % (ref_wrap(r, bits) & ((1 << bits) - 1)), "prog gen hex %s %d %s %d" % (word, a, op, b))

# ------------------------------------------------------------------ Converter
CONV = [
    ("Length", "1", "Inches", "Centimeters", "2.54"),
    ("Length", "1", "Miles", "Kilometers", "1.609344"),
    ("Length", "1", "Feet", "Meters", "0.3048"),
    ("Length", "1", "Yards", "Feet", "3"),
    ("Length", "1", "Nautical miles", "Meters", "1,852"),
    ("Length", "1000", "Microns", "Millimeters", "1"),
    ("Length", "1", "Meters", "Nanometers", "1,000,000,000"),
    ("Length", "100", "Centimeters", "Inches", "39.3700787401575"),
    ("Length", "1", "Kilometers", "Miles", "0.621371192237334"),
    ("Volume", "1", "Gallons (US)", "Liters", "3.785411784"),
    ("Volume", "1", "Cups (US)", "Milliliters", "236.5882365"),
    ("Volume", "1", "Gallons (UK)", "Liters", "4.54609"),
    ("Volume", "1", "Tablespoons (UK)", "Teaspoons (UK)", "3"),
    ("Volume", "1", "Tablespoons (US)", "Teaspoons (US)", "3"),
    ("Volume", "1", "Gallons (US)", "Cups (US)", "16"),
    ("Volume", "1", "Cubic meters", "Liters", "1,000"),
    ("Volume", "1", "Cubic feet", "Cubic inches", "1,728"),
    ("Volume", "1", "Cubic yards", "Cubic feet", "27"),
    ("Volume", "1", "Pints (UK)", "Fluid ounces (UK)", "20"),
    ("Volume", "1", "Pints (US)", "Fluid ounces (US)", "16"),
    ("Volume", "1", "Gallons (US)", "Cubic inches", "231"),
    ("Weight and mass", "1", "Pounds", "Kilograms", "0.45359237"),
    ("Weight and mass", "1", "Kilograms", "Pounds", "2.20462262184878"),
    ("Weight and mass", "1", "Pounds", "Ounces", "16"),
    ("Weight and mass", "1", "Stone", "Pounds", "14"),
    ("Weight and mass", "1", "Short tons (US)", "Pounds", "2,000"),
    ("Weight and mass", "1", "Long tons (UK)", "Pounds", "2,240"),
    ("Weight and mass", "1", "Grams", "Carats", "5"),
    ("Weight and mass", "1", "Metric tonnes", "Kilograms", "1,000"),
    ("Weight and mass", "1", "Dekagrams", "Decigrams", "100"),
    ("Weight and mass", "1", "Hectograms", "Centigrams", "10,000"),
    ("Weight and mass", "1", "Grams", "Milligrams", "1,000"),
    ("Temperature", "100", "Celsius", "Fahrenheit", "212"),
    ("Temperature", "0", "Celsius", "Kelvin", "273.15"),
    ("Temperature", "32", "Fahrenheit", "Celsius", "0"),
    ("Temperature", "-40", "Fahrenheit", "Celsius", "-40"),
    ("Temperature", "0", "Kelvin", "Fahrenheit", "-459.67"),
    ("Temperature", "100", "Fahrenheit", "Celsius", "37.7777777777778"),
    ("Temperature", "300", "Kelvin", "Celsius", "26.85"),
    ("Energy", "1", "Kilowatt-hours", "Joules", "3,600,000"),
    ("Energy", "1", "Food calories", "Thermal calories", "1,000"),
    ("Energy", "1", "Thermal calories", "Joules", "4.184"),
    ("Energy", "1", "Kilojoules", "Joules", "1,000"),
    ("Energy", "1", "Joules", "Electron volts", "6.24150907446076e+18"),
    ("Energy", "1", "Foot-pounds", "Joules", "1.3558179483314"),
    ("Energy", "1", "British thermal units", "Joules", "1,055.05585262"),
    ("Area", "1", "Hectares", "Square meters", "10,000"),
    ("Area", "1", "Acres", "Square feet", "43,560"),
    ("Area", "1", "Square miles", "Acres", "640"),
    ("Area", "1", "Square feet", "Square inches", "144"),
    ("Area", "1", "Square yards", "Square feet", "9"),
    ("Area", "1", "Square kilometers", "Hectares", "100"),
    ("Area", "1", "Square centimeters", "Square millimeters", "100"),
    ("Area", "1", "Square inches", "Square centimeters", "6.4516"),
    ("Speed", "100", "Kilometers per hour", "Meters per second", "27.7777777777778"),
    ("Speed", "60", "Miles per hour", "Kilometers per hour", "96.56064"),
    ("Speed", "1", "Knots", "Kilometers per hour", "1.852"),
    ("Speed", "1", "Mach", "Meters per second", "340.3"),
    ("Speed", "1", "Meters per second", "Centimeters per second", "100"),
    ("Speed", "1", "Feet per second", "Meters per second", "0.3048"),
    ("Time", "1", "Hours", "Minutes", "60"),
    ("Time", "1", "Days", "Hours", "24"),
    ("Time", "1", "Weeks", "Days", "7"),
    ("Time", "1", "Years", "Days", "365"),
    ("Time", "1", "Seconds", "Microseconds", "1,000,000"),
    ("Time", "1", "Seconds", "Milliseconds", "1,000"),
    ("Power", "1", "Kilowatts", "Watts", "1,000"),
    ("Power", "1", "Horsepower (US)", "Watts", "745.69987158227"),
    ("Power", "1", "Horsepower (US)", "Foot-pounds/minute", "33,000"),
    ("Power", "1", "BTUs/minute", "Watts", "17.5842642103333"),
    ("Data", "1", "Bytes", "Bits", "8"),
    ("Data", "1", "Bytes", "Nibble", "2"),
    ("Data", "1", "Kibibytes", "Bytes", "1,024"),
    ("Data", "1", "Kilobytes", "Bytes", "1,000"),
    ("Data", "1", "Gigabytes", "Megabytes", "1,000"),
    ("Data", "1", "Gibibytes", "Mebibytes", "1,024"),
    ("Data", "1", "Gigabytes", "Gibibytes", "0.931322574615479"),
    ("Data", "1", "Megabits", "Kilobytes", "125"),
    ("Data", "1", "Terabytes", "Gigabytes", "1,000"),
    ("Data", "1", "Tebibytes", "Gibibytes", "1,024"),
    ("Data", "1", "Petabytes", "Terabytes", "1,000"),
    ("Data", "1", "Exabytes", "Petabytes", "1,000"),
    ("Data", "1", "Zetabytes", "Exabytes", "1,000"),
    ("Data", "1", "Yottabytes", "Zetabytes", "1,000"),
    ("Data", "1", "Yobibytes", "Bytes", "1.20892581961463e+24"),
    ("Pressure", "1", "Atmospheres", "Pascals", "101,325"),
    ("Pressure", "1", "Atmospheres", "Millimeters of mercury", "760"),
    ("Pressure", "1", "Bars", "Kilopascals", "100"),
    ("Pressure", "1", "Pounds per square inch", "Pascals", "6,894.75729316836"),
    ("Pressure", "1", "Atmospheres", "Bars", "1.01325"),
    ("Angle", "180", "Degrees", "Radians", "3.14159265358979"),
    ("Angle", "1", "Radians", "Degrees", "57.2957795130823"),
    ("Angle", "90", "Degrees", "Gradians", "100"),
    ("Angle", "400", "Gradians", "Degrees", "360"),
]
seen = set()
for cat, v, src, dst, want in CONV:
    seen.add(cat)
    eq(E.fmt_conv(E.convert(cat, Fraction(v), src, dst)), want, "conv %s %s %s -> %s" % (cat, v, src, dst))
ok(seen == set(E.CATEGORIES), "every converter category has checked cases: missing %s" % (set(E.CATEGORIES) - seen))
ok("Currency" not in E.CATEGORIES, "no currency (needs network)")

# every unit round-trips exactly through every other unit of its category
n_round = 0
for cat in E.CATEGORIES:
    names = E.unit_names(cat)
    ok(len(names) == len(set(names)), "unique unit names in %s" % cat)
    ok(tuple(E.DEFAULT_UNITS[cat])[0] in names and E.DEFAULT_UNITS[cat][1] in names, "defaults exist in %s" % cat)
    for a in names:
        for b in names:
            x = Fraction(1234567, 1000)
            y = E.convert(cat, x, a, b)
            if cat == "Angle" and "Radians" in (a, b) and a != b:
                continue
            n_round += 1
            ok(E.convert(cat, y, b, a) == x, "round trip %s %s<->%s" % (cat, a, b))
print("converter round trips:", n_round)

# converter input state
s = E.ConverterState("Length")
eq((s.src, s.dst), ("Inches", "Centimeters"), "length defaults")
for k in "12.5":
    s.digit(k) if k != "." else s.point()
eq((s.input_text, s.output_text), ("12.5", "31.75"), "typing converts")
s.backspace()
eq(s.output_text, "30.48", "backspace converts")
s.negate()
eq(s.input_text, "12.", "no negative lengths")
s.swap()
eq((s.src, s.dst, s.input_text, s.output_text), ("Centimeters", "Inches", "30.48", "12"), "swap")
s.clear_entry()
eq(s.output_text, "0", "CE")
s.set_category("Temperature")
for k in "40":
    s.digit(k)
s.negate()
eq((s.input_text, s.output_text), ("-40", "-40"), "temperature negative")
s.set_units(src="Celsius", dst="Kelvin")
eq(s.output_text, "233.15", "set units")
s.set_category("Data")
for k in "12345678901234567890":
    s.digit(k)
eq(s.input_text, "1,234,567,890,123,456", "converter digit limit")

# P1-06: converter swap() preserves very small & very large values (no 0-truncation or prefix slice)
eq(E.entry_from_value(Fraction(10) ** -22), "1.e-22", "entry_from_value keeps 1e-22")
eq(E.entry_from_value(Fraction(10) ** 38), "1.e+38", "entry_from_value keeps 1e+38")
eq(E.entry_text("1e+38"), "1e+38", "entry_text never inserts commas in exponent")
s.set_category("Energy")
s.set_units(src="Electron volts", dst="Joules")
s.digit("1")
s.swap()
eq(s.src, "Joules", "swap switches units")
eq(s.input_text, "1.602176634e-19", "1 eV -> J swap preserves scientific notation")
eq(s.output_text, "1", "swapping back 1.602176634e-19 J -> 1 eV round-trips")
s.backspace()
s.backspace()
eq(s.entry, "1.602176634", "backspace across e- strips exponent cleanly without InvalidOperation")
eq(s.value, Fraction("1.602176634"), "converter value stays valid after backspace on e-notation")
s.backspace()
eq(s.entry, "1.60217663", "subsequent backspace edits mantissa cleanly")
s.set_value(Fraction(10) ** 38)
s.digit("5")
eq(s.entry, "5", "typing digit after scientific-notation entry starts fresh cleanly")

# expression evaluator (nfua-calc --eval)
for expr, want in [("15% of 80", "12"), ("2^10", "1024"), ("2**10", "1024"), ("sqrt(2)", "1.414213562373095"),
                   ("√16", "4"), ("0.1+0.2", "0.3"), ("1/3*3", "1"), ("-2^2", "-4"), ("2^3^2", "512"),
                   ("(1+2)*3", "9"), ("2+3*4", "14"), ("1,234.5*2", "2469"), ("10 mod 3", "1"),
                   ("-7 mod 3", "-1"), ("2x3", "6"), ("10 × 3 ÷ 4", "7.5"), ("5 − 7", "-2"), ("50%", "0.5"),
                   ("2^0.5", "1.414213562373095"), ("2^-1", "0.5"), ("1e20", "1.e+20"), (".5+1", "1.5"),
                   ("1+1=", "2"), ("  42 ", "42"), ("10/3", "3.333333333333333")]:
    try:
        eq(E.eval_text(expr), want, "eval %r" % expr)
    except Exception as e:
        FAIL.append("eval %r raised %r" % (expr, e))
for expr, exc in [("5/0", E.CalcError), ("0/0", E.CalcError), ("sqrt(-1)", E.CalcError), ("10^100000", E.CalcError),
                  ("", ValueError), ("2+", ValueError), ("abc", ValueError), ("2(3)", ValueError), ("(1", ValueError),
                  ("1,2", ValueError), ("x" * 400, ValueError)]:
    try:
        E.eval_text(expr)
        FAIL.append("eval %r should fail" % expr)
    except exc:
        eq(1, 1, "eval %r fails" % expr)
    except Exception as e:
        FAIL.append("eval %r raised %r" % (expr, e))
import subprocess  # noqa: E402
_run = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py")
r = subprocess.run([sys.executable, _run, "--eval", "15% of 80"], capture_output=True, text=True, timeout=20)
eq((r.returncode, r.stdout, r.stderr), (0, '{"ok": true, "value": 12.0, "exact": "12"}\n', ""), "--eval JSON")
r = subprocess.run([sys.executable, _run, "--eval", "2+"], capture_output=True, text=True, timeout=20)
eq((r.returncode, r.stdout), (1, '{"ok": false}\n'), "--eval bad input: ok false, exit 1")
r = subprocess.run([sys.executable, _run, "--eval", "1/0"], capture_output=True, text=True, timeout=20)
eq((r.returncode, r.stdout), (1, '{"ok": false}\n'), "--eval no result")
r = subprocess.run([sys.executable, _run, "--eval", "10^400"], capture_output=True, text=True, timeout=20)
eq(r.stdout, '{"ok": true, "value": "inf", "exact": "1.e+400"}\n', "--eval beyond float")
r = subprocess.run([sys.executable, _run, "--expr", "2+"], capture_output=True, text=True, timeout=20)
eq((r.returncode, len(r.stderr.strip().splitlines())), (1, 1), "--expr bad: exit 1, one line, no window")

print("engine: %d passed, %d failed" % (PASS, len(FAIL)))
for f in FAIL[:60]:
    print("FAIL", f)
sys.exit(1 if FAIL else 0)
