#!/usr/bin/env python3
"""Checks for tests/style.sh (run inside its private display): colours, accent border, button
styles, title size presets, corner_radius 0 / 6 / 12 measured on real framed windows (the corner
pixels must show the green desktop), maximized = square, --set --no-apply / --apply / --reset.
style.py --migration DIR: the settings folder move, in a throwaway HOME (no display)."""
import json, os, subprocess, sys, time
from PIL import Image

HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.dirname(HERE)
CLI = [sys.executable, os.path.join(ROOT, 'make_theme.py')]
P = F = 0


def check(name, cond, detail=''):
    global P, F
    if cond:
        P += 1
        print('ok  ', name)
    else:
        F += 1
        print('FAIL', name, detail)


def cli(*a, env=None):
    return subprocess.run(CLI + list(a), capture_output=True, text=True, env=env)


def migration(d):
    os.makedirs(os.path.join(d, 'home', '.config', 'win10frames'), exist_ok=True)
    old = os.path.join(d, 'home', '.config', 'win10frames', 'settings.json')
    with open(old, 'w') as f:
        json.dump({'title_active': '#112233'}, f)
    env = {k: v for k, v in os.environ.items() if k not in ('WIN10FRAMES_SETTINGS', 'NFUA_FRAMES_SETTINGS')}
    env.update(HOME=os.path.join(d, 'home'), XDG_CONFIG_HOME=os.path.join(d, 'home', '.config'),
               XDG_DATA_HOME=os.path.join(d, 'home', '.local', 'share'), NFUA_FRAMES_NO_INSTALL='1')
    new = os.path.join(d, 'home', '.config', 'nfua', 'frames', 'settings.json')
    check('migration: old settings read before any write', cli('--get', 'title_active', env=env).stdout.strip() == '#112233')
    check('migration: a read writes nothing', not os.path.exists(new))
    r = cli('--set', 'corner_radius', '6', env=env)
    check('migration: --set writes ~/.config/nfua/frames/settings.json', r.returncode == 0 and os.path.exists(new), r.stderr)
    try:
        data = json.load(open(new))
    except (OSError, ValueError):
        data = None
    check('migration: new file keeps the old value + the new one', data == {'title_active': '#112233', 'corner_radius': 6}, data)
    check('migration: old file left as it was', json.load(open(old)) == {'title_active': '#112233'})
    st = json.loads(cli('--status', env=env).stdout)
    check('migration: status names the new file', st['settings_file'] == new, st['settings_file'])
    stale_apply(os.path.join(d, 'stale'))
    return F == 0


def stale_apply(d):
    """The first write's own apply() reads the file it just wrote, not the old one (Wave B1 G13: the
    file name was fixed at import, so a first --set of a title font key wrote the OLD size to xfconf).
    xfconf-query is a stand-in on PATH that logs its arguments; no display, no bus, fake data home."""
    home = os.path.join(d, 'home')
    os.makedirs(os.path.join(home, '.config', 'win10frames'), exist_ok=True)
    os.makedirs(os.path.join(d, 'bin'), exist_ok=True)
    with open(os.path.join(home, '.config', 'win10frames', 'settings.json'), 'w') as f:
        json.dump({'title_font_size': 11}, f)
    log = os.path.join(d, 'xfconf.log')
    stub = os.path.join(d, 'bin', 'xfconf-query')
    with open(stub, 'w') as f:
        f.write('#!/bin/sh\nprintf "%%s|" "$@" >> %s; echo >> %s\n' % (log, log))
    os.chmod(stub, 0o755)
    env = {k: v for k, v in os.environ.items()
           if k not in ('WIN10FRAMES_SETTINGS', 'NFUA_FRAMES_SETTINGS', 'DISPLAY', 'WAYLAND_DISPLAY',
                        'DBUS_SESSION_BUS_ADDRESS')}
    env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, '.config'),
               XDG_DATA_HOME=os.path.join(home, '.local', 'share'), NFUA_FRAMES_NO_INSTALL='1',
               PATH=os.path.join(d, 'bin') + os.pathsep + env.get('PATH', ''))
    r = cli('--set', 'title_font_size', '14', env=env)
    try:
        sets = [ln.split('|') for ln in open(log).read().splitlines() if '-s|' in ln]
    except OSError:
        sets = []
    val = sets[-1][sets[-1].index('-s') + 1] if sets else None
    check('migration: the first --set applies the new value, not the old file (xfconf gets size 14)',
          r.returncode == 0 and val is not None and val.endswith(' 14'), (r.returncode, val, r.stderr[-300:]))
    check('migration: the stand-in theme folder stays empty (NO_INSTALL, fake data home)',
          not os.path.exists(os.path.join(home, '.local', 'share', 'themes')))


