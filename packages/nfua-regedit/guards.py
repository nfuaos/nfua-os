"""Guarded keys: settings the shell keeps on purpose or that another tool owns.

Every rule matches the store's own name of a value (`xfconf:<channel>/<property path>`,
`dconf:<path>`, `apps:<App name>/<option>`) with shell-style wildcards. Levels (the user's
"full control with warnings" rule, notes/full-control-rule.md, 2026-11-16: no hard locks):

    critical  red warning with the reason and the right tool, the key offered for Export first,
              and a typed confirmation (the value's or key's name)
    danger    red warning with the reason, Export first offered, Yes / No (No is the default)
    warn      "Are you sure?" with the reason; No is the default

The most severe matching rule decides; for deleting or renaming a key, the most severe rule
anywhere in its subtree. REFUSE is kept as a level for a value that would instantly break the
running session, but no rule uses it today. The list is printed by `nfua-regedit --guards`."""

from fnmatch import fnmatchcase

REFUSE, CRITICAL, DANGER, WARN = "refuse", "critical", "danger", "warn"
RED = (CRITICAL, DANGER)                      # the red warning
RANK = {REFUSE: 4, CRITICAL: 3, DANGER: 2, WARN: 1}


def is_red(rule):
    return rule is not None and rule.level in RED


def worst(rules):
    """The most severe of the rules (None ignored), the first one among equals."""
    best = None
    for r in rules:
        if r is not None and (best is None or RANK[r.level] > RANK[best.level]):
            best = r
    return best


class Rule:
    __slots__ = ("pattern", "level", "reason", "tool")

    def __init__(self, pattern, level, reason, tool=""):
        self.pattern, self.level, self.reason, self.tool = pattern, level, reason, tool

    def text(self):
        t = self.reason
        if self.tool:
            t += "\n\nUse instead: " + self.tool
        return t

    def __repr__(self):
        return "Rule(%s %s)" % (self.level, self.pattern)


