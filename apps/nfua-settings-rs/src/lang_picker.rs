//! 111-language global picker logic, live preview snippets, and guarded persistence
//! wired directly to `nfua_common_rs::i18n`.
//!
//! Strictly enforces NFUA OS's 111-language policy (zero Russian) and guards
//! `persist_active_locale()` with the automation/test sandbox check so tests
//! never write to real `$HOME`.

use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use nfua_common_rs::i18n::{self, LocaleMeta, MsgKey, LOCALES};
use nfua_common_rs::paths::{self, XdgKind};

use crate::{backends, sys_backends};

/// Systemd `environment.d` drop-in configuring Fcitx5 IME variables for GTK, Qt, and X11.
pub const IME_DROPIN_FILENAME: &str = "65-nfua-ime.conf";

/// Exact `environment.d` body written when a selected language requires Fcitx5 IME.
pub const IME_ENV_BODY: &str = "GTK_IM_MODULE=fcitx\nQT_IM_MODULE=fcitx\nXMODIFIERS=@im=fcitx\n";

/// Optional on-demand input method and font pack for CJK and complex-script languages.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct LanguageExtraPack {
    pub title: &'static str,
    pub description: &'static str,
    pub apt_packages: &'static [&'static str],
    pub needs_fcitx5: bool,
}

const ZH_HANS_PACKAGES: &[&str] = &[
    "fcitx5",
    "fcitx5-chinese-addons",
    "fcitx5-frontend-gtk3",
    "fcitx5-frontend-gtk4",
    "fcitx5-frontend-qt6",
    "fonts-noto-cjk",
];
const ZH_HANT_PACKAGES: &[&str] = &[
    "fcitx5",
    "fcitx5-chinese-addons",
    "fcitx5-frontend-gtk3",
    "fcitx5-frontend-gtk4",
    "fcitx5-frontend-qt6",
    "fonts-noto-cjk",
];
const JA_PACKAGES: &[&str] = &[
    "fcitx5",
    "fcitx5-mozc",
    "fcitx5-frontend-gtk3",
    "fcitx5-frontend-gtk4",
    "fcitx5-frontend-qt6",
    "fonts-noto-cjk",
];
const KO_PACKAGES: &[&str] = &[
    "fcitx5",
    "fcitx5-hangul",
    "fcitx5-frontend-gtk3",
    "fcitx5-frontend-gtk4",
    "fcitx5-frontend-qt6",
    "fonts-noto-cjk",
];
const VI_PACKAGES: &[&str] = &[
    "fcitx5",
    "fcitx5-unikey",
    "fcitx5-frontend-gtk3",
    "fcitx5-frontend-gtk4",
    "fcitx5-frontend-qt6",
];
const COMPLEX_SCRIPT_FONT_PACKAGES: &[&str] = &["fonts-noto-core", "fonts-noto-extra"];

