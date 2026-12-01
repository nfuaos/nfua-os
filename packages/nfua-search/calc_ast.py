"""Safe AST-based calculator, base converter, unit converter, and offline/cached currency converter.

Never executes arbitrary Python code (strict ast.parse allowlist with node, depth, operand, and
exponentiation bounds so expressions such as 9**9**9 cannot DoS the search daemon).
"""
import ast
import json
import math
import os
import re

MAX_EXPR_LEN = 160
MAX_NODES = 80
MAX_DEPTH = 24
MAX_EXP = 1000
MAX_LOG10 = 300.0
MAX_INT_POW_BITS = 256
MAX_MAGNITUDE = 1e300

_CONSTS = {
    "pi": math.pi,
    "tau": math.tau,
    "e": math.e,
}

_FUNCS = {
    "sqrt": (math.sqrt, 1, 1),
    "sin": (math.sin, 1, 1),
    "cos": (math.cos, 1, 1),
    "tan": (math.tan, 1, 1),
    "asin": (math.asin, 1, 1),
    "acos": (math.acos, 1, 1),
    "atan": (math.atan, 1, 1),
    "log": (math.log10, 1, 1),
    "log10": (math.log10, 1, 1),
    "ln": (math.log, 1, 1),
    "log2": (math.log2, 1, 1),
    "exp": (math.exp, 1, 1),
    "abs": (abs, 1, 1),
    "round": (round, 1, 2),
    "floor": (math.floor, 1, 1),
    "ceil": (math.ceil, 1, 1),
    "min": (min, 1, 8),
    "max": (max, 1, 8),
}

_BASE_FUNCS = {"hex", "bin", "oct"}

_DATE_OR_RANGE = re.compile(r"^\s*\d+(?:-\d+)+\s*$")
_PERCENT_OF = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*(?:of|від|от)\s+", re.I)
_TRAILING_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*%(?=\s*(?:$|[+\-*/^)]))")
_BASE_LIT = re.compile(r"\b0[xbo][0-9a-f_]+\b", re.I)
_CALC_ONLY_WORDS = {"sqrt", "sin", "cos", "tan", "log", "ln", "log2", "exp", "abs", "round",
                    "floor", "ceil", "pi", "e", "of", "від", "от"}
_CALC_OK = re.compile(r"^[\d\s.,+\-*/%^()×÷a-zа-яёіїєґ]+$")
_WORD_RE = re.compile(r"[a-zа-яёіїєґ]+")
_CALC_SAY = {"від": "of", "от": "of"}


def _check_num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("non-numeric value")
    if isinstance(v, float) and not math.isfinite(v):
        raise ValueError("non-finite result")
    if abs(v) > MAX_MAGNITUDE:
        raise ValueError("magnitude overflow")
    return v


def _safe_pow(base, exp):
    _check_num(base)
    _check_num(exp)
    if abs(exp) > MAX_EXP:
        raise ValueError("exponent out of bounds")
    if base == 0:
        if exp < 0:
            raise ZeroDivisionError("zero to negative power")
        return 1 if exp == 0 and isinstance(base, int) and isinstance(exp, int) else (1.0 if exp == 0 else 0)
    ab = abs(base)
    if ab > 1 and abs(exp) * math.log10(ab) > MAX_LOG10:
        raise ValueError("power result exceeds bounds")
    if isinstance(base, int) and isinstance(exp, int) and exp >= 0:
        if base in (-1, 0, 1) or exp * max(1, ab.bit_length()) <= MAX_INT_POW_BITS:
            return _check_num(pow(base, exp))
        return _check_num(float(base) ** float(exp))
    if base < 0 and not float(exp).is_integer():
        raise ValueError("complex power not supported")
    return _check_num(float(base) ** float(exp))


def _safe_mul(a, b):
    _check_num(a)
    _check_num(b)
    if a != 0 and b != 0 and (math.log10(abs(a)) + math.log10(abs(b))) > MAX_LOG10:
        raise ValueError("multiplication overflow")
    res = a * b
    if isinstance(res, int) and res.bit_length() > MAX_INT_POW_BITS:
        res = float(res)
    return _check_num(res)


def _node_count(tree):
    n = 0
    for _ in ast.walk(tree):
        n += 1
        if n > MAX_NODES:
            raise ValueError("expression too complex")
    return n


