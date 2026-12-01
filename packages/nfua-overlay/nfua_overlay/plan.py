"""What a capture runs, as plain data: screen, size, encoder, sound tracks and the ffmpeg command.

Pure functions plus small read-only probes (`ffmpeg -encoders`, `xdpyinfo`, `pactl get-default-*`).
`--plan` prints this; an agent session may run it (nothing starts). The backend interface
(`Backend`) lets a second capture program be added later beside ffmpeg."""
import os
import re
import shlex
import shutil
import subprocess

SEGMENT_SECONDS = 2
RATE = 48000
_ENCODERS = None

CODECS = {   # codec -> (graphics card encoder, fallback on the processor)
    "hevc": ("hevc_nvenc", "libx265"),
    "h264": ("h264_nvenc", "libx264"),
    "av1": ("av1_nvenc", "libsvtav1"),
}


def ffmpeg_bin(env=None):
    env = os.environ if env is None else env
    return env.get("NFUA_OVERLAY_FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"


def encoders(env=None):
    """Names of the video encoders this ffmpeg has (cached)."""
    global _ENCODERS
    if _ENCODERS is None:
        names = set()
        try:
            r = subprocess.run([ffmpeg_bin(env), "-hide_banner", "-encoders"], capture_output=True,
                               text=True, timeout=10)
            for line in r.stdout.splitlines():
                m = re.match(r"\s*V\S*\s+(\S+)", line)
                if m:
                    names.add(m.group(1))
        except (OSError, subprocess.SubprocessError):
            pass
        _ENCODERS = names
    return _ENCODERS


def nvidia_present(env=None):
    """NVIDIA's driver drives a card (gpuinfo.nvidia_present: /proc/driver/nvidia/gpus or a 0x10de
    card bound to "nvidia", under $NFUA_GPU_ROOT in tests; a stale /dev/nvidiactl does not count)."""
    from . import gpuinfo
    return gpuinfo.nvidia_present(env)


def encode_api(env=None):
    """'nvenc' (NVIDIA's driver drives a card), 'vaapi' (the desktop's AMD / Intel card) or None."""
    from . import gpuinfo
    api, _card = gpuinfo.encode_card(env)
    return None if api == "software" else api


def render_node(env=None):
    """The VAAPI device for ffmpeg (the encoding card's render node)."""
    from . import gpuinfo
    _api, card = gpuinfo.encode_card(env)
    return (card or {}).get("render") or "/dev/dri/renderD128"


QSV_RUNTIMES = ("libmfx-gen.so*", "libmfxhw64.so*")             # the Intel media runtime QSV needs
LIB_DIRS = ("usr/lib/x86_64-linux-gnu", "usr/lib64", "usr/lib", "usr/local/lib")


def qsv_ready(env=None):
    """Intel QSV can run: the encoding card is Intel (i915 / xe) and the Intel media runtime is
    installed (ffmpeg's encoder list is checked by the caller)."""
    import glob
    from . import gpuinfo
    api, card = gpuinfo.encode_card(env)
    if api != "vaapi" or not card or card["driver"] not in ("i915", "xe"):
        return False
    return any(glob.glob(gpuinfo.path(env, d, pat)) for d in LIB_DIRS for pat in QSV_RUNTIMES)


def choose_encoder(codec, env=None, have=None, gpu=None, qsv=None):
    """(encoder name, codec actually used, note). `gpu`: True / 'nvenc' = NVIDIA's encoder,
    'vaapi' = AMD / Intel through VAAPI (Intel QSV first when `qsv` / `qsv_ready`), False = none;
    None = look (`encode_api`).
    `$NFUA_OVERLAY_ENCODER` forces one (tests use libx264: no graphics card needed)."""
    env = os.environ if env is None else env
    forced = env.get("NFUA_OVERLAY_ENCODER")
    if forced:
        used = "hevc" if "265" in forced or "hevc" in forced else "av1" if "av1" in forced else "h264"
        return forced, used, "forced by $NFUA_OVERLAY_ENCODER"
    have = encoders(env) if have is None else have
    api = encode_api(env) if gpu is None else ("nvenc" if gpu is True else gpu or None)
    hw, sw = CODECS.get(codec, CODECS["hevc"])
    if api == "nvenc" and hw in have:
        return hw, codec, "graphics card"
    if api == "vaapi":
        use_qsv = qsv is not False and (qsv or qsv_ready(env))
        for c in (codec, "hevc", "h264"):               # the asked codec first, on QSV, then on VAAPI
            if use_qsv and c in ("hevc", "h264") and c + "_qsv" in have:
                return c + "_qsv", c, "graphics card (Intel QSV)"
            if c + "_vaapi" in have:
                return c + "_vaapi", c, "graphics card (VAAPI)"
    if sw in have:
        return sw, codec, "processor (no graphics card encoder)"
    if "libx264" in have:
        return "libx264", "h264", "processor, H.264 (no %s encoder)" % codec
    return None, None, "no usable video encoder in ffmpeg"


def screen_size(display, env=None):
    """(width, height) of the X screen, or None."""
    env = dict(os.environ if env is None else env)
    env["DISPLAY"] = display
    try:
        r = subprocess.run(["xdpyinfo", "-display", display], capture_output=True, text=True, timeout=5, env=env)
        m = re.search(r"dimensions:\s+(\d+)x(\d+)", r.stdout)
        if m:
            return int(m.group(1)), int(m.group(2))
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def out_size(size, resolution):
    """The encoded size: native, or scaled to a height (never up), both even."""
    w, h = size
    if resolution != "native":
        th = int(resolution)
        if th < h:
            w, h = w * th / h, th
    return int(w) // 2 * 2, int(h) // 2 * 2


def default_source(kind, env=None):
    """The current default output's monitor ('desktop') or default input ('mic'), via pactl."""
    try:
        if kind == "desktop":
            r = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True, timeout=3)
            return (r.stdout.strip() + ".monitor") if r.returncode == 0 and r.stdout.strip() else None
        r = subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True, timeout=3)
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, subprocess.SubprocessError):
        return None