/// Resolve any supported BCP-47 or POSIX locale tag to its optional on-demand IME / font pack.
///
/// Standard Latin and Cyrillic languages return `None` because they work out of the box on the ISO.
pub fn language_extra_pack(code: &str) -> Option<LanguageExtraPack> {
    if i18n::is_blocked_locale_tag(code) {
        return None;
    }
    let meta = i18n::try_resolve_locale(code)?;
    match meta.code {
        "zh-Hans" => Some(LanguageExtraPack {
            title: "Chinese (Simplified) input (Fcitx5) & Noto CJK fonts",
            description: "Adds Fcitx5 Chinese input methods, GTK/Qt IME bridges, and Noto CJK fonts.",
            apt_packages: ZH_HANS_PACKAGES,
            needs_fcitx5: true,
        }),
        "zh-Hant" => Some(LanguageExtraPack {
            title: "Chinese (Traditional) input (Fcitx5) & Noto CJK fonts",
            description: "Adds Fcitx5 Chinese input methods, GTK/Qt IME bridges, and Noto CJK fonts.",
            apt_packages: ZH_HANT_PACKAGES,
            needs_fcitx5: true,
        }),
        "ja" => Some(LanguageExtraPack {
            title: "Japanese input (Fcitx5 Mozc) & Noto CJK fonts",
            description: "Adds Fcitx5 Mozc Japanese IME, GTK/Qt IME bridges, and Noto CJK fonts.",
            apt_packages: JA_PACKAGES,
            needs_fcitx5: true,
        }),
        "ko" => Some(LanguageExtraPack {
            title: "Korean input (Fcitx5 Hangul) & Noto CJK fonts",
            description: "Adds Fcitx5 Hangul Korean IME, GTK/Qt IME bridges, and Noto CJK fonts.",
            apt_packages: KO_PACKAGES,
            needs_fcitx5: true,
        }),
        "vi" => Some(LanguageExtraPack {
            title: "Vietnamese input (Fcitx5 Unikey)",
            description: "Adds Fcitx5 Unikey input method and GTK/Qt IME bridges.",
            apt_packages: VI_PACKAGES,
            needs_fcitx5: true,
        }),
        "hi" | "bn" | "ta" | "te" | "kn" | "ml" | "mr" | "gu" | "pa" | "or" | "as" | "ne"
        | "si" | "th" | "km" | "lo" | "my" | "bo" | "am" | "ti" | "ar" | "he" | "fa" | "ur"
        | "ps" | "ckb" | "sd" | "mn" | "ka" | "hy" => Some(LanguageExtraPack {
            title: "Extended Noto script fonts pack",
            description: "Adds Noto Core & Extra font families for full complex-script shaping and glyphs.",
            apt_packages: COMPLEX_SCRIPT_FONT_PACKAGES,
            needs_fcitx5: false,
        }),
        _ => None,
    }
}

/// Generate the `65-nfua-ime.conf` `environment.d` drop-in body when `pack.needs_fcitx5` is true.
pub fn ime_environment_conf(pack: &LanguageExtraPack) -> Option<&'static str> {
    pack.needs_fcitx5.then_some(IME_ENV_BODY)
}

/// Path to `<config_dir>/environment.d/65-nfua-ime.conf`.
pub fn ime_dropin_path(config_dir: &Path) -> PathBuf {
    config_dir.join("environment.d").join(IME_DROPIN_FILENAME)
}

/// Outcome of persisting `~/.config/environment.d/65-nfua-ime.conf`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ImeEnvOutcome {
    NotNeeded,
    Written(PathBuf),
    DryRun(String),
}

fn is_safe_temp_path(path: &Path) -> bool {
    path.starts_with("/tmp") || path.starts_with(env::temp_dir())
}

fn is_live_write_blocked(target: &Path) -> bool {
    !is_safe_temp_path(target)
        && (cfg!(test) || backends::is_sandboxed() || paths::in_test() || paths::in_automation())
}

/// Persist `<config_dir>/environment.d/65-nfua-ime.conf` atomically when `pack.needs_fcitx5` is true.
/// Strictly guarded against writing outside `/tmp` in tests and `CLAUDE*`/automation sessions.
pub fn persist_ime_env_at(
    config_dir: &Path,
    pack: &LanguageExtraPack,
) -> Result<ImeEnvOutcome, String> {
    let Some(body) = ime_environment_conf(pack) else {
        return Ok(ImeEnvOutcome::NotNeeded);
    };
    let path = ime_dropin_path(config_dir);
    if is_live_write_blocked(&path) {
        return Ok(ImeEnvOutcome::DryRun(format!(
            "Dry-run: would write {IME_DROPIN_FILENAME} to {}",
            path.display()
        )));
    }
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .map_err(|e| format!("could not create {}: {e}", parent.display()))?;
    }
    let tmp = path.with_extension("conf.tmp");
    fs::write(&tmp, body).map_err(|e| format!("could not write {}: {e}", tmp.display()))?;
    fs::rename(&tmp, &path).map_err(|e| format!("could not save {}: {e}", path.display()))?;
    Ok(ImeEnvOutcome::Written(path))
}

fn command_exists_on_path(bin: &str) -> bool {
    let Some(path_var) = env::var_os("PATH") else {
        return false;
    };
    env::split_paths(&path_var).any(|dir| {
        let cand = dir.join(bin);
        cand.is_file()
    })
}

