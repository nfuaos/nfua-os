"""Clean names (audit H-39, 2026-11-26): the interface font comes from the shell's "ui" font role
(nfua_common.fonts), never from a family named in the code; user-visible texts do not present
another vendor's product as the Explorer's; the device slot of AFC phones has a brand-free id and
a choice saved under the old id moves to the new one.  Throwaway HOME, offscreen, no window.
    python3 tests/cleannames_test.py        (exit 1 on failure; V=1 prints every check)"""
import io, json, os, re, shutil, subprocess, sys, tempfile, tokenize, pwd
REAL_HOME = pwd.getpwuid(os.getuid()).pw_dir
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SB = tempfile.mkdtemp(prefix='nfx-cleannames-', dir=os.path.join(REAL_HOME, '.cache')); H = SB + '/home'
for d in ('.local/share', '.config', '.cache'):
    os.makedirs(H + '/' + d)
sys.path.insert(0, os.environ.get('NFUA_COMMON') or os.path.join(REAL_HOME, 'Claude', 'nfua-common'))
from nfua_common import testing
from nfua_common.testing import offscreen
offscreen.setup(app='nfua-explorer', sandbox=False)
ROLES, ICONS = SB + '/font-roles.json', SB + '/icons.json'
os.environ.update(HOME=H, XDG_DATA_HOME=H + '/.local/share', XDG_CONFIG_HOME=H + '/.config', XDG_CACHE_HOME=H + '/.cache',
                  QT_QPA_PLATFORM='offscreen', NFUA_EXPLORER_CONFIG=SB + '/cfg.json', NFUA_EXPLORER_SERVER='nfx-cleannames',
                  NFUA_SHELL_FONT_ROLES_FILE=ROLES, NFUA_ICONS_FILE=ICONS)
sys.path.insert(0, ROOT)
open(SB + '/cfg.json', 'w').write('{}')
ok, count, failed = True, 0, []


def check(n, c, x=''):
    global ok, count
    ok &= bool(c); count += 1
    if not c:
        failed.append(n)
    if not c or os.environ.get('V'):
        print('PASS' if c else 'FAIL', n, '' if c else repr(x)[:500], flush=True)


import core, widgets as W                     # noqa: E402
from nfua_common import assets, fonts        # noqa: E402
from PyQt6.QtWidgets import QApplication     # noqa: E402
app = QApplication([])

# ---- the font by role
fams = sorted({f.split(',')[0].strip() for f in subprocess.run(['fc-list', ':', 'family'], capture_output=True,
                                                                text=True).stdout.splitlines() if f.strip()})
plain = fonts.family('ui')
pick = next((f for f in fams if f != plain and "'" not in f and fonts.installed(f)), None)
check('a second installed family to choose for the ui role', pick, fams[:10])
json.dump({'ui': pick}, open(ROLES, 'w')); fonts.refresh()
check('the roles file is read: the ui role is the chosen family', fonts.family('ui') == pick, fonts.resolve('ui'))
check('widgets.ui_family() is the ui role', W.ui_family() == pick, W.ui_family())
check('widgets.ui_font(9): that family at 9 pt', W.ui_font(9).family() == pick and W.ui_font(9).pointSizeF() == 9,
      (W.ui_font(9).family(), W.ui_font(9).pointSizeF()))
sheet = W.style_sheet()
check('the style sheet names the ui role\'s family', "font-family:'%s'" % pick in sheet, sheet[:200])
check('... and W.STYLE (old name) too', "font-family:'%s'" % pick in W.STYLE)
json.dump({'ui': 'sans'}, open(ROLES, 'w')); fonts.refresh()
check('a generic choice gives fontconfig\'s family, still no fixed name', W.ui_family() == fonts.family('ui') != '', W.ui_family())


def literals(path):
    """(line, text) of every string literal of PATH that is not a docstring."""
    out, prev = [], None
    for t in tokenize.generate_tokens(io.StringIO(open(path, encoding='utf-8').read()).readline):
        if t.type == tokenize.STRING or t.type == getattr(tokenize, 'FSTRING_MIDDLE', -1):
            doc = prev in (tokenize.INDENT, tokenize.NEWLINE, tokenize.DEDENT, None) and \
                t.string.lstrip('rbuRBUf').startswith(('"""', "'''"))
            if not doc:
                out.append((t.start[0], t.string))
        if t.type not in (tokenize.COMMENT, tokenize.NL):
            prev = t.type
    return out


# the banned names, written in pieces so this file itself stays clean for the brand check
FONT_NAMES = 'Seg' + 'oe'
BANNED = r'\b(' + '|'.join(('Win' + 'dows', 'Micro' + 'soft', FONT_NAMES, 'Win ?' + '10', 'Win ?' + '7')) + r')\b'
sources = [os.path.join(dp, f) for dp, dn, fs in os.walk(ROOT) for f in fs if f.endswith('.py')
           and '/tests' not in dp[len(ROOT):] and '__pycache__' not in dp and '/.git' not in dp]
