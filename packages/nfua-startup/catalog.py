"""What NFUA Startup knows about: the shell's own things that start at login.

Paths use {home}, {config} (XDG_CONFIG_HOME) and {projects} (the folder holding the shell apps: the
parent of this app's own folder, or $NFUA_STARTUP_PROJECTS) so the tests can run everything in a fake
home.  The same placeholders work in the texts (desc, warn, warn_on, confirm, off_means).

Only the shell's own items live here.  A user's own login items (their scripts, tunnels, backups, ...)
go in the untracked user catalog ~/.config/nfua/startup/catalog.json: {"items": [ {same keys}, ... ],
"ignored_files": [...]}, merged in after these by load() (README "User catalog").

Kinds:

  xdg          ~/.config/autostart/<file>; off = Hidden=true added to the file (XDG standard)
  xdg-gen      like xdg, but the file may not exist (the project writes it itself);
               off = file moved to the app's stash, on = moved back (or written from `template`)
  kept-off     a user override that keeps a system autostart entry off (Hidden=true, no Exec);
               checked = system entry runs = override moved to the stash
  user-unit    systemd --user unit; off = systemctl --user disable (unit file kept)
  system-unit  system unit; off = disable through systemd's D-Bus interface + polkit (unit file kept)
  dropin       systemd drop-in; off = renamed to <name>.disabled (systemd only reads *.conf)

Extra keys:
  scheduled    (user-unit / system-unit timers) off = `disable --now` of the TIMER only, on =
               `enable --now`; the service it runs is never touched.  Shown under "Scheduled".
  confirm      text for a confirmation box before turning the item off (essential items get one too)
  proof_unit   (oneshot) a user unit that stays active when the item did its job; used for the status
  optional     no row (and no "unknown" entry) while nothing of the item is there: a development PC's own
               entries and the kept-off rows of programs a fresh system does not have
  packaged     keys that replace the item's own where the package ships the switch as an autostart entry
               (M3: the search service's unit has no [Install] there; its nfua-search-service entry is
               the switch): used when $XDG_CONFIG_DIRS/autostart has that entry

Packaged autostart entries (NFUA OS packages, M3): an `xdg` item whose file is not in the user's
autostart folder but in $XDG_CONFIG_DIRS/autostart (the NFUA session's /etc/xdg/xdg-nfua/autostart
first) counts as installed; off writes a copy of that entry with Hidden=true into the user's folder
(the XDG override), on removes the copy again (the package's entry runs as shipped).  A command the
catalog names in ~/.local/bin is looked up as the package's /usr/bin command when it is not there.

Which desktop an autostart entry belongs to comes from its OnlyShowIn / NotShowIn (for kept-off items:
the system entry's); a row for another desktop shows "<desktop> only".
"""

GROUPS = ["Shell & UI", "Tray apps", "Helpers", "System tweaks", "Xfce session", "Scheduled",
          "System items kept off", "Xfce items kept off", "Other"]