def reader(kind, source, channels, env=None):
    """The command that writes the track as raw s16le PCM to stdout. A stand-in command from
    $NFUA_OVERLAY_AUDIO_<KIND> wins (tests: a tone generator, never a real device)."""
    env = os.environ if env is None else env
    stand_in = env.get("NFUA_OVERLAY_AUDIO_" + kind.upper())
    if stand_in:
        return ["sh", "-c", stand_in]
    if not source:
        return None
    if shutil.which("parec"):
        return ["parec", "--device=" + source, "--format=s16le", "--rate=%d" % RATE,
                "--channels=%d" % channels, "--raw", "--latency-msec=40"]
    if shutil.which("pw-record"):
        return ["pw-record", "--target", source, "--format", "s16", "--rate", str(RATE),
                "--channels", str(channels), "-"]
    return None


def tracks(s, env=None, resolve=True):
    """The sound tracks in their order in the file: [{'name', 'title', 'channels', 'source', 'reader'}]."""
    out = []
    for kind, on, title, ch, key in (("desktop", s["desktop_audio"], "Desktop sound", 2, "desktop_source"),
                                     ("mic", s["mic"], "Microphone", 1, "mic_source")):
        if not on:
            continue
        src = s.get(key) or (default_source(kind, env) if resolve else None)
        out.append({"name": kind, "title": title, "channels": ch, "source": src,
                    "reader": reader(kind, src, ch, env)})
    return out


def video_args(enc, size, osize, fps):
    """The filter + encoder part of the command."""
    w, h = osize
    g = fps * SEGMENT_SECONDS
    if enc.endswith("_qsv"):
        vf = ("" if osize == tuple(size) else "scale=%d:%d," % (w, h)) + "format=nv12"
        return ["-vf", vf, "-c:v", enc, "-preset", "veryfast", "-g", str(g), "-bf", "0"]
    if enc.endswith("_vaapi"):
        vf = "format=nv12,hwupload" + ("" if osize == tuple(size) else ",scale_vaapi=w=%d:h=%d" % (w, h))
        return ["-vf", vf, "-c:v", enc, "-g", str(g), "-bf", "0"]
    if enc.endswith("_nvenc"):
        vf = "hwupload_cuda" + ("" if osize == tuple(size) else ",scale_cuda=%d:%d" % (w, h))
        return ["-vf", vf, "-c:v", enc, "-preset", "p4", "-tune", "ll", "-g", str(g), "-bf", "0",
                "-forced-idr", "1"]
    vf = ("" if osize == tuple(size) else "scale=%d:%d," % (w, h)) + "format=yuv420p"
    extra = {"libx264": ["-preset", "ultrafast", "-tune", "zerolatency"],
             "libx265": ["-preset", "ultrafast", "-tune", "zerolatency"],
             "libsvtav1": ["-preset", "12"]}.get(enc, [])
    return ["-vf", vf, "-c:v", enc] + extra + ["-g", str(g), "-bf", "0"]