def _eval_node(node, depth=0):
    if depth > MAX_DEPTH:
        raise ValueError("nesting too deep")
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, depth + 1)
    if isinstance(node, ast.Constant):
        return _check_num(node.value)
    if isinstance(node, ast.UnaryOp):
        v = _eval_node(node.operand, depth + 1)
        if isinstance(node.op, ast.UAdd):
            return +v
        if isinstance(node.op, ast.USub):
            return -v
        raise ValueError("unsupported unary operator")
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left, depth + 1)
        right = _eval_node(node.right, depth + 1)
        op = node.op
        if isinstance(op, ast.Add):
            return _check_num(left + right)
        if isinstance(op, ast.Sub):
            return _check_num(left - right)
        if isinstance(op, ast.Mult):
            return _safe_mul(left, right)
        if isinstance(op, ast.Div):
            if right == 0:
                raise ZeroDivisionError("division by zero")
            return _check_num(left / right)
        if isinstance(op, ast.FloorDiv):
            if right == 0:
                raise ZeroDivisionError("division by zero")
            return _check_num(left // right)
        if isinstance(op, ast.Mod):
            if right == 0:
                raise ZeroDivisionError("modulo by zero")
            return _check_num(left % right)
        if isinstance(op, ast.Pow):
            return _safe_pow(left, right)
        raise ValueError("unsupported binary operator")
    if isinstance(node, ast.Name):
        key = node.id.lower()
        if key in _CONSTS:
            return _CONSTS[key]
        raise ValueError(f"unknown identifier {node.id!r}")
    if isinstance(node, ast.Call):
        if node.keywords or not isinstance(node.func, ast.Name):
            raise ValueError("unsupported call")
        fname = node.func.id.lower()
        if fname not in _FUNCS:
            raise ValueError(f"unknown function {node.func.id!r}")
        fn, lo, hi = _FUNCS[fname]
        if not (lo <= len(node.args) <= hi):
            raise ValueError(f"wrong arg count for {fname}")
        args = [_eval_node(a, depth + 1) for a in node.args]
        if fname == "round" and len(args) == 2:
            if not isinstance(args[1], int) or abs(args[1]) > 12:
                raise ValueError("invalid round digits")
        return _check_num(fn(*args))
    raise ValueError(f"disallowed syntax {type(node).__name__}")


def _preprocess(expr):
    s = expr.strip()
    if not s or len(s) > MAX_EXPR_LEN:
        return None
    if _DATE_OR_RANGE.match(s):
        return None
    s = s.replace("×", "*").replace("÷", "/").replace("−", "-").replace("π", "pi").replace("^", "**")
    s = _PERCENT_OF.sub(r"(\1*0.01)*", s)
    s = _TRAILING_PERCENT.sub(r"(\1*0.01)", s)
    return s


def eval_ast(expr):
    """Safely evaluate arithmetic expression via AST allowlist. Returns int/float or None."""
    s = _preprocess(expr)
    if s is None:
        return None
    try:
        tree = ast.parse(s, mode="eval")
        _node_count(tree)
        val = _eval_node(tree)
        if isinstance(val, float) and val.is_integer() and abs(val) < 1e15:
            return int(val)
        return val
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError, TypeError, ArithmeticError):
        return None


def fmt_num(v, sig=12):
    if isinstance(v, int) or (isinstance(v, float) and v.is_integer() and abs(v) < 1e15):
        return str(int(v))
    return ("%." + str(sig) + "g") % v


def calc_expr(q):
    """Calculator-app compatible expression string (for 'Open in Calculator'), or None."""
    s = q.strip().lower()
    if len(s) > 120 or not _CALC_OK.match(s) or not any(ch.isdigit() for ch in s):
        return None
    if not re.search(r"[+\-*/%^×÷]|\(", s.lstrip("-+ ")):
        return None
    if any(w not in _CALC_ONLY_WORDS for w in _WORD_RE.findall(s)):
        return None
    return _WORD_RE.sub(lambda m: _CALC_SAY.get(m.group(0), m.group(0)), s)