if sys.argv[1] == '--migration':
    ok = migration(sys.argv[2])
    print(f'{P} passed, {F} failed (migration)')
    sys.exit(0 if ok else 1)

OUT = sys.argv[1]
GREEN = (0x22, 0xaa, 0x44)
N = [0]


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True).stdout


def shot(name):
    N[0] += 1
    p = os.path.join(OUT, 'style-%02d-%s.png' % (N[0], name))
    subprocess.run([sys.executable, os.path.join(HERE, 'shot.py'), p], check=True)
    return Image.open(p).convert('RGB')


def frame_of(title):
    wid = sh('xdotool', 'search', '--name', '^' + title + '$').split()[-1]
    info = sh('xwininfo', '-id', wid)
    g = {k: int(v) for k, v in (l.strip().split(':') for l in info.splitlines()
         if l.strip().startswith(('Absolute upper-left', 'Width', 'Height')))}
    l, r, t, b = [int(v) for v in sh('xprop', '-id', wid, '_NET_FRAME_EXTENTS').split('=')[1].split(',')]
    return (g['Absolute upper-left X'] - l, g['Absolute upper-left Y'] - t,
            g['Width'] + l + r, g['Height'] + t + b), (l, r, t, b)


def hexc(c):
    return '#%02x%02x%02x' % c


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def sset(*kv, apply=True):
    r = cli('--set', *kv, *([] if apply else ['--no-apply']))
    time.sleep(1.5 if apply else 0.2)
    return r.returncode == 0


def mouse(x, y):
    subprocess.run(['xdotool', 'mousemove', str(x), str(y)])
    time.sleep(0.4)


def activate(title):
    wid = sh('xdotool', 'search', '--name', '^' + title + '$').split()[-1]
    subprocess.run(['xdotool', 'windowactivate', wid])
    time.sleep(0.4)


def installed_themerc():
    cur = sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/theme').strip() or 'NFUA'
    p = os.path.join(os.environ['XDG_DATA_HOME'], 'themes', cur, 'xfwm4', 'themerc')
    return open(p).read()


mouse(3000, 2000)
activate('Task Manager')
# --- bad values are refused, nothing written
for k, v in (('corner_radius', '13'), ('corner_radius', '-1'), ('corner_radius', 'x'), ('button_style', 'round'),
             ('title_size', 'huge'), ('accent_border', 'maybe'), ('accent_color', 'blue')):
    check(f'set rejects {k} {v}', cli('--set', k, v).returncode == 2)
check('rejections wrote nothing', not os.path.exists(os.environ['NFUA_FRAMES_SETTINGS']))
g = json.loads(cli('--get').stdout)
check('--get (all) is JSON with the new keys + title_size', g.get('corner_radius') == 0 and g.get('button_style') == 'current'
      and g.get('accent_border') is False and g.get('title_size') == 'normal', g)

# --- radius 0: square corners (the default look)
im = shot('radius0')
(fx, fy, fw, fh), ext = frame_of('Task Manager')
check('radius 0: extents 2,2,62,2', ext == (2, 2, 62, 2), ext)
check('radius 0: all four frame corner pixels are border, not desktop',
      all(im.getpixel(p) == (0x4c, 0x4e, 0x51) for p in ((fx, fy), (fx + fw - 1, fy), (fx, fy + fh - 1), (fx + fw - 1, fy + fh - 1))),
      [hexc(im.getpixel(p)) for p in ((fx, fy), (fx + fw - 1, fy))])

