//! `Super+1..9`: open, switch to or minimize the app on the Nth taskbar button
//! (config `tasks.super_number_keys`, default on).
//!
//! The taskbar holds passive grabs on the root window for the nine digit keys with the Super
//! modifier (plus every Caps / Num / Scroll Lock combination, so the keys work with NumLock
//! on). Turning the option off in Settings drops the grabs at the next config reload, so the
//! keys go back to the focused app.

use nfua_common_rs::shm_surface::{PhysicalKeys, XK_SUPER_L, XK_SUPER_R};
use x11rb::connection::Connection;
use x11rb::protocol::xproto::{ConnectionExt, GrabMode, ModMask, Window};
use x11rb::rust_connection::RustConnection;

const MOD_SHIFT: u16 = 0x0001;
const MOD_LOCK: u16 = 0x0002;
const MOD_CTRL: u16 = 0x0004;
const MOD_ALT: u16 = 0x0008;
const XK_NUM_LOCK: u32 = 0xff7f;
const XK_SCROLL_LOCK: u32 = 0xff14;
/// Keysyms `1`..`9`.
const XK_DIGITS: [u32; 9] = [0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39];

/// Every combination of the ignorable lock bits, starting with "none".
fn lock_combos(ignorable: &[u16]) -> Vec<u16> {
    let mut combos = vec![0u16];
    for &bit in ignorable {
        for i in 0..combos.len() {
            combos.push(combos[i] | bit);
        }
    }
    combos
}

/// Button index (0-based) for a key press, or `None` when it is not a plain `Super+digit`.
/// Shift / Ctrl / Alt held as well means another shortcut, so it is left alone.
fn slot_for(state: u16, keycode: u8, super_mask: u16, digit_codes: &[u8; 9], ignorable: u16) -> Option<usize> {
    if super_mask == 0 || keycode == 0 {
        return None;
    }
    let mods = state & 0x00ff & !ignorable;
    if mods != super_mask {
        return None;
    }
    digit_codes.iter().position(|&c| c == keycode)
}

/// Window to raise when a button with several windows is picked from the keyboard: the one
/// after the active window (cycling), or the first when none of them is active.
pub fn next_in_group(windows: &[Window], live_active: Option<Window>) -> usize {
    match live_active.and_then(|a| windows.iter().position(|&w| w == a)) {
        Some(i) if !windows.is_empty() => (i + 1) % windows.len(),
        _ => 0,
    }
}

#[derive(Default)]
pub struct SuperDigitKeys {
    grabbed: Vec<(u8, u16)>,
    super_mask: u16,
    ignorable: u16,
    digit_codes: [u8; 9],
}

impl SuperDigitKeys {
    /// Grab (`enabled`) or release the nine keys. Safe to call again after every reload.
    pub fn sync(&mut self, conn: &RustConnection, root: Window, pkeys: &PhysicalKeys, enabled: bool) {
        self.release(conn, root);
        if !enabled {
            return;
        }
        let mod_map = read_modifier_map(conn);
        self.super_mask = 0;
        let super_codes: Vec<u8> = [XK_SUPER_L, XK_SUPER_R]
            .into_iter()
            .filter_map(|s| pkeys.code_for_keysym(s))
            .collect();
        for (m, codes) in mod_map.iter().enumerate().skip(3) {
            let bit = 1u16 << m;
            if bit != MOD_ALT && super_codes.iter().any(|c| codes.contains(c)) {
                self.super_mask = bit;
                break;
            }
        }
        if self.super_mask == 0 {
            self.super_mask = 0x0040;
        }
        let mut ignorable = vec![MOD_LOCK];
        for sym in [XK_NUM_LOCK, XK_SCROLL_LOCK] {
            let Some(kc) = pkeys.code_for_keysym(sym) else { continue };
            for (m, codes) in mod_map.iter().enumerate() {
                let bit = 1u16 << m;
                if codes.contains(&kc)
                    && !matches!(bit, MOD_SHIFT | MOD_LOCK | MOD_CTRL | MOD_ALT)
                    && bit != self.super_mask
                    && !ignorable.contains(&bit)
                {
                    ignorable.push(bit);
                }
            }
        }
        self.ignorable = ignorable.iter().fold(0, |a, b| a | b);
        let combos = lock_combos(&ignorable);
        for (i, sym) in XK_DIGITS.iter().enumerate() {
            let kc = pkeys.code_for_keysym(*sym).unwrap_or(0);
            self.digit_codes[i] = kc;
            if kc == 0 {
                continue;
            }
            for &ign in &combos {
                let mods = self.super_mask | ign;
                let ok = conn
                    .grab_key(false, root, ModMask::from(mods), kc, GrabMode::ASYNC, GrabMode::ASYNC)
                    .ok()
                    .and_then(|c| c.check().ok())
                    .is_some();
                // Another program owning this combination just keeps it.
                if ok {
                    self.grabbed.push((kc, mods));
                }
            }
        }
        let _ = conn.flush();
    }