ITEMS = [
    # ------------------------------------------------------------------ Shell & UI
    dict(id="startmenu", group="Shell & UI", kind="xdg", file="{config}/autostart/nfua-startmenu.desktop",
         name="Start menu (background)", owner="NFUA OS",
         desc="Keeps the Start menu loaded so the Win key opens it in about 20 ms",
         script="{projects}/nfua-startmenu/nfua-startmenu.py",
         quit=["python3", "{projects}/nfua-startmenu/nfua-startmenu.py", "--quit"],
         off_means="The Win key and the panel button still work: the first press starts the menu "
                   "(cold start, a few hundred ms) and it stays loaded after that."),
    dict(id="explorer", group="Shell & UI", kind="xdg", file="{config}/autostart/nfua-explorer-background.desktop",
         name="File Explorer (fast start)", owner="NFUA OS",
         desc="Keeps Explorer loaded so folders open at once",
         script="{projects}/nfua-explorer/run.py",
         quit=["python3", "{projects}/nfua-explorer/run.py", "--quit"],
         closes_windows=True,
         off_means="Explorer still opens; the first window after login takes longer (cold start). "
                   "Stopping it now closes open Explorer windows."),
    dict(id="photoviewer", group="Shell & UI", kind="xdg", file="{config}/autostart/nfua-photoviewer-background.desktop",
         name="Photo Viewer (background)", owner="NFUA OS",
         desc="Keeps Photo Viewer loaded so pictures open in ~30 ms",
         script="{projects}/nfua-photoviewer/run.py",
         quit=["python3", "{projects}/nfua-photoviewer/run.py", "--quit"],
         closes_windows=True,
         off_means="Pictures still open in Photo Viewer; the first one after login takes ~250 ms longer. "
                   "Stopping it now closes open Photo Viewer windows."),
    dict(id="fmproxy", group="Shell & UI", kind="xdg", file="{config}/autostart/nfua-explorer-fmproxy.desktop",
         name="Explorer as system file manager", owner="NFUA OS",
         desc="Answers the file-manager D-Bus names, so Show in folder, desktop icons and the Recycle Bin "
              "open in Explorer (other jobs go to Thunar)",
         script="{projects}/nfua-explorer/fmproxy.py",
         off_means="Not started at login, but D-Bus still starts it the first time an app asks for a folder "
                   "(its activation files stay). To really give folders back to Thunar/Dolphin, see "
                   "fmproxy's undo in the Explorer notes."),
    dict(id="searchd", group="Shell & UI", kind="user-unit", unit="nfua-search.service",
         # the package (M3): the unit has no [Install] (never on default.target, decision Q3); the NFUA
         # session's autostart entry nfua-search-service.desktop starts it, so that entry is the switch
         packaged=dict(kind="xdg", file="{config}/autostart/nfua-search-service.desktop",
                       script="{projects}/nfua-search/searchd.py", proof_unit="nfua-search.service",
                       stop_units=["nfua-search.service"]),
         name="Search service (searchd + indexer)", owner="NFUA OS",
         desc="Keeps the index of file names and contents up to date and answers every search: the Win+S "
              "flyout, the start menu's search box and Explorer's search bar",
         off_means="No index-backed search: Win+S finds only apps, settings and the web, the start menu's box "
                   "goes back to its own program search and Explorer crawls folders as before. The index "
                   "stays on disk and is caught up when the service is started again."),
    dict(id="searchflyout", group="Shell & UI", kind="xdg", file="{config}/autostart/nfua-search-flyout.desktop",
         name="Search flyout (Win+S, background)", owner="NFUA OS",
         desc="Keeps the search flyout loaded so Win+S opens it at once",
         script="{projects}/nfua-search/run.py", match_args=["--daemon"],
         quit=["python3", "{projects}/nfua-search/run.py", "--quit"],
         off_means="Win+S and the taskbar's search button still work: the first press starts the flyout "
                   "(about half a second) and it stays loaded after that."),
    dict(id="taskmgr", group="Shell & UI", kind="xdg", file="{config}/autostart/nfua-taskmgr.desktop",
         name="Task Manager (background)", owner="NFUA OS",
         desc="Keeps Task Manager loaded (hidden, practically no CPU) so Alt+X / Ctrl+Shift+Esc open it at once "
              "and App history counts from login",
         script="{home}/.local/bin/nfua-taskmgr",
         quit=["{home}/.local/bin/nfua-taskmgr", "--quit"],
         closes_windows=True,
         off_means="Task Manager still opens with Alt+X / Ctrl+Shift+Esc: the first press after login starts it "
                   "(about 70 ms) and it stays loaded after that. App history then counts only from that first "
                   "press. Stopping it now closes an open Task Manager window."),
    dict(id="alttab", group="Shell & UI", kind="xdg", file="{config}/autostart/nfua-alttab.desktop",
         name="Alt+Tab task switcher", owner="NFUA OS",
         desc="The Alt+Tab window switcher (its autostart entry starts it as a user unit)",
         script="{projects}/nfua-alttab/nfua-alttab.py", match_args=["--daemon"],
         quit=["python3", "{projects}/nfua-alttab/nfua-alttab.py", "--quit"],
         off_means="The switcher won't start at login and Alt+Tab does nothing: xfwm4's own Alt+Tab "
                   "binding was removed when it was installed.",
         warn="To get xfwm4's own switcher back run {projects}/nfua-alttab/install.py --undo instead "
              "of only turning this off."),
    # ------------------------------------------------------------------ Tray apps
    dict(id="clipboard", group="Tray apps", kind="xdg", file="{config}/autostart/nfua-clipboard.desktop",
         name="Clipboard History (Win+V)", owner="NFUA OS",
         desc="Win+V / Insert clipboard flyout and history",
         script="{projects}/nfua-clipboard/run.py",
         quit=["python3", "{projects}/nfua-clipboard/run.py", "--quit"],
         off_means="The daemon stops and won't start at login. Xfce's own Clipman stays off. "
                        "Insert and Super+V stay bound in Xfce's keyboard shortcuts "
                        "(xfce-move/bin/apply-hotkeys.sh), so pressing one starts the daemon again."),
    dict(id="actioncenter", group="Tray apps", kind="xdg", file="{config}/autostart/nfua-actioncenter.desktop",
         name="Action Center", owner="NFUA OS",
         desc="Notification history and the Meta+A panel",
         script="{projects}/nfua-actioncenter/run.py",
         quit=["python3", "{projects}/nfua-actioncenter/run.py", "--quit"],
         off_means="The Action Center is the notification server: with its autostart off, D-Bus "
                        "still starts it on the first notification (that one shows a moment later), so "
                        "notifications keep working. Stopping it now only lasts until the next notification.",
         warn="To really stop it, turn the Xfce notification daemon (Xfce items kept off) back on "
                   "and remove ~/.local/share/dbus-1/services/org.freedesktop.Notifications.service; otherwise "
                   "D-Bus keeps starting the Action Center for notifications."),
    dict(id="eventwatcher", group="Tray apps", kind="xdg", file="{config}/autostart/nfua-eventviewer-watcher.desktop",
         name="Event Viewer tray watcher", owner="NFUA OS",
         desc="Tray badge and notifications for new Critical/Error events",
         script="{projects}/nfua-eventviewer/watcher.py",
         quit=["python3", "{projects}/nfua-eventviewer/watcher.py", "--quit"],
         off_means="No tray badge and no Critical-event notifications; the Event Viewer itself still works."),
    # ------------------------------------------------------------------ Helpers
    dict(id="snipdaemon", group="Helpers", kind="xdg", file="{config}/autostart/snip-daemon.desktop",
         name="Screenshot tool (Print, Win+Shift+S)", owner="NFUA OS",
         desc="Keeps the screenshot tool loaded so Print shows the overlay in ~17 ms (the autostart's "
              "`snip --start-daemon` runs `snip --daemon` as the user unit nfua-snip)",
         script="{home}/.local/bin/snip", match_args=["--daemon"],
         stop_units=["nfua-snip.service", "snip-daemon.service"],   # fixed unit name (2026-11-20) + the old one
         off_means="Print still works without it (one-shot mode), just slower (~250 ms before the overlay), "
                   "and a drag started right away can miss. Snip starts its resident copy again 4 s after "
                   "the first Print, so this only decides whether it is loaded at login."),
    dict(id="snipwatch", group="Helpers", kind="xdg", file="{config}/autostart/snip-print-watch.desktop",
         name="Snip Print watcher", owner="NFUA OS",
         desc="Makes Print work while an app holds the keyboard (menus, games, VMs)",
         off_means="Print still works through Xfce's shortcut, but not while a menu, game or VM holds the keyboard."),
    # ------------------------------------------------------------------ System tweaks
    dict(id="nfua-scroll", group="Helpers", kind="xdg", file="{config}/autostart/nfua-scroll.desktop",
         name="Mouse wheel speed", owner="NFUA OS", optional=True,
         desc="Sets the wheel's lines per notch per application; the patched X input driver does the scaling",
         match=["nfua-scroll-watch"],    # cmdline basename (comm is cut to 15 characters); the old name is found too
         off_means="The wheel scrolls 1 step per notch everywhere (plain wheel). Nothing else is affected."),
    dict(id="nfua-osd", group="Helpers", kind="xdg", file="{config}/autostart/nfua-osd.desktop",
         name="Volume and brightness indicator", owner="NFUA OS", optional=True,
         desc="The pop-up that shows volume and brightness changes; stays loaded and idle while hidden",
         script="{projects}/nfua-osd/run.py", match_args=["--daemon"],   # python3 {projects}/nfua-osd/run.py --daemon
         off_means="The first volume key of a session starts the indicator (about 0.4 s late once). "
                   "The keys still change the volume."),
    dict(id="nfua-cad", group="Helpers", kind="xdg", file="{config}/autostart/nfua-cad.desktop",
         name="Ctrl+Alt+Del screen", owner="NFUA OS", optional=True, essential=True,
         desc="The Ctrl+Alt+Del screen, built ahead so it shows in about 15 ms, also over a game that holds the keyboard",
         script="{projects}/nfua-cad/run.py", match_args=["--daemon"],   # Exec ~/.local/bin/<cad command> --daemon execs python3 run.py
         off_means="Ctrl+Alt+Del starts the page cold (about 0.5 s), and the Win key helper's plain fallback menu shows first."),
    dict(id="nfua-power", group="Helpers", kind="xdg", file="{config}/autostart/nfua-power.desktop",
         name="Power button handler (Power Options)", owner="NFUA OS", optional=True, essential=True,
         desc="Holds logind's power-key inhibitor and does what Power Options says when the power button is pressed",
         script="{projects}/nfua-power/run.py", match_args=["--daemon"],  # the autostart's `<power command> --start` starts it
         warn="Turning it off makes the power button POWER OFF AT ONCE (logind's default), unless "
              "xfce4-power-manager runs. To go back use {projects}/nfua-power/install.py --undo instead.",
         off_means="Turning it off makes the power button POWER OFF AT ONCE (logind default), unless "
                   "xfce4-power-manager runs. Use `install.py --undo` instead of switching it off here."),
    dict(id="nfua-lockscreen", group="Helpers", kind="xdg", essential=True, optional=True,
         file="{config}/autostart/nfua-lockscreen.desktop",
         name="Lock screen (Win+L)", owner="NFUA OS",
         desc="The lock screen: locks on Win+L, on logind's Lock and when idle; replaces xfce4-screensaver",
         script="{home}/.local/bin/nfua-lockscreen", match_args=["--daemon"],   # realpath: also the project's own path
         warn="Win+L and the idle lock do nothing: the screen is never locked. To go back to xfce4-screensaver "
              "use {projects}/nfua-lockscreen/install.py --undo instead.",
         off_means="Win+L and the idle lock do nothing: the screen is never locked. Use `install.py --undo` to go "
                   "back to xfce4-screensaver instead of switching it off here."),
    dict(id="nfua-keys", group="Helpers", kind="xdg", file="{config}/autostart/nfua-keys.desktop",
         name="Win key tap opens start menu", owner="NFUA OS", optional=True,
         desc="A lone tap of the Win key opens the Start menu (own helper, raw events, no fake key)",
         match=["nfua-keys-watch"],
         off_means="A Win key tap does nothing; Alt+F1 and the taskbar's Start button still open the menu. "
                   "Win+key shortcuts are not affected."),
    dict(id="nfua-network-agent", group="Helpers", kind="xdg", file="{config}/autostart/nfua-network-agent.desktop",
         name="Network password agent", owner="NFUA OS", optional=True,
         desc="Answers NetworkManager when a Wi-Fi, VPN or enterprise network needs a password",
         script="{projects}/nfua-network/run.py", match_args=["--agent"],   # Exec ~/.local/bin/nfua-network --agent execs python3 run.py
         off_means="Wi-Fi / VPN connections set to \"ask for the password\" cannot prompt, and passwords kept in "
                   "the keyring are not handed to NetworkManager; passwords saved for this computer still work."),
    dict(id="nfua-keybinder-remaps", group="Helpers", kind="xdg",
         file="{config}/autostart/nfua-keybinder-remaps.desktop",
         name="Key Binder key remaps", owner="NFUA OS", optional=True, oneshot=True,
         desc="Loads the key-to-key remaps at sign-in (nfua-keybinder --apply-remaps --after-login); the entry "
              "exists only while a remap is set",
         off_means="The remaps are not loaded at sign-in: keys behave as default until "
                   "`nfua-keybinder --apply-remaps` is run."),
    dict(id="nfua-phonelink", group="Helpers", kind="xdg", file="{config}/autostart/nfua-phonelink-daemon.desktop",
         name="Phone Link (background)", owner="NFUA OS", optional=True,
         desc="Shows the phone's notifications, files and clipboard on the PC (the autostart's "
              "`nfua-phonelink --start` runs it as the transient user unit nfua-phonelink)",
         script="{projects}/nfua-phonelink/run.py", match_args=["--daemon"],
         unit="nfua-phonelink",                     # the transient unit; listed for the shell doctor, not enabled/disabled
         stop_units=["nfua-phonelink.service"],
         off_means="Only Phone Link stops: no phone notifications, file transfers or shared clipboard until "
                   "Phone Link is opened again. Nothing else is affected."),
    dict(id="nfua-games-steam-watch", group="Helpers", kind="xdg", file="{config}/autostart/nfua-games.desktop",
         name="Game Library: Steam setup", owner="NFUA OS", optional=True,
         desc="Sets up newly installed Steam games while Steam is closed; runs only when the Game Library's "
              "automatic setup is switched on and ends at once otherwise",
         script="{projects}/nfua-games/run.py", match_args=["--steam-watch"],   # Exec ~/.local/bin/nfua-games execs python3 run.py
         off_means="Newly installed Steam games are not set up automatically after sign-in; setting a game up "
                   "from the Game Library still works. Safe to turn off."),
    dict(id="nfua-restore-result", group="Helpers", kind="xdg", file="{config}/autostart/nfua-restore-result.desktop",
         name="Restore points: result after a restore", owner="NFUA OS", optional=True, oneshot=True,
         desc="Shows a restore's result once after the sign-in that follows it; otherwise exits at once (~80 ms)",
         off_means="After a restore, its result is not shown at sign-in; open Restore points to see it. "
                   "Restoring itself is not affected."),
    dict(id="nfua-edge-grab", group="Helpers", kind="xdg", file="{config}/autostart/nfua-edge-grab.desktop",
         packaged=dict(file="{config}/autostart/nfua-edge-grab.desktop"),
         optional=True,
         name="Window edge resize zone", owner="NFUA OS",
         desc="An invisible 6 px zone outside every window border that resizes the window (8 px with the border)",
         match=["nfua-edge-grab"],
         stop_units=["nfua-edge-grab.service"],
         off_means="Under Xfce windows resize only on their visible 2 px border (or Alt+right-drag)."),
    dict(id="nfua-polkit-agent", group="Helpers", kind="xdg", file="{config}/autostart/nfua-polkit-agent.desktop",
         optional=True, essential=True,
         name="Authentication agent", owner="NFUA OS",
         desc="Shows the administrator password prompt when an app or setting asks for elevated privileges",
         script="{projects}/nfua-polkit-agent/run.py", match_args=["--daemon"],
         quit=["python3", "{projects}/nfua-polkit-agent/run.py", "--quit"],
         warn="Without the authentication agent, apps and settings that need administrator rights "
              "cannot ask for your password and fail immediately.",
         off_means="No Polkit authentication agent starts at login, so admin password prompts "
                   "(Device Manager, Services, Users, Firewall, Disk Management, Package updates) fail."),
    dict(id="nfua-presets", group="Helpers", kind="xdg", file="{config}/autostart/nfua-presets.desktop",
         optional=True,
         name="Performance Presets wheel", owner="NFUA OS",
         desc="Keeps the Performance Presets wheel loaded so middle-clicking the desktop opens it at once "
              "(runs as the user unit nfua-presets-wheel)",
         script="{projects}/nfua-presets/run.py", match_args=["--daemon"],
         quit=["python3", "{projects}/nfua-presets/run.py", "--quit"],
         stop_units=["nfua-presets-wheel.service"],
         off_means="Middle-clicking the desktop still opens the wheel (cold start, a little slower once). "
                   "Nothing is applied until you pick a preset."),
    dict(id="nfua-sticky", group="Helpers", kind="xdg", file="{config}/autostart/nfua-sticky.desktop",
         optional=True,
         name="Sticky Notes", owner="NFUA OS",
         desc="Reopens open Sticky Notes and starts the tray entry at sign-in (user unit nfua-sticky-tray; "
              "exits at once when tray is off and no note was open)",
         script="{projects}/nfua-sticky/run.py", match_args=["--restore"],
         quit=["python3", "{projects}/nfua-sticky/run.py", "--quit"],
         stop_units=["nfua-sticky-tray.service"],
         off_means="Open Sticky Notes do not reopen at sign-in and no tray entry starts; Sticky Notes "
                   "still opens from the Start menu."),
    dict(id="nfua-overlay", group="Helpers", kind="xdg", file="{config}/autostart/nfua-overlay.desktop",
         optional=True,
         name="NFUA Overlay hotkeys", owner="NFUA OS",
         desc="Catches overlay hotkeys over games and shows the overlay status dot (user unit nfua-overlay-keys)",
         match_prefix=["nfua-overlay-x"],
         stop_units=["nfua-overlay-keys.service"],
         off_means="Overlay hotkeys (Alt+Z, replay/record) do not listen at sign-in; opening NFUA Overlay "
                   "from the Start menu still works."),
    # ------------------------------------------------------------------ Xfce session
    dict(id="xfce-session-target", group="Xfce session", kind="xdg", optional=True,   # a development PC's own entry
         file="{config}/autostart/xfce-session-target.desktop", oneshot=True, essential=True,
         proof_unit="xfce-graphical-session.target",
         name="systemd session target (Xfce)", owner="xfce-move",
         desc="Starts graphical-session.target under Xfce for user units ordered after it",
         confirm="Xfce starts no graphical-session.target by itself: without this, user units ordered "
                 "after it start without the graphical session being marked up.",
         off_means="graphical-session.target is never reached under Xfce; units waiting for it start unordered "
                   "or not at all."),
    dict(id="nfua-taskbar", group="Xfce session", kind="xdg",
         file="{config}/autostart/nfua-taskbar.desktop", essential=True,
         name="Taskbar", owner="NFUA OS",
         desc="The taskbar: Start button, app buttons, tray, volume and clock; replaces the Xfce panel",
         script="{projects}/nfua-taskbar/taskbar.py",
         quit=["python3", "{projects}/nfua-taskbar/taskbar.py", "--quit"],
         confirm="The Xfce panel is no longer in the login start list, so with this off Xfce starts with "
                 "no taskbar at all. To go back to the Xfce panel instead run: "
                 "python3 {projects}/nfua-taskbar/install.py --undo",
         off_means="Xfce logs in without any taskbar (the Xfce panel was taken out of the login start list). "
                   "Use {projects}/nfua-taskbar/install.py --undo to get the Xfce panel back."),
    dict(id="nfua-desktop", group="Xfce session", kind="xdg",
         file="{config}/autostart/nfua-desktop.desktop", essential=True,
         name="Desktop", owner="NFUA OS",
         desc="Wallpaper and desktop icons, built on File Explorer; replaces xfdesktop",
         script="{projects}/nfua-desktop/desktop.py",
         quit=["python3", "{projects}/nfua-desktop/desktop.py", "--quit"],
         confirm="xfdesktop is no longer in the login start list, so with this off Xfce starts with no "
                 "wallpaper and no desktop icons at all. To go back to xfdesktop instead run: "
                 "python3 {projects}/nfua-desktop/install.py --undo",
         off_means="Xfce logs in without a desktop (no wallpaper, no icons; xfdesktop was taken out of the "
                   "login start list). Use {projects}/nfua-desktop/install.py --undo to get xfdesktop back."),
    # Transient units <lock screen>-lock-<time> exist only while the screen is locked; stopping one
    # ends that lock (a recovery step, never routine), so they are not catalog items.
    dict(id="xfce-lock", group="Xfce session", kind="kept-off", optional=True, essential=True,
         file="{config}/autostart/xfce4-screensaver.desktop",
         name="Xfce screen locker (old)", owner="xfce-move",
         desc="xfce4-screensaver as a lock-only locker, the one before the lock screen: the lock screen's "
              "install.py turned its autostart off (undo = install.py --undo)",
         warn_on="Replaced by the lock screen: turning it back on while the lock screen runs gives two lockers. "
                 "To go back use {projects}/nfua-lockscreen/install.py --undo instead.",
         off_means="Under Xfce Lock and Win+L do nothing (xflock4 / loginctl lock-session find no locker). "
                   "Turning it off writes a Hidden=true override; the system entry stays."),
    # volume-osd (old volume pop-up, xfce-move): removed 2026-11-16 with its script; the indicator replaces it.
    # ------------------------------------------------------------------ System items kept off
    dict(id="sys-geoclue", group="System items kept off", kind="kept-off", optional=True, file="{config}/autostart/geoclue-demo-agent.desktop",
         name="GeoClue agent", owner="system (turned off)", desc="Location service agent",
         off_means="Stays off, as set earlier."),
    dict(id="sys-spice", group="System items kept off", kind="kept-off", optional=True, file="{config}/autostart/spice-vdagent.desktop",
         name="SPICE guest agent", owner="system (turned off)", desc="Only useful inside a virtual machine",
         off_means="Stays off, as set earlier."),
    dict(id="sys-xiccd", group="System items kept off", kind="kept-off", optional=True, file="{config}/autostart/xiccd.desktop",
         name="xiccd colour daemon", owner="login cleanup 2026-11-13",
         desc="Loads ICC colour profiles for X screens (Xfce)",
         off_means="Stays off; no ICC profiles are installed, so it had nothing to load."),
    # ------------------------------------------------------------------ Xfce items kept off
    dict(id="xfce-clipman", group="Xfce items kept off", kind="kept-off", optional=True,
         file="{config}/autostart/xfce4-clipman-plugin-autostart.desktop",
         name="Xfce Clipman", owner="Xfce (turned off)", desc="Xfce's clipboard manager",
         warn_on="Clipboard History (Win+V) already manages the clipboard: two managers fight over "
                 "restoring the clipboard.",
         off_means="Stays off; Clipboard History (Win+V) is the clipboard manager."),
    dict(id="xfce-power-manager", group="Xfce items kept off", kind="kept-off", optional=True,
         file="{config}/autostart/xfce4-power-manager.desktop",
         name="Xfce power manager", owner="Xfce (turned off by Power Options)",
         desc="xfce4-power-manager; replaced by Power Options after its install.py",
         warn_on="Power Options' handler owns the power button: with both on, both act on it. "
                 "To go back use {projects}/nfua-power/install.py --undo instead.",
         off_means="The power button powers off at once unless Power Options' handler runs."),
    dict(id="xfce-notifyd", group="Xfce items kept off", kind="kept-off", optional=True,
         file="{config}/autostart/xfce4-notifyd.desktop",
         name="Xfce notification daemon", owner="Xfce", desc="Xfce's notification popups (xfce4-notifyd)",
         warn_on="Under Xfce the Action Center is the notification server (D-Bus starts it through "
                 "~/.local/share/dbus-1/services/org.freedesktop.Notifications.service). Only one program can "
                 "own notifications: with notifyd on too, whichever starts first wins.",
         off_means="Stays off; the Action Center owns notifications under Xfce."),
]