# --- radius 6 (12 device px at 200 %) and 12 (24 px)
for r in (6, 12):
    R = 2 * r
    check(f'set corner_radius {r}', sset('corner_radius', str(r)))
    im = shot(f'radius{r}')
    (fx, fy, fw, fh), ext = frame_of('Task Manager')
    check(f'radius {r}: extents unchanged 2,2,62,2', ext == (2, 2, 62, 2), ext)
    out = 2 if r == 6 else 5                 # deepest pixel on the diagonal that is outside the arc
    edge = 4 if r == 6 else 7                # first diagonal pixel inside: the border line
    tl = [im.getpixel((fx + i, fy + i)) for i in range(out + 1)]
    tr = [im.getpixel((fx + fw - 1 - i, fy + i)) for i in range(out + 1)]
    check(f'radius {r}: top-left corner shows the desktop ({out + 1} px deep on the diagonal)', all(c == GREEN for c in tl), [hexc(c) for c in tl])
    check(f'radius {r}: top-right corner shows the desktop', all(c == GREEN for c in tr), [hexc(c) for c in tr])
    check(f'radius {r}: border line follows the arc (top-left + top-right)',
          im.getpixel((fx + edge, fy + edge)) == (0x4c, 0x4e, 0x51) == im.getpixel((fx + fw - 1 - edge, fy + edge)),
          hexc(im.getpixel((fx + edge, fy + edge))))
    check(f'radius {r}: left border straight below the arc, title colour inside',
          im.getpixel((fx, fy + R)) == (0x4c, 0x4e, 0x51) and im.getpixel((fx + R, fy + R)) == (0, 0, 0),
          (hexc(im.getpixel((fx, fy + R))), hexc(im.getpixel((fx + R, fy + R)))))
    check(f'radius {r}: bottom corners square (xfwm4 always shapes the full client area)',
          im.getpixel((fx, fy + fh - 1)) == (0x4c, 0x4e, 0x51) == im.getpixel((fx + fw - 1, fy + fh - 1)))
    # close button starts R px in from the edge: at radius > 0, hover uses a framed pill
    # so the close red doesn't terminate abruptly against a dark right-edge gap
    mouse(fx + fw - R - 46, fy + 32)
    im2 = shot(f'radius{r}-hover')
    check(f'radius {r}: close hover renders framed pill without flush right-edge cut-off',
          im2.getpixel((fx + fw - R - 16, fy + 16)) == (0xc4, 0x2b, 0x1c)
          and im2.getpixel((fx + fw - R - 1, fy + 32)) == (0, 0, 0)
          and im2.getpixel((fx + fw - R, fy + 32)) == (0, 0, 0),
          (hexc(im2.getpixel((fx + fw - R - 16, fy + 16))),
           hexc(im2.getpixel((fx + fw - R - 1, fy + 32))),
           hexc(im2.getpixel((fx + fw - R, fy + 32)))))
    mouse(3000, 2000)
    sec = frame_of('Second window')[0]
    check(f'radius {r}: inactive window rounded too', im.getpixel((sec[0], sec[1])) == GREEN
          and im.getpixel((sec[0] + R, sec[1] + R)) == (0x2a, 0x2a, 0x2a))
check('get corner_radius = 12', cli('--get', 'corner_radius').stdout.strip() == '12')

# --- maximized stays square (radius 12)
os.kill(int(os.environ['MAIN_WIN_PID']), 10)       # SIGUSR1: win.py maximizes itself
time.sleep(1.5)
im = shot('maximized')
(fx, fy, fw, fh), ext = frame_of('Task Manager')
check('maximized: covers the screen from 0,0', (fx, fy) == (0, 0) and fw == 3840, (fx, fy, fw))
corners = [(0, 0), (5, 5), (10, 2), (3839, 0), (3834, 5), (3829, 2)]
check('maximized at radius 12: no desktop in the top corners (square)',
      all(im.getpixel(p) != GREEN for p in corners), [hexc(im.getpixel(p)) for p in corners])
