//! Keyboard input: the X server's keymap with every layout group, so text fields type what the
//! active layout gives (Ukrainian letters included), and the keysyms of the editing keys.

use x11rb::connection::Connection;
use x11rb::protocol::xproto::ConnectionExt as _;

pub const XK_BACKSPACE: u32 = 0xff08;
pub const XK_TAB: u32 = 0xff09;
pub const XK_RETURN: u32 = 0xff0d;
pub const XK_KP_ENTER: u32 = 0xff8d;
pub const XK_ESCAPE: u32 = 0xff1b;
pub const XK_HOME: u32 = 0xff50;
pub const XK_LEFT: u32 = 0xff51;
pub const XK_UP: u32 = 0xff52;
pub const XK_RIGHT: u32 = 0xff53;
pub const XK_DOWN: u32 = 0xff54;
pub const XK_PAGE_UP: u32 = 0xff55;
pub const XK_PAGE_DOWN: u32 = 0xff56;
pub const XK_END: u32 = 0xff57;
pub const XK_DELETE: u32 = 0xffff;
pub const XK_ISO_LEFT_TAB: u32 = 0xfe20;

pub const STATE_SHIFT: u16 = 1;
pub const STATE_LOCK: u16 = 2;
pub const STATE_CONTROL: u16 = 4;

/// Legacy Cyrillic keysyms 0x6c0..=0x6df (lower case; upper case is 0x6e0..=0x6ff) as the
/// Ukrainian layout produces them; letters the Ukrainian alphabet does not have stay unmapped.
const CYRILLIC_LOWER: [Option<char>; 32] = [
    Some('ю'), Some('а'), Some('б'), Some('ц'), Some('д'), Some('е'), Some('ф'), Some('г'),
    Some('х'), Some('и'), Some('й'), Some('к'), Some('л'), Some('м'), Some('н'), Some('о'),
    Some('п'), Some('я'), Some('р'), Some('с'), Some('т'), Some('у'), Some('ж'), Some('в'),
    Some('ь'), None, Some('з'), Some('ш'), None, Some('щ'), Some('ч'), None,
];

/// Printable character of a keysym: ASCII, Latin-1, Unicode keysyms, keypad, Ukrainian letters.
pub fn keysym_to_char(ks: u32) -> Option<char> {
    if (0x20..=0x7e).contains(&ks) || (0xa0..=0xff).contains(&ks) {
        return char::from_u32(ks);
    }
    if (0x0100_00a0..=0x0110_ffff).contains(&ks) {
        return char::from_u32(ks - 0x0100_0000).filter(|c| !c.is_control());
    }
    match ks {
        0xffb0..=0xffb9 => char::from_u32('0' as u32 + (ks - 0xffb0)),
        0xffaa => Some('*'),
        0xffab => Some('+'),
        0xffad => Some('-'),
        0xffae => Some('.'),
        0xffaf => Some('/'),
        0x06a4 => Some('є'),
        0x06a6 => Some('і'),
        0x06a7 => Some('ї'),
        0x06ad => Some('ґ'),
        0x06b0 => Some('№'),
        0x06b4 => Some('Є'),
        0x06b6 => Some('І'),
        0x06b7 => Some('Ї'),
        0x06bd => Some('Ґ'),
        0x06c0..=0x06df => CYRILLIC_LOWER[(ks - 0x06c0) as usize],
        0x06e0..=0x06ff => CYRILLIC_LOWER[(ks - 0x06e0) as usize].and_then(|c| c.to_uppercase().next()),
        _ => None,
    }
}

/// The keymap (all groups).
#[derive(Debug, Clone, Default)]
pub struct Keymap {
    min_kc: u8,
    per: usize,
    syms: Vec<u32>,
}

impl Keymap {
    pub fn from_connection<C: Connection>(conn: &C) -> Self {
        let min_kc = conn.setup().min_keycode;
        let count = conn.setup().max_keycode.saturating_sub(min_kc).saturating_add(1);
        match conn.get_keyboard_mapping(min_kc, count).ok().and_then(|c| c.reply().ok()) {
            Some(r) => Keymap { min_kc, per: usize::from(r.keysyms_per_keycode), syms: r.keysyms },
            None => Keymap::default(),
        }
    }

    fn col(&self, keycode: u8, c: usize) -> u32 {
        if self.per == 0 || keycode < self.min_kc || c >= self.per {
            return 0;
        }
        self.syms.get(usize::from(keycode - self.min_kc) * self.per + c).copied().unwrap_or(0)
    }

    /// The keysym of a key press (active group from bits 13-14 of `state`, Shift).
    pub fn keysym(&self, keycode: u8, state: u16) -> u32 {
        let group = usize::from((state >> 13) & 3);
        let (mut lo, mut hi) = (self.col(keycode, group * 2), self.col(keycode, group * 2 + 1));
        if lo == 0 && hi == 0 {
            lo = self.col(keycode, 0);
            hi = self.col(keycode, 1);
        }
        if state & STATE_SHIFT != 0 && hi != 0 {
            hi
        } else {
            lo
        }
    }

    /// The character a key press types (Caps Lock flips the case of letters).
    pub fn char_of(&self, keycode: u8, state: u16) -> Option<char> {
        let ch = keysym_to_char(self.keysym(keycode, state))?;
        if state & STATE_LOCK != 0 && ch.is_alphabetic() {
            let shift = state & STATE_SHIFT != 0;
            let f = if shift { ch.to_lowercase().next() } else { ch.to_uppercase().next() };
            return f.or(Some(ch));
        }
        Some(ch)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keysyms() {
        assert_eq!(keysym_to_char(0x61), Some('a'));
        assert_eq!(keysym_to_char(0x06c1), Some('а'));
        assert_eq!(keysym_to_char(0x06a7), Some('ї'));
        assert_eq!(keysym_to_char(0x06bd), Some('Ґ'));
        assert_eq!(keysym_to_char(XK_RETURN), None);
        // no letters outside the Ukrainian alphabet from the legacy block
        for ks in [0x06d9u32, 0x06dc, 0x06df] {
            assert_eq!(keysym_to_char(ks), None);
        }
        let km = Keymap { min_kc: 8, per: 4, syms: vec![0x61, 0x41, 0x06c6, 0x06e6] };
        assert_eq!(km.char_of(8, 0), Some('a'));
        assert_eq!(km.char_of(8, STATE_SHIFT), Some('A'));
        assert_eq!(km.char_of(8, 1 << 13), Some('ф'), "second group");
        assert_eq!(km.char_of(8, (1 << 13) | STATE_SHIFT), Some('Ф'));
        assert_eq!(km.char_of(8, STATE_LOCK), Some('A'));
        assert_eq!(km.char_of(9, 0), None);
    }
}