/// Build the terminal / polkit-safe command `(program, args)` to install `packages` via `apt-get`.
pub fn build_install_command_with<F>(packages: &[&str], has_bin: F) -> (String, Vec<String>)
where
    F: Fn(&str) -> bool,
{
    let pkgs = packages.join(" ");
    let shell_cmd = format!(
        "pkexec sh -c 'apt-get update && apt-get install -y \"$@\"' _ {pkgs}; \
         rc=$?; echo; if [ $rc -eq 0 ]; then echo 'Language pack installed.'; \
         else echo \"Install exited with status $rc.\"; fi; \
         printf 'Press Enter to close...'; read _"
    );
    for term in ["xfce4-terminal", "x-terminal-emulator", "konsole", "gnome-terminal"] {
        if has_bin(term) {
            let args = match term {
                "gnome-terminal" => vec![
                    "--title=NFUA OS — Language Pack Install".to_string(),
                    "--".to_string(),
                    "sh".to_string(),
                    "-c".to_string(),
                    shell_cmd,
                ],
                "xfce4-terminal" => vec![
                    "-T".to_string(),
                    "NFUA OS — Language Pack Install".to_string(),
                    "-x".to_string(),
                    "sh".to_string(),
                    "-c".to_string(),
                    shell_cmd,
                ],
                _ => vec!["-e".to_string(), "sh".to_string(), "-c".to_string(), shell_cmd],
            };
            return (term.to_string(), args);
        }
    }
    let mut args = vec!["apt-get".to_string(), "install".to_string(), "-y".to_string()];
    args.extend(packages.iter().map(|p| (*p).to_string()));
    ("pkexec".to_string(), args)
}

/// Write the Fcitx5 environment drop-in ONLY after the installer command exits `0`.
pub fn finalize_ime_env_after_status(
    config_root: &Path,
    pack: &LanguageExtraPack,
    install_succeeded: bool,
) -> Result<ImeEnvOutcome, String> {
    if !install_succeeded {
        return Ok(ImeEnvOutcome::NotNeeded);
    }
    persist_ime_env_at(config_root, pack)
}

/// Install the optional IME/font pack for `code` via a terminal + `pkexec apt-get install -y` flow
/// and write `~/.config/environment.d/65-nfua-ime.conf` ONLY after `apt-get` exits `0`.
///
/// Strictly blocked in `CLAUDE*`/test/sandbox mode (returns a dry-run preview without spawning).
pub fn install_language_extra_pack(code: &str) -> Result<String, String> {
    let meta = i18n::try_resolve_locale(code)
        .ok_or_else(|| format!("Unsupported or blocked locale: {code:?}"))?;
    let pack = language_extra_pack(meta.code).ok_or_else(|| {
        format!(
            "{} ({}) works out of the box and needs no extra pack.",
            meta.native_name, meta.code
        )
    })?;

    if cfg!(test) || backends::is_sandboxed() || paths::in_test() || paths::in_automation() {
        let env_note = if pack.needs_fcitx5 {
            format!(" Would write ~/.config/environment.d/{IME_DROPIN_FILENAME} after install succeeds.")
        } else {
            String::new()
        };
        return Ok(format!(
            "Dry-run: would run `pkexec apt-get install -y {}` for {} [{}].{}",
            pack.apt_packages.join(" "),
            meta.english_name,
            meta.code,
            env_note
        ));
    }

    let (prog, args) = build_install_command_with(pack.apt_packages, command_exists_on_path);
    let config_root = paths::xdg_base(XdgKind::Config);
    match Command::new(&prog)
        .args(&args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
    {
        Ok(mut child) => {
            std::thread::spawn(move || {
                let ok = child.wait().map(|st| st.success()).unwrap_or(false);
                let _ = finalize_ime_env_after_status(&config_root, &pack, ok);
            });
            Ok(format!(
                "Opened installer for {} ({}).{}",
                pack.title,
                pack.apt_packages.join(", "),
                if pack.needs_fcitx5 {
                    " Fcitx5 environment config will be written after install succeeds; sign out and back in to activate."
                } else {
                    ""
                }
            ))
        }
        Err(e) => Err(format!("Could not start {prog}: {e}")),
    }
}

/// Visible language rows in the scrollable inline picker card.
pub const VISIBLE_ROWS: usize = 8;

/// Live preview snippet of shell UI strings for a selected language.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LocalePreview {
    pub code: &'static str,
    pub native_name: &'static str,
    pub english_name: &'static str,
    pub rtl: bool,
    pub font_family_hint: &'static str,
    pub posix_locale: &'static str,
    pub personalize: &'static str,
    pub settings: &'static str,
    pub shut_down: &'static str,
    pub task_manager: &'static str,
}