# autostart files that are never listed (ours)
IGNORED_FILES = {"nfua-startup-check.desktop", "autorunstuner-check.desktop",   # ours (+ its old name)
                 "xbindkeys.desktop"}

# ===================================================================================== user catalog
USER_FILE = "catalog.json"          # in the app's config folder (~/.config/nfua/startup)
KINDS = {"xdg", "xdg-gen", "kept-off", "user-unit", "system-unit", "dropin"}
_TEXT_LIST_KEYS = ("quit", "match", "match_args", "match_prefix", "stop_units")


class Catalog:
    """The built-in items plus the user's own (load())."""

    def __init__(self, items, ignored, groups, user_file, user_ids, errors):
        self.items = items
        self.ignored_files = ignored
        self.groups = groups
        self.user_file = user_file
        self.user_ids = user_ids
        self.errors = errors


def _check_user_item(d, taken):
    if not isinstance(d, dict):
        return "not an object"
    iid = d.get("id")
    if not isinstance(iid, str) or not iid or iid.startswith("other:"):
        return f"bad id {iid!r}"
    if iid in taken:
        return f"id {iid!r} is already used"
    if d.get("kind") not in KINDS:
        return f"{iid}: unknown kind {d.get('kind')!r}"
    for k in ("name", "group"):
        if not isinstance(d.get(k), str) or not d.get(k):
            return f"{iid}: {k} missing"
    if d["kind"] in ("xdg", "xdg-gen", "kept-off", "dropin") and not isinstance(d.get("file"), str):
        return f"{iid}: file missing"
    if d["kind"] in ("user-unit", "system-unit") and not isinstance(d.get("unit"), str):
        return f"{iid}: unit missing"
    for k in _TEXT_LIST_KEYS:
        if k in d and not (isinstance(d[k], list) and all(isinstance(a, str) for a in d[k])):
            return f"{iid}: {k} must be a list of strings"
    return None


