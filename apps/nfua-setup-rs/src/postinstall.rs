//! Pure generators for everything the installer writes into the new system, plus the pure
//! parsers the post-install steps decide with. Nothing here runs a program; [`write_config_tree`]
//! is the only function that touches the file system (below a given root).
//!
//! Parity notes (the shipped installer's settings and live-side steps):
//! - fstab: btrfs subvolumes by name (`subvol=@`, `@home`, `@log`, `@restore`), `noatime,
//!   compress=zstd:1`, the restore snapshots mount `nosuid,nodev`; ESP `umask=0077`; no swap
//!   line (zram is configured by nfua-hwsetup's distro mode).
//! - users: groups adm cdrom dip lpadmin plugdev sudo (+ sambashare, systemd-journal when
//!   present), shell /bin/bash, `%sudo` sudoers drop-in, root stays locked; autologin adds the
//!   `autologin` group and LightDM's `autologin-user`.
//! - LightDM: `/etc/lightdm/lightdm.conf` `[Seat:*]` with the NFUA greeter and session.
//! - GRUB: `GRUB_DISTRIBUTOR="NFUA OS"`, os-prober on, the shipped defaults for missing keys,
//!   `mitigations=off` removed; EFI folder `ubuntu` (the signed GRUB's built-in prefix).

use crate::plan::{InstallPlan, RegionConfig};
use std::collections::HashSet;
use std::path::{Path, PathBuf};

/// Name in GRUB's menu and in the firmware's boot list.
pub const DISTRIBUTOR: &str = "NFUA OS";
/// EFI folder: the archive's signed GRUB has `/EFI/ubuntu` built in as its prefix, so the folder
/// keeps that technical name (a different id breaks Secure Boot); the firmware entry is
/// relabelled [`DISTRIBUTOR`] by the finish step.
pub const EFI_BOOTLOADER_ID: &str = "ubuntu";
/// Mount options of the btrfs subvolumes.
pub const BTRFS_OPTS: &str = "defaults,noatime,compress=zstd:1";
pub const EXT4_ROOT_OPTS: &str = "defaults,noatime,errors=remount-ro";
pub const ESP_OPTS: &str = "defaults,umask=0077";
/// Restore snapshots folder (btrfs `@restore`).
pub const RESTORE_SNAPSHOTS: &str = "/var/lib/nfua-restore/snapshots";
/// Subvolumes on the btrfs top level: (name, mount point).
pub const BTRFS_SUBVOLS: &[(&str, &str)] =
    &[("@", "/"), ("@home", "/home"), ("@log", "/var/log"), ("@restore", RESTORE_SNAPSHOTS)];
/// Groups every new user joins (must exist in the image).
pub const USER_GROUPS: &[&str] = &["adm", "cdrom", "dip", "lpadmin", "plugdev", "sudo"];
/// Groups joined when present, created as system groups when missing.
pub const USER_GROUPS_OPTIONAL: &[&str] = &["sambashare", "systemd-journal"];
pub const AUTOLOGIN_GROUP: &str = "autologin";
pub const USER_SHELL: &str = "/bin/bash";
pub const SESSION: &str = "nfua";
pub const GREETER: &str = "nfua-greeter";
pub const FALLBACK_GREETER: &str = "lightdm-gtk-greeter";
/// The live session's user (made by casper at boot; removed if an image ever carries it).
pub const LIVE_USER: &str = "nfua";
/// Build-time lists of the live medium (what leaves with the live session).
pub const LIVE_SHARE: &str = "/usr/share/nfua-live";
/// Used when the live medium has no removal list.
pub const FALLBACK_LIVE_PACKAGES: &[&str] = &["casper", "nfua-live", "nfua-setup"];
/// Always removed from the target when installed (this installer itself).
pub const ALWAYS_REMOVE: &[&str] = &["nfua-setup"];
/// Live-only files when the medium has no list.
pub const FALLBACK_LIVE_FILES: &[&str] = &[
    "/usr/libexec/nfua-live",
    "/usr/share/nfua-live",
    "/usr/share/applications/nfua-install-os.desktop",
    "/etc/xdg/autostart/nfua-live-session.desktop",
];
/// The installed initramfs drop-in the defaults step removes (MODULES=most stays).
pub const INITRAMFS_MODULES_DROPIN: &str = "etc/initramfs-tools/conf.d/nfua-modules.conf";
/// Install log inside the target.
pub const INSTALL_LOG: &str = "var/log/nfua-install.log";
/// Device-mapper target name for LUKS2 encrypted root.
pub const CRYPT_MAPPER_NAME: &str = "cryptroot";

// ---------------------------------------------------------------------------------------------
// fstab & crypttab

/// Generate `/etc/crypttab` unlocking the encrypted root container by UUID.
pub fn crypttab(name: &str, luks_uuid: &str) -> String {
    format!(
        "# /etc/crypttab: encrypted block devices (written by the NFUA OS installer).\n\
         # <target name>\t<source device>\t<key file>\t<options>\n\
         {name}\tUUID={luks_uuid}\tnone\tluks,discard\n"
    )
}

/// `/etc/default/grub.d/60-nfua-luks.cfg` for encrypted root unlock in GRUB.
pub fn grub_cryptodisk_dropin() -> String {
    "# NFUA OS: enable encrypted disk support in GRUB.\nGRUB_ENABLE_CRYPTODISK=y\n".into()
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FstabSpec {
    pub root_uuid: String,
    pub root_fstype: String,
    /// Root is btrfs with the `@...` subvolume layout (formatted by the installer).
    pub btrfs_subvols: bool,
    /// Separate unencrypted `/boot` partition UUID (`ext4`), used with LUKS2 so UEFI Secure Boot GRUB works.
    pub boot_uuid: Option<String>,
    pub efi_uuid: Option<String>,
    /// Separate home partition: (uuid, fstype).
    pub home: Option<(String, String)>,
}

fn opts_for(fstype: &str) -> &'static str {
    match fstype {
        "btrfs" => BTRFS_OPTS,
        _ => "defaults,noatime",
    }
}

pub fn fstab(spec: &FstabSpec) -> String {
    let mut out = String::from(
        "# /etc/fstab: static file system information (written by the NFUA OS installer).\n\
         # Swap is compressed RAM (zram), configured in /etc/systemd/zram-generator.conf.\n\
         # <file system>\t<mount point>\t<type>\t<options>\t<dump>\t<pass>\n",
    );
    let r = &spec.root_uuid;
    if spec.root_fstype == "btrfs" {
        if spec.btrfs_subvols {
            for (sv, mp) in BTRFS_SUBVOLS {
                if *mp == "/home" && spec.home.is_some() {
                    continue;
                }
                let extra = if *mp == RESTORE_SNAPSHOTS { ",nosuid,nodev" } else { "" };
                out += &format!("UUID={r}\t{mp}\tbtrfs\t{BTRFS_OPTS},subvol={sv}{extra}\t0\t0\n");
            }
        } else {
            out += &format!("UUID={r}\t/\tbtrfs\t{BTRFS_OPTS}\t0\t0\n");
        }
    } else {
        out += &format!("UUID={r}\t/\t{}\t{EXT4_ROOT_OPTS}\t0\t1\n", spec.root_fstype);
    }
    if let Some(b) = &spec.boot_uuid {
        out += &format!("UUID={b}\t/boot\text4\tdefaults\t0\t2\n");
    }
    if let Some(e) = &spec.efi_uuid {
        out += &format!("UUID={e}\t/boot/efi\tvfat\t{ESP_OPTS}\t0\t2\n");
    }
    if let Some((u, t)) = &spec.home {
        let pass = if t == "btrfs" { 0 } else { 2 };
        out += &format!("UUID={u}\t/home\t{t}\t{}\t0\t{pass}\n", opts_for(t));
    }
    out
}

// ---------------------------------------------------------------------------------------------
// identity, locale, time, keyboard

pub fn hostname_file(h: &str) -> String {
    format!("{h}\n")
}

pub fn hosts_file(h: &str) -> String {
    format!(
        "127.0.0.1\tlocalhost\n127.0.1.1\t{h}\n\n# The following lines are desirable for IPv6 capable hosts\n\
         ::1\tlocalhost ip6-localhost ip6-loopback\nff02::1\tip6-allnodes\nff02::2\tip6-allrouters\n"
    )
}

pub fn default_locale(locale: &str) -> String {
    format!("LANG={locale}\n")
}

/// Enable `locales` in `/etc/locale.gen` (uncomment, or append when missing). en_US.UTF-8 and
/// uk_UA.UTF-8 (the ISO's languages) stay enabled as well.
pub fn update_locale_gen(existing: &str, locales: &[&str]) -> String {
    let mut want: Vec<&str> = vec!["en_US.UTF-8", "uk_UA.UTF-8"];
    for l in locales {
        if !want.contains(l) {
            want.push(l);
        }
    }
    let mut done: HashSet<&str> = HashSet::new();
    let mut out = String::new();
    for line in existing.lines() {
        let bare = line.trim_start_matches('#').trim();
        let name = bare.split_whitespace().next().unwrap_or("");
        if let Some(w) = want.iter().find(|w| **w == name && bare.ends_with("UTF-8")) {
            if done.insert(w) {
                out += &format!("{w} UTF-8\n");
            }
            continue;
        }
        out += line;
        out.push('\n');
    }
    for w in want {
        if !done.contains(w) {
            out += &format!("{w} UTF-8\n");
        }
    }
    out
}

pub fn timezone_file(tz: &str) -> String {
    format!("{tz}\n")
}

/// The `/etc/localtime` symlink target.
pub fn localtime_target(tz: &str) -> String {
    format!("/usr/share/zoneinfo/{tz}")
}

/// `ua(winkeys)` -> (`ua`, `winkeys`); `us` -> (`us`, ``).
pub fn split_layout(code: &str) -> (&str, &str) {
    match code.split_once('(') {
        Some((l, v)) => (l, v.trim_end_matches(')')),
        None => (code, ""),
    }
}

/// Layouts, variants and options as xkb lists.
pub fn xkb_settings(r: &RegionConfig) -> (String, String, String) {
    let mut layouts = vec![split_layout(&r.kb_layout)];
    if let Some(x) = r.kb_extra.as_deref().filter(|x| !x.is_empty() && *x != r.kb_layout) {
        layouts.push(split_layout(x));
    }
    let l = layouts.iter().map(|x| x.0).collect::<Vec<_>>().join(",");
    let v = if layouts.iter().all(|x| x.1.is_empty()) {
        String::new()
    } else {
        layouts.iter().map(|x| x.1).collect::<Vec<_>>().join(",")
    };
    // The session switches on key release itself (ctrl/alt_shift_release): an XKB grp: option
    // as well would switch twice. Only a grp: choice goes into the system files.
    let o = if layouts.len() > 1 && r.kb_switch.starts_with("grp:") { r.kb_switch.clone() } else { String::new() };
    (l, v, o)
}

