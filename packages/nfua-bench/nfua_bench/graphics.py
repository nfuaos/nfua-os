"""3D Graphics (offscreen OpenGL shader render) & Desktop/Media (VA-API + raster pacing) benchmarks."""
import ctypes
import math
import os
import shutil
import subprocess
import time

from nfua_common import gpu as nfua_gpu
from nfua_common import hw

from . import privacy

_SOFTWARE_TOKENS = ("llvmpipe", "softpipe", "swrast", "swiftshader", "lavapipe", "mesa offscreen")

_VERT_SRC = """
#version 120
attribute vec2 a_pos;
varying vec2 v_uv;
void main() {
    v_uv = a_pos * 0.5 + 0.5;
    gl_Position = vec4(a_pos, 0.0, 1.0);
}
"""

_FRAG_SRC = """
#version 120
varying vec2 v_uv;
uniform float u_time;

float map_scene(vec3 p, float t) {
    vec3 z = p;
    float dr = 1.0;
    float r = 0.0;
    float c_t = cos(t * 0.37);
    float s_t = sin(t * 0.37);
    mat2 rot = mat2(c_t, -s_t, s_t, c_t);
    for (int j = 0; j < 8; j++) {
        z.xz = rot * z.xz;
        z = abs(z) - vec3(0.45, 0.42, 0.48);
        if (z.x < z.y) z.xy = z.yx;
        if (z.x < z.z) z.xz = z.zx;
        if (z.y < z.z) z.yz = z.zy;
        z = z * 1.48 - vec3(0.32, 0.28, 0.30);
        dr *= 1.48;
        r = length(z);
    }
    return (r - 0.85) / dr;
}

vec3 calc_normal(vec3 p, float t) {
    vec2 e = vec2(0.0025, -0.0025);
    return normalize(
        e.xyy * map_scene(p + e.xyy, t) +
        e.yyx * map_scene(p + e.yyx, t) +
        e.yxy * map_scene(p + e.yxy, t) +
        e.xxx * map_scene(p + e.xxx, t)
    );
}

void main() {
    vec2 uv = v_uv * 2.0 - 1.0;
    uv.x *= 1.7777778;
    float t = u_time;

    vec3 ro = vec3(1.85 * sin(t * 0.25), 0.55 * cos(t * 0.31), 1.85 * cos(t * 0.25));
    vec3 ta = vec3(0.0, 0.0, 0.0);
    vec3 ww = normalize(ta - ro);
    vec3 uu = normalize(cross(ww, vec3(0.0, 1.0, 0.0)));
    vec3 vv = cross(uu, ww);
    vec3 rd = normalize(uv.x * uu + uv.y * vv + 1.55 * ww);

    // 3D raymarch pass (96 steps * 8 fractal folds + volumetric glow)
    float dist = 0.0;
    float glow = 0.0;
    float min_d = 100.0;
    for (int i = 0; i < 96; i++) {
        vec3 pos = ro + rd * dist;
        float d = map_scene(pos, t);
        min_d = min(min_d, abs(d));
        glow += exp(-3.2 * abs(d)) * 0.024;
        dist += max(0.010, abs(d) * 0.55);
    }

    vec3 hit = ro + rd * min(dist, 4.5);
    vec3 n = calc_normal(hit, t);
    vec3 light_dir = normalize(vec3(0.65, 0.82, 0.48));
    vec3 view_dir = -rd;
    vec3 half_v = normalize(light_dir + view_dir);
    float diff = max(dot(n, light_dir), 0.0);
    float spec = pow(max(dot(n, half_v), 0.0), 48.0);
    float fres = pow(1.0 - max(dot(n, view_dir), 0.0), 3.0);

    // Multi-octave complex fractal + fBm shading loop (192 iterations)
    vec2 z = uv * 0.72 + vec2(0.08 * sin(t), 0.08 * cos(t * 0.8));
    vec2 c = vec2(-0.745 + 0.06 * cos(t * 0.5), 0.186 + 0.06 * sin(t * 0.6));
    float f_acc = 0.0;
    float amp = 0.5;
    for (int k = 0; k < 192; k++) {
        z = vec2(z.x * z.x - z.y * z.y, 2.0 * z.x * z.y) + c;
        float m2 = dot(z, z);
        f_acc += amp * exp(-0.42 * m2) * (0.5 + 0.5 * sin(m2 * 1.7 + float(k) * 0.15));
        z = clamp(z, -3.5, 3.5);
        amp *= 0.985;
    }

    vec3 base_col = mix(vec3(0.05, 0.12, 0.28), vec3(0.08, 0.68, 0.96), clamp(f_acc * 0.22, 0.0, 1.0));
    vec3 rim_col = vec3(0.22, 0.95, 0.69);
    vec3 col = base_col * (0.25 + 0.75 * diff)
             + vec3(0.95, 0.98, 1.0) * spec * 0.85
             + rim_col * (fres * 0.45 + glow * 0.55)
             + vec3(0.03, 0.06, 0.12) * exp(-min_d * 4.0);
    col = col / (1.0 + col * 0.35);
    gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
"""


