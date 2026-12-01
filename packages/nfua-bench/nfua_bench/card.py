"""1200x675 Privacy-Safe PNG Flex Card renderer (`Copy Flex Card` & `Save PNG`) for NFUA-IDX v3.0."""
import os

from PyQt6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from nfua_common.qt import crisp

from . import INDEX_VERSION, SEASON, graphics, privacy, scoring

CARD_W = 1200
CARD_H = 675

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PARTS_DIR = os.path.join(HERE, "assets", "parts")
TIERS_DIR = os.path.join(HERE, "assets", "tiers")


def _font(px, bold=False):
    f = QFont(crisp.default_family())
    f.setPixelSize(px)
    f.setBold(bold)
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def _load_asset_image(base_dir, size_dir, filename):
    for cand in (size_dir, "png256", "png64", "png36"):
        p = os.path.join(base_dir, cand, filename)
        if os.path.isfile(p):
            img = QImage(p)
            if not img.isNull():
                return img
    return None


def header_pill_rect(title_font):
    """Compute pill rect safely past the measured title width (handles wider fonts like DejaVu Sans)."""
    title_w = QFontMetrics(title_font).horizontalAdvance("NFUA PERFORMANCE INDEX")
    pill_w = 148
    pill_x = min(762 - pill_w, max(420, 46 + title_w + 18))
    return QRectF(pill_x, 40, pill_w, 28)


