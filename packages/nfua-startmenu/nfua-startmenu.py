#!/usr/bin/env python3
"""Classic start menu of NFUA OS, for Xfce.

Opens at the bottom-left of the screen (above the panel); Esc or a click outside closes it,
launching it again while it is open closes it too (toggle).
  left pane : pinned + most-used programs, "All Programs" (apps, then category folders that
              expand in place), search box (type to filter, arrows + Enter to launch)
  right pane: user folder, Documents, Pictures, Music, Recent Items >, This PC, Control Panel (click = classic window, hover = page list) >,
              Settings, Uninstall a program, Run..., Shut down > (Lock, Log off, Restart, Sleep);
              the main power button is the key power_button (shutdown | restart | sleep | lock | logoff),
              the arrow lists the other four

NFUA_STARTMENU_DRYRUN=1 -> launches and power actions are only printed (used for testing).

Plumbing (single instance, command socket, settings file, hooks, restart) comes from the shared
library nfua_common (README there).

Legacy compatibility (migrated folders, legacy socket/unit names via nfua_common.apps, and legacy
environment aliases via nfua_common.legacy) is read-only when the legacy table is present.
"""
import os, pwd, sys


def _env(*names):
    """The first of these environment variables that is set (new name first, old ones after)."""
    return next((os.environ[n] for n in names if os.environ.get(n)), None)


_lib = os.environ.get('NFUA_COMMON') or os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'nfua-common')
if os.path.isfile(os.path.join(_lib, 'nfua_common', '__init__.py')) and _lib not in sys.path:
    sys.path.insert(0, _lib)
import json
from nfua_common import apps, automation, cli, config, cpanel, fonts, instance, legacy, lockwatch, paths, recent, theme
import nfua_common
nfua_common.require(1, '0.2.51')    # qt.qround / qt.snap_logical + recent.read + lockwatch
from nfua_common.qt import qround, snap_logical   # Qt's qRound; a logical spot that reaches a screen px

APP = 'nfua-startmenu'
_olds = [n for n in apps.names(APP, 'folder') if n != APP]
OLD_APP = _olds[0] if _olds else None
# The socket is per display; the display is normalised once, so ":0" and ":0.0" reach the same menu.
# $NFUA_STARTMENU_SERVER overrides.
_RT = instance.runtime_dir()
SOCK = os.environ.get('NFUA_STARTMENU_SERVER') or \
    os.path.join(_RT, '%s_%s.0.sock' % (APP, instance.display_id()))
# legacy sockets (when the transition table is present): only asked when SOCK is not there
OLD_SOCKS = () if (not OLD_APP or os.environ.get('NFUA_STARTMENU_SERVER')) else \
    tuple(os.path.join(_RT, n % (OLD_APP, instance.display_id())) for n in ('%s_%s.0.sock', '%s_%s.sock'))
LOCK = SOCK + '.lock'


def _sock():
    """The socket a running menu answers on: the new name, else an old one (a menu of the old code)."""
    if not os.path.exists(SOCK):
        for old in OLD_SOCKS:
            if os.path.exists(old):
                return old
    return SOCK


# ---- pins of anything (2026-11-15): a launcher pins as itself; a program file, folder or document
# gets a small launcher of its own in PIN_DIR, named after a hash of its path (so the same path is
# always the same pin). Plain Python: --pin / --is-pinned use it before Qt is loaded.
_HOME0 = os.path.expanduser('~')
_DATA = os.environ.get('XDG_DATA_HOME') or os.path.join(_HOME0, '.local', 'share')
FILES = 'startmenu'                 # ~/.config/nfua/startmenu (settings, usage), ~/.local/share/nfua/startmenu (pins)


def migrate_old_folders(environ=None):
    """Once: copy the folders of the legacy app name to the new ones (nfua_common paths.migrate: a
    copy, the old folder stays). Nothing when the settings file is given by the environment or no
    legacy name is active. Returns {kind: result}."""
    out = {}
    if os.environ.get('NFUA_STARTMENU_CONFIG'):
        return {'config': {'done': False, 'why': 'config file from the environment'}}
    if not OLD_APP:
        return out
    for kind in ('config', 'data'):
        try:
            old = os.path.join(paths.base(kind, environ), OLD_APP)
            out[kind] = paths.migrate(FILES, old, kind=kind, environ=environ)
        except Exception as e:          # a failed copy is tried again at the next start
            out[kind] = {'done': False, 'why': 'copy failed: %s' % e}
    return out


MIGRATED = migrate_old_folders()
PIN_DIR = paths.data_dir(FILES, 'pins')
_LAUNCHER_DIRS = [os.path.join(_DATA, 'applications'), '/usr/local/share/applications',
                  '/usr/share/applications', '/var/lib/flatpak/exports/share/applications',
                  os.path.join(_DATA, 'flatpak/exports/share/applications'), '/var/lib/snapd/desktop/applications']
EXPLORER_ID = 'nfua-explorer.desktop'     # the Explorer clone's installed launcher (its old id too: launcher_variants)


def explorer_argv(path):
    """The command that opens a folder in the Explorer clone: its installed launcher's Exec line with
    the folder in place of %u / %f (no fixed install folder); xdg-open when it is not installed."""
    import shlex
    lf = next((p for p in map(installed_launcher, launcher_variants(EXPLORER_ID)) if p), None)
    exe = None
    try:
        for line in open(lf, encoding='utf-8', errors='replace') if lf else ():
            line = line.strip()
            if line.startswith('[') and line != '[Desktop Entry]':
                break
            if line.startswith('Exec='):
                exe = line[5:]
                break
        argv = shlex.split(exe) if exe else []
    except (OSError, ValueError):
        argv = []
    if not argv:
        return ['xdg-open', path]
    out, placed = [], False
    for a in argv:
        if a in ('%u', '%U', '%f', '%F'):
            if not placed:
                out.append(path)
                placed = True
        elif not re.fullmatch(r'%[dDnNickvm]', a):
            out.append(a.replace('%%', '%'))
    return out if placed else out + [path]


def installed_launcher(lid):
    """Path of an installed launcher id ("name.desktop"), or None."""
    if not lid.endswith('.desktop') or '/' in lid:
        return None
    return next((p for p in (os.path.join(d, lid) for d in _LAUNCHER_DIRS) if os.path.isfile(p)), None)


# ---- renamed launchers (NFUA rename, 2026-11-20): saved pins / usage counts name the apps' old launcher
# ids. A family = new id + its old ids, from the library's tables (nfua_common apps.table(): `launcher`
# rows, and `folder` rows for launchers named like their app, e.g. the Calculator, Task Manager).
_FAMILIES = None


def _families():
    """{new base: [old bases]} of every renamed launcher (cached for the process)."""
    global _FAMILIES
    if _FAMILIES is None:
        fam = {}
        try:
            from nfua_common import apps as _apps
            tb = _apps.table()
            for kind in ('launcher', 'folder'):
                for new, olds in (tb.get(kind) or {}).items():
                    have = fam.setdefault(new, [])
                    have.extend(o for o in olds if o not in have)
        except Exception:
            pass
        _FAMILIES = fam
    return _FAMILIES


def launcher_family(lid):
    """(new id, [old ids]) of the renamed launcher lid belongs to, else None."""
    if not isinstance(lid, str) or not lid.endswith('.desktop'):
        return None
    base = lid[:-8]
    fams = _families()
    for new, olds in fams.items():
        if base == new or base in olds:
            return new + '.desktop', [o + '.desktop' for o in olds]
    # a launcher named <app>-<part> (nfua-settings-mouse and its old id): its app's family + the part
    for new, olds in sorted(fams.items(), key=lambda kv: -len(kv[0])):
        for name in [new] + olds:
            if base.startswith(name + '-'):
                part = base[len(name):]
                return new + part + '.desktop', [o + part + '.desktop' for o in olds]
    return None


def _renamed_to(lid):
    """The new id of an old launcher id, else lid itself."""
    fam = launcher_family(lid)
    return fam[0] if fam and lid in fam[1] else lid


OWN_LAUNCHERS = os.path.join(os.path.dirname(os.path.realpath(__file__)), 'menus', 'applications')


def launcher_here(lid):
    """Installed in an applications folder, or one of the menu's own launchers (menus/applications)."""
    return bool(installed_launcher(lid)) or ('/' not in lid and os.path.isfile(os.path.join(OWN_LAUNCHERS, lid)))


def current_launcher_id(lid):
    """The id a saved launcher id should have now: the new id when it is installed; when it is not
    (before an app's rename lands, or after its undo) the installed old one. Otherwise lid unchanged."""
    fam = launcher_family(lid)
    if not fam:
        return lid
    new, olds = fam
    if launcher_here(new):
        return new
    if lid != new and launcher_here(lid):
        return lid
    return next((o for o in olds if launcher_here(o)), lid)


def installed_visible(lid):
    """Is launcher id lid installed and shown (not NoDisplay / Hidden)?"""
    p = installed_launcher(lid)
    d = (read_groups(p) or {}).get('Desktop Entry') or {} if p else {}
    return bool(d) and d.get('NoDisplay', '').lower() != 'true' and d.get('Hidden', '').lower() != 'true'


def launcher_variants(lid):
    """lid first, then the other names of its family (new first), for lookups that should find either."""
    fam = launcher_family(lid)
    if not fam:
        return [lid]
    return [lid] + [i for i in [fam[0]] + fam[1] if i != lid]


def migrate_launcher_ids(conf, usage):
    """Bring saved ids up to date in place: config lists (pinned, hidden, folder_order lists; same
    position, a duplicate after the mapping dropped) and usage counts (old + new ADDED).
    Returns (conf changed, usage changed). A second run changes nothing."""
    def ids(lst):
        out = []
        for i in lst:
            n = current_launcher_id(i)
            if n not in out:
                out.append(n)
        return out
    cchg = False
    for k in ('pinned', 'hidden'):
        v = conf.get(k)
        if isinstance(v, list):
            n = ids(v)
            if n != v:
                conf[k] = n
                cchg = True
    v = conf.get('all_order')
    if isinstance(v, list):
        n = []
        for k in v:
            k2 = ('app:' + current_launcher_id(k[4:])) if isinstance(k, str) and k.startswith('app:') else k
            if k2 not in n:
                n.append(k2)
        if n != v:
            conf['all_order'] = n
            cchg = True
    fo = conf.get('folder_order')
    if isinstance(fo, dict):
        for key, lst in list(fo.items()):
            if isinstance(lst, list):
                n = ids(lst)
                if n != lst:
                    fo[key] = n
                    cchg = True
    pf = conf.get('pinned_folders')
    if isinstance(pf, list):
        for f in pf:
            if isinstance(f, dict) and isinstance(f.get('apps'), list):
                n = ids(f['apps'])
                if n != f['apps']:
                    f['apps'] = n
                    cchg = True
    uchg = False
    if isinstance(usage, dict):
        for k in list(usage):
            n = current_launcher_id(k)
            if n != k and isinstance(usage.get(k), (int, float)):
                usage[n] = usage.get(n, 0) + usage.pop(k)
                uchg = True
    return cchg, uchg


def pin_id_for(target):
    """The pin id for an argument (launcher id, .desktop file, program, folder or document), or None."""
    if not target:
        return None
    if '/' not in target:
        if installed_launcher(target) or os.path.isfile(os.path.join(PIN_DIR, target)):
            return target
        return None
    path = os.path.abspath(os.path.expanduser(target))
    if not os.path.exists(path):
        return None
    if path.endswith('.desktop') and installed_launcher(os.path.basename(path)) and \
            os.path.realpath(installed_launcher(os.path.basename(path))) == os.path.realpath(path):
        return os.path.basename(path)           # an installed launcher, wherever it was dragged from
    import hashlib
    return 'pin-%s.desktop' % hashlib.sha1(os.path.realpath(path).encode()).hexdigest()[:12]


def _desktop_value(v):
    return str(v).replace('\n', ' ').replace('\r', ' ')


def make_pin(target):
    """Make sure the pin for `target` exists; returns its id or None (nothing there / not usable)."""
    pid = pin_id_for(target)
    if pid is None or not pid.startswith('pin-'):
        return pid
    path = os.path.realpath(os.path.abspath(os.path.expanduser(target)))
    name = os.path.basename(path.rstrip('/')) or path
    q = shlex_quote
    if path.endswith('.desktop'):                       # a launcher that is not installed: its own name/icon/command
        g = {}
        try:
            cur = None
            for line in open(path, encoding='utf-8', errors='replace'):
                line = line.strip()
                if line.startswith('['):
                    cur = line
                elif cur == '[Desktop Entry]' and '=' in line:
                    k, v = line.split('=', 1)
                    g.setdefault(k.strip(), v.strip())
        except OSError:
            return None
        if g.get('Type', 'Application') != 'Application' or not g.get('Exec'):
            return None
        name, exe, icon = g.get('Name') or name[:-8], g['Exec'], g.get('Icon', 'application-x-executable')
        wd = g.get('Path', '')
    elif os.path.isdir(path):
        exe = ' '.join(map(q, explorer_argv(path)))
        icon, wd = 'folder', ''
    elif os.access(path, os.X_OK):
        exe, icon, wd = q(path), 'application-x-executable', os.path.dirname(path)
    else:
        import mimetypes
        mt = mimetypes.guess_type(path)[0] or 'text/plain'
        exe, icon, wd = ' '.join(map(q, ['xdg-open', path])), mt.replace('/', '-'), ''
    os.makedirs(PIN_DIR, exist_ok=True)
    body = ('[Desktop Entry]\nType=Application\nName=%s\nExec=%s\nIcon=%s\n%sX-NFUA-Pin-Path=%s\n'
            % (_desktop_value(name), _desktop_value(exe), _desktop_value(icon),
               ('Path=%s\n' % _desktop_value(wd)) if wd else '', _desktop_value(path)))
    tmp = os.path.join(PIN_DIR, '.%s.tmp' % pid)
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(body)
    os.replace(tmp, os.path.join(PIN_DIR, pid))
    return pid


def shlex_quote(a):
    import shlex
    return shlex.quote(a)


def pin_change(target, on, index=None):
    """Pin / unpin in the settings file (no menu needed). Returns (exit code, message)."""
    pid = make_pin(target) if on else pin_id_for(target)
    if pid is None:
        return 1, 'nothing to pin at %r (no such file, folder or launcher)' % target
    cur = config.read(CONFIG)
    pins = list(cur.get('pinned') or [])
    if not pins and 'pinned' not in cur:
        pins = [current_launcher_id(i) for i in PINNED_DEFAULT]
    if on:
        if pid in pins:
            return 0, 'already pinned: %s' % pid
        pins.insert(len(pins) if index is None else max(0, min(index, len(pins))), pid)
    else:
        if pid not in pins:
            return 0, 'not pinned: %s' % pid
        pins.remove(pid)
    updates = {'pinned': pins}
    if not on and isinstance(cur.get('pinned_folders'), list):
        new_flds = []
        changed_f = False
        for f in cur['pinned_folders']:
            if isinstance(f, dict) and isinstance(f.get('apps'), list):
                kept = [a for a in f['apps'] if a != pid]
                if kept != f['apps']:
                    changed_f = True
                if kept:
                    new_flds.append(dict(f, apps=kept))
        if changed_f:
            updates['pinned_folders'] = new_flds
    config.Config(CONFIG, {}).change(updates)
    return 0, ('pinned: %s' if on else 'unpinned: %s') % pid


# default pins for a new user (a saved config.json `pinned` list always wins): the shell's own programs and
# the Game Library (nfua-games, NFUA OS base set; M3 W-DEFAULTS); a launcher not installed is simply not shown
PINNED_DEFAULT = ['nfua-explorer.desktop', 'nfua-settings.desktop', 'nfua-games.desktop', 'nfua-calc.desktop',
                  'nfua-notepad.desktop']


# ---------------------------------------------------------------- settings other programs may change
# --set / --get / --status. Stored in ~/.config/nfua/startmenu/config.json next to the pin lists
# ($XDG_CONFIG_HOME honoured; $NFUA_STARTMENU_CONFIG overrides). The look
# keys are read once at start (they shape the whole layout); setting one makes a running menu start
# again in place (same pid).
CONFIG = os.environ.get('NFUA_STARTMENU_CONFIG') or paths.config_dir(FILES, 'config.json')
CONF_DIR = os.path.dirname(CONFIG)


def _launcher_ids(key, ends='.desktop'):
    def parse(v):
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                raise ValueError('takes JSON, e.g. \'["a.desktop", "b.desktop"]\'')
        if not (isinstance(v, list) and all(isinstance(i, str) and i for i in v)):
            raise ValueError('must be a JSON list of strings')
        if ends and not all(i.endswith(ends) and '/' not in i for i in v):
            raise ValueError('entries must be launcher ids like "name.desktop"')
        if not ends and not all(i.startswith(('folder:/', 'app:')) for i in v):
            raise ValueError('entries must start with folder:/ or app:')
        return v
    return parse