def is_software_renderer(renderer_str):
    low = (renderer_str or "").lower()
    return any(tok in low for tok in _SOFTWARE_TOKENS)


def _ensure_qt_app():
    from PyQt6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    if app is not None:
        return app, False
    # If DISPLAY is absent or platform is unset, fall back safely to offscreen.
    if not os.environ.get("QT_QPA_PLATFORM") and not os.environ.get("DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    return QGuiApplication(["nfua-bench"]), True


def probe_vulkan_renderer(quick=False):
    """Optional non-blocking Vulkan device name probe (returns None if unavailable/headless/quick)."""
    if quick or not os.environ.get("DISPLAY"):
        return None
    vk = shutil.which("vulkaninfo")
    if not vk:
        return None
    try:
        r = subprocess.run([vk, "--summary"], capture_output=True, text=True,
                           timeout=1.5, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            return None
        for line in r.stdout.splitlines():
            if "deviceName" in line and "=" in line:
                name = line.split("=", 1)[1].strip()
                if name and not is_software_renderer(name):
                    return privacy.sanitize_text(name) or None
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def run_graphics_3d(quick=False):
    """Run an offscreen OpenGL shader pass via QOffscreenSurface + QOpenGLContext."""
    width, height = (960, 540) if quick else (1920, 1080)
    t0 = time.monotonic()

    try:
        from PyQt6.QtGui import QOffscreenSurface, QOpenGLContext, QSurfaceFormat
        from PyQt6.QtOpenGL import (
            QOpenGLBuffer,
            QOpenGLFramebufferObject,
            QOpenGLFramebufferObjectFormat,
            QOpenGLShader,
            QOpenGLShaderProgram,
            QOpenGLVersionFunctionsFactory,
            QOpenGLVersionProfile,
        )
    except Exception as e:
        return _fallback_3d(str(e), width, height, (time.monotonic() - t0) * 1000.0)

    _app, _created = _ensure_qt_app()

    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.SingleBuffer)
    fmt.setDepthBufferSize(0)

    surf = QOffscreenSurface()
    surf.setFormat(fmt)
    surf.create()
    if not surf.isValid():
        return _fallback_3d("offscreen surface unavailable", width, height, (time.monotonic() - t0) * 1000.0)

    ctx = QOpenGLContext()
    ctx.setFormat(fmt)
    if not ctx.create() or not ctx.makeCurrent(surf):
        surf.destroy()
        return _fallback_3d("OpenGL context unavailable", width, height, (time.monotonic() - t0) * 1000.0)

    try:
        prof = QOpenGLVersionProfile()
        prof.setVersion(2, 0)
        f = QOpenGLVersionFunctionsFactory.get(prof, ctx)
        if f is None:
            return _fallback_3d("OpenGL 2.0 functions unavailable", width, height,
                                (time.monotonic() - t0) * 1000.0)
        renderer_raw = f.glGetString(0x1F01)  # GL_RENDERER
        vendor_raw = f.glGetString(0x1F00)    # GL_VENDOR
        version_raw = f.glGetString(0x1F02)   # GL_VERSION
        renderer = str(renderer_raw or "Unknown OpenGL")
        vendor = str(vendor_raw or "Unknown")
        gl_version = str(version_raw or "")
        sw = is_software_renderer(renderer) or is_software_renderer(vendor)

        fbo_fmt = QOpenGLFramebufferObjectFormat()
        fbo_fmt.setAttachment(QOpenGLFramebufferObject.Attachment.NoAttachment)
        fbo = QOpenGLFramebufferObject(width, height, fbo_fmt)
        if not fbo.isValid() or not fbo.bind():
            return _fallback_3d("FBO bind failed", width, height, (time.monotonic() - t0) * 1000.0,
                                renderer=renderer, sw=sw)

        prog = QOpenGLShaderProgram()
        if not prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, _VERT_SRC) or \
           not prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, _FRAG_SRC) or \
           not prog.link():
            fbo.release()
            return _fallback_3d("shader compile failed: %s" % prog.log(), width, height,
                                (time.monotonic() - t0) * 1000.0, renderer=renderer, sw=sw)

        verts = (ctypes.c_float * 12)(
            -1.0, -1.0, 1.0, -1.0, -1.0, 1.0,
            -1.0, 1.0, 1.0, -1.0, 1.0, 1.0,
        )
        vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        vbo.create()
        vbo.bind()
        vbo.allocate(bytes(verts), ctypes.sizeof(verts))

        pos_loc = prog.attributeLocation("a_pos")
        time_loc = prog.uniformLocation("u_time")

        f.glViewport(0, 0, width, height)
        prog.bind()
        prog.enableAttributeArray(pos_loc)
        prog.setAttributeBuffer(pos_loc, 0x1406, 0, 2, 0)  # GL_FLOAT = 0x1406

        # Warmup pass: wake GPU clocks and stabilize shader/driver pipeline
        warm_t0 = time.monotonic()
        warm_min = 2 if quick else 8
        warm_sec = 0.05 if quick else 0.20
        warm_cap = 0.15 if quick else 0.45
        wi = 0
        while wi < warm_min or (time.monotonic() - warm_t0) < warm_sec:
            prog.setUniformValue(time_loc, 0.05 * (wi + 1))
            f.glDrawArrays(0x0004, 0, 6)  # GL_TRIANGLES
            f.glFinish()
            wi += 1
            if (time.monotonic() - warm_t0) >= warm_cap:
                break

        # Batched fixed-duration timed workload (1.25s Full, 0.25s Quick; glFinish per batch)
        target_sec = 0.25 if quick else 1.25
        batch_size = 1 if sw else (2 if quick else 4)
        min_frames = 1 if sw else (4 if quick else 8)
        max_sec = 0.45 if quick else 2.0
        t_render = time.monotonic()
        done = 0
        while True:
            for _ in range(batch_size):
                done += 1
                prog.setUniformValue(time_loc, 0.05 * done)
                f.glDrawArrays(0x0004, 0, 6)
            f.glFinish()
            el = time.monotonic() - t_render
            if el >= target_sec and done >= min_frames:
                break
            if el >= max_sec:
                break
        dt = max(1e-6, time.monotonic() - t_render)
        fps = done / dt
        mpix_s = (fps * width * height) / 1e6

        prog.disableAttributeArray(pos_loc)
        prog.release()
        vbo.release()
        vbo.destroy()
        fbo.release()

        vk_name = None if sw else probe_vulkan_renderer(quick=quick)
        return {
            "gl_available": True,
            "software_renderer": sw,
            "renderer": privacy.sanitize_text(renderer) or "OpenGL",
            "vendor": privacy.sanitize_text(vendor) or "Unknown",
            "gl_version": privacy.sanitize_text(gl_version),
            "vulkan_renderer": vk_name,
            "resolution": "%dx%d" % (width, height),
            "frames": done,
            "fps": round(fps, 2),
            "mpix_s": round(mpix_s, 2),
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
        }
    finally:
        ctx.doneCurrent()
        surf.destroy()