# --------------------------------------------------------------------------- base conversions
_BASE_TARGETS = {
    "hex": ("hex", hex), "hexadecimal": ("hex", hex), "16": ("hex", hex),
    "bin": ("bin", bin), "binary": ("bin", bin), "2": ("bin", bin),
    "oct": ("oct", oct), "octal": ("oct", oct), "8": ("oct", oct),
    "dec": ("dec", str), "decimal": ("dec", str), "10": ("dec", str),
}
_BASE_CALL = re.compile(r"^\s*(hex|bin|oct)\s*\(\s*(.+?)\s*\)\s*$", re.I)


def _format_bases(n):
    parts = [f"hex {hex(n)}"]
    if abs(n) <= 0xFFFFFFFF:
        parts.append(f"bin {bin(n)}")
    parts.append(f"oct {oct(n)}")
    return " · ".join(parts)


def _eval_base_conversion(q):
    s = q.strip()
    m = _BASE_CALL.match(s)
    if m:
        fn_name, inner = m.group(1).lower(), m.group(2)
        val = eval_ast(inner)
        if isinstance(val, int) and abs(val) <= (1 << 64):
            lbl, fn = _BASE_TARGETS[fn_name]
            out = fn(val)
            return {"value": out, "num_value": "", "unit": "", "name": "= " + out,
                    "sub": f"{inner.strip()} ({val}) → {lbl}", "expr": None, "confident": True}
        return None

    for m in reversed(list(re.finditer(r"\s+(?:to|in|as|->|→)\s+", s, re.I))):
        left, right = s[:m.start()].strip(), s[m.end():].strip().lower()
        if right in _BASE_TARGETS:
            val = eval_ast(left)
            if isinstance(val, int) and abs(val) <= (1 << 64):
                lbl, fn = _BASE_TARGETS[right]
                out = fn(val)
                return {"value": out, "num_value": "", "unit": "", "name": "= " + out,
                        "sub": f"{left} → {lbl}", "expr": None, "confident": True}
    return None