def groups_for(items):
    """GROUPS in order, plus any group a user item names (before "Other")."""
    out = [g for g in GROUPS if g != "Other"]
    for it in items:
        if it.get("group") not in out and it.get("group") != "Other":
            out.append(it["group"])
    return out + ["Other"]


def load(app_config):
    """Built-in ITEMS + the user catalog <app_config>/catalog.json (missing = none).  A broken file
    or entry is skipped and reported in .errors; built-in ids always win."""
    import json
    import os
    path = os.path.join(app_config, USER_FILE)
    items = [dict(d) for d in ITEMS]
    ignored = set(IGNORED_FILES)
    errors, user_ids = [], []
    data = None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        errors.append(f"{path}: {e}")
    if data is not None:
        if isinstance(data, list):
            data = {"items": data}
        if not isinstance(data, dict):
            errors.append(f"{path}: expected an object with \"items\"")
            data = {}
        taken = {d["id"] for d in items}
        for d in data.get("items") or []:
            err = _check_user_item(d, taken)
            if err:
                errors.append(err)
                continue
            d = dict(d)
            d["user"] = True
            items.append(d)
            taken.add(d["id"])
            user_ids.append(d["id"])
        ig = data.get("ignored_files") or []
        if isinstance(ig, list):
            ignored |= {n for n in ig if isinstance(n, str)}
    return Catalog(items, ignored, groups_for(items), path, user_ids, errors)


# ===================================================================================== rename waves
def rename_table():
    """{app folder name, new or old: [new name, old names ...]} from the library's transition table
    (nfua_common.apps); empty when the library has none (then every name is used as written)."""
    try:
        import wire  # noqa: F401  (finds the library)
        from nfua_common import apps
        tb = apps.table()["folder"]
    except Exception:          # noqa: BLE001  (older library, unreadable table)
        return {}
    out = {}
    for new, olds in tb.items():
        olds = [o for o in olds if o != new]
        if not olds:
            continue
        for name in [new] + olds:        # the catalog is written with the new names; an old one finds them too
            out[name] = [new] + olds
    return out


def name_variants(name, table=None):
    """The names an app-named file or folder may have during the rename waves, new name first:
    "nfua-photoviewer-background.desktop" -> [itself, the same file under the app's old name] (an old
    name gives the same list).  The longest app name that NAME starts with (followed by "-", "." or
    nothing) decides."""
    tb = rename_table() if table is None else table
    best = None
    for old in tb:
        if name == old or name.startswith(old + "-") or name.startswith(old + "."):
            if best is None or len(old) > len(best):
                best = old
    if best is None:
        return [name]
    rest = name[len(best):]
    return [n + rest for n in tb[best]]