RULES = [
    # ---- red: kept by the shell on purpose, or owned by a tool that keeps it consistent (critical = typed)
    Rule("xfconf:xfwm4/general/use_compositing", CRITICAL,
         "The window manager's compositor is off by default in this shell: turned on here it starts at "
         "once and at every log-in (frame pacing and input lag in games and video players change).",
         "Settings > System > Display (the compositor switch)."),
    Rule("xfconf:xfwm4/general/vblank_mode", DANGER,
         "The compositor's vsync method belongs to the compositor, which is off by default.",
         "Settings > System > Display (the compositor switch)."),
    Rule("xfconf:displays/*", CRITICAL,
         "Monitor modes, refresh rates and placement: the settings daemon applies a changed profile "
         "at once, and a mode the screen cannot show leaves it black.",
         "Settings > System > Display (nfua-settings display), which keeps the old mode if you do not confirm."),
    Rule("xfconf:xsettings/Gdk/WindowScalingFactor", CRITICAL,
         "The screen scale is set in more than one place that must agree (this key and the Qt scale of "
         "the session); the shell's apps and the window frames are drawn for it.",
         "Settings > System > Display (scale is shown there; a scaling page is planned)."),
    Rule("xfconf:xsettings/Xft/DPI", CRITICAL,
         "The font DPI belongs to the screen scale: changing it alone makes GTK text a "
         "different size from everything else.",
         "Settings > System > Display."),
    Rule("xfconf:xfce4-session/sessions/Failsafe*", CRITICAL,
         "The session's failsafe list starts the window manager and the settings daemon at every log-in "
         "(the saved session is off): a wrong entry here means no window frames or no settings "
         "daemon after the next log-in.",
         "Startup apps (nfua-startup) for programs started at log-in."),
    Rule("xfconf:xfce4-power-manager/xfce4-power-manager/power-button-action", DANGER,
         "What xfce4-power-manager does with the power button (3 = ask). Power Options (nfua-power) "
         "handles the button now; if xfce4-power-manager takes over again (nfua-power's undo), a "
         "wrong value here powers the computer off at a touch.",
         "Power Options (nfua-power)."),
    Rule("xfconf:xfce4-power-manager/xfce4-power-manager/dpms-*", DANGER,
         "Sleep and screen blanking belong to Power Options.",
         "Power Options (nfua-power)."),
    Rule("xfconf:xfce4-power-manager/xfce4-power-manager/blank-*", DANGER,
         "Screen blanking belongs to Power Options.", "Power Options (nfua-power)."),
    Rule("xfconf:xfce4-power-manager/xfce4-power-manager/presentation-mode", DANGER,
         "Presentation mode keeps the screen from blanking.",
         "Power Options (nfua-power)."),
    Rule("xfconf:xfce4-power-manager/xfce4-power-manager/inactivity-*", DANGER,
         "Sleep after inactivity belongs to Power Options.", "Power Options (nfua-power)."),
    Rule("xfconf:keyboard-layout/Default/XkbOptions/*", DANGER,
         "The XKB options decide how the keyboard layout is switched and what extra keys do; an XKB "
         "group option (grp:ctrl_shift_toggle) breaks Ctrl+Shift shortcuts.",
         "Settings > Time & Language > Keyboard."),
    Rule("dconf:org/gnome/desktop/interface/scaling-factor", CRITICAL,
         "GTK 4 / libadwaita apps take the screen scale from here; it must agree with xsettings.",
         "Settings > System > Display."),
    Rule("dconf:org/gnome/desktop/interface/text-scaling-factor", CRITICAL,
         "Text scale of GTK 4 apps, part of the screen scale.", "Settings > System > Display."),

    # ---- warned (yellow): another tool keeps a record or owns the value
    Rule("xfconf:xfce4-keyboard-shortcuts/*", DANGER,
         "Keyboard shortcuts are kept by the shell's keyboard shortcut tool (nfua-keybinder), which "
         "writes this channel; a change made only here can be lost or undone when it writes it again "
         "(and some keys, like <Super>Tab, are left out on purpose).",
         "Settings > Keyboard shortcuts (nfua-keybinder)."),
    Rule("xfconf:xfce4-session/*", WARN,
         "Session settings decide what starts and how log-out works.",
         "Startup apps (nfua-startup) for login items."),
    Rule("xfconf:xfce4-power-manager/*", WARN,
         "Power Options (nfua-power) replaced xfce4-power-manager; these keys take effect again only if "
         "that is undone.", "Power Options (nfua-power)."),
    Rule("xfconf:xfce4-screensaver/*", WARN,
         "The lock screen (nfua-lockscreen) replaced the screen saver; these keys take "
         "effect again only if that is undone.", "the lock screen's install.py (nfua-lockscreen)."),
    Rule("xfconf:xfwm4/general/theme", WARN,
         "The window frames are the shell's own theme (nfua-frames).",
         "Settings > Personalization > Window frames (nfua-frames)."),
    Rule("xfconf:xfwm4/general/wrap_windows", WARN,
         "Must stay false: with it on, xfwm4's own move-snapping (halves, quarters) never runs.",
         "Settings > System > Multitasking."),
    Rule("xfconf:xfwm4/general/tile_on_move", WARN,
         "xfwm4's move-snapping, part of the shell's snapping with edge-grab.", "Settings > System > Multitasking."),
    Rule("xfconf:xfwm4/general/sync_to_vblank", WARN,
         "Compositor setting; the compositor is off by default.", "Settings > System > Display (the compositor switch)."),
    Rule("xfconf:xfwm4/general/unredirect_overlays", WARN,
         "Compositor setting; the compositor is off by default.", "Settings > System > Display (the compositor switch)."),
    Rule("xfconf:xsettings/Xft/*", WARN,
         "Font smoothing: the shell-wide switch keeps fontconfig, X resources and xsettings in step.",
         "nfua-fonts --smoothing on|off (Settings > Fonts)."),
    Rule("xfconf:xsettings/Net/ThemeName", WARN, "The GTK theme of the shell's look.",
         "Settings > Personalization."),
    Rule("xfconf:xsettings/Net/IconThemeName", WARN, "The icon theme of the shell's look.",
         "Settings > Personalization."),
    Rule("xfconf:xsettings/Gtk/FontName", WARN, "The UI font is chosen by the shell's font roles.", "Settings > Fonts."),
    Rule("xfconf:keyboard-layout/*", WARN,
         "The keyboard layouts and how they are switched.",
         "Settings > Time & Language > Keyboard."),
    Rule("xfconf:pointers/*", WARN,
         "Mouse speed and acceleration of each pointer device.",
         "Settings > Devices > Mouse."),
    Rule("xfconf:xfce4-desktop/*", WARN,
         "The shell's desktop (nfua-desktop) replaces xfdesktop; these keys are xfdesktop's, "
         "kept as its fallback.", "Settings > Personalization (desktop)."),
    Rule("xfconf:xfce4-panel/*", WARN,
         "The shell's taskbar replaces xfce4-panel; these keys are the panel's fallback.",
         "Settings > Personalization > Taskbar."),
    Rule("dconf:org/gnome/desktop/interface/font-name", WARN, "The UI font is chosen by the shell's font roles.",
         "Settings > Fonts."),
    Rule("dconf:org/gnome/desktop/interface/*-font-name", WARN, "The UI fonts are chosen on purpose.",
         "Settings > Fonts."),
]


def rule_for(canonical):
    """The most severe rule that matches one value, or None."""
    return worst(r for r in RULES if fnmatchcase(canonical, r.pattern))


def rule_for_key(canonical_key, value_names=()):
    """The rule for changing a whole key: the most severe rule matching the key itself, anything
    below it (pattern starts inside the key) or one of its values."""
    prefix = canonical_key.rstrip("/") + "/"
    return worst(r for r in RULES
                 if fnmatchcase(canonical_key, r.pattern) or fnmatchcase(prefix, r.pattern)
                 or r.pattern.startswith(prefix) or any(fnmatchcase(v, r.pattern) for v in value_names))


def table():
    """Lines of the guard list (for --guards and the README)."""
    return ["%-8s %s\n         %s%s" % (r.level, r.pattern, r.reason, ("\n         -> " + r.tool) if r.tool else "")
            for r in RULES]