MIX_TITLE = "Desktop sound + microphone"


def audio_graph(s, track_list):
    """(filter_complex or None, [(map label, title, bit rate)]) for the sound inputs 1..n.
    Desktop + microphone: track 1 = both mixed (every player hears the voice), the microphone
    raised by `mic_gain_db` first; with `separate_tracks` also track 2 = desktop, 3 = microphone."""
    names = [t["name"] for t in track_list]
    gain = int(s.get("mic_gain_db", 0) or 0)
    if "desktop" in names and "mic" in names:
        di, mi = names.index("desktop") + 1, names.index("mic") + 1
        sep = bool(s.get("separate_tracks"))
        g = "[%d:a]aformat=channel_layouts=stereo,volume=%ddB%s;" % (mi, gain, ",asplit=2[mic][mic2]" if sep else "[mic]")
        if sep:
            g += "[%d:a]asplit=2[desk][desk2];" % di
            g += "[desk][mic]amix=inputs=2:duration=longest:normalize=0[mix]"
            return g, [("[mix]", MIX_TITLE, "192k"), ("[desk2]", "Desktop sound", "160k"), ("[mic2]", "Microphone", "128k")]
        g += "[%d:a][mic]amix=inputs=2:duration=longest:normalize=0[mix]" % di
        return g, [("[mix]", MIX_TITLE, "192k")]
    if "mic" in names:
        mi = names.index("mic") + 1
        return "[%d:a]volume=%ddB[mic]" % (mi, gain), [("[mic]", "Microphone", "96k")]
    if "desktop" in names:
        return None, [("%d:a" % (names.index("desktop") + 1), "Desktop sound", "160k")]
    return None, []


def output_titles(s, names):
    """Titles of the sound tracks in the file, in order (for the joins and gpu-screen-recorder)."""
    return [title for _l, title, _r in audio_graph(s, [{"name": n} for n in names])[1]]


def build(s, display, size, ring, enc, fifos, track_list, env=None, device=None, area=None):
    """The ffmpeg command for one capture run writing the ring (2 s segments). `device` = the VAAPI
    / QSV render node for a *_vaapi / *_qsv encoder (default: the encoding card's). `area` = (x, y,
    w, h) of the game's monitor (several monitors); None = the whole screen (the old command)."""
    offset = (0, 0)
    if area:
        offset, size = (area[0], area[1]), (area[2], area[3])
    fps = int(s["fps"])
    osize = out_size(size, s["resolution"])
    br = int(s["bitrate_now"])
    # stdin stays open: the daemon stops ffmpeg with "q" (a clean end; in ffmpeg 8 a SIGINT
    # aborts the segment being written)
    argv = [ffmpeg_bin(env), "-hide_banner", "-loglevel", "warning", "-y"]
    if enc.endswith("_nvenc"):
        argv += ["-init_hw_device", "cuda=cu", "-filter_hw_device", "cu"]
    elif enc.endswith("_vaapi"):
        argv += ["-vaapi_device", device or render_node(env)]
    elif enc.endswith("_qsv"):
        argv += ["-qsv_device", device or render_node(env)]
    argv += ["-thread_queue_size", "64", "-f", "x11grab", "-framerate", str(fps),
             "-draw_mouse", "1" if s["cursor"] else "0", "-video_size", "%dx%d" % tuple(size),
             "-i", "%s+%d,%d" % ((display,) + offset)]
    for t, fifo in zip(track_list, fifos):
        # raw PCM needs no probing: without these ffmpeg reads ~5 s of sound before it starts
        argv += ["-thread_queue_size", "1024", "-probesize", "32", "-analyzeduration", "0", "-f", "s16le",
                 "-ar", str(RATE), "-ac", str(t["channels"]), "-i", fifo]
    graph, outs = audio_graph(s, track_list)
    if graph:
        argv += ["-filter_complex", graph]
    argv += ["-map", "0:v"]
    for label, _title, _rate in outs:
        argv += ["-map", label]
    argv += video_args(enc, size, osize, fps)
    argv += ["-b:v", "%dM" % br, "-maxrate", "%dM" % br, "-bufsize", "%dM" % (2 * br),
             "-force_key_frames", "expr:gte(t,n_forced*%d)" % SEGMENT_SECONDS]
    for i, (_label, title, rate) in enumerate(outs):
        argv += ["-c:a:%d" % i, "aac", "-b:a:%d" % i, rate, "-metadata:s:a:%d" % i, "title=" + title]
    seg_fmt = "matroska" if enc.startswith("av1") or "av1" in enc else "mpegts"
    ext = "mkv" if seg_fmt == "matroska" else "ts"
    argv += ["-f", "segment", "-segment_time", str(SEGMENT_SECONDS), "-segment_format", seg_fmt,
             "-segment_list", os.path.join(ring, "list.csv"), "-segment_list_type", "csv",
             "-reset_timestamps", "0", os.path.join(ring, "seg%08d." + ext)]
    return argv