fixed = [(os.path.relpath(p, ROOT), n, s) for p in sources for n, s in literals(p)
         if re.search(FONT_NAMES + r'|QFont\("[A-Z]', s)]
code_fixed = [(os.path.relpath(p, ROOT), i + 1) for p in sources
              for i, ln in enumerate(open(p, encoding='utf-8')) if re.search(r'QFont\("(' + FONT_NAMES + r'|Selawik)', ln)]
# (draw_icons.py's labels on the type icons also take the "ui" role since wave B2: no family is
#  named anywhere, tests/b2fixes_test.py checks every source for one)
check('no source names the interface font by family in a string', not fixed and not code_fixed, fixed + code_fixed)

# ---- user-visible texts: another vendor's product is never named as the Explorer's own
# Allowed: texts about a real device or another system's real volumes (listed with the reason).
ALLOWED = set()          # wave B2: phone texts are generic too ("Phone", "Phone / tablet")
brand = re.compile(BANNED)
hits = [(os.path.relpath(p, ROOT), n, s) for p in sources for n, s in literals(p)
        if brand.search(s) and s.strip('"\'') not in ALLOWED]
check('no user-visible text names another vendor\'s system or product as ours (string literals of the program)', not hits, hits)
check('the address bar\'s "not found" message is in our own words',
      any("Can't find '" in s for _n, s in literals(os.path.join(ROOT, 'explorer.py'))))
check('file types are named by their format, not by another vendor\'s program',
      core.TYPE_NAMES['docx'] == 'DOCX Document' and core.TYPE_NAMES['bat'] == 'Batch File'
      and not any(brand.search(v) for v in core.TYPE_NAMES.values() if isinstance(v, str)),
      {k: v for k, v in core.TYPE_NAMES.items() if isinstance(v, str) and brand.search(v)})

# ---- the AFC phone slot: brand-free id, pictures kept, old choice migrated
man = json.load(open(os.path.join(ROOT, 'assets', 'slots.json')))
ids = {s['id']: s for s in man['slots']}
check('manifest: explorer.device_phone_afc, no explorer.device_iphone',
      'explorer.device_phone_afc' in ids and not any('iphone' in i for i in ids), sorted(ids))
check('... the slot keeps its picture (theme:phone-apple-iphone) and sizes',
      ids.get('explorer.device_phone_afc', {}).get('current') == 'theme:phone-apple-iphone'
      and ids['explorer.device_phone_afc']['sizes'] == [16, 20, 24, 32, 48], ids.get('explorer.device_phone_afc'))
check('core.DEVICE_SLOTS draws AFC phones from the new slot',
      core.DEVICE_SLOTS.get('drive_iphone') == 'explorer.device_phone_afc', core.DEVICE_SLOTS)
_chk = assets.check(os.path.join(ROOT, 'assets', 'slots.json'))
check('assets.check: the manifest has no problems', not _chk.get('problems'), _chk)

src = SB + '/pick'
check('no icons file: nothing to migrate, nothing written', core.migrate_slot_choices() == {} and not os.path.exists(ICONS))
json.dump({'format': 1, 'keep': 'me', 'slots': {'explorer.device_iphone': {'source': src, 'tint': False},
                                                 'explorer.device_camera': {'source': src + '2'}}}, open(ICONS, 'w'))
ch = core.migrate_slot_choices()
data = json.load(open(ICONS))
check('a choice under the old id moves to the new id (source and tint kept)',
      data['slots'].get('explorer.device_phone_afc') == {'source': src, 'tint': False}
      and 'explorer.device_iphone' not in data['slots'], data)
check('... other choices and unknown fields are kept', data['slots'].get('explorer.device_camera') == {'source': src + '2'}
      and data.get('keep') == 'me', data)
check('... the change list says so', ch == {'explorer.device_phone_afc': {'source': src, 'tint': False},
                                           'explorer.device_iphone': None}, ch)
m1 = os.stat(ICONS).st_mtime_ns
check('a second start changes nothing (no write)', core.migrate_slot_choices() == {} and os.stat(ICONS).st_mtime_ns == m1)
json.dump({'format': 1, 'slots': {'explorer.device_iphone': {'source': 'old'},
                                  'explorer.device_phone_afc': {'source': 'new'}}}, open(ICONS, 'w'))
core.migrate_slot_choices()
check('a choice already under the new id wins; the old one is dropped',
      json.load(open(ICONS))['slots'] == {'explorer.device_phone_afc': {'source': 'new'}}, json.load(open(ICONS)))
open(ICONS, 'w').write('{broken')
check('a broken icons file is left alone', core.migrate_slot_choices() == {} and open(ICONS).read() == '{broken')
check('the Explorer migrates at start (explorer.main calls core.migrate_slot_choices)',
      'core.migrate_slot_choices()' in open(os.path.join(ROOT, 'explorer.py'), encoding='utf-8').read())

shutil.rmtree(SB, ignore_errors=True)
print('cleannames_test: %d checks, %d failed%s' % (count, len(failed), (': ' + '; '.join(failed)) if failed else ''), flush=True)
testing.qt_exit(0 if ok else 1)