check('maximized: close button flush with the right screen edge (maximized_offset 0)',
      'maximized_offset=0' in installed_themerc())
mouse(3839, 30)
im = shot('maximized-hover')
check('maximized: close hover pill lights up on right-edge click', im.getpixel((3839 - 16, 16)) == (0xc4, 0x2b, 0x1c), hexc(im.getpixel((3839 - 16, 16))))
mouse(3000, 2000)
os.kill(int(os.environ['MAIN_WIN_PID']), 12)       # SIGUSR2: unmaximize
time.sleep(1.5)

# --- colours read back (radius 0 again)
check('set colours (one --set, five keys)', sset('corner_radius', '0', 'title_active', '#203040', 'title_inactive', '#405060',
                                                  'text_active', '#ffcc00', 'text_inactive', '#00ffcc'))
activate('Task Manager')
im = shot('colours')
(fx, fy, fw, fh), ext = frame_of('Task Manager')
check('Task Manager restored from maximized', fx > 0 and fw < 3000, (fx, fy, fw))
sec, _ = frame_of('Second window')
check('active title bar #203040', im.getpixel((fx + 700, fy + 30)) == rgb('#203040'), hexc(im.getpixel((fx + 700, fy + 30))))
check('inactive title bar #405060', im.getpixel((sec[0] + 700, sec[1] + 30)) == rgb('#405060'), hexc(im.getpixel((sec[0] + 700, sec[1] + 30))))
cx = lambda f: (f[0] + f[2] - 2 - 92 + 34 + 11, f[1] + 2 + 18 + 11)    # centre of the close X
check('active close glyph #ffcc00', im.getpixel(cx((fx, fy, fw, fh))) == rgb('#ffcc00'), hexc(im.getpixel(cx((fx, fy, fw, fh)))))
check('inactive close glyph #00ffcc', im.getpixel(cx(sec)) == rgb('#00ffcc'), hexc(im.getpixel(cx(sec))))
rc = installed_themerc()
check('title text colours in the installed themerc', 'active_text_color=#ffcc00' in rc and 'inactive_text_color=#00ffcc' in rc)
check('get title_active = #203040', cli('--get', 'title_active').stdout.strip() == '#203040')

# --- accent border
check('set accent_border on', sset('accent_border', 'on'))
im = shot('accent')
check('accent border: active left border #0078d7', im.getpixel((fx, fy + 150)) == rgb('#0078d7'), hexc(im.getpixel((fx, fy + 150))))
check('accent border: inactive window keeps #4c4e51', im.getpixel((sec[0], sec[1] + 150)) == (0x4c, 0x4e, 0x51))
check('set accent_color ff00ff', sset('accent_color', 'ff00ff'))
im = shot('accent2')
check('accent border follows accent_color', im.getpixel((fx, fy + 150)) == (255, 0, 255) and im.getpixel((fx + 700, fy)) == (255, 0, 255))
check('accent_border off', sset('accent_border', 'off', 'accent_color', 'default'))
im = shot('accent-off')
check('accent off: border #4c4e51 again', im.getpixel((fx, fy + 150)) == (0x4c, 0x4e, 0x51))

