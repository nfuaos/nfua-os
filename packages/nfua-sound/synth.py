# SPDX-License-Identifier: CC0-1.0
"""Pure-Python synthesized original system sound generator (wave + math + struct, zero third-party audio).

Provenance & License: original NFUA OS synthesized audio generated purely mathematically by
`synth.py` (2026 NFUA OS). Both `synth.py` and the generated 16-bit PCM mono WAV chimes under
`data/sounds/nfua-default/` are dedicated to the public domain under CC0 1.0 Universal
(<https://creativecommons.org/publicdomain/zero/1.0/legalcode>).
"""
import math
import os
import struct
import wave

RATE = 44100


def _envelope(i, n, attack_s=0.008, decay=6.5):
    t = i / float(RATE)
    a = min(1.0, t / max(1e-4, attack_s))
    # smooth fade-out at the tail to avoid any click
    tail = min(1.0, (n - 1 - i) / max(1.0, 0.012 * RATE))
    return a * tail * math.exp(-decay * (t / max(1e-4, n / float(RATE))))


def _tone(notes, dur_s, amp=0.26, decay=5.5, harmonic=0.18):
    """Render a sequence of (start_s, freq_hz, note_dur_s, note_amp) soft harmonic chimes."""
    n = int(round(dur_s * RATE))
    buf = [0.0] * n
    for start_s, freq, ndur, namp in notes:
        i0 = int(round(start_s * RATE))
        nn = int(round(ndur * RATE))
        for k in range(nn):
            idx = i0 + k
            if idx >= n:
                break
            t = k / float(RATE)
            env = _envelope(k, nn, decay=decay)
            s = math.sin(2.0 * math.pi * freq * t)
            if harmonic:
                s += harmonic * math.sin(2.0 * math.pi * (freq * 2.0) * t) * math.exp(-3.0 * t / max(0.05, ndur))
            buf[idx] += namp * amp * env * s
    peak = max((abs(v) for v in buf), default=1.0)
    if peak > 0.85:
        scale = 0.85 / peak
        buf = [v * scale for v in buf]
    return buf


def _write_wav(path, samples):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pcm = struct.pack("<%dh" % len(samples), *(max(-32767, min(32767, int(round(v * 32767)))) for v in samples))
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(pcm)