/// Accent of a fresh NFUA OS account.
pub const DEFAULT_ACCENT: &str = "#0078d7";

/// `~/.config/nfua/session/keyboard.json` of the new user (read by `nfua-sessiond`): the layouts,
/// their variants and the switch.
pub fn session_keyboard_json(r: &RegionConfig) -> String {
    let mut layouts = vec![split_layout(&r.kb_layout)];
    if let Some(x) = r.kb_extra.as_deref().filter(|x| !x.is_empty() && *x != r.kb_layout) {
        layouts.push(split_layout(x));
    }
    let v = serde_json::json!({
        "layouts": layouts.iter().map(|x| x.0).collect::<Vec<_>>(),
        "variants": layouts.iter().map(|x| x.1).collect::<Vec<_>>(),
        "switch": r.kb_switch,
    });
    serde_json::to_string_pretty(&v).unwrap_or_default() + "\n"
}

/// `~/.config/nfua/shell/scale.json`.
pub fn scale_json(scale: f64) -> String {
    serde_json::to_string_pretty(&serde_json::json!({ "scale": scale })).unwrap_or_default() + "\n"
}

/// `~/.config/nfua/shell/theme.json` (only the keys that were chosen).
pub fn theme_json(o: &crate::plan::OobeConfig) -> Option<String> {
    if o.theme.is_empty() && o.ui_style.is_empty() {
        return None;
    }
    let mut m = serde_json::Map::new();
    m.insert("accent".into(), DEFAULT_ACCENT.into());
    if !o.theme.is_empty() {
        m.insert("apps".into(), o.theme.clone().into());
        m.insert("shell".into(), o.theme.clone().into());
    }
    if !o.ui_style.is_empty() {
        m.insert("ui_style".into(), o.ui_style.clone().into());
    }
    Some(serde_json::to_string_pretty(&serde_json::Value::Object(m)).unwrap_or_default() + "\n")
}

/// `~/.config/nfua/settings/display-mode.json` in the format of `nfua-settings` (backend
/// `xrandr`, the main monitor at the top level, every monitor in `monitors`).
pub fn display_mode_json(o: &crate::plan::OobeConfig) -> Option<String> {
    if !o.apply_live_display || o.monitors.is_empty() {
        return None;
    }
    let main = o.monitors.iter().find(|m| m.primary).unwrap_or(&o.monitors[0]);
    let scale = o.scale.unwrap_or(1.0);
    let rate = |r: f64| (r * 100.0).round() / 100.0;
    let list: Vec<serde_json::Value> = o
        .monitors
        .iter()
        .map(|m| {
            serde_json::json!({
                "output": m.output, "w": m.w, "h": m.h, "rate": rate(m.rate), "scale": scale,
                "rotation": "normal", "x": m.x.max(0), "y": m.y.max(0), "primary": std::ptr::eq(m, main),
            })
        })
        .collect();
    let v = serde_json::json!({
        "backend": "xrandr",
        "output": main.output,
        "w": main.w,
        "h": main.h,
        "rate": rate(main.rate),
        "global_scale": scale,
        "monitors": list,
    });
    Some(serde_json::to_string_pretty(&v).unwrap_or_default() + "\n")
}

/// Resolve the target system POSIX locale (`LANG=...`) from `plan.locale_code` and
/// `plan.region.locale`, preferring `plan.region.locale` when both map to the same canonical
/// language (preserving regional variants like `en_GB.UTF-8`), and falling back to
/// `meta.posix_locale` otherwise. Any locale missing from glibc is mapped via
/// [`crate::system::glibc_posix_locale`].
pub fn target_posix_locale(plan: &InstallPlan) -> String {
    let raw = if let Some(meta) = nfua_common_rs::i18n::try_resolve_locale(&plan.locale_code) {
        if nfua_common_rs::i18n::try_resolve_locale(&plan.region.locale).map(|m| m.code) == Some(meta.code)
            && !plan.region.locale.is_empty()
            && !crate::system::is_missing_glibc_posix_locale(&plan.region.locale)
        {
            plan.region.locale.as_str()
        } else {
            meta.posix_locale
        }
    } else {
        plan.region.locale.as_str()
    };
    crate::system::glibc_posix_locale(raw).to_string()
}

/// `~/.config/nfua/locale.json` matching `nfua_common_rs::i18n::save_locale_to` schema.
pub fn locale_json(code: &str) -> Result<String, String> {
    let meta = nfua_common_rs::i18n::try_resolve_locale(code)
        .ok_or_else(|| format!("unsupported locale: {code:?}"))?;
    Ok(serde_json::to_string_pretty(&serde_json::json!({ "locale": meta.code })).unwrap_or_default() + "\n")
}

/// Write `/home/<user>/.config/nfua/locale.json` under `root` using
/// `nfua_common_rs::i18n::save_locale_to`.
pub fn write_target_user_locale(root: &Path, plan: &InstallPlan) -> Result<String, String> {
    let rel = format!("home/{}/.config/nfua/locale.json", plan.account.username);
    let dst = root.join(&rel);
    nfua_common_rs::i18n::save_locale_to(&dst, &plan.locale_code)?;
    Ok(format!("/{rel}"))
}

/// Return `/etc/environment.d/65-nfua-ime.conf` body when `plan.install_lang_extras` is enabled
/// for a locale requiring Fcitx5 IME.
pub fn ime_environment_conf_for_plan(plan: &InstallPlan) -> Option<&'static str> {
    if !plan.install_lang_extras {
        return None;
    }
    let pack = crate::system::language_extra_pack(&plan.locale_code)?;
    crate::system::ime_environment_conf(&pack)
}

/// Write `/etc/environment.d/65-nfua-ime.conf`, `/etc/skel/.config/environment.d/65-nfua-ime.conf`,
/// and `/home/<user>/.config/environment.d/65-nfua-ime.conf` below `root` when
/// `plan.install_lang_extras` is enabled for a locale requiring Fcitx5 IME.
pub fn write_target_ime_env(root: &Path, plan: &InstallPlan) -> Result<Vec<String>, String> {
    let Some(body) = ime_environment_conf_for_plan(plan) else {
        return Ok(Vec::new());
    };
    let name = crate::system::IME_DROPIN_FILENAME;
    let rels = [
        format!("etc/environment.d/{name}"),
        format!("etc/skel/.config/environment.d/{name}"),
        format!("home/{}/.config/environment.d/{name}", plan.account.username),
    ];
    let mut written = Vec::new();
    for rel in rels {
        write(root, &rel, body.as_bytes(), 0o644, &mut written)?;
    }
    Ok(written)
}

/// Files for the new user's home, relative to it, with their contents: the session keyboard,
/// the chosen UI locale, and the look and display chosen on the wizard's first page.
pub fn user_home_files(plan: &InstallPlan) -> Vec<(String, String)> {
    let mut out = vec![(".config/nfua/session/keyboard.json".to_string(), session_keyboard_json(&plan.region))];
    if let Ok(lj) = locale_json(&plan.locale_code) {
        out.push((".config/nfua/locale.json".into(), lj));
    }
    if let Some(s) = plan.oobe.scale {
        out.push((".config/nfua/shell/scale.json".into(), scale_json(s)));
    }
    if let Some(t) = theme_json(&plan.oobe) {
        out.push((".config/nfua/shell/theme.json".into(), t));
    }
    if let Some(d) = display_mode_json(&plan.oobe) {
        out.push((".config/nfua/settings/display-mode.json".into(), d));
    }
    out
}

/// `(uid, gid)` of `user` in a `/etc/passwd` text.
pub fn passwd_ids(passwd: &str, user: &str) -> Option<(u32, u32)> {
    passwd.lines().find_map(|l| {
        let f: Vec<&str> = l.split(':').collect();
        (f.len() >= 4 && f[0] == user).then(|| Some((f[2].parse().ok()?, f[3].parse().ok()?)))?
    })
}

pub fn default_keyboard(r: &RegionConfig) -> String {
    let (l, v, o) = xkb_settings(r);
    format!(
        "# KEYBOARD CONFIGURATION FILE\n\n# Consult the keyboard(5) manual page.\n\n\
         XKBMODEL=\"pc105\"\nXKBLAYOUT=\"{l}\"\nXKBVARIANT=\"{v}\"\nXKBOPTIONS=\"{o}\"\n\nBACKSPACE=\"guess\"\n"
    )
}

/// `/etc/X11/xorg.conf.d/00-keyboard.conf` (no empty XkbVariant / XkbOptions lines).
pub fn xorg_keyboard_conf(r: &RegionConfig) -> String {
    let (l, v, o) = xkb_settings(r);
    let mut s = String::from(
        "# Written by the NFUA OS installer (system keyboard; Welcome and Settings change it).\n\
         Section \"InputClass\"\n        Identifier \"system-keyboard\"\n        MatchIsKeyboard \"on\"\n",
    );
    s += &format!("        Option \"XkbLayout\" \"{l}\"\n        Option \"XkbModel\" \"pc105\"\n");
    if !v.is_empty() {
        s += &format!("        Option \"XkbVariant\" \"{v}\"\n");
    }
    if !o.is_empty() {
        s += &format!("        Option \"XkbOptions\" \"{o}\"\n");
    }
    s + "EndSection\n"
}

/// `/etc/adjtime` that reads the hardware clock as local time, keeping valid drift lines.
pub fn adjtime_local(existing: Option<&str>) -> String {
    let mut l1 = "0.0 0 0.0".to_string();
    let mut l2 = "0".to_string();
    if let Some(e) = existing {
        let mut it = e.lines();
        let a = it.next().unwrap_or("");
        let b = it.next().unwrap_or("");
        if !a.is_empty() && a.chars().all(|c| c.is_ascii_digit() || ". -".contains(c)) {
            l1 = a.to_string();
        }
        if !b.is_empty() && b.chars().all(|c| c.is_ascii_digit()) {
            l2 = b.to_string();
        }
    }
    format!("{l1}\n{l2}\nLOCAL\n")
}

/// Systems that keep the hardware clock in local time (own boot manager: os-prober type
/// `chain` or `efi`), as "device (name)".
pub fn local_rtc_systems(entries: &[crate::probe::OsProberEntry]) -> Vec<String> {
    entries
        .iter()
        .filter(|e| e.kind == "chain" || e.kind == "efi")
        .map(|e| format!("{} ({})", e.device, e.long_name))
        .collect()
}