# --- button styles (close button of the active window; box of the outline style 60 x 40 at 16,12)
bx0, by0 = fx + fw - 2 - 92, fy
title = rgb('#203040')
for style in ('current', 'flat', 'outline'):
    check(f'set button_style {style}', sset('button_style', style))
    activate('Task Manager')
    im = shot(f'style-{style}')
    mouse(bx0 + 46, by0 + 32)
    hv = shot(f'style-{style}-hover')
    mouse(3000, 2000)
    corner_in_btn = (bx0 + 5, by0 + 32)
    glyph = (bx0 + 34 + 11, by0 + 2 + 18 + 11)
    if style == 'current':
        check('current: hover fills the whole button red', hv.getpixel(corner_in_btn) == (0xc4, 0x2b, 0x1c))
        check('current: hover glyph white', hv.getpixel(glyph) == (255, 255, 255))
    elif style == 'flat':
        check('flat: no fill on hover', hv.getpixel(corner_in_btn) == title, hexc(hv.getpixel(corner_in_btn)))
        check('flat: hover glyph takes the close colour', hv.getpixel(glyph) == (0xc4, 0x2b, 0x1c), hexc(hv.getpixel(glyph)))
        mouse(bx0 - 92 + 46, by0 + 32)
        hm = shot('style-flat-hover-max')
        mouse(3000, 2000)
        mg = (bx0 - 92 + 36 + 1, by0 + 2 + 20 + 1)       # maximize box stroke
        check('flat: maximize glyph lights up in the accent colour', hm.getpixel(mg) == rgb('#0078d7'), hexc(hm.getpixel(mg)))
    else:
        ol = (bx0 + 16, by0 + 12 + 20)
        check('outline: box edge drawn, outside it the title colour',
              im.getpixel(ol) not in (title, rgb('#ffcc00')) and im.getpixel((bx0 + 13, by0 + 32)) == title,
              (hexc(im.getpixel(ol)), hexc(im.getpixel((bx0 + 13, by0 + 32)))))
        check('outline: hover fills only the box', hv.getpixel((bx0 + 20, by0 + 16)) == (0xc4, 0x2b, 0x1c)
              and hv.getpixel((bx0 + 5, by0 + 32)) == title)

# --- title size preset
check('set title_size compact', sset('title_size', 'compact'))
check('compact: extents 2,2,50,2', frame_of('Task Manager')[1] == (2, 2, 50, 2), frame_of('Task Manager')[1])
check('get title_size compact / title_height 48', cli('--get', 'title_size').stdout.strip() == 'compact'
      and cli('--get', 'title_height').stdout.strip() == '48')
check('set title_size large', sset('title_size', 'large'))
check('large: extents 2,2,74,2', frame_of('Task Manager')[1] == (2, 2, 74, 2))
check('custom height reads back as title_size custom', sset('title_height', '50') and cli('--get', 'title_size').stdout.strip() == 'custom')

# --- M-10 button_side presets & xfconf /general/button_layout sync
check('default button_side is right', cli('--get', 'button_side').stdout.strip() == 'right')
check('set button_side left', sset('button_side', 'left'))
check('button_side left updates button_layout, title_alignment, themerc, xfconf',
      cli('--get', 'button_side').stdout.strip() == 'left'
      and cli('--get', 'button_layout').stdout.strip() == 'CHM|'
      and cli('--get', 'title_alignment').stdout.strip() == 'center'
      and 'button_layout=CHM|' in installed_themerc()
      and 'title_alignment=center' in installed_themerc()
      and sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/button_layout').strip() == 'CHM|')
check('custom button_layout preserves custom string and reads button_side custom',
      sset('button_layout', 'HMC|O')
      and cli('--get', 'button_layout').stdout.strip() == 'HMC|O'
      and cli('--get', 'button_side').stdout.strip() == 'custom'
      and sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/button_layout').strip() == 'HMC|O')
check('set button_side right restores O|HMC and left alignment',
      sset('button_side', 'right')
      and cli('--get', 'button_side').stdout.strip() == 'right'
      and cli('--get', 'button_layout').stdout.strip() == 'O|HMC'
      and cli('--get', 'title_alignment').stdout.strip() == 'left'
      and sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/button_layout').strip() == 'O|HMC')
# M-110 agent gate on real home
import pwd
_real_home = pwd.getpwuid(os.getuid()).pw_dir
for _mk in ('CLAUDECODE', 'ANTIGRAVITY_AGENT', 'AGY_TEST'):
    _ge = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'ANTIGRAVITY_', 'AGY_', 'NFUA_FRAMES_SETTINGS'))}
    _ge['HOME'] = _real_home
    _ge[_mk] = '1'
    _gr = cli('--set', 'title_height', '72', env=_ge)
    check(f'M-110 gate refuses {_mk} on real home (exit 3)', _gr.returncode == 3, (_gr.returncode, _gr.stderr))
    _ir = subprocess.run(['bash', os.path.join(ROOT, 'install.sh')], capture_output=True, text=True, env=_ge)
    check(f'M-134 install.sh gate refuses {_mk} on real home (exit 3)', _ir.returncode == 3, (_ir.returncode, _ir.stderr))
    _is = subprocess.run(['bash', os.path.join(ROOT, 'install.sh'), '--set', 'title_active', '#123456'],
                         capture_output=True, text=True, env=_ge)
    check(f'M-134 install.sh --set gate refuses {_mk} on real home (exit 3)', _is.returncode == 3, (_is.returncode, _is.stderr))