def _folder_order(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError('takes JSON, e.g. {"/Folder": ["id.desktop"]}')
    if not (isinstance(v, dict) and all(isinstance(k, str) and k.startswith('/') and isinstance(l, list)
                                        and all(isinstance(i, str) for i in l) for k, l in v.items())):
        raise ValueError('must be {"/Folder": ["id.desktop", ...]}')
    return v


def _pinned_folders(v):
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            raise ValueError('takes JSON list, e.g. \'[{"id":"folder-1","name":"Games","apps":["a.desktop"]}]\'')
    if not isinstance(v, list):
        raise ValueError('must be a JSON list of folder objects')
    out, used = [], set()
    for idx, entry in enumerate(v):
        if not isinstance(entry, dict):
            raise ValueError('each folder entry must be a JSON object')
        name = entry.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ValueError('each folder must have a non-empty string "name"')
        apps_l = entry.get('apps')
        if not (isinstance(apps_l, list) and all(isinstance(a, str) and a.endswith('.desktop') and '/' not in a
                                                 for a in apps_l)):
            raise ValueError('folder "apps" must be a list of launcher ids like "name.desktop"')
        fid = entry.get('id')
        if fid is not None and (not isinstance(fid, str) or not fid.strip()):
            raise ValueError('folder "id" must be a non-empty string')
        if not fid:
            n = idx + 1
            while f'folder-{n}' in used:
                n += 1
            fid = f'folder-{n}'
        fid = fid.strip()
        if fid in used:
            raise ValueError(f'duplicate folder id: {fid!r}')
        used.add(fid)
        out.append({'id': fid, 'name': name.strip()[:48], 'apps': list(dict.fromkeys(apps_l))})
    return out


SIZE_PRESETS = {
    'compact': dict(width=407, right_width=151, height=443, row_height=28, icon_size=22, font_px=12,
                    row_list=24, icon_list=18),
    'normal':  dict(width=407, right_width=151, height=490, row_height=32, icon_size=24, font_px=13,
                    row_list=28, icon_list=22),
    'large':   dict(width=470, right_width=170, height=560, row_height=38, icon_size=30, font_px=15,
                    row_list=34, icon_list=26),
}
PRESET_DIM_KEYS = ('width', 'right_width', 'height', 'row_height', 'icon_size', 'font_px')
SIZE_KEYS = ('size_preset', 'width', 'right_width', 'height', 'row_height', 'icon_size', 'font_px', 'font_role')   # 2026-11-19 + R35 presets
LOOK_KEYS = ('layout', 'hover_ms', 'home_max') + SIZE_KEYS   # applied by starting again in place; left_theme and modern_show_recent apply live
LIST_KEYS = ('pinned', 'pinned_folders', 'hidden', 'all_order', 'folder_order')
KEYS = {
    'layout': cli.Word('classic', ('classic', 'modern'),
                       'start menu layout: classic (two-column) or modern (pinned grid with folders)'),
    'modern_show_recent': cli.Bool(True,
                                   'modern layout: show local Recent row (off = full-grid mode, Pinned fills 100% of card)'),
    'left_theme': cli.Word('follow', ('follow', 'light', 'dark', 'black'),
                           'left pane look: follow (the shell\'s dark / light mode), '
                           'or pinned: light (white), dark (classic gray) or black'),
    'category_icons': cli.Word('multi', ('nfua', 'multi'),
                               'All Programs category icons: multi (multi-colour) or nfua (one-colour NFUA set); applied live'),
    'hover_ms': cli.Int(50, 0, 1000, 'hover delay in ms for All Programs / Back, flyouts and submenus'),
    'home_max': cli.Int(11, 1, 11, 'programs on the first page, pinned + most used'),
    'size_preset': cli.Word('normal', ('compact', 'normal', 'large'),
                            'overall menu size preset: compact (443 px), normal (490 px, default) or large (470x560 px)'),
    # sizes in logical px (x2 on a 200 % screen); defaults match the normal preset
    'width': cli.Int(407, 360, 1000, 'menu width; the left pane takes what the right column leaves'),
    'right_width': cli.Int(151, 120, 320, 'right column width (folders, Control Panel, the power button)'),
    'height': cli.Int(490, 380, 1400, 'menu height; the program list takes the difference'),
    'row_height': cli.Int(32, 20, 64, 'first-page program rows and the All Programs row'),
    'icon_size': cli.Int(24, 16, 48, 'first-page and program-flyout icons (at most row_height - 2)'),
    'font_px': cli.Int(13, 9, 24, 'text size'),
    'font_role': cli.Word('ui', fonts.ROLES, 'font role of the shell (font-roles.json): ui, mono, serif or symbol'),
    # Wave A 2026-11-27: Shut down by default (was a fixed Restart); a saved value wins; applied live
    'power_button': cli.Word('shutdown', ('shutdown', 'restart', 'sleep', 'lock', 'logoff'),
                             'main power button: shutdown, restart, sleep, lock or logoff (the arrow lists the others)'),
    'pinned': cli.Custom([], _launcher_ids('pinned'), 'pinned programs, in order', 'JSON list of "name.desktop"'),
    'pinned_folders': cli.Custom([], _pinned_folders, 'modern layout: named folders of pinned apps',
                                 'JSON [{"id":"folder-1","name":"Games","apps":["a.desktop",...]}]'),
    'hidden': cli.Custom([], _launcher_ids('hidden'), 'programs removed from the most-used list', 'JSON list of "name.desktop"'),
    'all_order': cli.Custom([], _launcher_ids('all_order', ''), 'own order of All Programs', 'JSON list of "folder:/X" / "app:id"'),
    'folder_order': cli.Custom({}, _folder_order, 'own order inside folders', 'JSON {"/Folder": ["id.desktop", ...]}'),
}


def _expand_preset_write(values):
    """When setting size_preset, write its preset dimensions too unless explicitly overridden in
    the same --set call, so switching presets updates the menu cleanly while per-key overrides stay possible."""
    out = dict(values)
    preset_name = out.get('size_preset')
    if preset_name in SIZE_PRESETS:
        preset = SIZE_PRESETS[preset_name]
        for k in PRESET_DIM_KEYS:
            if k not in out:
                out[k] = preset[k]
    return out


def current_settings(data=None):
    """Values in force for what the file holds (a bad hand edit counts as the default).
    Missing or invalid dimension keys inherit from the active size_preset."""
    raw = config.read(CONFIG) if data is None else data
    eff = cli.effective(KEYS, raw)
    preset = SIZE_PRESETS.get(eff['size_preset'], SIZE_PRESETS['normal'])
    for k in PRESET_DIM_KEYS:
        if k not in raw:
            eff[k] = preset[k]
        else:
            try:
                eff[k] = KEYS[k].parse(raw[k])
            except (cli.Bad, ValueError, TypeError):
                eff[k] = preset[k]
    return eff


def _front_end():
    """Everything a second start does, before Qt is loaded: hooks, --pin/--unpin/--is-pinned/--quit,
    and handing a Start press to the resident menu. Returns an exit code, or None = become the menu."""
    argv = sys.argv[1:]
    rc = cli.run_hooks(argv, APP, KEYS, _sock(), current_settings,
                       write=lambda k, v: config.merge_write(CONFIG, _expand_preset_write({k: v})),
                       write_many=lambda vs: config.merge_write(CONFIG, _expand_preset_write(vs)),
                       stopped=lambda: {**theme.status_fields('shell', has_light=True), 'open': False,
                                        'layout': current_settings()['layout'],
                                        'modern_show_recent': current_settings()['modern_show_recent'],
                                        'config': CONFIG})
    if rc is not None:
        return rc
    if '--restart' in argv:
        return _restart()
    if '--quit' in argv:
        instance.ask(_sock(), 'q')
        return 0
    for flag, code in (('--pin', 'P'), ('--unpin', 'U')):
        # --pin|--unpin <launcher id, .desktop file, program, folder or document>: 0 done (also
        # "already pinned"), 1 nothing usable there, 2 no argument. The running menu applies it live;
        # without one the settings file is changed and the menu shows it at its next start.
        if flag in argv:
            arg = (argv[argv.index(flag) + 1:] or [''])[0]
            if not arg or arg.startswith('--'):
                sys.stderr.write('usage: %s <launcher id or path>\n' % flag)
                return 2
            if '/' in arg or os.path.exists(arg):
                arg = os.path.abspath(os.path.expanduser(arg))
            pid = make_pin(arg) if code == 'P' else pin_id_for(arg)
            if pid is None:
                sys.stderr.write('nothing to %s at %r\n' % (flag[2:], arg))
                return 1
            r = instance.ask(_sock(), code + pid)
            if r is not None:
                return 0 if r == 'OK' else 1
            rc, msg = pin_change(arg, code == 'P')
            print(msg, file=sys.stdout if rc == 0 else sys.stderr)
            return rc
    if '--is-pinned' in argv:          # exit 0 = pinned (reads the settings file, the menu need not run)
        arg = (argv[argv.index('--is-pinned') + 1:] or [''])[0]
        if not arg or arg.startswith('--'):
            return 2
        if '/' in arg:
            arg = os.path.abspath(os.path.expanduser(arg))
        pid = pin_id_for(arg)
        pins = config.read(CONFIG).get('pinned')
        return 0 if pid and pid in (PINNED_DEFAULT if pins is None else pins) else 1
    if '--open-for-drag' in argv:      # the taskbar: a drag hovers over Start -> show without a grab
        r = instance.ask(_sock(), 'D')
        return 0 if r == 'OK' else 1
    word = 'd' if '--daemon' in argv else 't'
    r = instance.ask(_sock(), word)
    if r is not None:                  # the resident menu took it: the fast path
        if r.startswith('REFUSED'):
            return 1
        return 0 if r else _hung()
    # nobody answered: only one process may become the resident menu (two clicks at the same
    # moment used to start two). The loser hands its click to the winner once it listens.
    global _LOCK_FD
    _LOCK_FD = instance.lock(path=LOCK)
    if _LOCK_FD is None:
        return 0 if instance.hand_over(SOCK, word, wait=3) else 1
    return None


def _hung():
    sys.stderr.write(instance.hung_text(APP) + '\n')
    return 1


UNIT = 'nfua-startmenu'                # fixed unit name + description (notes/briefs/fixed-unit-names.md, 2026-11-20)
UNIT_DESCRIPTION = 'Start menu'
OLD_UNITS = (OLD_APP,) if OLD_APP else ()   # earlier names; stop_unit also stops their numbered leftovers (<name>-<n>)


def _restart():
    """--restart: quit the running menu, stop what is left under the old unit names, start a clean
    one as the fixed user unit nfua-startmenu ("Start menu") with the desktop session's environment
    (library restart). Used by the reload command and the login autostart (install.py)."""
    from nfua_common import restart

    def quit_old():
        instance.ask(_sock(), 'q')
        for old in OLD_UNITS:
            restart.stop_unit(old, settle=1.0)
    ok, detail = restart.restart(
        ['/usr/bin/python3', os.path.realpath(__file__), '--daemon'], UNIT,
        quit=quit_old,
        alive=lambda: instance.ask(_sock(), instance.PING) is not None,
        restart_on_failure=True, description=UNIT_DESCRIPTION)
    print(('%s restarted (%s)' if ok else '%s: restart failed: %s') % (APP, detail),
          file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


def unlink_old_socket():
    """Remove an old-name socket link that points at this menu's socket (wave 1 made one while the
    menu ran; since wave 2c the old name is never created, every caller asks the new name first)."""
    for old in OLD_SOCKS[:1]:
        try:
            if os.path.islink(old) and os.readlink(old) == SOCK:
                os.remove(old)
        except OSError:
            pass


_LOCK_FD = None
if __name__ == '__main__':
    _rc = _front_end()
    if _rc is not None:
        sys.stdout.flush()
        os._exit(_rc)

import glob, math, re, shlex, shutil, subprocess, time

from PyQt6 import sip
from PyQt6.QtCore import (QEvent, QObject, QFileSystemWatcher, QPoint, QPointF, QRect, QRectF, QSize,
                          QStandardPaths, Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import (QColor, QCursor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QIcon, QImage,
                         QLinearGradient, QMouseEvent, QPainter, QPen, QPixmap, QPolygonF)
from PyQt6.QtWidgets import (QApplication, QGridLayout, QLineEdit, QMenu, QMessageBox, QProxyStyle, QPushButton,
                             QScrollArea, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QWidget)

HOME = os.path.expanduser('~')
DRYRUN = legacy.getenv('NFUA_STARTMENU_DRYRUN') == '1'
USAGE = os.path.join(CONF_DIR, 'usage.json')
APP_DIRS = [os.path.join(HOME, '.local/share/applications'), '/usr/local/share/applications',
            '/usr/share/applications', '/var/lib/flatpak/exports/share/applications',
            os.path.join(HOME, '.local/share/flatpak/exports/share/applications'),
            '/var/lib/snapd/desktop/applications']
PINNED = [current_launcher_id(i) for i in PINNED_DEFAULT]   # an app's old launcher id until its new one is installed
DESKTOPS = [d for d in os.environ.get('XDG_CURRENT_DESKTOP', '').split(':') if d]   # for OnlyShowIn / NotShowIn
MORE = ['xfce4-terminal.desktop'] + [current_launcher_id(i) for i in ('nfua-calc.desktop', 'nfua-notepad.desktop')] + [
        'xfce-settings-manager.desktop']


def SHOW_ITEM(path):
    """"Open file location": the system file manager's ShowItems (= the Explorer clone via fmproxy)."""
    import pathlib
    return ['gdbus', 'call', '--session', '--dest', 'org.freedesktop.FileManager1',
            '--object-path', '/org/freedesktop/FileManager1',
            '--method', 'org.freedesktop.FileManager1.ShowItems',
            "['%s']" % pathlib.Path(path).as_uri().replace("'", "%27"), '']


# right-column commands
def other_config(short):
    """Another NFUA app's config.json: ~/.config/nfua/<short>/ once that app moved there, else the folder
    of its old name (nfua_common apps.names), else the new path. $NFUA_<SHORT>_CONFIG (or the old
    name's $<OLD>_CONFIG) gives the file itself (tests)."""
    try:
        from nfua_common import apps as _apps
        olds = _apps.names('nfua-' + short)[1:]
    except Exception:
        olds = []
    e = _env(*[instance.env_name(n, 'CONFIG') for n in ['nfua-' + short] + olds])
    if e:
        return e
    new = paths.config_dir(short, 'config.json')
    if os.path.isfile(new):
        return new
    for old in olds:
        p = os.path.join(config.config_home(), old, 'config.json')
        if os.path.isfile(p):
            return p
    return new


def app_command(new):
    """Path of another NFUA app's command by its new name: nfua_common apps.command finds the new
    command, else its old one (until that app's rename lands); None when neither is installed."""
    try:
        from nfua_common import apps as _apps
        return _apps.command(new)
    except Exception:
        return shutil.which(new)


def user_cmd(new):
    """argv[0] for another NFUA app's command (the bare new name when nothing is installed)."""
    return app_command(new) or new


# the user's own Settings app (2026-11-14); Xfce's Settings Manager if it is missing
_SETTINGS = app_command('nfua-settings')
CMD_SETTINGS = [_SETTINGS] if _SETTINGS else ['xfce4-settings-manager']
# Control Panel row click = the classic Control Panel window (2026-11-16); hover / arrow = the page list
CMD_CONTROL = CMD_SETTINGS + ['--control'] if _SETTINGS else CMD_SETTINGS
CMD_PROGRAMS = [user_cmd('nfua-programs')]   # Uninstall a program (replaced Default Programs 2026-11-16; renamed 2026-11-19)
CMD_RUN = [user_cmd('nfua-run')]
CMD_SYSTEM = CMD_SETTINGS + ['--system'] if _SETTINGS else CMD_SETTINGS
CMD_LOGOFF = ['xfce4-session-logout', '--logout', '--fast']   # never loginctl terminate-user/-session
CMD_LOCK = ['loginctl', 'lock-session']   # through logind: the locker that follows its Lock does it (the lock screen app follows it)
CMD_SWITCH = ['dm-tool', 'switch-to-greeter']   # the display manager's own Switch user (as the lock screen and the CAD window do)
# power actions: key power_button value -> (label, confirmation title or None, command). The main button
# is the chosen one, the arrow submenu lists the others in this order (a line after Log off)
POWER = {
    'switch': ('Switch user', 'Switch user', CMD_SWITCH),     # arrow submenu only (not a power_button value)
    'lock': ('Lock', None, CMD_LOCK),
    'logoff': ('Log off', 'Log off', CMD_LOGOFF),
    'restart': ('Restart', 'Restart', ['systemctl', 'reboot']),
    'shutdown': ('Shut down', 'Shut down', ['systemctl', 'poweroff']),
    'sleep': ('Sleep', None, ['systemctl', 'suspend']),
}
POWER_FIRST_GROUP = ('switch', 'lock', 'logoff')    # the submenu's line comes after these
CONFIRM_DRYRUN = False      # tests: ask the confirmation in a dry run too (normally a dry run only prints)


def power_refused(environ=None):
    """Why power actions are refused in this process, or ''. Started from an automation session (any
    agent-session marker variable in this process's own environment): Shut down, Restart, Log off,
    Switch user, Sleep and Lock never run, also in a dry run, whatever HOME is. The user's menu runs
    with the session's environment (--restart drops agent markers), so this never blocks the user."""
    env = os.environ if environ is None else environ
    names = automation.keys(env)
    return ('started from an %s (%s set): power actions never run here'
            % (automation.label(), names[0])) if names else ''


def power_rest(main):
    """The submenu's actions for the main button MAIN: every other one, in POWER's order, None = the line."""
    first = [k for k in POWER if k != main and k in POWER_FIRST_GROUP]
    rest = [k for k in POWER if k != main and k not in POWER_FIRST_GROUP]
    return first + ([None] if first and rest else []) + rest
# freedesktop main category -> folder shown under All Programs
FOLDERS = [('Development', 'Development'), ('Game', 'Games'), ('Graphics', 'Graphics'), ('Network', 'Internet'),
           ('AudioVideo', 'Multimedia'), ('Office', 'Office'), ('Settings', 'Settings'), ('System', 'System'),
           ('Utility', 'Utilities')]

# Layout grid (logical px), measured from the reference screenshots (design/reference/concept-*)
SCALE = 1.0                     # overall menu size (1.0 = the reference proportions = user's 2026-11-13 sizing concept)


def S(n):
    """Scale a layout size; stays a whole number so 1px lines remain crisp."""
    return int(round(n * SCALE))


_SIZES = current_settings()       # size keys + size_preset (R35) + layout (R36)
LAYOUT = _SIZES['layout']         # 'classic' | 'modern'
_PRESET = SIZE_PRESETS.get(_SIZES['size_preset'], SIZE_PRESETS['normal'])
BIG, SMALL = S(30), S(20)       # row heights (BIG = layout grid unit; list height and All Programs rows use it)
ROW_HOME = _SIZES['row_height']  # first-page program row (default 32 in normal preset)
RIGHT_W = _SIZES['right_width']                     # default 151 (170 in large)
LEFT_W = max(200, _SIZES['width'] - RIGHT_W - 6)    # default 250 (294 in large)
H = DH = LP = LIST = BOTTOM_Y = BOTTOM_H = ALLP_Y = BAND_Y = SEARCH_BOX = SEARCH_IN = None   # set by _layout(height)
RX = 4 + LEFT_W + 1             # right pane column (the left pane starts at x 4)
RW = RIGHT_W
W = RX + RW + 1                 # default 407 (470 in large)
HOVER_MS = current_settings()['hover_ms']   # default 50; hover delay for All Programs/Back, flyouts and submenus (was 320-380 ms)
PANE_PAD = 0                    # extra inner padding of the left pane (px)
ALLP_H = ROW_HOME                               # as tall as a program row (user 2026-11-13; concept had 21.5)
ICON_BIG, ICON_SMALL = min(_SIZES['icon_size'], ROW_HOME - 2), S(14)                 # ICON_BIG: first page + program flyouts; ICON_SMALL: submenus
ROW_LIST = S(_PRESET['row_list'])               # All Programs / search results rows (scales with size_preset: 24 / 28 / 34)
ICON_LIST = min(S(_PRESET['icon_list']), ROW_LIST - 2)   # All Programs / search icons (scales with size_preset: 18 / 22 / 26)
HEIGHT_MIN = KEYS['height'].lo                  # 380: the right column and the bottom line still fit


def _layout(height):
    """Everything that follows the menu's height (logical px): the saved key, or less when the work
    area is lower (fit_height, Wave A 2026-11-27). The program list takes the difference; the search
    box, All Programs and the power button stay at the bottom."""
    global H, DH, LP, LIST, BOTTOM_Y, BOTTOM_H, ALLP_Y, BAND_Y, SEARCH_BOX, SEARCH_IN
    H = height                  # default 443 (concept 886 device px)
    DH = H - 443                # extra height: the program list and everything below it move down
    LP = (4, 4, LEFT_W, 436 + DH)   # left pane rect (concept: 1-device-px border at device x/y 8)
    LIST = (5, 5, LEFT_W - 2, 356 + DH - (ALLP_H - 30))  # program list (concept: rows from device 10, All Programs line at device 739)
    BOTTOM_Y, BOTTOM_H = S(405) + DH, S(28)          # search box and Shut Down share one line
    ALLP_Y = LIST[1] + LIST[3] + 1                  # "All Programs" / "Back" row (concept: device 740-782)
    BAND_Y = ALLP_Y + ALLP_H                        # light theme: blue-grey strip behind the search box from here (concept device 783)
    SEARCH_BOX = (10.75, BOTTOM_Y + 0.75, LEFT_W - 1.75, BOTTOM_Y + 28.25)   # 1-device-px border lines (concept: 21, 811, right = pane - 11, 866)
    SEARCH_IN = (11, BOTTOM_Y + 1, LEFT_W - 13, 27)  # the text field inside that border


def fit_height(saved, avail):
    """The menu height in force: the saved `height`, at most the work area's height AVAIL (logical px,
    None = unknown), never below HEIGHT_MIN (a work area lower than that keeps HEIGHT_MIN and the
    placement keeps the menu's top on screen)."""
    if not avail or avail <= 0:
        return saved
    return max(HEIGHT_MIN, min(saved, int(avail)))


_layout(_SIZES['height'])
FONT_PX = S(_SIZES['font_px'])
FONT_ROLE = _SIZES['font_role']
HOME_MAX = current_settings()['home_max']   # default 11; programs on the first page (pinned + recent)
HAS_SUB = Qt.ItemDataRole.UserRole + 1
RESULT_KEY = Qt.ItemDataRole.UserRole + 7     # search rows: the result's key in Search (usage feedback)
# ---- colours: one table per look, applied live (restyle). The left pane has three looks
# (left_theme: follow = light, or pinned light / dark / black); the right pane, the frame, the
# Shut Down button and the right pane's menus follow the shell's dark / light mode (theme.json,
# key "shell"). No theme file = dark = the look this menu always had.
LEFT_LOOKS = {
    'light': dict(bg='#ffffff', text='#141414', arrow='#464646', line='#c3dcf6', border='#3a3a3a',
                  hl_top='#ecf4fd', hl_bottom='#d3e5fa', hl_border='#7da2ce',
                  menu_border='#979797', menu_dis='#8a8a8a', menu_sep='#d6dee8',
                  track='#f0f0f0', handle='#cdcdcd', handle_hi='#a6a6a6', button='#e6e6e6', sb_border='#f0f0f0',
                  sb_arrow='#606060', field='#ffffff', field_text='#141414', field_dk='#646464', field_lt='#939393',
                  placeholder='#6d6d6d', header='#1e3287', dragline='#3a7bd5', ring='#1c83c9', glyph_handle='#214c8d',
                  band_top='#ccd9ea', band='#f1f5fb'),
    # designed dark pane (2026-11-19): one menu with the dark right pane (#222222), a step lighter;
    # sel / selb / dragline / focus come from the library accent (dark_left() fills them in)
    'dark': dict(bg='#2b2b2b', text='#ffffff', dim='#b9b9b9', arrow='#d6d6d6', line='#3d3d3d', border='#464646',
                 menu_border='#4a4a4a', menu_dis='#9a9a9a', menu_sep='#3d3d3d',
                 track='#2b2b2b', handle='#4f4f4f', handle_hi='#6b6b6b', button='#333333', sb_border='#2b2b2b',
                 sb_arrow='#cfcfcf', field='#1f1f1f', field_text='#ffffff', field_dk='#6b6b6b', field_lt='#6b6b6b',
                 placeholder='#a9a9a9', header='#b9b9b9', ring='#d6d6d6', glyph_handle='#d6d6d6',
                 accent_mix=0.25, border_mix=0.75),
    'black': dict(bg='#000000', text='#ffffff', arrow='#ffffff', line='#3a3a3a', border='#4a4a4a',
                  sel='#2b2b2b', selb='#6a6a6a', menu_border='#a0a0a0', menu_dis='#bdbdbd', menu_sep='#3a3a3a',
                  track='#0a0a0a', handle='#3a3a3a', handle_hi='#555555', button='#3a3a3a', sb_border='#0a0a0a',
                  sb_arrow='#d0d0d0', field='#000000', field_text='#ffffff', field_dk='#6a6a6a', field_lt='#6a6a6a',
                  placeholder='#cdcdcd', header='#c8c8c8', dragline='#ffffff', ring='#ffffff', glyph_handle='#ffffff'),
}
RIGHT_LOOKS = {
    'dark': dict(bg='#222222', text='#ffffff', hot='#111111', hot_border='#969696', sep='#707070',
                 small_arrow='#e6e6e6', frame_out='#121212', frame_in='#616161', pane_rim='#7c7c7c',
                 btn=((0, 80), (0.06, 63), (0.55, 24), (1, 27)), btn_hot=((0, 120), (0.06, 96), (0.55, 52), (1, 58)),
                 btn_side='#575757', btn_side_hot='#969696', btn_top='#8a8a8a', btn_top_hot='#bebebe',
                 btn_bottom='#3c3c3c', btn_box='#141414',
                 menu_bg='#232323', menu_border='#5a5a5a', menu_text='#ffffff', menu_sel='#383838',
                 menu_selb='#7a7a7a', menu_dis='#8a8a8a', menu_sep='#3c3c3c'),
    'light': dict(bg='#e6e6e6', text='#000000', hot='#cce8ff', hot_border='#99d1ff', sep='#b4b4b4',
                  small_arrow='#303030', frame_out='#8a8a8a', frame_in='#ffffff', pane_rim='#c0c0c0',
                  btn=((0, 252), (0.06, 245), (0.55, 230), (1, 224)), btn_hot=((0, 236), (0.06, 228), (0.55, 208), (1, 212)),
                  btn_side='#adadad', btn_side_hot='#7a7a7a', btn_top='#ffffff', btn_top_hot='#f0f0f0',
                  btn_bottom='#bcbcbc', btn_box='#7a7a7a',
                  menu_bg='#ffffff', menu_border='#979797', menu_text='#000000', menu_sel='#cce8ff',
                  menu_selb='#99d1ff', menu_dis='#6d6d6d', menu_sep='#d0d0d0'),
}
LEFT_SETTING = current_settings()['left_theme']


def left_look(setting=None, mode=None):
    """The left pane's look for a left_theme value: follow = the shell's mode (dark shell -> the dark
    pane, light shell -> the white pane; since 2026-11-19, before always white)."""
    setting = LEFT_SETTING if setting is None else setting
    if setting in LEFT_LOOKS:
        return setting
    if mode is None:
        try:
            mode = theme.mode('shell')
        except Exception:
            mode = 'dark'
    return 'light' if mode == 'light' else 'dark'


def mix(fg, bg, a):
    """FG laid over BG at opacity A, as '#rrggbb'."""
    f, b = QColor(fg), QColor(bg)
    return QColor(round(f.red() * a + b.red() * (1 - a)), round(f.green() * a + b.green() * (1 - a)),
                  round(f.blue() * a + b.blue() * (1 - a))).name()


def accent_colour():
    """The shell's accent (library theme, default #0078d7)."""
    try:
        return theme.named(which='shell')['accent']
    except Exception:
        return '#0078d7'


def dark_left(accent=None):
    """The dark left pane with its accent colours filled in: hover / selection = the accent at 25 %
    over the pane with a 1 px border of the accent at 75 %; drag line and search focus = the accent
    lightened so they read on the dark pane."""
    l = dict(LEFT_LOOKS['dark'])
    acc = accent or accent_colour()
    l.update(accent=acc, sel=mix(acc, l['bg'], l['accent_mix']), selb=mix(acc, l['bg'], l['border_mix']),
             dragline=mix('#ffffff', acc, 0.3), focus=mix('#ffffff', acc, 0.15))
    return l


def colours(mode, setting=None):
    """The whole menu's table for a shell mode: {'left': {...}, 'right': {...}, ...}."""
    lk = left_look(setting, mode)
    return {'mode': mode, 'left_look': lk, 'left': dark_left() if lk == 'dark' else LEFT_LOOKS[lk],
            'right': RIGHT_LOOKS['light' if mode == 'light' else 'dark']}


def set_look(mode, setting=None):
    """Make the table of this mode the one in force (globals read at paint time)."""
    global LOOK, L, R, LEFT_THEME, LIGHT, MENU_QSS, MENU_QSS_BIG, SEARCH_QSS, MENU_QSS_LEFT
    LOOK = colours(mode, setting)
    L, R = LOOK['left'], LOOK['right']
    LEFT_THEME = LOOK['left_look']
    LIGHT = LEFT_THEME == 'light'
    MENU_QSS, MENU_QSS_BIG, SEARCH_QSS = menu_qss(), menu_qss_big(), search_qss()
    MENU_QSS_LEFT = menu_qss_left()


LOOK = L = R = None
LEFT_THEME = left_look(); LIGHT = LEFT_THEME == 'light'
MENU_QSS = MENU_QSS_BIG = SEARCH_QSS = MENU_QSS_LEFT = ''


# ---------------------------------------------------------------- applications
def read_groups(path):
    groups, cur = {}, None
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if line.startswith('[') and line.endswith(']'):
                    cur = groups.setdefault(line[1:-1], {})
                elif cur is not None and '=' in line and not line.startswith('#'):
                    k, v = line.split('=', 1)
                    cur.setdefault(k.strip(), v.strip())
    except OSError:
        return None
    return groups


def parse_desktop(path, allow_hidden=False):
    groups = read_groups(path)
    d = groups.get('Desktop Entry') if groups else None
    if not d or d.get('Type', 'Application') != 'Application' or not d.get('Exec') or not d.get('Name'):
        return None
    if d.get('Hidden', '').lower() == 'true' or (not allow_hidden and d.get('NoDisplay', '').lower() == 'true'):
        return None
    only, notin = d.get('OnlyShowIn', ''), d.get('NotShowIn', '')
    if (only and not set(DESKTOPS) & set(only.split(';'))) or set(DESKTOPS) & set(notin.split(';')):
        return None
    tryexec = d.get('TryExec')
    if tryexec and not (shutil.which(tryexec) or os.path.exists(tryexec)):
        return None
    icon = d.get('Icon', '')
    own = d.get('X-NFUA-StartMenu-Icon')    # the menu's own launchers: an icon file relative to the launcher
    if own:
        own = os.path.normpath(os.path.join(os.path.dirname(os.path.realpath(path)), own))
        icon = own if os.path.isfile(own) else icon
    exe = d['Exec']
    cmd = d.get('X-NFUA-StartMenu-Command')  # the menu's own launchers: the program by its new name (library apps.command
    if cmd:                                  # finds it, or its old command until that app's rename lands)
        found = app_command(cmd)
        if found and exe.split(None, 1)[0] == cmd:
            exe = shlex_quote(found) + exe[len(cmd):]
    if not allow_hidden and _exo_launch_category(exe) == 'MailReader' and not mail_reader_available():
        return None
    return {'id': os.path.basename(path), 'name': d['Name'], 'generic': d.get('GenericName', ''),
            'keywords': d.get('Keywords', ''), 'exec': exe, 'icon': icon,
            'terminal': d.get('Terminal', '').lower() == 'true', 'path': d.get('Path', ''),
            'cats': [c for c in d.get('Categories', '').split(';') if c], 'file': path,
            'actions': [(g['Name'], g['Exec'], g.get('Icon', '')) for g in
                        (groups.get('Desktop Action ' + n) for n in d.get('Actions', '').split(';') if n)
                        if g and g.get('Name') and g.get('Exec')]}


def action_app(a, exec_line):
    """A launcher's Desktop Action as something launch() runs: its own Exec line, the launcher's
    Terminal and Path (the spec gives an action no keys of its own for them), never counted."""
    return {'exec': exec_line, 'terminal': bool(a.get('terminal')), 'path': a.get('path') or '', 'id': a['id']}


def load_pins():
    """The launchers made for pinned files, folders and programs (PIN_DIR); a pin whose path is gone
    is left out like a launcher whose program is gone."""
    out = {}
    try:
        names = os.listdir(PIN_DIR)
    except OSError:
        return out
    for fn in names:
        if fn.startswith('pin-') and fn.endswith('.desktop'):
            p = os.path.join(PIN_DIR, fn)
            a = parse_desktop(p, allow_hidden=True)
            de = (read_groups(p) or {}).get('Desktop Entry') or {}
            target = de.get('X-NFUA-Pin-Path', '')
            if a and (not target or os.path.exists(target)):
                a['pin_path'] = target
                out[fn] = a
    return out


def load_apps():
    apps = {}
    for base in APP_DIRS:
        if not os.path.isdir(base):
            continue
        for root, _dirs, files in os.walk(base):
            for fn in files:
                if fn.endswith('.desktop') and fn not in apps:
                    a = parse_desktop(os.path.join(root, fn))
                    if a and program_exists(a.get('exec', '')):
                        apps[fn] = a
    # a renamed launcher shows once: the new id wins while the old one is still visible too
    for old in [i for i in apps if _renamed_to(i) != i and _renamed_to(i) in apps]:
        del apps[old]
    return apps


MAIL_CLIENTS = (
    'thunderbird', 'mozilla-thunderbird', 'betterbird', 'claws-mail',
    'sylpheed', 'geary', 'evolution', 'kmail', 'balsa', 'mutt',
    'neomutt', 'muttng', 'alpine', 'aerc', 'trojita', 'astroid', 'mailspring',
)


def _exo_launch_category(exec_line):
    """Return the Xfce helper category when exec_line invokes `exo-open --launch <Cat>`, else None."""
    if 'exo-open' not in exec_line:
        return None
    try:
        argv = shlex.split(re.sub(r'%[fFuUdDnNickvm]', '', exec_line))
    except ValueError:
        return None
    if argv and os.path.basename(argv[0]) == 'env':
        argv = [t for t in argv[1:] if '=' not in t and not t.startswith('-')]
    if argv and os.path.basename(argv[0]) == 'exo-open' and '--launch' in argv:
        i = argv.index('--launch')
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def _cmd_installed(cmd, path_env=None):
    """True when binary name or absolute path exists and is executable."""
    if not cmd:
        return False
    if os.path.isabs(cmd):
        return os.path.isfile(cmd) and os.access(cmd, os.X_OK)
    return shutil.which(cmd, path=path_env) is not None


def _helper_available(de, path_env=None):
    """True when an xfce4 helper entry resolves to an installed binary or custom command."""
    bins = [b.strip() for b in de.get('X-XFCE-Binaries', '').split(';') if b.strip()]
    if bins:
        return any(_cmd_installed(b, path_env) for b in bins)
    for cmd in de.get('X-XFCE-Commands', '').split(';'):
        cmd = re.sub(r'%[a-zA-Z]', '', cmd).strip()
        if not cmd:
            continue
        try:
            argv = shlex.split(cmd)
        except ValueError:
            continue
        if argv and os.path.basename(argv[0]) != 'exo-open' and _cmd_installed(argv[0], path_env):
            return True
    return False


def mail_reader_available():
    """True when at least one real mail client is installed or configured for MailReader (M-172)."""
    path_env = os.environ.get('PATH')
    if any(_cmd_installed(b, path_env) for b in MAIL_CLIENTS):
        return True
    home = os.environ.get('HOME') or HOME
    cfg_home = os.environ.get('XDG_CONFIG_HOME') or os.path.join(home, '.config')
    cfg_dirs = [cfg_home] + [d for d in (os.environ.get('XDG_CONFIG_DIRS') or '/etc/xdg').split(os.pathsep) if d]
    data_home = os.environ.get('XDG_DATA_HOME') or os.path.join(home, '.local', 'share')
    data_dirs = [data_home] + [d for d in (os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(os.pathsep) if d]
    helper_dirs = [os.path.join(d, 'xfce4', 'helpers') for d in data_dirs]
    helper_id = None
    for d in cfg_dirs:
        rc = os.path.join(d, 'xfce4', 'helpers.rc')
        if not os.path.isfile(rc):
            continue
        try:
            with open(rc, encoding='utf-8', errors='replace') as f:
                for line in f:
                    s = line.strip()
                    if s.startswith('MailReader='):
                        helper_id = s.split('=', 1)[1].strip()
                        break
        except OSError:
            pass
        if helper_id is not None:
            break
    if helper_id:
        for hd in helper_dirs:
            hp = os.path.join(hd, helper_id + '.desktop')
            if os.path.isfile(hp):
                de = (read_groups(hp) or {}).get('Desktop Entry') or {}
                if de and _helper_available(de, path_env):
                    return True
                break
    for hd in helper_dirs:
        if not os.path.isdir(hd):
            continue
        try:
            names = sorted(os.listdir(hd))
        except OSError:
            continue
        for fn in names:
            if not fn.endswith('.desktop'):
                continue
            de = (read_groups(os.path.join(hd, fn)) or {}).get('Desktop Entry') or {}
            if de.get('X-XFCE-Category') == 'MailReader' and _helper_available(de, path_env):
                return True
    return False


def program_exists(exec_line):
    """False when a launcher's program is gone (uninstalled, folder moved): such entries are left out
    of the menu instead of showing a row that does nothing.  Unsure = True."""
    try:
        argv = shlex.split(re.sub(r'%[fFuUdDnNickvm]', '', exec_line))
    except ValueError:
        return True
    if argv and os.path.basename(argv[0]) == 'env':          # env VAR=x prog ...
        argv = [t for t in argv[1:] if '=' not in t and not t.startswith('-')]
    if not argv:
        return True
    prog = argv[0]
    if os.path.basename(prog).startswith(('python', 'bash', 'sh')) and len(argv) > 1 \
            and os.path.isabs(argv[1]) and argv[1].endswith(('.py', '.sh')):
        return os.path.exists(argv[1])                        # interpreter + script: the script counts
    if os.path.isabs(prog):
        ok = os.path.exists(prog)
    else:
        ok = shutil.which(prog) is not None
    if ok and _exo_launch_category(exec_line) == 'MailReader':
        return mail_reader_available()
    return ok


CP_EXTRA = (*launcher_variants('nfua-programs.desktop'), *launcher_variants('nfua-settings-mouse.desktop'),
            'nfua-devices.desktop', 'nfua-network.desktop', 'nfua-studio.desktop', 'nfua-keybinder.desktop',
            'nfua-diskmgmt.desktop', 'nfua-services.desktop', 'nfua-tasksched.desktop',
            'nfua-eventviewer.desktop', 'nfua-restore.desktop')

CP_SYSTEM_APP_DIR = '/usr/share/applications'
CP_XFCE_DUP_IDS = frozenset({
    'panel-preferences.desktop',
    'xfce-backdrop-settings.desktop',
    'xfce-display-settings.desktop',
    'xfce-keyboard-settings.desktop',
    'xfce-mouse-settings.desktop',
    'xfce-session-settings.desktop',
    'xfce-ui-settings.desktop',
    'xfce-wm-settings.desktop',
    'xfce-wmtweaks-settings.desktop',
    'xfce-workspaces-settings.desktop',
    'xfce4-color-settings.desktop',
    'xfce4-mime-settings.desktop',
    'xfce4-power-manager-settings.desktop',
    'xfce4-screensaver-preferences.desktop',
    'xfce4-settings-editor.desktop',
    'xfce4-settings-manager.desktop',
    'xfce4-terminal-settings.desktop',
})
CP_XFCE_DUP_NAMES = frozenset({
    'appearance', 'color profiles', 'default applications', 'desktop', 'display',
    'keyboard', 'mouse', 'mouse and touchpad', 'panel', 'power manager',
    'session and startup', 'settings editor', 'settings manager', 'window manager',
    'window manager tweaks', 'workspaces', 'xfce screensaver', 'xfce terminal settings',
})


def _cp_find_launcher(fid):
    """First installed .desktop entry matching FID across APP_DIRS, or None."""
    for d in APP_DIRS:
        p = os.path.join(d, fid)
        if os.path.isfile(p):
            a = parse_desktop(p, allow_hidden=True)
            if a:
                return a
    return None


def _cp_cmd_key(exec_line):
    """Canonical (executable basename, args) for deduplicating Control Panel entries."""
    argv = build_argv(exec_line)
    if not argv:
        return ()
    if os.path.basename(argv[0]).startswith('python') and len(argv) > 1:
        return (os.path.basename(argv[1]), tuple(argv[2:]))
    return (os.path.basename(argv[0]), tuple(argv[1:]))


def _cp_match_launcher(place, argv):
    """Matching installed .desktop entry for a cpanel.Place (for icons and launcher names)."""
    cmd0 = os.path.basename(argv[0]) if argv else ''
    cands = []
    if place.id == 'programs':
        cands.extend(launcher_variants('nfua-programs.desktop'))
    elif place.id == 'mouse':
        cands.extend(launcher_variants('nfua-settings-mouse.desktop'))
    elif place.id == 'system':
        cands.append('nfua-sysprop.desktop' if cmd0 == 'nfua-sysprop' else 'nfua-settings-system.desktop')
    elif place.id == 'indexing':
        cands.append('nfua-search-settings.desktop')
    elif cmd0 and cmd0 != 'nfua-settings' and not cmd0.startswith('python'):
        cands.append(cmd0 + '.desktop')
    for fid in cands:
        a = _cp_find_launcher(fid)
        if a:
            return a
    return None


def load_control_panel():
    """Populate the Control Panel flyout from nfua_common.cpanel + curated NFUA admin applets,
    filtering out redundant stock Xfce Settings duplicates while keeping non-duplicated
    hardware / accessibility / printer tools."""
    items = {}
    seen_cmds = set()

    def add_entry(a):
        key = a['name'].lower()
        cmd = _cp_cmd_key(a['exec'])
        if key in items or (cmd and cmd in seen_cmds):
            return
        items[key] = a
        if cmd:
            seen_cmds.add(cmd)

    # 1. Curated Control Panel pages from nfua_common.cpanel
    for p in cpanel.pages(only_available=True):
        argv = cpanel.argv(p)
        if not argv:
            continue
        la = _cp_match_launcher(p, argv)
        cmd0 = os.path.basename(argv[0])
        if p.id == 'programs' and la:
            name = la['name']
        elif p.id == 'system' and la and cmd0 == 'nfua-sysprop':
            name = la['name']
        else:
            name = p.title
        icon = (la['icon'] if la and la.get('icon') else '') or ('nfua-settings-cp-' + p.id)
        exec_line = ' '.join(shlex_quote(x) for x in argv)
        add_entry({
            'id': la['id'] if la else ('cpanel-' + p.id + '.desktop'),
            'name': name,
            'generic': '',
            'keywords': ' '.join(p.aliases),
            'exec': exec_line,
            'icon': icon,
            'terminal': False,
            'path': '',
            'cats': [],
            'file': la['file'] if la else '',
            'actions': [],
        })

    # 2. Curated NFUA admin / Control Panel applets not exposed as top-level cpanel pages
    for fid in CP_EXTRA:
        a = _cp_find_launcher(fid)
        if a and program_exists(a.get('exec', '')):
            add_entry(a)

    # 3. Non-duplicated hardware / accessibility / printer tools from system desktop entries
    if os.path.isdir(CP_SYSTEM_APP_DIR):
        for path in sorted(glob.glob(os.path.join(CP_SYSTEM_APP_DIR, '*.desktop'))):
            fid = os.path.basename(path)
            if fid in CP_XFCE_DUP_IDS:
                continue
            cats = {c for c in (read_groups(path) or {}).get('Desktop Entry', {}).get('Categories', '').split(';') if c}
            if 'X-XFCE-SettingsDialog' not in cats and 'Printing' not in cats:
                continue
            a = parse_desktop(path, allow_hidden=True)
            if not a or a['name'].strip().lower() in CP_XFCE_DUP_NAMES or not program_exists(a.get('exec', '')):
                continue
            add_entry(a)

    return [items[k] for k in sorted(items)]


def recent_files(limit=15):
    """Recent existing files from $XDG_DATA_HOME/recently-used.xbel via nfua_common.recent."""
    try:
        entries = recent.read(limit=limit, existing_only=True, include_dirs=False)
    except Exception:
        return []
    return [e['path'] for e in entries]


_LOCAL_ICONS = {}
_SYS_HICOLOR_ICONS = {}
HICOLOR_SYS_DIRS = (
    '/usr/local/share/icons/hicolor',
    '/usr/share/icons/hicolor',
)
_BAD_ICON_CHARS = frozenset('/\\\0*?[]')


def _safe_icon_name(name):
    """True when NAME is a plain icon basename with no path separators, traversal, or glob wildcards."""
    return (isinstance(name, str) and bool(name) and name not in ('.', '..')
            and not any(c in _BAD_ICON_CHARS for c in name))


def _within_dir(path, root):
    """True when resolved PATH stays strictly inside resolved ROOT."""
    try:
        rroot = os.path.realpath(root)
        rpath = os.path.realpath(path)
        return os.path.commonpath([rroot, rpath]) == rroot and rpath != rroot
    except (OSError, ValueError):
        return False


def _hicolor_sort_key(path):
    """Order hicolor files by numeric size ascending (PNG before SVG), then scalable SVG last."""
    size_dir = os.path.basename(os.path.dirname(os.path.dirname(path)))
    m = re.match(r'^(\d+)x\d+(?:@\d+)?$', size_dir)
    if m:
        return (0, int(m.group(1)), 0 if path.endswith('.png') else 1, path)
    if size_dir == 'scalable':
        return (1, 0, 0 if path.endswith('.svg') else 1, path)
    return (2, 0, 0, path)


def _hicolor_files(roots, name):
    """Exact disk lookup of <root>/<size_dir>/apps/<name>.{png,svg} without unescaped globbing."""
    if not _safe_icon_name(name):
        return []
    files = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        try:
            subdirs = os.listdir(root)
        except OSError:
            continue
        for size_dir in subdirs:
            apps_dir = os.path.join(root, size_dir, 'apps')
            if not os.path.isdir(apps_dir):
                continue
            for ext in ('.png', '.svg'):
                cand = os.path.join(apps_dir, name + ext)
                if os.path.isfile(cand) and _within_dir(cand, root):
                    files.append(cand)
    files.sort(key=_hicolor_sort_key)
    return files


def _local_hicolor_roots():
    roots = []
    xdg_data = os.environ.get('XDG_DATA_HOME')
    if xdg_data:
        roots.append(os.path.join(xdg_data, 'icons', 'hicolor'))
    home_hc = os.path.join(HOME, '.local/share/icons/hicolor')
    if home_hc not in roots:
        roots.append(home_hc)
    return roots


def local_icon(name):
    """The user's own hicolor icon (~/.local/share/icons/hicolor/*/apps/<name>.*), all sizes.
    Apps like Steam install their real logo there, while /usr/share can hold an unrelated icon
    with the same name (a 'steam' cardboard-box icon) that Qt would otherwise pick at some sizes."""
    if not _safe_icon_name(name):
        return None
    if name not in _LOCAL_ICONS:
        files = _hicolor_files(_local_hicolor_roots(), name)
        ic = QIcon()
        for f in files:
            ic.addFile(f)
        _LOCAL_ICONS[name] = ic if files else None
    return _LOCAL_ICONS[name]


def hicolor_icon(name):
    """Direct disk fallback in system hicolor dirs (/usr/local/share/icons/hicolor,
    /usr/share/icons/hicolor) when QIcon.fromTheme(name) returns null (R17: handles newly installed
    apps whose icon is on disk before icon-theme.cache or Qt's theme index catches up)."""
    if not _safe_icon_name(name):
        return None
    if name not in _SYS_HICOLOR_ICONS:
        files = _hicolor_files(HICOLOR_SYS_DIRS, name)
        ic = QIcon()
        for f in files:
            ic.addFile(f)
        _SYS_HICOLOR_ICONS[name] = ic if files else None
    return _SYS_HICOLOR_ICONS[name]


_ICON_FALLBACKS = {
    'web-browser': ('internet-web-browser', 'applications-internet'),
    'internet-chat': ('internet-group-chat', 'im-irc', 'dialog-messages', 'im-message-new', 'applications-internet'),
}


def themed_icon(name, fallback='application-x-executable'):
    if name:
        if os.path.isabs(name) and os.path.exists(name):
            return QIcon(name)
        if _safe_icon_name(name):
            links_dir = os.path.join(HERE, 'icons', 'links')
            bundled = os.path.join(links_dir, name + '.svg')
            if os.path.isfile(bundled) and _within_dir(bundled, links_dir):
                return QIcon(bundled)
            local = local_icon(name)
            if local is not None:
                return local
            ic = QIcon.fromTheme(name)
            if not ic.isNull():
                return ic
            hc = hicolor_icon(name)
            if hc is not None:
                return hc
            pix_dir = '/usr/share/pixmaps'
            for ext in ('png', 'svg', 'xpm'):
                p = os.path.join(pix_dir, f'{name}.{ext}')
                if os.path.isfile(p) and _within_dir(p, pix_dir):
                    return QIcon(p)
            for alt in _ICON_FALLBACKS.get(name, ()):
                ic = QIcon.fromTheme(alt)
                if not ic.isNull():
                    return ic
    return QIcon.fromTheme(fallback)


_ICONS = {}


HERE = os.path.dirname(os.path.realpath(__file__))   # also when started through ~/.local/bin/nfua-startmenu (a link)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


CATEGORY_ICONS = {     # All Programs folder -> category icon name (assets/slots.json: startmenu.cat.<name>.<colourway>)
    'development': 'development', 'games': 'games', 'graphics': 'graphics', 'help': 'help',
    'internet': 'internet', 'network': 'internet', 'multimedia': 'multimedia', 'audiovideo': 'multimedia',
    'office': 'office', 'system': 'nfua-administrative-tools', 'settings': 'system', 'utilities': 'utilities', 'utility': 'utilities',
    'accessories': 'utilities',
    'lost & found': 'lost-and-found', 'education': 'help', 'science': 'utilities', 'science & math': 'utilities',
    # the two tool folders have their own icons (2026-11-19); NFUA names since 2026-11-20 (rebrand)
    'nfua administrative tools': 'nfua-administrative-tools', 'administrative tools': 'nfua-administrative-tools',
    'nfua system': 'nfua-system',
    'nfua os links': 'internet', 'посилання nfua os': 'internet',
}
# saved folder keys from before the 2026-11-20 rebrand -> today's (config 'all_order' / 'folder_order')
FOLDER_RENAMED = {'/' + 'Win' + 'dows Administrative Tools': '/NFUA Administrative Tools', '/' + 'Win' + 'dows System': '/NFUA System'}


def renamed_order(saved):
    """A saved all_order list with the renamed tool folders' keys brought up to date."""
    return [('folder:' + FOLDER_RENAMED.get(k[7:], k[7:])) if k.startswith('folder:') else k for k in saved]


def folder_order_for(conf, key):
    """The saved program order of a folder, also when it was saved under the folder's old name."""
    fo = conf.get('folder_order') or {}
    if key in fo:
        return fo[key]
    return next((v for old, new in FOLDER_RENAMED.items() if new == key for v in [fo.get(old)] if v), None)
CAT_NO_COLOURWAY = ()     # every category has both colourways (Office drawn by tools/make_category_icons.py, 2026-11-20)
ICON_KEY = Qt.ItemDataRole.UserRole + 2
CAT_DIR = os.path.join(HERE, 'icons', 'category')
CAT_SET = current_settings()['category_icons']      # colourway in force: nfua | multi (live, sync_conf)
_CAT_USED = {}                     # icon name -> file last drawn (--status category_files, tests)
_MANIFEST = []


def cat_manifest():
    """The app's slot manifest (nfua_common.assets), or None when the library or file is missing."""
    if not _MANIFEST:
        try:
            from nfua_common import assets
            _MANIFEST.append(assets.load(os.path.join(HERE, 'assets', 'slots.json')))
        except Exception as e:      # the repo's own files still draw
            print('category icon slots unavailable:', e, file=sys.stderr)
            _MANIFEST.append(None)
    return _MANIFEST[0]


def cat_slot(name):
    return 'startmenu.cat.' + name if name in CAT_NO_COLOURWAY else 'startmenu.cat.%s.%s' % (name, CAT_SET)


def category_icon(name):
    key = CATEGORY_ICONS.get(name.lower())
    return 'catslot:' + key if key else 'folder'


def _svg_image(path, px):
    from PyQt6.QtGui import QImageReader
    r = QImageReader(path)
    r.setScaledSize(QSize(px, px))
    return r.read()


def _slot_pixmap(slot, base, folder, px, used):
    """Slot SLOT at exactly PX device pixels, 1:1: the slot's file (the user's source set when one is
    installed, else the repo copy FOLDER/BASE_<px>.png), its sibling made for PX, else FOLDER/svg/BASE.svg
    rendered at PX. Never another size resized. Null pixmap when none fits."""
    path, m = None, cat_manifest()
    if m is not None and slot in m:
        r = m.resolve(slot, px)
        path = r.path if r.kind == 'file' else None
    cands = []
    if path:
        mm = re.match(r'(.*_)(\d+)\.png$', path)
        cands.append('%s%d.png' % (mm.group(1), px) if mm else path)
    cands += [os.path.join(folder, '%s_%d.png' % (base, px)), os.path.join(folder, 'svg', base + '.svg')]
    for c in cands:
        if not os.path.isfile(c):
            continue
        img = _svg_image(c, px) if c.endswith('.svg') else QImage(c)
        if not img.isNull() and img.width() == px and img.height() == px:
            _CAT_USED[used] = c
            return QPixmap.fromImage(img)
    return QPixmap()


def category_pixmap(name, px):
    """The category icon NAME at exactly PX device pixels (see _slot_pixmap)."""
    base = '%s-%s' % (name, CAT_SET) if name not in CAT_NO_COLOURWAY else name
    pm = _slot_pixmap(cat_slot(name), base, CAT_DIR, px, name)
    if not pm.isNull():
        return pm
    return QPixmap()


FOLDER_DIR = os.path.join(HERE, 'icons', 'folder')
FOLDER_SETS = ('classic', 'esports')


def explorer_folder_set():
    """The Explorer's folder_icons choice (classic | esports): the menu's plain folder icon follows it."""
    try:
        with open(other_config('explorer'), encoding='utf-8') as f:
            v = json.load(f).get('folder_icons')
    except Exception:
        v = None
    return v if v in FOLDER_SETS else 'classic'


FOLDER_SET = explorer_folder_set()


def folder_pixmap(px):
    """The plain folder icon (user's Folder set, slot startmenu.folder.<set>) at exactly PX device pixels."""
    return _slot_pixmap('startmenu.folder.' + FOLDER_SET, 'folder-' + FOLDER_SET, FOLDER_DIR, px, 'folder')


def set_folder_set(value):
    """The Explorer's folder_icons changed: forget the drawn folder icons; the caller rebuilds the lists."""
    global FOLDER_SET
    FOLDER_SET = value if value in FOLDER_SETS else 'classic'
    for k in [k for k in _ICONS if k[0] == 'folder']:
        del _ICONS[k]
    _CAT_USED.pop('folder', None)


def set_category_icons(value):
    """category_icons changed: forget the drawn category icons; the caller rebuilds the lists."""
    global CAT_SET
    CAT_SET = value
    for k in [k for k in _ICONS if k[0].startswith('catslot:')]:
        del _ICONS[k]
    _CAT_USED.clear()


_HOME_ICONS = {}
_CP_ICONS = {}


def forget_icons():
    """The icon theme changed (dark <-> light left pane: set_icon_theme picks the other variant): drop
    every drawn icon, or the lists built next keep the old theme's pixmaps (white symbolic icons on
    the white pane)."""
    _ICONS.clear()
    _HOME_ICONS.clear()
    _CP_ICONS.clear()


def flush_icon_caches():
    """Clear all in-process icon caches and invalidate Qt6's QIconLoader cache so icons installed
    after daemon startup resolve cleanly instead of staying cached as null / fallback (R17)."""
    forget_icons()
    _LOCAL_ICONS.clear()
    _SYS_HICOLOR_ICONS.clear()
    cur = QIcon.themeName()
    sp = list(QIcon.themeSearchPaths())
    QIcon.setThemeName('__nfua_flush__')
    if sp:
        QIcon.setThemeSearchPaths([])
        QIcon.setThemeSearchPaths(sp)
    QIcon.setThemeName(cur)
    set_icon_theme()


def _exact_pixmap(icon, want, dpr):
    """Extract a crisp physical `want x want` QPixmap from QIcon `icon`, requesting physical size
    at dpr=1.0 first and falling back to the smallest available size >= want smooth-downscaled."""
    pm = icon.pixmap(QSize(want, want), 1.0)
    if pm.isNull():
        return pm
    if pm.width() != want or pm.height() != want:
        avail = [s for s in icon.availableSizes() if s.width() > 0 and s.height() > 0]
        ge = [s for s in avail if s.width() >= want and s.height() >= want]
        if ge:
            best = min(ge, key=lambda s: (max(s.width(), s.height()), s.width() * s.height()))
            big = icon.pixmap(best, 1.0)
        elif avail:
            best = max(avail, key=lambda s: (max(s.width(), s.height()), s.width() * s.height()))
            big = icon.pixmap(best, 1.0)
        else:
            big = icon.pixmap(QSize(max(want * 2, 64), max(want * 2, 64)), 1.0)
        src = big if not big.isNull() and (
            min(big.width(), big.height()) >= want
            or max(big.width(), big.height()) > max(pm.width(), pm.height())
        ) else pm
        scaled = src.scaled(want, want, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        if scaled.width() == want and scaled.height() == want:
            pm = scaled
        else:
            canvas = QPixmap(want, want)
            canvas.fill(Qt.GlobalColor.transparent)
            p = QPainter(canvas)
            p.drawPixmap((want - scaled.width()) // 2, (want - scaled.height()) // 2, scaled)
            p.end()
            pm = canvas
    pm.setDevicePixelRatio(dpr)
    return pm


def _srgb_lum(r, g, b):
    def c(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b)


def _boost_dark_contrast(pm, bg_hex='#232323'):
    """Lift low-contrast monochrome / dark-blue outline icons so they read clearly on dark
    surfaces (e.g. #0078d7 or #61a0eb outlines on #232323), leaving full-color icons untouched."""
    if pm.isNull():
        return pm
    img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    bg = QColor(bg_hex)
    bg_lum = _srgb_lum(bg.red(), bg.green(), bg.blue())
    w, h = img.width(), img.height()
    lums = []
    for y in range(h):
        for x in range(w):
            col = img.pixelColor(x, y)
            if col.alpha() > 40:
                lums.append(_srgb_lum(col.red(), col.green(), col.blue()))
    if not lums or (max(lums) + 0.05) / (bg_lum + 0.05) >= 7.0:
        return pm
    for y in range(h):
        for x in range(w):
            col = img.pixelColor(x, y)
            a = col.alpha()
            if a == 0:
                continue
            hue, sat, lit, _ = col.getHslF()
            new_l = max(lit, 0.72) if lit < 0.72 else min(0.94, 0.72 + (lit - 0.72) * 0.5)
            new_s = min(1.0, max(sat, 0.78)) if sat > 0.08 else sat
            img.setPixelColor(x, y, QColor.fromHslF(hue if hue >= 0 else 0.0, new_s, new_l, a / 255.0))
    res = QPixmap.fromImage(img)
    res.setDevicePixelRatio(pm.devicePixelRatio())
    return res


def _drawn_cp_fallback(want, dpr, dark):
    """Crisp vector fallback glyph when an icon (e.g. nfua-tray before M-42 on minimal ISO) is missing."""
    img = QImage(want, want, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    fg = QColor('#8ec8ff' if dark else '#0067c0')
    sw = max(1.4, want * 0.09)
    p.setPen(QPen(fg, sw, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(fg)
    kr = max(1.6, want * 0.11)
    for row_frac, knob_frac in ((0.27, 0.34), (0.50, 0.66), (0.73, 0.42)):
        y = want * row_frac
        p.drawLine(QPointF(want * 0.16, y), QPointF(want * 0.84, y))
        p.drawEllipse(QPointF(want * knob_frac, y), kr, kr)
    p.end()
    pm = QPixmap.fromImage(img)
    pm.setDevicePixelRatio(dpr)
    return pm


def cp_flyout_icon(name, size, dark, scr=None, bg_hex='#232323'):
    """Control Panel flyout icon at exact physical `round(size * dpr)` pixels, boosted for high
    contrast on dark surfaces, resolving nfua-tray cleanly with a crisp drawn fallback if missing."""
    scr = scr or QGuiApplication.primaryScreen()
    dpr = (scr.devicePixelRatio() if scr else 1.0) or 1.0
    want = max(1, qround(size * dpr))
    key = (name, want, bool(dark), bg_hex if dark else '')
    ic = _CP_ICONS.get(key)
    if ic is None:
        base = QIcon()
        if name == 'preferences-desktop-notification':
            # Prefer nfua-tray's shipped icon (M-42) before generic breeze theme icon
            tray_ic = themed_icon('nfua-tray', '')
            if not tray_ic.isNull():
                base = tray_ic
        if base.isNull():
            base = themed_icon(name, '')
        if base.isNull():
            base = themed_icon('preferences-system', '')
        pm = _exact_pixmap(base, want, dpr) if not base.isNull() else QPixmap()
        if pm.isNull():
            pm = _drawn_cp_fallback(want, dpr, dark)
        elif dark:
            pm = _boost_dark_contrast(pm, bg_hex)
        ic = QIcon(pm)
        for mode in (QIcon.Mode.Selected, QIcon.Mode.Active):
            ic.addPixmap(pm, mode)
        _CP_ICONS[key] = ic
    return ic


def home_icon(name):
    """First-page icon: the exact ICON_BIG pixmap on a canvas 1 px wider (the home slot is 25 x 24 so the
    text sits where the concept has it); the icon keeps its own pixels, nothing is scaled."""
    ic = _HOME_ICONS.get(name)
    if ic is None:
        scr = QGuiApplication.primaryScreen()
        dpr = scr.devicePixelRatio() if scr else 1.0
        phys = max(1, qround(ICON_BIG * dpr))
        src = _exact_pixmap(fast_icon(name, ICON_BIG), phys, dpr)
        pm = QPixmap(qround((ICON_BIG + 1) * dpr), phys); pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)       # before painting, or the 2x icon is drawn at half size
        p = QPainter(pm); p.drawPixmap(0, 0, src); p.end()
        ic = QIcon(pm)
        for mode in (QIcon.Mode.Selected, QIcon.Mode.Active):
            ic.addPixmap(pm, mode)
        _HOME_ICONS[name] = ic
    return ic


def fast_icon(name, size, fallback='application-x-executable'):
    key = (name, size, fallback)
    ic = _ICONS.get(key)
    if ic is None:
        scr = QGuiApplication.primaryScreen()
        dpr = scr.devicePixelRatio() if scr else 1.0
        want = max(1, qround(size * dpr))
        pm = QPixmap()
        if name.startswith('catslot:'):     # category icons: the exact file for these device pixels (slots)
            pm = category_pixmap(name[8:], want)
            if not pm.isNull():
                pm.setDevicePixelRatio(dpr)
                ic = QIcon(pm)
                for mode in (QIcon.Mode.Selected, QIcon.Mode.Active):
                    ic.addPixmap(pm, mode)
                _ICONS[key] = ic
                return ic
            name = 'folder'
        m = re.match(r'(.*_)(\d+)\.png$', name) if os.path.isabs(name) else None
        if m:   # an icon file like app_256.png: use its sibling made for exactly this many device pixels
            sib = '%s%d.png' % (m.group(1), want)
            if os.path.exists(sib) and pm.load(sib):
                pm.setDevicePixelRatio(dpr)
        if name == 'folder':
            # the user's Folder set (slot startmenu.folder.<set>): the file made for exactly this many
            # device pixels, 1:1 (QIcon's own pick resized a neighbouring size: a 72 came out as a scaled 76)
            pm = folder_pixmap(want)
            if not pm.isNull():
                pm.setDevicePixelRatio(dpr)
        base = themed_icon(name, fallback)
        if pm.isNull():
            pm = _exact_pixmap(base, want, dpr)
        if pm.isNull():
            ic = base
        else:   # same pixmap when selected/active: the classic look does not tint the hovered row's icon
            ic = QIcon(pm)
            for mode in (QIcon.Mode.Selected, QIcon.Mode.Active):
                ic.addPixmap(pm, mode)
        _ICONS[key] = ic
    return ic


def file_icon(path):
    from PyQt6.QtCore import QMimeDatabase
    mt = QMimeDatabase().mimeTypeForFile(path, QMimeDatabase.MatchMode.MatchExtension)
    return fast_icon(mt.iconName(), ICON_SMALL, mt.genericIconName() or 'text-x-generic')


# the settings file (nfua_common config: atomic, merged with what the file holds now, so keys set
# from outside stay; a broken file is left alone and the last good settings stay in force)
CFG = config.Config(CONFIG, {'pinned': list(PINNED), 'hidden': []})


def load_conf():
    """The lists this menu edits itself (pins, hidden, orders); look keys are read at start."""
    import copy
    out = {k: copy.deepcopy(CFG.data[k]) for k in LIST_KEYS if k in CFG.data}
    if 'pinned_folders' in out:
        import modern_view
        out['pinned_folders'] = modern_view.sanitize_pinned_folders(out['pinned_folders'])
    return out


def save_conf(conf):
    if DRYRUN and os.environ.get('NFUA_STARTMENU_SAVE') != '1':
        print('SAVE', json.dumps(conf), flush=True)
        return
    try:
        CFG.change({k: v for k, v in conf.items() if k in LIST_KEYS})
    except (OSError, ValueError):
        pass


def load_usage():
    try:
        with open(USAGE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_usage(use):
    if DRYRUN and os.environ.get('NFUA_STARTMENU_SAVE') != '1':
        print('SAVE-USAGE', json.dumps(use), flush=True)
        return
    try:
        os.makedirs(CONF_DIR, exist_ok=True)
        tmp = USAGE + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(use, f)
        os.replace(tmp, USAGE)
    except OSError:
        pass


_CHILDREN = {}   # pid -> (Popen, pidfd notifier or None) for every program the menu started


def reap_later(proc):
    """Reap a child as soon as it exits, so a quit program doesn't stay a <defunct> zombie under
    the resident menu (seen with qBittorrent, 2026-11-13). A pidfd becomes readable when the child
    exits; QSocketNotifier wakes the Qt loop for it: no threads, no polling. Without pidfd
    (old kernel) finished children are collected on a 5 s timer instead."""
    try:
        fd = os.pidfd_open(proc.pid)
    except (AttributeError, OSError):
        _CHILDREN[proc.pid] = (proc, None)
        _sweep_timer()
        return
    from PyQt6.QtCore import QSocketNotifier
    n = QSocketNotifier(fd, QSocketNotifier.Type.Read)

    def done(*_):
        n.setEnabled(False)
        proc.poll()                     # waitpid(WNOHANG) on this pid only
        _CHILDREN.pop(proc.pid, None)
        os.close(fd)
        n.deleteLater()
    n.activated.connect(done)
    _CHILDREN[proc.pid] = (proc, n)


def _sweep_timer():
    t = getattr(_sweep_timer, 't', None)
    if t is None:
        t = _sweep_timer.t = QTimer()
        t.setInterval(5000)

        def sweep():
            for pid, (proc, n) in list(_CHILDREN.items()):
                if n is None and proc.poll() is not None:
                    del _CHILDREN[pid]
            if not any(n is None for _, n in _CHILDREN.values()):
                t.stop()
        t.timeout.connect(sweep)
    if not t.isActive():
        t.start()


def scope_argv(cmd, env=None):
    """CMD wrapped to start in its own transient user scope (app-startmenu-<program>-<id>.scope in
    app.slice), the way desktops start programs, or CMD itself when there is no systemd user manager
    to ask (test sandbox, bare console). Programs started from the menu used to stay in the menu's own
    unit: after a reload that unit could not be collected while they ran, so the fixed name
    nfua-startmenu stayed taken and every reload drifted to nfua-startmenu-<time> (2026-11-19)."""
    env = os.environ if env is None else env
    runtime = env.get('XDG_RUNTIME_DIR', '')
    sd = shutil.which('systemd-run', path=env.get('PATH'))
    if not sd or not runtime or not os.path.exists(os.path.join(runtime, 'systemd', 'private')):
        return list(cmd)
    prog = re.sub(r'[^A-Za-z0-9_]', '_', os.path.basename(cmd[0]) if cmd else 'program')[:40] or 'program'
    unit = 'app-startmenu-%s-%s' % (prog, os.urandom(4).hex())
    return [sd, '--user', '--scope', '--collect', '--quiet', '--slice=app.slice', '--unit=' + unit, '--'] + list(cmd)


def run(cmd, cwd=None):
    if DRYRUN:
        print('RUN', cmd, flush=True)
        return
    try:
        proc = subprocess.Popen(scope_argv(cmd), cwd=cwd or HOME, start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        print('launch failed:', e, file=sys.stderr)
        return
    reap_later(proc)


def build_argv(exec_line, terminal=False):
    """Desktop-entry Exec line -> argv for launching with no files (also used by audit.py)."""
    cmd = re.sub(r'%[fFuUdDnNickvm]', '', exec_line).replace('%%', '%')
    try:
        argv = shlex.split(cmd)
    except ValueError:
        argv = ['sh', '-c', cmd]
    # "prog -- %U" launched without files leaves a dangling "--"; some launchers treat any
    # argument as "files given" (mpv-rife then printed its help and quit instead of opening)
    while len(argv) > 1 and argv[-1] == '--':
        argv.pop()
    if terminal:
        argv = ['xfce4-terminal', '-x'] + argv
    return argv


def launch(app, count=True):
    argv = build_argv(app['exec'], app['terminal'])
    if count and not DRYRUN:
        use = load_usage()
        use[app['id']] = use.get(app['id'], 0) + 1
        save_usage(use)
    run(argv, app['path'] if os.path.isdir(app['path']) else None)


# ---------------------------------------------------------------- small drawing helpers
def triangle(p, x, cy, direction, color=QColor(255, 255, 255), size=4):
    """Filled arrow centred vertically on cy; direction 'right' | 'left'."""
    s = size * SCALE
    pts = ([QPointF(x, cy - s), QPointF(x + s, cy), QPointF(x, cy + s)] if direction == 'right'
           else [QPointF(x + s, cy - s), QPointF(x, cy), QPointF(x + s, cy + s)])
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(color)
    p.drawPolygon(QPolygonF(pts))
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)


def arrow_svg(name, points, fill='#101010'):
    os.makedirs(CONF_DIR, exist_ok=True)
    path = os.path.join(CONF_DIR, name)
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><polygon points="{points}" fill="{fill}"/></svg>'
    try:
        if not os.path.exists(path) or open(path).read() != svg:
            open(path, 'w').write(svg)
    except OSError:
        pass
    return path


_CONFIRM_INFO = {
    'Log off': 'All open apps will close and your session will end.',
    'Shut down': 'All open apps will close and the computer will turn off.',
    'Restart': 'All open apps will close and the computer will restart.',
    'Switch user': 'Your apps stay open while another user signs in.',
}


def confirm_box(title):
    """The "Shut down now?" / "Log off now?" confirmation box in the shell's dark / light look,
    styled through nfua_common.qt.dialogs (clean vector icon, no stock button icons, generous spacing)."""
    from nfua_common.qt import dialogs, mode as qmode
    m = LOOK['mode'] if LOOK else theme.mode('shell')
    app = QApplication.instance()
    if app is not None:
        dialogs.apply_dialog_polish(app, dark=(m == 'dark'))
    box = QMessageBox(QMessageBox.Icon.Question, title, '%s now?' % title,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    if title in _CONFIRM_INFO:
        box.setInformativeText(_CONFIRM_INFO[title])
    box.setObjectName('confirm')
    box.setEscapeButton(QMessageBox.StandardButton.No)
    box.setDefaultButton(QMessageBox.StandardButton.Yes)
    box.setPalette(qmode.palette('shell', m))
    font = QFont(fonts.family(FONT_ROLE)); font.setPixelSize(FONT_PX)
    box.setFont(font)
    for btn in box.buttons():
        btn.setIcon(QIcon())
    if app is None:
        box.setStyleSheet(dialogs.dialog_qss(dark=(m == 'dark')))
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    return box


def search_icon():
    """Classic search glyph: small blue magnifier, 15 x 13 device px (concept), drawn in device pixels."""
    n = 2 * ICON_SMALL
    pm = QPixmap(n, n); pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
    ring, handle = QColor(L['ring']), QColor(L['glyph_handle'])
    cx, cy = n / 2 + 2.5, n / 2 - 1.5
    p.setPen(QPen(ring, 2.2)); p.drawEllipse(QPointF(cx, cy), 4.4, 4.4)
    pen = QPen(handle, 2.6); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen); p.drawLine(QPointF(cx - 3.6, cy + 3.6), QPointF(cx - 7.2, cy + 7.2)); p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def menu_qss():
    """The right pane's menus and every context menu: follow the shell mode."""
    r = R
    return """
QMenu { background: %s; border: 1px solid %s; padding: 1px; color: %s; }
QMenu::item { padding: 1px %dpx 1px %dpx; border: 1px solid transparent; }
QMenu::item:selected { background: %s; border: 1px solid %s; color: %s; }
QMenu::item:disabled { color: %s; }
QMenu::separator { height: 1px; background: %s; margin: %dpx %dpx; }
QMenu::icon { padding-left: %dpx; }
""" % (r['menu_bg'], r['menu_border'], r['menu_text'], S(26), S(6), r['menu_sel'], r['menu_selb'], r['menu_text'],
       r['menu_dis'], r['menu_sep'], S(3), S(4), S(4))


def menu_qss_left():
    """Right-click menus of the left pane: the dark pane's own colours (2026-11-19); with the white pane
    they stay the shell-mode menus they always were."""
    if LEFT_THEME != 'dark':
        return menu_qss()
    l = L
    return """
QMenu { background: %s; border: 1px solid %s; padding: 1px; color: %s; }
QMenu::item { padding: 1px %dpx 1px %dpx; border: 1px solid transparent; }
QMenu::item:selected { background: %s; border: 1px solid %s; color: %s; }
QMenu::item:disabled { color: %s; }
QMenu::separator { height: 1px; background: %s; margin: %dpx %dpx; }
QMenu::icon { padding-left: %dpx; }
QMenu::right-arrow { image: url(%s); width: %dpx; height: %dpx; }
""" % (l['bg'], l['menu_border'], l['text'], S(26), S(6), l['sel'], l['selb'], l['text'],
       l['menu_dis'], l['menu_sep'], S(3), S(4), S(4),
       arrow_svg('right-darkpane.svg', '6,4 11,8 6,12', l['arrow']), S(10), S(10))


def menu_qss_big():
    """Program flyouts open from the left pane and match it (white, or dark gray),
    with rows as tall as the first page (26 px icon + 4 px above/below + border)."""
    l = L
    if LIGHT:
        return """
QMenu { background: %s; border: 1px solid %s; padding: 2px; color: %s; }
QMenu::item { padding: %dpx %dpx %dpx %dpx; border: 1px solid transparent; border-radius: 3px; color: %s; }
QMenu::item:selected { color: %s; border: 1px solid %s;
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 %s, stop:1 %s); }
QMenu::item:disabled { color: %s; }
QMenu::separator { height: 1px; background: %s; margin: %dpx %dpx; }
QMenu::icon { padding-left: %dpx; }
QMenu::right-arrow { image: url(%s); width: %dpx; height: %dpx; }
""" % (l['bg'], l['menu_border'], l['text'], S(4), S(30), S(4), S(6), l['text'], l['text'], l['hl_border'],
       l['hl_top'], l['hl_bottom'], l['menu_dis'], l['menu_sep'], S(3), S(4), S(4),
       arrow_svg('right-dark.svg', '6,4 11,8 6,12', l['arrow']), S(10), S(10))
    return """
QMenu { background: %s; border: 1px solid %s; padding: 1px; color: %s; }
QMenu::item { padding: %dpx %dpx %dpx %dpx; border: 1px solid transparent; }
QMenu::item:selected { background: %s; border: 1px solid %s; color: %s; }
QMenu::item:disabled { color: %s; }
QMenu::separator { height: 1px; background: %s; margin: %dpx %dpx; }
QMenu::icon { padding-left: %dpx; }
QMenu::right-arrow { image: url(%s); width: %dpx; height: %dpx; }
""" % (l['bg'], l['menu_border'], l['text'], S(4), S(30), S(4), S(6), l['sel'], l['selb'], l['text'],
       l['menu_dis'], l['menu_sep'], S(3), S(4), S(4),
       arrow_svg('right-pane-%s.svg' % LEFT_THEME, '6,4 11,8 6,12', l['arrow']), S(10), S(10))


def tree_qss():
    l = L
    names = {'light': ('up-light.svg', 'down-light.svg'), 'black': ('up-black.svg', 'down-black.svg'),
             'dark': ('up-darkpane.svg', 'down-darkpane.svg')}[LEFT_THEME]
    up = arrow_svg(names[0], '8,5 12,10 4,10', l['sb_arrow'])
    down = arrow_svg(names[1], '4,6 12,6 8,11', l['sb_arrow'])
    sb, mh, ar = S(17), S(24), S(12)
    if LIGHT:
        item = f"""
QTreeWidget::item {{ border: 1px solid transparent; border-radius: 3px; color: {l['text']}; padding-left: 1px; }}
QTreeWidget::item:selected {{ color: {l['text']}; border: 1px solid {l['hl_border']};
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {l['hl_top']}, stop:1 {l['hl_bottom']}); }}"""
    else:
        item = f"""
QTreeWidget::item {{ border: 1px solid transparent; color: {l['text']}; padding-left: 1px; }}
QTreeWidget::item:selected {{ background: {l['sel']}; border: 1px solid {l['selb']}; color: {l['text']}; }}"""
    return f"""
QTreeWidget {{ background: transparent; border: none; outline: 0; color: {l['text']}; }}{item}
QTreeWidget::branch {{ background: transparent; }}
QScrollBar:vertical {{ width: {sb}px; background: {l['track']}; border: none; margin: {sb}px 0 {sb}px 0; }}
QScrollBar::handle:vertical {{ background: {l['handle']}; min-height: {mh}px; border: 1px solid {l['sb_border']}; }}
QScrollBar::handle:vertical:hover {{ background: {l['handle_hi']}; }}
QScrollBar::sub-line:vertical {{ height: {sb}px; background: {l['button']}; border: 1px solid {l['sb_border']};
    subcontrol-position: top; subcontrol-origin: margin; }}
QScrollBar::add-line:vertical {{ height: {sb}px; background: {l['button']}; border: 1px solid {l['sb_border']};
    subcontrol-position: bottom; subcontrol-origin: margin; }}
QScrollBar::up-arrow:vertical {{ image: url({up}); width: {ar}px; height: {ar}px; }}
QScrollBar::down-arrow:vertical {{ image: url({down}); width: {ar}px; height: {ar}px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
"""


def search_qss():   # border drawn by the menu: 1 device px like the concept
    return """
QLineEdit { border: none; padding: 0 %dpx 6px; background: %s; color: %s;
    selection-background-color: #3399ff; }
""" % (4, L['field'], L['field_text'])


TASKBAR_BIN = app_command('nfua-taskbar') or ''

# ---- Search (the nfua-search app): the search box asks its service (searchd) for apps,
# settings and files.  Without the service the box works as before (programs only).
def _searchd_sock():
    """The search service's socket: $NFUA_SEARCH_SOCKET, else the new name when
    that file is there, else the name Search still uses (it moves with Search's own rename)."""
    e = os.environ.get('NFUA_SEARCH_SOCKET')
    if e:
        return e
    rt = os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
    try:
        from nfua_common import apps as _apps
        names = _apps.names('nfua-search', 'command')
    except Exception:
        names = ['nfua-search']
    cands = [os.path.join(rt, '%s-%d.sock' % (n, os.getuid())) for n in names]
    return next((c for c in cands if os.path.exists(c)), cands[0])


SEARCH_BIN = app_command('nfua-search') or ''
SEARCH_WAIT_MS = 150          # no answer from searchd after this long: show the old program list


class SearchLink(QObject):
    """Asynchronous connection to searchd.  ask() -> False when the service is not there."""

    def __init__(self, parent, on_results):
        super().__init__(parent)
        self.on_results = on_results
        self.sock = None
        self.buf = b''
        self.next_id = 0
        self.wanted = 0
        self.down_until = 0.0
        try:
            from PyQt6.QtNetwork import QLocalSocket
            self.QLocalSocket = QLocalSocket
        except ImportError:
            self.QLocalSocket = None

    def _connected(self):
        Q = self.QLocalSocket
        if Q is None:
            return False
        if self.sock is not None and self.sock.state() == Q.LocalSocketState.ConnectedState:
            return True
        if time.monotonic() < self.down_until or not os.path.exists(_searchd_sock()):
            return False
        if self.sock is None:
            self.sock = Q(self)
            self.sock.readyRead.connect(self._read)
        self.sock.abort()
        self.buf = b''
        self.sock.connectToServer(_searchd_sock())
        if self.sock.waitForConnected(60):
            return True
        self.down_until = time.monotonic() + 3.0
        return False

    def send(self, obj):
        if not self._connected():
            return False
        self.sock.write(json.dumps(obj, ensure_ascii=False).encode('utf-8') + b'\n')
        self.sock.flush()
        return True

    def ask(self, q):
        self.next_id += 1
        self.wanted = self.next_id
        return self.send({'op': 'search', 'id': self.next_id, 'q': q, 'flat': True, 'limit': 40,
                          'types': ['app', 'setting', 'file', 'folder']})

    def opened(self, key, name, q):
        if key and not DRYRUN:
            self.send({'op': 'opened', 'key': key, 'name': name, 'q': q})

    def _read(self):
        self.buf += bytes(self.sock.readAll())
        while b'\n' in self.buf:
            line, self.buf = self.buf.split(b'\n', 1)
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get('id') == self.wanted and 'q' in r and r.get('ok', True):
                self.on_results(r['q'], r.get('items') or [])


def desktop_dir():
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation) or os.path.join(HOME, 'Desktop')


def taskbar_available():
    """Is the user's own Xfce taskbar (nfua-taskbar) what this session uses?"""
    return 'XFCE' in os.environ.get('XDG_CURRENT_DESKTOP', '').upper() and bool(TASKBAR_BIN) and os.path.exists(TASKBAR_BIN)


def taskbar_pinned(app):
    """Is this launcher among the taskbar's pins (its config.json, tasks.pinned)?"""
    try:
        with open(other_config('taskbar'), encoding='utf-8') as f:
            data = json.load(f)
        pins = data.get('tasks', {}).get('pinned') if isinstance(data, dict) else None
    except (OSError, ValueError, AttributeError, TypeError):
        pins = None
    if not isinstance(pins, list):                       # never changed or malformed: the taskbar's built-in pins
        pins = ['nfua-explorer', 'firefox', 'nfua-install', 'nfua-settings']
    if app['file'] in pins:
        return True
    # either name of a renamed launcher counts (the taskbar maps its own pins on its own schedule)
    names = [n[:-8] if n.endswith('.desktop') else n for n in launcher_variants(os.path.basename(app['file']))]
    return any(n in pins for n in names)


class Row(QPushButton):
    """Flat text row: optional leading arrow (All Programs/Back), submenu arrow, frame (Shut Down)."""

    def __init__(self, text, parent, *, pane='right', lead=None, sub=None, framed=False, pad=None, arrow_only=False,
                 hover=None):
        super().__init__(text, parent)
        self.pane, self.lead, self.sub, self.framed, self.arrow_only = pane, lead, sub, framed, arrow_only
        self.pad = S(8) if pad is None else pad
        self.hover = hover          # called after the pointer rests on the row (All Programs)
        self.hot = False
        self.menu_open = False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(HOVER_MS)
        self.timer.timeout.connect(self.rested)
        self.armed = True           # hover action fires once per visit; re-armed when the pointer leaves

    def rested(self):
        if self.hover:
            if self.armed and self.isVisible() and self.rect().contains(self.mapFromGlobal(QCursor.pos())):
                # one switch per visit: Qt can deliver a late Enter after a flyout closes, which
                # would flip All Programs <-> Back straight back again
                self.armed = False
                self.hover()
        else:
            self.open_sub()

    def enterEvent(self, ev):
        self.hot = True; self.update()
        if self.pane == 'left':     # only one highlight in the left pane: drop the list's hovered row
            tree = getattr(self.window(), 'tree', None)
            if tree is not None:
                tree.setCurrentItem(None)
        if self.hover or (self.sub and not self.arrow_only):
            self.timer.start()

    def hover_now(self):
        """Act as if the pointer just entered (used when a closing flyout swallowed the Enter)."""
        if self.isVisible() and self.rect().contains(self.mapFromGlobal(QCursor.pos())) and not self.timer.isActive():
            self.enterEvent(None)

    def leaveEvent(self, ev):
        self.hot = False; self.timer.stop(); self.update()
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self.armed = True       # really left (not just a popup grabbing the mouse)

    def open_sub(self):
        if not self.sub or self.menu_open or not self.isVisible():
            return
        menu = self.sub()
        menu.owner = self
        self.menu_open = True; self.update()
        if getattr(menu, 'hooked_row', None) is not self:
            if getattr(menu, 'hooked_row', None) is not None:
                menu.aboutToHide.disconnect()
            menu.aboutToHide.connect(self._sub_closed)
            if menu.transient:
                menu.aboutToHide.connect(menu.deleteLater)
            menu.hooked_row = self
        menu.popup(self.mapToGlobal(QPoint(self.width(), 0)))

    def _sub_closed(self):
        self.menu_open = False
        self.hot = self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        r = self.rect().adjusted(0, 0, -1, -1)
        active = self.hot or self.menu_open
        left = self.pane == 'left'
        rc = R
        if left and not LIGHT:
            if active:
                p.fillRect(r, QColor(L['sel'])); p.setPen(QColor(L['selb'])); p.drawRect(r)
        elif left:
            if active:   # classic light-blue rounded highlight
                g = QLinearGradient(0, 0, 0, self.height())
                g.setColorAt(0, QColor(L['hl_top'])); g.setColorAt(1, QColor(L['hl_bottom']))
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setBrush(g); p.setPen(QColor(L['hl_border']))
                p.drawRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        elif self.framed:   # concept: dark outline at device 1 / w-1, light rim inside, glass gradient
            w, h = self.width(), self.height()
            x0, x1 = 0.75, w - (0.75 if not self.arrow_only else 0.75)
            y0, y1 = 0.75, h - 0.75
            g = QLinearGradient(0, y0, 0, y1)
            for at, v in (rc['btn_hot'] if active else rc['btn']):
                g.setColorAt(at, QColor(v, v, v))
            p.fillRect(QRectF(x0, y0, x1 - x0, y1 - y0), g)
            side = QColor(rc['btn_side_hot'] if active else rc['btn_side'])
            vline(p, x0 + 0.5, y0, y1, side)
            vline(p, x1 - 0.5, y0, y1, side)
            hline(p, x0, x1, y0 + 0.5, QColor(rc['btn_top_hot'] if active else rc['btn_top']))
            hline(p, x0, x1, y1 - 0.5, QColor(rc['btn_bottom']))
            box(p, x0, y0, x1, y1, QColor(rc['btn_box']))
        else:
            if active:
                p.fillRect(r, QColor(rc['hot']))
                p.setPen(QColor(rc['hot_border'])); p.drawRect(r)
        cy = self.height() / 2
        fg = QColor(L['text'] if left else rc['text'])
        if self.arrow_only:
            triangle(p, 9, cy, 'right', QColor(rc['small_arrow']), size=2.25)   # concept: 5 x 9 device px at device x 762
        else:
            if self.lead:
                triangle(p, S(7), cy, self.lead, QColor(L['arrow']) if left else fg, size=5)
            p.setPen(fg); p.setFont(self.font())
            p.drawText(self.rect().adjusted(self.pad, 0, -(S(14) if self.sub else S(2)), -1), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       self.text())
            if self.sub:
                triangle(p, self.width() - S(12), cy, 'right', fg)
        p.end()


class SubMenu(QMenu):
    """Cascading menu that closes when the pointer moves onto another row of the start menu."""

    _big_style = None

    def __init__(self, start, transient=True, sticky=False, big=False, left=False):
        super().__init__(start)
        self.start = start
        self.owner = None               # Row that opened it
        self.owner_item = None          # ...or list item that opened it
        self.sticky = sticky            # context menus stay until dismissed
        self.transient = transient      # rebuilt on every open -> delete after use
        self.big = big
        self.reorder_item = None        # All Programs folder whose programs can be dragged into order
        self.drag_act = None
        self.drag_pos = None
        self.dragging = False
        self.line = None
        self.setFont(start.font())
        if big:
            if SubMenu._big_style is None:
                SubMenu._big_style = BigMenuStyle('Fusion')
            self.setStyle(SubMenu._big_style)
        self.left = left                # a right-click menu of the left pane: the left pane's look
        self.setStyleSheet(self.qss())

    def qss(self):
        return MENU_QSS_BIG if self.big else MENU_QSS_LEFT if self.left else MENU_QSS

    # ---- drag to reorder the programs of a folder flyout (actions carry the app id as data)
    def reorder_actions(self):
        return [a for a in self.actions() if a.menu() is None and a.data()]

    def drop_index(self, pos):
        if pos.x() < -S(30) or pos.x() > self.width() + S(30):     # dragged out sideways -> cancel
            return None
        return sum(1 for a in self.reorder_actions() if pos.y() > self.actionGeometry(a).center().y())

    def show_line(self, idx):
        acts = self.reorder_actions()
        if idx is None or not acts:
            self.line and self.line.hide()
            return
        if self.line is None:
            self.line = QWidget(self)
            self.line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.line.setStyleSheet('background: %s;' % L['dragline'])
        r = self.actionGeometry(acts[idx]) if idx < len(acts) else self.actionGeometry(acts[-1])
        y = r.top() if idx < len(acts) else r.bottom() + 1
        self.line.setGeometry(r.left() + S(4), min(max(0, y - 1), self.height() - 2), r.width() - S(8), 2)
        self.line.show()
        self.line.raise_()

    def end_drag(self):
        act, dragging = self.drag_act, self.dragging
        self.drag_act, self.dragging = None, False
        if self.line is not None:
            self.line.hide()
        self.unsetCursor()
        return act, dragging

    def move_action(self, act, idx):
        acts = self.reorder_actions()
        old = acts.index(act)
        if idx > old:
            idx -= 1
        if idx == old:
            return
        rest = [a for a in acts if a is not act]
        self.removeAction(act)
        if idx < len(rest):
            self.insertAction(rest[idx], act)
        else:
            self.addAction(act)
        self.setActiveAction(act)
        self.start.save_folder_order(self.reorder_item, [a.data() for a in self.reorder_actions()])

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.drag_act is not None:
            act, dragging = self.end_drag()
            if dragging:
                idx = self.drop_index(ev.position().toPoint())
                if idx is not None:
                    self.move_action(act, idx)
                return                          # a drag never launches
        super().mouseReleaseEvent(ev)

    def keyPressEvent(self, ev):
        # Left closes a jump list / folder flyout of the list (Qt does that only for a menu's own
        # submenus); the row stays selected, the search box keeps the keys
        if ev.key() == Qt.Key.Key_Left and self.owner_item is not None:
            self.close()
            return
        super().keyPressEvent(ev)

    def add(self, text, fn, icon=None, tip=None):
        if len(text) > 52:
            text = text[:30] + '\u2026' + text[-20:]
        text = text.replace('&', '&&')
        act = self.addAction(icon, text, fn) if icon is not None else self.addAction(text, fn)
        if tip:
            act.setToolTip(tip)
        return act

    def mouseMoveEvent(self, ev):
        if self.drag_act is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            pos = ev.position().toPoint()
            if not self.dragging and (pos - self.drag_pos).manhattanLength() >= QApplication.startDragDistance():
                self.dragging = True
                self.setActiveAction(self.drag_act)            # keep the dragged program highlighted
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self.dragging:
                self.show_line(self.drop_index(pos))
                return                                          # no hover / no closing while dragging
        if _flyout_mouse_move(self, ev):
            return
        super().mouseMoveEvent(ev)

    def mousePressEvent(self, ev):
        if _flyout_mouse_press(self, ev):
            return
        self.end_drag()
        if ev.button() == Qt.MouseButton.LeftButton and self.reorder_item is not None:
            act = self.actionAt(ev.position().toPoint())
            if act is not None and act in self.reorder_actions():
                self.drag_act, self.drag_pos = act, ev.position().toPoint()
        super().mousePressEvent(ev)


def _flyout_mouse_move(flyout, ev):
    """Close transient flyout when the pointer moves onto another StartMenu Row or list item."""
    if getattr(flyout, 'sticky', False):
        return False
    gp = ev.globalPosition().toPoint()
    start = flyout.start
    if not flyout.geometry().contains(gp) and start.geometry().contains(gp):
        w = start.childAt(start.mapFromGlobal(gp))
        if isinstance(w, Row):
            if w is not getattr(flyout, 'owner', None):
                flyout.close()
                # the pointer is already on that row, so Qt may never send it an Enter event
                # (slow moves from Help onto Back were missed): hover it ourselves
                QTimer.singleShot(0, w.hover_now)
                return True
        elif w is not None and w is start.tree.viewport():
            oi = getattr(flyout, 'owner_item', None)
            if oi is None or start.tree.itemAt(w.mapFromGlobal(gp)) is not oi:
                flyout.close()
                QTimer.singleShot(0, start.sync_hover)
                return True
    return False


def _flyout_mouse_press(flyout, ev):
    """Handle clicks outside the flyout on its owning StartMenu Row or on the program list."""
    # A press on the program list while a flyout is open: Qt only closes the flyout and drops the
    # press (it isn't replayed while the start menu itself is a popup), so starting a drag or
    # clicking a row would need a second press. Close the flyouts and re-send the press instead.
    gp = ev.globalPosition().toPoint()
    start = flyout.start
    owner = getattr(flyout, 'owner', None)
    if (ev.button() == Qt.MouseButton.LeftButton and isinstance(owner, Row) and not flyout.geometry().contains(gp)
            and owner.isVisible() and owner.rect().contains(owner.mapFromGlobal(gp))):
        # a click on the row that opened this flyout (Control Panel: the hover list is open by the
        # time the click lands) runs the row itself, as in the classic menu (2026-11-16)
        flyout.close()
        QTimer.singleShot(0, owner.click)
        return True
    if not getattr(flyout, 'sticky', False) and not flyout.geometry().contains(gp) and start.isVisible():
        vp = start.tree.viewport()
        win = start.windowHandle()
        if win is not None and vp.isVisible() and vp.rect().contains(vp.mapFromGlobal(gp)):
            for _ in range(8):
                p = QApplication.activePopupWidget()
                if p is None or p is start:
                    break
                p.close()
            if ev.button() == Qt.MouseButton.RightButton:
                # a re-sent press makes no context-menu event: open the row's menu directly
                tree, at = start.tree, vp.mapFromGlobal(gp)
                QTimer.singleShot(0, lambda: start.context_menu(at, tree))
                return True
            QApplication.postEvent(win, QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(win.mapFromGlobal(gp)),
                                                    QPointF(gp), ev.button(), ev.buttons(), ev.modifiers()))
            return True
    return False


CP_ICON_PX = S(16)


class _FlyoutRow(QPushButton):
    """One Control Panel flyout entry: HiDPI icon + crisp single-line label on the menu surface."""

    def __init__(self, item, icon, flyout, idx, parent=None):
        super().__init__(item['name'], parent)
        self.item = item
        self.flyout = flyout
        self.idx = idx
        self.row_icon = icon
        self.active = False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.clicked.connect(self._activate)

    def _activate(self):
        self.flyout.close()
        self.flyout.start.start_app(self.item, False)

    def enterEvent(self, ev):
        self.flyout.set_active(self.idx)
        super().enterEvent(ev)

    def leaveEvent(self, ev):
        if self.flyout.active_idx == self.idx:
            self.flyout.set_active(-1)
        super().leaveEvent(ev)

    def mouseMoveEvent(self, ev):
        self.flyout.set_active(self.flyout._row_at_global(ev.globalPosition().toPoint()))
        super().mouseMoveEvent(ev)

    def paintEvent(self, _ev):
        p = QPainter(self)
        rc = R
        rect = self.rect()
        if self.active:
            p.fillRect(rect.adjusted(0, 0, -1, -1), QColor(rc['menu_sel']))
            p.setPen(QColor(rc['menu_selb']))
            p.drawRect(rect.adjusted(0, 0, -1, -1))
        else:
            p.fillRect(rect, QColor(rc['menu_bg']))
        ic_rect = QRect(S(6), (self.height() - CP_ICON_PX) // 2, CP_ICON_PX, CP_ICON_PX)
        if self.row_icon is not None and not self.row_icon.isNull():
            self.row_icon.paint(p, ic_rect)
        tx = ic_rect.right() + S(8)
        tr = rect.adjusted(tx, 0, -S(8), -1)
        p.setFont(self.font())
        p.setPen(QColor(rc['menu_text']))
        elided = QFontMetrics(self.font()).elidedText(self.item['name'], Qt.TextElideMode.ElideRight, max(10, tr.width()))
        p.drawText(tr, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextSingleLine, elided)
        p.end()


class ControlPanelFlyout(QWidget):
    """Multi-column / scrollable Control Panel flyout clamped to <= 85% of work-area height,
    matching Start Menu's dark (#232323) / light (#ffffff) surface with crisp HiDPI icons."""

    aboutToHide = pyqtSignal()

    def __init__(self, start, entries=None):
        super().__init__(start, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.start = start
        self.owner = None
        self.owner_item = None
        self.hooked_row = None
        self.transient = False
        self.sticky = False
        self.setMouseTracking(True)
        self.setFont(start.font())
        self._entries = list(entries) if entries is not None else load_control_panel()
        self._rows = []
        self.active_idx = -1
        self._cols = 1
        self._rows_per_col = 0
        self._col_w = S(210)
        self._col_gap = S(5)
        self._pad = S(4)
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setMouseTracking(True)
        self._container = QWidget()
        self._container.setMouseTracking(True)
        self._grid = QGridLayout(self._container)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(self._col_gap)
        self._grid.setVerticalSpacing(0)
        self._scroll.setWidget(self._container)
        self._built_key = None
        self.layout_for(start.screen() or QGuiApplication.primaryScreen())

    def _scroll_qss(self):
        rc = R
        dark = (LOOK['mode'] != 'light') if LOOK else (theme.mode('shell') != 'light')
        track = rc['menu_bg']
        handle = '#4f4f4f' if dark else '#cdcdcd'
        handle_hi = '#6b6b6b' if dark else '#a6a6a6'
        sb = S(8)
        return (
            'QScrollArea, QWidget#cp_container { background: %s; border: none; }'
            'QScrollBar:vertical { width: %dpx; background: %s; border: none; margin: 0; }'
            'QScrollBar::handle:vertical { background: %s; min-height: %dpx; border-radius: %dpx; }'
            'QScrollBar::handle:vertical:hover { background: %s; }'
            'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }'
            'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }'
        ) % (track, sb, track, handle, S(24), max(2, sb // 2), handle_hi)

    def set_active(self, idx):
        if self.active_idx == idx:
            return
        old = self.active_idx
        self.active_idx = idx
        for i in (old, idx):
            if 0 <= i < len(self._rows):
                r = self._rows[i]
                r.active = (i == idx)
                r.update()

    def restyle(self):
        self._built_key = None
        self.layout_for(self.screen() or self.start.screen() or QGuiApplication.primaryScreen())
        self.update()

    def layout_for(self, scr):
        scr = scr or QGuiApplication.primaryScreen()
        dpr = (scr.devicePixelRatio() if scr else 1.0) or 1.0
        mode = LOOK['mode'] if LOOK else theme.mode('shell')
        dark = (mode != 'light')
        wa = work_area_rect(scr)
        max_h = max(S(160), int(wa.height() * 0.85))
        key = (round(dpr * 100), mode, max_h, wa.width(), len(self._entries))
        if self._built_key == key:
            return
        self._built_key = key

        self._container.setObjectName('cp_container')
        self._scroll.setStyleSheet(self._scroll_qss())
        for r in self._rows:
            self._grid.removeWidget(r)
            r.deleteLater()
        self._rows.clear()
        self.active_idx = -1

        row_h = max(S(24), FONT_PX + S(10), CP_ICON_PX + S(6))
        border = 1
        frame_v = 2 * (border + self._pad)
        frame_h = 2 * (border + self._pad)
        n = len(self._entries)
        if n == 0:
            cols, rpc = 1, 1
        elif n * row_h + frame_v <= max_h:
            cols, rpc = 1, n
        else:
            cols, rpc = 2, math.ceil(n / 2)
        self._cols, self._rows_per_col = cols, rpc

        fm = QFontMetrics(self.font())
        text_pad = S(6) + CP_ICON_PX + S(8) + S(12)
        max_item_w = max((fm.horizontalAdvance(e['name']) + text_pad for e in self._entries), default=S(180))
        avail_side = wa.width() - W - frame_h - (cols - 1) * self._col_gap - S(20)
        col_cap = max(S(160), avail_side // cols) if avail_side >= S(320) else S(250)
        col_w = max(S(160), min(max_item_w, max(S(210), col_cap)))
        self._col_w = col_w

        content_h = rpc * row_h
        need_scroll = (content_h + frame_v) > max_h
        self._scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if need_scroll else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        sb_w = S(10) if need_scroll else 0
        win_w = cols * col_w + max(0, cols - 1) * self._col_gap + frame_h + sb_w
        win_h = max_h if need_scroll else (content_h + frame_v)

        for idx, item in enumerate(self._entries):
            ic = cp_flyout_icon(item['icon'], CP_ICON_PX, dark, scr=scr, bg_hex=R['menu_bg'])
            row_w = _FlyoutRow(item, ic, self, idx, self._container)
            row_w.setFont(self.font())
            row_w.setFixedSize(col_w, row_h)
            c_idx = idx // rpc
            r_idx = idx % rpc
            self._grid.addWidget(row_w, r_idx, c_idx)
            self._rows.append(row_w)

        if n == 0:
            empty = QPushButton('(Empty)', self._container)
            empty.setEnabled(False)
            empty.setFlat(True)
            empty.setFixedSize(col_w, row_h)
            self._grid.addWidget(empty, 0, 0)
            self._rows.append(empty)

        self._container.setFixedSize(cols * col_w + max(0, cols - 1) * self._col_gap, content_h)
        self._scroll.setGeometry(border + self._pad, border + self._pad, win_w - frame_h, win_h - frame_v)
        self.setFixedSize(win_w, win_h)

    def popup(self, pos):
        scr = QGuiApplication.screenAt(pos) or self.start.screen() or QGuiApplication.primaryScreen()
        self.layout_for(scr)
        wa = work_area_rect(scr)
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        if x + w > wa.right() + 1:
            left_x = self.start.geometry().left() - w
            x = left_x if left_x >= wa.left() else max(wa.left(), wa.right() + 1 - w)
        if x < wa.left():
            x = wa.left()
        if y + h > wa.bottom() + 1:
            y = max(wa.top(), wa.bottom() + 1 - h)
        if y < wa.top():
            y = wa.top()
        self.set_active(-1)
        self._scroll.verticalScrollBar().setValue(0)
        self.move(x, y)
        self.show()
        self.raise_()

    def hideEvent(self, ev):
        self.set_active(-1)
        self.aboutToHide.emit()
        super().hideEvent(ev)

    def paintEvent(self, _ev):
        p = QPainter(self)
        rc = R
        p.fillRect(self.rect(), QColor(rc['menu_bg']))
        p.setPen(QColor(rc['menu_border']))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        if self._cols == 2 and self._entries:
            div_x = 1 + self._pad + self._col_w + self._col_gap // 2
            p.setPen(QColor(rc['menu_sep']))
            p.drawLine(div_x, 1 + self._pad, div_x, self.height() - 2 - self._pad)
        p.end()

    def _row_at_global(self, gp):
        if not self.geometry().contains(gp):
            return -1
        vp = self._scroll.viewport()
        if not vp.rect().contains(vp.mapFromGlobal(gp)):
            return -1
        w = self._container.childAt(self._container.mapFromGlobal(gp))
        while w is not None and not isinstance(w, _FlyoutRow) and w is not self._container:
            w = w.parentWidget()
        return w.idx if isinstance(w, _FlyoutRow) else -1

    def mouseMoveEvent(self, ev):
        if _flyout_mouse_move(self, ev):
            return
        self.set_active(self._row_at_global(ev.globalPosition().toPoint()))
        super().mouseMoveEvent(ev)

    def mousePressEvent(self, ev):
        if _flyout_mouse_press(self, ev):
            return
        if not self.rect().contains(ev.position().toPoint()):
            self.close()
            return
        super().mousePressEvent(ev)

    def keyPressEvent(self, ev):
        k = ev.key()
        n = len(self._entries)
        if k == Qt.Key.Key_Escape:
            self.close()
            return
        if k == Qt.Key.Key_Left:
            if self.active_idx >= self._rows_per_col > 0:
                nxt = self.active_idx - self._rows_per_col
                self.set_active(nxt)
                self._scroll.ensureWidgetVisible(self._rows[nxt])
            else:
                self.close()
            return
        if not n:
            super().keyPressEvent(ev)
            return
        cur = self.active_idx
        if k == Qt.Key.Key_Down:
            nxt = 0 if cur < 0 else (cur + 1) % n
        elif k == Qt.Key.Key_Up:
            nxt = n - 1 if cur < 0 else (cur - 1) % n
        elif k == Qt.Key.Key_Right:
            if cur < 0:
                nxt = 0
            elif cur + self._rows_per_col < n:
                nxt = cur + self._rows_per_col
            else:
                return
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if 0 <= cur < n:
                self._rows[cur].click()
            return
        else:
            super().keyPressEvent(ev)
            return
        self.set_active(nxt)
        self._scroll.ensureWidgetVisible(self._rows[nxt])


class MenuStyle(QProxyStyle):
    """Fusion everywhere (same look regardless of the desktop's widget style), small menu icons."""
    icon_px = ICON_SMALL

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QStyle.PixelMetric.PM_SmallIconSize:
            return self.icon_px
        if metric == QStyle.PixelMetric.PM_FocusFrameHMargin and widget is not None \
                and (isinstance(widget, QTreeWidget) or isinstance(widget.parent(), QTreeWidget)):
            return 0     # item margin 1 instead of 3: icon/text where the concept has them
        return super().pixelMetric(metric, option, widget)

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_Menu_SubMenuPopupDelay:
            return HOVER_MS              # nested submenus inside flyouts open as fast as the rest
        return super().styleHint(hint, option, widget, returnData)


class BigMenuStyle(MenuStyle):
    """Program flyouts (All Programs folders, Steam games...) use the big list icons."""
    icon_px = ICON_BIG


class ArrowDelegate(QStyledItemDelegate):
    """Draws the submenu arrow on programs that have a jump list (Steam games, app actions)."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if index.data(HAS_SUB):
            painter.save()
            triangle(painter, option.rect.right() - S(11), option.rect.center().y() + 0.5, 'right', QColor(L['arrow']))
            painter.restore()


def vline(p, x, y0, y1, color):
    pen = QPen(color); pen.setWidth(0); pen.setCosmetic(True)
    p.setPen(pen); p.drawLine(QPointF(x, y0), QPointF(x, y1))


def box(p, x0, y0, x1, y1, color):
    hline(p, x0, x1, y0, color); hline(p, x0, x1, y1, color)
    vline(p, x0, y0, y1, color); vline(p, x1, y0, y1, color)


def hline(p, x0, x1, y, color):
    """A line exactly 1 device pixel thick (cosmetic pen) at logical y (use .25/.75 to pick the device row)."""
    pen = QPen(color); pen.setWidth(0); pen.setCosmetic(True)
    p.setPen(pen); p.drawLine(QPointF(x0, y), QPointF(x1, y))


class Separator(QWidget):
    def paintEvent(self, _ev):
        p = QPainter(self)
        hline(p, S(4), self.width() - S(5), 0.25, QColor(L['line']))   # concept device 372
        p.end()


SNIP_NAMES = ('nfua-snip', 'snip')   # the package's command (/usr/bin/nfua-snip), then this PC's ~/.local/bin/snip


def print_script():
    """The snipping tool the menu's Print key runs: $NFUA_STARTMENU_PRINT_SCRIPT, else the first of SNIP_NAMES
    installed (M3 W-FIX f: the package's nfua-snip before snip), else ~/.local/bin/snip as before."""
    own = os.environ.get('NFUA_STARTMENU_PRINT_SCRIPT')
    if own:
        return own
    for name in SNIP_NAMES:
        found = app_command(name)
        if found:
            return found
    return os.path.join(HOME, '.local/bin/snip')


class PrintKey(QObject):
    """Print while the menu (or one of its submenus) is open.

    The menu is a Qt popup, so it holds the X11 keyboard grab and the global
    Print shortcut never fires. Here the screen is frozen as it is (menu
    included), the popups close to free the grab, and the normal
    snipping tool (~/.local/bin/snip, also on the Print key) runs over the
    frozen picture.
    """
    SCRIPT = print_script()

    def __init__(self, menu):
        super().__init__(menu)
        self.menu = menu
        self.freeze = None
        self.proc = None

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Print \
                and not ev.isAutoRepeat() and self.menu.isVisible():
            self.shoot()
            return True
        return False

    def shoot(self):
        if self.freeze is not None:
            return
        scr = self.menu.screen() or QGuiApplication.primaryScreen()
        shot = scr.grabWindow(0)                    # whole screen, menu included
        app = QApplication.instance()
        while app.activePopupWidget() is not None:  # submenus, then the menu itself
            app.activePopupWidget().close()
        print('PRINT', shot.width(), shot.height(), flush=True) if DRYRUN else None
        if DRYRUN and not os.environ.get('NFUA_STARTMENU_PRINT_SCRIPT'):
            return
        # fullscreen (above the panel) but not keep-above, so snip's overlay goes over it
        f = QWidget(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                    | Qt.WindowType.NoDropShadowWindowHint)
        f.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        f.setAutoFillBackground(False)
        origin = scr.geometry().topLeft()

        def paint(_e, f=f):
            # 1:1 at the real screen position: KWin may keep the window off the
            # panel, and stretching the shot into a shorter window doubled the taskbar
            QPainter(f).drawPixmap(origin - f.mapToGlobal(QPoint(0, 0)), shot)
        f.paintEvent = paint
        f.setGeometry(scr.geometry())
        f.showFullScreen()
        self.freeze = f
        QTimer.singleShot(120, self.start_snip)     # let the frozen picture reach the screen
        QTimer.singleShot(60000, self.unfreeze)     # never leave it up

    def start_snip(self):
        # snip grabs the screen (our frozen frame) at start and touches
        # SNIP_READY_FILE once its own overlay is painted on top; it then
        # stays alive as clipboard owner, so its exit can't be the signal.
        self.ready = os.path.join(os.environ.get('XDG_RUNTIME_DIR') or '/tmp',
                                  f'nfua-startmenu-snip-ready-{os.getpid()}')
        try:
            os.remove(self.ready)
        except OSError:
            pass
        try:
            self.proc = subprocess.Popen([self.SCRIPT], start_new_session=True,
                                         env=dict(os.environ, SNIP_READY_FILE=self.ready),
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            print('screenshot failed:', e, file=sys.stderr)
            self.unfreeze()
            return
        reap_later(self.proc)           # snip outlives the freeze (clipboard owner)
        self.poll()

    def poll(self):
        if self.freeze is None:
            return
        if self.proc.poll() is not None or os.path.exists(self.ready):
            self.unfreeze()
            return
        QTimer.singleShot(50, self.poll)

    def unfreeze(self):
        try:
            os.remove(self.ready)
        except (OSError, AttributeError):
            pass
        if self.freeze is not None:
            self.freeze.close()
            self.freeze = None


class PinDrag(QObject):
    """Drag-to-reorder for the first page (classic behaviour): drag a pinned program up/down to move
    it, or drag a recent program into the pinned area to pin it there. A plain click still launches."""

    def __init__(self, menu, tree):
        super().__init__(menu)
        self.menu, self.tree = menu, tree
        self.press_item = None
        self.press_pos = None
        self.dragging = False
        self.eat_release = False
        self.line = QWidget(tree.viewport())
        self.line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.line.setStyleSheet('background: %s;' % L['dragline'])
        self.line.hide()
        tree.viewport().installEventFilter(self)

    def draggable(self, item, data):
        return bool(data) and data[0] == 'app'

    def rows(self):
        """The rows a drop can land between (here: the pinned programs)."""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            d = it.data(0, Qt.ItemDataRole.UserRole)
            if d and d[0] == 'app' and d[1]['id'] in self.menu.conf['pinned']:
                out.append(it)
        return out

    def drop_index(self, pos):
        """Insertion index among the pinned rows for a pointer at viewport pos, or None (not in the pinned area)."""
        pins = self.rows()
        if not pins:
            return 0
        last = self.tree.visualItemRect(pins[-1])
        if pos.y() > last.bottom() + ROW_HOME // 2:
            return None
        n = 0
        for it in pins:
            if pos.y() > self.tree.visualItemRect(it).center().y():
                n += 1
        return n

    def show_line(self, idx):
        pins = self.rows()
        if idx is None:
            self.line.hide()
            return
        if pins and idx < len(pins):
            y = self.tree.visualItemRect(pins[idx]).top()
        elif pins:
            y = self.tree.visualItemRect(pins[-1]).bottom() + 1
        else:
            y = 0
        vp = self.tree.viewport()
        self.line.setGeometry(S(4), min(max(0, y - 1), vp.height() - 2), vp.width() - S(8), 2)
        self.line.show()
        self.line.raise_()

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
            it = self.tree.itemAt(ev.position().toPoint())
            d = it.data(0, Qt.ItemDataRole.UserRole) if it else None
            self.press_item = it if self.draggable(it, d) else None
            self.press_pos = ev.position().toPoint()
            self.dragging = False
            return False
        if t == QEvent.Type.MouseMove and self.press_item is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            pos = ev.position().toPoint()
            if not self.dragging and (pos - self.press_pos).manhattanLength() >= QApplication.startDragDistance():
                self.dragging = True
                self.tree.setCurrentItem(self.press_item)      # keep the dragged row highlighted
                self.tree.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            if self.dragging:
                self.menu.sub_timer.stop()                     # no flyouts while dragging
                self.show_line(self.drop_index(pos))
                return True
            return False
        if t == QEvent.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton:
            if self.dragging or self.eat_release:
                self.eat_release = False
                if self.dragging:
                    self.finish(self.drop_index(ev.position().toPoint()))
                return True                     # no click -> no launch / no flyout
            self.press_item = None
        return False

    def cancel(self):
        """The list is about to be rebuilt: forget the press (its row is deleted). A drag in progress
        ends without a drop, and its button release must not count as a click."""
        self.eat_release = self.dragging
        self.finish(None)

    def finish(self, idx):
        item, self.press_item, self.dragging = self.press_item, None, False
        self.line.hide()
        self.tree.viewport().unsetCursor()
        if item is None or idx is None or sip.isdeleted(item):
            return
        self.drop(item, idx)

    def drop(self, item, idx):
        app_id = item.data(0, Qt.ItemDataRole.UserRole)[1]['id']
        visible = [it.data(0, Qt.ItemDataRole.UserRole)[1]['id'] for it in self.rows()]
        if app_id in visible:
            old = visible.index(app_id)
            visible.pop(old)
            if idx > old:
                idx -= 1
        visible.insert(min(idx, len(visible)), app_id)
        others = [i for i in self.menu.conf['pinned'] if i not in visible]   # pins not shown (not installed)
        new = visible + others
        if new != self.menu.conf['pinned']:
            self.menu.conf['pinned'] = new
            save_conf(self.menu.conf)
            QTimer.singleShot(0, self.menu.build_home)


def merge_order(keys, saved):
    """Indices of `keys` in the user's saved order. Keys that aren't saved (new categories or
    programs) stay next to the entry that precedes them in the default order."""
    pos = {k: i for i, k in enumerate(saved)}
    order = sorted((i for i, k in enumerate(keys) if k in pos), key=lambda i: pos[keys[i]])
    for i, k in enumerate(keys):
        if k not in pos:
            prev = next((j for j in range(i - 1, -1, -1) if j in order), None)
            order.insert(order.index(prev) + 1 if prev is not None else 0, i)
    return order


def row_key(item):
    """Stable id of an All Programs row for the saved order: 'folder:<key>' or 'app:<desktop id>'."""
    kind, val = item.data(0, Qt.ItemDataRole.UserRole)
    return 'folder:' + val if kind == 'folder' else 'app:' + val['id']


class AllDrag(PinDrag):
    """Drag-to-reorder for the All Programs list (category folders and loose programs). The order is
    saved in config.json 'all_order'; a plain click still opens the folder / launches.
    Pinned-bottom folders (NFUA OS Links) stay locked at the bottom."""

    @staticmethod
    def _is_pinned_bottom(item):
        data = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        return bool(data) and data[0] == 'folder' and _is_pinned_bottom_folder(item.text(0))

    def draggable(self, item, data):
        return (bool(data) and data[0] in ('folder', 'app') and item.parent() is None
                and not self._is_pinned_bottom(item))

    def rows(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())
                if not self._is_pinned_bottom(self.tree.topLevelItem(i))]

    def drop_index(self, pos):
        vp = self.tree.viewport()
        if pos.x() < -S(30) or pos.x() > vp.width() + S(30):    # dragged out sideways -> cancel
            return None
        movable = self.rows()
        n = 0
        for it in movable:
            if pos.y() > self.tree.visualItemRect(it).center().y():
                n += 1
        return min(n, len(movable))

    def drop(self, item, idx):
        if self._is_pinned_bottom(item):
            return
        movable_count = len(self.rows())
        if movable_count <= 0:
            return
        old = self.tree.indexOfTopLevelItem(item)
        idx = max(0, min(idx, movable_count))
        if idx > old:
            idx -= 1
        idx = max(0, min(idx, movable_count - 1))
        if idx == old:
            return
        self.tree.takeTopLevelItem(old)
        self.tree.insertTopLevelItem(idx, item)
        self.tree.setCurrentItem(item)
        self.menu.conf['all_order'] = [row_key(it) for it in self.rows()]
        save_conf(self.menu.conf)


PINNED_BOTTOM_FOLDERS = frozenset({'nfua os links', 'посилання nfua os'})


def _is_pinned_bottom_folder(name):
    return isinstance(name, str) and name.strip().lower() in PINNED_BOTTOM_FOLDERS


def _is_duplicate_desktop_file(path, progs):
    """True when a Files search hit is a .desktop launcher duplicating an app already shown in
    Programs (R17: hides duplicate .desktop noise from standard app dirs, Desktop, or matching entries)."""
    if not path or not path.lower().endswith('.desktop'):
        return False
    if not progs:
        return False
    prog_files = {os.path.realpath(a['file']) for a, _ in progs if a.get('file')}
    prog_ids = set()
    prog_names = set()
    prog_execs = set()
    for a, _ in progs:
        aid = a.get('id') or ''
        if aid:
            for v in launcher_variants(aid):
                prog_ids.add(v.lower())
        if a.get('name'):
            prog_names.add(a['name'].strip().lower())
        if a.get('exec'):
            prog_execs.add(tuple(build_argv(a['exec'], a.get('terminal', False))))
    rp = os.path.realpath(path)
    if rp in prog_files:
        return True
    base = os.path.basename(path).lower()
    if base in prog_ids:
        return True
    # Check parsed Desktop Entry fields (Name / Exec) so Desktop shortcuts or differently-named copies match too
    de = (read_groups(path) or {}).get('Desktop Entry') or {}
    if de:
        nm = (de.get('Name') or '').strip().lower()
        if nm and nm in prog_names:
            return True
        ex = de.get('Exec') or ''
        if ex and tuple(build_argv(ex, de.get('Terminal', '').lower() == 'true')) in prog_execs:
            return True
    # Also check stem match for .desktop files in standard app dirs or Desktop
    parent = os.path.realpath(os.path.dirname(path))
    std_dirs = {os.path.realpath(d) for d in APP_DIRS + [OWN_LAUNCHERS, desktop_dir()] if d and os.path.isdir(d)}
    if parent in std_dirs and base[:-8] in prog_names:
        return True
    return False


class _LockBridge(QObject):
    """Marshals LockWatch callbacks from the watcher thread onto the Qt GUI thread."""
    locked = pyqtSignal(str)


class StartMenu(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.layout_mode = LAYOUT
        self.modern = None
        self.modern_show_recent = bool(current_settings()['modern_show_recent'])
        if self.layout_mode == 'modern':
            import modern_view
            mw, mh, mspec = modern_view.modern_size(_SIZES['size_preset'], work_width(), work_height(), HEIGHT_MIN)
            self.setFixedSize(mw, mh)
        else:
            self.setFixedSize(W, H)
        self.apps = load_apps()
        self.mode = 'home'
        self.expanded = set()
        font = QFont(fonts.family(FONT_ROLE))
        font.setPixelSize(mspec['font_px'] if self.layout_mode == 'modern' else FONT_PX)   # the shell's font for the role (2026-11-19)
        self.setFont(font)
        italic = QFont(font); italic.setItalic(True)

        # ---- left pane (classic) / trees (shared)
        lx, ly, lw, lh = LP
        qss = tree_qss()
        self.trees = {}
        for name, icon in (('home', ICON_BIG), ('all', ICON_LIST), ('search', ICON_LIST)):   # home: 25 px slot for 24 px icons = concept's icon/text x
            t = QTreeWidget(self)
            t.setStyleSheet(qss)
            t.setFont(font)
            t.setHeaderHidden(True)
            t.setIndentation(S(18))
            t.setRootIsDecorated(False)
            t.setExpandsOnDoubleClick(False)
            t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            t.setMouseTracking(True)
            t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            t.setAnimated(False)
            t.setUniformRowHeights(name != 'home')
            t.setIconSize(QSize(icon + 1, icon) if name == "home" else QSize(icon, icon))   # home: 25 x 24 slot, icons padded (home_icon)
            if name == 'home':
                t.setGeometry(*LIST)
            else:   # whole rows only, so the last one is never cut in half
                t.setGeometry(LIST[0], LIST[1], LIST[2], LIST[3] // ROW_LIST * ROW_LIST)
            t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            t.customContextMenuRequested.connect(self.context_menu)
            t.itemEntered.connect(self.hover_item)
            t.itemClicked.connect(self.activate)
            t.hide()
            self.trees[name] = t
        self.tree = self.trees['home']
        if self.layout_mode != 'modern':
            for k in ('home', 'all'):
                self.trees[k].setItemDelegate(ArrowDelegate(self.trees[k]))
        self.conf = load_conf()
        self.pin_drag = PinDrag(self, self.trees['home'])
        self.all_drag = AllDrag(self, self.trees['all'])
        self.sub_item = None
        self.sub_timer = QTimer(self); self.sub_timer.setSingleShot(True); self.sub_timer.setInterval(HOVER_MS)
        self.sub_timer.timeout.connect(self.open_item_sub)
        self.all_built = False
        self.cp_menu = None
        self.dirty = False
        self._search_desktop_misses = set()
        self.reload_timer = QTimer(self)
        self.reload_timer.setSingleShot(True)
        self.reload_timer.setInterval(500)
        self.reload_timer.timeout.connect(self._on_reload_timer)
        self.hidden_at = 0.0
        self.drag_mode = self.drag_over = False
        self.drag_t0 = 0.0
        self.drag_poll = QTimer(self); self.drag_poll.timeout.connect(self.poll_drag)
        self.refit = None           # main(): start again in place, opening, when the work area no longer fits H
        self.refit_hold = False     # the first open after such a start never starts again
        self.pins = {}
        self.lockwatch = None
        self._lock_bridge = _LockBridge(self)
        self._lock_bridge.locked.connect(self.on_session_lock, Qt.ConnectionType.QueuedConnection)
        self.setAcceptDrops(True)

        self.search = QLineEdit(self)
        self.search.setFont(font if self.layout_mode == 'modern' else italic)
        self.search.textChanged.connect(self.on_search)
        self.search.installEventFilter(self)
        self.italic, self.plain = italic, font
        self.slink = SearchLink(self, self.on_searchd)
        self.search_wait = QTimer(self); self.search_wait.setSingleShot(True); self.search_wait.setInterval(SEARCH_WAIT_MS)
        self.search_wait.timeout.connect(lambda: self.fill_local_search(self.search.text().strip().lower()))

        user = os.environ.get('USER', 'User')
        self.user = user
        self.power_key = current_settings()['power_button']     # Wave A: Shut down by default (was Restart)
        self.confirm = None             # the power confirmation while it is open (confirm_box)
        self.cp_items = None
        self.sep_ys = []

        if self.layout_mode == 'modern':
            import modern_view
            self.all_btn = None
            self.search_glyph = None
            self.shut = None
            self.shut_more = None
            cur_mode = LOOK['mode'] if LOOK else theme.mode('shell')
            self.modern = modern_view.ModernStartBody(
                self, _SIZES['size_preset'], cur_mode, accent_colour(), show_recent=self.modern_show_recent)
            self.modern.setGeometry(0, 0, self.width(), self.height())
            self.modern.show()
            self.build_home()
            self.use('home')
            return

        self.all_btn = Row('All Programs', self, pane='left', lead='right', pad=S(31), hover=self.hover_all)
        self.all_btn.setGeometry(LIST[0], ALLP_Y, LIST[2], ALLP_H)
        self.all_btn.clicked.connect(self.toggle_all)

        self.search.setStyleSheet(SEARCH_QSS)
        self.search.setPlaceholderText('Search programs and files')
        self.search_glyph = self.search.addAction(search_icon(), QLineEdit.ActionPosition.TrailingPosition)
        self.style_search()
        # concept: border at device x 21/560, y 811/866 (drawn in paintEvent), field inside it
        self.search.setGeometry(*SEARCH_IN)

        # ---- right pane
        loc = QStandardPaths.StandardLocation
        entries = [
            (user, lambda: self.open_dir(HOME), None),
            ('Documents', lambda: self.open_std(loc.DocumentsLocation), None),
            ('Pictures', lambda: self.open_std(loc.PicturesLocation), None),
            ('Downloads', lambda: self.open_std(loc.DownloadLocation), None),
            None,
            ('Recent Items', None, self.recent_menu),
            ('This PC', self.open_computer, None),
            None,
            ('Control Panel', lambda: self.go(CMD_CONTROL), self.control_menu),
            ('Settings', lambda: self.go(CMD_SETTINGS), None),
            ('Uninstall a program', lambda: self.go(CMD_PROGRAMS), None),   # was Programs and Features (user, 2026-11-19)
            ('Run...', lambda: self.go(CMD_RUN), None),
        ]
        self.sep_ys, y = [], S(6)
        n_rows = sum(1 for e in entries if e is not None)
        n_seps = sum(1 for e in entries if e is None)
        avail_right = max(n_rows * 20, BOTTOM_Y - S(6) - n_seps * 4 - 2)
        r_row = max(20, min(max(S(32), min(ROW_HOME, S(36))), avail_right // n_rows))
        for e in entries:
            if e is None:
                self.sep_ys.append(y + 1)
                y += 4                  # concept: 8-9 device px between groups
                continue
            label, fn, sub = e
            b = Row(label, self, sub=sub, pad=S(8) + 1)   # concept: text at device x 594
            b.setGeometry(RX, y, RW, r_row)
            b.clicked.connect(fn if fn else b.open_sub)
            if label == 'This PC':      # right-click -> Properties = Control Panel System page
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda pos, b=b: self.computer_menu(b, pos))
            y += r_row

        shut_w = max(85, RW - 66)
        self.shut = Row(POWER[self.power_key][0], self, framed=True, pad=11)
        self.shut.setGeometry(RX + 1, BOTTOM_Y + 1, shut_w, 29)    # concept: Shut Down button 2 device px into the right column, y 813-868
        self.shut.clicked.connect(lambda: self.power_do(self.power_key))
        self.shut_more = Row('', self, framed=True, sub=self.power_menu, arrow_only=True)
        self.shut_more.setGeometry(RX + shut_w, BOTTOM_Y + 1, 21, 29)  # arrow part
        self.shut_more.clicked.connect(self.shut_more.open_sub)
        self.build_home()
        self.use('home')

    # ------------------------------------------------------------ left pane content
    def add_app(self, parent, a, big):
        it = QTreeWidgetItem(parent, [a['name']])
        it.setIcon(0, home_icon(a['icon']) if big else fast_icon(a['icon'], ICON_LIST))
        it.setData(0, Qt.ItemDataRole.UserRole, ('app', a))
        it.setSizeHint(0, QSize(10, ROW_HOME if big else ROW_LIST))
        if big and self.has_sub(a):
            it.setData(0, HAS_SUB, True)
        return it

    def add_sep(self, tree):
        it = QTreeWidgetItem(tree)
        it.setFlags(Qt.ItemFlag.NoItemFlags)
        it.setSizeHint(0, QSize(10, 3))   # concept: 5 device px between pinned and recent rows, line in the middle
        tree.setItemWidget(it, 0, Separator())

    def use(self, name):
        """Switch the left pane (or Modern Grid stack) to one of the prebuilt views (instant)."""
        self.mode = name
        if self.modern is not None:
            self.tree = self.trees.get(name, self.trees['search'])
            self.modern.set_page(name)
            return
        for k, t in self.trees.items():
            t.setVisible(k == name)
        self.tree = self.trees[name]
        home = name == 'home'
        self.all_btn.setText('All Programs' if home else 'Back')
        self.all_btn.lead = 'right' if home else 'left'
        self.all_btn.update()

    def home_lists(self):
        use = load_usage()
        self.migrate_ids(use)
        self.pins = load_pins()
        pinned = [a for a in (self.apps.get(i) or self.pins.get(i) for i in self.conf['pinned']) if a][:HOME_MAX]
        room = HOME_MAX - len(pinned)
        hidden = set(self.conf['hidden'])
        rest = [a for a in self.apps.values() if a not in pinned and a['id'] not in hidden]
        recent = sorted((a for a in rest if use.get(a['id'])), key=lambda a: -use[a['id']])[:room]
        for i in MORE:
            a = self.apps.get(i)
            if a and a in rest and a not in recent and len(recent) < min(room, 4):
                recent.append(a)
        return pinned, recent

    # ------------------------------------------------------------ jump lists + right-click menu
    def sub_entries(self, a):
        """(child programs, desktop actions) shown in a program's arrow menu."""
        kids, ex = [], a['exec']
        if 'rungameid' not in ex and re.search(r'(^|/)steam(\s|$)', ex.split(' %')[0] + ' '):
            kids = [b for b in self.apps.values() if 'steam://rungameid/' in b['exec']]
        elif '--app-id=' not in ex and re.search(r'google-chrome|chromium', ex) and a['id'] in (
                'google-chrome.desktop', 'com.google.Chrome.desktop', 'chromium.desktop', 'chromium-browser.desktop'):
            kids = [b for b in self.apps.values() if '--app-id=' in b['exec'] and 'chrome' in b['exec']]
        seen, uniq = set(), []
        for b in sorted(kids, key=lambda b: b['name'].lower()):
            if b['name'] not in seen:
                seen.add(b['name']); uniq.append(b)
        return uniq, a['actions']

    def has_sub(self, a):
        kids, acts = self.sub_entries(a)
        return bool(kids or acts)

    def folder_menu(self, item):
        """Flyout for an All Programs folder, built from the folder's entries (nested folders cascade)."""
        m = SubMenu(self, big=True)
        m.reorder_item = item               # programs can be dragged into order (saved per folder)
        for i in range(item.childCount()):
            c = item.child(i)
            kind, val = c.data(0, Qt.ItemDataRole.UserRole)
            if kind == 'folder':
                sm = self.folder_menu(c)
                sm.setTitle(c.text(0).replace('&', '&&'))     # a literal & (not a mnemonic), like SubMenu.add
                sm.setIcon(fast_icon(c.data(0, ICON_KEY) or 'folder', ICON_BIG))
                m.addMenu(sm)
            else:
                m.add(val['name'], lambda a=val: self.start_app(a), fast_icon(val['icon'], ICON_BIG)).setData(val['id'])
        if m.isEmpty():
            m.addAction('(Empty)').setEnabled(False)
        return m

    def open_item_sub(self, force=False):
        item, tree = self.sub_item, self.tree
        if item is None or not self.isVisible() or tree.currentItem() is not item:
            return
        vp = tree.viewport()
        rect = tree.visualItemRect(item)
        if not force and not rect.contains(vp.mapFromGlobal(QCursor.pos())):
            return
        kind, a = item.data(0, Qt.ItemDataRole.UserRole)
        if kind == 'folder':
            m = self.folder_menu(item)
            m.owner_item = item
            m.aboutToHide.connect(m.deleteLater)
            m.popup(tree.mapToGlobal(QPoint(tree.width() + 1, vp.y() + rect.top() - 2)))
            return m
        kids, acts = self.sub_entries(a)
        m = SubMenu(self, big=True)
        for b in kids:
            m.add(b['name'], lambda b=b: self.start_app(b), fast_icon(b['icon'], ICON_BIG))
        if kids and acts:
            m.addSeparator()
        for name, ex, icon in acts:
            m.add(name, lambda ex=ex: self.start_app(action_app(a, ex), False),
                  fast_icon(icon or a['icon'], ICON_BIG))
        m.owner_item = item
        m.aboutToHide.connect(m.deleteLater)
        m.popup(vp.mapToGlobal(QPoint(vp.width() + 2, rect.top() - 2)))
        return m

    def open_sub_by_key(self):
        """Right arrow: the selected row's jump list (or All Programs folder) opens with its first entry
        selected, so Up / Down / Enter / Esc / Left work in it (Left closes it again: SubMenu).
        False when the row has none (the key then moves the search box's cursor as before)."""
        item = self.tree.currentItem()
        data = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        if not data or not (data[0] == 'folder' or item.data(0, HAS_SUB)):
            return False
        self.sub_timer.stop()
        self.sub_item = item
        m = self.open_item_sub(force=True)
        if m is None:
            return False
        first = next((a for a in m.actions() if a.isEnabled() and not a.isSeparator()), None)
        if first is not None:
            m.setActiveAction(first)
        return True

    def context_menu(self, pos, tree=None):
        tree = tree or self.sender()
        item = tree.itemAt(pos)
        data = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not data:
            return
        self.sub_timer.stop()
        tree.setCurrentItem(item)
        reorder = tree is self.trees['all'] and item.parent() is None and self.conf.get('all_order')
        if data[0] == 'folder':
            sorted_ = data[1] not in (self.conf.get('folder_order') or {})
            if not reorder and sorted_:
                return
            m = SubMenu(self, sticky=True, left=True)
            m.add('Open', lambda: self.activate(item))
            m.addSeparator()
            if not sorted_:
                m.add('Sort programs by name', lambda: self.sort_folder(item))
            if reorder:
                m.add('Reset to default order', self.reset_all_order)
            m.aboutToHide.connect(m.deleteLater)
            m.popup(tree.viewport().mapToGlobal(pos))
            return
        if data[0] in ('cmd', 'path'):
            m = SubMenu(self, sticky=True, left=True)
            m.add('Open', lambda: self.open_result(data[0], data[1]))
            if data[0] == 'path':
                m.addSeparator()
                m.add('Open file location', lambda: self.go(SHOW_ITEM(data[1]['path'])))
            m.aboutToHide.connect(m.deleteLater)
            m.popup(tree.viewport().mapToGlobal(pos))
            return
        if data[0] != 'app':
            return
        a = data[1]
        if self.modern is not None:
            m = self.build_modern_app_menu(a, folder_id=None)
            m.aboutToHide.connect(m.deleteLater)
            m.popup(tree.viewport().mapToGlobal(pos))
            return
        pinned = a['id'] in self.conf['pinned']
        m = SubMenu(self, sticky=True, left=True)
        m.add('Open', lambda: self.start_app(a))
        m.addSeparator()
        if pinned:
            m.add('Unpin from Start Menu', lambda: self.set_pinned(a, False))
        else:
            m.add('Pin to Start Menu', lambda: self.set_pinned(a, True))
        if a.get('file') and taskbar_available():        # the Xfce taskbar (nfua-taskbar)
            if taskbar_pinned(a):
                m.add('Unpin from taskbar', lambda: self.go([TASKBAR_BIN, '--unpin', a['file']]))
            else:
                m.add('Pin to taskbar', lambda: self.go([TASKBAR_BIN, '--pin', a['file']]))
        if tree is self.trees['home'] and not pinned:
            m.add('Remove from this list', lambda: self.hide_recent(a))
        if a.get('file') and os.path.isdir(desktop_dir()) \
                and not os.path.exists(os.path.join(desktop_dir(), os.path.basename(a['file']))):
            m.add('Send to Desktop (create shortcut)', lambda: self.send_to_desktop(a))
        m.addSeparator()
        m.add('Open file location', lambda: self.go(SHOW_ITEM(a['file'])))
        if reorder:
            m.addSeparator()
            m.add('Reset to default order', self.reset_all_order)
        m.aboutToHide.connect(m.deleteLater)
        m.popup(tree.viewport().mapToGlobal(pos))

    def send_to_desktop(self, a):
        """Copy the program's launcher to ~/Desktop; the desktop (nfua-desktop) shows it at once."""
        dst = os.path.join(desktop_dir(), os.path.basename(a['file']))
        if DRYRUN:
            print('SHORTCUT', a['file'], '->', dst, flush=True)
        else:
            try:
                shutil.copyfile(a['file'], dst)
                os.chmod(dst, 0o755)
            except OSError as e:
                print('desktop shortcut failed:', e, file=sys.stderr)
        self.close()

    def sync_conf(self, rebuild=True):
        """Re-read config.json if another program changed it (--set, the Settings app, a hand edit),
        so the menu shows it and never writes an old list back over it."""
        if CFG.changed_on_disk():
            CFG.reload()
        left = current_settings()['left_theme']
        if left != LEFT_SETTING:            # left pane look pinned / unpinned: apply live
            self.relook_left(left)
        cats = current_settings()['category_icons']
        if cats != CAT_SET:                 # category icon colourway: apply live
            self.recolour_categories(cats)
        pb = current_settings()['power_button']
        if pb != self.power_key:            # the main power button: apply live
            self.set_power_button(pb)
        msr = current_settings()['modern_show_recent']
        if msr != self.modern_show_recent:  # modern Full-grid toggle: apply live
            self.set_modern_show_recent(msr, save=False)
        if self.modern is not None:
            import modern_view
            cr = modern_view.read_corner_radius()
            if cr != self.modern.corner_radius:
                self.modern.apply_theme(LOOK['mode'] if LOOK else theme.mode('shell'), accent_colour(), cr)
        fs = explorer_folder_set()
        if fs != FOLDER_SET:                # the Explorer's folder_icons (classic | esports): follow live
            set_folder_set(fs)
            self.all_built = False
            QTimer.singleShot(0, self.build_all)
        new = load_conf()
        if new == self.conf:
            return False
        self.conf = new
        self.all_built = False
        if rebuild and not self.isVisible():
            QTimer.singleShot(0, self.build_home)
        return True

    def save(self):
        save_conf(self.conf)

    def migrate_ids(self, use=None):
        """Renamed launchers (old app ids -> nfua-*): saved ids switch once the new id
        is installed, pin position kept, usage counts of both ids added; each file saved once, only on a change."""
        if use is None:
            use = load_usage()
        cchg, uchg = migrate_launcher_ids(self.conf, use)
        if cchg:
            self.save()
        if uchg:
            save_usage(use)
        return cchg, uchg

    # ---- colours: restyle() is the one place that applies the table in force (qmode.follow)
    def style_search(self):
        if self.modern is not None:
            self.modern.update_search_border()
            return
        self.search.setStyleSheet(SEARCH_QSS)
        pal = self.search.palette(); pal.setColor(pal.ColorRole.PlaceholderText, QColor(L['placeholder']))
        self.search.setPalette(pal)
        self.search_glyph.setIcon(search_icon())

    def recolour_categories(self, value):
        set_category_icons(value)
        self.all_built = False
        if self.isVisible() and self.trees['all'].isVisible():
            self.build_all()
        else:
            QTimer.singleShot(0, self.build_all)    # built while hidden: the next All Programs is instant

    def relook_left(self, setting):
        global LEFT_SETTING
        LEFT_SETTING = setting
        self.restyle(None, LOOK['mode'])

    def restyle(self, _c, mode):
        old_mode = LOOK['mode'] if LOOK else None
        old_left, old_icons = LEFT_THEME, QIcon.themeName()
        set_look(mode)
        set_icon_theme()
        if LEFT_THEME != old_left or QIcon.themeName() != old_icons or (self.modern is not None and old_mode != mode):
            forget_icons()
        if self.modern is not None:
            import modern_view
            self.modern.apply_theme(mode, accent_colour(), modern_view.read_corner_radius())
            if LEFT_THEME != old_left or QIcon.themeName() != old_icons or old_mode != mode:
                self.all_built = False
            if self.search.text():
                self.on_search(self.search.text())
            for w in [self] + self.findChildren(QWidget):
                w.update()
            return
        qss = tree_qss()
        for t in self.trees.values():
            t.setStyleSheet(qss)
        self.style_search()
        for d in (self.pin_drag, self.all_drag):
            d.line.setStyleSheet('background: %s;' % L['dragline'])
        for m in self.findChildren(SubMenu):
            m.setStyleSheet(m.qss())
            if m.line is not None:
                m.line.setStyleSheet('background: %s;' % L['dragline'])
        if self.cp_menu is not None:
            self.cp_menu.restyle()
        if LEFT_THEME != old_left or QIcon.themeName() != old_icons:   # icons come from the icon theme: build again
            self.all_built = False
            self.build_home()
        if self.search.text():
            self.on_search(self.search.text())
        for w in [self] + self.findChildren(QWidget):
            w.update()

    def set_pinned(self, a, on, index=None):
        self.sync_conf(False)
        if on and a['id'] in self.conf['pinned']:   # already pinned: stays where it is
            self.flash_pin(a['id'])
            return
        pins = [i for i in self.conf['pinned'] if i != a['id']]
        if on:
            pins.insert(len(pins) if index is None else max(0, min(index, len(pins))), a['id'])
        else:
            flds = self.conf.get('pinned_folders')
            if isinstance(flds, list) and flds:
                new_flds = []
                for f in flds:
                    if isinstance(f, dict) and isinstance(f.get('apps'), list):
                        kept = [aid for aid in f['apps'] if aid != a['id']]
                        if kept:
                            new_flds.append(dict(f, apps=kept))
                self.conf['pinned_folders'] = new_flds
        self.conf['pinned'] = pins
        self.save()
        QTimer.singleShot(0, self.build_home)

    def hide_recent(self, a):
        self.sync_conf(False)
        if a['id'] not in self.conf['hidden']:
            self.conf['hidden'].append(a['id'])
        self.save()
        QTimer.singleShot(0, self.build_home)

    def build_home(self):
        if self.modern is not None:
            self.modern.rebuild_home()
            return
        tree = self.trees['home']
        self.pin_drag.cancel()
        tree.clear()
        pinned, recent = self.home_lists()
        for a in pinned:
            self.add_app(tree, a, True)
        if pinned and recent:
            self.add_sep(tree)
        for a in recent:
            self.add_app(tree, a, True)

    def show_home(self):
        self.use('home')

    def menu_categories(self):
        """The category folders from menus/startmenu.menu (the project's own menu layout),
        as [(folder name, [apps], [subfolders...])] plus loose top-level apps. None if unavailable."""
        try:
            import xdg.Menu
            # (not named applications.menu: that name would pull in ~/.config/menus/applications-merged,
            # i.e. Chrome's "Chrome Apps" folder)
            # the project's own menu file and folder names (.directory files) in menus/ next to
            # this file: pyxdg can't read Xfce's layout (it gave one "Settings" folder + 7 loose apps)
            path = next((p for p in (os.path.join(os.path.dirname(os.path.realpath(__file__)),
                                                  'menus', 'startmenu.menu'),
                                     '/etc/xdg/menus/%sapplications.menu' % os.environ.get('XDG_MENU_PREFIX', ''),
                                     '/etc/xdg/menus/applications.menu') if os.path.exists(p)), None)
            root = xdg.Menu.parse(path) if path else None
        except Exception as e:          # pyxdg missing or a broken menu file
            print('menu parse failed:', e, file=sys.stderr)
            return None
        if root is None:
            return None

        def app_for(entry):
            fid = os.path.basename(entry.DesktopEntry.filename)
            new = _renamed_to(fid)
            if new != fid and (new in self.apps or installed_visible(new)):
                return None             # old id of a renamed launcher: the new one is listed instead
            return self.apps.get(fid) or parse_desktop(entry.DesktopEntry.filename)

        def build(menu):
            folders, loose = [], []
            for e in menu.getEntries():
                if isinstance(e, xdg.Menu.Menu):
                    sub_f, sub_l = build(e)
                    if sub_f or sub_l:
                        folders.append((e.getName(), e.getIcon(), sub_f, sub_l))
                elif isinstance(e, xdg.Menu.MenuEntry):
                    a = app_for(e)
                    if a:
                        loose.append(a)
            return folders, loose
        return build(root)

    def add_folder(self, parent, name, folders, apps, key=''):
        key = key + '/' + name
        f = QTreeWidgetItem(parent, [name])
        f.setData(0, ICON_KEY, category_icon(name))
        f.setIcon(0, fast_icon(f.data(0, ICON_KEY), ICON_LIST))
        f.setData(0, Qt.ItemDataRole.UserRole, ('folder', key))
        f.setData(0, HAS_SUB, True)       # opens as a flyout to the right (classic behaviour)
        f.setSizeHint(0, QSize(10, ROW_LIST))
        for sub_name, _icon, sub_f, sub_l in folders:
            self.add_folder(f, sub_name, sub_f, sub_l, key)
        for a in sorted(apps, key=lambda a: a['name'].lower()):
            self.add_app(f, a, False)
        self.order_children(f)
        return f

    def fill_rows(self, tree):
        """Stretch the top-level rows so a short list (e.g. 10 category folders) fills the whole
        pane; long lists keep the normal row height. Icons grow with the rows."""
        n = tree.topLevelItemCount()
        max_row = max(BIG + S(6), ROW_LIST + S(6))
        row = max(ROW_LIST, min(max_row, LIST[3] // n)) if n else ROW_LIST
        icon = max(ICON_LIST, min(36, row - 3)) if row >= BIG else ICON_LIST     # big topic icons in tall rows (category icons ship exact PNGs for 16..48)
        tree.setIconSize(QSize(icon, icon))
        for i in range(n):
            it = tree.topLevelItem(i)
            it.setSizeHint(0, QSize(10, row))
            kind, val = it.data(0, Qt.ItemDataRole.UserRole)
            it.setIcon(0, fast_icon(it.data(0, ICON_KEY) or 'folder' if kind == 'folder' else val['icon'], icon))
        tree.setFixedHeight(min(n, LIST[3] // row) * row if n else LIST[3] // ROW_LIST * ROW_LIST)

    def build_all(self):
        tree = self.trees['all']
        tree.setUpdatesEnabled(False)
        self.all_drag.cancel()
        tree.clear()
        cats = self.menu_categories()
        if cats is not None:
            # category folders (Lost & Found after alphabetical categories, NFUA OS Links always pinned at the very bottom)
            folders, loose = cats
            regular = [f for f in folders if not _is_pinned_bottom_folder(f[0])]
            bottom = [f for f in folders if _is_pinned_bottom_folder(f[0])]
            for name, _icon, sub_f, sub_l in regular:
                self.add_folder(tree, name, sub_f, sub_l)
            for a in sorted(loose, key=lambda a: a['name'].lower()):
                self.add_app(tree, a, False)
            for name, _icon, sub_f, sub_l in bottom:
                self.add_folder(tree, name, sub_f, sub_l)
            self.order_rows(tree)
            if self.modern is None:
                self.fill_rows(tree)
            else:
                self._style_modern_all_tree(tree)
            tree.setUpdatesEnabled(True)
            self.all_built = True
            return
        apps = sorted(self.apps.values(), key=lambda a: a['name'].lower())
        for a in apps:
            self.add_app(tree, a, False)
        folder_icon = fast_icon('folder', ICON_LIST)
        for cat, label in sorted(FOLDERS, key=lambda f: f[1]):
            members = [a for a in apps if cat in a['cats']]
            if not members:
                continue
            f = QTreeWidgetItem(tree, [label])
            f.setData(0, ICON_KEY, category_icon(label))
            f.setIcon(0, fast_icon(f.data(0, ICON_KEY), ICON_LIST))
            f.setData(0, Qt.ItemDataRole.UserRole, ('folder', cat))
            f.setData(0, HAS_SUB, True)
            f.setSizeHint(0, QSize(10, ROW_LIST))
            for a in members:
                self.add_app(f, a, False)
            self.order_children(f)
        self.order_rows(tree)
        if self.modern is not None:
            self._style_modern_all_tree(tree)
        tree.setUpdatesEnabled(True)
        self.all_built = True

    def _style_modern_all_tree(self, tree):
        """Give the Modern All apps tree crisp uniform category/app sizing with in-place expansion."""
        ic = max(20, min(28, self.modern.spec['icon_px'] - 16))
        row_h = max(32, ic + 10)
        tree.setIconSize(QSize(ic, ic))
        for i in range(tree.topLevelItemCount()):
            it = tree.topLevelItem(i)
            it.setData(0, HAS_SUB, False)
            it.setSizeHint(0, QSize(10, row_h))
            kind, val = it.data(0, Qt.ItemDataRole.UserRole)
            it.setIcon(0, fast_icon(it.data(0, ICON_KEY) or 'folder' if kind == 'folder' else val['icon'], ic))
            for j in range(it.childCount()):
                ch = it.child(j)
                ch.setData(0, HAS_SUB, False)
                ch.setSizeHint(0, QSize(10, max(28, row_h - 4)))
                ck, cv = ch.data(0, Qt.ItemDataRole.UserRole)
                if ck == 'app':
                    ch.setIcon(0, fast_icon(cv['icon'], max(18, ic - 2)))

    def order_rows(self, tree):
        """Put the All Programs rows in the order the user dragged them to (config 'all_order'),
        always keeping NFUA OS Links pinned at the very bottom above Back."""
        saved = self.conf.get('all_order')
        items = tree.invisibleRootItem().takeChildren()
        if saved:
            order = merge_order([row_key(it) for it in items], renamed_order(saved))
            items = [items[i] for i in order]
        rest = [it for it in items if not (it.data(0, Qt.ItemDataRole.UserRole)[0] == 'folder'
                                           and _is_pinned_bottom_folder(it.text(0)))]
        pinned_bottom = [it for it in items if it.data(0, Qt.ItemDataRole.UserRole)[0] == 'folder'
                         and _is_pinned_bottom_folder(it.text(0))]
        tree.addTopLevelItems(rest + pinned_bottom)

    def order_children(self, folder):
        """Put a folder's programs in the order the user dragged them to in its flyout
        (config 'folder_order' {folder key: [desktop ids]}); nested folders stay first."""
        saved = folder_order_for(self.conf, folder.data(0, Qt.ItemDataRole.UserRole)[1])
        if not saved:
            return
        kids = folder.takeChildren()
        subs = [c for c in kids if c.data(0, Qt.ItemDataRole.UserRole)[0] == 'folder']
        apps = [c for c in kids if c.data(0, Qt.ItemDataRole.UserRole)[0] != 'folder']
        order = merge_order([c.data(0, Qt.ItemDataRole.UserRole)[1]['id'] for c in apps], saved)
        folder.addChildren(subs + [apps[i] for i in order])

    def save_folder_order(self, folder, ids):
        if folder is None or sip.isdeleted(folder):
            return
        self.conf.setdefault('folder_order', {})[folder.data(0, Qt.ItemDataRole.UserRole)[1]] = ids
        self.save()
        self.order_children(folder)          # the next flyout is built from the folder's children

    def sort_folder(self, folder):
        """'Sort programs by name': forget the dragged order of this folder's flyout."""
        key = folder.data(0, Qt.ItemDataRole.UserRole)[1]
        orders = self.conf.get('folder_order') or {}
        if orders.pop(key, None) is not None:
            if not orders:
                self.conf.pop('folder_order', None)
            self.save()
            kids = folder.takeChildren()
            subs = [c for c in kids if c.data(0, Qt.ItemDataRole.UserRole)[0] == 'folder']
            apps = [c for c in kids if c.data(0, Qt.ItemDataRole.UserRole)[0] != 'folder']
            folder.addChildren(subs + sorted(apps, key=lambda c: c.text(0).lower()))

    def reset_all_order(self):
        self.conf.pop('all_order', None)
        self.save()
        self.build_all()

    def show_all(self):
        if not self.all_built:
            self.build_all()
        self.use('all')

    def mark_dirty(self, _path=None):
        """Called on QFileSystemWatcher.directoryChanged: schedule a 500 ms debounced background
        reload so newly installed apps & icons are picked up immediately while hidden (R17)."""
        self.dirty = True
        self._search_desktop_misses.clear()
        self.reload_timer.start()

    def _on_reload_timer(self):
        if self.dirty and not self.isVisible():
            self.prewarm()

    def refresh_apps(self, rebuild_home=False):
        """Flush stale icon caches (including Qt6's theme lookup cache) and reload installed apps."""
        self.dirty = False
        self._search_desktop_misses.clear()
        self.reload_timer.stop()
        flush_icon_caches()
        self.apps = load_apps()
        self.all_built = False
        if rebuild_home:
            self.build_home()

    def prewarm(self):
        """Idle work after start / after apps changed, so every later click is instant."""
        if self.dirty:
            self.refresh_apps(rebuild_home=not self.isVisible())
        if not self.all_built:
            self.build_all()
        if self.modern is None and self.cp_menu is None:
            self.control_menu()

    def hover_all(self):
        # resting on "All Programs" opens the list, resting on "Back" returns (user's choice, 2026-11-12)
        if self.search.text():
            return
        if self.mode == 'home':
            self.show_all()
        elif self.mode == 'all':
            self.show_home()

    def toggle_all(self):
        if self.search.text():
            self.search.clear()          # -> show_home via on_search
        elif self.mode == 'all':
            self.show_home()
        else:
            self.show_all()
        self.search.setFocus()

    def on_search(self, text):
        if self.modern is not None:
            self.modern.update_search_border()
        else:
            if 'focus' in L:
                self.update()                   # the search box border (accent while searching)
            self.search.setFont(self.plain if text else self.italic)
        q = text.strip().lower()
        if not q:
            self.search_wait.stop()
            self.show_home()
            return
        # Search answers with programs, settings and files in a few ms; when it is not
        # running (or slow) the old program filter below fills the list
        if self.slink.ask(text.strip()):
            self.search_wait.start()
            return
        self.search_wait.stop()
        self.fill_local_search(q)

    def fill_local_search(self, q):
        """The menu's own search: programs whose name, keywords or command contain the text."""
        if not q:
            return
        if self.dirty:
            self.refresh_apps(rebuild_home=not self.isVisible())
        hits = []
        for a in self.apps.values():
            name = a['name'].lower()
            hay = ' '.join((name, a['generic'], a['keywords'], a['exec'])).lower()
            if q in hay:
                hits.append((0 if name.startswith(q) else 1 if q in name else 2, name, a))
        hits.sort(key=lambda h: h[:2])
        tree = self.trees['search']
        tree.setUpdatesEnabled(False)
        tree.clear()
        for h in hits[:80]:
            self.add_app(tree, h[2], False)
        tree.setUpdatesEnabled(True)
        self.use('search')
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def on_searchd(self, q, items):
        """Results from Search for the text in the box: Programs, Control Panel, Files."""
        if q != self.search.text().strip():
            return                                   # an answer to letters typed earlier
        self.search_wait.stop()
        refreshed = False
        if self.dirty:
            refreshed = True
            self.refresh_apps(rebuild_home=not self.isVisible())
        progs, ctl, raw_files = [], [], []
        for it in items:
            t = it.get('type')
            if t == 'app':
                desk = it.get('desktop') or ''
                a = self.apps.get(os.path.basename(desk))
                if a is None and desk:
                    try:
                        miss_key = (desk, os.stat(desk).st_mtime_ns) if os.path.isfile(desk) else None
                    except OSError:
                        miss_key = None
                    if miss_key is not None and miss_key not in self._search_desktop_misses:
                        if not refreshed:
                            refreshed = True
                            self.refresh_apps(rebuild_home=not self.isVisible())
                            a = self.apps.get(os.path.basename(desk))
                        if a is None:
                            self._search_desktop_misses.add(miss_key)
                if a is not None and len(progs) < 7:
                    progs.append((a, it))
            elif t == 'setting' and len(ctl) < 4 and it.get('argv'):
                ctl.append(it)
            elif t in ('file', 'folder') and it.get('path'):
                raw_files.append(it)
        files = []
        for it in raw_files:
            if it.get('type') == 'file' and _is_duplicate_desktop_file(it['path'], progs):
                continue
            files.append(it)
            if len(files) >= 10:
                break
        tree = self.trees['search']
        tree.setUpdatesEnabled(False)
        tree.clear()
        first = None

        def header(text, n):
            h = QTreeWidgetItem(tree, ['%s (%d)' % (text, n)])
            h.setFlags(Qt.ItemFlag.NoItemFlags)
            hdr_col = self.modern.pal['dim'] if self.modern is not None else L['header']
            h.setForeground(0, QColor(hdr_col))
            h.setSizeHint(0, QSize(10, ROW_LIST))

        if progs:
            header('Programs', len(progs))
            for a, it in progs:
                row = self.add_app(tree, a, False)
                row.setData(0, RESULT_KEY, it.get('key'))
                first = first or row
        if ctl:
            header('Control Panel', len(ctl))
            for it in ctl:
                row = QTreeWidgetItem(tree, [it['name']])
                row.setIcon(0, fast_icon(it.get('icon') or 'preferences-system', ICON_LIST, 'preferences-system'))
                row.setData(0, Qt.ItemDataRole.UserRole, ('cmd', it))
                row.setSizeHint(0, QSize(10, ROW_LIST))
                first = first or row
        if files:
            header('Files', len(files))
            for it in files:
                row = QTreeWidgetItem(tree, [it['name']])
                row.setIcon(0, fast_icon('folder', ICON_LIST, 'folder') if it['type'] == 'folder' else file_icon(it['path']))
                row.setData(0, Qt.ItemDataRole.UserRole, ('path', it))
                row.setToolTip(0, it['path'])
                row.setSizeHint(0, QSize(10, ROW_LIST))
                first = first or row
        if os.path.exists(SEARCH_BIN) and (progs or ctl or files):
            row = QTreeWidgetItem(tree, ['See more results'])
            if self.modern is not None:
                import modern_view
                row.setIcon(0, modern_view._draw_glyph_icon('search', ICON_LIST, self.modern._dpr(), self.modern.pal['dim']))
            else:
                row.setIcon(0, search_icon())
            row.setData(0, Qt.ItemDataRole.UserRole, ('more', q))
            row.setSizeHint(0, QSize(10, ROW_LIST))
        tree.setUpdatesEnabled(True)
        self.use('search')
        if first is not None:
            self.tree.setCurrentItem(first)

    def open_result(self, kind, it):
        """Open a settings page or a file / folder found by Search."""
        if kind == 'cmd':
            argv = list(it['argv'])
            if it.get('terminal'):
                argv = ['xfce4-terminal', '-x'] + argv
        elif it['type'] == 'folder':
            self.slink.opened(it.get('key'), it.get('name', ''), self.search.text().strip())
            self.open_dir(it['path'])
            return
        else:
            argv = ['xdg-open', it['path']]
        self.slink.opened(it.get('key'), it.get('name', ''), self.search.text().strip())
        self.go(argv)

    def sync_hover(self):
        """Highlight whatever is under the pointer (used right after a submenu closes)."""
        if self.isVisible():
            it = self.tree.itemAt(self.tree.viewport().mapFromGlobal(QCursor.pos()))
            if it is not None:
                self.hover_item(it)

    def hover_item(self, item, _col=0):
        if item.flags() & Qt.ItemFlag.ItemIsSelectable:
            self.tree.setCurrentItem(item)
        if self.modern is not None:
            return
        if item.data(0, HAS_SUB):
            self.sub_item = item
            self.sub_timer.start()
        else:
            self.sub_timer.stop()

    def step(self, down):
        """Down / Up from the search box. Nothing selected yet: Down takes the first row, Up the last
        one (before, Up also took the first, and nothing at all when that was a group header)."""
        cur = self.tree.currentItem()
        if cur is not None:
            it = self.tree.itemBelow(cur) if down else self.tree.itemAbove(cur)
        else:
            it = self.tree.topLevelItem(0)
            if not down:
                while it is not None and self.tree.itemBelow(it) is not None:
                    it = self.tree.itemBelow(it)
        while it is not None and not (it.flags() & Qt.ItemFlag.ItemIsSelectable):
            it = self.tree.itemBelow(it) if down else self.tree.itemAbove(it)
        if it is not None:
            self.tree.setCurrentItem(it)
            self.tree.scrollToItem(it)

    # ------------------------------------------------------------ submenus
    def recent_menu(self):
        m = SubMenu(self)
        files = recent_files()
        if not files:
            m.addAction('(Empty)').setEnabled(False)
        for p in files:
            m.add(os.path.basename(p), lambda p=p: self.open_file(p), file_icon(p), p)
        m.setToolTipsVisible(True)
        return m

    def control_menu(self):
        if self.cp_menu is None:
            self.cp_menu = ControlPanelFlyout(self)
        return self.cp_menu

    def computer_menu(self, row, pos):
        m = SubMenu(self)
        m.addAction('Open', self.open_computer)
        m.addSeparator()
        m.addAction('Properties', lambda: self.go(CMD_SYSTEM))
        m.popup(row.mapToGlobal(pos))

    def power_menu(self):
        """The arrow next to the power button: the actions the main button is not."""
        m = SubMenu(self)
        for k in power_rest(self.power_key):
            if k is None:
                m.addSeparator()
                continue
            a = m.addAction(POWER[k][0], lambda k=k: self.power_do(k))
            a.setEnabled(POWER[k][2] is not None)
        return m

    def power_do(self, key):
        """One power action: refused in an automation session; Shut down, Restart, Log off and Switch user
        ask first (a box in the shell's dark / light look); then the command."""
        label, confirm, argv = POWER[key]
        self.hide()
        why = power_refused()
        if why:
            print('REFUSED %s: %s' % (label, why), file=sys.stderr, flush=True)
            return False
        if confirm and (CONFIRM_DRYRUN or not DRYRUN):
            box = confirm_box(confirm)
            self.confirm = box              # tests find it here
            yes = box.exec() == QMessageBox.StandardButton.Yes
            self.confirm = None
            box.deleteLater()
            if not yes:
                return False
        run(argv)
        return True

    def set_power_button(self, key):
        """power_button changed (--set, the Settings app, a hand edit): the main button follows, live."""
        self.power_key = key
        if getattr(self, 'shut', None) is not None:
            self.shut.setText(POWER[key][0])
            self.shut.update()

    # ------------------------------------------------------------ Modern Grid helpers (R36)
    def home_dir(self):
        return HOME

    def open_settings(self):
        self.go(CMD_SETTINGS)

    def refresh_pins_cache(self):
        self.migrate_ids()
        self.pins = load_pins()

    def set_modern_show_recent(self, show, save=False):
        self.modern_show_recent = bool(show)
        if self.modern is not None:
            self.modern.set_show_recent(self.modern_show_recent)
        if save:
            if DRYRUN and os.environ.get('NFUA_STARTMENU_SAVE') != '1':
                print('SAVE-RECENT', json.dumps({'modern_show_recent': self.modern_show_recent}), flush=True)
            else:
                try:
                    CFG.change({'modern_show_recent': self.modern_show_recent})
                except (OSError, ValueError):
                    pass

    def modern_icon_pixmap(self, name, px):
        scr = self.screen() or QGuiApplication.primaryScreen()
        dpr = (scr.devicePixelRatio() if scr else 1.0) or 1.0
        want = max(1, qround(px * dpr))
        return _exact_pixmap(fast_icon(name, px), want, dpr)

    def modern_file_pixmap(self, path, px):
        from PyQt6.QtCore import QMimeDatabase
        mt = QMimeDatabase().mimeTypeForFile(path, QMimeDatabase.MatchMode.MatchExtension)
        scr = self.screen() or QGuiApplication.primaryScreen()
        dpr = (scr.devicePixelRatio() if scr else 1.0) or 1.0
        want = max(1, qround(px * dpr))
        ic = fast_icon(mt.iconName(), px, mt.genericIconName() or 'text-x-generic')
        return _exact_pixmap(ic, want, dpr)

    def local_recent_files(self, limit=6):
        return recent_files(limit=limit)

    def local_recent_apps(self, limit=6):
        use = load_usage()
        hidden = set(self.conf.get('hidden') or [])
        rest = [a for a in self.apps.values() if a['id'] not in hidden]
        recent_l = sorted((a for a in rest if use.get(a['id'])), key=lambda a: -use[a['id']])[:limit]
        for i in MORE:
            a = self.apps.get(i)
            if a and a in rest and a not in recent_l and len(recent_l) < limit:
                recent_l.append(a)
        return recent_l[:limit]

    def build_modern_app_menu(self, a, folder_id=None):
        """Full right-click context menu for every Modern Grid app tile."""
        import modern_view
        m = SubMenu(self, sticky=True)
        m.add('Open', lambda: self.start_app(a))
        m.addSeparator()
        pinned = a['id'] in (self.conf.get('pinned') or [])
        if pinned:
            if folder_id is None and self.modern is not None:
                m.add('Move to front', lambda: self.modern._move_to_front('app', a['id']))
            m.add('Unpin from Start', lambda: self.set_pinned(a, False))
            if folder_id is not None and self.modern is not None:
                m.add('Remove from folder', lambda: self.modern._remove_app_from_folder(a['id'], folder_id))
            elif self.modern is not None:
                m.add('Group into folder', lambda: self.modern._group_single_app(a))
                folders = modern_view.sanitize_pinned_folders(self.conf.get('pinned_folders'))
                if folders:
                    sub = m.addMenu('Add to folder')
                    sub.setStyleSheet(m.qss())
                    for f in folders:
                        fid = f['id']
                        sub.addAction(f['name'].replace('&', '&&'),
                                      lambda fid=fid: self.modern._add_app_to_folder(a['id'], fid))
        else:
            m.add('Pin to Start', lambda: self.set_pinned(a, True))
        if a.get('file'):
            tb_cmd = TASKBAR_BIN or user_cmd('nfua-taskbar')
            if taskbar_pinned(a):
                m.add('Unpin from taskbar', lambda: self.go([tb_cmd, '--unpin', a['file']]))
            else:
                m.add('Pin to taskbar', lambda: self.go([tb_cmd, '--pin', a['file']]))
        m.addSeparator()
        loc_target = a.get('pin_path') or a.get('file')
        if loc_target:
            m.add('Open file location', lambda: self.go(SHOW_ITEM(loc_target)))
        m.add('Uninstall', lambda: self.go(CMD_PROGRAMS))
        app_opts = (CMD_SETTINGS + ['--page', 'appsfeatures']) if _SETTINGS else CMD_SETTINGS
        m.add('App options', lambda: self.go(app_opts))
        return m

    def build_modern_folder_menu(self, folder_data):
        """Right-click context menu for a Modern Grid pinned folder tile."""
        m = SubMenu(self, sticky=True)
        m.add('Open folder', lambda: self.modern.folder_overlay.open_folder(folder_data, focus_rename=False))
        m.add('Rename folder', lambda: self.modern.folder_overlay.open_folder(folder_data, focus_rename=True))
        m.add('Move to front', lambda: self.modern._move_to_front('folder', folder_data['id']))
        m.addSeparator()
        m.add('Ungroup folder', lambda: self.modern._on_folder_ungrouped(folder_data['id']))
        return m

    def build_modern_file_menu(self, path):
        m = SubMenu(self, sticky=True)
        m.add('Open', lambda: self.open_file(path))
        m.add('Open file location', lambda: self.go(SHOW_ITEM(path)))
        return m

    def build_modern_account_menu(self):
        m = SubMenu(self, sticky=True)
        m.add('Open user folder', lambda: self.open_dir(HOME))
        acct_cmd = (CMD_SETTINGS + ['--page', 'accounts']) if _SETTINGS else CMD_SETTINGS
        m.add('Account settings', lambda: self.go(acct_cmd))
        return m

    def build_modern_power_menu(self):
        """Power button menu for the Modern footer (all classic power actions, same safety gate)."""
        m = SubMenu(self, sticky=True)
        m.add('Switch user', lambda: self.power_do('switch'))
        m.add('Lock', lambda: self.power_do('lock'))
        m.add('Sign out', lambda: self.power_do('logoff'))
        m.addSeparator()
        m.add('Sleep', lambda: self.power_do('sleep'))
        m.add('Restart', lambda: self.power_do('restart'))
        m.add('Shut down', lambda: self.power_do('shutdown'))
        return m

    # ------------------------------------------------------------ actions
    def start_app(self, app, count=True):
        launch(app, count)
        self.close()

    def activate(self, item=None, _col=0):
        item = item or self.tree.currentItem()
        if item is None and self.mode == 'search':
            for i in range(self.tree.topLevelItemCount()):       # the first result (group headers carry no data)
                if self.tree.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole):
                    item = self.tree.topLevelItem(i)
                    break
        data = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not data:
            return
        kind, val = data
        if kind in ('cmd', 'path'):
            self.open_result(kind, val)
            return
        if kind == 'more':
            self.go([SEARCH_BIN, '--query', val])
            return
        if kind == 'app' and self.mode == 'search' and item.data(0, RESULT_KEY):
            self.slink.opened(item.data(0, RESULT_KEY), val.get('name', ''), self.search.text().strip())
        if kind == 'folder':
            if self.modern is not None:
                item.setExpanded(not item.isExpanded())
                return
            self.sub_timer.stop()
            self.sub_item = item
            self.tree.setCurrentItem(item)
            self.open_item_sub(force=True)
        else:
            self.start_app(val)

    def go(self, argv):
        run(argv)
        self.close()

    def open_dir(self, path):
        # the user's Explorer clone, whatever the system default for folders is (2026-11-13: that is
        # Twin Commander); xdg-open only if Explorer isn't there
        self.go(explorer_argv(path))

    def open_file(self, path):
        """A document (Recent Items): its default program, like a double-click in the Explorer
        (the Explorer's launcher opens folders; a file given to it did not open the file)."""
        self.go(['xdg-open', path])

    def open_std(self, where):
        self.open_dir(QStandardPaths.writableLocation(where) or HOME)

    def open_computer(self):
        for fid in launcher_variants('nfua-explorer-this-pc.desktop') + launcher_variants('nfua-explorer.desktop'):
            if fid in self.apps:
                self.start_app(self.apps[fid], False)
                return
        self.open_dir('/')

    # ------------------------------------------------------------ events
    def eventFilter(self, obj, ev):
        if obj is self.search and ev.type() == QEvent.Type.KeyPress:
            if self.modern is not None:
                if self.modern.handle_key(ev):
                    return True
                return super().eventFilter(obj, ev)
            k = ev.key()
            if k in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                self.step(k == Qt.Key.Key_Down)
                return True
            if k == Qt.Key.Key_Right and self.search.cursorPosition() == len(self.search.text()) \
                    and self.open_sub_by_key():
                return True
            if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.activate()
                return True
            if k == Qt.Key.Key_Escape:
                if self.search.text():
                    self.search.clear()
                else:
                    self.close()
                return True
        if obj is self.search and ev.type() == QEvent.Type.KeyRelease and not ev.isAutoRepeat() \
                and ev.key() in (Qt.Key.Key_Meta, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R):
            self.close()
            return True
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(ev)

    def keyReleaseEvent(self, ev):
        # Meta (the Start key) pressed while the menu is open closes it
        if ev.key() in (Qt.Key.Key_Meta, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R) and not ev.isAutoRepeat():
            self.close()
        else:
            super().keyReleaseEvent(ev)

    def note_state(self, state):
        """'open' / 'closed' in $XDG_RUNTIME_DIR/nfua-startmenu.state, so the taskbar can show its Start
        button pressed while the menu is open (the taskbar and Task View watch the file;
        $NFUA_STARTMENU_STATE_FILE: that one file only). The legacy state file is never written
        (audit H-29)."""
        given = os.environ.get('NFUA_STARTMENU_STATE_FILE')
        if DRYRUN and not given:
            return
        rt = os.environ.get('XDG_RUNTIME_DIR') or '/tmp'
        for path in [given] if given else [os.path.join(rt, APP + '.state')]:
            try:
                with open(path + '.tmp', 'w') as f:
                    f.write(state + '\n')
                os.replace(path + '.tmp', path)
            except OSError:
                pass

    def showEvent(self, ev):
        if self.sync_conf(False):
            self.build_home()
        self.unhover_rows()
        super().showEvent(ev)
        self.note_state('open')

    def unhover_rows(self):
        """Clear every row's hover look. A click closes the menu before the row gets its Leave, so
        the row clicked last stayed drawn hovered (dark: #111 fill, grey frame) on the next open
        wherever the pointer was (2026-11-16 snip: Programs and Features). Qt sends a fresh Enter
        to the row under the pointer once the menu is shown."""
        for r in self.findChildren(Row):
            r.timer.stop()
            if r.hot:
                r.hot = False
                r.update()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        if self.drag_mode:
            QTimer.singleShot(0, self.end_drag_mode)
        self.note_state('closed')
        self.hidden_at = time.monotonic()
        QTimer.singleShot(0, self.reset)

    def reset(self):
        """Back to the first page while hidden, so the next open is instant and clean."""
        if self.isVisible():
            return
        if self.modern is not None:
            self.modern.close_folder()
            self.modern.pinned_grid.set_selected(-1)
        if self.search.text():
            self.search.clear()
        self.build_home()                 # picks up new most-used programs
        self.use('home')
        if self.all_btn is not None:
            self.all_btn.armed = True
        self.unhover_rows()
        self.trees['all'].scrollToTop()
        for t in self.trees.values():
            t.setCurrentItem(None)
        if self.dirty:
            QTimer.singleShot(50, self.prewarm)

    # ---- drops: files, folders, programs and launchers dragged from the Explorer, Desktop or taskbar
    @staticmethod
    def drop_targets(md):
        out = [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []
        for fmt in ('application/x-desktop-file', 'application/x-desktop-id', 'text/x-desktop-id'):
            if md.hasFormat(fmt):
                out += [t.strip() for t in bytes(md.data(fmt)).decode('utf-8', 'replace').splitlines() if t.strip()]
        return [t for t in dict.fromkeys(out) if t]

    def drop_index_at(self, pos):
        """Insertion index among the pins for a point of the menu, None = not over the pinned area."""
        if self.modern is not None:
            return None
        tree = self.trees['home']
        if self.mode != 'home' or not tree.geometry().contains(pos):
            return None
        return self.pin_drag.drop_index(tree.viewport().mapFrom(self, pos))

    def dragEnterEvent(self, ev):
        if not self.drop_targets(ev.mimeData()):
            ev.ignore()
            return
        self.drag_over = True
        if self.mode != 'home':
            if self.search.text():
                self.search.clear()
            self.use('home')
        ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        self.pin_drag.show_line(self.drop_index_at(ev.position().toPoint()))
        ev.acceptProposedAction()

    def dragLeaveEvent(self, ev):
        self.drag_over = False
        self.pin_drag.show_line(None)

    def dropEvent(self, ev):
        self.drag_over = False
        idx = self.drop_index_at(ev.position().toPoint())
        self.pin_drag.show_line(None)
        added = 0
        for t in self.drop_targets(ev.mimeData()):
            if '/' not in t and t.endswith('.desktop') and not installed_launcher(t):
                continue
            pid = make_pin(t)
            a = pid and (self.apps.get(pid) or load_pins().get(pid))
            if not a:
                print('drop: nothing to pin for %r' % t, file=sys.stderr)
                continue
            print('DROP pin %s at %s' % (pid, 'end' if idx is None else idx + added), file=sys.stderr)
            if pid not in self.conf['pinned'] and idx is not None:
                self.set_pinned(a, True, idx + added)
                added += 1
            else:
                self.set_pinned(a, True)
        ev.acceptProposedAction()
        QTimer.singleShot(700, self.close)      # the new pin (or the flashed one) is seen, then the menu closes

    def flash_pin(self, pid):
        """A pin that is already there blinks twice instead of being added again."""
        if self.modern is not None:
            grid = self.modern.pinned_grid
            idx = next((i for i, t in enumerate(grid.tiles)
                        if (t.kind == 'app' and t.data.get('id') == pid)
                        or (t.kind == 'folder' and pid in (t.data.get('app_ids') or ()))), -1)
            if idx >= 0:
                print('FLASH %s' % pid, file=sys.stderr)
                for i, on in enumerate((True, False, True, False)):
                    QTimer.singleShot(120 * i, lambda on=on, idx=idx, g=grid: (not sip.isdeleted(g)) and g.set_selected(idx if on else -1))
            return
        tree = self.trees['home']
        row = next((it for it in self.pin_drag.rows() if it.data(0, Qt.ItemDataRole.UserRole)[1]['id'] == pid), None)
        if row is None:
            return
        print('FLASH %s' % pid, file=sys.stderr)
        for i, on in enumerate((True, False, True, False)):
            QTimer.singleShot(120 * i, lambda on=on: (not sip.isdeleted(row)) and tree.setCurrentItem(row if on else None))

    def is_locked(self):
        """True while the session is locked or preparing for sleep (cached LockWatch, no busctl fork)."""
        if paths.allow_test_switches():
            raw = os.environ.get('NFUA_LOCK_STATE', '').strip().lower()
            if raw in ('1', 'true', 'yes', 'locked'):
                return True
        if self.lockwatch is not None:
            return self.lockwatch.is_locked()
        return lockwatch.is_session_locked()

    def start_lockwatch(self, bus_env=None, env=None, backend='auto'):
        if self.lockwatch is not None:
            self.lockwatch.close()
        self.lockwatch = lockwatch.LockWatch(
            on_lock=self._lock_bridge.locked.emit,
            bus_env=bus_env,
            env=env,
            backend=backend,
        )
        return self.lockwatch

    def close_lockwatch(self):
        if self.lockwatch is not None:
            self.lockwatch.close()
            self.lockwatch = None

    def on_session_lock(self, _reason=''):
        """Close the menu, any open submenus/flyouts/popups, and release grabs on lock/sleep."""
        self.sub_timer.stop()
        self.drag_poll.stop()
        app = QApplication.instance()
        if app is not None:
            for _ in range(16):
                p = app.activePopupWidget()
                if p is None:
                    break
                try:
                    wh = p.windowHandle()
                    if wh is not None:
                        wh.setKeyboardGrabEnabled(False)
                        wh.setMouseGrabEnabled(False)
                except Exception:
                    pass
                p.releaseKeyboard()
                p.releaseMouse()
                p.close()
                p.hide()
        for m in self.findChildren(SubMenu) + self.findChildren(QMenu):
            m.close()
        if self.cp_menu is not None:
            self.cp_menu.close()
        if self.modern is not None:
            self.modern.close_folder()
        if self.confirm is not None:
            self.confirm.reject()
        if getattr(self, 'printkey', None) is not None:
            self.printkey.unfreeze()
        wh = self.windowHandle()
        if wh is not None:
            wh.setKeyboardGrabEnabled(False)
            wh.setMouseGrabEnabled(False)
        self.releaseKeyboard()
        self.releaseMouse()
        if self.drag_mode:
            self.end_drag_mode()
        if self.isVisible():
            self.close()

    def open_for_drag(self):
        """Shown for a drag that hovers over the taskbar's Start button: the drag source holds the
        pointer, so the menu shows as a plain top-most window (no grab, no focus) that only closes
        after the drop or once the drag ended elsewhere (all mouse buttons up)."""
        if self.is_locked():
            return False
        if self.isVisible():
            if self.drag_mode:
                return True
            self.close()
        self.drag_mode, self.drag_over = True, False
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.X11BypassWindowManagerHint
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAcceptDrops(True)
        self.place()
        self.show(); self.raise_()
        self.drag_t0 = time.monotonic()
        self.drag_poll.start(150)
        return True

    def poll_drag(self):
        if not self.isVisible():
            self.end_drag_mode()
        elif time.monotonic() - self.drag_t0 > 0.4 and not pointer_buttons_down():
            self.close()                        # the drag ended (dropped elsewhere or cancelled)

    def end_drag_mode(self):
        self.drag_poll.stop()
        if self.drag_mode:
            self.drag_mode = self.drag_over = False
            self.pin_drag.show_line(None)
            self.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                                | Qt.WindowType.NoDropShadowWindowHint)
            self.setAcceptDrops(True)

    def popup(self):
        if self.is_locked():
            return False
        if self.drag_mode:
            self.close()
            self.end_drag_mode()
        if self.dirty:
            self.refresh_apps(rebuild_home=True)
        hold, self.refit_hold = self.refit_hold, False
        if self.modern is not None:
            import modern_view
            want_w, want_h, _ = modern_view.modern_size(_SIZES['size_preset'], work_width(), work_height(), HEIGHT_MIN)
            need_refit = (want_w != W or want_h != H)
        else:
            want_h = fit_height(_SIZES['height'], work_height())
            need_refit = (want_h != H)
        if self.refit and not hold and need_refit:
            # the work area changed since the start (a lower / higher screen, the taskbar moved or came
            # later): the layout is built for one size, so start again in place, opening (once)
            self.refit()
            return True
        self.place()
        self.show(); self.raise_(); self.activateWindow(); self.search.setFocus()
        return True

    def place(self):
        """Next to the taskbar wherever it is (its geometry file, read once per open); no file = the
        bottom-left corner of the free screen area (or centered for Modern Grid when taskbar is centered)."""
        geo = taskbar_geometry()
        scr = _taskbar_screen(geo)
        if self.modern is not None:
            import modern_view
            mw, mh = self.width(), self.height()
            if geo is not None:
                dpr = scr.devicePixelRatio() or 1.0
                mon = geo.get('monitor') or [0, 0, 0, 0]
                gap_px = qround(modern_view.MODERN_GAP_LOGICAL * dpr)
                align = modern_view.taskbar_alignment(geo, config_path=other_config('taskbar'))
                at = modern_view.modern_menu_origin(geo, qround(mw * dpr), qround(mh * dpr),
                                                    alignment=align, gap_px=gap_px)
                if at is not None:
                    sg = scr.geometry()
                    lx, ly = logical_origin(geo, at, mon, dpr)
                    self.move(sg.left() + lx, sg.top() + ly)
                    return
            ag = scr.availableGeometry()
            align = modern_view.taskbar_alignment(None, config_path=other_config('taskbar'))
            gap = modern_view.MODERN_GAP_LOGICAL
            lx = ag.left() + max(0, (ag.width() - mw) // 2) if align == 'center' else ag.left()
            ly = max(ag.top(), ag.bottom() - mh + 1 - gap)
            self.move(lx, ly)
            return
        if geo is not None:
            dpr = scr.devicePixelRatio() or 1.0
            mon = geo.get('monitor') or [0, 0, 0, 0]
            at = menu_origin(geo, qround(W * dpr), qround(H * dpr))     # the size Qt really gives the window
            if at is not None:
                sg = scr.geometry()      # screen px -> Qt's logical px on this screen
                lx, ly = logical_origin(geo, at, mon, dpr)
                self.move(sg.left() + lx, sg.top() + ly)
                return
        geo = scr.availableGeometry()
        self.move(geo.left(), geo.bottom() - H + 1)

    def toggle(self):
        if self.isVisible():
            self.close()
            return True
        if self.is_locked():
            return False
        if time.monotonic() - self.hidden_at > 0.25:   # ignore the press that just closed it
            return self.popup()
        return None

    def paintEvent(self, _ev):
        p = QPainter(self)
        if self.modern is not None:
            self.modern.paint_window(self, p)
            p.end()
            return
        l, r = L, R
        p.fillRect(self.rect(), QColor(r['bg']))
        lx, ly, lw, lh = LP
        p.fillRect(lx, ly, lw, lh, QColor(l['bg']))
        # 1-device-px lines like the concept: outer frame dark + light, pane border dark with a light rim outside
        box(p, 0.25, 0.25, W - 0.25, H - 0.25, QColor(r['frame_out']))
        box(p, 0.75, 0.75, W - 0.75, H - 0.75, QColor(r['frame_in']))
        box(p, lx - 0.25, ly - 0.25, lx + lw + 0.25, ly + lh + 0.25, QColor(r['pane_rim']))
        box(p, lx + 0.25, ly + 0.25, lx + lw - 0.25, ly + lh - 0.25, QColor(l['border']))
        if 'band' in l:   # strip behind the search box: 5 device px fade from the line colour into the band
            g = QLinearGradient(0, BAND_Y, 0, BAND_Y + 2.5)
            g.setColorAt(0, QColor(l['band_top'])); g.setColorAt(1, QColor(l['band']))
            p.fillRect(QRectF(lx + 0.5, BAND_Y, lw - 1, 2.5), g)
            p.fillRect(QRectF(lx + 0.5, BAND_Y + 2.5, lw - 1, ly + lh - BAND_Y - 3), QColor(l['band']))
        hline(p, LIST[0] + S(4), LIST[0] + LIST[2] - S(5), ALLP_Y - 0.25, QColor(l['line']))   # above All Programs (device 739)
        x0, y0, x1, y1 = SEARCH_BOX     # search box border: dark top/left, lighter bottom/right (concept)
        dk, lt = QColor(l['field_dk']), QColor(l['field_lt'])
        if 'focus' in l and self.search.text():     # dark pane: accent border while searching (the box always holds the keys)
            dk = lt = QColor(l['focus'])
        hline(p, x0, x1, y0, dk); vline(p, x0, y0, y1, dk)
        hline(p, x0, x1, y1, lt); vline(p, x1, y0, y1, lt)
        if 'band' not in l:
            hline(p, LIST[0] + S(4), LIST[0] + LIST[2] - S(5), BAND_Y + 0.25, QColor(l['line']))
        p.setPen(QColor(r['sep']))
        for y in self.sep_ys:
            p.drawLine(RX, y, RX + RW - 1, y)
        p.end()


def _taskbar_screen(geo=None):
    """QScreen containing the taskbar's monitor (screen px in geo['monitor']), falling back to
    the pointer screen or primaryScreen() when no taskbar geometry is present."""
    if geo is not None:
        mon = geo.get('monitor')
        if isinstance(mon, (list, tuple)) and len(mon) == 4 and mon[2] > 0 and mon[3] > 0:
            mx, my, mw, mh = mon
            cx, cy = mx + mw // 2, my + mh // 2
            best, best_score = None, None
            for s in QGuiApplication.screens():
                sg = s.geometry()
                dpr = s.devicePixelRatio() or 1.0
                for sx, sy, sw, sh in (
                    (sg.x(), sg.y(), sg.width(), sg.height()),
                    (sg.x() * dpr, sg.y() * dpr, sg.width() * dpr, sg.height() * dpr),
                    (sg.x(), sg.y(), sg.width() * dpr, sg.height() * dpr),
                ):
                    if sx <= cx < sx + sw and sy <= cy < sy + sh:
                        score = abs(sw - mw) + abs(sh - mh) + abs(sx - mx) + abs(sy - my)
                        if best_score is None or score < best_score:
                            best, best_score = s, score
            if best is not None:
                return best
            scr = QGuiApplication.screenAt(QPoint(cx, cy))
            if scr is not None:
                return scr
    return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()


def work_area_rect(scr=None):
    """Logical QRect of the usable work area on SCR (from the taskbar's geometry file if available
    on that screen, else Qt's availableGeometry)."""
    geo = taskbar_geometry()
    scr = scr or _taskbar_screen(geo)
    if scr is None:
        return QRect(0, 0, 1366, 768)
    avail = scr.availableGeometry()
    try:
        wa = (geo.get('workarea') or geo['monitor']) if geo else None
        mon = (geo.get('monitor') or [0, 0, 0, 0]) if geo else None
        dpr = (scr.devicePixelRatio() or 1.0)
        sg = scr.geometry()
        if wa and wa[2] > 0 and wa[3] > 0 and mon:
            lx = sg.left() + round((wa[0] - mon[0]) / dpr)
            ly = sg.top() + round((wa[1] - mon[1]) / dpr)
            lw = int(wa[2] / dpr + 1e-6)
            lh = int(wa[3] / dpr + 1e-6)
            if lw > 0 and lh > 0:
                return QRect(lx, ly, lw, lh)
    except (KeyError, TypeError, ValueError, IndexError):
        pass
    return avail


def work_width(scr=None):
    """Usable logical width on the screen the menu opens on, or None."""
    r = work_area_rect(scr)
    return r.width() if r and r.width() > 0 else None


def work_height(scr=None):
    """The height (logical px) the menu may take on the screen it opens on: the taskbar's work area
    (its geometry file, screen px) when there is one, else Qt's available geometry. None = unknown."""
    geo = taskbar_geometry()
    scr = scr or _taskbar_screen(geo)
    if scr is None:
        return None
    try:
        wa = (geo.get('workarea') or geo['monitor']) if geo else None
        if wa and wa[3] > 0:
            return int(wa[3] / (scr.devicePixelRatio() or 1.0) + 1e-6)    # floor: never a px more than fits
    except (KeyError, TypeError, ValueError, IndexError):
        pass
    return scr.availableGeometry().height() or None


def taskbar_geometry():
    """The taskbar's geometry file (contract: the shell notes' taskbar-geometry.md), or None with no taskbar.
    Through nfua_common.taskbar ($NFUA_TASKBAR_GEOMETRY_FILE in tests)."""
    try:
        from nfua_common import taskbar as _tb
        return _tb.geometry()
    except Exception:
        return None


def menu_origin(geo, w, h):
    """Top-left corner (screen px) for a w x h (screen px) menu next to the taskbar described by `geo`,
    the classic way: bottom bar: above Start, left edges lined up; top: below Start; left: right of
    the bar, top edges lined up; right: left of the bar, top edges lined up. alignment "center"
    (the modern look's centred Start): centred on Start along the bar. Kept inside the work area. None = no usable geometry."""
    try:
        edge = geo['edge']
        bx, by, bw, bh = geo.get('shown_rect') or geo['rect']
        sx, sy, sw, sh = (geo.get('parts') or {}).get('start') or (bx, by, min(bw, bh), min(bw, bh))
        wx, wy, ww, wh = geo.get('workarea') or geo['monitor']
    except (KeyError, TypeError, ValueError):
        return None
    # the taskbar's "alignment" ("center" / "left"; "left" for the classic look) is the only key read:
    # the old "style" key is gone from the taskbar (H-21), and every file that had it also had
    # "alignment" (written together since the modern look came), so there is nothing to fall back to
    centred = geo.get('alignment') == 'center'
    if edge in ('bottom', 'top'):
        x = sx + sw / 2 - w / 2 if centred else sx
        y = by - h if edge == 'bottom' else by + bh
    elif edge in ('left', 'right'):
        y = sy + sh / 2 - h / 2 if centred else sy
        x = bx + bw if edge == 'left' else bx - w
    else:
        return None
    x = max(wx, min(x, wx + ww - w))         # inside the work area (a menu never runs off the screen)
    y = max(wy, min(y, wy + wh - h))
    return round(x), round(y)


def logical_origin(geo, at, mon, dpr):
    """The menu's logical position (relative to its screen) for the screen-px corner AT from menu_origin.

    Qt puts a window at logical L on screen px qRound(L x dpr) from the screen's corner. At 125 / 150 /
    175 % some screen px corners cannot be reached (150 %: 0, 2, 3, 5, 6, ... px), so the library's
    qt.snap_logical takes the nearest reachable one, and on the side that faces the bar never one that
    would cover the bar: a bottom / right bar "le" (a 1 px gap at worst), a top / left bar "ge", along
    the bar "near". Before 2026-11-26 a plain round() made the menu cover the bar's top px at 150 % and
    leave a 1 px gap at 175 %; the snapping moved into nfua_common 0.2.37 (Wave C)."""
    edge = geo.get('edge')
    xmode = {'left': 'ge', 'right': 'le'}.get(edge, 'near')
    ymode = {'top': 'ge', 'bottom': 'le'}.get(edge, 'near')
    return snap_logical(at[0], mon[0], dpr, xmode), snap_logical(at[1], mon[1], dpr, ymode)


BASE_ICON_THEME = ''
_XDPY = None


def pointer_buttons_down():
    """True while a mouse button is held anywhere on this X display (a drag still going on).
    Asks the X server (XQueryPointer); unsure = True so the menu never vanishes under a drag."""
    global _XDPY
    try:
        import ctypes
        x = ctypes.cdll.LoadLibrary('libX11.so.6')
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
        if _XDPY is None:
            _XDPY = x.XOpenDisplay(None)
        if not _XDPY:
            return True
        w = ctypes.c_ulong(); i = ctypes.c_int(); m = ctypes.c_uint()
        x.XQueryPointer(_XDPY, x.XDefaultRootWindow(_XDPY), ctypes.byref(w), ctypes.byref(w), ctypes.byref(i),
                        ctypes.byref(i), ctypes.byref(i), ctypes.byref(i), ctypes.byref(m))
        return bool(m.value & 0x1f00)
    except Exception:
        return True


def set_icon_theme():
    """The program lists are on a white pane: use the light variant of the icon theme, otherwise
    one-colour (symbolic) icons from breeze-dark are drawn white and vanish."""
    if BASE_ICON_THEME:
        use_light = (LOOK['mode'] == 'light') if (LAYOUT == 'modern' and LOOK) else LIGHT
        name = BASE_ICON_THEME[:-5] if use_light and BASE_ICON_THEME.endswith('-dark') else BASE_ICON_THEME
        if QIcon.themeName() != name:
            QIcon.setThemeName(name)


APP_ICON = 'nfua-startmenu'      # the app's own icon (the user's chosen picture, icons/app/SOURCE; install.py puts it in hicolor)


def app_icon():
    """The app's icon: the installed theme icon, else the repo's own files (icons/app/)."""
    ic = QIcon()
    for f in sorted(glob.glob(os.path.join(HERE, 'icons', 'app', APP_ICON + '_*.png'))):
        ic.addFile(f)
    return QIcon.fromTheme(APP_ICON, ic)


def main():
    app = QApplication([APP] + sys.argv[1:])     # window class nfua-startmenu, also when started by the old script name
    from nfua_common.qt import crash
    crash.install(app, APP)
    app.setApplicationName(APP)
    app.setWindowIcon(app_icon())
    app.setQuitOnLastWindowClosed(False)
    app.setStyle(MenuStyle('Fusion'))
    # make theme icons resolve even without a platform theme
    if QIcon.themeName() in ('', 'hicolor'):
        QIcon.setThemeName('breeze')
    global BASE_ICON_THEME, W, H
    BASE_ICON_THEME = QIcon.themeName()
    if LAYOUT == 'modern':
        import modern_view
        mw, mh, _ = modern_view.modern_size(_SIZES['size_preset'], work_width(), work_height(), HEIGHT_MIN)
        W, H = mw, mh
    else:
        # the height in force: the saved one, at most the work area (566 px on a 1366 x 768 screen at 125 %)
        fit = fit_height(_SIZES['height'], work_height())
        if fit != H:
            _layout(fit)
    set_look(theme.mode('shell'))
    set_icon_theme()
    menu = StartMenu()
    menu.start_lockwatch()
    app.aboutToQuit.connect(menu.close_lockwatch)
    from nfua_common.qt import mode as qmode
    # the shell's dark / light mode, now and live; the palette stays Fusion's (today's dark look)
    menu.stop_theme = qmode.follow(app, menu.restyle, which='shell', set_palette=False,
                                   colours=lambda m: colours(m))
    menu.printkey = PrintKey(menu)
    app.installEventFilter(menu.printkey)
    # resident process: later launches send one line to this socket (see _front_end)
    from nfua_common.qt.instance import QtLineServer
    look_pending = {}
    answering_set = False

    def settings():
        """What is in force: the look this process was started with, the lists as the menu has them."""
        d = dict(layout=LAYOUT, modern_show_recent=menu.modern_show_recent,
                 left_theme=LEFT_SETTING, category_icons=CAT_SET, power_button=menu.power_key, hover_ms=HOVER_MS,
                 home_max=HOME_MAX, **{k: _SIZES[k] for k in SIZE_KEYS})
        if answering_set:                   # the reply to SET names the new value; the restart follows it
            d.update(look_pending)
        d.update({k: menu.conf.get(k, KEYS[k].default) for k in LIST_KEYS})
        return d

    def apply(key, value):
        # the same path as an outside change of the file (Settings app, hand edit): write, then follow it
        updates = _expand_preset_write({key: value})
        CFG.change(updates)
        for k, v in updates.items():
            if k in LOOK_KEYS:
                look_pending[k] = v       # the layout is built from it: start again after the reply
        if not any(k in LOOK_KEYS for k in updates):
            menu.sync_conf()              # lists, left_theme, category_icons, power_button, modern_show_recent: applied live

    def apply_many(values):
        updates = _expand_preset_write(values)
        CFG.change(updates)
        look_pending.update({k: v for k, v in updates.items() if k in LOOK_KEYS})
        menu.sync_conf()

    def menu_rect():
        """Where the menu is (screen px), for tests and the taskbar contract."""
        scr = menu.screen() or QGuiApplication.primaryScreen()
        d, sg, g = scr.devicePixelRatio() or 1.0, scr.geometry(), menu.geometry()
        # Qt's own rounding (qRound), so at 125 / 150 / 175 % this is the real X window (Python's round() was 1 px off)
        return [sg.left() + qround((g.x() - sg.left()) * d), sg.top() + qround((g.y() - sg.top()) * d),
                qround(g.width() * d), qround(g.height() * d)]

    def state():
        return {**theme.status_fields('shell', has_light=True), 'layout': LAYOUT,
                'modern_show_recent': menu.modern_show_recent,
                'corner_radius': menu.modern.corner_radius if menu.modern is not None else 0,
                'left_look': LEFT_THEME,
                'category_icons': CAT_SET, 'category_files': dict(_CAT_USED), 'folder_icons': FOLDER_SET,
                'open': menu.isVisible(), 'rect': menu_rect(), 'display': os.environ.get('DISPLAY', ''), 'socket': SOCK,
                'saved_look': {k: v for k, v in current_settings().items() if k in LOOK_KEYS},
                'height_in_force': H, 'work_height': work_height(), 'row_list': ROW_LIST, 'icon_list': ICON_LIST,
                'config': CONFIG}

    def relook(opening=False):
        """A look key changed: start again in place with the new layout (same pid, same socket).
        opening = the work area no longer fits the layout (popup): the new copy opens at once."""
        menu.hide()
        menu.close_lockwatch()
        sys.stdout.flush(); sys.stderr.flush()
        server.close()
        if opening:
            os.environ['NFUA_STARTMENU_REFITTED'] = '1'     # the new copy's first open never starts again
        os.execv(sys.executable, [sys.executable, os.path.realpath(__file__)] + ([] if opening else ['--daemon']))

    menu.refit = lambda: relook(opening=True)
    menu.refit_hold = os.environ.pop('NFUA_STARTMENU_REFITTED', None) == '1'

    def command(line, pid):
        nonlocal answering_set
        if line == 'STATUS':
            menu.sync_conf()
        answering_set = line.startswith('SET')
        try:
            r = cli.serve_hook(line, KEYS, settings=settings, apply=apply, state=state, apply_many=apply_many)
        finally:
            answering_set = False
        if r is not None:
            return (r, relook) if look_pending and r.startswith('OK') else r
        word, arg = line[:1], line[1:].strip()
        if word in ('P', 'U') and line != instance.PING:   # --pin / --unpin from another program
            a = menu.apps.get(arg) or load_pins().get(arg)
            if a is None and word == 'U' and arg in menu.conf['pinned']:
                a = {'id': arg}                             # a pin whose program or file is gone
            if a is None:
                return 'ERR no such launcher or pin: %s' % arg
            menu.set_pinned(a, word == 'P')
            return 'OK'
        if line == 'D':                                     # --open-for-drag (the taskbar)
            return 'REFUSED locked' if menu.open_for_drag() is False else 'OK'
        if line == 'q':
            return 'OK', app.quit
        if line == 't':
            return 'REFUSED locked' if menu.toggle() is False else 'OK'
        if line == 'd':
            return 'OK'
        return None

    server = QtLineServer(SOCK, command, parent=app)
    if not server.listen():
        print('cannot listen on', SOCK, '(another menu answers there)', file=sys.stderr)
    else:
        unlink_old_socket()            # a link left by an earlier version (wave 1): not made any more
    watcher = QFileSystemWatcher([d for d in APP_DIRS if os.path.isdir(d)])
    watcher.directoryChanged.connect(menu.mark_dirty)
    menu.watcher = watcher
    # config.json changed by another program (--set while stopped, the Settings app, a hand edit)
    from nfua_common.qt.config import ConfigWatcher
    menu.cwatch = ConfigWatcher(CFG, on_change=lambda _keys: menu.sync_conf(), parent=app)
    if '--daemon' not in sys.argv:
        menu.popup()
    QTimer.singleShot(60, menu.prewarm)
    return app.exec()


if __name__ == '__main__':
    # Leave without Python's shutdown pass: PyQt's exit cleanup then walks stale sip wrappers and
    # segfaults (Py_Exit -> QtCore -> sip_api_get_address; 12 core dumps on every --quit / reload on
    # 2026-11-10, reported by DrKonqi after the next login). Also on an error during start-up, which
    # would otherwise take the same shutdown path. SIGTERM (the reload command, logout) keeps the default
    # action: the kernel ends the process at once, no core dump. Config and pins are written when
    # they change, so there is nothing left to flush.
    rc = 1
    try:
        rc = main()
    except BaseException:
        import traceback
        traceback.print_exc()
    finally:
        unlink_old_socket()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(rc or 0)