# --------------------------------------------------------------------------- unit conversions
# Each category maps unit alias -> (canonical_label, factor_to_si_base)
_UNIT_CATS = {
    "length": {
        "mm": ("mm", 1e-3), "millimeter": ("mm", 1e-3), "millimeters": ("mm", 1e-3),
        "millimetre": ("mm", 1e-3), "millimetres": ("mm", 1e-3),
        "cm": ("cm", 1e-2), "centimeter": ("cm", 1e-2), "centimeters": ("cm", 1e-2),
        "centimetre": ("cm", 1e-2), "centimetres": ("cm", 1e-2),
        "m": ("m", 1.0), "meter": ("m", 1.0), "meters": ("m", 1.0), "metre": ("m", 1.0), "metres": ("m", 1.0),
        "km": ("km", 1000.0), "kilometer": ("km", 1000.0), "kilometers": ("km", 1000.0),
        "kilometre": ("km", 1000.0), "kilometres": ("km", 1000.0),
        "um": ("µm", 1e-6), "µm": ("µm", 1e-6),
        "in": ("in", 0.0254), "inch": ("in", 0.0254), "inches": ("in", 0.0254),
        "ft": ("ft", 0.3048), "foot": ("ft", 0.3048), "feet": ("ft", 0.3048),
        "yd": ("yd", 0.9144), "yard": ("yd", 0.9144), "yards": ("yd", 0.9144),
        "mi": ("mi", 1609.344), "mile": ("mi", 1609.344), "miles": ("mi", 1609.344),
        "nmi": ("nmi", 1852.0),
    },
    "mass": {
        "mg": ("mg", 1e-6), "g": ("g", 1e-3), "gram": ("g", 1e-3), "grams": ("g", 1e-3),
        "kg": ("kg", 1.0), "kilogram": ("kg", 1.0), "kilograms": ("kg", 1.0),
        "t": ("t", 1000.0), "tonne": ("t", 1000.0), "tonnes": ("t", 1000.0),
        "oz": ("oz", 0.028349523125), "ounce": ("oz", 0.028349523125), "ounces": ("oz", 0.028349523125),
        "lb": ("lb", 0.45359237), "lbs": ("lb", 0.45359237), "pound": ("lb", 0.45359237), "pounds": ("lb", 0.45359237),
        "st": ("st", 6.35029318), "stone": ("st", 6.35029318),
    },
    "power": {
        "mw_milli": ("mW", 1e-3),
        "w": ("W", 1.0), "watt": ("W", 1.0), "watts": ("W", 1.0),
        "kw": ("kW", 1e3), "kilowatt": ("kW", 1e3), "kilowatts": ("kW", 1e3),
        "mw": ("MW", 1e6), "megawatt": ("MW", 1e6), "megawatts": ("MW", 1e6),
        "gw": ("GW", 1e9), "gigawatt": ("GW", 1e9), "gigawatts": ("GW", 1e9),
        "hp": ("hp", 745.6998715822702),
    },
    "energy": {
        "j": ("J", 1.0), "kj": ("kJ", 1e3), "mj": ("MJ", 1e6),
        "cal": ("cal", 4.184), "kcal": ("kcal", 4184.0),
        "wh": ("Wh", 3600.0), "kwh": ("kWh", 3.6e6), "mwh": ("MWh", 3.6e9),
        "btu": ("BTU", 1055.05585262),
    },
    "speed": {
        "m/s": ("m/s", 1.0), "mps": ("m/s", 1.0),
        "km/h": ("km/h", 1.0 / 3.6), "kmh": ("km/h", 1.0 / 3.6), "kph": ("km/h", 1.0 / 3.6),
        "mph": ("mph", 0.44704),
        "kt": ("kn", 1852.0 / 3600.0), "kn": ("kn", 1852.0 / 3600.0), "knot": ("kn", 1852.0 / 3600.0), "knots": ("kn", 1852.0 / 3600.0),
        "ft/s": ("ft/s", 0.3048), "fps": ("ft/s", 0.3048),
    },
    "time": {
        "ms": ("ms", 1e-3),
        "s": ("s", 1.0), "sec": ("s", 1.0), "secs": ("s", 1.0), "second": ("s", 1.0), "seconds": ("s", 1.0),
        "min": ("min", 60.0), "mins": ("min", 60.0), "minute": ("min", 60.0), "minutes": ("min", 60.0),
        "h": ("h", 3600.0), "hr": ("h", 3600.0), "hrs": ("h", 3600.0), "hour": ("h", 3600.0), "hours": ("h", 3600.0),
        "d": ("d", 86400.0), "day": ("d", 86400.0), "days": ("d", 86400.0),
        "wk": ("wk", 604800.0), "week": ("wk", 604800.0), "weeks": ("wk", 604800.0),
        "yr": ("yr", 31557600.0), "year": ("yr", 31557600.0), "years": ("yr", 31557600.0),
    },
    "data": {
        "bit": ("bit", 0.125), "bits": ("bit", 0.125),
        "kbit": ("kbit", 125.0), "mbit": ("Mbit", 125_000.0), "gbit": ("Gbit", 125_000_000.0),
        "b": ("B", 1.0), "byte": ("B", 1.0), "bytes": ("B", 1.0),
        "kb": ("KB", 1e3), "mb": ("MB", 1e6), "gb": ("GB", 1e9), "tb": ("TB", 1e12), "pb": ("PB", 1e15),
        "kib": ("KiB", float(1 << 10)), "mib": ("MiB", float(1 << 20)),
        "gib": ("GiB", float(1 << 30)), "tib": ("TiB", float(1 << 40)),
    },
    "area": {
        "mm2": ("mm²", 1e-6), "mm^2": ("mm²", 1e-6),
        "cm2": ("cm²", 1e-4), "cm^2": ("cm²", 1e-4),
        "m2": ("m²", 1.0), "m^2": ("m²", 1.0), "sqm": ("m²", 1.0),
        "km2": ("km²", 1e6), "km^2": ("km²", 1e6),
        "ha": ("ha", 1e4), "hectare": ("ha", 1e4),
        "ft2": ("ft²", 0.09290304), "ft^2": ("ft²", 0.09290304), "sqft": ("ft²", 0.09290304),
        "mi2": ("mi²", 2589988.110336), "sqmi": ("mi²", 2589988.110336),
        "acre": ("acre", 4046.8564224), "acres": ("acre", 4046.8564224),
    },
    "volume": {
        "ml": ("mL", 1e-3),
        "l": ("L", 1.0), "liter": ("L", 1.0), "liters": ("L", 1.0), "litre": ("L", 1.0), "litres": ("L", 1.0),
        "m3": ("m³", 1000.0), "m^3": ("m³", 1000.0),
        "tsp": ("tsp", 0.00492892159375), "tbsp": ("tbsp", 0.01478676478125),
        "floz": ("fl oz", 0.0295735295625),
        "cup": ("cup", 0.2365882365), "cups": ("cup", 0.2365882365),
        "pt": ("pt", 0.473176473), "pint": ("pt", 0.473176473),
        "qt": ("qt", 0.946352946), "quart": ("qt", 0.946352946),
        "gal": ("gal", 3.785411784), "gallon": ("gal", 3.785411784), "gallons": ("gal", 3.785411784),
    },
    "pressure": {
        "pa": ("Pa", 1.0), "kpa": ("kPa", 1e3), "mpa": ("MPa", 1e6),
        "bar": ("bar", 1e5), "mbar": ("mbar", 100.0),
        "psi": ("psi", 6894.757293168), "atm": ("atm", 101325.0),
        "mmhg": ("mmHg", 133.322387415), "torr": ("Torr", 101325.0 / 760.0),
    },
    "angle": {
        "deg": ("°", math.pi / 180.0), "°": ("°", math.pi / 180.0),
        "degree": ("°", math.pi / 180.0), "degrees": ("°", math.pi / 180.0),
        "rad": ("rad", 1.0), "radian": ("rad", 1.0), "radians": ("rad", 1.0),
        "grad": ("grad", math.pi / 200.0),
    },
    "frequency": {
        "hz": ("Hz", 1.0), "khz": ("kHz", 1e3), "mhz": ("MHz", 1e6), "ghz": ("GHz", 1e9),
    },
}

