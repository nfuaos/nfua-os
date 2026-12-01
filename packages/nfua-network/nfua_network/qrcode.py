"""Pure-Python QR Code encoder (ISO/IEC 18004, Byte mode, EC Level M, Versions 1-15) and Wi-Fi payload
formatter (`WIFI:T:...;S:...;P:...;;`). Zero external libraries, zero network calls.
"""

# (total_data_cw, ec_cw_per_block, g1_blocks, g1_data_cw, g2_blocks, g2_data_cw) for EC Level M
_M_TABLE = {
    1: (16, 10, 1, 16, 0, 0),
    2: (28, 16, 1, 28, 0, 0),
    3: (44, 26, 1, 44, 0, 0),
    4: (64, 18, 2, 32, 0, 0),
    5: (86, 24, 2, 43, 0, 0),
    6: (108, 16, 4, 27, 0, 0),
    7: (124, 18, 4, 31, 0, 0),
    8: (154, 22, 2, 38, 2, 39),
    9: (182, 22, 3, 36, 2, 37),
    10: (216, 26, 4, 43, 1, 44),
    11: (254, 30, 1, 50, 4, 51),
    12: (290, 22, 6, 36, 2, 37),
    13: (334, 22, 8, 37, 1, 38),
    14: (365, 24, 4, 40, 5, 41),
    15: (415, 24, 5, 41, 5, 42),
}

_ALIGN = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
    11: (6, 30, 54),
    12: (6, 32, 58),
    13: (6, 34, 62),
    14: (6, 26, 46, 66),
    15: (6, 26, 48, 70),
}

_REMAINDER = {1: 0, 2: 7, 3: 7, 4: 7, 5: 7, 6: 7, 7: 0, 8: 0, 9: 0, 10: 0, 11: 0, 12: 0, 13: 0, 14: 3, 15: 3}

# GF(256) tables with primitive polynomial x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rs_gen(n):
    g = [1]
    for i in range(n):
        nxt = [0] * (len(g) + 1)
        root = _EXP[i]
        for j, coef in enumerate(g):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        g = nxt
    return g


def _rs_ec(data, ec_len):
    gen = _rs_gen(ec_len)
    rem = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = rem[i]
        if coef != 0:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gf_mul(gen[j], coef)
    return rem[len(data):]


def _escape_wifi(text):
    out = []
    for ch in text or "":
        if ch in ("\\", ";", ",", '"', ":"):
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def wifi_payload(ssid, security, password="", hidden=False):
    """Standard phone-scannable Wi-Fi QR string (`WIFI:T:...;S:...;P:...;;`)."""
    sec = {"wpa-psk": "WPA", "sae": "WPA", "WPA": "WPA", "wep": "WEP", "WEP": "WEP",
           "open": "nopass", "none": "nopass", "owe": "nopass", "nopass": "nopass"}.get(security or "", "WPA")
    parts = ["T:" + sec, "S:" + _escape_wifi(ssid)]
    if sec != "nopass" and password:
        parts.append("P:" + _escape_wifi(password))
    if hidden:
        parts.append("H:true")
    return "WIFI:%s;;" % ";".join(parts)


def _pick_version(byte_len):
    for v in range(1, 16):
        cc_bits = 8 if v <= 9 else 16
        cap_bytes = (_M_TABLE[v][0] * 8 - 4 - cc_bits) // 8
        if byte_len <= cap_bytes:
            return v
    raise ValueError("Data too long for QR code (%d bytes)" % byte_len)


def _encode_bits(payload, version):
    total_data_cw = _M_TABLE[version][0]
    bits = [0, 1, 0, 0]                       # Byte mode (0100)
    cc_bits = 8 if version <= 9 else 16
    n = len(payload)
    for shift in range(cc_bits - 1, -1, -1):
        bits.append((n >> shift) & 1)
    for b in payload:
        for shift in range(7, -1, -1):
            bits.append((b >> shift) & 1)
    cap_bits = total_data_cw * 8
    term = min(4, cap_bits - len(bits))
    bits.extend([0] * term)
    while len(bits) % 8:
        bits.append(0)
    pad = (0xEC, 0x11)
    pi = 0
    while len(bits) < cap_bits:
        val = pad[pi % 2]
        for shift in range(7, -1, -1):
            bits.append((val >> shift) & 1)
        pi += 1
    return [sum(bits[i + k] << (7 - k) for k in range(8)) for i in range(0, len(bits), 8)]


def _interleave(data_cw, version):
    _tot, ec_len, g1_n, g1_len, g2_n, g2_len = _M_TABLE[version]
    blocks, ec_blocks = [], []
    pos = 0
    for count, length in ((g1_n, g1_len), (g2_n, g2_len)):
        for _ in range(count):
            blk = data_cw[pos:pos + length]
            pos += length
            blocks.append(blk)
            ec_blocks.append(_rs_ec(blk, ec_len))
    out = []
    max_data = max(len(b) for b in blocks)
    for i in range(max_data):
        for blk in blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_len):
        for ec in ec_blocks:
            out.append(ec[i])
    bits = []
    for cw in out:
        for shift in range(7, -1, -1):
            bits.append((cw >> shift) & 1)
    bits.extend([0] * _REMAINDER[version])
    return bits


def _bch_format(mask_id):
    # EC Level M = 0b00
    data = mask_id & 0x7
    v = data << 10
    for i in range(4, -1, -1):
        if v & (1 << (i + 10)):
            v ^= 0x537 << i
    return ((data << 10) | v) ^ 0x5412


