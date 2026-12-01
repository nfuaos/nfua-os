"""A live picture of the Performance overlay over a stand-in game scene, drawn from the settings
the way the in-game counter lays it out (rows, the FPS row with frame time, the lows, history
graphs, the frame-time graph at the bottom), with moving sample numbers. Used by the settings
page (big) and the panel's Performance row (small). Items this computer cannot give are left
out, as in the game."""
import math
import random

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from nfua_common import fonts

from .. import hud

GRAPH_NAMES = {"g_gpu_load": "GPU Load", "g_cpu_load": "CPU Load", "g_gpu_clock": "GPU Core Clock",
               "g_gpu_mem_clock": "GPU Mem Clock", "g_vram": "VRAM", "g_ram": "RAM", "g_cpu_temp": "CPU Temp",
               "g_gpu_temp": "GPU Temp"}
GRAPH_KINDS = {"g_gpu_load": "gpu", "g_gpu_temp": "gpu", "g_gpu_clock": "gpu", "g_gpu_mem_clock": "gpu",
               "g_cpu_load": "cpu", "g_cpu_temp": "cpu", "g_vram": "vram", "g_ram": "ram"}
CLASSIC = {k.split("_")[0]: "#" + v for k, v in hud.CLASSIC.items()}


def fps_colour(fps):
    """Threshold colour for live FPS in color-coded mode: red < 30, amber < 60, green >= 60."""
    if fps < 30:
        return QColor("#e63946")
    if fps < 60:
        return QColor("#f59e0b")
    return QColor("#2ecc71")


class Sample:
    """Moving stand-in numbers (seeded: the same picture for the same tick)."""

    def __init__(self, seed=7):
        self.rng = random.Random(seed)
        self.tick = 0
        self.frames = [6.9 + self.rng.uniform(-0.5, 0.5) for _ in range(120)]
        self.hist = {k: [50 + 20 * math.sin(i / 9.0) for i in range(60)] for k in GRAPH_NAMES}

    def step(self):
        self.tick += 1
        r = self.rng
        ft = 6.9 + r.uniform(-0.6, 0.6) + (9.0 if r.random() < 0.03 else 0.0)
        self.frames = self.frames[1:] + [ft]
        for k, v in self.hist.items():
            self.hist[k] = v[1:] + [max(5, min(95, v[-1] + r.uniform(-6, 6)))]

    def numbers(self):
        fps = 1000.0 / (sum(self.frames[-10:]) / 10)
        srt = sorted(self.frames)
        return {"fps": int(round(fps)), "ft": self.frames[-1], "avg": int(round(1000.0 / (sum(self.frames) / len(self.frames)))),
                "low1": int(round(1000.0 / srt[-2])), "low01": int(round(1000.0 / srt[-1])),
                "gpu_load": int(self.hist["g_gpu_load"][-1]), "cpu_load": int(self.hist["g_cpu_load"][-1] / 2)}