    pub fn release(&mut self, conn: &RustConnection, root: Window) {
        for (kc, mods) in self.grabbed.drain(..) {
            let _ = conn.ungrab_key(kc, root, ModMask::from(mods));
        }
        let _ = conn.flush();
    }

    /// Button index for a root key press, `None` when it is not one of our keys.
    pub fn slot(&self, state: u16, keycode: u8) -> Option<usize> {
        if self.grabbed.is_empty() {
            return None;
        }
        slot_for(state, keycode, self.super_mask, &self.digit_codes, self.ignorable)
    }
}

fn read_modifier_map(conn: &RustConnection) -> [Vec<u8>; 8] {
    let mut out: [Vec<u8>; 8] = Default::default();
    let Some(rep) = conn.get_modifier_mapping().ok().and_then(|c| c.reply().ok()) else {
        return out;
    };
    let per = rep.keycodes_per_modifier() as usize;
    if per == 0 {
        return out;
    }
    for (m, slot) in out.iter_mut().enumerate() {
        let start = m * per;
        let end = (start + per).min(rep.keycodes.len());
        for &kc in rep.keycodes.get(start..end).unwrap_or(&[]) {
            if kc != 0 && !slot.contains(&kc) {
                slot.push(kc);
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const DIGITS: [u8; 9] = [10, 11, 12, 13, 14, 15, 16, 17, 18];
    const SUPER: u16 = 0x0040;
    const NUM: u16 = 0x0010;

    #[test]
    fn super_digit_picks_the_button() {
        let ign = MOD_LOCK | NUM;
        assert_eq!(slot_for(SUPER, 10, SUPER, &DIGITS, ign), Some(0));
        assert_eq!(slot_for(SUPER, 18, SUPER, &DIGITS, ign), Some(8));
        // NumLock / CapsLock on change nothing.
        assert_eq!(slot_for(SUPER | NUM | MOD_LOCK, 12, SUPER, &DIGITS, ign), Some(2));
    }

    #[test]
    fn other_combinations_are_not_ours() {
        let ign = MOD_LOCK | NUM;
        assert_eq!(slot_for(SUPER | MOD_SHIFT, 10, SUPER, &DIGITS, ign), None);
        assert_eq!(slot_for(SUPER | MOD_CTRL, 10, SUPER, &DIGITS, ign), None);
        assert_eq!(slot_for(SUPER | MOD_ALT, 10, SUPER, &DIGITS, ign), None);
        assert_eq!(slot_for(0, 10, SUPER, &DIGITS, ign), None);
        assert_eq!(slot_for(SUPER, 19, SUPER, &DIGITS, ign), None);
        assert_eq!(slot_for(SUPER, 10, 0, &DIGITS, ign), None);
    }

    #[test]
    fn lock_combos_cover_every_mix() {
        assert_eq!(lock_combos(&[MOD_LOCK, NUM]), [0, MOD_LOCK, NUM, MOD_LOCK | NUM]);
        assert_eq!(lock_combos(&[]), [0]);
    }

    #[test]
    fn group_cycles_after_the_active_window() {
        assert_eq!(next_in_group(&[5, 6, 7], None), 0);
        assert_eq!(next_in_group(&[5, 6, 7], Some(99)), 0);
        assert_eq!(next_in_group(&[5, 6, 7], Some(5)), 1);
        assert_eq!(next_in_group(&[5, 6, 7], Some(7)), 0);
        assert_eq!(next_in_group(&[], Some(7)), 0);
    }
}