_TEMP_ALIASES = {
    "c": "°C", "°c": "°C", "celsius": "°C", "degc": "°C",
    "f": "°F", "°f": "°F", "fahrenheit": "°F", "degf": "°F",
    "k": "K", "kelvin": "K",
}


def _convert_temp(val, src, dst):
    if src == "°C":
        c = val
    elif src == "°F":
        c = (val - 32.0) * 5.0 / 9.0
    else:
        c = val - 273.15
    if dst == "°C":
        return c
    if dst == "°F":
        return c * 9.0 / 5.0 + 32.0
    return c + 273.15


# Static offline approximate USD base rates (non-blocking fallback when no local rates cache exists)
_OFFLINE_USD_RATES = {
    "USD": 1.0, "EUR": 0.92, "UAH": 41.5, "GBP": 0.79, "PLN": 4.05,
    "CHF": 0.88, "CAD": 1.39, "AUD": 1.53, "JPY": 152.0, "CNY": 7.24,
    "CZK": 23.5, "SEK": 10.7, "NOK": 11.0, "DKK": 6.86, "INR": 84.5,
    "TRY": 34.5, "KRW": 1395.0, "BRL": 5.8, "MXN": 20.3,
}
_CURRENCY_SYMS = {"$": "USD", "€": "EUR", "£": "GBP", "₴": "UAH", "¥": "JPY"}
_RATES_CACHE = {"path": None, "mtime": None, "data": None}


def _load_currency_rates():
    """Read optional local cached currency rates JSON without ever making blocking network calls."""
    import config as C
    path = C.env("RATES_FILE") or os.path.join(C.CACHE_DIR, "rates.json")
    try:
        st = os.stat(path)
        if _RATES_CACHE["path"] == path and _RATES_CACHE["mtime"] == st.st_mtime_ns and _RATES_CACHE["data"]:
            return _RATES_CACHE["data"]
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        rates = raw.get("rates") if isinstance(raw, dict) else None
        if isinstance(rates, dict) and "USD" in rates:
            clean = {str(k).upper(): float(v) for k, v in rates.items()
                     if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0}
            if clean:
                note = f"cached {raw['date']}" if raw.get("date") else "cached rates"
                res = (clean, note)
                _RATES_CACHE.update(path=path, mtime=st.st_mtime_ns, data=res)
                return res
    except (OSError, ValueError, TypeError):
        pass
    return _OFFLINE_USD_RATES, "offline approx."


