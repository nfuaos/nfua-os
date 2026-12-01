"""Currency converter without any GUI: exchange rates from the National Bank of Ukraine, a cache
in the settings folder, cross rates through UAH, and the input state of the Currency mode.

Source: the NBU's open, keyless API (official rates against the hryvnia, about 60 currencies):

    https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json
    [{"r030": 840, "txt": "Долар США", "rate": 41.5325, "cc": "USD", "exchangedate": "16.11.2026"}, ...]

Only a plain GET with a generic user agent: no cookies, no personal data, no other headers.
Rates are fetched at most once a day when the mode opens, and on "Update rates"; a failed fetch
keeps the cached rates. `$NFUA_CALC_RATES_URL` points at another source (tests: a local stand-in
server; `file://` works too). Standard library only; nothing here touches the network on import.
"""

import json
import os
import time
import urllib.request
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

import engine as E
import hooks

NBU_URL = "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?json"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64)"
TIMEOUT = 10
BASE = "UAH"
DEFAULT_PAIR = ("UAH", "USD")

# Classic calculator style names ("Country - Currency"); the NBU's own names are Ukrainian.
NAMES = {
    "AED": "United Arab Emirates - Dirham", "AMD": "Armenia - Dram", "AUD": "Australia - Dollar",
    "AZN": "Azerbaijan - Manat", "BDT": "Bangladesh - Taka", "BGN": "Bulgaria - Lev",
    "BRL": "Brazil - Real", "BYN": "Belarus - Ruble", "CAD": "Canada - Dollar", "CHF": "Switzerland - Franc",
    "CLP": "Chile - Peso", "CNY": "China - Yuan", "CZK": "Czech Republic - Koruna", "DKK": "Denmark - Krone",
    "DZD": "Algeria - Dinar", "EGP": "Egypt - Pound", "EUR": "Europe - Euro", "GBP": "United Kingdom - Pound",
    "GEL": "Georgia - Lari", "HKD": "Hong Kong SAR - Dollar", "HUF": "Hungary - Forint",
    "IDR": "Indonesia - Rupiah", "ILS": "Israel - New Shekel", "INR": "India - Rupee", "IQD": "Iraq - Dinar",
    "IRR": "Iran - Rial", "ISK": "Iceland - Krona", "JPY": "Japan - Yen", "KGS": "Kyrgyzstan - Som",
    "KRW": "Korea - Won", "KZT": "Kazakhstan - Tenge", "LBP": "Lebanon - Pound", "LYD": "Libya - Dinar",
    "MAD": "Morocco - Dirham", "MDL": "Moldova - Leu", "MXN": "Mexico - Peso", "MYR": "Malaysia - Ringgit",
    "NOK": "Norway - Krone", "NZD": "New Zealand - Dollar", "PHP": "Philippines - Peso",
    "PKR": "Pakistan - Rupee", "PLN": "Poland - Zloty", "RON": "Romania - Leu", "RSD": "Serbia - Dinar",
    "RUB": "Russia - Ruble", "SAR": "Saudi Arabia - Riyal", "SEK": "Sweden - Krona", "SGD": "Singapore - Dollar",
    "THB": "Thailand - Baht", "TJS": "Tajikistan - Somoni", "TMT": "Turkmenistan - Manat",
    "TND": "Tunisia - Dinar", "TRY": "Turkey - Lira", "TWD": "Taiwan - Dollar", "UAH": "Ukraine - Hryvnia",
    "USD": "United States - Dollar", "UZS": "Uzbekistan - Sum", "VND": "Vietnam - Dong",
    "XDR": "IMF - Special Drawing Rights", "ZAR": "South Africa - Rand", "ARS": "Argentina - Peso",
    "COP": "Colombia - Peso", "PEN": "Peru - Sol", "QAR": "Qatar - Riyal", "KWD": "Kuwait - Dinar",
    "BHD": "Bahrain - Dinar", "OMR": "Oman - Rial", "JOD": "Jordan - Dinar", "NGN": "Nigeria - Naira",
    "KES": "Kenya - Shilling", "LKR": "Sri Lanka - Rupee", "MNT": "Mongolia - Tugrik", "ETB": "Ethiopia - Birr",
    "GHS": "Ghana - Cedi", "ALL": "Albania - Lek", "MKD": "North Macedonia - Denar", "BAM": "Bosnia - Mark",
}
SYMBOLS = {"UAH": "₴", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "PLN": "zł", "CHF": "CHF",
           "KRW": "₩", "INR": "₹", "ILS": "₪", "TRY": "₺", "KZT": "₸", "GEL": "₾", "AZN": "₼", "THB": "฿",
           "VND": "₫", "PHP": "₱", "CAD": "$", "AUD": "$", "NZD": "$", "HKD": "$", "SGD": "$", "MXN": "$",
           "CZK": "Kč", "SEK": "kr", "NOK": "kr", "DKK": "kr", "HUF": "Ft", "RON": "lei", "BGN": "лв"}