// ---------------------------------------------------------------------------------------------
// LightDM, sudoers, GRUB

/// Set (`Some`) or remove (`None`) keys in an INI section, keeping everything else; the section
/// is appended when missing.
pub fn set_ini_keys(existing: &str, section: &str, keys: &[(&str, Option<&str>)]) -> String {
    let header = format!("[{section}]");
    let mut out: Vec<String> = Vec::new();
    let mut in_sec = false;
    let mut seen_sec = false;
    let mut written: HashSet<String> = HashSet::new();
    let flush = |out: &mut Vec<String>, written: &mut HashSet<String>| {
        // insert missing keys before trailing blank lines of the section
        let mut at = out.len();
        while at > 0 && out[at - 1].trim().is_empty() {
            at -= 1;
        }
        for (k, v) in keys {
            if let Some(v) = v {
                if written.insert(k.to_string()) {
                    out.insert(at, format!("{k}={v}"));
                    at += 1;
                }
            }
        }
    };
    for line in existing.lines() {
        let t = line.trim();
        if t.starts_with('[') && t.ends_with(']') {
            if in_sec {
                flush(&mut out, &mut written);
            }
            in_sec = t == header;
            seen_sec |= in_sec;
            out.push(line.to_string());
            continue;
        }
        if in_sec {
            // active lines of the keys are replaced (first) or dropped; comments stay as they are
            let key = t.split('=').next().unwrap_or("").trim();
            if let Some((k, v)) = keys.iter().find(|(k, _)| !t.starts_with('#') && *k == key) {
                if let Some(v) = v {
                    if written.insert(k.to_string()) {
                        out.push(format!("{k}={v}"));
                    }
                }
                continue;
            }
        }
        out.push(line.to_string());
    }
    if in_sec {
        flush(&mut out, &mut written);
    }
    if !seen_sec {
        if out.last().is_some_and(|l| !l.trim().is_empty()) {
            out.push(String::new());
        }
        out.push(header);
        flush(&mut out, &mut written);
    }
    let mut s = out.join("\n");
    s.push('\n');
    s
}

/// `/etc/lightdm/lightdm.conf` (it wins over conf.d): NFUA greeter + session, autologin.
pub fn lightdm_conf(existing: Option<&str>, greeter: &str, autologin_user: Option<&str>) -> String {
    let base = existing.unwrap_or("# LightDM settings of the installed system (NFUA OS installer).\n");
    set_ini_keys(
        base,
        "Seat:*",
        &[
            ("greeter-session", Some(greeter)),
            ("user-session", Some(SESSION)),
            ("autologin-user", autologin_user),
            ("autologin-user-timeout", autologin_user.map(|_| "0")),
            ("autologin-session", autologin_user.map(|_| SESSION)),
        ],
    )
}

pub fn sudoers_dropin() -> String {
    "# Members of the sudo group may administer this computer (NFUA OS installer).\n%sudo ALL=(ALL:ALL) ALL\n".into()
}

/// Remove `mitigations=off` from a `GRUB_CMDLINE_LINUX(_DEFAULT)=` line (other lines unchanged).
pub fn strip_mitigations_off(line: &str) -> String {
    let t = line.trim_start();
    let t = t.strip_prefix("export ").map(str::trim_start).unwrap_or(t);
    if !(t.starts_with("GRUB_CMDLINE_LINUX=") || t.starts_with("GRUB_CMDLINE_LINUX_DEFAULT=")) {
        return line.to_string();
    }
    let Some((k, v)) = line.split_once('=') else { return line.to_string() };
    let (q, inner) = match v.chars().next() {
        Some(c @ ('"' | '\'')) if v.len() >= 2 && v.ends_with(c) => (c.to_string(), &v[1..v.len() - 1]),
        _ => (String::new(), v),
    };
    let kept: Vec<&str> = inner.split_whitespace().filter(|w| *w != "mitigations=off").collect();
    format!("{k}={q}{}{q}", kept.join(" "))
}

/// The shipped GRUB defaults (only for keys the file lacks).
pub const GRUB_DEFAULTS: &[(&str, &str)] = &[
    ("GRUB_DEFAULT", "0"),
    ("GRUB_TIMEOUT", "5"),
    ("GRUB_DISABLE_SUBMENU", "false"),
    ("GRUB_TERMINAL_OUTPUT", "\"console\""),
    ("GRUB_DISABLE_RECOVERY", "false"),
];

/// Ensure `KEYMAP=y` is enabled in `/etc/initramfs-tools/initramfs.conf` so the user's configured
/// console keymap loads before the cryptsetup unlock prompt.
pub fn update_initramfs_keymap(existing: &str) -> String {
    let mut out = String::new();
    let mut wrote = false;
    for line in existing.lines() {
        let bare = line.trim_start().trim_start_matches('#').trim_start();
        if bare.starts_with("KEYMAP=") {
            if !wrote {
                out += "KEYMAP=y\n";
                wrote = true;
            }
            continue;
        }
        out += line;
        out.push('\n');
    }
    if !wrote {
        if !out.is_empty() && !out.ends_with('\n') {
            out.push('\n');
        }
        out += "KEYMAP=y\n";
    }
    out
}

/// `/etc/default/grub` of the target: distributor and os-prober set, `quiet splash` when no
/// kernel line exists, missing defaults appended, `mitigations=off` removed, and when
/// `dual_boot` is true `GRUB_TIMEOUT_STYLE=menu` + `GRUB_TIMEOUT=5` forced so other OSes stay
/// reachable at boot.
pub fn update_grub_default_with(existing: &str, dual_boot: bool) -> String {
    let mut out = String::new();
    let mut have: HashSet<String> = HashSet::new();
    let mut forced: Vec<(&str, String)> = vec![
        ("GRUB_DISTRIBUTOR", format!("\"{DISTRIBUTOR}\"")),
        ("GRUB_DISABLE_OS_PROBER", "false".into()),
    ];
    if dual_boot {
        forced.push(("GRUB_TIMEOUT_STYLE", "menu".into()));
        forced.push(("GRUB_TIMEOUT", "5".into()));
    }
    for line in existing.lines() {
        let t = line.trim_start();
        let key = t.split('=').next().unwrap_or("").trim();
        let active = !t.starts_with('#') && t.contains('=');
        if active {
            have.insert(key.to_string());
        }
        if let Some((k, v)) = forced.iter().find(|(k, _)| *k == key || (t.starts_with('#') && t.trim_start_matches('#').trim().starts_with(&format!("{k}=")))) {
            if have.insert(format!("forced:{k}")) {
                out += &format!("{k}={v}\n");
            }
            continue;
        }
        out += &strip_mitigations_off(line);
        out.push('\n');
    }
    let mut add = String::new();
    for (k, v) in &forced {
        if have.insert(format!("forced:{k}")) {
            have.insert((*k).to_string());
            add += &format!("{k}={v}\n");
        }
    }
    if !have.contains("GRUB_CMDLINE_LINUX_DEFAULT") {
        add += "GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"\n";
    }
    if !have.contains("GRUB_CMDLINE_LINUX") {
        add += "GRUB_CMDLINE_LINUX=\"\"\n";
    }
    for (k, v) in GRUB_DEFAULTS {
        if !have.contains(*k) && !have.contains(&format!("forced:{k}")) {
            add += &format!("{k}={v}\n");
        }
    }
    if !add.is_empty() {
        if !out.is_empty() && !out.ends_with("\n\n") {
            out.push('\n');
        }
        out += "# NFUA OS installer\n";
        out += &add;
    }
    out
}

pub fn update_grub_default(existing: &str) -> String {
    update_grub_default_with(existing, false)
}

/// `/etc/default/grub.d/50-nfua.cfg` (written only when the image has none): other systems are
/// listed in the boot menu.
pub fn grub_osprober_dropin() -> String {
    "# NFUA OS: list the other systems of this computer in the boot menu.\nGRUB_DISABLE_OS_PROBER=false\n".into()
}

/// `EFI/ubuntu/BOOTX64.CSV` (shim's fallback rebuilds a lost entry from it): UCS-2 LE with BOM.
pub fn bootx64_csv() -> Vec<u8> {
    let text = format!("shimx64.efi,{DISTRIBUTOR},,This is the boot entry for {DISTRIBUTOR}\n");
    let mut out = vec![0xFF, 0xFE];
    for u in text.encode_utf16() {
        out.extend_from_slice(&u.to_le_bytes());
    }
    out
}

/// Firmware entries to replace: on the target EFI partition (GPT: its PARTUUID; MBR: disk
/// signature `xxxxxxxx-NN` + partition number) AND (starting our shim OR labelled NFUA OS).
/// Entries of any other partition belong to other systems and are never returned.
pub fn efibootmgr_our_entries(out: &str, partuuid: &str, partnum: u32) -> Vec<String> {
    fn hex(x: &str) -> String {
        x.trim_start_matches("0x").trim_start_matches('0').to_string()
    }
    let uuid = partuuid.to_ascii_lowercase();
    let mbr = uuid.len() == 11 && uuid.as_bytes()[8] == b'-';
    let shim = format!("\\efi\\{EFI_BOOTLOADER_ID}\\shimx64.efi");
    let mut ids = Vec::new();
    for line in out.lines() {
        let Some(rest) = line.strip_prefix("Boot") else { continue };
        let id = rest.get(..4).unwrap_or("");
        if id.len() != 4 || !id.chars().all(|c| c.is_ascii_hexdigit()) {
            continue;
        }
        let after = rest.get(4..).unwrap_or("").trim_start_matches('*').trim_start();
        let (label, path) = match after.split_once('\t') {
            Some((l, p)) => (l.trim_end(), p.to_ascii_lowercase()),
            None => (after.trim_end(), String::new()),
        };
        let mine = if mbr {
            path.find("hd(").and_then(|i| {
                let seg = &path[i + 3..];
                let seg = &seg[..seg.find(')')?];
                let f: Vec<&str> = seg.split(',').collect();
                (f.len() >= 3 && f[1] == "mbr").then(|| f[0] == partnum.to_string() && hex(f[2]) == hex(&uuid[..8]))
            }) == Some(true)
        } else {
            path.contains(&format!(",gpt,{uuid},"))
        };
        if mine && (path.contains(&shim) || label == DISTRIBUTOR) {
            ids.push(id.to_string());
        }
    }
    ids
}