/// Regional & date/time/number format summary tailored to a selected locale.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RegionLocaleSummary {
    pub code: &'static str,
    pub posix_locale: &'static str,
    pub clock_mode_label: &'static str,
    pub time_24h_example: &'static str,
    pub time_12h_example: &'static str,
    pub date_format_label: &'static str,
    pub date_example: &'static str,
    pub number_example: &'static str,
    pub week_start: &'static str,
}

/// Complete list of 111 supported global NFUA OS locales.
pub fn all_locales() -> &'static [LocaleMeta] {
    LOCALES
}

/// Canonical BCP-47 code of the currently active shell locale.
pub fn active_locale() -> String {
    i18n::active_locale()
}

/// Whether `lang` uses a right-to-left script (`ar`, `he`, `ur`, `fa`).
pub fn is_rtl(lang: &str) -> bool {
    i18n::is_rtl(lang)
}

/// Format a dropdown display label (`Українська — Ukrainian [uk]`, with `[RTL]` when applicable).
pub fn format_locale_label(meta: &LocaleMeta) -> String {
    if meta.rtl {
        format!("{} — {} [{}] [RTL]", meta.native_name, meta.english_name, meta.code)
    } else {
        format!("{} — {} [{}]", meta.native_name, meta.english_name, meta.code)
    }
}

/// Dropdown options across all 111 global languages.
pub fn dropdown_options() -> Vec<(String, String)> {
    LOCALES
        .iter()
        .map(|m| (m.code.to_string(), format_locale_label(m)))
        .collect()
}

/// Search / filter the 111 global locales by native name, English name, BCP-47 tag,
/// POSIX locale, or `"rtl"` / `"ltr"`. Blocked `ru*` / `"russian"` queries return empty.
pub fn filter_locales(query: &str) -> Vec<&'static LocaleMeta> {
    let q = query.trim().to_lowercase();
    if q.is_empty() {
        return LOCALES.iter().collect();
    }
    if i18n::is_blocked_locale_tag(&q) || q.contains("russian") || q.contains("рус") {
        return Vec::new();
    }
    let mut ranked: Vec<(u8, usize, &'static LocaleMeta)> = LOCALES
        .iter()
        .enumerate()
        .filter_map(|(idx, meta)| {
            let code = meta.code.to_lowercase();
            let eng = meta.english_name.to_lowercase();
            let nat = meta.native_name.to_lowercase();
            let posix = meta.posix_locale.to_lowercase();
            let dir = if meta.rtl { "rtl" } else { "ltr" };

            let rank = if code == q {
                0
            } else if code.starts_with(&q) || eng.starts_with(&q) || nat.starts_with(&q) {
                1
            } else if eng
                .split(|c: char| !c.is_alphanumeric())
                .any(|w| w.starts_with(&q))
                || nat
                    .split(|c: char| !c.is_alphanumeric())
                    .any(|w| w.starts_with(&q))
                || dir == q
            {
                2
            } else if eng.contains(&q)
                || nat.contains(&q)
                || code.contains(&q)
                || posix.contains(&q)
            {
                3
            } else {
                return None;
            };
            Some((rank, idx, meta))
        })
        .collect();
    ranked.sort_by_key(|(rank, idx, _)| (*rank, *idx));
    ranked.into_iter().map(|(_, _, m)| m).collect()
}

/// Build the live preview snippet (`Personalize`, `Settings`, `ShutDown`, `TaskManager`) for `lang`.
pub fn preview_for(lang: &str) -> LocalePreview {
    let meta = i18n::resolve_locale(lang);
    LocalePreview {
        code: meta.code,
        native_name: meta.native_name,
        english_name: meta.english_name,
        rtl: i18n::is_rtl(meta.code),
        font_family_hint: meta.font_family_hint,
        posix_locale: meta.posix_locale,
        personalize: i18n::t_for(meta.code, MsgKey::Personalize),
        settings: i18n::t_for(meta.code, MsgKey::Settings),
        shut_down: i18n::t_for(meta.code, MsgKey::ShutDown),
        task_manager: i18n::t_for(meta.code, MsgKey::TaskManager),
    }
}

