#!/usr/bin/env python3
"""User-space install of the Start menu's own icon, autostart and folders (no root, no restart).

    python3 install.py              install: the app icon nfua-startmenu into the user's hicolor theme
                                    (every size of icons/app/ + scalable SVG), the login autostart
                                    (~/.config/autostart/nfua-startmenu.desktop: `--restart`, so the menu
                                    runs as the fixed unit nfua-startmenu "Start menu" from login on; the
                                    old-name autostart is removed), the settings / pins folders of the old
                                    name moved to ~/.config/nfua/startmenu and ~/.local/share/nfua/startmenu
                                    (copied once; the old folder renamed to <old>.migrated-<stamp>), the
                                    commands ~/.local/bin/nfua-startmenu (a link to nfua-startmenu.py) and
                                    nfua-startmenu-reload (a link to bin/ here), and remove the legacy
                                    launcher of the first test version (every replaced or removed file
                                    backed up first). No old name is created (phase 4 wave 2c); an old
                                    link that is still there is left alone (the coordinator removes them).
    python3 install.py --dry-run    print what would change, change nothing
    python3 install.py --status     JSON: icon files, legacy launcher, autostart, folders, backups
    python3 install.py --undo       remove the installed icon files and command links, put back the launcher,
                                    the old-name autostart, the old commands (from the backups of the first
                                    install) and the old folders (<old>.migrated-* renamed back): the state
                                    before the rename

Paths follow $HOME / $XDG_DATA_HOME / $XDG_CONFIG_HOME, so tests run it in a throwaway HOME.
From a Claude session on the real home, install and --undo refuse before any change (exit 3,
nfua_common.automation.refuse); --status and --dry-run always work.
The legacy launcher (an xfce4-panel launcher item from before the own taskbar, Icon = the old
four-pane flag) has no user left: the taskbar opens the menu itself and xfce4-panel is retired.
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get('NFUA_COMMON') or
                os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'nfua-common'))
APP_ICON = 'nfua-startmenu'
SCRIPT = 'nfua-startmenu.py'
FILES = 'startmenu'                  # ~/.config/nfua/startmenu, ~/.local/share/nfua/startmenu
OLD = 'win7startmenu'                # the folder / autostart name before 2026-11-20
LEGACY = 'net.local.' + 'win7-start-menu.desktop'      # the xfce4-panel launcher of the first test version


def home():
    return os.environ.get('HOME') or os.path.expanduser('~')


def data_home():
    return os.environ.get('XDG_DATA_HOME') or os.path.join(home(), '.local', 'share')


def config_home():
    return os.environ.get('XDG_CONFIG_HOME') or os.path.join(home(), '.config')


def hicolor():
    return os.path.join(data_home(), 'icons', 'hicolor')


def backup_root():
    return os.path.join(config_home(), 'nfua', FILES, 'backup')


def backup_roots():
    """Where backups may be: the new folder, and the old one (backups made before the rename)."""
    return [backup_root()] + [os.path.join(config_home(), n, 'backup') for n in (OLD,) + tuple(
        sorted(os.path.basename(p) for p in glob.glob(os.path.join(config_home(), OLD + '.migrated-*'))))]


def backups(name):
    """Every backup copy of NAME, oldest first (by the stamp folder's name)."""
    found = []
    for r in backup_roots():
        found += glob.glob(os.path.join(r, '*', name))
    return sorted(found, key=lambda p: os.path.basename(os.path.dirname(p)))


def icon_targets():
    """[(source file, target file)] of the app icon."""
    out = []
    for f in sorted(glob.glob(os.path.join(HERE, 'icons', 'app', APP_ICON + '_*.png'))):
        z = int(f.rsplit('_', 1)[1][:-4])
        out.append((f, os.path.join(hicolor(), '%dx%d' % (z, z), 'apps', APP_ICON + '.png')))
    svg = os.path.join(HERE, 'icons', 'app', APP_ICON + '.svg')
    if os.path.isfile(svg):
        out.append((svg, os.path.join(hicolor(), 'scalable', 'apps', APP_ICON + '.svg')))
    return out


AUTOSTART = 'nfua-startmenu.desktop'
OLD_AUTOSTART = OLD + '.desktop'


def autostart_path(name=AUTOSTART):
    return os.path.join(config_home(), 'autostart', name)


def user_keys(path=None):
    """The user's on / off lines of the autostart file there now (Hidden=true from NFUA Startup's Low-RAM
    profile, X-GNOME-Autostart-enabled, X-XFCE-Autostart-Override): {key: value}, kept by a reinstall
    (Wave A 2026-11-27; before, the fixed text dropped them and a reinstall switched an "off" menu back
    on). The library's list and reader (nfua_common.installer, 0.2.40: Installer.autostart does the same)."""
    from nfua_common.installer import AUTOSTART_USER_KEYS, desktop_keys
    return desktop_keys(path or autostart_path(), AUTOSTART_USER_KEYS)


def autostart_text(keep=None):
    """The autostart's text; KEEP = the user's on / off lines to carry over (user_keys())."""
    return ('[Desktop Entry]\nType=Application\nName=Start menu (background)\n'
            'Comment=Keeps the Start menu loaded so it opens instantly (user unit nfua-startmenu)\n'
            'Exec=/usr/bin/python3 %s --restart\nIcon=%s\nTerminal=false\nNoDisplay=true\n'
            % (os.path.join(HERE, SCRIPT), APP_ICON)) + ''.join('%s=%s\n' % kv for kv in (keep or {}).items())


# ---- the reload command: ~/.local/bin/nfua-startmenu-reload = a link to bin/ here; the old name
# (the coordinator's file before 2026-11-21) becomes a link to the new command, its file backed up
# first (wave 2 removes the old name)
RELOAD = 'nfua-startmenu-reload'
OLD_RELOAD = 'win' + '7menu-reload'


def bin_dir():
    return os.path.join(home(), '.local', 'bin')


def reload_source():
    return os.path.join(HERE, 'bin', RELOAD)


def command_links():
    """[(new command, its source here, old command name)]: ~/.local/bin/<new> is a link to the source.
    The old name is never created (phase 4 wave 2c: the coordinator moved the old links out); one
    still there is left alone. Only --undo puts the old one back (from the backup of the first install)."""
    return [(RELOAD, reload_source(), OLD_RELOAD),
            (APP_ICON, os.path.join(HERE, SCRIPT), OLD)]          # nfua-startmenu = the menu itself


def link_current(new, src, old):
    n = os.path.join(bin_dir(), new)
    return os.path.islink(n) and os.path.realpath(n) == os.path.realpath(src)


def reload_current():
    return link_current(*command_links()[0])


def install_link(dry, bdir, new_name, src, old_name):
    changed = 0
    new, old = os.path.join(bin_dir(), new_name), os.path.join(bin_dir(), old_name)
    if not (os.path.islink(new) and os.path.realpath(new) == os.path.realpath(src)):
        if os.path.lexists(new) and not os.path.islink(new):
            print('back up', new, '->', bdir)
            if not dry:
                os.makedirs(bdir, exist_ok=True)
                shutil.copy2(new, os.path.join(bdir, new_name))
        print('link', new, '->', src)
        changed += 1
        if not dry:
            os.makedirs(bin_dir(), exist_ok=True)
            if os.path.lexists(new):
                os.remove(new)
            os.symlink(src, new)
    return changed


def undo_link(dry, new_name, src, old_name):
    changed = 0
    new, old = os.path.join(bin_dir(), new_name), os.path.join(bin_dir(), old_name)
    if os.path.islink(old) and os.readlink(old) == new_name:
        print('remove link', old)
        changed += 1
        if not dry:
            os.remove(old)
    ob = backups(old_name)
    if ob and not os.path.lexists(old):                 # undo = the state before the rename
        print('restore', old, 'from', ob[-1])
        changed += 1
        if not dry:
            if os.path.islink(ob[-1]):
                os.symlink(os.readlink(ob[-1]), old)
            else:
                shutil.copy2(ob[-1], old)
    if os.path.islink(new) and os.path.realpath(new) == os.path.realpath(src):
        print('remove link', new)
        changed += 1
        if not dry:
            os.remove(new)
    return changed


def install_reload(dry, bdir):
    return sum(install_link(dry, bdir, *c) for c in command_links())


def undo_reload(dry):
    return sum(undo_link(dry, *c) for c in command_links())


# ---- the folders of the old name (NFUA rename, 2026-11-20)
def folder_pairs():
    """[(kind, old folder, new folder)]: settings and pins."""
    return [('config', os.path.join(config_home(), OLD), os.path.join(config_home(), 'nfua', FILES)),
            ('data', os.path.join(data_home(), OLD), os.path.join(data_home(), 'nfua', FILES))]


def migrate_folders(dry, stamp):
    """Copy each old folder to the new one once (nfua_common paths.migrate), then rename the old one
    to <old>.migrated-<stamp> (never deleted). No link is made under the old name (wave 2c: every app
    reads the new folder first); a link still there from wave 1 is left alone."""
    changed = 0
    for kind, old, new in folder_pairs():
        if os.path.islink(old) or not os.path.isdir(old):
            continue
        if not os.path.exists(new):
            print('copy', old, '->', new)
            changed += 1
            if not dry:
                from nfua_common import paths
                paths.migrate(FILES, old, kind=kind)
        moved = '%s.migrated-%s' % (old, stamp)
        print('rename', old, '->', moved)
        changed += 1
        if not dry:
            os.rename(old, moved)
    return changed


def unmigrate_folders(dry):
    """Undo of migrate_folders: the link removed, the newest <old>.migrated-* renamed back. The new
    folder stays (the old code never reads it)."""
    changed = 0
    for kind, old, new in folder_pairs():
        moved = sorted(glob.glob(old + '.migrated-*'))
        unlinked = False
        if os.path.islink(old) and os.path.realpath(old) == os.path.realpath(new):
            print('remove link', old)
            changed += 1
            unlinked = True
            if not dry:
                os.remove(old)
        if moved and (unlinked or not os.path.lexists(old)):
            print('rename', moved[-1], '->', old)
            changed += 1
            if not dry:
                os.rename(moved[-1], old)
    return changed


def read(p):
    try:
        with open(p, encoding='utf-8') as f:
            return f.read()
    except OSError:
        return None


def legacy_path():
    return os.path.join(data_home(), 'applications', LEGACY)


def same(a, b):
    try:
        with open(a, 'rb') as x, open(b, 'rb') as y:
            return x.read() == y.read()
    except OSError:
        return False


def refresh_cache(dry):
    """A stale icon-theme.cache hides new icons: rebuild it when the user's hicolor has one."""
    tool = shutil.which('gtk-update-icon-cache')
    if tool and os.path.isfile(os.path.join(hicolor(), 'icon-theme.cache')):
        print('refresh', os.path.join(hicolor(), 'icon-theme.cache'))
        if not dry:
            subprocess.run([tool, '-f', '-t', '-q', hicolor()], check=False)


def status():
    t = icon_targets()
    folders = {}
    for kind, old, new in folder_pairs():
        folders[kind] = {'new': new, 'new_exists': os.path.isdir(new), 'old': old,
                         'old_is_link': os.path.islink(old), 'old_folder': os.path.isdir(old) and not os.path.islink(old),
                         'migrated': [os.path.basename(p) for p in sorted(glob.glob(old + '.migrated-*'))]}
    return {'icon': APP_ICON, 'icon_files': len(t), 'icon_installed': sum(1 for s, d in t if same(s, d)),
            'legacy_launcher': os.path.isfile(legacy_path()), 'legacy_path': legacy_path(),
            'autostart': autostart_path(), 'autostart_current': read(autostart_path()) == autostart_text(user_keys()),
            'autostart_user_keys': user_keys(),
            'old_autostart': os.path.isfile(autostart_path(OLD_AUTOSTART)), 'folders': folders,
            'reload_command': os.path.join(bin_dir(), RELOAD), 'reload_current': reload_current(),
            'command': os.path.join(bin_dir(), APP_ICON), 'command_current': link_current(*command_links()[1]),
            'backups': sorted(os.listdir(backup_root())) if os.path.isdir(backup_root()) else []}


def install(dry):
    stamp = time.strftime('%Y%m%d-%H%M%S')
    changed = migrate_folders(dry, stamp)        # first: a backup folder made earlier would stop the copy
    for src, dst in icon_targets():
        if same(src, dst):
            continue
        print('install', dst)
        changed += 1
        if not dry:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
    bdir = os.path.join(backup_root(), stamp)
    lp = legacy_path()
    if os.path.isfile(lp):
        print('back up', lp, '->', bdir)
        print('remove', lp)
        changed += 1
        if not dry:
            os.makedirs(bdir, exist_ok=True)
            shutil.copy2(lp, os.path.join(bdir, LEGACY))
            os.remove(lp)
    ap, old = autostart_path(), read(autostart_path())
    keep = user_keys(ap) if old is not None else user_keys(autostart_path(OLD_AUTOSTART))
    want = autostart_text(keep)                   # the user's Hidden / enabled lines stay as they are
    if old != want:
        if old is not None:
            print('back up', ap, '->', bdir)
        print('write', ap)
        changed += 1
        if not dry:
            if old is not None:
                os.makedirs(bdir, exist_ok=True)
                shutil.copy2(ap, os.path.join(bdir, AUTOSTART))
            os.makedirs(os.path.dirname(ap), exist_ok=True)
            with open(ap, 'w', encoding='utf-8') as f:
                f.write(want)
    op = autostart_path(OLD_AUTOSTART)
    if os.path.isfile(op):                        # the old-name autostart would start a second copy
        print('back up', op, '->', bdir)
        print('remove', op)
        changed += 1
        if not dry:
            os.makedirs(bdir, exist_ok=True)
            shutil.copy2(op, os.path.join(bdir, OLD_AUTOSTART))
            os.remove(op)
    changed += install_reload(dry, bdir)
    if changed:
        refresh_cache(dry)
    print('%s: %d change(s)' % ('dry run' if dry else 'done', changed))
    return 0


def undo(dry):
    changed = 0
    for src, dst in icon_targets():
        if os.path.isfile(dst) and same(src, dst):     # only our own files
            print('remove', dst)
            changed += 1
            if not dry:
                os.remove(dst)
    lp = legacy_path()
    lbacks = backups(LEGACY)
    if lbacks and not os.path.exists(lp):
        print('restore', lp, 'from', lbacks[-1])
        changed += 1
        if not dry:
            os.makedirs(os.path.dirname(lp), exist_ok=True)
            shutil.copy2(lbacks[-1], lp)
    ap, op = autostart_path(), autostart_path(OLD_AUTOSTART)
    obacks = backups(OLD_AUTOSTART)
    if read(ap) == autostart_text(user_keys(ap)):    # ours (also with the user's on / off lines)
        print('remove', ap)
        changed += 1
        if not dry:
            os.remove(ap)
    if obacks and not os.path.exists(op):
        print('restore', op, 'from', obacks[-1])
        changed += 1
        if not dry:
            os.makedirs(os.path.dirname(op), exist_ok=True)
            shutil.copy2(obacks[-1], op)
    changed += undo_reload(dry)
    changed += unmigrate_folders(dry)          # last: the backups read above may sit in the new folder
    if changed:
        refresh_cache(dry)
    print('%s: %d change(s)' % ('dry run' if dry else 'undone', changed))
    return 0


# ---- packaging (NFUA OS M3, contract K1): install.py --system --destdir DIR writes the package's files under
# DIR only, before every user-install step (no home folder, no running menu touched):
#   /usr/lib/nfua/nfua-startmenu/   the menu (no tests, tools, shots, design, bin, packaging, *.md, CREDITS.txt,
#                                   install.py, audit.py, the old-name stub script)
#   /usr/bin/nfua-startmenu         the menu itself (open / close, --daemon, --restart, --status ...)
#   /usr/bin/nfua-startmenu-reload  nfua-startmenu --restart (what bin/nfua-startmenu-reload does here)
#   /usr/share/icons/hicolor/<size>/apps/nfua-startmenu.png + scalable SVG   the app icon (icons/app/)
#   /etc/xdg/xdg-nfua/autostart/nfua-startmenu.desktop   the NFUA session's login start: --restart, so the menu
#                                   runs as the fixed user unit nfua-startmenu, as the user install's autostart
# The settings / pins folders are made by the menu at its first start.
STAGE_SKIP = ('tools', 'shots', 'design', 'bin', 'packaging', 'backup', './install.py', './audit.py',
              './%s.py' % OLD, './CREDITS.txt', './.git')          # OLD.py: the stub for callers of the old name


def system(st):
    """The package's files under st.destdir (nfua_common.installer.Stage)."""
    app = st.code(extra_skip=STAGE_SKIP)
    script = os.path.join(app, SCRIPT)
    st.launcher(APP_ICON, script=SCRIPT)
    st.launcher(RELOAD, argv=['/usr/bin/python3', script, '--restart'])
    for src, _dst in icon_targets():
        base = os.path.basename(src)
        size = 'scalable' if base.endswith('.svg') else int(base.rsplit('_', 1)[1][:-4])
        st.icon_file(APP_ICON, size, src)
    st.autostart('nfua-startmenu', Name='Start menu (background)',
                 Comment='Keeps the Start menu loaded so it opens instantly (user unit nfua-startmenu)',
                 Exec='%s --restart' % APP_ICON, Icon=APP_ICON, Terminal=False)
    return 0


def _no_user_action():
    print('install.py: --system goes with --destdir DIR', file=sys.stderr)
    return 2


def main(argv):
    if '--system' in argv:
        from nfua_common import installer
        return installer.main_flags(argv, _no_user_action, _no_user_action, system=system, app=APP_ICON)
    dry = '--dry-run' in argv
    if '--status' in argv:
        print(json.dumps(status(), indent=1))
        return 0
    if not dry:
        # an automation session never changes the real home (audit H-03): exit 3 before any change, install
        # and --undo alike; read-only --status / --dry-run above and here stay open. A test HOME or the
        # coordinator's clean-environment deploy passes (library rules, nfua_common.automation).
        from nfua_common import automation
        automation.refuse('install.py')
    if '--undo' in argv:
        return undo(dry)
    return install(dry)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
