#!/usr/bin/env python3
"""The package stage of the NFUA window frames (package nfua-theme, contract K1 of NFUA OS M3).

    python3 install.py --system --destdir DIR

stages under DIR (nothing else is written: no home folder, no build/ in this folder):
  /usr/share/themes/NFUA/xfwm4/            the 200 % theme
  /usr/share/themes/NFUA-<percent>/xfwm4/  every other display scale make_theme.py draws (100 .. 300 in
                                           steps of 25), so the sign-in scale step finds its exact theme
  /usr/lib/nfua/nfua-frames/               the frames tool (make_theme.py + install.sh): per-user looks
                                           (`nfua-frames --set ...`) are rebuilt into the user's own
                                           ~/.local/share/themes, which xfwm4 reads before /usr/share/themes
  /usr/bin/nfua-frames                     its command (Settings > Personalisation calls it)
Every theme is drawn with the default look (a user's own settings file is never read here). The stock
xfwm4 draws them (plan decision Q8): the patched window manager of xfwm4-patch/ is not part of it.

The user install of this computer is install.sh (unchanged): build every scale of the setting "scales",
copy to ~/.local/share/themes, select / reload the theme. The Unlicense: see LICENSE.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
APP = "nfua-frames"                   # the code folder and the command; the package is nfua-theme
THEMES = "/usr/share/themes"
SCALES = tuple(range(100, 301, 25))   # every scale make_theme.py --scale accepts
TOOL = ("make_theme.py", "install.sh")
USAGE = ("usage: install.py --system --destdir DIR   (the package stage; the user install is install.sh: "
         "install.sh | install.sh --copy | install.sh --undo)")


def _library():
    """The development library ($NFUA_COMMON, else the apps folder's nfua-common) when it is there; None =
    the installed one on the normal path (the image build: /usr/lib/python3/dist-packages/nfua_common)."""
    for d in (os.environ.get("NFUA_COMMON") or "", os.path.join(os.path.dirname(HERE), "nfua-common")):
        if d and os.path.isfile(os.path.join(d, "nfua_common", "__init__.py")):
            return d
    return None


def theme_name(p):
    return "NFUA" if p == 200 else "NFUA-%d" % p


def system(st):
    for n in TOOL:
        st.file("%s/%s" % (st.app_dir(), n), os.path.join(HERE, n), 0o755)
    st.launcher(APP, script="make_theme.py")
    # the default look only: a settings file that does not exist (never the builder's or a user's)
    none = os.path.join(st.scratch("settings"), "none.json")
    count = 0
    for p in SCALES:
        out = os.path.join(st.scratch("themes"), theme_name(p), "xfwm4")
        st.build([sys.executable, os.path.join(HERE, "make_theme.py"), "--scale", str(p), out],
                 env={"NFUA_FRAMES_SETTINGS": none})
        names = sorted(os.listdir(out))
        if "themerc" not in names:
            raise SystemExit("install.py --system: make_theme.py --scale %d made no themerc" % p)
        for n in names:
            st.file("%s/%s/xfwm4/%s" % (THEMES, theme_name(p), n), os.path.join(out, n), 0o644)
            count += 1
    print("staged %d theme files (%s) and the frames tool under %s" % (
        count, ", ".join(theme_name(p) for p in SCALES), st.destdir))
    return 0


def main(argv):
    if "--system" not in argv:
        print(USAGE, file=sys.stderr)
        return 2
    lib = _library()
    if lib and lib not in sys.path:
        sys.path.insert(0, lib)
    from nfua_common import installer

    def user(*_a):
        print(USAGE, file=sys.stderr)
        return 2
    return installer.main_flags(argv, user, user, system=system, app=APP)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