class HudPreview(QWidget):
    """settings: a dict (settings.load() form); caps: {item: why}; scale: picture scale."""

    def __init__(self, lk, scale=1.0, parent=None):
        super().__init__(parent)
        self.lk, self.k = lk, scale
        self.s, self.caps, self.card = {}, {}, ""
        self.sample = Sample()
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)
        self.frozen = False
        self.zoom = 1.0                  # 2 = a close-up: the quarter of the screen the overlay sits in
        self.setMinimumSize(lk.px(int(480 * scale)), lk.px(int(270 * scale)))

    def set_state(self, s, caps, card=""):
        self.s, self.caps, self.card = dict(s), dict(caps or {}), card or ""
        self.update()

    def set_zoom(self, z):
        self.zoom = float(z)
        self.update()

    def freeze(self, on=True):
        self.frozen = on
        if on:
            self.timer.stop()
        elif self.isVisible():
            self.timer.start()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self.frozen:
            self.timer.start()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self.timer.stop()

    def _tick(self):
        self.sample.step()
        self.update()

    def heightForWidth(self, w):
        return w * 9 // 16

    # ---------------------------------------------------------------- drawing
    def rows(self, m, on):
        """[(label, colour key, [(value, unit)...])] in the counter's own order."""
        n = self.sample.numbers()
        out = []
        if "time" in on:
            out.append(("Time", "text", [("21:47:05", "")]))
        if "gpu_name" in on:
            out.append((self.card or "Graphics card", "gpu", []))
        if "gpu_load" in on:
            v = [("%d" % n["gpu_load"], "%")]
            if "gpu_temp" in on:
                v.append(("64", "°C"))
            if "gpu_hotspot" in on:
                v.append(("78", "°C"))
            if "gpu_fan" in on:
                v.append(("41", "%FAN"))
            if "gpu_clock" in on:
                v.append(("2745", "MHz"))
            if "gpu_power" in on:
                v.append(("231" + ("/240" if "gpu_power_limit" in on else ""), "W"))
            out.append(("GPU", "gpu", v))
        if "cpu_load" in on:
            v = [("%d" % n["cpu_load"], "%")]
            if "cpu_temp" in on:
                v.append(("58", "°C"))
            if "cpu_clock" in on:
                v.append(("3999", "MHz"))
            if "cpu_power" in on:
                v.append(("88", "W"))
            out.append(("CPU", "cpu", v))
        if "core_load" in on:
            for c in range(4):
                out.append(("CPU%d" % c, "cpu", [("%d" % (20 + 13 * c % 50), "%"), ("3999", "MHz")]))
        if "vram" in on:
            v = [("6.1", "GiB")]
            if "gpu_mem_clock" in on:
                v.append(("10501", "MHz"))
            if "gpu_mem_temp" in on:
                v.append(("70", "°C"))
            out.append(("VRAM", "vram", v))
        if "ram" in on:
            v = [("12.4", "GiB")]
            if "swap" in on:
                v.append(("0.1", "GiB"))
            out.append(("RAM", "ram", v))
        if "battery" in on:
            out.append(("BATT", "battery", [("87", "%")]))
        if "fps" in on or "frametime" in on:
            v = []
            if "fps" in on:
                v.append(("%d" % n["fps"], "FPS"))
            if "frametime" in on:
                v.append(("%.1f" % n["ft"], "ms"))
            out.append(("VK" if m.get("hud_compact") else "VULKAN", "engine", v))
        if "fps_limit" in on:
            out.append(("FPS limit", "engine", [("157", "")]))
        if "present_mode" in on:
            out.append(("Present", "engine", [("FIFO", "")]))
        if "resolution" in on:
            out.append(("Resolution", "engine", [("3840x2160", "")]))
        if "api" in on:
            out.append(("DXVK", "engine", [("2.7", "")]))
        if "wine" in on:
            out.append(("Proton", "wine", [("10.0", "")]))
        if "driver" in on:
            out.append(("Driver", "engine", [("595.1", "")]))
        if "network" in on:
            out.append(("NET", "network", [("1.2", "MiB/s")]))
        for i, name in (("avg", "AVG"), ("low1", "1%"), ("low01", "0.1%")):
            if i in on:
                out.append((name, "text", [("%d" % n[i], "FPS")]))
        return out

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        m = hud.model(self.s) if self.s else hud.model({"hud_preset": "pro"})
        z = max(1.0, self.zoom)
        W, H = self.width() * z, self.height() * z
        pos0 = m.get("hud_position") or "top-left"
        dx = {"left": 0.0, "right": self.width() - W, "center": (self.width() - W) / 2}[pos0.split("-")[1]]
        dy = 0.0 if pos0.startswith("top") else self.height() - H
        p.translate(dx, dy)
        self.scene(p, W, H)
        on = hud.shown(m, self.caps)
        if not on:
            p.end()
            return
        # the counter draws 24 px text on the game's picture; a 1080p-high picture shrunk to this size
        k = H / 1080.0 * (m.get("hud_scale") or 100) / 100.0
        fs = max(5.0, 24.0 * 1.25 * k)
        big = QFont(fonts.family("ui"))
        big.setPixelSize(max(5, int(round(fs))))
        big.setBold(True)
        small = QFont(big)
        small.setPixelSize(max(4, int(round(fs * 0.55))))
        small.setBold(False)
        fb, fsm = QFontMetricsF(big), QFontMetricsF(small)
        text = QColor(m.get("hud_text_colour") or "#f8fafc")
        labels = m.get("hud_labels") or "classic"
        accent = QColor(hud.ACCENT)
        try:
            from nfua_common import theme
            accent = QColor(theme.DARK.get("accent") or hud.ACCENT)
        except Exception:                                # noqa: BLE001
            pass

        def lab_colour(kind):
            if labels == "accent":
                return accent
            if labels == "plain":
                return text
            return QColor(CLASSIC.get(kind, "#" + hud.CLASSIC["engine_color"])) if kind != "text" else text
        rows = self.rows(m, on)
        n_fps = self.sample.numbers()["fps"]
        fps_only = on == {"fps"}
        if fps_only:
            rows = [("", "engine", [("%d" % n_fps, "")])]
        graphs = [g for g, _v in hud.GRAPHS if g in on]
        horiz = m.get("hud_layout") == "horizontal"
        pad = fs * 0.45
        lh = fs * (1.05 if m.get("hud_compact") else 1.25)
        gap = fs * 0.55

        def cell_w(v, u):
            return fb.horizontalAdvance(v) + (fsm.horizontalAdvance(u) + 1 if u else 0)
        labw = max([fb.horizontalAdvance(r[0]) for r in rows] + [0]) + (gap * 2 if not fps_only else 0)
        ncol = max([len(r[2]) for r in rows] + [1])
        colws = [max([cell_w(*r[2][j]) for r in rows if len(r[2]) > j and r[2][j][1]] + [fs * 2.6]) + gap
                 for j in range(ncol)]
        gh = fs * 2.2
        if horiz:
            widths = [(fb.horizontalAdvance(n) + gap if n else 0) + sum(cell_w(v, u) + gap for v, u in vals) + gap * 2
                      for n, _k, vals in rows]
            gw = fs * 6 if "frame_graph" in on else 0
            bw, bh = sum(widths) + gw + pad * 2, lh + pad * 2
            gw = max(0, min(gw, W - fs - (bw - gw)))
            bw = min(bw, W - fs * 0.8)
        else:
            table_w = labw + sum(colws)
            bw = pad * 2 + max(table_w, fs * 7 if (graphs or "frame_graph" in on) else 0)
            bh = pad * 2 + lh * len(rows) + (len(graphs) + (1 if "frame_graph" in on else 0)) * (gh + fs * 0.7)
        pos = m.get("hud_position") or "top-left"
        ox = (m.get("hud_offset_x") or 0) * H / 2160.0
        oy = (m.get("hud_offset_y") or 0) * H / 2160.0
        margin = fs * 0.4
        x = {"left": margin + ox, "right": W - bw - margin - ox, "center": (W - bw) / 2}[pos.split("-")[1]]
        y = margin + oy if pos.startswith("top") else H - bh - margin - oy
        bg = QColor("#020202")
        bg.setAlphaF(max(0.0, min(1.0, (m.get("hud_opacity") if m.get("hud_opacity") is not None else 40) / 100.0)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(x, y, bw, bh), fs * 0.2, fs * 0.2)
        outline = bool(m.get("hud_outline"))

        def txt(px, py, s, font, colour):
            if outline:
                path = QPainterPath()
                path.addText(QPointF(px, py), font, s)
                p.setPen(QPen(QColor(0, 0, 0, 230), max(1.0, fs / 9.0)))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
            p.setFont(font)
            p.setPen(colour)
            p.drawText(QPointF(px, py), s)

        def value(cx, cy, v, u, right_edge=None, val_colour=None):
            """A number right-aligned to the cell (unit raised and small after it)."""
            uw = fsm.horizontalAdvance(u) + 1 if u else 0
            vx = (right_edge - uw - fb.horizontalAdvance(v)) if right_edge is not None else cx
            txt(vx, cy, v, big, val_colour or text)
            if u:
                txt(vx + fb.horizontalAdvance(v) + 1, cy - fs * 0.42, u, small, text)
            return fb.horizontalAdvance(v) + uw

        def cell_colour(kind, u):
            if labels == "classic" and (fps_only or (kind == "engine" and u == "FPS")):
                return fps_colour(n_fps)
            return text

        cy = y + pad + fs
        if horiz:
            cx = x + pad
            for name, kind, vals in rows:
                if name:
                    txt(cx, cy, name, big, lab_colour(kind))
                    cx += fb.horizontalAdvance(name) + gap
                for v, u in vals:
                    cx += value(cx, cy, v, u, val_colour=cell_colour(kind, u)) + gap
                cx += gap * 2
            if "frame_graph" in on and gw > fs:
                self.graph(p, QRectF(cx, y + pad, gw, lh), lab_colour("frametime"), self.sample.frames, 0, 20)
            p.end()
            return
        for name, kind, vals in rows:
            if fps_only:
                value(x + pad, cy, vals[0][0], "", val_colour=cell_colour(kind, ""))
                cy += lh
                continue
            txt(x + pad, cy, name, big, lab_colour(kind))
            edge = x + pad + labw
            for j, (v, u) in enumerate(vals):
                if not u:                                # a text value (clock, resolution): after the label
                    value(edge - gap, cy, v, "")
                    break
                edge += colws[j]
                value(0, cy, v, u, right_edge=edge - gap, val_colour=cell_colour(kind, u))
            cy += lh
        cy += fs * 0.5
        for g in graphs:
            col = lab_colour(GRAPH_KINDS[g])
            txt(x + pad, cy - fs * 0.15, GRAPH_NAMES[g], small, col)
            self.graph(p, QRectF(x + pad, cy, bw - pad * 2, gh), col, self.sample.hist[g], 0, 100)
            cy += gh + fs * 0.7
        if "frame_graph" in on:
            frames = self.sample.frames
            ft_col = lab_colour("frametime")
            txt(x + pad, cy - fs * 0.15, "Frametime", small, ft_col)
            mm = "min: %.1fms, max: %.1fms" % (min(frames), max(frames))
            txt(x + bw - pad - fsm.horizontalAdvance(mm), cy - fs * 0.15, mm, small, text)
            self.graph(p, QRectF(x + pad, cy, bw - pad * 2, gh), ft_col, frames, 0, 20, bars="histogram" in on)
        p.end()

    @staticmethod
    def graph(p, r, colour, data, lo, hi, bars=False):
        p.setPen(QPen(colour, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        n = len(data)
        if bars:
            p.setBrush(colour)
            p.setPen(Qt.PenStyle.NoPen)
            bw = r.width() / n
            for i, v in enumerate(data):
                h = r.height() * max(0.0, min(1.0, (v - lo) / (hi - lo)))
                p.drawRect(QRectF(r.x() + i * bw, r.bottom() - h, max(1.0, bw - 0.5), h))
            return
        path = QPainterPath()
        for i, v in enumerate(data):
            pt = QPointF(r.x() + r.width() * i / max(1, n - 1),
                         r.bottom() - r.height() * max(0.0, min(1.0, (v - lo) / (hi - lo))))
            if i:
                path.lineTo(pt)
            else:
                path.moveTo(pt)
        p.drawPath(path)

    def scene(self, p, W, H):
        """A stand-in game picture: sky, hills, a road (so opacity and outline can be judged)."""
        g = QLinearGradient(0, 0, 0, H)
        g.setColorAt(0.0, QColor("#6a9ccf"))
        g.setColorAt(0.55, QColor("#cfe0ee"))
        g.setColorAt(0.56, QColor("#4f7a3a"))
        g.setColorAt(1.0, QColor("#2d4a22"))
        p.fillRect(QRectF(0, 0, W, H), g)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#5d6b78"))
        hills = QPainterPath()
        hills.moveTo(0, H * 0.56)
        for i in range(9):
            hills.lineTo(W * (i + 0.5) / 8, H * (0.40 + 0.08 * ((i * 37) % 5) / 4))
        hills.lineTo(W, H * 0.56)
        hills.closeSubpath()
        p.drawPath(hills)
        p.setBrush(QColor("#3b3b3b"))
        road = QPainterPath()
        road.moveTo(W * 0.47, H * 0.56)
        road.lineTo(W * 0.53, H * 0.56)
        road.lineTo(W * 0.80, H)
        road.lineTo(W * 0.20, H)
        road.closeSubpath()
        p.drawPath(road)
        p.setBrush(QColor("#f0f0f0"))
        for i in range(5):
            t0, t1 = 0.58 + i * 0.09, 0.62 + i * 0.09
            w0, w1 = 0.004 + i * 0.003, 0.006 + i * 0.003
            p.drawPolygon(*[QPointF(W * (0.5 - w0), H * t0), QPointF(W * (0.5 + w0), H * t0),
                            QPointF(W * (0.5 + w1), H * t1), QPointF(W * (0.5 - w1), H * t1)])