def describe(s, env=None, display=None, size=None, ring="RING", resolve=True):
    """The plan as JSON-able data (`--plan`): nothing is started."""
    env = os.environ if env is None else env
    display = display or env.get("DISPLAY", "")
    size = size or (screen_size(display, env) if display else None)
    enc, used, note = choose_encoder(s["codec"], env)
    tl = tracks(s, env, resolve=resolve)
    from . import gsr
    exe = gsr.binary(env)
    from . import gpuinfo
    card = gpuinfo.summary(env)
    use_gsr = s.get("backend") != "ffmpeg" and bool(exe) and (s.get("backend") == "gsr" or gsr_ok(env))
    eff_secs, was_capped, cap_bytes = capped_replay_seconds(s, env)
    eff_bytes = int(bytes_per_second(s) * (eff_secs + SEGMENT_SECONDS))
    out = {"backend": "gsr" if use_gsr else "ffmpeg", "gsr": exe,
           "source": "focused window" if use_gsr else "whole screen",
           "display": display, "screen": list(size) if size else None, "fps": int(s["fps"]),
           "size": list(out_size(size, s["resolution"])) if size else None,
           "encoder": enc, "codec": used, "encoder_note": note, "bitrate_mbit": s["bitrate_now"], "quality": s["quality"],
           "tracks": [{k: t[k] for k in ("name", "title", "channels", "source")} for t in tl],
           "ring_seconds": eff_secs, "ring_requested_seconds": s["replay_seconds"],
           "ring_bytes_estimate": eff_bytes, "ring_ram_cap_bytes": cap_bytes,
           "ring_capped": was_capped, "argv": None,
           "gpu": {"vendor": card["capture_vendor"] if use_gsr else vendor_of(card),
                   "encoding": ("gpu-screen-recorder on " + card["capture_vendor"]) if use_gsr else
                   ("Intel QSV" if enc.endswith("_qsv") else {"nvenc": "NVENC", "vaapi": "VAAPI"}.get(card["encode"], "processor"))
                   if enc and not enc.startswith("lib")
                   else "processor",
                   "render_node": card["render_node"], "cards": card["cards"]}}
    if use_gsr and size:
        out["argv"] = gsr.argv(s, size, "<clips>/.nfua-overlay-incoming/replay", "<clips>/.nfua-overlay-incoming/recording",
                               [x for x in ((s["desktop_source"] or "default_output") if s["desktop_audio"] else None,
                                            gsr.MIC_NODE if s["mic"] else None) if x], exe, eff_secs,
                               vendor=card["capture_vendor"])
        out["command"] = " ".join(shlex.quote(a) for a in out["argv"])
        return out
    if size and enc:
        fifos = [os.path.join(ring, t["name"] + ".pcm") for t in tl]
        area = game_area(display, env) if display else None
        if area:
            out.update(source="the game's monitor", monitor=list(area), size=list(out_size(area[2:], s["resolution"])))
        out["argv"] = build(s, display, size, ring, enc, fifos, tl, env, area=area)
        out["command"] = " ".join(shlex.quote(a) for a in out["argv"])
        out["readers"] = {t["name"]: t["reader"] for t in tl}
    return out


def vendor_of(card):
    """The vendor of the card ffmpeg encodes on ('none' = the processor)."""
    for c in card["cards"]:
        if c["card"] == (card.get("encode_card") or ""):
            return c["vendor"]
    return "nvidia" if card["encode"] == "nvenc" else "none"


def gsr_ok(env=None):
    """gpu-screen-recorder has a card to work on (Automatic picks it only then)."""
    from . import gpuinfo
    return gpuinfo.capture_vendor(env) != "none"