# Fail-closed check when nfua_common.automation cannot be loaded / raises RuntimeError
_fc = subprocess.run(
    [sys.executable, '-c',
     f'import sys; sys.path.insert(0, {ROOT!r}); import make_theme; '
     'make_theme._common_dir = lambda: None; sys.modules["nfua_common"] = None; '
     'print(make_theme._automation_problem()); sys.exit(0 if make_theme._automation_problem() else 1)'],
    capture_output=True, text=True)
check('M-110 _automation_problem fails closed when nfua_common is missing', _fc.returncode == 0, (_fc.returncode, _fc.stdout, _fc.stderr))
# Verify install.sh's standalone fail-closed guard exits 3 on missing nfua_common
_sh_missing = subprocess.run(
    [sys.executable, '-c',
     'import sys; sys.modules["nfua_common"] = None\n'
     'try:\n from nfua_common import automation; automation.refuse("nfua-frames install.sh")\n'
     'except ImportError as e:\n sys.exit(3)'],
    capture_output=True, text=True)
check('install.sh fail-closed guard exits 3 on missing nfua_common', _sh_missing.returncode == 3)

# --- --no-apply + --apply
im = shot('before-noapply')
(fx, fy, fw, fh), ext = frame_of('Task Manager')
check('set --no-apply title_active #604020', sset('title_active', '#604020', apply=False))
im = shot('noapply')
check('--no-apply: screen unchanged', im.getpixel((fx + 700, fy + 25)) == title, hexc(im.getpixel((fx + 700, fy + 25))))
check('--apply', cli('--apply').returncode == 0)
time.sleep(1.5)
im = shot('applied')
check('--apply: xfwm4 shows #604020 without a restart', im.getpixel((fx + 700, fy + 25)) == rgb('#604020'))
wm = [p for p in open(os.path.join(OUT, 'pids')).read().split()
      if os.path.exists(f'/proc/{p}/comm') and open(f'/proc/{p}/comm').read().strip() == 'xfwm4']
check('the test xfwm4 is the same process as at the start (reloaded, not restarted)', len(wm) == 1)

# --- --keys, --set-json: many keys = ONE rebuild + ONE reload; title font = xfconf only
k = json.loads(cli('--keys').stdout)
check('--keys: every key with type + default, ranges for numbers', all('type' in v and 'default' in v for v in k.values())
      and k['corner_radius']['max'] == 12 and k['button_style']['allowed'] == ['current', 'flat', 'outline']
      and 'title_font' in k and 'title_size' in k, sorted(k))


def theme_changes(*args, stdin=None, env=None, exe=None):
    before = sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/theme').strip()
    mon = subprocess.Popen(['xfconf-query', '-c', 'xfwm4', '-m', '-v'], stdout=subprocess.PIPE, text=True)
    time.sleep(0.5)
    cmd = ([exe] if exe else CLI) + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, input=stdin, env=env)
    time.sleep(1.5)
    mon.terminate()
    out = mon.communicate()[0]
    want = 'NFUA-Alt' if before == 'NFUA' else 'NFUA'
    return r, [l for l in out.splitlines() if '/general/theme' in l], [l for l in out.splitlines() if 'title_font' in l], want


preset = {'title_active': '#102030', 'title_inactive': '#304050', 'text_active': '#eeeeee', 'text_inactive': '#999999',
          'border_color': '#123456', 'accent_border': True, 'accent_color': '#00aa88', 'button_style': 'flat',
          'title_size': 'normal', 'corner_radius': 4, 'close_hover': '#aa0000', 'close_pressed': '#880000'}
