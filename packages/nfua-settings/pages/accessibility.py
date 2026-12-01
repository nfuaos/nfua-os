"""Accessibility hub + Voice & Dictation settings (M-107)."""
from model import Page, header, link, note, toggle, value
from pages.common import Hook, app_link, hook_installed, not_installed_card, on_path
import store

VOICE_HOOK = Hook(on_path("nfua-voice"), where="settings", eq=True, prefix="voice.",
                  live="nfua-voice picks it up at the next command")
DICTATE_HOOK = Hook(on_path("nfua-dictate"), where="settings", eq=True, prefix="dictate.",
                    live="nfua-dictate picks it up at the next dictation")

MODELS = [("large-v3-turbo", "Large v3 Turbo"), ("large-v3", "Large v3"), ("medium", "Medium"),
          ("small", "Small"), ("base", "Base")]
DEVICES = [("auto", "Automatic (GPU when ready)"), ("cuda", "GPU (CUDA)"), ("cpu", "CPU only")]
LANGS = [("layout", "Follow keyboard layout"), ("auto", "Auto-detect"), ("en", "English"), ("uk", "Ukrainian")]


def vision_page():
    return [
        header("Display & Visual Clarity"),
        link("Scale of text, apps, and display", lambda: ("page", "display"), key="a11y.display",
             desc="Adjust UI scaling (100%–300%) and resolution.", keywords="scale dpi zoom display magnifier"),
        link("Fonts & text smoothing", lambda: ("page", "fonts"), key="a11y.fonts",
             desc="Hard crisp pixels vs anti-aliasing and role fonts.", keywords="fonts text size crisp contrast"),
        link("Colours & theme mode", lambda: ("page", "colours"), key="a11y.colours",
             desc="Dark/Light mode and high-contrast shell accents.", keywords="colours dark light contrast theme"),
        link("Visual effects & transparency", lambda: ("page", "visual-effects"), key="a11y.vfx",
             desc="Disable transparency and desktop effects.", keywords="visual effects transparency compositor"),
        header("Mouse pointer"),
        link("Mouse pointer & cursor scheme", lambda: ("page", "mouse"), key="a11y.mouse",
             keywords="mouse cursor pointer size scheme"),
    ]


def voice_page():
    out = [header("Voice commands (Menu / Super+C)", "Speak shell commands locally using Whisper.")]
    if hook_installed(VOICE_HOOK):
        out += [
            VOICE_HOOK.choice("Voice command model", MODELS, "model", keywords="voice model whisper"),
            VOICE_HOOK.choice("Execution device", DEVICES, "device", keywords="voice gpu cuda cpu"),
            VOICE_HOOK.choice("Command language", LANGS, "language", keywords="voice language"),
            VOICE_HOOK.number("Unload model after idle", (-1, 3600, 10), "idle_s", suffix="s",
                              desc="0 = unload immediately, -1 = keep loaded.", keywords="voice idle unload"),
            app_link("Open Voice Command settings", "nfua-voice", title="Voice Commands", key="a11y.voice.open",
                     keywords="voice commands open configure"),
        ]
    else:
        out.append(not_installed_card("Voice Commands", "nfua-voice", select="voice",
                                      desc="Say what to open or do locally using Whisper.",
                                      key="a11y.voice.not_installed"))

    out.append(header("Dictation (Scroll Lock)", "Speak text directly into any focused window."))
    if hook_installed(DICTATE_HOOK):
        out += [
            DICTATE_HOOK.choice("Dictation model", MODELS, "model", keywords="dictation dictate model whisper"),
            DICTATE_HOOK.choice("Dictation device", DEVICES, "device", keywords="dictation gpu cuda cpu"),
            DICTATE_HOOK.choice("Dictation language", LANGS, "language", keywords="dictation language"),
            DICTATE_HOOK.toggle("Show live preview pill while dictating", "live_text",
                                keywords="dictation live preview pill"),
            DICTATE_HOOK.number("Unload dictation model after idle", (0, 3600, 30), "idle_s", suffix="s",
                                keywords="dictation idle unload"),
            app_link("Open Dictation settings", "nfua-dictate", title="Dictation", key="a11y.dictate.open",
                     keywords="dictation open configure scroll lock"),
        ]
    else:
        out.append(not_installed_card("Dictation", "nfua-dictate",
                                      desc="Speak text directly into any focused window with Scroll Lock.",
                                      key="a11y.dictate.not_installed"))
    return out


def keyboard_a11y_page():
    def xf_bool(prop):
        return lambda: store.xfconf_get("accessibility", prop, "false") == "true"

    def xf_set(prop):
        def s(v):
            r = store.run_split(["xfconf-query", "-c", "accessibility", "-p", prop, "-n", "-t", "bool",
                                 "-s", "true" if v else "false"])
            if r[0] != 0:
                from model import SetError
                raise SetError((r[2] or r[1]).strip() or "xfconf-query failed")
        return s

    return [
        header("Keyboard accessibility"),
        toggle("Sticky Keys (press modifier keys one at a time)", xf_bool("/StickyKeys"), xf_set("/StickyKeys"),
               key="a11y.sticky", stored="xfconf channel accessibility → /StickyKeys", reload="at once",
               keywords="sticky keys modifier shift ctrl alt"),
        toggle("Slow Keys", xf_bool("/SlowKeys"), xf_set("/SlowKeys"),
               key="a11y.slow", stored="xfconf channel accessibility → /SlowKeys", reload="at once",
               keywords="slow keys delay"),
        toggle("Bounce Keys", xf_bool("/BounceKeys"), xf_set("/BounceKeys"),
               key="a11y.bounce", stored="xfconf channel accessibility → /BounceKeys", reload="at once",
               keywords="bounce keys repeat"),
        toggle("Mouse Keys (move pointer with keypad)", xf_bool("/MouseKeys"), xf_set("/MouseKeys"),
               key="a11y.mousekeys", stored="xfconf channel accessibility → /MouseKeys", reload="at once",
               keywords="mouse keys numpad"),
        header("Related tools"),
        app_link("Open Xfce Accessibility settings", "xfce4-accessibility-settings", title="Accessibility",
                 key="a11y.xfce", keywords="accessibility keyboard mouse"),
        link("Typing & keyboard layout", lambda: ("page", "typing"), key="a11y.typing", keywords="typing keyboard"),
        link("Keyboard shortcuts", lambda: ("page", "keyboard-shortcuts"), key="a11y.shortcuts",
             keywords="shortcuts hotkeys"),
    ]


PAGES_ACCESSIBILITY = [
    Page("a11y-vision", "Vision & Display", 0xE7B3, vision_page,
         "vision display scale contrast fonts mouse pointer visual effects",
         aliases=("easeofaccess-display", "easeofaccess-cursorandpointer")),
    Page("a11y-voice", "Voice & Dictation", 0xE720, voice_page,
         "voice dictation speech whisper scroll lock menu microphone",
         aliases=("voice", "dictation", "speech", "easeofaccess-speechrecognition")),
    Page("a11y-keyboard", "Keyboard & Mouse", 0xE765, keyboard_a11y_page,
         "sticky keys slow keys bounce keys mouse keys keyboard accessibility",
         aliases=("easeofaccess-keyboard",)),
]
