"""Translations: every visible text goes through _() (nfua_common.i18n, domain nfua-phonelink)."""
import os

from nfua_common import i18n

_tr = i18n.domain("nfua-phonelink", base=os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
_ = _tr.gettext
ngettext = _tr.ngettext
pgettext = _tr.pgettext
N_ = i18n.N_