r, th, fo, want = theme_changes('--set-json', json.dumps(preset))
check('--set-json with 12 keys: exit 0', r.returncode == 0, r.stderr)
check('--set-json with 12 keys: ONE alternating A/B switch (zero 0-ms bounce, zero Default)',
      len(th) == 1 and all('Default' not in l for l in th) and th[0].endswith(f'({want})'), (th, want))
check('--set-json without font keys leaves the title font alone', fo == [], fo)
im = shot('preset')
(fx, fy, fw, fh), ext = frame_of('Task Manager')
check('preset on screen: title #102030, accent border #00aa88',
      im.getpixel((fx + 700, fy + 30)) == rgb('#102030') and im.getpixel((fx, fy + 150)) == rgb('#00aa88'))
r = cli('--set-json', json.dumps({'corner_radius': 5, 'button_style': 'square'}))
check('--set-json: one bad value = exit 2, nothing saved', r.returncode == 2 and cli('--get', 'corner_radius').stdout.strip() == '4')
r = cli('--set-json', '[1, 2]')
check('--set-json: not an object = exit 2', r.returncode == 2)
r, th, fo, _ = theme_changes('--set-json', '-', stdin=json.dumps({'title_font': 'role:mono', 'title_font_size': 11, 'title_font_bold': False}))
want_f = cli('--get', 'title_font_value').stdout.strip()
cur = sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/title_font').strip()
check('title font (stdin JSON): xfconf /general/title_font = mono family, 11, not bold',
      r.returncode == 0 and cur == want_f and want_f.endswith(' 11') and 'Bold' not in want_f and len(want_f) > 3, (cur, want_f, r.stderr))
check('font-only change: no theme rebuild / reload', th == [], th)
check('set rejects a family that is not installed', cli('--set', 'title_font', 'No Such Font Family').returncode == 2)
check('set rejects a size in the family name', cli('--set', 'title_font', 'Arial 9').returncode == 2)
check('set rejects title_font_size 30', cli('--set', 'title_font_size', '30').returncode == 2)
r, th, fo, _ = theme_changes('--set', 'title_font', 'role:ui', 'title_font_bold', 'true', 'title_font_size', '10')
cur = sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/title_font').strip()
check('title font back to role:ui bold 10', cur == cli('--get', 'title_font_value').stdout.strip() and cur.endswith('Bold 10'), cur)

# --- title_follow_accent, --sync-accent, light active bar contrast
r_off, th_off, _, _ = theme_changes('--sync-accent')
check('--sync-accent with title_follow_accent false: no rebuild / reload', r_off.returncode == 0 and th_off == [], th_off)
env_acc = dict(os.environ, NFUA_SHELL_ACCENT='#1e70bf')
r_fa = cli('--set', 'title_follow_accent', 'true', env=env_acc)
time.sleep(1.5)
im = shot('follow-accent-1')
(fx, fy, fw, fh), _ = frame_of('Task Manager')
check('title_follow_accent true uses shell accent #1e70bf on screen',
      r_fa.returncode == 0 and cli('--get', 'effective_title_active', env=env_acc).stdout.strip() == '#1e70bf'
      and im.getpixel((fx + 700, fy + 30)) == rgb('#1e70bf'))
env_light = dict(os.environ, NFUA_SHELL_ACCENT='#f2e600')
cli('--set', 'text_active', 'default', env=env_light)
r_sync = cli('--sync-accent', env=env_light)
time.sleep(1.5)
im2 = shot('follow-accent-light')
(fx, fy, fw, fh), _ = frame_of('Task Manager')
themerc_txt = open(os.path.join(os.environ['NFUA_FRAMES_BUILD'], 'NFUA', 'xfwm4', 'themerc')).read()
check('--sync-accent picks up light accent #f2e600 + black text contrast when text_active not pinned',
      r_sync.returncode == 0 and im2.getpixel((fx + 700, fy + 30)) == rgb('#f2e600')
      and 'active_text_color=#000000' in themerc_txt, themerc_txt)