/// Build the region, POSIX locale, 24h/12h clock, date, and number format summary for `lang`.
pub fn region_summary_for(
    lang: &str,
    clock_mode: &str,
    date_fmt_override: Option<&str>,
) -> RegionLocaleSummary {
    let meta = i18n::resolve_locale(lang);
    let clock_mode_label = match clock_mode {
        "24" => "24-hour",
        "12" => "12-hour (AM/PM)",
        _ => match meta.code {
            "en" => "12-hour default (AM/PM)",
            _ => "24-hour default",
        },
    };
    let (default_fmt, default_example) = match meta.code {
        "en" => ("MM/DD/YYYY", "12/06/2026"),
        "ja" | "ko" | "zh-Hans" | "zh-Hant" | "hu" | "lt" | "eu" | "sv" => {
            ("YYYY-MM-DD", "2026-12-06")
        }
        "uk" | "de" | "pl" | "cs" | "sk" | "hr" | "sr-Latn" | "sl" | "fi" | "no" | "et"
        | "lv" | "bg" | "tr" | "ro" | "ka" | "hy" | "az" | "kk" | "uz" => {
            ("DD.MM.YYYY", "06.12.2026")
        }
        _ => ("DD/MM/YYYY", "06/12/2026"),
    };
    let (date_format_label, date_example) = match date_fmt_override.map(str::trim) {
        Some("YYYY-MM-DD") => ("YYYY-MM-DD", "2026-12-06"),
        Some("MM/DD/YYYY") => ("MM/DD/YYYY", "12/06/2026"),
        Some("DD/MM/YYYY") => ("DD/MM/YYYY", "06/12/2026"),
        Some("DD.MM.YYYY") => ("DD.MM.YYYY", "06.12.2026"),
        _ => (default_fmt, default_example),
    };
    let number_example = match meta.code {
        "uk" | "fr" | "pl" | "cs" | "sk" | "fi" | "sv" | "no" | "et" | "lv" | "lt" | "hu"
        | "bg" | "az" | "kk" | "uz" => "1 234 567,89",
        "de" | "es" | "it" | "pt" | "pt-BR" | "nl" | "da" | "el" | "tr" | "ro" | "hr"
        | "sr-Latn" | "sl" | "id" | "vi" | "ca" | "eu" | "ka" | "hy" => "1.234.567,89",
        _ => "1,234,567.89",
    };
    let week_start = match meta.code {
        "ar" | "fa" => "Saturday",
        "en" | "he" | "ja" | "ko" | "zh-Hant" | "pt-BR" | "hi" | "th" | "tl" => "Sunday",
        _ => "Monday",
    };
    RegionLocaleSummary {
        code: meta.code,
        posix_locale: meta.posix_locale,
        clock_mode_label,
        time_24h_example: "14:35",
        time_12h_example: "2:35 PM",
        date_format_label,
        date_example,
        number_example,
        week_start,
    }
}