def _bch_version(version):
    v = version << 12
    for i in range(5, -1, -1):
        if v & (1 << (i + 12)):
            v ^= 0x1F25 << i
    return (version << 12) | v


def _build_base(version):
    size = 4 * version + 17
    mod = [[False] * size for _ in range(size)]
    func = [[False] * size for _ in range(size)]

    def put(r, c, dark):
        mod[r][c] = dark
        func[r][c] = True

    def finder(r0, c0):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if 0 <= r < size and 0 <= c < size:
                    dark = (0 <= dr <= 6 and 0 <= dc <= 6 and (
                        dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4)))
                    put(r, c, dark)

    finder(0, 0)
    finder(0, size - 7)
    finder(size - 7, 0)

    centers = _ALIGN[version]
    for r in centers:
        for c in centers:
            if func[r][c]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    put(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)

    for i in range(8, size - 8):
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)

    put(4 * version + 9, 8, True)

    # Reserve format info areas
    for i in range(9):
        if i != 6:
            func[8][i] = True
            func[i][8] = True
    for i in range(size - 8, size):
        func[8][i] = True
    for i in range(size - 7, size):
        func[i][8] = True

    # Version info (V >= 7)
    if version >= 7:
        vbits = _bch_version(version)
        for i in range(18):
            bit = bool((vbits >> i) & 1)
            r = i // 3
            c = size - 11 + (i % 3)
            put(r, c, bit)
            put(c, r, bit)
    return mod, func


def _place_bits(mod, func, bits):
    size = len(mod)
    idx = 0
    up = True
    c = size - 1
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for dc in (0, -1):
                col = c + dc
                if not func[r][col]:
                    mod[r][col] = bool(bits[idx]) if idx < len(bits) else False
                    idx += 1
        up = not up
        c -= 2


_MASKS = (
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: ((r * c) % 2) + ((r * c) % 3) == 0,
    lambda r, c: (((r * c) % 2) + ((r * c) % 3)) % 2 == 0,
    lambda r, c: (((r + c) % 2) + ((r * c) % 3)) % 2 == 0,
)


def _apply_format(mat, mask_id):
    size = len(mat)
    fmt = _bch_format(mask_id)
    coords1 = ((8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
               (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8))
    for i, (r, c) in enumerate(coords1):
        mat[r][c] = bool((fmt >> (14 - i)) & 1)
    for i in range(7):
        mat[size - 1 - i][8] = bool((fmt >> (14 - i)) & 1)
    for i in range(8):
        mat[8][size - 8 + i] = bool((fmt >> (7 - i)) & 1)


def _penalty(mat):
    n = len(mat)
    score = 0
    # Rule 1: 5+ consecutive modules in row/col
    for r in range(n):
        run_r = run_c = 1
        for c in range(1, n):
            if mat[r][c] == mat[r][c - 1]:
                run_r += 1
            else:
                if run_r >= 5:
                    score += run_r - 2
                run_r = 1
            if mat[c][r] == mat[c - 1][r]:
                run_c += 1
            else:
                if run_c >= 5:
                    score += run_c - 2
                run_c = 1
        if run_r >= 5:
            score += run_r - 2
        if run_c >= 5:
            score += run_c - 2
    # Rule 2: 2x2 blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = mat[r][c]
            if mat[r][c + 1] == v and mat[r + 1][c] == v and mat[r + 1][c + 1] == v:
                score += 3
    # Rule 3: finder-like 1:1:3:1:1 patterns
    p1 = (True, False, True, True, True, False, True, False, False, False, False)
    p2 = (False, False, False, False, True, False, True, True, True, False, True)
    for r in range(n):
        row = mat[r]
        col = [mat[k][r] for k in range(n)]
        for i in range(n - 10):
            if tuple(row[i:i + 11]) in (p1, p2):
                score += 40
            if tuple(col[i:i + 11]) in (p1, p2):
                score += 40
    # Rule 4: dark module balance
    dark = sum(1 for row in mat for v in row if v)
    pct = (dark * 100) // (n * n)
    prev5 = abs(pct - (pct % 5) - 50) // 5
    next5 = abs(pct + (5 - pct % 5) - 50) // 5
    score += min(prev5, next5) * 10
    return score


def encode(text):
    """Return a square boolean matrix (`True` = dark module) for UTF-8 TEXT."""
    payload = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    version = _pick_version(len(payload))
    bits = _interleave(_encode_bits(payload, version), version)
    base, func = _build_base(version)
    _place_bits(base, func, bits)
    size = len(base)
    best, best_score = None, None
    for mask_id, fn in enumerate(_MASKS):
        cand = [[(not base[r][c]) if (not func[r][c] and fn(r, c)) else base[r][c] for c in range(size)]
                for r in range(size)]
        _apply_format(cand, mask_id)
        sc = _penalty(cand)
        if best_score is None or sc < best_score:
            best_score, best = sc, cand
    return best


def render_qimage(matrix, module_px=8, quiet=4):
    """Render MATRIX into a crisp black-on-white QImage with a QUIET-module border."""
    from PyQt6.QtGui import QColor, QImage, QPainter
    n = len(matrix)
    side = (n + 2 * quiet) * module_px
    img = QImage(side, side, QImage.Format.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    black = QColor("#000000")
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                p.fillRect((c + quiet) * module_px, (r + quiet) * module_px, module_px, module_px, black)
    p.end()
    return img