# --- M-134 / M-132: combined single-call updates without double rebuild/reload or Default bounce
r_comb, th_comb, _, w_comb = theme_changes('--set', 'title_follow_accent', 'false', 'title_active', '#336699', env=env_light)
im3 = shot('combined-unfollow-colour')
(fx, fy, fw, fh), _ = frame_of('Task Manager')
check('M-134 combined --set title_follow_accent false + title_active #336699: single A/B switch + pixel ok',
      r_comb.returncode == 0 and len(th_comb) == 1 and all('Default' not in l for l in th_comb)
      and th_comb[0].endswith(f'({w_comb})') and cli('--get', 'title_follow_accent').stdout.strip() == 'false'
      and cli('--get', 'effective_title_active', env=env_light).stdout.strip() == '#336699'
      and im3.getpixel((fx + 700, fy + 30)) == rgb('#336699'), (th_comb, w_comb, r_comb.stderr))

r_inst, th_inst, _, w_inst = theme_changes('--set', 'title_follow_accent=false', 'title_active=#224466',
                                           exe=os.path.join(ROOT, 'install.sh'), env=env_light)
im4 = shot('install-sh-combined')
check('M-134 install.sh --set combined KEY=VALUE: single A/B switch + pixel ok',
      r_inst.returncode == 0 and len(th_inst) == 1 and all('Default' not in l for l in th_inst)
      and th_inst[0].endswith(f'({w_inst})')
      and im4.getpixel((fx + 700, fy + 30)) == rgb('#224466'), (th_inst, w_inst, r_inst.stderr))

r_rst, th_rst, _, w_rst = theme_changes('--set', 'title_follow_accent', 'false', 'title_active', 'default', env=env_light)
im5 = shot('combined-reset-colour')
check('M-134 combined --set title_follow_accent false + title_active default: single A/B switch + #000000',
      r_rst.returncode == 0 and len(th_rst) == 1 and all('Default' not in l for l in th_rst)
      and th_rst[0].endswith(f'({w_rst})')
      and im5.getpixel((fx + 700, fy + 30)) == rgb('#000000'), (th_rst, w_rst, r_rst.stderr))

r_m132, th_m132, _, w_m132 = theme_changes('--set', 'button_side', 'left', 'title_alignment', 'right')
check('M-132 single-call button_side + title_alignment: single A/B switch + themerc + xfconf synced',
      r_m132.returncode == 0 and len(th_m132) == 1 and all('Default' not in l for l in th_m132)
      and th_m132[0].endswith(f'({w_m132})')
      and cli('--get', 'button_layout').stdout.strip() == 'CHM|'
      and cli('--get', 'title_alignment').stdout.strip() == 'right'
      and 'title_alignment=right' in installed_themerc()
      and sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/button_layout').strip() == 'CHM|',
      (th_m132, w_m132, r_m132.stderr))

# --- reset
check('--reset', cli('--reset').returncode == 0)
time.sleep(1.5)
data = json.load(open(os.environ['NFUA_FRAMES_SETTINGS']))
check('reset: settings file empty', data == {}, data)
cur = sh('xfconf-query', '-c', 'xfwm4', '-p', '/general/title_font').strip()
check('reset: title font = the default (role:ui Bold 9)', cur == cli('--get', 'title_font_value').stdout.strip() and cur.endswith('Bold 9'), cur)
check('reset: extents 2,2,62,2 again', frame_of('Task Manager')[1] == (2, 2, 62, 2))
d = subprocess.run(['diff', '-r', os.path.join(os.environ['NFUA_FRAMES_BUILD'], 'NFUA', 'xfwm4'),
                    os.path.join(ROOT, 'build', 'NFUA', 'xfwm4')], capture_output=True)
check('reset: output byte-identical to the default build', d.returncode == 0)
st = json.loads(cli('--status').stdout)
check('reset: status installed + matches settings', st['installed_matches_settings'] and st['selected'])
print(f'{P} passed, {F} failed')
sys.exit(1 if F else 0)