ZERO_DECIMALS = {"JPY", "KRW", "VND", "IDR", "IRR", "HUF", "CLP", "ISK", "UZS", "IQD", "LBP", "KZT", "MNT"}
SKIP = {"XAU", "XAG", "XPT", "XPD"}          # metals: not currencies (the classic list has none)

ERR_UPDATE = "Couldn't update rates. Check your connection and try again."
ERR_NONE = "Rates are not available. Connect to the internet and select Update rates."


def name(code):
    return NAMES.get(code, code)


def decimals(code):
    return 0 if code in ZERO_DECIMALS else 2


# ------------------------------------------------------------------ fetch and cache

def cache_file():
    return os.path.join(os.path.dirname(hooks.config_file()), "rates.json")


def source_url():
    return os.environ.get("NFUA_CALC_RATES_URL") or NBU_URL


def parse_nbu(data):
    """NBU JSON (bytes or list) -> (rates {code: "UAH per unit" as text}, NBU date text).
    ValueError when it is not that format."""
    if isinstance(data, (bytes, str)):
        data = json.loads(data)
    if not isinstance(data, list):
        raise ValueError("not a list")
    rates, date = {BASE: "1"}, ""
    for it in data:
        if not isinstance(it, dict):
            continue
        cc, rate = it.get("cc"), it.get("rate")
        if not (isinstance(cc, str) and len(cc) == 3 and cc.isalpha() and cc.isupper()) or cc in SKIP:
            continue
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not rate > 0:
            continue
        rates[cc] = repr(rate) if isinstance(rate, float) else str(rate)
        date = date or str(it.get("exchangedate") or "")
    if len(rates) < 2:
        raise ValueError("no rates")
    return rates, date