/// File system ids a GRUB stub config searches for (`search.fs_uuid ...`): lower case; empty
/// when the stub names none.
pub fn grub_stub_fs_ids(cfg: &str) -> Vec<String> {
    let mut ids = Vec::new();
    for line in cfg.lines().filter(|l| l.to_ascii_lowercase().contains("search")) {
        for tok in line.split(|c: char| !(c.is_ascii_hexdigit() || c == '-')) {
            let t = tok.to_ascii_lowercase();
            let parts: Vec<usize> = t.split('-').map(str::len).collect();
            let hexonly = t.chars().all(|c| c.is_ascii_hexdigit() || c == '-');
            if hexonly && (parts == [8, 4, 4, 4, 12] || parts == [4, 4] || parts == [16]) && !ids.contains(&t) {
                ids.push(t);
            }
        }
    }
    ids
}

// ---------------------------------------------------------------------------------------------
// packages

/// Packages dpkg lists as installed (`Status: ... installed`) in a dpkg status file.
pub fn parse_dpkg_installed(status: &str) -> HashSet<String> {
    status
        .split("\n\n")
        .filter_map(|block| {
            let mut pkg = None;
            let mut ok = false;
            for l in block.lines() {
                if let Some(p) = l.strip_prefix("Package: ") {
                    pkg = Some(p.trim().to_string());
                } else if let Some(s) = l.strip_prefix("Status: ") {
                    ok = s.trim().ends_with(" installed");
                }
            }
            pkg.filter(|_| ok)
        })
        .collect()
}

/// Package names of a list file (comments and blanks skipped, `:amd64` dropped).
pub fn parse_package_list(text: &str) -> Vec<String> {
    text.lines()
        .map(|l| l.split('#').next().unwrap_or("").trim())
        .filter(|l| !l.is_empty())
        .flat_map(|l| l.split_whitespace())
        .map(|p| p.trim_end_matches(":amd64").to_string())
        .filter(|p| p.chars().all(|c| c.is_ascii_alphanumeric() || "+-.:".contains(c)))
        .collect()
}

/// What `apt-get purge` gets: the live medium's list (or the fallback) plus this installer,
/// only the ones installed in the target, in list order, no duplicates.
pub fn live_removal_packages(list: Option<&str>, installed: &HashSet<String>) -> Vec<String> {
    let mut pkgs = match list {
        Some(t) => parse_package_list(t),
        None => FALLBACK_LIVE_PACKAGES.iter().map(|s| s.to_string()).collect(),
    };
    pkgs.extend(ALWAYS_REMOVE.iter().map(|s| s.to_string()));
    let mut seen = HashSet::new();
    pkgs.into_iter().filter(|p| installed.contains(p) && seen.insert(p.clone())).collect()
}

/// Live-only paths to delete (absolute paths only, no `..`).
pub fn live_removal_files(list: Option<&str>) -> Vec<String> {
    let items: Vec<String> = match list {
        Some(t) => t.lines().map(|l| l.trim().to_string()).collect(),
        None => FALLBACK_LIVE_FILES.iter().map(|s| s.to_string()).collect(),
    };
    items.into_iter().filter(|p| p.starts_with('/') && p.len() > 1 && !p.split('/').any(|c| c == "..")).collect()
}

// ---------------------------------------------------------------------------------------------
// graphics driver (NVIDIA image only)

/// NVIDIA driver package names (`nvidia-*`, `libnvidia-*`, ...).
pub fn is_nvidia_package(p: &str) -> bool {
    ["nvidia-", "libnvidia-", "linux-modules-nvidia-", "linux-objects-nvidia-", "linux-signatures-nvidia-", "xserver-xorg-video-nvidia"]
        .iter()
        .any(|pre| p.starts_with(pre))
        || p == "nfua-os-nvidia"
}

/// The PCI modalias patterns the installed NVIDIA driver supports (its `Modaliases:` field).
pub fn nvidia_modaliases(status: &str) -> Vec<String> {
    let mut out = Vec::new();
    for block in status.split("\n\n") {
        let (mut pkg, mut ok, mut ma) = ("", false, "");
        for l in block.lines() {
            if let Some(p) = l.strip_prefix("Package: ") {
                pkg = p.trim();
            } else if let Some(s) = l.strip_prefix("Status: ") {
                ok = s.trim().ends_with(" installed");
            } else if let Some(m) = l.strip_prefix("Modaliases: ") {
                ma = m;
            }
        }
        if !ok || !is_nvidia_package(pkg) || ma.is_empty() {
            continue;
        }
        for item in ma.split(',') {
            let it = item.trim().trim_start_matches("nvidia(").trim_end_matches(')');
            if it.starts_with("pci:") && it.chars().all(|c| c.is_ascii_alphanumeric() || c == ':' || c == '*') {
                out.push(it.to_string());
            }
        }
    }
    out
}

/// Shell-style match with `*` only (the modalias patterns).
pub fn glob_match(pat: &str, s: &str) -> bool {
    let (p, t) = (pat.as_bytes(), s.as_bytes());
    let (mut pi, mut ti, mut star, mut mark) = (0, 0, None, 0);
    while ti < t.len() {
        if pi < p.len() && p[pi] == t[ti] {
            pi += 1;
            ti += 1;
        } else if pi < p.len() && p[pi] == b'*' {
            star = Some(pi);
            mark = ti;
            pi += 1;
        } else if let Some(sp) = star {
            pi = sp + 1;
            mark += 1;
            ti = mark;
        } else {
            return false;
        }
    }
    p[pi..].iter().all(|c| *c == b'*')
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PciDisplay {
    pub slot: String,
    pub vendor: String,
    pub class: String,
    pub driver: Option<String>,
    pub modalias: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GpuDriverDecision {
    /// The image carries no NVIDIA driver list: nothing to do.
    NoDriverImage,
    Keep { reason: String },
    Remove { reason: String },
}

/// Keep the NVIDIA driver when an NVIDIA display device is driven by it, or (no
/// `nfua.freegpu`) when an unbound NVIDIA device is one the driver supports; otherwise remove.
pub fn gpu_driver_decision(
    has_list: bool,
    devices: &[PciDisplay],
    nvidia_proc_gpus: bool,
    cmdline: &str,
    patterns: &[String],
) -> GpuDriverDecision {
    if !has_list {
        return GpuDriverDecision::NoDriverImage;
    }
    let words: Vec<&str> = cmdline.split_whitespace().collect();
    let freegpu = words.contains(&"nfua.freegpu");
    let safe = words.contains(&"nomodeset");
    let nv: Vec<&PciDisplay> = devices
        .iter()
        .filter(|d| d.vendor == "0x10de" && (d.class.starts_with("0x0300") || d.class.starts_with("0x0302")))
        .collect();
    if nv.iter().any(|d| d.driver.as_deref() == Some("nvidia")) || nvidia_proc_gpus {
        return GpuDriverDecision::Keep { reason: "an NVIDIA display device is driven by the NVIDIA driver".into() };
    }
    if !freegpu {
        if let Some(d) = nv.iter().find(|d| !d.modalias.is_empty() && patterns.iter().any(|p| glob_match(p, &d.modalias))) {
            let why = if safe { "Safe Graphics (nomodeset)" } else { "driver not bound in the live session" };
            return GpuDriverDecision::Keep { reason: format!("supported NVIDIA card {} ({why})", d.slot) };
        }
    }
    let reason = if nv.is_empty() {
        "no NVIDIA display device on this computer".to_string()
    } else if freegpu {
        "the open-source graphics entry (nfua.freegpu) was chosen".to_string()
    } else {
        "the NVIDIA device is not one the image's driver supports (the free driver stays)".to_string()
    };
    GpuDriverDecision::Remove { reason }
}

/// NVIDIA leftover globs (relative to the target) that a purge can leave behind.
pub const NVIDIA_LEFTOVER_DIRS: &[&str] = &[
    "etc/modprobe.d",
    "usr/lib/modprobe.d",
    "etc/X11/xorg.conf.d",
    "usr/share/X11/xorg.conf.d",
    "etc/udev/rules.d",
    "usr/lib/udev/rules.d",
    "etc/lightdm/lightdm.conf.d",
    "usr/share/lightdm/lightdm.conf.d",
    "etc/initramfs-tools/hooks",
    "etc/initramfs-tools/conf.d",
    "usr/share/initramfs-tools/hooks",
    "usr/lib/systemd/system-sleep",
];

// ---------------------------------------------------------------------------------------------
// the whole configuration tree

/// What [`write_config_tree`] needs besides the plan.
#[derive(Debug, Clone)]
pub struct ConfigInputs<'a> {
    pub plan: &'a InstallPlan,
    pub fstab: FstabSpec,
    /// Greeter session name (`nfua-greeter`, or the stock one when the image lacks it).
    pub greeter: String,
    /// Outer LUKS2 partition UUID when full-disk encryption is enabled (`None` otherwise).
    pub luks_uuid: Option<String>,
    /// True when installing alongside another OS (forces visible 5 s GRUB menu).
    pub dual_boot: bool,
}

/// The greeter to use: the NFUA greeter when the target has it.
pub fn pick_greeter(root: &Path) -> String {
    if root.join("usr/share/xgreeters/nfua-greeter.desktop").exists() {
        GREETER.into()
    } else if root.join("usr/share/xgreeters/lightdm-gtk-greeter.desktop").exists() {
        FALLBACK_GREETER.into()
    } else {
        GREETER.into()
    }
}

fn atomic_tmp_seq() -> u64 {
    static SEQ: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
    SEQ.fetch_add(1, std::sync::atomic::Ordering::Relaxed)
}

/// Atomically create/replace `p` without following symlinks at `p`: starts at `0600` (`O_EXCL | O_NOFOLLOW`),
/// sets `mode`, fsyncs, and renames into place.
pub(crate) fn write_atomic_secure(p: &Path, data: &[u8], mode: u32) -> Result<(), String> {
    use std::io::Write as _;
    use std::os::unix::fs::{OpenOptionsExt as _, PermissionsExt as _};
    match std::fs::symlink_metadata(p) {
        Ok(m) if m.file_type().is_symlink() => {
            return Err(format!("refusing to write through symlink {}", p.display()));
        }
        Ok(m) if m.is_dir() => {
            return Err(format!("refusing to overwrite directory {}", p.display()));
        }
        Ok(_) => {}
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {}
        Err(e) => return Err(format!("stat {}: {e}", p.display())),
    }
    let dir = p.parent().ok_or_else(|| format!("no parent for {}", p.display()))?;
    std::fs::create_dir_all(dir).map_err(|e| format!("mkdir {}: {e}", dir.display()))?;
    let name = p.file_name().and_then(|n| n.to_str()).unwrap_or("file");
    let tmp = dir.join(format!(".{name}.nfua-new.{}.{}", std::process::id(), atomic_tmp_seq()));
    let res = (|| -> Result<(), String> {
        let mut f = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC)
            .open(&tmp)
            .map_err(|e| format!("create {}: {e}", tmp.display()))?;
        f.write_all(data).map_err(|e| format!("write {}: {e}", tmp.display()))?;
        f.set_permissions(std::fs::Permissions::from_mode(mode))
            .map_err(|e| format!("chmod {}: {e}", tmp.display()))?;
        f.sync_all().map_err(|e| format!("sync {}: {e}", tmp.display()))?;
        drop(f);
        std::fs::rename(&tmp, p).map_err(|e| format!("rename {}: {e}", p.display()))?;
        Ok(())
    })();
    if res.is_err() {
        let _ = std::fs::remove_file(&tmp);
    }
    res
}