/// Persist the picked language via `nfua_common_rs::i18n::persist_active_locale()`,
/// strictly guarded against writing outside temp sandboxes in tests / `CLAUDE*` sessions.
pub fn apply_locale(code: &str) -> Result<String, String> {
    let meta = i18n::try_resolve_locale(code)
        .ok_or_else(|| format!("Unsupported or blocked locale: {code:?}"))?;
    let target = i18n::locale_file();
    let in_tmp = target.starts_with("/tmp") || target.starts_with(env::temp_dir());
    if !in_tmp
        && (cfg!(test)
            || backends::is_sandboxed()
            || paths::in_test()
            || paths::in_automation())
    {
        return Ok(format!(
            "Dry-run: would save active language {} — {} ({}) to {}",
            meta.native_name,
            meta.english_name,
            meta.code,
            target.display()
        ));
    }
    i18n::persist_active_locale(meta.code)?;
    let _ = sys_backends::set_display_language(meta.posix_locale);
    Ok(format!(
        "Display language applied: {} — {} ({}). Restart shell apps for full effect.",
        meta.native_name, meta.english_name, meta.code
    ))
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use std::collections::HashSet;
    use std::fs;
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::sync::Mutex;

    static TMP_SEQ: AtomicU64 = AtomicU64::new(0);
    pub(crate) static ENV_LOCK: Mutex<()> = Mutex::new(());

    fn make_temp_locale_file(tag: &str) -> (PathBuf, PathBuf) {
        let seq = TMP_SEQ.fetch_add(1, Ordering::Relaxed);
        let dir = env::temp_dir().join(format!(
            "nfua-lang-picker-test-{tag}-{}-{seq}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(dir.join("nfua/shell")).unwrap();
        let file = dir.join("nfua/locale.json");
        (dir, file)
    }

    #[test]
    fn picker_exposes_exact_111_languages_with_zero_russian() {
        let all = all_locales();
        assert_eq!(all.len(), 111);

        let mut seen = HashSet::new();
        for m in all {
            assert!(seen.insert(m.code), "duplicate code {}", m.code);
            let lc = m.code.to_ascii_lowercase();
            assert!(!lc.starts_with("ru"), "blocked code {}", m.code);
            assert!(!m.english_name.to_ascii_lowercase().contains("russian"));
            assert!(!m.native_name.to_ascii_lowercase().contains("рус"));
            assert!(!m.posix_locale.to_ascii_lowercase().starts_with("ru"));

            let prev = preview_for(m.code);
            assert!(!prev.personalize.trim().is_empty());
            assert!(!prev.settings.trim().is_empty());
            assert!(!prev.shut_down.trim().is_empty());
            assert!(!prev.task_manager.trim().is_empty());
            let reg = region_summary_for(m.code, "system", None);
            assert_eq!(reg.posix_locale, m.posix_locale);
            assert!(!reg.date_example.is_empty());
            assert!(!reg.number_example.is_empty());
        }

        for q in ["ru", "RU", "ru-RU", "ru_RU", "rus", "russian", "рус"] {
            assert!(
                filter_locales(q).is_empty(),
                "zero-Russian filter must yield no hits for {q:?}"
            );
        }
    }

    #[test]
    fn filter_searches_native_english_bcp47_and_rtl_badges() {
        assert_eq!(filter_locales("").len(), 111);

        let uk = filter_locales("uk");
        assert_eq!(uk[0].code, "uk");

        let ukr_native = filter_locales("Українська");
        assert_eq!(ukr_native.len(), 1);
        assert_eq!(ukr_native[0].code, "uk");

        let zh = filter_locales("zh-Hant");
        assert_eq!(zh.len(), 1);
        assert_eq!(zh[0].code, "zh-Hant");

        let ja = filter_locales("Japanese");
        assert_eq!(ja.len(), 1);
        assert_eq!(ja[0].code, "ja");

        let rtl = filter_locales("rtl");
        let rtl_codes: Vec<&str> = rtl.iter().map(|m| m.code).collect();
        assert_eq!(rtl_codes, ["ar", "he", "ur", "fa", "ps", "ckb", "sd"]);
        for code in rtl_codes {
            assert!(is_rtl(code));
            assert!(preview_for(code).rtl);
        }
        assert!(!is_rtl("uk"));
        assert!(!is_rtl("en"));
    }

    #[test]
    fn preview_snippet_matches_i18n_catalog_and_apply_is_sandbox_safe() {
        let p_uk = preview_for("uk");
        assert_eq!(p_uk.personalize, i18n::t_for("uk", MsgKey::Personalize));
        assert_eq!(p_uk.settings, "Параметри");
        assert_eq!(p_uk.shut_down, "Вимкнути");
        assert_eq!(p_uk.task_manager, "Диспетчер завдань");
        assert!(!p_uk.rtl);

        let reg_uk = region_summary_for("uk", "system", None);
        assert_eq!(reg_uk.posix_locale, "uk_UA.UTF-8");
        assert_eq!(reg_uk.date_format_label, "DD.MM.YYYY");
        assert_eq!(reg_uk.number_example, "1 234 567,89");
        assert_eq!(reg_uk.week_start, "Monday");

        let reg_ja = region_summary_for("ja", "24", None);
        assert_eq!(reg_ja.posix_locale, "ja_JP.UTF-8");
        assert_eq!(reg_ja.date_format_label, "YYYY-MM-DD");
        assert_eq!(reg_ja.clock_mode_label, "24-hour");

        let p_ar = preview_for("ar");
        assert_eq!(p_ar.settings, i18n::t_for("ar", MsgKey::Settings));
        assert!(p_ar.rtl);

        // Apply inside isolated temp file
        let _g = ENV_LOCK.lock().unwrap();
        let (dir, loc_file) = make_temp_locale_file("apply");
        let prev_loc = env::var("NFUA_LOCALE_FILE").ok();
        let prev_cfg = env::var("XDG_CONFIG_HOME").ok();
        let prev_act = active_locale();
        unsafe {
            env::set_var("NFUA_LOCALE_FILE", &loc_file);
            env::set_var("XDG_CONFIG_HOME", &dir);
        }

        let msg = apply_locale("uk").expect("apply uk in sandbox");
        assert!(msg.contains("uk"), "{msg}");
        assert_eq!(active_locale(), "uk");
        assert_eq!(i18n::load_locale_from(&loc_file).as_deref(), Some("uk"));

        // Refusing Russian
        assert!(apply_locale("ru").is_err());
        assert_eq!(active_locale(), "uk");

        // Outside temp dir in test/CLAUDE sandbox, apply_locale returns dry-run without touching disk
        unsafe {
            env::set_var("NFUA_LOCALE_FILE", "/nonexistent-home/.config/nfua/locale.json");
        }
        let dry = apply_locale("de").expect("dry-run outside tmp");
        assert!(dry.starts_with("Dry-run:"), "{dry}");
        assert_eq!(active_locale(), "uk");

        // Restore env & active locale
        let _ = i18n::set_active_locale(&prev_act);
        unsafe {
            match prev_loc {
                Some(v) => env::set_var("NFUA_LOCALE_FILE", v),
                None => env::remove_var("NFUA_LOCALE_FILE"),
            }
            match prev_cfg {
                Some(v) => env::set_var("XDG_CONFIG_HOME", v),
                None => env::remove_var("XDG_CONFIG_HOME"),
            }
        }
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn language_extra_pack_maps_cjk_complex_and_latin_correctly() {
        let zh_s = language_extra_pack("zh-Hans").expect("zh-Hans pack");
        assert!(zh_s.needs_fcitx5);
        assert_eq!(
            zh_s.apt_packages,
            [
                "fcitx5",
                "fcitx5-chinese-addons",
                "fcitx5-frontend-gtk3",
                "fcitx5-frontend-gtk4",
                "fcitx5-frontend-qt6",
                "fonts-noto-cjk",
            ]
        );
        assert_eq!(language_extra_pack("zh_CN.UTF-8"), Some(zh_s));

        let zh_t = language_extra_pack("zh-Hant").expect("zh-Hant pack");
        assert!(zh_t.needs_fcitx5);
        assert_eq!(zh_t.apt_packages, zh_s.apt_packages);
        assert_eq!(language_extra_pack("zh_TW.UTF-8"), Some(zh_t));

        let ja = language_extra_pack("ja").expect("ja pack");
        assert!(ja.needs_fcitx5);
        assert_eq!(
            ja.apt_packages,
            [
                "fcitx5",
                "fcitx5-mozc",
                "fcitx5-frontend-gtk3",
                "fcitx5-frontend-gtk4",
                "fcitx5-frontend-qt6",
                "fonts-noto-cjk",
            ]
        );

        let ko = language_extra_pack("ko").expect("ko pack");
        assert!(ko.needs_fcitx5);
        assert_eq!(
            ko.apt_packages,
            [
                "fcitx5",
                "fcitx5-hangul",
                "fcitx5-frontend-gtk3",
                "fcitx5-frontend-gtk4",
                "fcitx5-frontend-qt6",
                "fonts-noto-cjk",
            ]
        );

        let vi = language_extra_pack("vi").expect("vi pack");
        assert!(vi.needs_fcitx5);
        assert_eq!(
            vi.apt_packages,
            [
                "fcitx5",
                "fcitx5-unikey",
                "fcitx5-frontend-gtk3",
                "fcitx5-frontend-gtk4",
                "fcitx5-frontend-qt6",
            ]
        );

        for complex in [
            "hi", "bn", "ta", "te", "kn", "ml", "mr", "gu", "pa", "or", "as", "ne", "si", "th",
            "km", "lo", "my", "bo", "am", "ti", "ar", "he", "fa", "ur", "ps", "ckb", "sd", "mn",
            "ka", "hy",
        ] {
            let p = language_extra_pack(complex)
                .unwrap_or_else(|| panic!("expected complex-script pack for {complex}"));
            assert!(!p.needs_fcitx5, "{complex} must not need fcitx5");
            assert_eq!(p.apt_packages, ["fonts-noto-core", "fonts-noto-extra"]);
        }

        for std_lang in ["en", "uk", "de", "fr", "es", "pl", "it", "pt-BR", "sr-Latn", "tr"] {
            assert!(
                language_extra_pack(std_lang).is_none(),
                "{std_lang} works out of the box and must return None"
            );
        }

        for blocked in ["ru", "ru_RU.UTF-8", "xx-NONE", ""] {
            assert!(language_extra_pack(blocked).is_none());
        }
    }

    #[test]
    fn ime_environment_conf_and_sandboxed_install_are_exact() {
        let ja = language_extra_pack("ja").unwrap();
        assert_eq!(
            ime_environment_conf(&ja),
            Some("GTK_IM_MODULE=fcitx\nQT_IM_MODULE=fcitx\nXMODIFIERS=@im=fcitx\n")
        );
        let th = language_extra_pack("th").unwrap();
        assert_eq!(ime_environment_conf(&th), None);

        let (dir, _) = make_temp_locale_file("ime-env");
        assert_eq!(
            persist_ime_env_at(&dir, &th).unwrap(),
            ImeEnvOutcome::NotNeeded
        );
        assert!(!ime_dropin_path(&dir).exists());

        // Failed / cancelled apt-get install must NOT write 65-nfua-ime.conf
        assert_eq!(
            finalize_ime_env_after_status(&dir, &ja, false).unwrap(),
            ImeEnvOutcome::NotNeeded
        );
        assert!(!ime_dropin_path(&dir).exists());

        // Only after exit code 0 is 65-nfua-ime.conf written
        let out = finalize_ime_env_after_status(&dir, &ja, true).unwrap();
        let expected_path = ime_dropin_path(&dir);
        assert_eq!(out, ImeEnvOutcome::Written(expected_path.clone()));
        assert_eq!(
            fs::read_to_string(&expected_path).unwrap(),
            "GTK_IM_MODULE=fcitx\nQT_IM_MODULE=fcitx\nXMODIFIERS=@im=fcitx\n"
        );

        // Outside /tmp in tests, persist_ime_env_at refuses real disk writes
        let real_blocked = persist_ime_env_at(Path::new("/nonexistent-home/.config"), &ja).unwrap();
        assert!(matches!(real_blocked, ImeEnvOutcome::DryRun(_)));

        // Command builder uses terminal when present, pkexec fallback otherwise
        let (prog, args) = build_install_command_with(ja.apt_packages, |b| b == "xfce4-terminal");
        assert_eq!(prog, "xfce4-terminal");
        assert!(args.iter().any(|a| a.contains("fcitx5-mozc")));
        let (prog_fb, args_fb) = build_install_command_with(ja.apt_packages, |_| false);
        assert_eq!(prog_fb, "pkexec");
        assert_eq!(args_fb[..3], ["apt-get", "install", "-y"]);
        assert!(args_fb.contains(&"fcitx5-mozc".to_string()));

        // install_language_extra_pack is strictly dry-run in test/CLAUDE sandbox
        let _g = ENV_LOCK.lock().unwrap();
        let prev_cfg = env::var("XDG_CONFIG_HOME").ok();
        unsafe {
            env::set_var("XDG_CONFIG_HOME", &dir);
        }
        let msg = install_language_extra_pack("ja").expect("dry-run install");
        assert!(msg.starts_with("Dry-run:"), "{msg}");
        assert!(msg.contains("fcitx5-mozc"), "{msg}");
        assert!(install_language_extra_pack("en").is_err());
        assert!(install_language_extra_pack("ru").is_err());
        unsafe {
            match prev_cfg {
                Some(v) => env::set_var("XDG_CONFIG_HOME", v),
                None => env::remove_var("XDG_CONFIG_HOME"),
            }
        }
        let _ = fs::remove_dir_all(&dir);
    }
}