def _fallback_3d(reason, width, height, elapsed_ms, renderer=None, sw=True):
    return {
        "gl_available": False,
        "software_renderer": sw,
        "renderer": privacy.sanitize_text(renderer or "Offscreen (No GL)") or "Offscreen",
        "vendor": "None",
        "gl_version": "",
        "resolution": "%dx%d" % (width, height),
        "frames": 0,
        "fps": 0.0,
        "mpix_s": 0.0,
        "note": privacy.sanitize_text(reason),
        "elapsed_ms": round(elapsed_ms, 2),
    }


def probe_vaapi():
    """Wake-free probe of hardware video decode capabilities (VA-API / NVDEC)."""
    cards = nfua_gpu.real_gpus(nfua_gpu.cards())
    has_nv = nfua_gpu.nvidia_present(cs=cards)
    vaapi_cards = [c for c in cards if c.get("driver") in nfua_gpu.VAAPI]
    render_nodes = []
    try:
        render_nodes = [n for n in sorted(os.listdir(hw.path("/dev/dri"))) if n.startswith("renderD")]
    except OSError:
        pass

    profiles = []
    vainfo = shutil.which("vainfo")
    if vainfo and render_nodes and os.environ.get("DISPLAY"):
        try:
            r = subprocess.run([vainfo, "--display", "drm", "--device", "/dev/dri/" + render_nodes[0]],
                               capture_output=True, text=True, timeout=3, stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    if "VAProfile" in line and "VAEntrypointVLD" in line:
                        prof = line.strip().split()[0].replace("VAProfile", "").rstrip(":")
                        if prof and prof not in profiles:
                            profiles.append(prof)
        except (OSError, subprocess.SubprocessError):
            pass

    available = bool(profiles or (vaapi_cards and render_nodes) or has_nv)
    if profiles:
        summary = "VA-API (%s)" % ", ".join(profiles[:4])
    elif has_nv:
        summary = "NVDEC / VA-API Bridge"
    elif vaapi_cards and render_nodes:
        summary = "VA-API (%s)" % vaapi_cards[0].get("driver", "mesa")
    else:
        summary = "Software Decode Only"
    return {
        "vaapi_available": available,
        "profiles": profiles[:8],
        "render_nodes": len(render_nodes),
        "summary": summary,
    }


def run_desktop_media(quick=False):
    """Probe VA-API + run time-bounded Qt QImage/QPainter 2D UI & media frame compositing benchmark."""
    from PyQt6.QtCore import QRectF, Qt
    from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter

    _app, _created = _ensure_qt_app()
    va = probe_vaapi()

    w, h = (960, 540) if quick else (1920, 1080)
    target_sec = 0.15 if quick else 1.0
    min_frames = 4 if quick else 10
    max_sec = 0.40 if quick else 1.8

    canvas = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    video_frame = QImage(w // 2, h // 2, QImage.Format.Format_RGB32)
    video_frame.fill(QColor("#1e4e79"))

    # Seed deterministic pattern in simulated decoded media frame
    vp = QPainter(video_frame)
    grad = QLinearGradient(0, 0, video_frame.width(), video_frame.height())
    grad.setColorAt(0.0, QColor("#0d6efd"))
    grad.setColorAt(1.0, QColor("#20c997"))
    vp.fillRect(video_frame.rect(), grad)
    vp.end()

    font = QFont("sans-serif", 16)
    font.setBold(True)
    frame_times = []

    def draw_frame(idx):
        p = QPainter(canvas)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(0, 0, w, h, QColor("#12161f"))
        # Scaled video surface blit
        p.drawImage(QRectF(w * 0.04, h * 0.08, w * 0.60, h * 0.60), video_frame)
        # Translucent UI cards + text
        for c in range(4):
            y = h * (0.10 + c * 0.21)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(36, 44, 62, 220))
            p.drawRoundedRect(QRectF(w * 0.67, y, w * 0.29, h * 0.17), 12.0, 12.0)
            p.setPen(QColor("#e8eef8"))
            p.setFont(font)
            p.drawText(QRectF(w * 0.69, y + 10, w * 0.25, h * 0.12),
                       Qt.AlignmentFlag.AlignVCenter, "Layer %d · %d" % (c + 1, idx))
        p.end()

    # Warmup 1 frame outside timed loop
    draw_frame(0)

    frames = 0
    t_start = time.monotonic()
    while True:
        ft0 = time.monotonic()
        draw_frame(frames)
        now = time.monotonic()
        frame_times.append((now - ft0) * 1000.0)
        frames += 1
        el = now - t_start
        if (el >= target_sec and frames >= min_frames) or el >= max_sec:
            break

    total_s = max(1e-6, time.monotonic() - t_start)
    fps = frames / total_s
    # Scale quick 540p fps equivalent to 1080p pixel rate
    norm_scale = (w * h) / float(1920 * 1080)
    eff_1080p_fps = fps * norm_scale
    sorted_ft = sorted(frame_times)
    p95_ms = sorted_ft[min(len(sorted_ft) - 1, int(math.ceil(0.95 * len(sorted_ft))) - 1)] if sorted_ft else 0.0

    return {
        "fps_1080p_eq": round(eff_1080p_fps, 2),
        "raw_fps": round(fps, 2),
        "frame_p95_ms": round(p95_ms, 2),
        "resolution": "%dx%d" % (w, h),
        "frames": frames,
        "vaapi_available": va["vaapi_available"],
        "hw_decode": va["summary"],
        "profiles": va["profiles"],
        "elapsed_ms": round(total_s * 1000.0, 2),
    }