fn write(root: &Path, rel: &str, data: &[u8], mode: u32, written: &mut Vec<String>) -> Result<(), String> {
    let p = root.join(rel);
    write_atomic_secure(&p, data, mode)?;
    written.push(format!("/{rel}"));
    Ok(())
}

fn read(root: &Path, rel: &str) -> Option<String> {
    std::fs::read_to_string(root.join(rel)).ok()
}

/// Write every generated configuration file below `root` (the mounted target, or a fake root
/// in tests): fstab, hostname, hosts, locale, locale.gen, timezone + localtime link, keyboard
/// (console and X), LightDM, sudoers, GRUB defaults; remove stale per-user Welcome markers from
/// /etc/skel so every new user gets Welcome at the first sign-in. Returns the paths written.
pub fn write_config_tree(root: &Path, inp: &ConfigInputs) -> Result<Vec<String>, String> {
    let plan = inp.plan;
    let a = &plan.account;
    let r = &plan.region;
    let mut w = Vec::new();
    write(root, "etc/fstab", fstab(&inp.fstab).as_bytes(), 0o644, &mut w)?;
    if let Some(lu) = &inp.luks_uuid {
        write(root, "etc/crypttab", crypttab(CRYPT_MAPPER_NAME, lu).as_bytes(), 0o644, &mut w)?;
        let km = update_initramfs_keymap(&read(root, "etc/initramfs-tools/initramfs.conf").unwrap_or_default());
        write(root, "etc/initramfs-tools/initramfs.conf", km.as_bytes(), 0o644, &mut w)?;
        if inp.fstab.boot_uuid.is_none() {
            // Only needed if /boot itself is encrypted; with separate unencrypted /boot, UEFI
            // signed GRUB loads kernels/initrds directly without needing cryptodisk/argon2.
            write(root, "etc/default/grub.d/60-nfua-luks.cfg", grub_cryptodisk_dropin().as_bytes(), 0o644, &mut w)?;
        } else {
            let _ = std::fs::remove_file(root.join("etc/default/grub.d/60-nfua-luks.cfg"));
        }
    }
    write(root, "etc/hostname", hostname_file(&a.hostname).as_bytes(), 0o644, &mut w)?;
    write(root, "etc/hosts", hosts_file(&a.hostname).as_bytes(), 0o644, &mut w)?;
    let posix_locale = target_posix_locale(plan);
    write(root, "etc/default/locale", default_locale(&posix_locale).as_bytes(), 0o644, &mut w)?;
    let lg = update_locale_gen(&read(root, "etc/locale.gen").unwrap_or_default(), &[posix_locale.as_str()]);
    write(root, "etc/locale.gen", lg.as_bytes(), 0o644, &mut w)?;
    write(root, "etc/timezone", timezone_file(&r.timezone).as_bytes(), 0o644, &mut w)?;
    let lt = root.join("etc/localtime");
    let _ = std::fs::remove_file(&lt);
    std::os::unix::fs::symlink(localtime_target(&r.timezone), &lt).map_err(|e| format!("symlink {}: {e}", lt.display()))?;
    w.push("/etc/localtime".into());
    write(root, "etc/default/keyboard", default_keyboard(r).as_bytes(), 0o644, &mut w)?;
    write(root, "etc/X11/xorg.conf.d/00-keyboard.conf", xorg_keyboard_conf(r).as_bytes(), 0o644, &mut w)?;
    let auto = a.autologin.then_some(a.username.as_str());
    let ld = lightdm_conf(read(root, "etc/lightdm/lightdm.conf").as_deref(), &inp.greeter, auto);
    write(root, "etc/lightdm/lightdm.conf", ld.as_bytes(), 0o644, &mut w)?;
    write(root, "etc/sudoers.d/10-installer", sudoers_dropin().as_bytes(), 0o440, &mut w)?;
    let g = update_grub_default_with(&read(root, "etc/default/grub").unwrap_or_default(), inp.dual_boot);
    write(root, "etc/default/grub", g.as_bytes(), 0o644, &mut w)?;
    if !root.join("etc/default/grub.d/50-nfua.cfg").exists() {
        write(root, "etc/default/grub.d/50-nfua.cfg", grub_osprober_dropin().as_bytes(), 0o644, &mut w)?;
    }
    // other drop-ins of the image: the kernel line keeps the mitigations on; dual-boot keeps menu visible
    if let Ok(rd) = std::fs::read_dir(root.join("etc/default/grub.d")) {
        let mut files: Vec<PathBuf> = rd.flatten().map(|e| e.path()).filter(|p| p.extension().is_some_and(|x| x == "cfg")).collect();
        files.sort();
        for f in files {
            let Ok(t) = std::fs::read_to_string(&f) else { continue };
            let fixed: String = t
                .lines()
                .map(|l| {
                    let mut s = strip_mitigations_off(l);
                    if inp.dual_boot {
                        let trim = s.trim_start();
                        if trim.starts_with("GRUB_TIMEOUT_STYLE=") {
                            s = "GRUB_TIMEOUT_STYLE=menu".to_string();
                        } else if trim.starts_with("GRUB_TIMEOUT=") {
                            s = "GRUB_TIMEOUT=5".to_string();
                        }
                    }
                    s + "\n"
                })
                .collect();
            if fixed != t && !(t.ends_with('\n') && fixed == t) {
                let rel = f.strip_prefix(root).unwrap_or(&f).to_string_lossy().to_string();
                write(root, &rel, fixed.as_bytes(), 0o644, &mut w)?;
            }
        }
    }
    let _ = std::fs::remove_file(root.join("etc/skel/.config/nfua/welcome/done"));
    let skel_locale = root.join("etc/skel/.config/nfua/locale.json");
    nfua_common_rs::i18n::save_locale_to(&skel_locale, &plan.locale_code)?;
    w.push("/etc/skel/.config/nfua/locale.json".into());
    Ok(w)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::plan::tests::plan;
    use crate::plan::TargetMode;
    use crate::testutil::TempDir;

    fn region(l: &str, x: Option<&str>) -> RegionConfig {
        RegionConfig {
            locale: "uk_UA.UTF-8".into(),
            timezone: "Europe/Kyiv".into(),
            kb_layout: l.into(),
            kb_extra: x.map(Into::into),
            kb_switch: crate::plan::default_kb_switch(),
        }
    }

    #[test]
    fn fstab_btrfs_subvolumes() {
        let s = fstab(&FstabSpec {
            root_uuid: "R".into(),
            root_fstype: "btrfs".into(),
            btrfs_subvols: true,
            boot_uuid: Some("BOOT-EXT4".into()),
            efi_uuid: Some("ABCD-1234".into()),
            home: None,
        });
        assert!(s.contains("UUID=R\t/\tbtrfs\tdefaults,noatime,compress=zstd:1,subvol=@\t0\t0\n"));
        assert!(s.contains("UUID=R\t/home\tbtrfs\tdefaults,noatime,compress=zstd:1,subvol=@home\t0\t0\n"));
        assert!(s.contains("UUID=R\t/var/log\tbtrfs\tdefaults,noatime,compress=zstd:1,subvol=@log\t0\t0\n"));
        assert!(s.contains("UUID=R\t/var/lib/nfua-restore/snapshots\tbtrfs\tdefaults,noatime,compress=zstd:1,subvol=@restore,nosuid,nodev\t0\t0\n"));
        assert!(s.contains("UUID=BOOT-EXT4\t/boot\text4\tdefaults\t0\t2\n"));
        assert!(s.contains("UUID=ABCD-1234\t/boot/efi\tvfat\tdefaults,umask=0077\t0\t2\n"));
        assert!(!s.contains("subvolid"), "subvolumes by name only");
        assert!(!s.contains("swap\t"), "no swap line (zram)");
    }

    #[test]
    fn fstab_ext4_bios_and_home() {
        let s = fstab(&FstabSpec {
            root_uuid: "R4".into(),
            root_fstype: "ext4".into(),
            btrfs_subvols: false,
            boot_uuid: None,
            efi_uuid: None,
            home: Some(("H".into(), "ext4".into())),
        });
        assert!(s.contains("UUID=R4\t/\text4\tdefaults,noatime,errors=remount-ro\t0\t1\n"));
        assert!(s.contains("UUID=H\t/home\text4\tdefaults,noatime\t0\t2\n"));
        assert!(!s.contains("/boot/efi"));
        // btrfs root + separate home: no @home line
        let s = fstab(&FstabSpec {
            root_uuid: "R".into(),
            root_fstype: "btrfs".into(),
            btrfs_subvols: true,
            boot_uuid: None,
            efi_uuid: None,
            home: Some(("H".into(), "btrfs".into())),
        });
        assert!(!s.contains("subvol=@home"));
        assert!(s.contains("UUID=H\t/home\tbtrfs\tdefaults,noatime,compress=zstd:1\t0\t0"));
        // kept btrfs without our layout
        let s = fstab(&FstabSpec { root_uuid: "K".into(), root_fstype: "btrfs".into(), btrfs_subvols: false, boot_uuid: None, efi_uuid: None, home: None });
        assert!(s.contains("UUID=K\t/\tbtrfs\tdefaults,noatime,compress=zstd:1\t0\t0") && !s.contains("subvol="));
    }

    #[test]
    fn identity_files() {
        assert_eq!(hostname_file("anna-pc"), "anna-pc\n");
        let h = hosts_file("anna-pc");
        assert!(h.starts_with("127.0.0.1\tlocalhost\n127.0.1.1\tanna-pc\n"));
        assert!(h.contains("::1\tlocalhost ip6-localhost ip6-loopback"));
        assert_eq!(default_locale("uk_UA.UTF-8"), "LANG=uk_UA.UTF-8\n");
        assert_eq!(timezone_file("Europe/Kyiv"), "Europe/Kyiv\n");
        assert_eq!(localtime_target("Europe/Kyiv"), "/usr/share/zoneinfo/Europe/Kyiv");
    }

    #[test]
    fn locale_gen() {
        let src = "# header\n# de_DE.UTF-8 UTF-8\n# en_US.UTF-8 UTF-8\nen_US.UTF-8 UTF-8\n# en_US ISO-8859-1\n";
        let out = update_locale_gen(src, &["de_DE.UTF-8"]);
        assert!(out.starts_with("# header\nde_DE.UTF-8 UTF-8\nen_US.UTF-8 UTF-8\n# en_US ISO-8859-1\n"), "{out}");
        assert_eq!(out.matches("en_US.UTF-8 UTF-8").count(), 1, "no duplicate");
        assert!(out.ends_with("uk_UA.UTF-8 UTF-8\n"), "missing ones appended");
        let out = update_locale_gen("", &["fr_FR.UTF-8"]);
        assert_eq!(out, "en_US.UTF-8 UTF-8\nuk_UA.UTF-8 UTF-8\nfr_FR.UTF-8 UTF-8\n");
    }

    #[test]
    fn keyboard_files() {
        let k = default_keyboard(&region("us", Some("ua")));
        // default switch: Ctrl+Shift on release, done by the session: never a grp: option
        assert!(k.contains("XKBMODEL=\"pc105\"\nXKBLAYOUT=\"us,ua\"\nXKBVARIANT=\"\"\nXKBOPTIONS=\"\"\n"), "{k}");
        assert!(!k.contains("grp:"), "{k}");
        assert!(k.contains("BACKSPACE=\"guess\""));
        let k = default_keyboard(&region("us", None));
        assert!(k.contains("XKBLAYOUT=\"us\"\nXKBVARIANT=\"\"\nXKBOPTIONS=\"\"\n"));
        let k = default_keyboard(&region("us", Some("ua(winkeys)")));
        assert!(k.contains("XKBLAYOUT=\"us,ua\"\nXKBVARIANT=\",winkeys\""));
        let x = xorg_keyboard_conf(&region("us", Some("ua")));
        assert!(x.contains("Option \"XkbLayout\" \"us,ua\""));
        assert!(!x.contains("XkbOptions") && !x.contains("grp:"), "release switch: no XKB group option: {x}");
        let mut alt = region("us", Some("ua"));
        alt.kb_switch = "alt_shift_release".into();
        assert!(!default_keyboard(&alt).contains("grp:"));
        let mut win = region("us", Some("ua"));
        win.kb_switch = "grp:win_space_toggle".into();
        assert!(default_keyboard(&win).contains("XKBOPTIONS=\"grp:win_space_toggle\""));
        assert!(xorg_keyboard_conf(&win).contains("Option \"XkbOptions\" \"grp:win_space_toggle\""));
        let mut none = region("us", Some("ua"));
        none.kb_switch = String::new();
        assert!(!default_keyboard(&none).contains("grp:"));
        assert!(!x.contains("XkbVariant"), "no empty XkbVariant line");
        let x = xorg_keyboard_conf(&region("de", Some("de")));
        assert!(x.contains("\"de\"") && !x.contains("grp:"), "same layout twice is one layout");
        assert_eq!(split_layout("ua(phonetic)"), ("ua", "phonetic"));
    }

    #[test]
    fn user_home_files_session_keyboard_and_look() {
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.region.kb_extra = Some("ua(winkeys)".into());
        let files = user_home_files(&p);
        assert_eq!(files.len(), 2, "keyboard + locale.json");
        let (rel, kb) = &files[0];
        assert_eq!(rel, ".config/nfua/session/keyboard.json");
        let (loc_rel, loc_json) = &files[1];
        assert_eq!(loc_rel, ".config/nfua/locale.json");
        let loc_v: serde_json::Value = serde_json::from_str(loc_json).unwrap();
        assert_eq!(loc_v["locale"], "uk");
        let v: serde_json::Value = serde_json::from_str(kb).unwrap();
        assert_eq!(v["layouts"], serde_json::json!(["us", "ua"]));
        assert_eq!(v["variants"], serde_json::json!(["", "winkeys"]));
        assert_eq!(v["switch"], "ctrl_shift_release");
        p.oobe = crate::plan::OobeConfig {
            scale: Some(2.0),
            theme: "light".into(),
            ui_style: "modern".into(),
            apply_live_display: true,
            monitors: vec![
                crate::plan::MonitorMode { output: "eDP-1".into(), w: 3840, h: 2160, rate: 59.997, x: 0, y: 0, primary: false, mm_w: 344, mm_h: 194 },
                crate::plan::MonitorMode { output: "HDMI-A-0".into(), w: 1920, h: 1080, rate: 144.0, x: 3840, y: 0, primary: true, mm_w: 0, mm_h: 0 },
            ],
        };
        let files = user_home_files(&p);
        let get = |n: &str| -> serde_json::Value {
            serde_json::from_str(&files.iter().find(|f| f.0.ends_with(n)).unwrap_or_else(|| panic!("no {n}")).1).unwrap()
        };
        assert_eq!(get("shell/scale.json")["scale"], 2.0);
        let t = get("shell/theme.json");
        assert_eq!((t["apps"].as_str(), t["shell"].as_str(), t["ui_style"].as_str(), t["accent"].as_str()), (Some("light"), Some("light"), Some("modern"), Some("#0078d7")));
        let d = get("settings/display-mode.json");
        assert_eq!(d["backend"], "xrandr");
        assert_eq!(d["output"], "HDMI-A-0", "the primary monitor at the top level");
        assert_eq!(d["rate"], 144.0);
        assert_eq!(d["global_scale"], 2.0);
        assert_eq!(d["monitors"][0]["rate"], 60.0, "rounded to 2 decimals");
        assert_eq!(d["monitors"][0]["primary"], false);
        assert_eq!(d["monitors"][1]["primary"], true);
        assert_eq!(d["monitors"][1]["x"], 3840);
        p.oobe.apply_live_display = false;
        p.oobe.theme.clear();
        let files = user_home_files(&p);
        assert!(!files.iter().any(|f| f.0.contains("display-mode")));
        let t: serde_json::Value = serde_json::from_str(&files.iter().find(|f| f.0.ends_with("theme.json")).unwrap().1).unwrap();
        assert!(t.get("apps").is_none() && t["ui_style"] == "modern");
        assert_eq!(passwd_ids("root:x:0:0::/root:/bin/bash\nanna:x:1000:1001:Anna:/home/anna:/bin/bash\n", "anna"), Some((1000, 1001)));
        assert_eq!(passwd_ids("annab:x:1:1::/:/bin/sh\n", "anna"), None);
    }

    #[test]
    fn lightdm() {
        let fresh = lightdm_conf(None, GREETER, Some("anna"));
        assert!(fresh.contains("[Seat:*]\ngreeter-session=nfua-greeter\nuser-session=nfua\nautologin-user=anna\nautologin-user-timeout=0\nautologin-session=nfua\n"), "{fresh}");
        let no = lightdm_conf(None, GREETER, None);
        assert!(!no.contains("autologin"));
        let existing = "[LightDM]\nx=1\n\n[Seat:*]\n#autologin-user=\ngreeter-session=old\nautologin-user=live\nother=keep\n\n[XDMCPServer]\nenabled=false\n";
        let out = lightdm_conf(Some(existing), "lightdm-gtk-greeter", Some("anna"));
        assert!(out.contains("[LightDM]\nx=1\n"));
        assert!(out.contains("greeter-session=lightdm-gtk-greeter"));
        assert!(!out.contains("autologin-user=live"));
        assert_eq!(out.matches("autologin-user=anna").count(), 1);
        assert!(out.contains("other=keep"));
        assert!(out.contains("[XDMCPServer]\nenabled=false"));
        let sec = out.split("[XDMCPServer]").next().unwrap();
        assert!(sec.contains("user-session=nfua"), "missing keys land in [Seat:*]");
        let off = lightdm_conf(Some(&out), GREETER, None);
        assert!(!off.contains("autologin-user=anna") && !off.contains("autologin-session"), "{off}");
        assert!(off.contains("#autologin-user="), "comments are kept");
    }

    #[test]
    fn grub_default() {
        let stock = "# If you change this file...\nGRUB_DEFAULT=0\nGRUB_TIMEOUT_STYLE=hidden\nGRUB_TIMEOUT=0\n\
                      GRUB_DISTRIBUTOR=`( . /etc/os-release; echo ${NAME:-Base} ) 2>/dev/null || echo Base`\n\
                      GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash mitigations=off\"\nGRUB_CMDLINE_LINUX=\"\"\n#GRUB_DISABLE_OS_PROBER=false\n";
        let out = update_grub_default(stock);
        assert!(out.contains("GRUB_DISTRIBUTOR=\"NFUA OS\"\n"));
        assert!(!out.contains("os-release"));
        assert!(out.contains("GRUB_DISABLE_OS_PROBER=false\n") && !out.contains("#GRUB_DISABLE_OS_PROBER"));
        assert!(out.contains("GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"\n"), "{out}");
        assert!(out.contains("GRUB_TIMEOUT=0\n"), "existing values are kept");
        assert!(out.contains("GRUB_DISABLE_RECOVERY=false") && out.contains("GRUB_TERMINAL_OUTPUT=\"console\""));
        assert_eq!(out.matches("GRUB_DEFAULT=").count(), 1);
        assert_eq!(update_grub_default(&out), out, "idempotent");
        let empty = update_grub_default("");
        assert!(empty.contains("GRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"") && empty.contains("GRUB_TIMEOUT=5"));
        assert_eq!(strip_mitigations_off("export GRUB_CMDLINE_LINUX='mitigations=off a'"), "export GRUB_CMDLINE_LINUX='a'");
        assert_eq!(strip_mitigations_off("X=\"mitigations=off\""), "X=\"mitigations=off\"");
        let dual = update_grub_default_with(stock, true);
        assert!(dual.contains("GRUB_TIMEOUT_STYLE=menu\n"), "{dual}");
        assert!(dual.contains("GRUB_TIMEOUT=5\n"), "{dual}");
        assert!(!dual.contains("GRUB_TIMEOUT_STYLE=hidden"));
        let dual_empty = update_grub_default_with("", true);
        assert!(dual_empty.contains("GRUB_TIMEOUT_STYLE=menu\n"));
        assert_eq!(dual_empty.matches("GRUB_TIMEOUT=").count(), 1);
    }

    #[test]
    fn efi_helpers() {
        let csv = bootx64_csv();
        assert_eq!(&csv[..4], &[0xFF, 0xFE, b's', 0]);
        let back: Vec<u16> = csv[2..].chunks(2).map(|c| u16::from_le_bytes([c[0], c[1]])).collect();
        assert_eq!(String::from_utf16(&back).unwrap(), "shimx64.efi,NFUA OS,,This is the boot entry for NFUA OS\n");
        let ebm = "BootCurrent: 0001\nBootOrder: 0003,0001,0000\n\
            Boot0000* Other Boot Manager\tHD(1,GPT,1111aaaa-0000-0000-0000-000000000000,0x800,0x82000)/File(\\EFI\\Other\\boot.efi)\n\
            Boot0001* ubuntu\tHD(1,GPT,2222BBBB-0000-0000-0000-000000000000,0x800,0x100000)/File(\\EFI\\ubuntu\\shimx64.efi)\n\
            Boot0003* NFUA OS\tHD(1,GPT,2222bbbb-0000-0000-0000-000000000000,0x800,0x100000)/File(\\EFI\\ubuntu\\grubx64.efi)\n\
            Boot0004* ubuntu\tHD(2,GPT,3333cccc-0000-0000-0000-000000000000,0x800,0x100000)/File(\\EFI\\ubuntu\\shimx64.efi)\n\
            Boot0005* USB\tPciRoot(0x0)\n";
        assert_eq!(efibootmgr_our_entries(ebm, "2222bbbb-0000-0000-0000-000000000000", 1), ["0001", "0003"]);
        let mbr = "Boot0007* ubuntu\tHD(1,MBR,0x00abcdef,0x800,0x100000)/File(\\EFI\\ubuntu\\shimx64.efi)\n\
                   Boot0008* ubuntu\tHD(2,MBR,0xabcdef,0x800,0x100000)/File(\\EFI\\ubuntu\\shimx64.efi)\n";
        assert_eq!(efibootmgr_our_entries(mbr, "00abcdef-01", 1), ["0007"]);
        let stub = "search.fs_uuid 0f3a1e2b-1111-2222-3333-444455556666 root hd0,gpt2\nset prefix=($root)'/@/boot/grub'\nconfigfile $prefix/grub.cfg\n";
        assert_eq!(grub_stub_fs_ids(stub), ["0f3a1e2b-1111-2222-3333-444455556666"]);
        assert_eq!(grub_stub_fs_ids("search --fs-uuid --set=root ABCD-1234\n"), ["abcd-1234"]);
        assert!(grub_stub_fs_ids("configfile /x\n").is_empty());
    }

    #[test]
    fn packages_and_live_cleanup() {
        let status = "Package: casper\nStatus: install ok installed\n\nPackage: nfua-live\nStatus: install ok installed\n\n\
                      Package: gone\nStatus: deinstall ok config-files\n\nPackage: nfua-setup\nStatus: install ok installed\n";
        let inst = parse_dpkg_installed(status);
        assert!(inst.contains("casper") && inst.contains("nfua-live") && !inst.contains("gone"));
        let list = "casper\nnfua-live\n# comment\nlib-only-live:amd64\ngone\n";
        assert_eq!(live_removal_packages(Some(list), &inst), ["casper", "nfua-live", "nfua-setup"]);
        assert_eq!(live_removal_packages(None, &inst), ["casper", "nfua-live", "nfua-setup"]);
        assert!(live_removal_packages(Some("x; rm -rf /\n"), &inst).iter().all(|p| inst.contains(p)));
        let files = live_removal_files(Some("/usr/share/nfua-live\nrelative\n/\n/a/../etc\n/etc/xdg/autostart/x.desktop\n"));
        assert_eq!(files, ["/usr/share/nfua-live", "/etc/xdg/autostart/x.desktop"]);
        assert_eq!(live_removal_files(None).len(), FALLBACK_LIVE_FILES.len());
    }

    #[test]
    fn clock_helpers() {
        assert_eq!(adjtime_local(None), "0.0 0 0.0\n0\nLOCAL\n");
        assert_eq!(adjtime_local(Some("1.5 1700000000 0.0\n1700000000\nUTC\n")), "1.5 1700000000 0.0\n1700000000\nLOCAL\n");
        assert_eq!(adjtime_local(Some("junk!\nx\n")), "0.0 0 0.0\n0\nLOCAL\n");
        let e = crate::probe::parse_os_prober("/dev/sda1@/efi/x.efi:Other System:Other:efi\n/dev/sdb2:Linux X:LX:linux\n");
        assert_eq!(local_rtc_systems(&e), ["/dev/sda1 (Other System)"]);
    }

    #[test]
    fn gpu_decision() {
        let pats = nvidia_modaliases(
            "Package: nvidia-driver-580\nStatus: install ok installed\nModaliases: nvidia(pci:v000010DEd00002684sv*sd*bc03sc*i*, pci:v000010DEd00002204sv*sd*bc03sc*i*)\n\n\
             Package: other\nStatus: install ok installed\nModaliases: x(pci:v00008086d*sv*sd*bc03sc*i*)\n",
        );
        assert_eq!(pats.len(), 2);
        assert!(glob_match(&pats[0], "pci:v000010DEd00002684sv00001043sd00008933bc03sc00i00"));
        assert!(!glob_match(&pats[0], "pci:v000010DEd00001C82sv00001043sd00008933bc03sc00i00"));
        let dev = |drv: Option<&str>, ma: &str| PciDisplay {
            slot: "0000:01:00.0".into(),
            vendor: "0x10de".into(),
            class: "0x030000".into(),
            driver: drv.map(Into::into),
            modalias: ma.into(),
        };
        let supported = "pci:v000010DEd00002684sv00001043sd00008933bc03sc00i00";
        assert_eq!(gpu_driver_decision(false, &[], false, "", &pats), GpuDriverDecision::NoDriverImage);
        assert!(matches!(gpu_driver_decision(true, &[dev(Some("nvidia"), "")], false, "", &pats), GpuDriverDecision::Keep { .. }));
        assert!(matches!(gpu_driver_decision(true, &[dev(None, supported)], false, "nomodeset", &pats), GpuDriverDecision::Keep { reason } if reason.contains("Safe Graphics")));
        assert!(matches!(gpu_driver_decision(true, &[dev(Some("nouveau"), supported)], false, "nfua.freegpu", &pats), GpuDriverDecision::Remove { reason } if reason.contains("freegpu")));
        assert!(matches!(gpu_driver_decision(true, &[dev(Some("nouveau"), "pci:v000010DEd00001C82")], false, "", &pats), GpuDriverDecision::Remove { .. }));
        assert!(matches!(gpu_driver_decision(true, &[], false, "", &pats), GpuDriverDecision::Remove { reason } if reason.contains("no NVIDIA")));
        assert!(matches!(gpu_driver_decision(true, &[], true, "", &pats), GpuDriverDecision::Keep { .. }));
        assert!(is_nvidia_package("libnvidia-gl-580") && !is_nvidia_package("mesa"));
    }

    #[test]
    fn config_tree_in_fake_root() {
        let t = TempDir::new("tree");
        let root = t.path();
        std::fs::create_dir_all(root.join("etc/default/grub.d")).unwrap();
        std::fs::create_dir_all(root.join("etc/skel/.config/nfua/welcome")).unwrap();
        std::fs::create_dir_all(root.join("usr/share/xgreeters")).unwrap();
        std::fs::write(root.join("usr/share/xgreeters/nfua-greeter.desktop"), "").unwrap();
        std::fs::write(root.join("etc/skel/.config/nfua/welcome/done"), "{}").unwrap();
        std::fs::write(root.join("etc/locale.gen"), "# en_US.UTF-8 UTF-8\n# uk_UA.UTF-8 UTF-8\n").unwrap();
        std::fs::write(root.join("etc/default/grub"), "GRUB_DEFAULT=0\nGRUB_CMDLINE_LINUX_DEFAULT=\"quiet splash\"\n").unwrap();
        std::fs::write(root.join("etc/default/grub.d/40-x.cfg"), "GRUB_CMDLINE_LINUX=\"$GRUB_CMDLINE_LINUX mitigations=off\"\n").unwrap();
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.account.autologin = true;
        let inp = ConfigInputs {
            plan: &p,
            fstab: FstabSpec { root_uuid: "RU".into(), root_fstype: "btrfs".into(), btrfs_subvols: true, boot_uuid: None, efi_uuid: Some("EF-01".into()), home: None },
            greeter: pick_greeter(root),
            luks_uuid: None,
            dual_boot: false,
        };
        let written = write_config_tree(root, &inp).unwrap();
        let rd = |rel: &str| std::fs::read_to_string(root.join(rel)).unwrap();
        assert!(rd("etc/fstab").contains("UUID=RU\t/\tbtrfs\t"));
        assert!(rd("etc/fstab").contains("UUID=EF-01\t/boot/efi\tvfat\tdefaults,umask=0077"));
        assert_eq!(rd("etc/hostname"), "anna-pc\n");
        assert!(rd("etc/hosts").contains("127.0.1.1\tanna-pc"));
        assert_eq!(rd("etc/default/locale"), "LANG=uk_UA.UTF-8\n");
        assert_eq!(rd("etc/locale.gen"), "en_US.UTF-8 UTF-8\nuk_UA.UTF-8 UTF-8\n");
        assert_eq!(rd("etc/timezone"), "Europe/Kyiv\n");
        assert_eq!(std::fs::read_link(root.join("etc/localtime")).unwrap(), PathBuf::from("/usr/share/zoneinfo/Europe/Kyiv"));
        assert!(rd("etc/default/keyboard").contains("XKBLAYOUT=\"us,ua\""));
        assert!(rd("etc/X11/xorg.conf.d/00-keyboard.conf").contains("\"us,ua\""));
        let ld = rd("etc/lightdm/lightdm.conf");
        assert!(ld.contains("greeter-session=nfua-greeter") && ld.contains("autologin-user=anna"));
        assert!(rd("etc/sudoers.d/10-installer").contains("%sudo ALL=(ALL:ALL) ALL"));
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(root.join("etc/sudoers.d/10-installer")).unwrap().permissions().mode() & 0o777, 0o440);
        let g = rd("etc/default/grub");
        assert!(g.contains("GRUB_DISTRIBUTOR=\"NFUA OS\"") && g.contains("GRUB_DISABLE_OS_PROBER=false"));
        assert_eq!(rd("etc/default/grub.d/50-nfua.cfg"), grub_osprober_dropin());
        assert_eq!(rd("etc/default/grub.d/40-x.cfg"), "GRUB_CMDLINE_LINUX=\"$GRUB_CMDLINE_LINUX\"\n");
        assert!(!root.join("etc/skel/.config/nfua/welcome/done").exists());
        assert!(written.contains(&"/etc/fstab".to_string()) && written.contains(&"/etc/localtime".to_string()));
        assert!(!std::fs::read_dir(root.join("etc")).unwrap().flatten().any(|e| e.path().extension().is_some_and(|x| x == "nfua-new")));
        // run twice: same result (re-run after a failed install)
        write_config_tree(root, &inp).unwrap();
        assert_eq!(rd("etc/default/grub"), g);
        assert!(!root.join("etc/crypttab").exists());
    }

    #[test]
    fn crypttab_and_luks_config_tree() {
        let ct = crypttab(CRYPT_MAPPER_NAME, "abcd-1234");
        assert!(ct.contains("cryptroot\tUUID=abcd-1234\tnone\tluks,discard\n"), "{ct}");
        assert!(grub_cryptodisk_dropin().contains("GRUB_ENABLE_CRYPTODISK=y"));
        assert_eq!(update_initramfs_keymap("# KEYMAP=n\nMODULES=most\n"), "KEYMAP=y\nMODULES=most\n");
        assert_eq!(update_initramfs_keymap("MODULES=most\n"), "MODULES=most\nKEYMAP=y\n");

        // Standard layout: separate unencrypted /boot -> writes crypttab + KEYMAP=y + /boot fstab, NEVER writes 60-nfua-luks.cfg
        let t = TempDir::new("tree-luks-boot");
        let root = t.path();
        std::fs::create_dir_all(root.join("etc/default/grub.d")).unwrap();
        std::fs::create_dir_all(root.join("etc/initramfs-tools")).unwrap();
        std::fs::write(root.join("etc/locale.gen"), "en_US.UTF-8 UTF-8\n").unwrap();
        std::fs::write(root.join("etc/default/grub"), "GRUB_DEFAULT=0\nGRUB_TIMEOUT_STYLE=hidden\nGRUB_TIMEOUT=0\n").unwrap();
        std::fs::write(root.join("etc/initramfs-tools/initramfs.conf"), "#KEYMAP=n\nMODULES=most\n").unwrap();
        std::fs::write(root.join("etc/default/grub.d/60-nfua-luks.cfg"), "GRUB_ENABLE_CRYPTODISK=y\n").unwrap();
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.encrypt_luks2 = true;
        p.luks_passphrase = "NfuaPass2026!".into();
        let inp = ConfigInputs {
            plan: &p,
            fstab: FstabSpec {
                root_uuid: "INNER-FS-UUID".into(),
                root_fstype: "btrfs".into(),
                btrfs_subvols: true,
                boot_uuid: Some("BOOT-UUID-4444".into()),
                efi_uuid: Some("EF-01".into()),
                home: None,
            },
            greeter: GREETER.into(),
            luks_uuid: Some("OUTER-LUKS-UUID".into()),
            dual_boot: true,
        };
        let written = write_config_tree(root, &inp).unwrap();
        assert!(written.contains(&"/etc/crypttab".to_string()));
        assert!(written.contains(&"/etc/initramfs-tools/initramfs.conf".to_string()));
        assert!(!written.contains(&"/etc/default/grub.d/60-nfua-luks.cfg".to_string()));
        assert!(!root.join("etc/default/grub.d/60-nfua-luks.cfg").exists(), "separate /boot must not keep GRUB_ENABLE_CRYPTODISK");
        let rd = |rel: &str| std::fs::read_to_string(root.join(rel)).unwrap();
        assert!(rd("etc/crypttab").contains("cryptroot\tUUID=OUTER-LUKS-UUID\tnone\tluks,discard"));
        assert!(rd("etc/fstab").contains("UUID=INNER-FS-UUID"));
        assert!(rd("etc/fstab").contains("UUID=BOOT-UUID-4444\t/boot\text4\tdefaults\t0\t2\n"));
        assert!(rd("etc/initramfs-tools/initramfs.conf").contains("KEYMAP=y\n"));
        assert!(rd("etc/default/grub").contains("GRUB_TIMEOUT_STYLE=menu\n"));
        assert!(rd("etc/default/grub").contains("GRUB_TIMEOUT=5\n"));

        // Edge case: unsplit LUKS (boot_uuid: None) still writes 60-nfua-luks.cfg
        let inp_unsplit = ConfigInputs {
            plan: &p,
            fstab: FstabSpec { root_uuid: "INNER-FS-UUID".into(), root_fstype: "btrfs".into(), btrfs_subvols: true, boot_uuid: None, efi_uuid: Some("EF-01".into()), home: None },
            greeter: GREETER.into(),
            luks_uuid: Some("OUTER-LUKS-UUID".into()),
            dual_boot: false,
        };
        let written2 = write_config_tree(root, &inp_unsplit).unwrap();
        assert!(written2.contains(&"/etc/default/grub.d/60-nfua-luks.cfg".to_string()));
        assert!(rd("etc/default/grub.d/60-nfua-luks.cfg").contains("GRUB_ENABLE_CRYPTODISK=y"));
    }

    #[test]
    fn target_locale_json_and_default_locale_in_temp_dir() {
        use nfua_common_rs::i18n;

        for (code, want_code, want_posix) in [
            ("en", "en", "en_US.UTF-8"),
            ("uk", "uk", "uk_UA.UTF-8"),
            ("de", "de", "de_DE.UTF-8"),
            ("ja", "ja", "ja_JP.UTF-8"),
            ("ar", "ar", "ar_SA.UTF-8"),
            ("sr-Latn", "sr-Latn", "sr_RS@latin"),
            ("zh-Hant", "zh-Hant", "zh_TW.UTF-8"),
            ("qu", "qu", "quz_PE.UTF-8"),
            ("haw", "haw", "en_US.UTF-8"),
        ] {
            let t = TempDir::new(&format!("locale-{want_code}"));
            let root = t.path();
            std::fs::create_dir_all(root.join("etc/default/grub.d")).unwrap();
            std::fs::write(root.join("etc/locale.gen"), format!("# {want_posix} UTF-8\n")).unwrap();
            std::fs::write(root.join("etc/default/grub"), "GRUB_DEFAULT=0\n").unwrap();

            let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
            p.locale_code = code.into();
            p.region = crate::system::region_for_locale(code).unwrap();

            let inp = ConfigInputs {
                plan: &p,
                fstab: FstabSpec {
                    root_uuid: "RU".into(),
                    root_fstype: "btrfs".into(),
                    btrfs_subvols: true,
                    boot_uuid: None,
                    efi_uuid: Some("EF-01".into()),
                    home: None,
                },
                greeter: GREETER.into(),
                luks_uuid: None,
                dual_boot: false,
            };
            let written = write_config_tree(root, &inp).unwrap();
            assert!(written.contains(&"/etc/default/locale".to_string()));
            assert!(written.contains(&"/etc/skel/.config/nfua/locale.json".to_string()));

            let def_loc = std::fs::read_to_string(root.join("etc/default/locale")).unwrap();
            assert_eq!(def_loc, format!("LANG={want_posix}\n"));

            let lg = std::fs::read_to_string(root.join("etc/locale.gen")).unwrap();
            assert!(lg.contains(&format!("{want_posix} UTF-8\n")), "{lg}");

            let skel_loc = root.join("etc/skel/.config/nfua/locale.json");
            assert_eq!(i18n::load_locale_from(&skel_loc), Some(want_code.to_string()));

            let user_rel = write_target_user_locale(root, &p).unwrap();
            assert_eq!(user_rel, "/home/anna/.config/nfua/locale.json");
            let user_loc = root.join("home/anna/.config/nfua/locale.json");
            assert_eq!(i18n::load_locale_from(&user_loc), Some(want_code.to_string()));

            let home_files = user_home_files(&p);
            let (_, lj) = home_files.iter().find(|(rel, _)| rel == ".config/nfua/locale.json").unwrap();
            assert_eq!(lj, &std::fs::read_to_string(&user_loc).unwrap());
        }

        // Russian / unknown locale codes are strictly rejected without writing files
        let bad_dir = TempDir::new("locale-bad");
        let mut p_bad = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        for bad in ["ru", "ru_RU.UTF-8", "xx-NONE"] {
            p_bad.locale_code = bad.into();
            assert!(locale_json(bad).is_err());
            assert!(write_target_user_locale(bad_dir.path(), &p_bad).is_err());
        }
        assert!(!bad_dir.path().join("home/anna/.config/nfua/locale.json").exists());
    }

    #[test]
    fn target_ime_env_dropin_written_only_for_fcitx5_extras() {
        let t = TempDir::new("ime-dropin");
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.locale_code = "ja".into();
        p.install_lang_extras = false;
        assert!(write_target_ime_env(t.path(), &p).unwrap().is_empty());

        p.install_lang_extras = true;
        let written = write_target_ime_env(t.path(), &p).unwrap();
        let expected_body = "GTK_IM_MODULE=fcitx\nQT_IM_MODULE=fcitx\nXMODIFIERS=@im=fcitx\n";
        for path in [
            "/etc/environment.d/65-nfua-ime.conf",
            "/etc/skel/.config/environment.d/65-nfua-ime.conf",
            "/home/anna/.config/environment.d/65-nfua-ime.conf",
        ] {
            assert!(written.contains(&path.to_string()), "missing {path}: {written:?}");
            assert_eq!(std::fs::read_to_string(t.path().join(path.trim_start_matches('/'))).unwrap(), expected_body);
        }

        // Complex script without Fcitx5 does not write 65-nfua-ime.conf
        let t2 = TempDir::new("ime-dropin-th");
        p.locale_code = "th".into();
        assert!(write_target_ime_env(t2.path(), &p).unwrap().is_empty());
        assert!(!t2.path().join("etc/environment.d/65-nfua-ime.conf").exists());
        assert!(!t2.path().join("etc/skel/.config/environment.d/65-nfua-ime.conf").exists());
        assert!(!t2.path().join("home/anna/.config/environment.d/65-nfua-ime.conf").exists());
    }

    #[test]
    fn write_atomic_secure_refuses_symlinks_and_preserves_0600() {
        use std::os::unix::fs::PermissionsExt;
        let t = TempDir::new("atomic-sec");
        let root = t.path();
        let target = root.join("secret");
        let link = root.join("link");
        std::fs::write(&target, "keep").unwrap();
        std::os::unix::fs::symlink(&target, &link).unwrap();
        assert!(write_atomic_secure(&link, b"pwn", 0o600).unwrap_err().contains("symlink"));
        assert_eq!(std::fs::read_to_string(&target).unwrap(), "keep");

        let real = root.join("wifi.nmconnection");
        write_atomic_secure(&real, b"psk=1234", 0o600).unwrap();
        assert_eq!(std::fs::metadata(&real).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(std::fs::read(&real).unwrap(), b"psk=1234");
    }
}