def monitors(display, env=None):
    """[(x, y, w, h)] of the X screen's monitors (RandR, `xrandr --listactivemonitors`, read only);
    `$NFUA_OVERLAY_MONITORS` ("WxH+X+Y,WxH+X+Y") stands in for tests."""
    env = os.environ if env is None else env
    text = env.get("NFUA_OVERLAY_MONITORS")
    if text is None:
        e = dict(env, DISPLAY=display)
        try:
            r = subprocess.run(["xrandr", "--listactivemonitors"], capture_output=True, text=True, timeout=5, env=e)
            text = r.stdout if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            text = ""
    out = []
    for m in re.finditer(r"(\d+)(?:/\d+)?x(\d+)(?:/\d+)?\+(\d+)\+(\d+)", text):
        w, h, x, y = (int(v) for v in m.groups())
        out.append((x, y, w, h))
    return out


def window_rect(display, wid, env=None):
    """(x, y, w, h) of a window on the root (xwininfo, read only), or None."""
    e = dict(os.environ if env is None else env, DISPLAY=display)
    try:
        r = subprocess.run(["xwininfo", "-id", hex(wid)], capture_output=True, text=True, timeout=5, env=e)
    except (OSError, subprocess.SubprocessError):
        return None
    v = {}
    for key, name in (("x", "Absolute upper-left X"), ("y", "Absolute upper-left Y"), ("w", "Width"), ("h", "Height")):
        m = re.search(r"%s:\s+(-?\d+)" % name, r.stdout)
        if not m:
            return None
        v[key] = int(m.group(1))
    return v["x"], v["y"], v["w"], v["h"]


def pick_monitor(mons, rect):
    """The monitor holding the largest part of `rect`; None with one monitor or no overlap."""
    if len(mons) < 2 or not rect:
        return None
    x, y, w, h = rect

    def overlap(m):
        return max(0, min(x + w, m[0] + m[2]) - max(x, m[0])) * max(0, min(y + h, m[1] + m[3]) - max(y, m[1]))
    best = max(mons, key=overlap)
    return best if overlap(best) > 0 else None


def game_area(display, env=None, wid=None, rect=None):
    """(x, y, w, h) of the monitor the game window in front is on, or None (one monitor, no window:
    the whole screen as before)."""
    mons = monitors(display, env)
    if len(mons) < 2:
        return None
    if rect is None:
        if wid is None:
            from . import games
            wid = games.active_window(display)
        rect = window_rect(display, wid, env) if wid else None
    return pick_monitor(mons, rect)


REPLAY_RAM_SHARE = 0.05


def total_ram_bytes(env=None):
    """Total physical system RAM in bytes (from $NFUA_OVERLAY_RAM_BYTES, /proc/meminfo, or sysconf)."""
    env = os.environ if env is None else env
    over = env.get("NFUA_OVERLAY_RAM_BYTES")
    if over:
        try:
            v = int(over)
            if v > 0:
                return v
        except ValueError:
            pass
    roots = [env.get("NFUA_SYSROOT"), env.get("NFUA_GPU_ROOT"), "/"]
    for root in roots:
        if not root:
            continue
        p = os.path.join(root, "proc", "meminfo")
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        parts = line.split()
                        if len(parts) >= 2:
                            return int(parts[1]) * 1024
        except (OSError, ValueError):
            continue
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError):
        return None


def replay_ram_cap_bytes(env=None, ram_bytes=None):
    """Maximum bytes allowed for the Instant Replay RAM buffer: 5% of total system RAM."""
    total = ram_bytes if ram_bytes is not None else total_ram_bytes(env)
    if not total or total <= 0:
        return None
    return max(1, int(total * REPLAY_RAM_SHARE))


def bytes_per_second(s):
    """Estimated replay stream bytes per second (video + enabled audio tracks)."""
    per_s = s["bitrate_now"] * 1_000_000 / 8
    per_s += (160_000 / 8 if s["desktop_audio"] else 0) + (96_000 / 8 if s["mic"] else 0)
    return per_s


def ring_bytes(s):
    """Bytes the replay ring holds at its full length (video + sound)."""
    return int(bytes_per_second(s) * (s["replay_seconds"] + SEGMENT_SECONDS))


def capped_replay_seconds(s, env=None, ram_bytes=None):
    """(effective_seconds, was_capped, cap_bytes): clamp Instant Replay length so the buffer
    stays within 5% of total system RAM."""
    req = int(s["replay_seconds"])
    cap = replay_ram_cap_bytes(env, ram_bytes=ram_bytes)
    per_s = bytes_per_second(s)
    if cap is None or per_s <= 0:
        return req, False, cap
    max_secs = max(SEGMENT_SECONDS, int(cap // per_s) - SEGMENT_SECONDS)
    if req <= max_secs:
        return req, False, cap
    return max_secs, True, cap