def render_image(result, delta=None, extra_redact=()):
    """Render a crisp 1200x675 privacy-safe QImage Flex Card for RESULT."""
    _qa, _created = graphics._ensure_qt_app()
    img = QImage(CARD_W, CARD_H, QImage.Format.Format_ARGB32)
    img.fill(QColor("#0a0e16"))

    total_elo = int(result.get("total_elo") if result.get("total_elo") is not None else (result.get("total_points") or 0))
    tier = str(result.get("tier") or scoring.tier_for(total_elo))
    t_info = scoring.tier_info(tier)
    accent = QColor(t_info["color"])
    glow = QColor(t_info["highlight"])

    w_pct = int(result.get("world_percentile") if result.get("world_percentile") is not None else scoring.world_percentile(total_elo))
    specs = privacy.sanitize_specs(result.get("specs") or {}, extra_redact=extra_redact)
    cats = result.get("categories") or {}
    weakest = result.get("weakest") or {}
    flex_tags = result.get("flex_tags") or []

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # 1. Backdrop gradient + subtle geometric grid
    bg = QLinearGradient(0, 0, CARD_W, CARD_H)
    bg.setColorAt(0.0, QColor("#0b101b"))
    bg.setColorAt(0.55, QColor("#111827"))
    bg.setColorAt(1.0, QColor("#090d16"))
    p.fillRect(0, 0, CARD_W, CARD_H, bg)

    # Tier radial glow behind right hero emblem
    rad = QRadialGradient(QPointF(969, 250), 300)
    g1 = QColor(glow)
    g1.setAlpha(62)
    g2 = QColor(accent)
    g2.setAlpha(18)
    rad.setColorAt(0.0, g1)
    rad.setColorAt(0.55, g2)
    rad.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.fillRect(0, 0, CARD_W, CARD_H, rad)

    # Subtle grid lines
    p.setPen(QPen(QColor(255, 255, 255, 10), 1))
    for gx in range(40, CARD_W, 48):
        p.drawLine(gx, 0, gx, CARD_H)
    for gy in range(40, CARD_H, 48):
        p.drawLine(0, gy, CARD_W, gy)

    # Outer frame border
    p.setPen(QPen(QColor(255, 255, 255, 26), 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(14, 14, CARD_W - 28, CARD_H - 28), 20, 20)

    # 2. Header strip
    title_font = _font(26, bold=True)
    pill_rect = header_pill_rect(title_font)
    p.setPen(QColor("#f3f6fc"))
    p.setFont(title_font)
    p.drawText(QRectF(46, 36, max(200.0, pill_rect.left() - 56), 36),
               Qt.AlignmentFlag.AlignVCenter, "NFUA PERFORMANCE INDEX")

    # Version pill
    p.setPen(QPen(accent, 1.5))
    p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 36))
    p.drawRoundedRect(pill_rect, 14, 14)
    p.setPen(glow)
    p.setFont(_font(14, bold=True))
    p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, INDEX_VERSION)

    # Privacy-safe sanitized hardware spec strip
    spec_line = privacy.sanitize_text(
        "%s  ·  %s  ·  %s  ·  %s" % (specs["cpu"], specs["gpu"], specs["ram"], specs["storage"]),
        extra_redact=extra_redact,
    )
    p.setPen(QColor("#9fb0c9"))
    p.setFont(_font(15))
    fm = p.fontMetrics()
    spec_elided = fm.elidedText(spec_line, Qt.TextElideMode.ElideRight, 720)
    p.drawText(QRectF(46, 80, 720, 26), Qt.AlignmentFlag.AlignVCenter, spec_elided)

    # 3. Left column: 6 Hardware Channels with transparent part icons & unique gradients
    card_rect = QRectF(44, 122, 718, 472)
    p.setPen(QPen(QColor(255, 255, 255, 22), 1.5))
    p.setBrush(QColor(15, 22, 35, 210))
    p.drawRoundedRect(card_rect, 16, 16)

    y = 140
    row_h = 74
    for key in scoring.CATEGORY_ORDER:
        row = cats.get(key) or {}
        st = scoring.PART_STYLES[key]
        title = scoring.CATEGORY_LABELS[key]
        elo = int(row.get("elo") if row.get("elo") is not None else (row.get("points") or 0))
        summary = privacy.sanitize_text(row.get("summary") or "", extra_redact=extra_redact)
        is_weak = (not weakest.get("balanced")) and (weakest.get("key") == key)

        grad_s = QColor(st["grad_start"])
        grad_e = QColor(st["grad_end"])
        text_c = QColor("#ffc857" if is_weak else st["text_hex"])

        # Left accent bar
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(grad_s)
        p.drawRoundedRect(QRectF(56, y + 6, 3.5, 50), 1.5, 1.5)

        # Floating transparent part icon (NO box behind it)
        part_img = _load_asset_image(PARTS_DIR, "png64", st["icon"])
        if part_img is not None:
            p.drawImage(QRectF(68, y + 10, 42, 42), part_img)

        # Title
        p.setPen(QColor("#e8eef9"))
        p.setFont(_font(16, bold=True))
        p.drawText(QRectF(122, y + 2, 260, 24), Qt.AlignmentFlag.AlignVCenter, title)

        # Optional Elo / % delta + Elo readout
        elo_text = "{:,} ELO".format(elo)
        d_row = (delta or {}).get("categories", {}).get(key)
        if d_row and d_row.get("delta_pct"):
            dp = float(d_row["delta_pct"])
            sign = "+" if dp > 0 else ""
            arrow = "▲" if dp >= 0 else "▼"
            d_str = "%s %s%.1f%%" % (arrow, sign, dp)
            p.setPen(QColor("#38f2af" if dp >= 0 else "#ff6b6b"))
            p.setFont(_font(13, bold=True))
            p.drawText(QRectF(420, y + 2, 165, 24), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, d_str)

        p.setPen(text_c)
        p.setFont(_font(16, bold=True))
        p.drawText(QRectF(590, y + 2, 150, 24), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, elo_text)

        # Raw units summary
        p.setPen(QColor("#8fa2be"))
        p.setFont(_font(12))
        s_elided = p.fontMetrics().elidedText(summary, Qt.TextElideMode.ElideRight, 616)
        p.drawText(QRectF(122, y + 26, 616, 18), Qt.AlignmentFlag.AlignVCenter, s_elided)

        # Unique channel gradient bar
        track = QRectF(122, y + 48, 618, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#1e293d"))
        p.drawRoundedRect(track, 5, 5)

        frac = max(0.03, min(1.0, elo / float(scoring.ELO_BAR_MAX)))
        fill_rect = QRectF(122, y + 48, 618 * frac, 10)
        bar_grad = QLinearGradient(fill_rect.left(), 0, fill_rect.right(), 0)
        bar_grad.setColorAt(0.0, grad_s)
        bar_grad.setColorAt(1.0, grad_e)
        p.setBrush(bar_grad)
        p.drawRoundedRect(fill_rect, 5, 5)
        y += row_h

    # 4. Right column: Hero Tier Emblem + Elo + World Percentile + Flex Badges + Limiting Factor
    hero_rect = QRectF(784, 122, 370, 472)
    p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 110), 2))
    p.setBrush(QColor(15, 22, 35, 225))
    p.drawRoundedRect(hero_rect, 18, 18)

    tier_img = _load_asset_image(TIERS_DIR, "png256", t_info["icon"])
    if tier_img is not None:
        p.drawImage(QRectF(969 - 66, 138, 132, 132), tier_img)

    p.setPen(QColor("#ffffff"))
    p.setFont(_font(36, bold=True))
    p.drawText(QRectF(804, 272, 330, 44), Qt.AlignmentFlag.AlignCenter, "{:,} ELO".format(total_elo))

    # Tier Pill
    tier_pill = QRectF(869, 322, 200, 32)
    p.setPen(QPen(glow, 1.8))
    p.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 55))
    p.drawRoundedRect(tier_pill, 16, 16)
    p.setPen(QColor("#ffffff"))
    p.setFont(_font(14, bold=True))
    p.drawText(tier_pill, Qt.AlignmentFlag.AlignCenter, tier.upper())

    # World Percentile + Compare delta
    pct_line = "Top %d%% in the world" % w_pct
    if delta and delta.get("delta_elo"):
        pct_line = "%s  ·  %s" % (pct_line, scoring.format_elo_delta(delta["delta_elo"]))
    p.setPen(glow)
    p.setFont(_font(13, bold=True))
    p.drawText(QRectF(800, 362, 338, 22), Qt.AlignmentFlag.AlignCenter, pct_line)

    # Flex / Roast badges (up to 4 compact pills)
    badge_y = 394
    shown_tags = [privacy.sanitize_text(t.get("label") or "", extra_redact=extra_redact)
                  for t in flex_tags if isinstance(t, dict) and t.get("label")][:4]
    if shown_tags:
        bx_row_y = badge_y
        p.setFont(_font(11, bold=True))
        fm_b = p.fontMetrics()
        # Lay out centered two-per-row or flowing pills cleanly
        cur_row = []
        rows = []
        cur_w = 0
        for lbl in shown_tags:
            pw = fm_b.horizontalAdvance(lbl) + 20
            if cur_row and cur_w + 8 + pw > 330:
                rows.append(cur_row)
                cur_row = [(lbl, pw)]
                cur_w = pw
            else:
                cur_row.append((lbl, pw))
                cur_w += (8 if cur_row[:-1] else 0) + pw
        if cur_row:
            rows.append(cur_row)
        for r_items in rows[:2]:
            tot_w = sum(w for _, w in r_items) + max(0, len(r_items) - 1) * 8
            rx = 969.0 - tot_w / 2.0
            for lbl, pw in r_items:
                pill = QRectF(rx, bx_row_y, pw, 22)
                p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 120), 1))
                p.setBrush(QColor(255, 255, 255, 16))
                p.drawRoundedRect(pill, 11, 11)
                p.setPen(QColor("#e2e8f0"))
                p.drawText(pill, Qt.AlignmentFlag.AlignCenter, lbl)
                rx += pw + 8
            bx_row_y += 28

    # Limiting Factor / System Balance
    w_balanced = bool(weakest.get("balanced", weakest.get("key") is None))
    w_title = privacy.sanitize_text(weakest.get("label") or "Balanced System", extra_redact=extra_redact)
    w_tip = privacy.sanitize_text(weakest.get("tip") or "", extra_redact=extra_redact)
    if w_balanced:
        p.setPen(QColor("#38f2af"))
        w_hdr_text = "System Balance: Well Balanced"
    else:
        w_elo = int(weakest.get("elo") if weakest.get("elo") is not None else (weakest.get("points") or 0))
        p.setPen(QColor("#ffc857"))
        w_hdr_text = "Limiting Factor: %s (%s ELO)" % (w_title, "{:,}".format(w_elo))
    p.setFont(_font(13, bold=True))
    p.drawText(QRectF(804, 462, 330, 36), Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, w_hdr_text)

    p.setPen(QColor("#b8c5da"))
    p.setFont(_font(12))
    p.drawText(QRectF(808, 502, 322, 76), Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap, w_tip)

    # 5. Bottom Footer + NFUA OS corner stamp
    p.setPen(QColor("#6e809d"))
    p.setFont(_font(13))
    mode_tag = "Quick Mode" if result.get("quick") else "Full Calibration"
    if result.get("categories", {}).get("graphics_3d", {}).get("software_renderer"):
        mode_tag += "  ·  Software GL Fallback"
    p.drawText(QRectF(46, 614, 720, 28), Qt.AlignmentFlag.AlignVCenter,
               "%s  ·  %s  ·  Privacy-Safe Card  ·  %s" % (specs["display"], SEASON, mode_tag))

    # NFUA OS corner badge
    badge = QRectF(1018, 610, 136, 34)
    path = QPainterPath()
    path.addRoundedRect(badge, 8, 8)
    p.fillPath(path, QColor(accent.red(), accent.green(), accent.blue(), 42))
    p.setPen(QPen(accent, 1.5))
    p.drawPath(path)
    p.setPen(QColor("#ffffff"))
    p.setFont(_font(15, bold=True))
    p.drawText(badge, Qt.AlignmentFlag.AlignCenter, "NFUA OS")

    p.end()
    return img


def save_png(result, out_path, delta=None, extra_redact=()):
    """Render and write privacy-safe 1200x675 PNG (zero personal tEXt chunks)."""
    img = render_image(result, delta=delta, extra_redact=extra_redact)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp = out_path + ".tmp"
    if not img.save(tmp, "PNG"):
        raise OSError("Failed to write PNG to %s" % out_path)
    os.replace(tmp, out_path)
    return out_path


def png_bytes(result, delta=None, extra_redact=()):
    img = render_image(result, delta=delta, extra_redact=extra_redact)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())