def _events():
    """Return {event_id: sample_list} for every core NFUA Default desktop event."""
    return {
        # Notification: soft warm rising fifth (E5 -> B5)
        "message": _tone([(0.0, 659.25, 0.14, 0.85), (0.075, 987.77, 0.22, 1.0)], 0.30, amp=0.25, decay=5.2),
        # New Text Message Notification: light crystal double ping (G5 -> D6)
        "message-new-instant": _tone([(0.0, 783.99, 0.11, 0.8), (0.065, 1174.66, 0.18, 1.0)], 0.25, amp=0.22, decay=5.8),
        # Error: muted low minor third (C4 -> Eb4 -> low C4 gentle pulse)
        "dialog-error": _tone([(0.0, 329.63, 0.13, 0.9), (0.095, 246.94, 0.24, 1.0)], 0.34, amp=0.26, decay=4.8, harmonic=0.12),
        # Dialog warning: gentle two-tone chime (F4 -> C5)
        "dialog-warning": _tone([(0.0, 349.23, 0.12, 0.85), (0.08, 523.25, 0.20, 1.0)], 0.28, amp=0.25, decay=5.0),
        # Dialog info: single soft bell (G5)
        "dialog-information": _tone([(0.0, 783.99, 0.22, 1.0)], 0.22, amp=0.23, decay=5.5),
        # Device Connect: clean rising two-note chime (C5 -> G5)
        "device-added": _tone([(0.0, 523.25, 0.11, 0.85), (0.065, 783.99, 0.18, 1.0)], 0.25, amp=0.24, decay=5.4),
        # Device Disconnect: clean falling two-note chime (G5 -> C5)
        "device-removed": _tone([(0.0, 783.99, 0.11, 0.9), (0.065, 523.25, 0.18, 0.95)], 0.25, amp=0.24, decay=5.4),
        # Empty Trash: soft descending triad (A5 -> E5 -> C5)
        "trash-empty": _tone([(0.0, 880.0, 0.10, 0.75), (0.055, 659.25, 0.11, 0.85), (0.115, 523.25, 0.18, 1.0)],
                             0.30, amp=0.22, decay=5.6),
        # Default Beep: subtle short marimba ping (A4)
        "bell": _tone([(0.0, 440.0, 0.16, 1.0)], 0.16, amp=0.22, decay=6.0),
        # Complete: pleasant rising triad (C5 -> E5 -> G5)
        "complete": _tone([(0.0, 523.25, 0.11, 0.75), (0.06, 659.25, 0.12, 0.85), (0.12, 783.99, 0.22, 1.0)],
                          0.34, amp=0.24, decay=5.0),
        # Window Attention: gentle double tap (D5)
        "window-attention": _tone([(0.0, 587.33, 0.09, 0.85), (0.095, 587.33, 0.13, 0.95)], 0.23, amp=0.22, decay=5.8),
        # Power Plugged In: warm ascending interval (D5 -> A5)
        "power-plug": _tone([(0.0, 587.33, 0.10, 0.85), (0.065, 880.0, 0.17, 1.0)], 0.24, amp=0.22, decay=5.4),
        # Power Unplugged: warm descending interval (A5 -> D5)
        "power-unplug": _tone([(0.0, 880.0, 0.10, 0.85), (0.065, 587.33, 0.17, 0.95)], 0.24, amp=0.22, decay=5.4),
        # Volume Change: ultra-subtle short soft pop
        "audio-volume-change": _tone([(0.0, 320.0, 0.05, 1.0)], 0.05, amp=0.16, decay=7.5, harmonic=0.05),
        # Screen Capture: crisp soft shutter chime
        "screen-capture": _tone([(0.0, 1046.50, 0.045, 0.8), (0.035, 1318.51, 0.075, 0.9)], 0.11, amp=0.20, decay=7.0),
        # Sign In: warm ascending chord bloom
        "service-login": _tone([(0.0, 523.25, 0.20, 0.65), (0.07, 659.25, 0.22, 0.75),
                                (0.14, 783.99, 0.24, 0.85), (0.21, 987.77, 0.28, 1.0)], 0.49, amp=0.23, decay=4.2),
        # Sign Out: warm descending chord
        "service-logout": _tone([(0.0, 783.99, 0.16, 0.8), (0.08, 659.25, 0.18, 0.85),
                                 (0.16, 523.25, 0.24, 1.0)], 0.40, amp=0.23, decay=4.5),
        # Test Signal: clean reference chime
        "audio-test-signal": _tone([(0.0, 440.0, 0.22, 0.85), (0.18, 659.25, 0.26, 0.95)], 0.44, amp=0.26, decay=4.5),
    }


def generate_theme(theme_dir):
    """Write index.theme and all synthesized stereo/*.wav chimes into THEME_DIR."""
    stereo = os.path.join(theme_dir, "stereo")
    os.makedirs(stereo, exist_ok=True)
    index_path = os.path.join(theme_dir, "index.theme")
    with open(index_path, "w", encoding="utf-8") as f:
        f.write("[Sound Theme]\nName=NFUA Default\nDirectories=stereo\n\n[stereo]\nOutputProfile=stereo\n")
    written = []
    for ev, samples in sorted(_events().items()):
        p = os.path.join(stereo, ev + ".wav")
        _write_wav(p, samples)
        written.append(p)
    return written


if __name__ == "__main__":
    here = os.path.dirname(os.path.realpath(__file__))
    out = os.path.join(here, "data", "sounds", "nfua-default")
    files = generate_theme(out)
    print(f"Generated {len(files)} WAV files in {out}")