def fetch(url=None, timeout=TIMEOUT):
    """One plain GET; returns the cache record. Raises OSError / ValueError on failure."""
    req = urllib.request.Request(url or source_url(), headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (fixed https / test URL)
        body = r.read(2_000_000)
    rates, date = parse_nbu(body)
    return {"source": "NBU", "date": date, "fetched": int(time.time()), "rates": rates}


def load_cache():
    try:
        with open(cache_file(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get("rates"), dict) and isinstance(d.get("fetched"), (int, float)):
            rates = {k: v for k, v in d["rates"].items() if isinstance(k, str) and isinstance(v, str)}
            if len(rates) >= 2:
                Fraction(rates.get("USD", "1"))
                d["rates"] = rates
                return d
    except (OSError, ValueError, TypeError):
        pass
    return None


def save_cache(rec):
    p = cache_file()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=1, sort_keys=True)
    os.replace(tmp, p)


def due(rec, now=None):
    """True when the cache is missing or was fetched before today (local day)."""
    if rec is None:
        return True
    now = time.time() if now is None else now
    return time.localtime(rec["fetched"])[:3] != time.localtime(now)[:3]


# ------------------------------------------------------------------ the mode's state

class CurrencyState:
    """Input amount (top) and result (bottom) between two currencies; rates from a cache record."""

    def __init__(self, src=DEFAULT_PAIR[0], dst=DEFAULT_PAIR[1]):
        self.src, self.dst = src, dst
        self.entry = "0"
        self.rec = None
        self.status = ""              # "", "updating", "failed"

    # ---- rates
    def set_rates(self, rec):
        self.rec = rec
        codes = self.codes()
        if codes:
            if self.src not in codes:
                self.src = DEFAULT_PAIR[0] if DEFAULT_PAIR[0] in codes else codes[0]
            if self.dst not in codes:
                self.dst = DEFAULT_PAIR[1] if DEFAULT_PAIR[1] in codes else codes[0]

    def codes(self):
        """Currencies on offer, sorted by their names (as the classic list)."""
        if not self.rec:
            return []
        return sorted(self.rec["rates"], key=lambda c: name(c).lower())

    @property
    def available(self):
        return bool(self.rec) and self.src in self.rec["rates"] and self.dst in self.rec["rates"]

    def rate(self, a=None, b=None):
        """Units of b for one a (cross rate through UAH), exact."""
        r = self.rec["rates"]
        return Fraction(r[a or self.src]) / Fraction(r[b or self.dst])

    # ---- texts
    @property
    def value(self):
        return Fraction(Decimal(self.entry))

    @property
    def result(self):
        return self.value * self.rate() if self.available else None

    @property
    def input_text(self):
        return E.entry_text(self.entry)

    @property
    def output_text(self):
        r = self.result
        if r is None:
            return "0"
        return money(r, decimals(self.dst))

    def rate_line(self):
        """'1 USD = 41.5325 UAH' (machine form; the page dresses it for the Region)."""
        if not self.available:
            return ""
        return "1 %s = %s %s" % (self.src, rate_text(self.rate()), self.dst)

    # ---- input (as the unit converter; no negative amounts)
    def digit(self, d):
        body = self.entry
        ip, dot, fp = body.partition(".")
        if dot and len(fp) >= max(decimals(self.src), 2) + 2:
            return
        if body == "0":
            body = str(d)
        elif sum(c.isdigit() for c in body) >= E.MAX_DIGITS:
            return
        else:
            body += str(d)
        self.entry = body

    def point(self):
        if "." not in self.entry:
            self.entry += "."

    def backspace(self):
        e = self.entry[:-1]
        self.entry = e if e else "0"

    def clear_entry(self):
        self.entry = "0"

    def swap(self):
        self.src, self.dst = self.dst, self.src

    def set_value(self, fr):
        fr = Fraction(fr)
        if fr < 0:
            return False
        s = E.fmt_number(fr, group=False)
        if "e" in s:
            return False
        self.entry = s
        return True


def money(fr, places):
    """Amount rounded to the currency's places, grouped: '1,234.50' (machine form)."""
    q = Decimal(1).scaleb(-places)
    d = (Decimal(fr.numerator) / Decimal(fr.denominator)).quantize(q, rounding=ROUND_HALF_UP)
    s = format(d, "f")
    ip, dot, fp = s.partition(".")
    neg = ip.startswith("-")
    return ("-" if neg else "") + E.group_int(ip.lstrip("-")) + dot + fp


def rate_text(fr):
    """A rate as the classic calculator shows it: 4 decimals, more for tiny rates (1 UAH = 0.02408 USD)."""
    if fr >= 1:
        places = 4
    else:
        d = Decimal(fr.numerator) / Decimal(fr.denominator)
        places = max(4, -d.adjusted() + 3)
    s = format((Decimal(fr.numerator) / Decimal(fr.denominator)).quantize(Decimal(1).scaleb(-places),
                                                                          rounding=ROUND_HALF_UP), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    ip, dot, fp = s.partition(".")
    return E.group_int(ip) + dot + fp
