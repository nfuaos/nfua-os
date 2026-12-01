#!/usr/bin/env python3
"""The "Notification Area Icons" window for the taskbar's tray.

    run.py              open "Select which icons appear on the taskbar"
    run.py --status     print the tray layout as text
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def status():
    import traycore
    st = traycore.tray_state()
    if not st:
        print("no system tray found (neither nfua-taskbar nor xfce4-panel answers)")
        return 1
    try:                                   # the look of the window: the shell-wide dark / light mode
        traycore.lib()
        from nfua_common import theme
        f = theme.status_fields("shell", has_light=True)
        print("look     : %s (key \"%s\" of the shell-wide theme file)" % (f["theme"], f["theme_which"]))
    except Exception as e:  # noqa: BLE001
        print("look     : unknown (%s)" % e)
    print("source:", "nfua-taskbar (live)" if st.get("backend") == "nfua-taskbar" else "xfce4-panel / xfconf (live)")
    print("new icons hidden:", st["hideNew"])
    print("taskbar  :", ", ".join(st["shown"]) or "-")
    print("overflow :", ", ".join(st["hidden"]) or "-")
    print("plugins  :", ", ".join(st["extra"]))
    cfg = traycore.load_config()
    for sid, a in sorted(cfg["apps"].items()):
        where = "taskbar" if sid in st["shown"] else "overflow" if sid in st["hidden"] else "auto"
        print(f"  {sid:32} {where:9} {a.get('title', '')}  [{a.get('desktop') or '-'}]")
    return 0


def main():
    args = sys.argv[1:]
    if "--status" in args:
        return status()
    os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")
    os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
    import app
    return app.main(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