def _parse_amount_unit(left):
    """Split '<expr> <unit>' or '$<expr>' into (numeric_value, unit_token) or (None, None)."""
    s = left.strip()
    if not s:
        return None, None
    if s[0] in _CURRENCY_SYMS:
        val = eval_ast(s[1:].strip())
        if val is not None:
            return val, _CURRENCY_SYMS[s[0]]
    m = re.match(r"^(.*?)\s*([a-zA-Z°µ/][a-zA-Z0-9°µ/^]*)$", s)
    if not m:
        return None, None
    expr_part, unit_part = m.group(1).strip(), m.group(2).strip()
    if not expr_part:
        return None, None
    val = eval_ast(expr_part)
    if val is None:
        return None, None
    return val, unit_part


def _eval_unit_or_currency(q):
    s = q.strip()
    for m in reversed(list(re.finditer(r"\s+(?:to|in|as|->|→)\s+", s, re.I))):
        left, right = s[:m.start()].strip(), s[m.end():].strip()
        val, src_tok = _parse_amount_unit(left)
        if val is None or not src_tok:
            continue
        sl, dl = src_tok.lower(), right.lower()
        # 1) Temperature
        if sl in _TEMP_ALIASES and dl in _TEMP_ALIASES:
            su, du = _TEMP_ALIASES[sl], _TEMP_ALIASES[dl]
            out = _convert_temp(float(val), su, du)
            num_s = fmt_num(out, sig=10)
            return {"value": f"{num_s} {du}", "num_value": num_s, "unit": du,
                    "name": f"= {num_s} {du}", "sub": f"{fmt_num(val, sig=10)} {su} → {du}",
                    "expr": None, "confident": True}
        # 2) Linear physical units
        for cat, table in _UNIT_CATS.items():
            if sl in table and dl in table:
                su, sf = table[sl]
                du, df = table[dl]
                out = float(val) * sf / df
                num_s = fmt_num(out, sig=10)
                return {"value": f"{num_s} {du}", "num_value": num_s, "unit": du,
                        "name": f"= {num_s} {du}", "sub": f"{fmt_num(val, sig=10)} {su} → {du}",
                        "expr": None, "confident": True}
        # 3) Currency (non-blocking cached or offline approximate table)
        su = _CURRENCY_SYMS.get(src_tok, src_tok.upper())
        du = _CURRENCY_SYMS.get(right, right.upper())
        rates, note = _load_currency_rates()
        if su in rates and du in rates:
            out = float(val) * rates[du] / rates[su]
            num_s = f"{out:.2f}" if abs(out) >= 0.01 else fmt_num(out, sig=6)
            if num_s.endswith(".00"):
                num_s = num_s[:-3]
            return {"value": f"{num_s} {du}", "num_value": num_s, "unit": du,
                    "name": f"= {num_s} {du}",
                    "sub": f"{fmt_num(val, sig=10)} {su} → {du} ({note})",
                    "expr": None, "confident": True}
    return None


def evaluate(q):
    """Evaluate a math expression, base literal/conversion, unit conversion, or currency conversion.

    Returns dict {"value", "num_value", "unit", "name", "sub", "expr", "confident"} or None.
    """
    if not isinstance(q, str):
        return None
    s = q.strip()
    if not s or len(s) > MAX_EXPR_LEN or not any(ch.isdigit() for ch in s):
        return None
    res = _eval_base_conversion(s)
    if res is not None:
        return res
    res = _eval_unit_or_currency(s)
    if res is not None:
        return res
    # Pure arithmetic / base literal expression
    has_base = bool(_BASE_LIT.search(s))
    expr = calc_expr(s)
    if not has_base and expr is None:
        # Allow expressions with extra math funcs (asin, acos, atan, tau, min, max)
        if not re.search(r"[+\-*/%^×÷]|\(", s.lstrip("-+ ")):
            return None
        if not any(ch in s for ch in "+-*/^×÷%()"):
            return None
    val = eval_ast(s)
    if val is None:
        return None
    # Single plain number without operators or base prefix is not a calculation
    if not has_base and not re.search(r"[+\-*/%^×÷()]", s):
        return None
    num_s = fmt_num(val, sig=12)
    confident = has_base or bool(re.search(r"[*/^()+×÷%]|\s-\s|[a-z]", s.lower()))
    sub = s
    if has_base and isinstance(val, int):
        sub = f"{s} · {_format_bases(val)}"
    return {"value": num_s, "num_value": num_s, "unit": "",
            "name": "= " + num_s, "sub": sub, "expr": expr, "confident": confident}
