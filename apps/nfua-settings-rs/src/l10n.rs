//! Localization helpers for `nfua-settings-rs`.
//!
//! Wraps `nfua_common_rs::i18n` (`phrases` 3,411-phrase table + `MsgKey` 111-locale catalog)
//! with app-specific UI string translations, structured card/status formatters, and
//! bilingual lookup helpers while keeping canonical backend IDs and CLI JSON untouched.

use std::borrow::Cow;

use nfua_common_rs::dialogs::AboutInfo;
use nfua_common_rs::i18n::{self, MsgKey};

use crate::a11y_page;
use crate::cpu_clocks::{CpuClocksState, CpuMode, CpuSource};
use crate::gpu_clocks::{ClockMode, GpuClocksState, Source as GpuClockSource};
use crate::gpu_tuning::{AmdTelemetry, FormFactor, GpuCard, GpuRole, IntelTelemetry};
use crate::lang_picker::LanguageExtraPack;
use crate::mouseprops::mouse_esports::{FlatVerdict, HidrawAccess};
use crate::mouseprops::{
    accel_profile_label, MousePropsCapabilities, MousePropsValues, CURSOR_LATENCY_NOTE,
    WHEEL_MAX, WHEEL_MIN,
};
use crate::sys_backends::{
    describe_caps_lock, describe_layout_switch, describe_xkb_layouts, BatteryState,
    MitigationsState, NumlockSource,
};
use crate::sysdata::{self, HardwareInfo};
use crate::usb_topology::{self, ControllerClass, DevClass, UsbBus, UsbDevice, UsbTopology, Verdict};

// ---------------------------------------------------------------------------
// Core Lookup
// ---------------------------------------------------------------------------

/// Canonical locale code to use when rendering `RenderView` (defaults to cached active locale).
#[inline]
pub fn view_locale(view_loc: &str) -> &str {
    if view_loc.trim().is_empty() {
        i18n::current_locale()
    } else {
        i18n::resolve_locale(view_loc).code
    }
}

/// True when the resolved locale is Ukrainian (`uk`).
#[inline]
pub fn is_uk(locale: &str) -> bool {
    i18n::resolve_locale(locale).code == "uk"
}

/// Translate a static English UI string using an explicit locale tag.
pub fn tr_for(locale: &str, en: &'static str) -> &'static str {
    let canon = i18n::resolve_locale(locale).code;
    if canon == "en" {
        return en;
    }
    let phrase_hit = i18n::tr_locale(canon, en);
    if !std::ptr::eq(phrase_hit, en) {
        return phrase_hit;
    }
    if canon == "uk" {
        if let Some(extra) = extra_uk(en) {
            return extra;
        }
        let norm = normalize_ascii_punct(en);
        if norm != en {
            if let Some(extra) = extra_uk(&norm) {
                return extra;
            }
        }
    }
    if let Some(key) = msgkey_for(en) {
        let k_hit = i18n::t_for(canon, key);
        if k_hit != i18n::t_for("en", key) {
            return k_hit;
        }
    }
    en
}

/// Translate a static English UI string using the globally active locale.
#[inline]
#[allow(dead_code)]
pub fn tr(en: &'static str) -> &'static str {
    tr_for(i18n::current_locale(), en)
}

/// Extra Ukrainian search synonyms so bilingual searches (e.g. "дисплей" or "екран") rank top pages naturally.
pub fn uk_page_search_synonyms(page_id: &str) -> &'static [&'static str] {
    match page_id {
        "display" => &["дисплей", "екран", "монітор", "яскравість", "масштаб", "роздільна здатність", "частота оновлення", "hdr"],
        "nightlight" => &["нічне світло", "фільтр синього", "теплі кольори"],
        "sound" => &["звук", "гучність", "аудіо", "мікрофон", "динаміки", "навушники"],
        "notifications" => &["сповіщення", "повідомлення", "не турбувати"],
        "powersleep" => &["живлення", "сон", "енергозбереження", "режим сну", "вимкнення екрана"],
        "batterysaver" => &["батарея", "акумулятор", "економія заряду", "заряд"],
        "laptop" => &["ноутбук", "охолодження", "вентилятор", "заряд батареї"],
        "storage" => &["сховище", "диск", "накопичувач", "вільне місце", "ssd"],
        "performance" => &["швидкодія", "продуктивність", "частота cpu", "пам'ять", "zram"],
        "about" => &["про систему", "характеристики", "індекс продуктивності", "версія"],
        "usb" => &["usb", "порти usb", "контролер", "опитування", "polling"],
        "printers" => &["принтери", "сканери", "друкувати"],
        "mouse" => &["миша", "вказівник", "курсор", "коліщатко", "клік", "кіберспорт"],
        "touchpad" => &["сенсорна панель", "тачпад", "жести"],
        "typing" => &["введення", "клавіатура", "розкладка", "перемикання мови", "numlock"],
        "autoplay" => &["автовідтворення", "флешка", "знімні носії"],
        "network-status" => &["мережа", "інтернет", "з'єднання", "статус мережі"],
        "wifi" => &["wifi", "wi-fi", "вайфай", "бездротова мережа"],
        "ethernet" => &["ethernet", "провідна мережа", "кабель"],
        "vpn" => &["vpn", "тунель"],
        "proxy" => &["проксі", "proxy"],
        "background" => &["тло", "шпалери", "фон", "робочий стіл"],
        "colours" => &["кольори", "акцент", "темна тема", "світла тема", "палітра"],
        "themes-icons" => &["теми", "значки", "іконки", "стиль оболонки"],
        "fonts" => &["шрифти", "згладжування", "інтерфейс"],
        "start" => &["пуск", "меню пуск", "нещодавні"],
        "taskbar" => &["панель завдань", "трей", "годинник"],
        "appsfeatures" => &["програми", "пакунки", "встановлені програми"],
        "defaultapps" => &["типові програми", "браузер", "пошта", "плеєр"],
        "yourinfo" => &["обліковий запис", "аватар", "користувач"],
        "signinoptions" => &["вхід", "пароль", "автовхід"],
        "datetime" => &["дата", "час", "годинник", "часовий пояс"],
        "region" => &["регіон", "формат дати", "країна", "одиниці виміру"],
        "language" => &["мова", "українська", "розкладка", "мова інтерфейсу"],
        "gaming-gamemode" => &["ігровий режим", "ігри", "fps"],
        "gaming-latency" => &["плавна гра", "затримка", "fps", "ліміт кадрів"],
        "a11y-vision" => &["спеціальні можливості", "доступність", "фільтри кольорів", "дальтонізм", "контрастність", "диктор"],
        "privacy-general" => &["конфіденційність", "приватність", "діагностика"],
        "update" => &["оновлення", "безпека", "перевірка оновлень", "apt"],
        "security" => &["безпека", "брандмауер", "захист"],
        _ => &[],
    }
}

/// Translate a runtime-borrowed English string using an explicit locale tag.
pub fn tr_dyn_for<'a>(locale: &str, en: &'a str) -> Cow<'a, str> {
    let canon = i18n::resolve_locale(locale).code;
    if canon == "en" {
        return Cow::Borrowed(en);
    }
    let phrase_hit = i18n::tr_dyn_locale(canon, en);
    if let Cow::Borrowed(s) = &phrase_hit {
        if !std::ptr::eq(s.as_ptr(), en.as_ptr()) {
            return Cow::Borrowed(s);
        }
    } else {
        return phrase_hit;
    }
    if canon == "uk" {
        if let Some(extra) = extra_uk(en) {
            return Cow::Borrowed(extra);
        }
        let norm = normalize_ascii_punct(en);
        if norm != en {
            if let Some(extra) = extra_uk(&norm) {
                return Cow::Borrowed(extra);
            }
        }
    }
    if let Some(key) = msgkey_for(en) {
        let k_hit = i18n::t_for(canon, key);
        if k_hit != i18n::t_for("en", key) {
            return Cow::Borrowed(k_hit);
        }
    }
    Cow::Borrowed(en)
}

/// Translate a runtime-borrowed English string using the globally active locale.
#[inline]
#[allow(dead_code)]
pub fn tr_dyn<'a>(en: &'a str) -> Cow<'a, str> {
    tr_dyn_for(i18n::current_locale(), en)
}

fn normalize_ascii_punct(s: &str) -> String {
    s.trim()
        .replace('\u{2026}', "...")
        .replace(['\u{2019}', '\u{2018}'], "'")
        .replace(['\u{2014}', '\u{2013}'], "--")
}

/// Map core UI labels missing from `phrases.rs` or needed across all 111 locales to [`MsgKey`].
fn msgkey_for(en: &str) -> Option<MsgKey> {
    match en {
        "OK" | "Ok" => Some(MsgKey::Ok),
        "Cancel" => Some(MsgKey::Cancel),
        "Apply" => Some(MsgKey::Apply),
        "Close" => Some(MsgKey::Close),
        "Save" => Some(MsgKey::Save),
        "Reset" => Some(MsgKey::Reset),
        "Delete" => Some(MsgKey::Delete),
        "Rename" => Some(MsgKey::Rename),
        "Copy" => Some(MsgKey::Copy),
        "Cut" => Some(MsgKey::Cut),
        "Paste" => Some(MsgKey::Paste),
        "Refresh" => Some(MsgKey::Refresh),
        "Search" => Some(MsgKey::Search),
        "Back" => Some(MsgKey::Back),
        "Next" => Some(MsgKey::Next),
        "Finish" => Some(MsgKey::Finish),
        "Yes" => Some(MsgKey::Yes),
        "No" => Some(MsgKey::No),
        "Open" => Some(MsgKey::Open),
        "Edit" => Some(MsgKey::Edit),
        "Browse" => Some(MsgKey::Browse),
        "Help" => Some(MsgKey::Help),
        "Select all" | "Select All" => Some(MsgKey::SelectAll),
        "Settings" => Some(MsgKey::Settings),
        "Home" => Some(MsgKey::Home),
        "Properties" => Some(MsgKey::Properties),
        "Name" => Some(MsgKey::Name),
        "System" => Some(MsgKey::System),
        "Display" => Some(MsgKey::Display),
        "Sound" => Some(MsgKey::Sound),
        "Network" => Some(MsgKey::Network),
        "Storage" => Some(MsgKey::Storage),
        "Language" => Some(MsgKey::Language),
        "Keyboard" => Some(MsgKey::Keyboard),
        "Accounts" => Some(MsgKey::Accounts),
        "Security" => Some(MsgKey::Security),
        "Privacy" => Some(MsgKey::Privacy),
        "Updates" => Some(MsgKey::Updates),
        "About" => Some(MsgKey::About),
        "Time & language" => Some(MsgKey::TimeAndLanguage),
        "Region" => Some(MsgKey::Region),
        "Background" => Some(MsgKey::Background),
        "Colours" | "Colors" => Some(MsgKey::Colors),
        "Themes" => Some(MsgKey::Themes),
        "Light" => Some(MsgKey::Light),
        "Dark" => Some(MsgKey::Dark),
        "Custom" => Some(MsgKey::Custom),
        "Clipboard" => Some(MsgKey::Clipboard),
        "Notifications" => Some(MsgKey::Notifications),
        "Shut down" => Some(MsgKey::ShutDown),
        "Task Manager" => Some(MsgKey::TaskManager),
        "Personalize" => Some(MsgKey::Personalize),
        _ => None,
    }
}

/// Complete Ukrainian dictionary for every UI label and string introduced after `phrases.rs` generation.
fn extra_uk(en: &str) -> Option<&'static str> {
    Some(match en {
        // Common UI / controls
        "Applied" => "Застосовано",
        "Auto" => "Авто",
        "Automatic (default)" => "Автоматично (типово)",
        "0 (Off)" => "0 (Вимк.)",
        "fps" => "FPS",
        "Standard" => "Стандарт",
        "Drivers" => "Драйвери",
        "Working in Background" | "Working In Background" => "Робота у фоновому режимі",
        "Mute" => "Вимкнути звук",
        "Muted" => "Без звуку",
        "manual only" => "лише вручну",
        "never" => "ніколи",
        "Partial hidraw" => "Частковий доступ hidraw",
        "Active" => "Активно",
        "Busy" => "Зайнятий",
        "Disabled" => "Вимкнено",
        "Working" => "Працює",
        "6-bit" => "6 біт",
        "8-bit" => "8 біт",
        "10-bit" => "10 біт",
        "DSC" => "DSC",
        "No DSC" => "Без DSC",
        "RGB" => "RGB",
        "YCbCr 4:4:4" => "YCbCr 4:4:4",
        "YCbCr 4:2:2" => "YCbCr 4:2:2",
        "YCbCr 4:2:0" => "YCbCr 4:2:0",
        "None" => "Немає",
        "(none)" => "(немає)",
        "Unknown" => "Невідомо",
        "N/A" => "Н/Д",
        "Unlimited" => "Без ліміту",
        "Manual" => "Вручну",
        "Live" => "Наживо",
        "Ready" => "Готово",
        "Installed" => "Встановлено",
        "Not installed (manual)" => "Не встановлено (вручну)",
        "Smooth" => "Згладжено",
        "Hard pixels" => "Чіткі пікселі",
        "NFUA OS" => "NFUA OS",
        "CPU Tuning" => "Налаштування ЦП",
        "Ubuntu" => "Ubuntu",
        "Details" => "Деталі",
        "▾  Details" => "▾  Деталі",
        "▸  Details" => "▸  Деталі",
        "Original" => "Оригінал",
        "Corrected" => "Після фільтра",
        "Status Pills" => "Індикатори стану",
        "Warning" => "Попередження",
        "Error" => "Помилка",
        "Pass" => "Гаразд",
        "Warn" => "Увага",
        "Fail" => "Збій",
        "Read notes  →" => "Читати нотатки  →",
        "What's New in NFUA OS — Patch Notes" | "What's New in NFUA OS -- Patch Notes" => {
            "Що нового в NFUA OS — Нотатки до випуску"
        }
        "Release highlights, speedups & changelog · nfuaos.org/patches" => {
            "Основні зміни, прискорення та список оновлень · nfuaos.org/patches"
        }
        "Scanning /var/lib/dpkg/status asynchronously..." => {
            "Асинхронне сканування /var/lib/dpkg/status..."
        }
        "No updates waiting." => "Оновлень немає.",
        "System UI font" => "Системний шрифт інтерфейсу",
        "Monospace font" => "Моноширинний шрифт",
        "No monospace fonts were found; Automatic uses the system's monospace alias." => {
            "Моноширинних шрифтів не знайдено; «Автоматично» використовує системний псевдонім monospace."
        }
        "fontconfig (~/.config/fontconfig/fonts.conf): synced natively by NFUA OS" => {
            "fontconfig (~/.config/fontconfig/fonts.conf): синхронізується нативно NFUA OS"
        }
        "Font families (~/.config/nfua/shell/font-roles.json): \"ui\" and \"mono\"; empty = Automatic" => {
            "Сімейства шрифтів (~/.config/nfua/shell/font-roles.json): \"ui\" і \"mono\"; порожньо = Автоматично"
        }
        "Xfce xsettings: GTK live · Xft X resources: Qt next start" => {
            "Xfce xsettings: GTK наживо · Xft X-ресурси: Qt після наступного запуску"
        }
        "Stored in: ~/.config/nfua/shell/theme.json → ui_style   ·   Applied by: all running shell daemons switch live" => {
            "Зберігається в: ~/.config/nfua/shell/theme.json → ui_style   ·   Застосовується: усі активні демони оболонки перемикаються наживо"
        }
        "Stored in: ~/.config/nfua/shell/theme.json → modern_palette   ·   Applied by: all running shell daemons switch live" => {
            "Зберігається в: ~/.config/nfua/shell/theme.json → modern_palette   ·   Застосовується: усі активні демони оболонки перемикаються наживо"
        }
        "No connected display output found for mode switching." => {
            "Не знайдено підключених відеовиходів для перемикання режиму."
        }
        "The desktop is drawn at the largest scale; displays with a smaller one are scaled down by the graphics card." => {
            "Робочий стіл малюється в найбільшому масштабі; дисплеї з меншим масштабом масштабуються відеокартою."
        }
        "Applied via CurrentMetaMode (preserving rotation and AllowGSYNCCompatible=Off while VRR is off)." => {
            "Застосовується через CurrentMetaMode (зі збереженням повороту й AllowGSYNCCompatible=Off, поки VRR вимкнено)."
        }
        "Applied via xrandr for the selected display output." => {
            "Застосовується через xrandr для вибраного відеовиходу."
        }
        "Stored in: X server state (blocked at startup by xorg.conf.d) · Applied by: gsync on | off" => {
            "Зберігається в: стані X-сервера (блокується під час запуску через xorg.conf.d) · Застосовується: gsync on | off"
        }
        "Stored in: X server / display driver VRR state · Applied at once" => {
            "Зберігається в: стані VRR X-сервера / відеодрайвера · Застосовується миттєво"
        }
        "Match your monitor's Adaptive-Sync / VRR menu switch. Tip: on uncomposited Linux with stable high FPS, keeping VRR Off usually gives smooth motion with the lowest possible input lag." => {
            "Має відповідати пункту Adaptive-Sync / VRR у меню монітора. Порада: на Linux без композитингу зі стабільним високим FPS вимкнений VRR зазвичай дає плавний рух із мінімальною затримкою введення."
        }
        "The driver's V-Sync for OpenGL programs that leave the choice to the driver. A program's or game's own V-Sync setting wins." => {
            "V-Sync драйвера для програм OpenGL, які передають вибір драйверу. Власне налаштування V-Sync у програмі чи грі має вищий пріоритет."
        }
        "Lets full-screen OpenGL programs hand their frames straight to the screen (page flipping) instead of copying them: less lag. Leave it on." => {
            "Дозволяє повноекранним програмам OpenGL передавати кадри напряму на екран (page flipping) замість копіювання: менша затримка. Краще залишити увімкненим."
        }
        "Bit depth / Dithering depth" => "Глибина кольору / дизеринг",
        "Pin GPU sync to fastest display" => "Прив'язати синхронізацію GPU до найшвидшого дисплея",
        "Stored in: ~/.config/environment.d/proton-fps-limit.conf → DXVK_FRAME_RATE, VKD3D_FRAME_RATE · Applied to games started after the next login" => {
            "Зберігається в: ~/.config/environment.d/proton-fps-limit.conf → DXVK_FRAME_RATE, VKD3D_FRAME_RATE · Діє для ігор, запущених після наступного входу"
        }
        "Mixed refresh rates detected" => "Виявлено різні частоти оновлення",

        // Keyboard / Region / Time & Language live controls
        "Up to 4 layouts. The first one is the default; the switch key goes through them in this order. Every change applies at once and is kept for every sign-in (~/.config/nfua/session/keyboard.json)." => {
            "До 4 розкладок. Перша — типова; клавіша перемикання перебирає їх у цьому порядку. Кожна зміна діє миттєво та зберігається для кожного входу (~/.config/nfua/session/keyboard.json)."
        }
        "+ Add layout..." => "+ Додати розкладку...",
        "Follow regional format" => "За регіональним форматом",
        "24-hour" => "24-годинний",
        "12-hour (AM / PM)" => "12-годинний (AM / PM)",
        "Monday" => "Понеділок",
        "Tuesday" => "Вівторок",
        "Wednesday" => "Середа",
        "Thursday" => "Четвер",
        "Friday" => "П'ятниця",
        "Saturday" => "Субота",
        "Sunday" => "Неділя",
        "Ukraine" => "Україна",
        "United States" => "Сполучені Штати",
        "United Kingdom" => "Велика Британія",
        "Germany" => "Німеччина",
        "Poland" => "Польща",
        "Canada" => "Канада",
        "France" => "Франція",
        "Japan" => "Японія",
        "Match system locale" => "Відповідати системній локалі",
        "Follow system locale" => "Як у системній локалі",
        "Metric (km, °C, kg)" => "Метрична (км, °C, кг)",
        "Imperial (mi, °F, lb)" => "Імперська (милі, °F, фунти)",
        "Stored in ~/.config/nfua/shell/region.json → clock." => {
            "Зберігається в ~/.config/nfua/shell/region.json → clock."
        }
        "Stored in ~/.config/nfua/shell/region.json → week_start." => {
            "Зберігається в ~/.config/nfua/shell/region.json → week_start."
        }
        "Stored in ~/.config/nfua/shell/region.json → country." => {
            "Зберігається в ~/.config/nfua/shell/region.json → country."
        }
        "Populated dynamically from installed system locales (locale -a)." => {
            "Заповнюється динамічно зі встановлених системних локалей (locale -a)."
        }
        "Date format" => "Формат дати",
        "Time format" => "Формат часу",
        "First day of week" => "Перший день тижня",
        "Measurement units" => "Одиниці вимірювання",
        "Numbers preview" => "Попередній перегляд чисел",
        "Units preview" => "Попередній перегляд одиниць",
        "Live date preview" => "Перегляд дати наживо",
        "Live time preview" => "Перегляд часу наживо",
        "Keyboard layouts & input switching" => "Розкладки клавіатури та перемикання мови вводу",
        "Reading active XKB keyboard layouts (setxkbmap -query)..." => {
            "Читання активних розкладок XKB (setxkbmap -query)..."
        }
        "Reading active XKB layouts (setxkbmap -query)..." => {
            "Читання активних розкладок XKB (setxkbmap -query)..."
        }
        "Reading keyboard layouts (setxkbmap -query)..." => {
            "Читання розкладок клавіатури (setxkbmap -query)..."
        }
        "Reading PipeWire / PulseAudio devices (pactl)..." => {
            "Читання пристроїв PipeWire / PulseAudio (pactl)..."
        }
        "Match your monitor OSD setting. Tip: on uncomposited Linux with stable high FPS, keeping VRR Off (here and in your monitor OSD) usually feels just as smooth with the lowest possible input lag." => {
            "Має відповідати налаштуванню в меню монітора (OSD). Порада: на Linux без композитингу зі стабільним високим FPS вимкнений VRR (і тут, і в меню монітора) дає таку ж плавність із мінімальною затримкою введення."
        }
        "Region & number, date, and time formats" => {
            "Регіон і формати чисел, дати та часу"
        }
        "POSIX locale" => "Локаль POSIX",
        "24h / 12h clock" => "24- / 12-годинний годинник",
        "Number format" => "Формат чисел",
        "Active shell locale" => "Активна локаль оболонки",
        "Active system LANG" => "Активна системна LANG",
        "Installed system locales" => "Встановлені системні локалі",
        "LTR" => "Зліва направо (LTR)",
        "RTL" => "Справа наліво (RTL)",
        "Fcitx5 IME" => "Fcitx5 IME",
        "Noto Fonts" => "Шрифти Noto",
        "Optional Language Input & Fonts Pack" => {
            "Додатковий пакет вводу та шрифтів"
        }
        "Install Input & Fonts Pack..." => "Встановити пакет вводу та шрифтів...",
        "Persisted in ~/.config/nfua/locale.json. Supports 111 global languages with live shell preview and RTL script support." => {
            "Зберігається в ~/.config/nfua/locale.json. Підтримує 111 мов світу з попереднім переглядом оболонки наживо та підтримкою письма справа наліво (RTL)."
        }
        "Turns the number pad's NumLock on when you sign in." => {
            "Вмикає NumLock на цифровій клавіатурі під час входу."
        }
        "Applied right away; apps started earlier pick it up when they restart." => {
            "Застосовується миттєво; раніше запущені програми підхоплять зміну після перезапуску."
        }
        "Keyboard layouts" => "Розкладки клавіатури",
        "Switch layouts with" => "Перемикання розкладок",
        "Caps Lock key" => "Клавіша Caps Lock",
        "NumLock at sign-in" => "NumLock під час входу",
        "Keeps the system clock synced with network time servers via timedatectl set-ntp." => {
            "Синхронізує системний годинник із мережевими серверами часу через timedatectl set-ntp."
        }
        "Applied via: timedatectl set-ntp true|false" => {
            "Застосовується через: timedatectl set-ntp true|false"
        }
        "Applied to the whole system via timedatectl set-timezone (asks for your password)." => {
            "Застосовується до всієї системи через timedatectl set-timezone (запитує пароль)."
        }
        "Useful when dual-booting with another OS that expects local time in the BIOS/RTC clock." => {
            "Корисно для подвійного завантаження з іншою ОС, яка очікує місцевий час у годиннику BIOS/RTC."
        }
        "Applied via: timedatectl set-local-rtc 1|0" => {
            "Застосовується через: timedatectl set-local-rtc 1|0"
        }

        // Accessibility (a11y-vision)
        "Visual & Focus Aids" => "Візуальні засоби та фокус",
        "Color Filters (Color Vision)" => "Колірні фільтри (сприйняття кольорів)",
        "LMS Daltonization shifts lost red-green or blue-yellow contrast onto visible color channels with a real-time swatch & status preview." => {
            "Дальтонізація LMS переносить втрачений червоно-зелений або синьо-жовтий контраст у видимі колірні канали з переглядом зразків і індикаторів у реальному часі."
        }
        "Color filter mode" => "Режим колірного фільтра",
        "Filter strength" => "Інтенсивність фільтра",
        "Live Visual Preview" => "Візуальний перегляд наживо",
        "Identity (No filter)" => "Без змін (фільтр вимкнено)",
        "Stored in: ~/.config/nfua/shell/a11y.json (color_vision_mode, color_vision_strength)" => {
            "Зберігається в: ~/.config/nfua/shell/a11y.json (color_vision_mode, color_vision_strength)"
        }
        "Screen Reader & AT-SPI2 Bridge" => "Екранний диктор і міст AT-SPI2",
        "Screen Reader announcements" => "Оголошення екранного диктора",
        "AT-SPI2 Accessibility Bridge" => "Міст доступності AT-SPI2",
        "Speech Rate" => "Швидкість мовлення",
        "Orca Screen Reader" => "Екранний диктор Orca",
        "Bridge Active" => "Міст активний",
        "0.5 ns Idle Gate" => "Шлюз простою 0,5 нс",
        "Optional APT Pack" => "Додатковий пакет APT",
        "Install Orca Screen Reader..." => "Встановити екранний диктор Orca...",
        "Announces focused controls, dialogs, and live status regions over Speech Dispatcher (SSIP)." => {
            "Озвучує елементи керування у фокусі, діалоги та динамічні області стану через Speech Dispatcher (SSIP)."
        }
        "Exposes the pure-Rust semantic widget tree on org.a11y.Bus for assistive tools (0.5 ns idle gate when off)." => {
            "Надає семантичне дерево віджетів на чистому Rust у шині org.a11y.Bus для допоміжних засобів (затримка 0,5 нс у режимі простою)."
        }
        "Adjusts Speech Dispatcher speaking speed (-100 slowest to +100 fastest)." => {
            "Регулює швидкість мовлення Speech Dispatcher (від -100 найповільніше до +100 найшвидше)."
        }
        "On-demand screen reader & speech bundle (kept optional so the base OS stays lean):" => {
            "Додатковий набір екранного диктора та синтезу мовлення (не обов'язковий, щоб базова система залишалася легкою):"
        }
        "Stored in: ~/.config/nfua/shell/a11y.json (screen_reader, atspi_bridge, speech_rate)" => {
            "Зберігається в: ~/.config/nfua/shell/a11y.json (screen_reader, atspi_bridge, speech_rate)"
        }
        "High Contrast Mode" => "Режим високої контрастності",
        "Always Show Keyboard Focus Rings" => "Завжди показувати рамку фокуса клавіатури",
        "Reduce Motion" => "Зменшити анімації та рух",
        "Boosts borders, selection outlines, and text contrast across NFUA OS shell surfaces." => {
            "Підсилює межі, контури виділення та контрастність тексту на поверхнях оболонки NFUA OS."
        }
        "Keeps high-visibility keyboard focus outlines visible even after pointer interactions." => {
            "Зберігає чіткі контури фокуса клавіатури видимими навіть після дій мишею."
        }
        "Minimizes window springs, animated scene motion, and transition effects." => {
            "Мінімізує пружну анімацію вікон, рух живих сцен і ефекти переходів."
        }
        "Stored in: ~/.config/nfua/shell/a11y.json (high_contrast, always_show_focus_ring, reduce_motion)" => {
            "Зберігається в: ~/.config/nfua/shell/a11y.json (high_contrast, always_show_focus_ring, reduce_motion)"
        }
        "Sticky Keys" => "Липкі клавіші",
        "Slow Keys" => "Повільні клавіші",
        "Bounce Keys" => "Захист від повторних натискань (Bounce Keys)",
        "Mouse Keys" => "Керування вказівником з клавіатури",
        "Set in the X server (XKB) until you sign out" => {
            "Застосовано в X-сервері (XKB) до виходу із сеансу"
        }
        "Stored in: ~/.config/nfua/session/config.json (a11y_...)" => {
            "Зберігається в: ~/.config/nfua/session/config.json (a11y_...)"
        }
        "Press Shift, Ctrl, or Alt one key at a time instead of holding them together." => {
            "Натискайте Shift, Ctrl або Alt по одній клавіші замість одночасного утримання."
        }
        "Requires holding a key briefly before it registers to prevent accidental presses." => {
            "Вимагає короткого утримання клавіші для спрацювання, щоб уникнути випадкових натискань."
        }
        "Ignores fast accidental duplicate key presses." => {
            "Ігнорує швидкі випадкові повторні натискання тієї самої клавіші."
        }
        "Lets the numeric keypad move the mouse cursor." => {
            "Дозволяє рухати вказівник миші за допомогою цифрової клавіатури."
        }
        "Stored in: xfconf accessibility /StickyKeys" => {
            "Зберігається в: xfconf accessibility /StickyKeys"
        }
        "Stored in: xfconf accessibility /SlowKeys" => {
            "Зберігається в: xfconf accessibility /SlowKeys"
        }
        "Stored in: xfconf accessibility /BounceKeys" => {
            "Зберігається в: xfconf accessibility /BounceKeys"
        }
        "Stored in: xfconf accessibility /MouseKeys" => {
            "Зберігається в: xfconf accessibility /MouseKeys"
        }

        // Update auto & Battery & Laptop & Performance & GPU & CPU
        "Reading nfua-install --updates list --json..." => {
            "Читання nfua-install --updates list --json..."
        }
        "Managed by nfua-install --updates auto on|off. Waits during Game Mode, battery, or metered connections." => {
            "Керується через nfua-install --updates auto on|off. Чекає під час Ігрового режиму, роботи від батареї або лімітного з'єднання."
        }
        "Backed by: nfua-install --updates auto on|off" => {
            "Забезпечується через: nfua-install --updates auto on|off"
        }
        "Every day" => "Щодня",
        "Once a week" => "Раз на тиждень",
        "All updates" => "Усі оновлення",
        "Security updates only" => "Лише оновлення безпеки",
        "Check and install" => "Перевіряти та встановлювати",
        "Check and tell me" => "Перевіряти та повідомляти",
        "Local time for scheduled checks (nfua-install --updates auto set time=HH:MM)." => {
            "Місцевий час для запланованих перевірок (nfua-install --updates auto set time=HH:MM)."
        }
        "APT::Periodic switches" => "Перемикачі APT::Periodic",
        "Release upgrade prompt" => "Підказка оновлення випуску",
        "Auto-update timer" => "Таймер автооновлення",
        "DDC/CI" => "DDC/CI",
        "Sends brightness via brightness-toggle / nfua-osd when DDC/CI is available." => {
            "Керує яскравістю через brightness-toggle / nfua-osd, коли доступний DDC/CI."
        }
        "Mutes the active default playback sink via pactl set-sink-mute." => {
            "Вимикає звук основного пристрою відтворення через pactl set-sink-mute."
        }
        "Mutes the active default recording source via pactl set-source-mute." => {
            "Вимикає звук основного пристрою запису через pactl set-source-mute."
        }
        "Always shown while moving and resizing (NFUA window manager)" => {
            "Завжди показується під час переміщення та зміни розміру (віконний менеджер NFUA)"
        }
        "Keep windows visible instead of showing an outline while moving them." => {
            "Показувати вміст вікна замість рамки під час переміщення."
        }
        "Stored in: xfconf xfwm4 /general/box_move" => {
            "Зберігається в: xfconf xfwm4 /general/box_move"
        }
        "Keep windows visible instead of showing an outline while resizing them." => {
            "Показувати вміст вікна замість рамки під час зміни розміру."
        }
        "Stored in: xfconf xfwm4 /general/box_resize" => {
            "Зберігається в: xfconf xfwm4 /general/box_resize"
        }
        "Off sets drives.autoplay to \"nothing\"; On restores \"ask\"." => {
            "Вимк. встановлює drives.autoplay = \"nothing\"; Увімк. повертає \"ask\"."
        }
        "Stored in: ~/.config/nfua/taskbar/config.json → drives.autoplay" => {
            "Зберігається в: ~/.config/nfua/taskbar/config.json → drives.autoplay"
        }
        "Reading /sys/class/power_supply..." => "Читання /sys/class/power_supply...",
        "Lowers power consumption via power-profiles-daemon (powerprofilesctl set power-saver / balanced)." => {
            "Знижує енергоспоживання через power-profiles-daemon (powerprofilesctl set power-saver / balanced)."
        }
        "Applied via: powerprofilesctl set power-saver" => {
            "Застосовується через: powerprofilesctl set power-saver"
        }
        "100% (no limit)" => "100% (без обмеження)",
        "80% (recommended)" => "80% (рекомендовано)",
        "100% (full)" => "100% (повний заряд)",
        "~60% (conservation)" => "~60% (режим збереження)",
        "Preserves long-term battery capacity via io.github.nfuaos.ChargeLimit1." => {
            "Зберігає довготривалу ємність батареї через io.github.nfuaos.ChargeLimit1."
        }
        "Detecting laptop drivers (/sys/devices/platform, /sys/class/powercap)..." => {
            "Визначення драйверів ноутбука (/sys/devices/platform, /sys/class/powercap)..."
        }
        "Model" => "Модель",
        "Not reported" => "Не повідомлено",
        "Detected controls" => "Виявлені засоби керування",
        "Laptop" => "Ноутбук",
        "This computer does not report laptop battery or vendor controls." => {
            "Цей комп'ютер не повідомляє про батарею ноутбука чи фірмові модулі керування."
        }
        "Cooling & fan profile" => "Охолодження та профіль вентилятора",
        "CPU power limit (max performance)" => {
            "Ліміт потужності CPU (максимальна продуктивність)"
        }
        "Unlock manufacturer CPU power throttle (PL1)" => {
            "Зняти заводське обмеження потужності CPU (PL1)"
        }
        "Applied via: /sys/class/powercap/intel-rapl-mmio:0 (+ intel-rapl:0, never lowered) and a boot unit" => {
            "Застосовується через: /sys/class/powercap/intel-rapl-mmio:0 (+ intel-rapl:0, без заниження) та службу завантаження"
        }
        "Applied via: /sys/class/powercap/intel-rapl:0 and a boot unit" => {
            "Застосовується через: /sys/class/powercap/intel-rapl:0 та службу завантаження"
        }
        "Pauses the conservative thermal daemon and raises the CPU wattage cap to the processor's rated TDP for higher sustained gaming performance. Fans run louder and the chassis gets warmer; hardware thermal protection (~100°C) stays active." => {
            "Призупиняє консервативний тепловий демон і піднімає ліміт потужності CPU до номінального TDP процесора для вищої стабільної ігрової продуктивності. Вентилятори працюватимуть голосніше, а корпус нагріватиметься більше; апаратний теплозахист (~100°C) залишається активним."
        }
        "Battery charge limit" => "Ліміт заряду батареї",
        "Charges to 100% (no limit)" => "Заряджається до 100% (без обмеження)",
        "Current limit: unknown" => "Поточний ліміт: невідомо",
        "Keeping the battery below full most of the time slows its wear. Kept for every start." => {
            "Обмеження повного заряду більшість часу сповільнює знос батареї. Зберігається при кожному запуску."
        }
        "Display & graphics fixes" => "Виправлення дисплея та графіки",
        "Fix Intel laptop screen & window freezing (disable Panel Self-Refresh)" => {
            "Виправити зависання екрана та вікон на ноутбуках Intel (вимкнути Panel Self-Refresh)"
        }
        "Fixes visual freezes on Intel eDP laptop displays where windows stop updating until you move the mouse (writes i915.enable_psr=0)." => {
            "Усуває візуальні зависання на вбудованих дисплеях Intel eDP, коли вікна не оновлюються до руху мишею (записує i915.enable_psr=0)."
        }
        "Stored in: /etc/modprobe.d/99-nfua-intel-no-psr.conf (initramfs updated)" => {
            "Зберігається в: /etc/modprobe.d/99-nfua-intel-no-psr.conf (initramfs оновлено)"
        }
        "Restart required to apply" => "Для застосування потрібне перезавантаження",
        "Hardware extras" => "Додаткові параметри обладнання",
        "Reading CPU mitigations (nfua-sysprop / /proc/cmdline)..." => {
            "Читання захисних механізмів CPU (nfua-sysprop / /proc/cmdline)..."
        }
        "Current boot" => "Поточне завантаження",
        "Next boot" => "Наступне завантаження",
        "CPU vulnerabilities" => "Вразливості CPU",
        "External GRUB override" => "Зовнішнє перевизначення GRUB",
        "On — Safe Default (recommended)" => "Увімк. — Безпечно типово (рекомендовано)",
        "Off — Max Performance (mitigations=off)" => {
            "Вимк. — Макс. продуктивність (mitigations=off)"
        }
        "On — Safe Default" => "Увімк. — Безпечно типово",
        "Off — Max Performance" => "Вимк. — Макс. продуктивність",
        "Trade-off: Mitigations guard against speculative-execution leaks (Spectre/Meltdown/MDS). Changing writes GRUB config via nfua-sysprop and applies after reboot." => {
            "Компроміс: механізми захисту захищають від витоків спекулятивного виконання (Spectre/Meltdown/MDS). Зміна записує конфігурацію GRUB через nfua-sysprop і діє після перезавантаження."
        }
        "Apply change" => "Застосувати зміну",
        "Reading /proc/meminfo & /sys/block/zram*..." => {
            "Читання /proc/meminfo і /sys/block/zram*..."
        }
        "Physical RAM" => "Фізична ОЗП",
        "Swap" => "Підкачка (Swap)",
        "No swap active" => "Підкачка не активна",
        "ZRAM devices" => "Пристрої ZRAM",
        "No active ZRAM swap devices" => "Немає активних пристроїв ZRAM",
        "Kernel VM tuning" => "Параметри віртуальної пам'яті ядра",

        // GPU / CPU Clocks
        "Power Limit (Watts)" => "Ліміт потужності (Вт)",
        "Active limit" => "Активний ліміт",
        "Allowed range" => "Допустимий діапазон",
        "Boot persistence" => "Застосування при старті",
        "Not persisted at boot" => "Не зберігається при запуску",
        "Target power limit" => "Цільовий ліміт потужності",
        "Default" => "Типово",
        "−10 W" => "−10 Вт",
        "+10 W" => "+10 Вт",
        "−250 MHz" => "−250 МГц",
        "+250 MHz" => "+250 МГц",
        "−50 MHz" => "−50 МГц",
        "+50 MHz" => "+50 МГц",
        "−100 MHz" => "−100 МГц",
        "+100 MHz" => "+100 МГц",
        "Applying GPU settings... confirm the password prompt (Polkit) if one appears." => {
            "Застосування параметрів GPU... підтвердьте запит пароля (Polkit), якщо він з'явиться."
        }
        "Reading GPU telemetry and clocks (GPU helper / nvidia-smi)..." => {
            "Читання телеметрії та частот GPU (помічник GPU / nvidia-smi)..."
        }
        "Desktop Snappiness — VRAM Idle Floor (Anti-Jelly)" => {
            "Чуйність інтерфейсу — Мінімальна частота VRAM (Анти-желе)"
        }
        "The driver lowers VRAM clocks freely when idle (lowest power)." => {
            "Драйвер вільно знижує частоту VRAM у простої (мінімальне енергоспоживання)."
        }
        "VRAM idle floor" => "Нижній поріг VRAM",
        "Core Clock Cap (Optional Efficiency / Cool & Quiet)" => {
            "Обмеження частоти ядра (Ефективність / Тиша й прохолода)"
        }
        "Unlimited (Stock)" => "Без обмежень (Сток)",
        "Cap Max Core" => "Обмежити макс. частоту ядра",
        "Maximum core clock" => "Максимальна частота ядра",
        "The core boosts as high as the card allows." => {
            "Ядро розганяється наскільки дозволяє відеокарта."
        }
        "PowerMizer Mode (Zero-Root, On the Fly)" => {
            "Режим PowerMizer (Без root, на льоту)"
        }
        "Prefer Max Performance (1)" => "Макс. продуктивність (1)",
        "Adaptive (0)" => "Адаптивний (0)",
        "Max Performance (1)" => "Макс. продуктивність (1)",
        "Auto (2)" => "Авто (2)",
        "Applies at once through nvidia-settings (no password). Max Performance keeps clocks high while apps run." => {
            "Застосовується миттєво через nvidia-settings (без пароля). «Макс. продуктивність» утримує високі частоти під час роботи програм."
        }
        "Follow Power Plan automatically" => {
            "Автоматично дотримуватися схеми живлення"
        }
        "Saved for the power plan switch: Power saver → Adaptive, Balanced → Auto, High performance → Max Performance." => {
            "Збережено для перемикання схем живлення: Економія → Адаптивний, Збалансована → Авто, Висока продуктивність → Макс. продуктивність."
        }
        "Stored in: ~/.config/nfua/settings/gpu.json → powermizer_mode, powermizer_follow_plan" => {
            "Зберігається в: ~/.config/nfua/settings/gpu.json → powermizer_mode, powermizer_follow_plan"
        }
        "Boot Persistence" => "Застосування під час завантаження",
        "Apply at boot (AC power only — skips automatically on laptop battery)" => {
            "Застосовувати при старті (лише від мережі — автоматично пропускається на батареї ноутбука)"
        }
        "Stored by the GPU helper (io.github.nfuaos.Gpu1) as a boot step." => {
            "Зберігається помічником GPU (io.github.nfuaos.Gpu1) як крок завантаження."
        }
        "Apply Clocks" => "Застосувати частоти",
        "Reset to Stock" => "Скинути до стокових",
        "Read-only: the GPU helper (io.github.nfuaos.Gpu1) is not installed or does not support clocks yet. Live numbers come from nvidia-smi; PowerMizer above still works." => {
            "Лише читання: помічник GPU (io.github.nfuaos.Gpu1) не встановлений або ще не підтримує частоти. Дані наживо надходять з nvidia-smi; PowerMizer вище працює."
        }
        "Detecting graphics cards (sysfs, no card is woken up)..." => {
            "Пошук відеокарт (sysfs, сплячі карти не пробуджуються)..."
        }
        "No GPU detected" => "GPU не виявлено",
        "1 GPU detected" => "Виявлено 1 GPU",
        "Hybrid graphics · RTD3-safe" => "Гібридна графіка · безпечно для RTD3",
        "Graphics" => "Графіка",
        "No graphics card was found under /sys/class/drm." => {
            "У /sys/class/drm не знайдено жодної відеокарти."
        }
        "GPU" => "Відеокарта",
        "Power State" => "Стан живлення",
        "The kernel has put this card to sleep to save battery. Settings does not wake it just to read numbers; start a game or app on it, then press Refresh." => {
            "Ядро приспало цю відеокарту для економії батареї. Параметри не пробуджують її лише для зчитування чисел; запустіть на ній гру або програму й натисніть «Оновити»."
        }
        "DPM Performance Mode" => "Режим продуктивності DPM",
        "Intel GT clocks are shown read-only. The driver scales them between the allowed range on its own; the power plan (Power & sleep) decides how eagerly the whole chip boosts." => {
            "Частоти Intel GT показані лише для читання. Драйвер сам регулює їх у допустимих межах; схема живлення (Живлення і сон) визначає, наскільки агресивно розганяється чип."
        }
        "No live numbers: the GPU helper and nvidia-smi did not answer." => {
            "Немає даних наживо: помічник GPU і nvidia-smi не відповіли."
        }
        "This card has no tuning controls here; its driver manages the clocks." => {
            "Для цієї карти тут немає параметрів керування; її драйвер сам керує частотами."
        }
        "Reading CPU clocks (helper / sysfs)..." => {
            "Читання частот CPU (помічник / sysfs)..."
        }
        "CPU Downclock Presets" => "Пресети мінімальної частоти CPU",
        "Stock: the driver's own range and defaults." => {
            "Сток: стандартний діапазон і типові налаштування драйвера."
        }
        "Lowest floor, power-saving EPP and Turbo off: coolest and quietest." => {
            "Найнижчий поріг, енергоощадний EPP і вимкнений Turbo: найпрохолодніше та найтихіше."
        }
        "Your own floor, cap, governor, EPP and Turbo." => {
            "Власний нижній поріг, верхнє обмеження, governor, EPP та Turbo."
        }
        "Minimum clock floor" => "Мінімальний поріг частоти",
        "Maximum clock cap" => "Максимальне обмеження частоти",
        "Turbo Boost" => "Turbo Boost",
        "Lets the cores run above their base clock when there is thermal headroom." => {
            "Дозволяє ядрам працювати вище базової частоти, якщо є запас за температурою."
        }
        "Governor" => "Регулятор (Governor)",
        "Energy Performance Preference (EPP)" => {
            "Профіль енергоефективності (EPP)"
        }
        "Stored by the helper (io.github.nfuaos.Gpu1.SetCpuClockPolicy) as a boot step." => {
            "Зберігається помічником (io.github.nfuaos.Gpu1.SetCpuClockPolicy) як крок завантаження."
        }
        "Apply CPU Clocks" => "Застосувати частоти CPU",
        "Read-only: the helper (io.github.nfuaos.Gpu1) does not offer CPU clock control yet. Live numbers come straight from sysfs." => {
            "Лише читання: помічник (io.github.nfuaos.Gpu1) ще не підтримує керування частотами CPU. Числа наживо зчитуються напряму із sysfs."
        }
        "Applying CPU clocks... confirm the password prompt (Polkit) if one appears." => {
            "Застосування частот CPU... підтвердьте запит пароля (Polkit), якщо він з'явиться."
        }

        // Mouse & Wheel & Touchpad & Default apps & Network & Gaming & Accounts
        "Active keyboard layouts" => "Активні розкладки клавіатури",
        "No layouts reported by the X server" => {
            "X-сервер не повідомив про жодну розкладку"
        }
        "Off: middle-click does not paste highlighted text into terminals or apps." => {
            "Вимк.: клацання середньою кнопкою не вставляє виділений текст у термінали чи програми."
        }
        "Stored in: session XSETTINGS Gtk/EnablePrimaryPaste + ~/.config/gtk-3.0 and gtk-4.0 settings.ini" => {
            "Зберігається в: сесійному XSETTINGS Gtk/EnablePrimaryPaste + settings.ini у ~/.config/gtk-3.0 і gtk-4.0"
        }
        "Scroll wheel (nfua-scroll)" => "Коліщатко прокрутки (nfua-scroll)",
        "When on, nfua-scroll scales each mouse wheel notch by the line count below." => {
            "Коли увімкнено, nfua-scroll масштабує кожен клац коліщатка миші на вказану нижче кількість рядків."
        }
        "Applied via: nfua-scroll --enable | --disable" => {
            "Застосовується через: nfua-scroll --enable | --disable"
        }
        "Applied immediately via nfua-scroll --set lines=N." => {
            "Застосовується миттєво через nfua-scroll --set lines=N."
        }
        "Keeps Ctrl+wheel zoom and Shift+wheel stepping precise (1 notch = 1 step)." => {
            "Зберігає точність масштабування Ctrl+коліщатко та прокрутки Shift+коліщатко (1 клац = 1 крок)."
        }
        "Applied via: nfua-scroll --set modifier_once=true|false" => {
            "Застосовується через: nfua-scroll --set modifier_once=true|false"
        }
        "Detected pointer(s)" => "Виявлені маніпулятори",
        "Reading automatic sign-in state (nfua-accounts)..." => {
            "Читання стану автоматичного входу (nfua-accounts)..."
        }
        "Sign in automatically on startup" => "Автоматичний вхід під час запуску",
        "Applied via: nfua-accounts --autologin on|off <user> --yes" => {
            "Застосовується через: nfua-accounts --autologin on|off <user> --yes"
        }
        "Reading account details (nfua-accounts)..." => {
            "Читання даних облікового запису (nfua-accounts)..."
        }
        "Username" => "Ім'я користувача",
        "Account type" => "Тип облікового запису",
        "Account picture" => "Зображення облікового запису",
        "Custom picture set" => "Встановлено власне зображення",
        "Default avatar" => "Стандартний аватар",
        "Account" => "Обліковий запис",
        "Current user details unavailable" => "Дані поточного користувача недоступні",
        "Reading local accounts (nfua-accounts)..." => {
            "Читання локальних облікових записів (nfua-accounts)..."
        }
        "Other users" => "Інші користувачі",
        "No other local user accounts on this PC." => {
            "На цьому ПК немає інших локальних облікових записів."
        }
        "Reading system clock & timezone (timedatectl)..." => {
            "Читання системного годинника та часового поясу (timedatectl)..."
        }
        "Current date & time" => "Поточні дата й час",
        "Clock synchronisation" => "Синхронізація годинника",
        "Synchronised (NTP active)" => "Синхронізовано (NTP активний)",
        "NTP enabled (syncing)" => "NTP увімкнено (триває синхронізація)",
        "Manual (NTP off)" => "Вручну (NTP вимкнено)",
        "Lock Default Apps" => "Заблокувати типові програми",
        "Installers and updates cannot change your default apps: your choices are put back. Changes you make on this page are kept." => {
            "Інсталятори та оновлення не зможуть змінити ваші типові програми: вибір автоматично відновиться. Зміни на цій сторінці зберігаються."
        }
        "Stored in: ~/.config/nfua/settings/default-apps-lock.json" => {
            "Зберігається в: ~/.config/nfua/settings/default-apps-lock.json"
        }
        "Reading default applications (gio mime)..." => {
            "Читання типових програм (gio mime)..."
        }
        "Reading network adapters (nmcli / ip / sysfs)..." => {
            "Читання мережевих адаптерів (nmcli / ip / sysfs)..."
        }
        "Adapters" => "Адаптери",
        "No physical Ethernet or Wi-Fi adapters detected." => {
            "Фізичних адаптерів Ethernet чи Wi-Fi не виявлено."
        }
        "Interface" => "Інтерфейс",
        "Status" => "Стан",
        "IPv4 address" => "Адреса IPv4",
        "Default gateway" => "Основний шлюз",
        "DNS servers" => "Сервери DNS",
        "MAC address" => "MAC-адреса",
        "Checking Steam config.vdf..." => "Перевірка Steam config.vdf...",
        "Steam Shader Pre-Caching" => "Попереднє кешування шейдерів Steam",
        "Steam is not installed (config.vdf not found)" => {
            "Steam не встановлений (config.vdf не знайдено)"
        }
        "Shader Pre-Caching" => "Кешування шейдерів",
        "Enabled" => "Увімкнено",
        "Steam status" => "Стан Steam",
        "Running (close Steam before editing config.vdf)" => {
            "Запущений (закрийте Steam перед редагуванням config.vdf)"
        }
        "Not running" => "Не запущений",
        "Config file" => "Файл конфігурації",
        "Querying nfua-gamemode --status..." => "Запит nfua-gamemode --status...",
        "Live status" => "Стан наживо",
        "Querying nfua-presets --status..." => "Запит nfua-presets --status...",
        "Preset Wheel" => "Колесо пресетів",
        "Reading the monitor's refresh rate..." => {
            "Читання частоти оновлення монітора..."
        }
        "Smooth Gaming (Refresh - 3 FPS + VSync)" => {
            "Плавна гра (Частота - 3 FPS + VSync)"
        }
        "Caps games just below the monitor's refresh rate: no tearing, low latency, even frame pacing. Uses ~/.config/framepace/config, which running games pick up within 250 ms, no restart needed." => {
            "Обмежує частоту кадрів трохи нижче частоти монітора: без розривів кадру, з низькою затримкою та рівним часом кадру. Використовує ~/.config/framepace/config — запущені ігри підхоплюють зміни за 250 мс без перезапуску."
        }
        "Device" => "Пристрій",
        "Touchpad" => "Сенсорна панель",
        "No touchpad device detected." => "Сенсорну панель не виявлено.",
        "Touchpad enabled" => "Сенсорну панель увімкнено",
        "Enable or disable the built-in touchpad." => {
            "Увімкнути або вимкнути вбудовану сенсорну панель."
        }
        "Tap with a single finger to single-click" => "Дотик одним пальцем замість натискання",
        "Tap the touchpad lightly instead of pressing down to click." => {
            "Легко торкніться сенсорної панелі замість фізичного натискання."
        }
        "Natural scrolling" => "Природна прокрутка",
        "Scroll content in the same direction as your fingers move." => {
            "Прокручувати вміст у напрямку руху пальців."
        }
        "Turn touchpad off while typing (palm rejection)" => {
            "Вимикати сенсорну панель під час друку (захист від долоні)"
        }
        "Ignore accidental touchpad brushes while typing." => {
            "Ігнорувати випадкові дотики до сенсорної панелі під час набору тексту."
        }
        "Scanning /sys/class/bluetooth & rfkill..." => {
            "Сканування /sys/class/bluetooth та rfkill..."
        }
        "Bluetooth" => "Bluetooth",
        "No Bluetooth adapter found in /sys/class/bluetooth." => {
            "У /sys/class/bluetooth не знайдено жодного адаптера Bluetooth."
        }
        "Turned off by hardware switch (hard rfkill)" => {
            "Вимкнено апаратним перемикачем (hard rfkill)"
        }
        "Turned off (soft rfkill / airplane mode)" => {
            "Вимкнено програмно (soft rfkill / режим польоту)"
        }
        "Quiet" => "Тихо",
        "Quiet: no pop-ups, stays in Notification Center · Off: muted completely" => {
            "Тихо: без спливних вікон, лишається в Центрі сповіщень · Вимк.: повністю без звуку та вікон"
        }
        "Reading connected RandR outputs..." => "Читання підключених виходів RandR...",
        "Detecting..." => "Визначення...",
        "Default (driver auto)" => "Типово (автоматично драйвером)",
        "Fastest active display" => "Найшвидший активний дисплей",
        "Active GPU sync target" => "Активна ціль синхронізації GPU",
        "Pin GPU sync to fastest display (prevents 60 Hz lock)" => {
            "Прив'язати синхронізацію GPU до найшвидшого дисплея (усуває фіксацію 60 Гц)"
        }
        "Generates ~/.config/environment.d/60-nfua-display-sync.conf (__GL_SYNC_DISPLAY_DEVICE) when mixed refresh rates are detected." => {
            "Створює ~/.config/environment.d/60-nfua-display-sync.conf (__GL_SYNC_DISPLAY_DEVICE), коли виявлено різні частоти оновлення."
        }
        "Stored in: ~/.config/environment.d/60-nfua-display-sync.conf · ~/.config/nfua/settings/display-sync.json" => {
            "Зберігається в: ~/.config/environment.d/60-nfua-display-sync.conf · ~/.config/nfua/settings/display-sync.json"
        }
        "Match Secondary Monitor Scale" => "Узгодити масштаб додаткового монітора",

        // USB Topology
        "Refresh Ports" => "Оновити порти",
        "Scanning USB buses" => "Сканування шин USB",
        "Active buses" => "Активні шини",
        "Controllers" => "Контролери",
        "Clean Direct" => "Чистий прямий",
        "Devices" => "Пристрої",
        "Bottlenecks" => "Вузькі місця",
        "No USB root hubs found under /sys/bus/usb/devices." => {
            "У /sys/bus/usb/devices не знайдено кореневих концентраторів USB."
        }
        "CLEAN DIRECT" => "ЧИСТИЙ ПРЯМИЙ",
        "SHARED BUS" => "СПІЛЬНА ШИНА",
        "BOTTLENECK" => "ВУЗЬКЕ МІСЦЕ",
        "EMPTY" => "ПОРОЖНІЙ",
        "Always Awake" => "Завжди активний",
        "Autosuspend" => "Автопризупинення",
        "WebHID Ready" => "Готово до WebHID",
        "No hidraw uaccess" => "Немає доступу hidraw uaccess",
        "Unknown speed" => "Невідома швидкість",
        "Read-only: sysfs, /proc/interrupts and /dev/hidraw, no root. Polling = fastest HID interrupt endpoint (bInterval). CPU-Direct controllers have the shortest path to the cores; keep a 4K/8K receiver alone on one." => {
            "Лише читання: sysfs, /proc/interrupts і /dev/hidraw, без root. Опитування = найшвидша кінцева точка переривань HID (bInterval). Прямі контролери CPU мають найкоротший шлях до ядер; тримайте приймач 4K/8K на одному такому контролері наодинці."
        }

        // Mouse Properties + Esports Pro
        "Esports Pro" => "Кіберспорт Pro",
        "Open Esports Pro Tester..." => "Тестер Кіберспорт Pro...",
        "Wheel..." => "Коліщатко...",
        "Pointers..." => "Вказівники...",
        "Properties..." => "Властивості...",
        "Use Default" => "Типова схема",
        "Handwriting" => "Рукописне введення",
        "Unavailable" => "Недоступно",
        "Vertical Resize" => "Зміна розміру по вертикалі",
        "Horizontal Resize" => "Зміна розміру по горизонталі",
        "Diagonal Resize 1" => "Зміна розміру по діагоналі 1",
        "Diagonal Resize 2" => "Зміна розміру по діагоналі 2",
        "Move" => "Переміщення",
        "Alternate Select" => "Альтернативний вибір",
        "Link Select" => "Вибір посилання",
        "Click a cursor role to inspect its real bitmap preview. Press Apply or OK to activate." => {
            "Натисніть роль вказівника, щоб побачити його реальний растр. Натисніть «Застосувати» або «Гаразд» для активації."
        }
        "Select a pointer speed:" => "Виберіть швидкість руху вказівника:",
        "Esports Input Profile" => "Кіберспортивний профіль введення",
        "Quick Access" => "Швидкий доступ",
        "Show location of pointer when I press the CTRL key" => {
            "Позначати розташування вказівника при натисканні CTRL"
        }
        "Enable custom wheel scroll scaling" => {
            "Увімкнути власне масштабування прокрутки коліщатком"
        }
        "One step per notch while holding Ctrl / Alt / Shift" => {
            "Один крок на клац при утриманні Ctrl / Alt / Shift"
        }
        "Horizontal wheel tilt is passed straight through to each application; the wheel helper only scales vertical scrolling." => {
            "Горизонтальний нахил коліщатка передається напряму програмам; помічник коліщатка масштабує лише вертикальну прокрутку."
        }
        "ClickLock is not shown: nothing on this system holds the primary button down after a long press." => {
            "ClickLock не показано: у цій системі немає залипання основної кнопки після тривалого натискання."
        }
        "Mouse (libinput)" => "Миша (libinput)",
        "Mouse (evdev)" => "Миша (evdev)",
        "Pointing device" => "Координатний пристрій",
        "Floating pointer" => "Відключений вказівник",
        "This device is working properly." => "Цей пристрій працює належним чином.",
        "This device is currently disabled." => "Цей пристрій наразі вимкнений.",
        "No pointing device selected." => "Не вибрано жодного координатного пристрою.",
        "No pointer devices detected." => "Координатних пристроїв не виявлено.",
        "Polling Rate & Jitter (125 – 8000 Hz)" => {
            "Частота опитування та джитер (125 – 8000 Гц)"
        }
        "Peak" => "Пік",
        "Tier" => "Рівень",
        "Avg interval" => "Сер. інтервал",
        "P99 spike" => "Пік P99",
        "median interval" => "медіанний інтервал",
        "Move the mouse in fast circles" => "Швидко водіть мишею по колу",
        "Raw / Flatness Verifier (1:1 Accel Spotter)" => {
            "Перевірка сирого вводу / лінійності 1:1 (без акселерації)"
        }
        "Sweep slowly, then flick fast" => "Проведіть повільно, потім різко флікніть",
        "Raw \u{0394}" => "Сирий Δ",
        "Screen \u{0394}" => "Екран Δ",
        "Gain" => "Коеф.",
        "Slow" => "Повільно",
        "Fast" => "Швидко",
        "Fast/Slow" => "Швидко/Пов.",
        "Reset Test" => "Скинути тест",
        "Hardware & Kernel Esport Spotter" => {
            "Кіберспортивна перевірка обладнання та ядра"
        }
        "Not scanned" => "Не скановано",
        "No USB mouse or receiver found" => {
            "USB-мишу або приймач не знайдено"
        }
        "USB bus" => "Шина USB",
        "USB Ports" => "Порти USB",
        "Accel" => "Акселер.",
        "No libinput mouse" => "Немає миші libinput",
        "Pure Flat (0.00)" => "Чисто плаский (0.00)",
        "Force Pure Flat 1:1" => "Увімкнути чистий 1:1",
        "USB power" => "Живлення USB",
        "Always Awake (on)" => "Завжди активний (on)",
        "HID access" => "Доступ HID",
        "WebHID / Wine Ready (hidraw read/write)" => {
            "Готово до WebHID / Wine (читання/запис hidraw)"
        }
        "No hidraw uaccess (configurators cannot connect)" => {
            "Немає доступу hidraw uaccess (конфігуратори не зможуть підключитись)"
        }
        "No hidraw node for this device" => "Для цього пристрою немає вузла hidraw",
        "Window contents" => "Вміст вікна",
        "Scroll / paste" => "Прокрутка / вставка",
        "Wheel helper unknown" => "Стан помічника невідомий",
        "paste on" => "вставка увімк.",
        "paste off" => "вставка вимк.",
        "live" => "наживо",

        // Night Light location preset cities
        "Dublin" => "Дублін",
        "Amsterdam" => "Амстердам",
        "Brussels" => "Брюссель",
        "Madrid" => "Мадрид",
        "Lisbon" => "Лісабон",
        "Rome" => "Рим",
        "Zurich" => "Цюрих",
        "Vienna" => "Відень",
        "Prague" => "Прага",
        "Budapest" => "Будапешт",
        "Bucharest" => "Бухарест",
        "Chisinau" => "Кишинів",
        "Vilnius" => "Вільнюс",
        "Riga" => "Рига",
        "Tallinn" => "Таллінн",
        "Helsinki" => "Гельсінкі",
        "Stockholm" => "Стокгольм",
        "Oslo" => "Осло",
        "Copenhagen" => "Копенгаген",
        "Athens" => "Афіни",
        "Istanbul" => "Стамбул",
        "Toronto" => "Торонто",
        "Chicago" => "Чикаго",
        "Denver" => "Денвер",
        "Phoenix" => "Фінікс",
        "Los Angeles" => "Лос-Анджелес",
        "Vancouver" => "Ванкувер",
        "Mexico City" => "Мехіко",
        "Sao Paulo" => "Сан-Паулу",
        "Buenos Aires" => "Буенос-Айрес",
        "Cairo" => "Каїр",
        "Johannesburg" => "Йоганнесбург",
        "Dubai" => "Дубай",
        "New Delhi" => "Нью-Делі",
        "Singapore" => "Сінгапур",
        "Hong Kong" => "Гонконг",
        "Sydney" => "Сідней",
        "Melbourne" => "Мельбурн",
        "Auckland" => "Окленд",

        _ => return None,
    })
}

// ---------------------------------------------------------------------------
// Generic / Chrome / Dialog Formatters
// ---------------------------------------------------------------------------

pub fn on_off(loc: &str, on: bool) -> &'static str {
    tr_for(loc, if on { "On" } else { "Off" })
}

pub fn about_info(loc: &str) -> AboutInfo<'static> {
    if is_uk(loc) {
        return AboutInfo {
            app_name: "Параметри NFUA",
            version: "1.0.0 (Нативний Rust)",
            summary: "Швидкий нативний центр параметрів X11 та класична Панель керування > Система.",
            bullets: &[
                "12 категорій і 66 підсторінок згідно з SETTINGS-MAP.md",
                "Субмілісекундний пошук і миттєві асинхронні опитування системи",
                "Живі шпалери Phase 2 і картка індексу продуктивності ELO",
            ],
            shortcuts: &[
                ("Ctrl+F", "Знайти параметр"),
                ("Alt+Left / Backspace", "Повернутися назад"),
                ("F5", "Оновити живі параметри"),
                ("F1", "Про Параметри NFUA"),
                ("Esc", "Закрити пошук / Вийти"),
            ],
            footer: "NFUA OS — Суспільне надбання (Unlicense / CC0 1.0)",
        };
    }
    AboutInfo {
        app_name: "NFUA Settings",
        version: "1.0.0 (Native Rust)",
        summary: "Fast native X11 Settings Hub & Classic Control Panel > System.",
        bullets: &[
            "12 categories & 66 sub-pages matching SETTINGS-MAP.md",
            "Sub-millisecond search & zero-stall async system probes",
            "Live Wallpapers Phase 2 & Classic System ELO Card",
        ],
        shortcuts: &[
            ("Ctrl+F", "Find a setting"),
            ("Alt+Left / Backspace", "Go back"),
            ("F5", "Refresh live settings"),
            ("F1", "About NFUA Settings"),
            ("Esc", "Close search / Exit"),
        ],
        footer: "NFUA OS — Public Domain (Unlicense / CC0 1.0)",
    }
}

pub fn format_no_results(loc: &str, query: &str) -> String {
    if is_uk(loc) {
        format!("Немає результатів для «{query}»")
    } else {
        format!("No results for {query}")
    }
}

pub fn format_revert_msg(loc: &str, secs: u64) -> String {
    if is_uk(loc) {
        let word = if secs % 10 == 1 && secs % 100 != 11 {
            "секунду"
        } else if (2..=4).contains(&(secs % 10)) && !(12..=14).contains(&(secs % 100)) {
            "секунди"
        } else {
            "секунд"
        };
        format!("Повернення до попередніх параметрів через {secs} {word}.")
    } else {
        let sfx = if secs == 1 { "" } else { "s" };
        format!("Going back to the previous settings in {secs} second{sfx}.")
    }
}

pub fn format_stored_line(loc: &str, stored: &str, reload: &str) -> String {
    if is_uk(loc) {
        if reload.is_empty() {
            format!("Зберігається в: {stored}")
        } else {
            format!("Зберігається в: {stored}   ·   Застосовується: {reload}")
        }
    } else if reload.is_empty() {
        format!("Stored in: {stored}")
    } else {
        format!("Stored in: {stored}   ·   Applied by: {reload}")
    }
}

pub fn format_based_on(loc: &str, real_sys: &str) -> String {
    if is_uk(loc) {
        format!("На базі {real_sys}")
    } else {
        format!("Based on {real_sys}")
    }
}

pub fn format_accent_info(loc: &str, hex: &str) -> String {
    if is_uk(loc) {
        format!(
            "Акцент оболонки ({hex}): керує підсвічуванням, посиланнями, перемикачами та значками Параметрів."
        )
    } else {
        format!(
            "Shell accent ({hex}): controls highlights, links, switches, and Settings icons."
        )
    }
}

pub fn recommended_word(loc: &str) -> &'static str {
    let translated = tr_for(loc, "100% (Recommended)");
    if let Some(i) = translated.find('(') {
        let inner = translated[i + 1..].trim_end_matches(')').trim();
        if !inner.is_empty() && inner != "Recommended" {
            return inner;
        }
    }
    if is_uk(loc) {
        "Рекомендовано"
    } else {
        "Recommended"
    }
}

pub fn format_resolution_label(loc: &str, rw: u32, rh: u32, recommended: bool) -> String {
    if recommended {
        format!("{rw} × {rh} ({})", recommended_word(loc))
    } else {
        format!("{rw} × {rh}")
    }
}

/// Translate dynamic choice labels used in dropdowns and `ItemKind::Choice` buttons.
pub fn tr_choice_label<'a>(loc: &str, lbl: &'a str) -> Cow<'a, str> {
    if let Some(prefix) = lbl.strip_suffix(" (Recommended)") {
        let rec = recommended_word(loc);
        return Cow::Owned(format!("{prefix} ({rec})"));
    }
    if is_uk(loc) {
        if let Some(num) = lbl.strip_suffix("-bit") {
            if num.trim().bytes().all(|b| b.is_ascii_digit()) {
                return Cow::Owned(format!("{} біт", num.trim()));
            }
        }
    }
    tr_dyn_for(loc, lbl)
}

pub fn format_display_mode_line(loc: &str, mon: &str, w: u32, h: u32, rate_s: &str) -> String {
    let rate = if is_uk(loc) {
        Cow::Owned(rate_s.replace(" Hz", " Гц"))
    } else {
        Cow::Borrowed(rate_s)
    };
    format!("{mon} — {w} × {h} @ {rate}")
}

pub fn format_display_no_mode(loc: &str, mon: &str) -> String {
    if is_uk(loc) {
        format!("{mon} — немає активного режиму")
    } else {
        format!("{mon} — no active mode")
    }
}

pub fn format_display_link_line(loc: &str, badge: &str, summary: &str) -> String {
    if is_uk(loc) {
        let s = tr_adv_value(loc, "", summary);
        format!("Канал: {badge} · {s}")
    } else {
        format!("Link: {badge} · {summary}")
    }
}

pub fn format_drive_line(
    loc: &str,
    label: &str,
    fstype: &str,
    free_gb: f64,
    total_gb: f64,
) -> String {
    if is_uk(loc) {
        format!("{label} ({fstype}) — вільно {free_gb:.1} ГБ із {total_gb:.1} ГБ")
    } else {
        format!("{label} ({fstype}) — {free_gb:.1} GB free of {total_gb:.1} GB")
    }
}

pub fn format_installed_apps_hdr(loc: &str, total: usize) -> String {
    if is_uk(loc) {
        format!("Встановлено {total} пакунків (dpkg)")
    } else {
        format!("{total} installed packages (dpkg)")
    }
}

pub fn tr_start_size_dims(loc: &str, cur: &str) -> &'static str {
    if is_uk(loc) {
        match cur {
            "compact" => "407 × 443 пкс  ·  рядки 28 пкс  ·  значки 22 пкс  ·  текст 12 пкс",
            "large" => "470 × 560 пкс  ·  рядки 38 пкс  ·  значки 30 пкс  ·  текст 15 пкс",
            _ => "407 × 490 пкс  ·  рядки 32 пкс  ·  значки 24 пкс  ·  текст 13 пкс",
        }
    } else {
        match cur {
            "compact" => "407 × 443 px  ·  rows 28 px  ·  icons 22 px  ·  text 12 px",
            "large" => "470 × 560 px  ·  rows 38 px  ·  icons 30 px  ·  text 15 px",
            _ => "407 × 490 px  ·  rows 32 px  ·  icons 24 px  ·  text 13 px",
        }
    }
}

pub fn format_update_card(
    loc: &str,
    up: Option<&sysdata::UpdateSnapshot>,
) -> (bool, String, String, String, String) {
    let Some(up) = up else {
        return (
            false,
            tr_for(loc, "Reading the update state…").to_string(),
            tr_for(loc, "Scanning /var/lib/dpkg/status asynchronously...").to_string(),
            String::new(),
            String::new(),
        );
    };
    if is_uk(loc) {
        let ch = if up.os_channel == "Ubuntu Linux" {
            "Ubuntu Linux"
        } else {
            up.os_channel.as_str()
        };
        if up.pending_updates == 0 {
            (
                true,
                tr_for(loc, "You're up to date").to_string(),
                format!(
                    "Остання перевірка: {}   ·   перевірено {} пакунків за {:.1} мс",
                    up.last_checked, up.installed_packages, up.parse_ms
                ),
                "NFUA OS (Нативна оболонка Rust) — Оновлень немає.".to_string(),
                format!("{ch} — Оновлень немає."),
            )
        } else {
            (
                false,
                tr_for(loc, "Updates available").to_string(),
                format!(
                    "Очікують оновлення: {}   ·   Остання перевірка: {}   ({:.1} мс)",
                    up.pending_updates, up.last_checked, up.parse_ms
                ),
                "NFUA OS — Готово".to_string(),
                format!("{ch} — очікують оновлення пакунків: {}", up.pending_updates),
            )
        }
    } else if up.pending_updates == 0 {
        (
            true,
            tr_for(loc, "You're up to date").to_string(),
            format!(
                "Last checked: {}   ·   {} packages scanned in {:.1} ms",
                up.last_checked, up.installed_packages, up.parse_ms
            ),
            "NFUA OS (Native Rust Shell) — No updates waiting.".to_string(),
            format!("{} — No updates waiting.", up.os_channel),
        )
    } else {
        (
            false,
            tr_for(loc, "Updates available").to_string(),
            format!(
                "{} update{} waiting.   Last checked: {}   ({:.1} ms)",
                up.pending_updates,
                if up.pending_updates == 1 { "" } else { "s" },
                up.last_checked,
                up.parse_ms
            ),
            "NFUA OS — Ready".to_string(),
            format!("{} — {} package update(s) waiting", up.os_channel, up.pending_updates),
        )
    }
}

pub fn format_update_history_line(loc: &str, h: &sysdata::UpdateHistoryItem) -> String {
    if !is_uk(loc) {
        return format!("{}  ·  {} ({})", h.date, h.action, h.summary);
    }
    let act = match h.action.as_str() {
        "Upgrade" => "Оновлення",
        "Install" => "Встановлення",
        _ => h.action.as_str(),
    };
    let sum = if let Some(n) = h.summary.strip_suffix(" package(s) updated") {
        format!("оновлено пакунків: {n}")
    } else {
        h.summary.clone()
    };
    format!("{}  ·  {act} ({sum})", h.date)
}

pub fn tr_font_loading(loc: &str) -> String {
    if is_uk(loc) {
        format!("{} — завантаження шрифтів...", tr_for(loc, "Automatic (default)"))
    } else {
        format!("{} — loading fonts…", tr_for(loc, "Automatic (default)"))
    }
}

pub fn tr_font_picker_label(loc: &str, raw_label: &str) -> String {
    if !is_uk(loc) {
        return raw_label.to_string();
    }
    if let Some(rest) = raw_label.strip_prefix("Automatic (default) — ") {
        return format!("Автоматично (типово) — {rest}");
    }
    if let Some(cur) = raw_label.strip_suffix(" (not installed)") {
        return format!("{cur} (не встановлено)");
    }
    raw_label.to_string()
}

pub fn tr_font_dropdown_options(loc: &str, opts: Vec<(String, String)>) -> Vec<(String, String)> {
    if !is_uk(loc) {
        return opts;
    }
    opts.into_iter()
        .map(|(k, lbl)| (k, tr_font_picker_label(loc, &lbl)))
        .collect()
}

pub fn format_font_smoothing_state_line(loc: &str, on: bool) -> String {
    let state_s = tr_for(loc, if on { "Smooth" } else { "Hard pixels" });
    if is_uk(loc) {
        format!("Загальносистемний параметр (~/.config/nfua/shell/fonts.json): {state_s}")
    } else {
        format!("Shell-wide setting (~/.config/nfua/shell/fonts.json): {state_s}")
    }
}

// ---------------------------------------------------------------------------
// Hardware / Classic System / Performance Index Card
// ---------------------------------------------------------------------------

pub fn tr_hw_processor(loc: &str, hw: &HardwareInfo) -> String {
    let s = hw.processor_line();
    if is_uk(loc) {
        s.replace(" GHz", " ГГц")
            .replace("Processor", "Процесор")
    } else {
        s
    }
}

pub fn tr_hw_memory(loc: &str, hw: &HardwareInfo) -> String {
    let s = hw.memory_line();
    if is_uk(loc) {
        s.replace(" GB", " ГБ").replace(" usable", " доступно")
    } else {
        s
    }
}

pub fn tr_hw_arch<'a>(loc: &str, arch: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(arch);
    }
    if arch == "64-bit Operating System, x64-based processor" {
        return Cow::Borrowed("64-розрядна операційна система, процесор x64");
    }
    if arch == "64-bit Operating System, ARM-based processor" {
        return Cow::Borrowed("64-розрядна операційна система, процесор ARM");
    }
    if let Some(bits) = arch.strip_suffix("-bit Operating System") {
        return Cow::Owned(format!("{bits}-розрядна операційна система"));
    }
    Cow::Borrowed(arch)
}

pub fn tr_hw_pen_touch<'a>(loc: &str, pt: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(pt);
    }
    if let Some(rest) = pt.strip_prefix("Pen or Touch Input is available (") {
        let name = rest.strip_suffix(')').unwrap_or(rest);
        return Cow::Owned(format!("Доступне введення пером або дотиком ({name})"));
    }
    tr_dyn_for(loc, pt)
}

pub fn tr_bench_tier_name(loc: &str, tier_id: &str, en_name: &str) -> &'static str {
    if !is_uk(loc) {
        return sysdata::TIERS
            .iter()
            .find(|t| t.id == tier_id)
            .map(|t| t.name)
            .unwrap_or("Office PC");
    }
    match tier_id {
        "potato-pc" => "Картопля-ПК",
        "wooden-pc" => "Дерев'яний ПК",
        "toaster" => "Тостер",
        "office-pc" => "Офісний ПК",
        "gaming-pc" => "Ігровий ПК",
        "esports-pc" => "Кіберспортивний ПК",
        "supercomputer" => "Суперкомп'ютер",
        _ => match en_name {
            "Potato PC" => "Картопля-ПК",
            "Wooden PC" => "Дерев'яний ПК",
            "Toaster" => "Тостер",
            "Office PC" => "Офісний ПК",
            "Gaming PC" => "Ігровий ПК",
            "Esports PC" => "Кіберспортивний ПК",
            "Supercomputer" => "Суперкомп'ютер",
            _ => "Офісний ПК",
        },
    }
}

pub fn tr_bench_top_pct<'a>(loc: &str, en_label: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(en_label);
    }
    // Format from sysdata: "Top X% in the world"
    if let Some(rest) = en_label
        .strip_prefix("Top ")
        .and_then(|s| s.strip_suffix(" in the world"))
    {
        return Cow::Owned(format!("Топ {rest} у світі"));
    }
    Cow::Borrowed(en_label)
}

pub fn tr_bench_unit(loc: &str, is_v3: bool) -> &'static str {
    if is_v3 {
        "ELO"
    } else if is_uk(loc) {
        "БАЛИ"
    } else {
        "PTS"
    }
}

pub fn tr_classic_search_hit(loc: &str) -> String {
    tr_for(loc, "System   —   Control Panel (Classic)").to_string()
}

// ---------------------------------------------------------------------------
// Advanced Display
// ---------------------------------------------------------------------------

pub fn format_probed_fields(loc: &str, count: usize, ms: f64) -> String {
    if is_uk(loc) {
        let ms_txt = if ms < 1.0 {
            "< 1 мс".to_string()
        } else {
            format!("{ms:.0} мс")
        };
        format!("Полів: {count} · опитування за {ms_txt}")
    } else {
        let ms_txt = if ms < 1.0 {
            "< 1 ms".to_string()
        } else {
            format!("{ms:.0} ms")
        };
        format!("{count} fields · probed in {ms_txt}")
    }
}

pub fn tr_adv_lag_summary(loc: &str, raw: &str) -> String {
    if !is_uk(loc) {
        return raw.to_string();
    }
    raw.lines()
        .map(tr_adv_lag_line)
        .collect::<Vec<_>>()
        .join("\n")
}

fn tr_adv_lag_line(line: &str) -> String {
    if line == crate::adv_display::NO_LAG_TEXT {
        return "Проблем, що додають затримку, не виявлено — конвеєр виводу чистий".to_string();
    }
    let clean = line.strip_prefix("⚠  ").unwrap_or(line);
    let prefix = if line.starts_with("⚠  ") { "⚠  " } else { "" };
    if clean == "Desktop compositor (xfwm4 use_compositing) is ON — adds 1–2 frames of input lag." {
        return format!(
            "{prefix}Композитор робочого столу (xfwm4 use_compositing) увімкнений — додає 1–2 кадри затримки введення."
        );
    }
    if clean == "Display VRR / G-SYNC Compatible is ON — keep Off if you notice VRR flicker or micro-latency." {
        return format!(
            "{prefix}Увімкнено VRR / G-SYNC Compatible — вимкніть, якщо помічаєте мерехтіння VRR або мікрозатримку."
        );
    }
    if clean == "Driver Sync to VBlank is ON — limits OpenGL apps to the monitor refresh rate." {
        return format!(
            "{prefix}Синхронізація VBlank у драйвері увімкнена — обмежує програми OpenGL частотою оновлення монітора."
        );
    }
    if clean == "Allow Flipping is OFF — full-screen OpenGL games copy frames instead of page-flipping." {
        return format!(
            "{prefix}Allow Flipping вимкнено — повноекранні ігри OpenGL копіюють кадри замість прямого перемикання сторінок."
        );
    }
    if clean.starts_with("The monitor has no active mode (black screen):") {
        return format!(
            "{prefix}Монітор не має активного режиму (чорний екран): вимкніть і знову увімкніть монітор або від'єднайте та знову підключіть кабель."
        );
    }
    if clean.starts_with("Refresh rate is ") && clean.contains(" while the monitor offers ") {
        let translated = clean
            .replace("Refresh rate is ", "Частота оновлення становить ")
            .replace(" while the monitor offers ", ", тоді як монітор підтримує ")
            .replace(" at ", " на ")
            .replace(" Hz", " Гц");
        return format!("{prefix}{translated}");
    }
    line.to_string()
}

pub fn tr_adv_value<'a>(loc: &str, row_id: &str, val: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(val);
    }
    if row_id == "compositor" {
        if val == "Off (lowest input lag)" {
            return Cow::Borrowed("Вимк. (мінімальна затримка введення)");
        }
        if val == "On (adds ~1–2 frames of latency)" {
            return Cow::Borrowed("Увімк. (додає ~1–2 кадри затримки)");
        }
    }
    if row_id == "vblank" {
        if val.starts_with("Off (lowest latency") {
            return Cow::Borrowed("Вимк. (мінімальна затримка; ігрові налаштування V-Sync мають пріоритет)");
        }
        if val.starts_with("On (forced by driver") {
            return Cow::Borrowed("Увімк. (примусово драйвером для програм OpenGL)");
        }
    }
    if row_id == "flipping" {
        if val.starts_with("On (direct") {
            return Cow::Borrowed("Увімк. (прямий вивід у повноекранному OpenGL)");
        }
        if val.starts_with("Off (extra copy") {
            return Cow::Borrowed("Вимк. (зайве копіювання кадрів — вища затримка)");
        }
    }
    if val == "None (not configured · proton-fps-limit.conf)" {
        return Cow::Borrowed("Немає (не налаштовано · proton-fps-limit.conf)");
    }
    if let Some(rest) = val.strip_prefix("None (0 fps)") {
        return Cow::Owned(format!("Без ліміту (0 FPS){}", rest));
    }
    if val == "No monitor detected" {
        return Cow::Borrowed("Монітор не виявлено");
    }
    if val == "Monitor reports no variable refresh range" {
        return Cow::Borrowed("Монітор не повідомляє діапазон змінної частоти (VRR)");
    }
    if val.starts_with("No mode in force (black screen):") {
        return Cow::Borrowed("Немає активного режиму (чорний екран): вимкніть і знову увімкніть монітор або перепідключіть кабель");
    }
    let mut s = val.to_string();
    // Apply structured phrase substitutions cleanly without touching hardware names
    s = s
        .replace(" · also connected: ", " · також підключено: ")
        .replace(" · also: ", " · також: ")
        .replace(" · the monitor's highest here", " · максимум монітора тут")
        .replace(" · the monitor offers ", " · монітор підтримує ")
        .replace(" (from EDID)", " (з EDID)")
        .replace(" to ", " – ")
        .replace(" · blocked in X configuration (xorg.conf.d)", " · заблоковано у X (xorg.conf.d)")
        .replace(" · disabled in X metamode", " · вимкнено в X metamode")
        .replace(" · active now", " · зараз активно")
        .replace("G-SYNC: off", "G-SYNC: вимк.")
        .replace("G-SYNC: on", "G-SYNC: увімк.")
        .replace("indicator: off", "індикатор: вимк.")
        .replace("indicator: on", "індикатор: увімк.")
        .replace("permission: no", "дозвіл: ні")
        .replace("permission: yes", "дозвіл: так")
        .replace("not given", "не надано")
        .replace("not exposed", "не повідомляється")
        .replace(" · card max ", " · макс. карти ")
        .replace("shell scale ", "масштаб оболонки ")
        .replace("from next sign-in", "з наступного входу")
        .replace(" · dithering off", " · дизеринг вимк.")
        .replace(" · dithering ", " · дизеринг ")
        .replace("Dithering: Off", "Дизеринг: Вимк.")
        .replace("Dithering: ", "Дизеринг: ")
        .replace("-bit", " біт")
        .replace("Limited (16–235)", "Обмежений (16–235)")
        .replace("Full (0–255)", "Повний (0–255)")
        .replace("Limited 16:235", "Обмежений 16:235")
        .replace("Full 0:255", "Повний 0:255")
        .replace("Integrated Graphics", "Вбудована графіка")
        .replace("Verified via EDID (", "Підтверджено через EDID (")
        .replace(") + NVIDIA active link (", ") + активний канал NVIDIA (")
        .replace("Verified · HDMI 2.1 ", "Підтверджено · HDMI 2.1 ")
        .replace("Verified · HDMI ", "Підтверджено · HDMI ")
        .replace("Verified · DisplayPort ", "Підтверджено · DisplayPort ")
        .replace("FRL/uncompressed", "FRL / без стиснення")
        .replace("TMDS/uncompressed", "TMDS / без стиснення")
        .replace(" (EDID max)", " (макс. за EDID)")
        .replace(" (EDID max ", " (макс. EDID ")
        .replace("stream (8–10 bpc)", "потік (8–10 bpc)")
        .replace("Hz", "Гц")
        .replace(" W", " Вт")
        .replace(" mm)", " мм)")
        .replace(" fps", " FPS")
        .replace("fps", "FPS")
        .replace("at once; ~/.nvidia-settings-rc restores it at next login", "миттєво; ~/.nvidia-settings-rc відновить при наступному вході")
        .replace("at once; nothing saves it across logins", "миттєво; не зберігається між сеансами")
        .replace("Off (", "Вимк. (")
        .replace("On (", "Увімк. (");
    if s == "Off" {
        return Cow::Borrowed("Вимк.");
    }
    if s == "On" {
        return Cow::Borrowed("Увімк.");
    }
    if s == "Unknown" {
        return Cow::Borrowed("Невідомо");
    }
    Cow::Owned(s)
}

pub fn tr_nv_persistence_note(loc: &str, note: &str) -> Cow<'static, str> {
    if !is_uk(loc) {
        return Cow::Owned(note.to_string());
    }
    Cow::Owned(
        note.replace(
            "at once; ~/.nvidia-settings-rc restores it at next login",
            "миттєво; ~/.nvidia-settings-rc відновить при наступному вході",
        )
        .replace(
            "at once; nothing saves it across logins",
            "миттєво; не зберігається між сеансами",
        ),
    )
}

pub fn adv_mode_is_ok(msg: &str) -> bool {
    msg.starts_with("Applied")
        || msg.starts_with("The previous display settings are")
        || msg.starts_with("Link verified")
        || msg.starts_with("Застосовано")
        || msg.starts_with("Попередні параметри дисплея")
        || msg.starts_with("Канал підтверджено")
}

pub fn adv_mode_is_warn(msg: &str) -> bool {
    msg.starts_with("Dry-run")
        || msg.starts_with("Пробний запуск")
        || msg.starts_with("Link probe:")
        || msg.starts_with("Зонд каналу:")
        || msg.starts_with("Link status:")
        || msg.starts_with("Стан каналу:")
        || msg.contains("EDID verified on /dev/i2c-")
        || msg.contains("Підтверджено через EDID (/dev/i2c-")
}

// ---------------------------------------------------------------------------
// render_live.rs Helpers (GPU, CPU, Battery, Laptop, Mitigations, ZRAM, Time/Region/Lang)
// ---------------------------------------------------------------------------

pub fn tr_form_factor(loc: &str, ff: FormFactor) -> &'static str {
    if !is_uk(loc) {
        return ff.label();
    }
    match ff {
        FormFactor::DesktopAc => "Настільний ПК (від мережі)",
        FormFactor::LaptopAc => "Ноутбук · Від мережі (AC)",
        FormFactor::LaptopBattery => "Ноутбук · Від батареї",
    }
}

pub fn tr_gpu_count(loc: &str, n: usize) -> String {
    if !is_uk(loc) {
        return match n {
            0 => "No GPU detected".to_string(),
            1 => "1 GPU detected".to_string(),
            n => format!("{n} GPUs detected"),
        };
    }
    match n {
        0 => "GPU не виявлено".to_string(),
        1 => "Виявлено 1 GPU".to_string(),
        n => format!("Виявлено {n} GPU"),
    }
}

pub fn tr_gpu_pill(loc: &str, c: &GpuCard) -> String {
    if !is_uk(loc) {
        return c.pill_label();
    }
    let kind = if c.role == GpuRole::Integrated {
        "Інтегрована"
    } else {
        "Дискретна"
    };
    let zz = if c.suspended_rtd3 { " · спить" } else { "" };
    format!("{} {kind}{zz}", c.vendor.label())
}

pub fn tr_gpu_role(loc: &str, c: &GpuCard) -> &'static str {
    if !is_uk(loc) {
        return c.role_label();
    }
    match (c.role, c.boot_vga) {
        (GpuRole::Integrated, true) => "Інтегрована / Дисплей",
        (GpuRole::Integrated, false) => "Інтегрована",
        (GpuRole::Discrete, true) => "Дискретна / Дисплей",
        (GpuRole::Discrete, false) => "Дискретна",
    }
}

pub fn tr_gpu_device_row(loc: &str, c: &GpuCard) -> (&'static str, String) {
    if !is_uk(loc) {
        return crate::gpu_tuning::device_row(c);
    }
    let mut parts = vec![c.card.clone()];
    if !c.pci_slot.is_empty() {
        parts.push(format!("PCI {}", c.pci_slot));
    }
    if !c.driver.is_empty() {
        parts.push(format!("драйвер {}", c.driver));
    }
    parts.push(tr_gpu_role(loc, c).to_string());
    (tr_for(loc, "Device"), parts.join(" · "))
}

pub fn tr_gpu_display_name(loc: &str, c: &GpuCard) -> String {
    let raw = c.display_name();
    if is_uk(loc) {
        raw.replace(" graphics (", " графіка (")
    } else {
        raw
    }
}

pub fn tr_gpu_power_state(loc: &str, c: &GpuCard) -> String {
    if !is_uk(loc) {
        return crate::gpu_tuning::power_state_text(c);
    }
    if c.suspended_rtd3 {
        "Спить (RTD3 · вимкнено)".to_string()
    } else if c.runtime_status.is_empty() || c.runtime_status.eq_ignore_ascii_case("active") {
        "Активна".to_string()
    } else {
        crate::gpu_tuning::power_state_text(c)
    }
}

pub fn tr_gpu_suspended_badge(loc: &str) -> &'static str {
    if is_uk(loc) {
        "Спить (RTD3 · вимкнено)"
    } else {
        crate::gpu_tuning::SUSPENDED_BADGE
    }
}

pub fn tr_gpu_amd_rows(loc: &str, c: &GpuCard, t: &AmdTelemetry) -> Vec<(&'static str, String)> {
    if !is_uk(loc) {
        return crate::gpu_tuning::amd_rows(c, t);
    }
    let mhz = |v: Option<u32>| v.map(|m| format!("{m} МГц")).unwrap_or_else(|| "—".into());
    let watts = |v: Option<f64>| v.map(|w| format!("{w:.0} Вт")).unwrap_or_else(|| "—".into());
    let mut rows = vec![(tr_for(loc, "GPU"), tr_gpu_display_name(loc, c)), tr_gpu_device_row(loc, c)];
    let temp = t.temp_c.map(|v| format!("{v:.0} °C")).unwrap_or_else(|| "— °C".into());
    let fan = match (t.fan_pct, t.fan_rpm) {
        (Some(p), Some(r)) => format!("Вентилятор {p:.0}% ({r} об/хв)"),
        (Some(p), None) => format!("Вентилятор {p:.0}%"),
        (None, Some(r)) => format!("Вентилятор {r} об/хв"),
        (None, None) => "Вентилятор н/д".into(),
    };
    rows.push(("Температура і живлення", format!("{temp} · {fan} · {}", watts(t.power_w))));
    let cap = match (t.cap_w, t.cap_min_w, t.cap_max_w) {
        (Some(c), Some(lo), Some(hi)) => format!("{c:.0} Вт (діапазон {lo:.0} – {hi:.0} Вт)"),
        (Some(c), _, _) => format!("{c:.0} Вт"),
        _ => "Не підтримується цією картою".into(),
    };
    rows.push(("Ліміт потужності", cap));
    rows.push(("Частота ядра", format!("{} наживо (макс. {})", mhz(t.sclk.cur), mhz(t.sclk.max()))));
    let steps = if t.mclk.levels.is_empty() {
        String::new()
    } else {
        format!(" · кроки {}", t.mclk.levels.iter().map(u32::to_string).collect::<Vec<_>>().join(" / "))
    };
    rows.push(("Частота VRAM", format!("{} наживо (макс. {}{steps})", mhz(t.mclk.cur), mhz(t.mclk.max()))));
    rows.push((
        "Рівень продуктивності DPM",
        if t.perf_level.is_empty() { "—".into() } else { t.perf_level.clone() },
    ));
    rows
}

pub fn tr_gpu_amd_plan_label(loc: &str, plan: &str, en_lbl: &'static str) -> &'static str {
    if !is_uk(loc) {
        return en_lbl;
    }
    match plan {
        "power-saver" => "Економія енергії (low)",
        "balanced" => "Збалансовано чуйний (auto)",
        "performance" => "Висока продуктивність (profile_standard)",
        "max-performance" => "Макс. продуктивність (high — без зниження частот)",
        _ => en_lbl,
    }
}

pub fn tr_gpu_amd_note(loc: &str, has_cap: bool, has_nv: bool) -> String {
    if !is_uk(loc) {
        let mut note = "Sets power_dpm_force_performance_level through the GPU helper (io.github.nfuaos.Gpu1.ApplyPowerPlan, password prompt). On battery the driver keeps auto.".to_string();
        if !has_cap {
            note.push_str(" This card does not expose a manual power cap.");
        } else {
            note.push_str(" The power cap is shown read-only.");
        }
        if has_nv {
            note.push_str(" With an NVIDIA card present, the helper applies power plans to the NVIDIA card first.");
        }
        return note;
    }
    let mut note = "Задає power_dpm_force_performance_level через помічника GPU (io.github.nfuaos.Gpu1.ApplyPowerPlan, із запитом пароля). На батареї драйвер утримує auto.".to_string();
    if !has_cap {
        note.push_str(" Ця карта не надає ручного обмеження потужності.");
    } else {
        note.push_str(" Ліміт потужності показаний лише для читання.");
    }
    if has_nv {
        note.push_str(" За наявності карти NVIDIA помічник спершу застосовує схеми живлення до NVIDIA.");
    }
    note
}

pub fn tr_gpu_intel_rows(loc: &str, c: &GpuCard, t: &IntelTelemetry) -> Vec<(&'static str, String)> {
    if !is_uk(loc) {
        return crate::gpu_tuning::intel_rows(c, t);
    }
    let mhz = |v: Option<u32>| v.map(|m| format!("{m} МГц")).unwrap_or_else(|| "—".into());
    let mut rows = vec![(tr_for(loc, "GPU"), tr_gpu_display_name(loc, c)), tr_gpu_device_row(loc, c)];
    let live = match (t.cur_mhz, t.act_mhz) {
        (Some(cur), Some(act)) if act != cur => format!("{cur} МГц запит · {act} МГц фактично"),
        (cur, act) => format!("{} наживо", mhz(act.or(cur))),
    };
    rows.push(("Частота GT", live));
    rows.push(("Дозволений діапазон", format!("{} – {}", mhz(t.min_mhz), mhz(t.max_mhz))));
    let mut hw = format!("RPn {} · RP0 {}", mhz(t.rpn_mhz), mhz(t.rp0_mhz));
    if let Some(b) = t.boost_mhz {
        hw.push_str(&format!(" · boost {b} МГц"));
    }
    rows.push(("Апаратний діапазон", hw));
    rows.push((
        "Схема драйвера",
        if t.xe { "xe (tile0/gt0/freq0)".into() } else { "i915 (gt_*_freq_mhz)".into() },
    ));
    rows
}

pub fn tr_gpu_clock_mode_btn(loc: &str, m: ClockMode) -> &'static str {
    if !is_uk(loc) {
        return m.button_label();
    }
    match m {
        ClockMode::Stock => "Економія (Сток)",
        ClockMode::Snappy => "Чуйний P3 (Рекомендовано)",
        ClockMode::Max => "Макс. швидкість (Без зниження)",
        ClockMode::Custom => "Власний",
    }
}

pub fn tr_gpu_clock_mode_short(loc: &str, m: ClockMode) -> &'static str {
    if !is_uk(loc) {
        return m.short_label();
    }
    match m {
        ClockMode::Stock => "Економія (Сток)",
        ClockMode::Snappy => "Чуйний P3",
        ClockMode::Max => "Макс. швидкість",
        ClockMode::Custom => "Власний поріг",
    }
}

pub fn tr_gpu_telemetry_rows(loc: &str, st: &GpuClocksState) -> Vec<(&'static str, String)> {
    if !is_uk(loc) {
        return crate::gpu_clocks::telemetry_rows(st);
    }
    let t = st.telemetry.clone().unwrap_or_default();
    let c = st.clocks.as_ref();
    let mut rows = Vec::with_capacity(6);
    let name = if t.name.is_empty() { "NVIDIA GPU".to_string() } else { t.name.clone() };
    rows.push((
        "GPU і P-State",
        if t.pstate.is_empty() { name } else { format!("{name} · {}", t.pstate) },
    ));
    let temp = t.temp_c.map(|v| format!("{v:.0} °C")).unwrap_or_else(|| "— °C".into());
    let fan = t.fan_pct.map(|v| format!("Вентилятор {v:.0}%")).unwrap_or_else(|| "Вентилятор н/д".into());
    let pw = t.power_draw_w.map(|v| format!("{v:.1} Вт")).unwrap_or_else(|| "— Вт".into());
    rows.push(("Температура і живлення", format!("{temp} · {fan} · {pw}")));

    let mhz = |v: Option<u32>| v.map(|m| format!("{m} МГц")).unwrap_or_else(|| "—".into());
    let max_gr = t.max_gr_mhz.or(c.map(|c| c.max_gr_mhz));
    let cap = match c.and_then(|c| c.core_cap_mhz) {
        Some(m) => format!("ліміт {m} МГц"),
        None => "Без ліміту".into(),
    };
    rows.push(("Частота ядра", format!("{} наживо (макс. {} · {cap})", mhz(t.cur_gr_mhz), mhz(max_gr))));
    let max_mem = t.max_mem_mhz.or(c.map(|c| c.max_mem_mhz));
    let floor = match c.and_then(|c| c.vram_floor_mhz) {
        Some(m) => format!("поріг {m} МГц"),
        None => "поріг стоковий".into(),
    };
    rows.push(("Частота VRAM", format!("{} наживо ({floor} · макс. {})", mhz(t.cur_mem_mhz), mhz(max_mem))));

    if let Some(c) = c {
        let mut parts = vec![tr_gpu_clock_mode_short(loc, c.mode).to_string()];
        parts.push(if c.follow_power_plan { "За схемою живлення".into() } else { "Вручну".into() });
        parts.push(if c.boot_persisted { "При старті (лише AC)".into() } else { "Не застосовується при старті".into() });
        if c.on_battery {
            parts.push("На батареї (старт пропущено)".into());
        }
        rows.push(("Режим і старт", parts.join(" · ")));
    }
    if st.telemetry_source == GpuClockSource::NvidiaSmi || st.clocks_source == GpuClockSource::NvidiaSmi {
        rows.push((
            "Джерело",
            if st.helper_clocks {
                "nvidia-smi (числа наживо) + помічник GPU (політика частот)".into()
            } else {
                "nvidia-smi, лише читання (помічник GPU ще не повідомляє частоти)".into()
            },
        ));
    }
    rows
}

pub fn format_gpu_power_boot(loc: &str, boot_w: Option<f64>) -> String {
    if is_uk(loc) {
        boot_w
            .map(|w| format!("{w:.0} Вт (gpu-power-limit.service)"))
            .unwrap_or_else(|| "Не зберігається при запуску".into())
    } else {
        boot_w
            .map(|w| format!("{w:.0} W (gpu-power-limit.service)"))
            .unwrap_or_else(|| "Not persisted at boot".into())
    }
}

pub fn format_gpu_power_active(loc: &str, cur_w: f64, def_w: f64) -> String {
    if is_uk(loc) {
        format!("{cur_w:.0} Вт (типово {def_w:.0} Вт)")
    } else {
        format!("{cur_w:.0} W (default {def_w:.0} W)")
    }
}

pub fn format_gpu_power_range(loc: &str, min_w: f64, max_w: f64) -> String {
    if is_uk(loc) {
        format!("{min_w:.0} Вт – {max_w:.0} Вт")
    } else {
        format!("{min_w:.0} W – {max_w:.0} W")
    }
}

pub fn format_watts(loc: &str, w: u32) -> String {
    if is_uk(loc) {
        format!("{w} Вт")
    } else {
        format!("{w} W")
    }
}

pub fn format_mhz(loc: &str, mhz: u32) -> String {
    if is_uk(loc) {
        format!("{mhz} МГц")
    } else {
        format!("{mhz} MHz")
    }
}

pub fn format_gpu_vram_snappy_note(loc: &str, rec: u32, min_mem: u32) -> String {
    if is_uk(loc) {
        format!(
            "Утримує VRAM на рівні {rec} МГц або вище. Не дає пам'яті скидатись до {min_mem} МГц (P8) на 4K/високогерцових дисплеях — прибирає 1-секундне підгальмовування перетягування вікон при ~19 Вт і 0% вентилятора."
        )
    } else {
        format!(
            "Keeps VRAM at {rec} MHz or more. Prevents VRAM from dropping to {min_mem} MHz (P8) on high-Hz/4K displays — kills 1-second window-drag lag at ~19 W & 0% fan."
        )
    }
}

pub fn format_gpu_vram_max_note(loc: &str, max_mem: u32) -> String {
    if is_uk(loc) {
        format!("VRAM постійно тримає максимум {max_mem} МГц (макс. енергоспоживання, без скидання частот).")
    } else {
        format!("VRAM stays at its full {max_mem} MHz all the time (most power, no downclock).")
    }
}

pub fn format_gpu_vram_custom_note(loc: &str, min_mem: u32, max_mem: u32) -> String {
    if is_uk(loc) {
        format!("Виберіть найнижчу дозволену частоту VRAM, {min_mem} – {max_mem} МГц.")
    } else {
        format!("Pick the lowest VRAM clock allowed, {min_mem} – {max_mem} MHz.")
    }
}

pub fn tr_cpu_mode_btn(loc: &str, m: CpuMode) -> &'static str {
    if !is_uk(loc) {
        return m.button_label();
    }
    match m {
        CpuMode::Stock => "Сток",
        CpuMode::PowerSaver => "Економія енергії",
        CpuMode::Balanced => "Збалансовано чуйний (~45% поріг)",
        CpuMode::High => "Висока продуктивність (~65% поріг)",
        CpuMode::Max => "Макс. продуктивність (Без скидання)",
        CpuMode::Custom => "Власний",
    }
}

pub fn tr_cpu_mode_short(loc: &str, m: CpuMode) -> &'static str {
    if !is_uk(loc) {
        return match m {
            CpuMode::Stock => "Stock",
            CpuMode::PowerSaver => "Power Saver",
            CpuMode::Balanced => "Balanced Snappy",
            CpuMode::High => "High Perf",
            CpuMode::Max => "Max Perf",
            CpuMode::Custom => "Custom",
        };
    }
    match m {
        CpuMode::Stock => "Сток",
        CpuMode::PowerSaver => "Економія енергії",
        CpuMode::Balanced => "Збалансовано чуйний",
        CpuMode::High => "Висока продуктивність",
        CpuMode::Max => "Макс. продуктивність",
        CpuMode::Custom => "Власний",
    }
}

pub fn tr_cpu_note(loc: &str, mode: CpuMode, floor: u32, cap: u32) -> String {
    if !is_uk(loc) {
        return match mode {
            CpuMode::Stock => "Stock: the driver's own range and defaults.".to_string(),
            CpuMode::PowerSaver => "Lowest floor, power-saving EPP and Turbo off: coolest and quietest.".to_string(),
            CpuMode::Balanced => format!("Keeps every core at {floor} MHz or more so the desktop never feels sluggish after idle."),
            CpuMode::High => format!("Keeps every core at {floor} MHz or more with a performance-leaning EPP."),
            CpuMode::Max => format!("Every core stays at {cap} MHz: zero downclock (most power and heat)."),
            CpuMode::Custom => "Your own floor, cap, governor, EPP and Turbo.".to_string(),
        };
    }
    match mode {
        CpuMode::Stock => "Сток: стандартний діапазон і типові налаштування драйвера.".to_string(),
        CpuMode::PowerSaver => "Найнижчий поріг, енергоощадний EPP і вимкнений Turbo: найпрохолодніше та найтихіше.".to_string(),
        CpuMode::Balanced => format!("Утримує кожне ядро на частоті {floor} МГц або вище, щоб стільниця ніколи не гальмувала після простою."),
        CpuMode::High => format!("Утримує кожне ядро на частоті {floor} МГц або вище з пріоритетом продуктивності EPP."),
        CpuMode::Max => format!("Усі ядра тримаються на {cap} МГц: без зниження частоти (макс. споживання й нагрів)."),
        CpuMode::Custom => "Власний нижній поріг, верхнє обмеження, governor, EPP та Turbo.".to_string(),
    }
}

pub fn format_cpu_summary_note(loc: &str, gov: &str, epp: &str) -> String {
    let g = if gov.is_empty() { "—" } else { gov };
    if is_uk(loc) {
        let e = if epp.is_empty() { "не надається" } else { epp };
        format!("Governor {g} · EPP {e} (виберіть «Власний», щоб обрати їх самостійно).")
    } else {
        let e = if epp.is_empty() { "not exposed" } else { epp };
        format!("Governor {g} · EPP {e} (pick Custom to choose them yourself).")
    }
}

pub fn tr_cpu_telemetry_rows(loc: &str, st: &CpuClocksState) -> Vec<(&'static str, String)> {
    if !is_uk(loc) {
        return crate::cpu_clocks::telemetry_rows(st);
    }
    let c = &st.info;
    let model = if c.model.is_empty() { "Процесор".to_string() } else { c.model.clone() };
    if !c.available {
        let clock = if c.cur_mhz_avg > 0 {
            if c.cur_mhz_max.saturating_sub(c.cur_mhz_min) <= 25 {
                let r = ((c.cur_mhz_avg + 50) / 100) * 100;
                let shown = if r.abs_diff(c.cur_mhz_avg) <= 10 { r } else { c.cur_mhz_avg };
                format!("{shown} МГц")
            } else {
                format!("{} МГц (мін. {} · макс. {})", c.cur_mhz_avg, c.cur_mhz_min, c.cur_mhz_max)
            }
        } else {
            "—".into()
        };
        let locked_note = if c.bios_locked_note == crate::cpu_clocks::LOCKED_NOTE {
            "Зафіксовано в BIOS/прошивці — масштабування частоти ОС коректно обходиться.".to_string()
        } else if let Some(drv) = c.bios_locked_note
            .strip_prefix(crate::cpu_clocks::LOCKED_NOTE)
            .and_then(|rest| rest.trim().strip_prefix('('))
            .and_then(|s| s.strip_suffix(" reports one fixed clock.)"))
        {
            let drv_uk = if drv == "The driver" { "Драйвер" } else { drv };
            format!("Зафіксовано в BIOS/прошивці ({drv_uk} повідомляє одну фіксовану частоту).")
        } else {
            c.bios_locked_note.clone()
        };
        let mut rows = vec![
            ("Модель CPU", model),
            ("Фіксована частота наживо", if c.cpu_count > 0 { format!("{clock} · ядер: {}", c.cpu_count) } else { clock }),
            ("Стан", locked_note),
        ];
        if !c.driver.is_empty() {
            rows.push(("Драйвер", c.driver.clone()));
        }
        rows.push(("Профіль", tr_form_factor(loc, c.form_factor).into()));
        return rows;
    }
    let mut rows = vec![
        ("Модель CPU", model),
        (
            "Драйвер · Ядра",
            format!("{} · ядер: {}", if c.driver.is_empty() { "cpufreq" } else { &c.driver }, c.cpu_count),
        ),
        (
            "Частота наживо",
            format!("{} / {} / {} МГц (мін. / сер. / макс.)", c.cur_mhz_min, c.cur_mhz_avg, c.cur_mhz_max),
        ),
        (
            "Діапазон",
            format!("апаратно {} – {} МГц · зараз {} – {} МГц", c.hw_min_mhz, c.hw_max_mhz, c.cur_min_mhz, c.cur_max_mhz),
        ),
    ];
    let gov = if c.governor.is_empty() { "—" } else { &c.governor };
    let epp = if c.epp.is_empty() { "не надається" } else { &c.epp };
    let turbo = match (c.turbo_supported, c.turbo_on) {
        (false, _) => "не підтримується",
        (true, true) => "Увімк.",
        (true, false) => "Вимк.",
    };
    rows.push(("Governor · EPP · Turbo", format!("{gov} · {epp} · Turbo {turbo}")));
    let prof = [
        tr_form_factor(loc, c.form_factor).to_string(),
        tr_cpu_mode_short(loc, c.mode).to_string(),
        if c.boot_persisted {
            "При старті (лише AC)".into()
        } else {
            "Не застосовується при старті".into()
        },
    ];
    rows.push(("Профіль", prof.join(" · ")));
    if st.source == CpuSource::Sysfs {
        rows.push(("Джерело", "sysfs, лише читання (помічник ще не підтримує частоти CPU)".into()));
    }
    rows
}

pub fn format_mouse_speed_val(loc: &str, notch: i64, speed: f64, adaptive: bool) -> String {
    if is_uk(loc) {
        let prof = if adaptive { "Адаптивний" } else { "Плаский" };
        format!("{notch} / 11  ({speed:+.1}, {prof})")
    } else {
        let prof = if adaptive { "Adaptive" } else { "Flat" };
        format!("{notch} / 11  ({speed:+.1}, {prof})")
    }
}

pub fn format_scroll_lines(loc: &str, lines: i64) -> String {
    if is_uk(loc) {
        format!("{lines} ряд.")
    } else {
        format!("{lines} lines")
    }
}

pub fn tr_scroll_status<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if raw == "X input driver has no wheel-factor property" {
        return Cow::Borrowed("Драйвер вводу X не має властивості wheel-factor");
    }
    if raw == "Wheel scaling is off (1 step per notch)" {
        return Cow::Borrowed("Масштабування коліщатка вимкнено (1 крок на клац)");
    }
    if raw == "Helper stopped (values saved for next start)" {
        return Cow::Borrowed("Помічник зупинено (значення збережено для наступного запуску)");
    }
    if let Some(rest) = raw
        .strip_prefix("Helper running · ")
        .and_then(|s| s.strip_suffix(" lines/notch · driver patched"))
    {
        return Cow::Owned(format!(
            "Помічник працює · {rest} ряд./клац · драйвер виправлено"
        ));
    }
    if raw == "Wheel helper unknown" {
        return Cow::Borrowed("Стан помічника невідомий");
    }
    Cow::Borrowed(raw)
}

pub fn tr_brightness_label<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if raw == "Monitor brightness not reported (DDC/CI or backlight)" {
        return Cow::Borrowed("Яскравість монітора не повідомляється (DDC/CI або підсвічування)");
    }
    if let Some(id) = raw.strip_prefix("Built-in display (").and_then(|s| s.strip_suffix(')')) {
        return Cow::Owned(format!("Вбудований дисплей ({id})"));
    }
    if let Some(rest) = raw.strip_prefix("External monitor (") {
        let translated = rest
            .replace("DDC/CI bus ", "шина DDC/CI ");
        return Cow::Owned(format!("Зовнішній монітор ({translated}"));
    }
    Cow::Borrowed(raw)
}

pub fn tr_battery_rows(loc: &str, bat: &BatteryState) -> Vec<(&'static str, String)> {
    if !is_uk(loc) {
        return vec![
            ("Battery", bat.summary.clone()),
            ("Battery health", bat.health_text.clone()),
            ("Power draw", bat.watts_text.clone()),
        ];
    }
    let summary = bat
        .summary
        .replace("plugged in, not charging", "підключено до мережі, не заряджається")
        .replace("fully charged", "повністю заряджена")
        .replace("on battery", "від батареї")
        .replace("charging", "заряджається")
        .replace(" h ", " год ")
        .replace(" min left", " хв залишилось")
        .replace(" min to full", " хв до повного");
    let health = if bat.health_text == "Health: Unknown" {
        "Стан: Невідомо".to_string()
    } else {
        bat.health_text.replace("Health: ", "Стан: ")
    };
    let watts = if bat.watts_text == "Power draw now: not reported" {
        "Потужність зараз: не повідомляється".to_string()
    } else {
        bat.watts_text
            .replace("Power draw now: ", "Потужність зараз: ")
            .replace(" W", " Вт")
    };
    vec![
        ("Батарея", summary),
        ("Здоров'я батареї", health),
        ("Енергоспоживання", watts),
    ]
}

pub fn tr_laptop_fan_label<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    match raw {
        "Vendor fan controller (lg-laptop)" => Cow::Borrowed("Контролер вентиляторів (lg-laptop)"),
        "Thermal policy (asus-nb-wmi)" => Cow::Borrowed("Теплова політика (asus-nb-wmi)"),
        "Fan mode (ideapad_acpi)" => Cow::Borrowed("Режим вентиляторів (ideapad_acpi)"),
        "ACPI platform profile" => Cow::Borrowed("Профіль платформи ACPI"),
        "Fan boost (hwmon PWM)" => Cow::Borrowed("Прискорення вентиляторів (hwmon PWM)"),
        _ => Cow::Borrowed(raw),
    }
}

pub fn tr_laptop_fan_choice<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    match raw {
        "Silent" => Cow::Borrowed("Тихий"),
        "Performance (High Fan)" => Cow::Borrowed("Продуктивність (високі оберти)"),
        "No-Noise" => Cow::Borrowed("Безшумний"),
        "Performance / Overboost" => Cow::Borrowed("Продуктивність / Overboost"),
        "Balanced" => Cow::Borrowed("Збалансований"),
        "Full Speed" => Cow::Borrowed("Повна швидкість"),
        "Low Power" => Cow::Borrowed("Низьке споживання"),
        "Performance" => Cow::Borrowed("Продуктивність"),
        "Quiet" => Cow::Borrowed("Тихий"),
        _ => Cow::Borrowed(raw),
    }
}

pub fn tr_laptop_caps(loc: &str, caps: &str) -> String {
    if !is_uk(loc) {
        return caps.to_string();
    }
    caps.replace("charge threshold", "ліміт заряду")
        .replace("Fan profile", "Профіль вентилятора")
}

pub fn tr_laptop_cpu_status(
    loc: &str,
    unlocked: bool,
    max: u32,
    pl1: Option<u32>,
    thermald_installed: bool,
    thermald_active: bool,
) -> String {
    if !is_uk(loc) {
        let daemon = if !thermald_installed {
            "not installed"
        } else if thermald_active {
            "active"
        } else {
            "paused"
        };
        if unlocked {
            return format!("Unlocked to {max} W · Thermal daemon {daemon}");
        }
        let now = pl1.map_or("unknown".to_string(), |p| format!("{p} W"));
        return format!("Current limit: {now} · Rated TDP: {max} W · Thermal daemon: {daemon}");
    }
    let daemon = if !thermald_installed {
        "не встановлений"
    } else if thermald_active {
        "активний"
    } else {
        "призупинений"
    };
    if unlocked {
        format!("Розблоковано до {max} Вт · Тепловий демон {daemon}")
    } else {
        let now = pl1.map_or("невідомо".to_string(), |p| format!("{p} Вт"));
        format!("Поточний ліміт: {now} · Номінальний TDP: {max} Вт · Тепловий демон: {daemon}")
    }
}

pub fn format_laptop_charge_now(loc: &str, pct: Option<u32>) -> String {
    match (is_uk(loc), pct) {
        (true, Some(100)) => "Заряджається до 100% (без обмеження)".to_string(),
        (true, Some(p)) => format!("Зупиняє заряджання на {p}%"),
        (true, None) => "Поточний ліміт: невідомо".to_string(),
        (false, Some(100)) => "Charges to 100% (no limit)".to_string(),
        (false, Some(p)) => format!("Stops charging at {p}%"),
        (false, None) => "Current limit: unknown".to_string(),
    }
}

pub fn tr_laptop_extra_text<'a>(loc: &str, label: &'a str, desc: &'a str) -> (&'a str, &'a str) {
    if !is_uk(loc) {
        return (label, desc);
    }
    let lbl = match label {
        "Fn Lock" => "Блокування Fn (Fn Lock)",
        "USB charging while off" => "Заряджання USB при вимкненні",
        "Hardware reader mode" => "Апаратний режим читання",
        other => other,
    };
    let dsc = match desc {
        "Use the top-row keys as F1-F12 without holding Fn." => {
            "Використовувати верхній ряд клавіш як F1–F12 без утримання Fn."
        }
        "Keep powering the USB ports while the laptop is off or asleep." => {
            "Продовжувати живити порти USB, коли ноутбук вимкнений або в режимі сну."
        }
        "Lower the screen's blue light in the display hardware (eye care)." => {
            "Зменшувати синє світло екрана на рівні апаратного дисплея (захист очей)."
        }
        other => other,
    };
    (lbl, dsc)
}

pub fn tr_mitigation_label<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    match raw {
        "On — Safe Default" => Cow::Borrowed("Увімк. — Безпечно типово"),
        "Off — Max Performance" => Cow::Borrowed("Вимк. — Макс. продуктивність"),
        _ => Cow::Borrowed(raw),
    }
}

pub fn format_mitigation_next(loc: &str, m: &MitigationsState) -> String {
    let base = tr_mitigation_label(loc, &m.next_label);
    if !m.pending_reboot {
        return base.into_owned();
    }
    if is_uk(loc) {
        format!("{base} (очікує перезавантаження)")
    } else {
        format!("{base} (pending reboot)")
    }
}

pub fn format_mitigation_vulns(loc: &str, m: &MitigationsState) -> String {
    if is_uk(loc) {
        format!(
            "всього: {} · захищено: {} · вразливо: {} · не стосується: {}",
            m.total_vulns, m.mitigated, m.vulnerable, m.not_affected
        )
    } else {
        format!(
            "{} total · {} mitigated · {} vulnerable · {} not affected",
            m.total_vulns, m.mitigated, m.vulnerable, m.not_affected
        )
    }
}

pub fn format_ram_usage(loc: &str, used: f64, total: f64, avail: f64) -> String {
    if is_uk(loc) {
        format!("використано {used:.1} ГБ / {total:.1} ГБ ({avail:.1} ГБ доступно)")
    } else {
        format!("{used:.1} GB used / {total:.1} GB total ({avail:.1} GB available)")
    }
}

pub fn format_swap_usage(loc: &str, used: f64, total: f64) -> String {
    if total <= 0.01 {
        return tr_for(loc, "No swap active").to_string();
    }
    if is_uk(loc) {
        format!("використано {used:.2} ГБ / {total:.1} ГБ")
    } else {
        format!("{used:.2} GB used / {total:.1} GB total")
    }
}

pub fn format_zram_devices(loc: &str, devs: &[String]) -> String {
    if devs.is_empty() {
        return tr_for(loc, "No active ZRAM swap devices").to_string();
    }
    let joined = devs.join(" | ");
    if is_uk(loc) {
        joined
            .replace(" GB (", " ГБ (")
            .replace(" MB → ", " МБ → ")
            .replace(" MB (", " МБ (")
            .replace(" · idle", " · простоює")
    } else {
        joined
    }
}

pub fn format_autologin_desc(loc: &str, on: bool, who_opt: Option<&str>, from: &str) -> String {
    if is_uk(loc) {
        let who = who_opt.unwrap_or("поточного користувача");
        if on {
            let src = tr_account_source(from);
            format!("Увімкнено для {who} ({src}). Діятиме з наступного запуску.")
        } else {
            format!("Вимк. — LightDM запитуватиме пароль для {who} під час запуску.")
        }
    } else {
        let who = who_opt.unwrap_or("current user");
        if on {
            format!("Enabled for {who} ({from}). Takes effect on next startup.")
        } else {
            format!("Off — LightDM asks for {who}'s password at startup.")
        }
    }
}

pub fn format_autologin_blockers(loc: &str, blockers: &[String]) -> String {
    let list = blockers.join(", ");
    if is_uk(loc) {
        format!("Перекривається в lightdm.conf.d: {list}")
    } else {
        format!("Blocker in lightdm.conf.d: {list}")
    }
}

fn tr_account_source(from: &str) -> Cow<'_, str> {
    match from {
        "AccountsService" => Cow::Borrowed("AccountsService"),
        "off" => Cow::Borrowed("вимк."),
        other => Cow::Borrowed(other),
    }
}

pub fn tr_account_role(loc: &str, role: &str) -> &'static str {
    if !is_uk(loc) {
        return match role {
            "Administrator" => "Administrator",
            "Standard" => "Standard",
            _ => "Standard",
        };
    }
    match role {
        "Administrator" => "Адміністратор",
        _ => "Звичайний користувач",
    }
}

pub fn format_local_account_type(loc: &str, role: &str) -> String {
    let r = tr_account_role(loc, role);
    if is_uk(loc) {
        format!("Локальний обліковий запис · {r}")
    } else {
        format!("Local Account · {r}")
    }
}

pub fn format_follow_system_lang(loc: &str, sys_lang: &str) -> String {
    if is_uk(loc) {
        format!("Як у системі ({sys_lang})")
    } else {
        format!("Follow system ({sys_lang})")
    }
}

pub fn tr_week_preview(loc: &str, preview_date: &str, preview_wk: &str) -> String {
    let wk = tr_dyn_for(loc, preview_wk);
    if is_uk(loc) {
        format!("{preview_date}   (тиждень починається: {wk})")
    } else {
        format!("{preview_date}   (week starts {wk})")
    }
}

pub fn tr_preview_units(loc: &str, imperial: bool) -> &'static str {
    if is_uk(loc) {
        if imperial {
            "68 °F · 10.0 миль"
        } else {
            "20 °C · 16.1 км"
        }
    } else if imperial {
        "68 °F · 10.0 mi"
    } else {
        "20 °C · 16.1 km"
    }
}

pub fn format_region_time_now(loc: &str, time_s: &str) -> String {
    if !is_uk(loc) {
        return time_s.to_string();
    }
    time_s.replace(" AM", " ДП").replace(" PM", " ПП")
}

pub fn tr_region_date_option(loc: &str, k: &str, en_lbl: &'static str) -> &'static str {
    if !is_uk(loc) {
        return en_lbl;
    }
    match k {
        "DD.MM.YYYY" => "ДД.ММ.РРРР (02.12.2026)",
        "YYYY-MM-DD" => "РРРР-ММ-ДД (2026-12-02)",
        "MM/DD/YYYY" => "ММ/ДД/РРРР (12/02/2026)",
        "DD/MM/YYYY" => "ДД/ММ/РРРР (02/12/2026)",
        _ => en_lbl,
    }
}

pub fn tr_lang_preview_header(loc: &str, native: &str, english: &str) -> String {
    if is_uk(loc) {
        if native == english {
            format!("Попередній перегляд оболонки наживо: {native}")
        } else {
            format!("Попередній перегляд оболонки наживо: {native} ({english})")
        }
    } else if native == english {
        format!("Live shell preview: {native}")
    } else {
        format!("Live shell preview: {native} ({english})")
    }
}

pub fn tr_lang_apply_note(
    loc: &str,
    pending: bool,
    code: &str,
    posix: &str,
    font_hint: &str,
) -> String {
    if is_uk(loc) {
        if pending {
            format!("Вибрано [{code}] · натисніть «Застосувати», щоб зберегти")
        } else {
            format!("Активна [{code}] · {posix} · {font_hint}")
        }
    } else if pending {
        format!("Selected [{code}] · click Apply to save")
    } else {
        format!("Active [{code}] · {posix} · {font_hint}")
    }
}

pub fn tr_lang_extra_pack(loc: &str, pack: &LanguageExtraPack) -> (&'static str, &'static str) {
    if !is_uk(loc) {
        return (pack.title, pack.description);
    }
    let title = match pack.title {
        "Chinese (Simplified) input (Fcitx5) & Noto CJK fonts" => {
            "Китайське (спрощене) введення (Fcitx5) і шрифти Noto CJK"
        }
        "Chinese (Traditional) input (Fcitx5) & Noto CJK fonts" => {
            "Китайське (традиційне) введення (Fcitx5) і шрифти Noto CJK"
        }
        "Japanese input (Fcitx5 Mozc) & Noto CJK fonts" => {
            "Японське введення (Fcitx5 Mozc) і шрифти Noto CJK"
        }
        "Korean input (Fcitx5 Hangul) & Noto CJK fonts" => {
            "Корейське введення (Fcitx5 Hangul) і шрифти Noto CJK"
        }
        "Vietnamese input (Fcitx5 Unikey)" => "В'єтнамське введення (Fcitx5 Unikey)",
        "Extended Noto script fonts pack" => "Розширений набір шрифтів Noto для писемностей",
        other => other,
    };
    let desc = match pack.description {
        "Adds Fcitx5 Chinese input methods, GTK/Qt IME bridges, and Noto CJK fonts." => {
            "Додає методи введення Fcitx5 для китайської мови, мости GTK/Qt IME та шрифти Noto CJK."
        }
        "Adds Fcitx5 Mozc Japanese IME, GTK/Qt IME bridges, and Noto CJK fonts." => {
            "Додає японський метод введення Fcitx5 Mozc, мости GTK/Qt IME та шрифти Noto CJK."
        }
        "Adds Fcitx5 Hangul Korean IME, GTK/Qt IME bridges, and Noto CJK fonts." => {
            "Додає корейський метод введення Fcitx5 Hangul, мости GTK/Qt IME та шрифти Noto CJK."
        }
        "Adds Fcitx5 Unikey input method and GTK/Qt IME bridges." => {
            "Додає метод введення Fcitx5 Unikey та мости GTK/Qt IME."
        }
        "Adds Noto Core & Extra font families for full complex-script shaping and glyphs." => {
            "Додає родини шрифтів Noto Core і Extra для коректного відображення складних писемностей і гліфів."
        }
        other => other,
    };
    (title, desc)
}

pub fn format_lang_apt_pkgs(loc: &str, pkgs: &[&str]) -> String {
    let joined = pkgs.join(" · ");
    if is_uk(loc) {
        format!("Пакунки APT: {joined}")
    } else {
        format!("APT packages: {joined}")
    }
}

pub fn format_lang_ime_env(loc: &str, filename: &str) -> String {
    if is_uk(loc) {
        format!("Середовище IME: ~/.config/environment.d/{filename} (fcitx)")
    } else {
        format!("IME environment: ~/.config/environment.d/{filename} (fcitx)")
    }
}

pub fn format_lang_clock_row(loc: &str, mode_lbl: &str, ex24: &str, ex12: &str) -> String {
    if is_uk(loc) {
        let m = match mode_lbl {
            "24-hour" => "24-годинний",
            "12-hour (AM/PM)" => "12-годинний (ДП/ПП)",
            other => other,
        };
        let e12 = ex12.replace(" AM", " ДП").replace(" PM", " ПП");
        format!("{m} · 24г: {ex24} · 12г: {e12}")
    } else {
        format!("{mode_lbl} · 24h: {ex24} · 12h: {ex12}")
    }
}

pub fn format_lang_date_row(loc: &str, fmt_lbl: &str, example: &str) -> String {
    if !is_uk(loc) {
        return format!("{fmt_lbl} ({example})");
    }
    let translated = fmt_lbl
        .replace("DD", "ДД")
        .replace("MM", "ММ")
        .replace("YYYY", "РРРР");
    format!("{translated} ({example})")
}

pub fn tr_xkb_layouts_desc(loc: &str, layout: &str, variant: &str) -> String {
    let s = describe_xkb_layouts(layout, variant);
    tr_xkb_name(loc, &s)
}

pub fn tr_xkb_layout_row(pos: usize, pair: &crate::sys_backends::LayoutPair, loc: &str) -> String {
    let raw = crate::sys_backends::layout_row_label(pos, pair);
    tr_xkb_name(loc, &raw)
}

pub fn tr_xkb_layouts_preset_label(loc: &str, layouts: &str) -> String {
    let raw = crate::sys_backends::layouts_label(layouts);
    tr_xkb_name(loc, &raw)
}

fn tr_xkb_name(loc: &str, s: &str) -> String {
    if !is_uk(loc) {
        return s.to_string();
    }
    if s == "Not reported by the X server" {
        return "X-сервер не повідомив".to_string();
    }
    s.replace("Ukrainian", "Українська")
        .replace("English (US)", "Англійська (США)")
        .replace("English (UK)", "Англійська (Велика Британія)")
        .replace("German", "Німецька")
        .replace("Polish", "Польська")
        .replace("French", "Французька")
        .replace("Spanish (Latin America)", "Іспанська (Лат. Америка)")
        .replace("Spanish", "Іспанська")
        .replace("Czech", "Чеська")
        .replace("Slovak", "Словацька")
        .replace("Italian", "Італійська")
        .replace("Portuguese (Brazil)", "Португальська (Бразилія)")
        .replace("Portuguese", "Португальська")
        .replace("Dutch", "Нідерландська")
        .replace("Belgian", "Бельгійська")
        .replace("Swiss", "Швейцарська")
        .replace("Swedish", "Шведська")
        .replace("Norwegian", "Норвезька")
        .replace("Danish", "Данська")
        .replace("Finnish", "Фінська")
        .replace("Estonian", "Естонська")
        .replace("Latvian", "Латвійська")
        .replace("Lithuanian", "Литовська")
        .replace("Hungarian", "Угорська")
        .replace("Romanian", "Румунська")
        .replace("Bulgarian", "Болгарська")
        .replace("Croatian", "Хорватська")
        .replace("Slovenian", "Словенська")
        .replace("Serbian", "Сербська")
        .replace("Greek", "Грецька")
        .replace("Turkish", "Турецька")
        .replace("Georgian", "Грузинська")
        .replace("Armenian", "Вірменська")
        .replace("Hebrew", "Іврит")
        .replace("Arabic", "Арабська")
        .replace("Japanese", "Японська")
        .replace("Korean", "Корейська")
        .replace("Chinese", "Китайська")
        .replace("Thai", "Тайська")
        .replace("Vietnamese", "В'єтнамська")
        .replace("Indian", "Індійська")
        .replace("Urdu", "Урду")
        .replace("Persian", "Перська")
        .replace("Azerbaijani", "Азербайджанська")
        .replace("Kazakh", "Казахська")
        .replace("Uzbek", "Узбецька")
        .replace("Canadian", "Канадська")
        .replace("Belarusian", "Білоруська")
        .replace(" only", " (лише)")
}

pub fn tr_xkb_switch_desc(loc: &str, layout: &str, switch: &str) -> String {
    let s = describe_layout_switch(layout, switch);
    if !is_uk(loc) {
        return s;
    }
    tr_xkb_switch_label(loc, &s).into_owned()
}

pub fn tr_xkb_switch_label<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if raw == "None (taskbar only)" {
        return Cow::Borrowed("Немає (лише на панелі завдань)");
    }
    if raw == "None (one layout)" {
        return Cow::Borrowed("Немає (одна розкладка)");
    }
    if raw.starts_with("Unknown (") {
        return Cow::Owned(raw.replacen("Unknown (", "Невідомо (", 1));
    }
    let s = raw
        .replace("(on release)", "(при відпусканні)")
        .replace("(taskbar only)", "(лише панель завдань)")
        .replace("Left Alt + Left Shift", "Лівий Alt + Лівий Shift")
        .replace("Left Ctrl + Left Shift", "Лівий Ctrl + Лівий Shift")
        .replace("Right Win", "Правий Win")
        .replace("Right Alt", "Правий Alt");
    Cow::Owned(s)
}

pub fn tr_xkb_caps_desc(loc: &str, options: &str) -> String {
    let s = describe_caps_lock(options);
    if !is_uk(loc) {
        return s;
    }
    match s.as_str() {
        "Menu" => "Меню (Menu)".into(),
        "Standard (Caps Lock)" => "Стандартна (Caps Lock)".into(),
        "Disabled" => "Вимкнено".into(),
        "Escape" => "Escape".into(),
        "Escape (swapped with Esc)" => "Escape (поміняна місцями з Esc)".into(),
        "Ctrl" => "Ctrl".into(),
        "Ctrl (swapped with Left Ctrl)" => "Ctrl (поміняна місцями з лівим Ctrl)".into(),
        "Hyper" => "Hyper".into(),
        _ => s,
    }
}

pub fn tr_numlock_source(loc: &str, src: NumlockSource) -> String {
    let s = src.label();
    if !is_uk(loc) {
        return format!("Read from: {s}");
    }
    let src_uk = match src {
        NumlockSource::Session => "параметрів сеансу (~/.config/nfua/session/config.json → numlock)",
        NumlockSource::Xfconf => "xfconf keyboards /Default/Numlock",
        NumlockSource::LoginScreen => "параметрів екрана входу (nfua-greeter.conf → numlock)",
        NumlockSource::Default => "типового значення (увімк.)",
    };
    format!("Зчитано з: {src_uk}")
}

pub fn format_default_app_mimes(loc: &str, mimes: &[&str]) -> String {
    let list = mimes.join(", ");
    if is_uk(loc) {
        format!("Типи: {list}")
    } else {
        format!("Types: {list}")
    }
}

pub fn tr_default_app_label<'a>(loc: &str, en_lbl: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return tr_dyn_for(loc, en_lbl);
    }
    match en_lbl {
        "Default application" => Cow::Borrowed("Типова програма"),
        _ => tr_dyn_for(loc, en_lbl),
    }
}

pub fn tr_net_summary<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return tr_dyn_for(loc, raw);
    }
    match raw {
        "You're connected to the Internet" => Cow::Borrowed("Підключено до Інтернету"),
        "Connected to local network (no Internet)" => {
            Cow::Borrowed("Підключено до локальної мережі (без доступу до Інтернету)")
        }
        "Sign-in required (captive portal)" => {
            Cow::Borrowed("Потрібна авторизація в мережі (captive portal)")
        }
        "Not connected" => Cow::Borrowed("Немає підключення"),
        _ => tr_dyn_for(loc, raw),
    }
}

pub fn tr_net_adapter_state<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    match raw {
        "Connected" => Cow::Borrowed("Підключено"),
        "Disconnected" => Cow::Borrowed("Відключено"),
        "Cable unplugged" => Cow::Borrowed("Кабель від'єднано"),
        _ => Cow::Borrowed(raw),
    }
}

pub fn tr_net_speed(loc: &str, speed: &str) -> String {
    if is_uk(loc) {
        speed.replace("Gbps", "Гбіт/с").replace("Mbps", "Мбіт/с")
    } else {
        speed.to_string()
    }
}

pub fn tr_gamemode_summary(loc: &str, raw: &str) -> String {
    if !is_uk(loc) {
        return raw.to_string();
    }
    if raw == "nfua-gamemode status unavailable" {
        return "Стан nfua-gamemode недоступний".into();
    }
    raw.replace("State: ", "Стан: ")
        .replace(" · Game detected: ", " · Гру виявлено: ")
        .replace(" · Frozen apps: ", " · Заморожено програм: ")
        .replace(" · CPU split: ", " · Розподіл CPU: ")
        .replace(": On ", ": Увімк. ")
        .replace(": Off ", ": Вимк. ")
        .replace(": Yes ", ": Так ")
        .replace(": No ", ": Ні ")
        .replace("Active", "Активно")
        .replace("Idle", "Очікування")
}

pub fn tr_presets_summary(loc: &str, raw: &str) -> String {
    if !is_uk(loc) {
        return raw.to_string();
    }
    if raw == "nfua-presets status unavailable" {
        return "Стан nfua-presets недоступний".into();
    }
    raw.replace("Active preset: ", "Активний пресет: ")
        .replace(" · Service: Running", " · Служба: Працює")
        .replace(" · Service: Not running", " · Служба: Не запущена")
}

pub fn tr_framepace_status(loc: &str, fp: &crate::framepace::State) -> String {
    if !is_uk(loc) {
        return fp.status_line();
    }
    let limit = fp.config.fps_limit;
    match (fp.hz, fp.cap()) {
        (Some(hz), Some(cap)) if fp.on() => {
            format!("Активно: дисплей {hz} Гц → ліміт {cap} FPS + Плавний VSync (гаряче перезавантаження)")
        }
        _ if limit <= 0.0 => "Вимк. — без ліміту FPS (fps_limit=0)".to_string(),
        (_, Some(cap)) => {
            format!("Вимк. — встановлено власний ліміт {limit} FPS; увімкніть для {cap} FPS")
        }
        _ => format!("Вимк. — встановлено власний ліміт {limit} FPS"),
    }
}

pub fn tr_mixed_hz_badge(loc: &str, rates_summary: &str, fast_name: &str, fast_hz: &str) -> String {
    if is_uk(loc) {
        format!(
            "Виявлено різні частоти оновлення: {rates_summary} — синхронізацію зафіксовано на {fast_name} ({fast_hz})"
        )
    } else {
        format!(
            "Mixed refresh rates detected: {rates_summary} — Sync pinned to {fast_name} ({fast_hz})"
        )
    }
}

pub fn tr_mixed_hz_disabled_badge(loc: &str, rates_summary: &str, fast_desc: &str) -> String {
    if is_uk(loc) {
        format!(
            "Виявлено різні частоти оновлення: {rates_summary} — фіксацію синхронізації вимкнено (найшвидший: {fast_desc})"
        )
    } else {
        format!(
            "Mixed refresh rates detected: {rates_summary} — Sync pinning disabled (fastest: {fast_desc})"
        )
    }
}

pub fn tr_mixed_hz_synced_badge(loc: &str, rates_summary: &str) -> String {
    if is_uk(loc) {
        format!("Частоти оновлення синхронізовані ({rates_summary}) — обмеження різних Гц немає.")
    } else {
        format!("Synchronized refresh rates ({rates_summary}) — no mixed-Hz lock.")
    }
}

pub fn tr_mixed_hz_single_summary<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    Cow::Owned(
        raw.replace("Single active display (", "Один активний дисплей (")
            .replace(") — no mixed-Hz lock.", ") — без обмеження різних Гц."),
    )
}

pub fn tr_mixed_hz_sync_target<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if raw.contains("via active __GL_SYNC_DISPLAY_DEVICE") {
        return Cow::Owned(raw.replace(
            " via active __GL_SYNC_DISPLAY_DEVICE",
            " через активну змінну __GL_SYNC_DISPLAY_DEVICE",
        ));
    }
    if raw.contains("applies on launch / next login") {
        return Cow::Owned(
            raw.replace(" via ", " через ")
                .replace("(applies on launch / next login)", "(діє з запуску / наступного входу)"),
        );
    }
    if let Some(rest) = raw.strip_prefix("Unpinned (driver default; recommend ") {
        let rec = rest.strip_suffix(')').unwrap_or(rest);
        return Cow::Owned(format!(
            "Не прив'язано (типово драйвер; рекомендовано {rec})"
        ));
    }
    if raw.ends_with(", driver default)") {
        return Cow::Owned(raw.replace(", driver default)", ", типово драйвер)"));
    }
    Cow::Borrowed(raw)
}

pub fn tr_mixed_dpi_summary<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if let Some(rest) = raw.strip_prefix("Displays match cleanly (scale ") {
        return Cow::Owned(format!("Дисплеї узгоджені без спотворень (масштаб {rest}"));
    }
    let s = raw
        .replace("Mixed resolutions (", "Різні роздільні здатності (")
        .replace(" on primary vs ", " на основному та ")
        .replace("Secondary ", "Додатковий ")
        .replace(" sits at ", " зараз у ")
        .replace(" with native 1×1 scale.", " із нативним масштабом 1×1.")
        .replace(" can be scaled ", " можна масштабувати ")
        .replace(
            " so windows keep uniform size across monitors.",
            ", щоб вікна мали однаковий розмір на всіх моніторах.",
        );
    Cow::Owned(s)
}

// ---------------------------------------------------------------------------
// a11y_page Helpers
// ---------------------------------------------------------------------------

pub fn tr_a11y_mode_pill(loc: &str, mode: nfua_common_rs::a11y::ColorVisionMode) -> &'static str {
    use nfua_common_rs::a11y::ColorVisionMode;
    if !is_uk(loc) {
        return a11y_page::mode_pill_label(mode);
    }
    match mode {
        ColorVisionMode::Off => "Вимк.",
        ColorVisionMode::Protanopia => "Протанопія (слабкість червоного)",
        ColorVisionMode::Deuteranopia => "Дейтеранопія (слабкість зеленого)",
        ColorVisionMode::Tritanopia => "Тританопія (синьо-жовтий)",
        ColorVisionMode::Grayscale => "Відтінки сірого",
    }
}

pub fn tr_a11y_mode_short(loc: &str, mode: nfua_common_rs::a11y::ColorVisionMode) -> &'static str {
    use nfua_common_rs::a11y::ColorVisionMode;
    if !is_uk(loc) {
        return a11y_page::mode_short_label(mode);
    }
    match mode {
        ColorVisionMode::Off => "Вимк.",
        ColorVisionMode::Protanopia => "Протанопія",
        ColorVisionMode::Deuteranopia => "Дейтеранопія",
        ColorVisionMode::Tritanopia => "Тританопія",
        ColorVisionMode::Grayscale => "Відтінки сірого",
    }
}

pub fn tr_a11y_strength_preset(
    loc: &str,
    preset: nfua_common_rs::a11y::ColorVisionStrengthPreset,
    en_lbl: &'static str,
) -> &'static str {
    use nfua_common_rs::a11y::ColorVisionStrengthPreset;
    if !is_uk(loc) {
        return en_lbl;
    }
    match preset {
        ColorVisionStrengthPreset::Mild => "Слабкий 35%",
        ColorVisionStrengthPreset::Moderate => "Помірний 65%",
        ColorVisionStrengthPreset::Strong => "Сильний 100%",
    }
}

pub fn tr_a11y_swatch<'a>(loc: &str, name: &'a str) -> &'a str {
    if !is_uk(loc) {
        return name;
    }
    match name {
        "Red" => "Червоний",
        "Orange" => "Помаранч.",
        "Yellow" => "Жовтий",
        "Green" => "Зелений",
        "Cyan" => "Бірюзовий",
        "Blue" => "Синій",
        other => other,
    }
}

pub fn tr_a11y_speech_rate(loc: &str, rate: i32) -> String {
    let clamped = rate.clamp(-100, 100);
    if clamped == 0 {
        if is_uk(loc) {
            "0 (Звичайна)".to_string()
        } else {
            "0 (Normal)".to_string()
        }
    } else if clamped > 0 {
        format!("+{clamped}")
    } else {
        format!("{clamped}")
    }
}

pub fn format_a11y_active_aids(loc: &str, active: usize) -> String {
    if is_uk(loc) {
        format!("Активних: {active}")
    } else {
        format!("{active} active")
    }
}

// ---------------------------------------------------------------------------
// USB Topology Helpers
// ---------------------------------------------------------------------------

pub fn tr_usb_verdict(loc: &str, v: Verdict) -> &'static str {
    if !is_uk(loc) {
        return v.label();
    }
    match v {
        Verdict::CleanDirect => "ЧИСТИЙ ПРЯМИЙ",
        Verdict::SharedBus => "СПІЛЬНА ШИНА",
        Verdict::Bottleneck => "ВУЗЬКЕ МІСЦЕ",
        Verdict::Empty => "ПОРОЖНІЙ",
    }
}

pub fn tr_usb_score(loc: &str, score: u32) -> String {
    if is_uk(loc) {
        format!("Оцінка {score}")
    } else {
        format!("Score {score}")
    }
}

pub fn tr_usb_controller(loc: &str, c: ControllerClass) -> &'static str {
    if !is_uk(loc) {
        return c.label();
    }
    match c {
        ControllerClass::CpuDirect => "Прямий до CPU",
        ControllerClass::Chipset => "Чипсет",
        ControllerClass::PcieXhci => "PCIe xHCI",
        ControllerClass::Integrated => "Інтегрований",
    }
}

pub fn tr_usb_bus_header(loc: &str, bus: &UsbBus) -> String {
    if !is_uk(loc) {
        return bus.header();
    }
    let place = match bus.class {
        ControllerClass::PcieXhci => "PCIe",
        c => tr_usb_controller(loc, c),
    };
    let spd = tr_usb_speed_label(loc, bus.speed_mbps);
    format!("Шина {:03} · {place} {} · {spd}", bus.bus, bus.kind())
}

pub fn tr_usb_speed_label(loc: &str, mbps: f64) -> String {
    let raw = usb_topology::speed_label(mbps);
    if !is_uk(loc) {
        return raw;
    }
    if raw == "Unknown speed" {
        return "Невідома швидкість".into();
    }
    raw.replace("Gbps", "Гбіт/с").replace("Mbps", "Мбіт/с")
}

pub fn tr_usb_irq_label(loc: &str, bus: &UsbBus) -> String {
    if !is_uk(loc) {
        return bus.irq_label();
    }
    match &bus.irq {
        Some(i) => {
            let cpu_s = usb_topology::cpu_label(&i.cpus);
            format!("IRQ {} ({cpu_s})", i.irq)
        }
        None => "IRQ —".into(),
    }
}

pub fn tr_usb_sibling_bus(loc: &str, buses: &[u32]) -> String {
    let list: Vec<String> = buses.iter().map(|b| format!("{b:03}")).collect();
    let joined = list.join(", ");
    if is_uk(loc) {
        format!("той самий контролер, що й Шина {joined}")
    } else {
        format!("same controller as Bus {joined}")
    }
}

pub fn tr_usb_dev_class(loc: &str, cls: DevClass) -> &'static str {
    if !is_uk(loc) {
        return cls.label();
    }
    match cls {
        DevClass::HidMouse => "HID Миша/приймач",
        DevClass::HidKeyboard => "HID Клавіатура",
        DevClass::Hid => "HID",
        DevClass::Audio => "USB Аудіо",
        DevClass::Video => "Веб-камера/відео",
        DevClass::Storage => "Накопичувач",
        DevClass::Hub => "Концентратор",
        DevClass::Bluetooth => "Bluetooth",
        DevClass::Network => "Мережа/порт",
        DevClass::Printer => "Принтер",
        DevClass::Billboard => "Billboard",
        DevClass::Vendor => "Пристрій виробника",
        DevClass::Other => "Інше",
    }
}

pub fn tr_usb_port_place(loc: &str, d: &UsbDevice) -> String {
    if !is_uk(loc) {
        return format!("Port {} · {}", d.sysname, d.port_label());
    }
    let place = match d.depth {
        0 => "Прямий".to_string(),
        1 => "Через хаб".to_string(),
        n => format!("Через хаб ×{n}"),
    };
    format!("Порт {} · {place}", d.sysname)
}

pub fn tr_usb_poll_cap(loc: &str, hz: u32) -> String {
    if is_uk(loc) {
        if hz >= 8000 {
            format!("Підтримує {hz} Гц")
        } else {
            format!("{hz} Гц")
        }
    } else if hz >= 8000 {
        format!("{hz} Hz capable")
    } else {
        format!("{hz} Hz")
    }
}

pub fn tr_usb_no_devices(loc: &str, advice: &str) -> String {
    let adv = tr_usb_bus_advice(loc, advice);
    if is_uk(loc) {
        format!("Немає пристроїв. {adv}")
    } else {
        format!("No devices. {adv}")
    }
}

pub fn tr_usb_bus_advice<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    match raw {
        "Free ports, but this controller already serves busy devices on its other bus." => {
            Cow::Borrowed("Є вільні порти, але цей контролер уже обслуговує навантажені пристрої на іншій шині.")
        }
        "Free root ports: a good home for a high-rate mouse receiver." => {
            Cow::Borrowed("Вільні кореневі порти: чудове місце для високочастотного приймача миші.")
        }
        "Free legacy root ports (slow bus)." => {
            Cow::Borrowed("Вільні застарілі кореневі порти (повільна шина).")
        }
        "Plug the mouse / receiver straight into a High-Speed root port and keep it Always Awake." => {
            Cow::Borrowed("Підключіть мишу / приймач напряму до кореневого порту High-Speed і встановіть режим «Завжди активний».")
        }
        "Shares controller with audio/hub/storage — move 4K/8K dongle to a clean controller for lowest jitter" => {
            Cow::Borrowed("Ділить контролер з аудіо/хабом/накопичувачем — перенесіть 4K/8K-приймач на чистий контролер для найнижчого джитера.")
        }
        "Nothing else competes for this controller." => {
            Cow::Borrowed("Жоден інший пристрій не конкурує за цей контролер.")
        }
        other => Cow::Borrowed(other),
    }
}

pub fn tr_usb_bus_reason<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if let Some(rest) = raw.strip_prefix("Root bus is only ") {
        let spd = rest
            .trim_end_matches(" (no High-Speed)")
            .replace("Gbps", "Гбіт/с")
            .replace("Mbps", "Мбіт/с");
        return Cow::Owned(format!("Коренева шина лише {spd} (без High-Speed)"));
    }
    if let Some(name) = raw.strip_suffix(" is behind an external hub") {
        return Cow::Owned(format!("{name} підключено через зовнішній концентратор"));
    }
    if raw.contains(" runs at ") && raw.contains(" (caps polling at 1000 Hz)") {
        let s = raw
            .replace(" runs at ", " працює на ")
            .replace(" (caps polling at 1000 Hz)", " (обмежує опитування до 1000 Гц)")
            .replace("Mbps", "Мбіт/с");
        return Cow::Owned(s);
    }
    if let Some(name) = raw.strip_suffix(" has USB autosuspend on (power/control = auto)") {
        return Cow::Owned(format!(
            "Для {name} увімкнено автопризупинення USB (power/control = auto)"
        ));
    }
    if let Some(rest) = raw.strip_prefix("Shares the controller with ") {
        let tr = rest
            .replace("(USB Audio)", "(USB Аудіо)")
            .replace("(Webcam/Video)", "(Веб-камера/відео)")
            .replace("(Storage)", "(Накопичувач)")
            .replace("(Hub)", "(Концентратор)");
        return Cow::Owned(format!("Ділить контролер із {tr}"));
    }
    Cow::Borrowed(raw)
}

pub fn tr_usb_tip(loc: &str, topo: &UsbTopology) -> Option<String> {
    let raw = topo.tip.as_deref()?;
    if !is_uk(loc) {
        return Some(raw.to_string());
    }
    // Format from usb_topology.rs:
    // "Esport tip: {name}{rate} sits on Bus {bus} ({spd}). Move it to a port on Bus {to_bus} ({ctrl} {gen}, {to_spd}) for the lowest jitter."
    if let Some(rest) = raw.strip_prefix("Esport tip: ") {
        let translated = rest
            .replace(" sits on Bus ", " знаходиться на Шині ")
            .replace("Move it to a port on Bus ", "Перепідключіть у порт на Шині ")
            .replace(" for the lowest jitter.", " для мінімального джитера.")
            .replace("CPU-Direct", "Прямий до CPU")
            .replace("Chipset", "Чипсет")
            .replace("Integrated", "Інтегрований")
            .replace(", empty)", ", порожня)")
            .replace(", clean)", ", чиста)")
            .replace("SHARED BUS", "СПІЛЬНА ШИНА")
            .replace("BOTTLENECK", "ВУЗЬКЕ МІСЦЕ")
            .replace("CLEAN DIRECT", "ЧИСТИЙ ПРЯМИЙ")
            .replace("Gbps", "Гбіт/с")
            .replace("Mbps", "Мбіт/с")
            .replace(" Hz", " Гц");
        return Some(format!("Кіберспортивна порада: {translated}"));
    }
    Some(raw.to_string())
}

// ---------------------------------------------------------------------------
// Mouse Properties & Esports Pro Helpers
// ---------------------------------------------------------------------------

pub fn format_dclick_status(loc: &str, ms: i64, open: bool) -> String {
    if is_uk(loc) {
        let state = if open { "відкрита" } else { "закрита" };
        format!("{ms} мс  (тека: {state})")
    } else {
        let state = if open { "open" } else { "closed" };
        format!("{ms} ms  (folder: {state})")
    }
}

pub fn tr_cursor_size_label(loc: &str, size: u32) -> String {
    if !is_uk(loc) {
        return crate::mouseprops::cursor_size_label(size);
    }
    match size {
        24 => "24 пкс (малий)".into(),
        32 => "32 пкс (стандартний)".into(),
        48 => "48 пкс (великий)".into(),
        64 => "64 пкс (дуже великий)".into(),
        96 => "96 пкс (величезний)".into(),
        n => format!("{n} пкс"),
    }
}

pub fn tr_px(loc: &str, px: u32) -> String {
    if is_uk(loc) {
        format!("{px} пкс")
    } else {
        format!("{px} px")
    }
}

pub fn tr_mp_theme_not_installed(loc: &str, theme: &str) -> String {
    if is_uk(loc) {
        format!("{theme} (не встановлено)")
    } else {
        format!("{theme} (not installed)")
    }
}

pub fn tr_mp_role_label(loc: &str, role: &'static str, has_img: bool) -> String {
    let r = tr_for(loc, role);
    if has_img {
        r.to_string()
    } else if is_uk(loc) {
        format!("{r}  (немає у схемі)")
    } else {
        format!("{r}  (not in scheme)")
    }
}

pub fn format_mp_speed_desc(loc: &str, spd: f64, notch: i64, adaptive: bool) -> String {
    if is_uk(loc) {
        let desc = if adaptive {
            "Адаптивне прискорення (libinput)"
        } else {
            "Плаский профіль (без прискорення вказівника)"
        };
        format!("Швидкість {spd:+.1} ({notch}/11), {desc}")
    } else {
        let desc = if adaptive {
            "Adaptive acceleration (libinput)"
        } else {
            "Flat profile (no pointer acceleration)"
        };
        format!("Speed {spd:+.1} ({notch}/11), {desc}")
    }
}

pub fn tr_accel_profile_label(loc: &str, adaptive: bool) -> &'static str {
    if !is_uk(loc) {
        return accel_profile_label(adaptive);
    }
    if adaptive {
        "Адаптивний (прискорення libinput)"
    } else {
        "Плаский 1:1 (нульове прискорення)"
    }
}

pub fn tr_esports_profile_rows(
    loc: &str,
    v: &MousePropsValues,
    caps: &MousePropsCapabilities,
) -> [(&'static str, String); 3] {
    if !is_uk(loc) {
        return crate::mouseprops::esports_profile_rows(v, caps);
    }
    let notch = v.speed_notch.clamp(1, crate::sys_backends::MOUSE_NOTCHES);
    let speed = crate::sys_backends::notch_to_speed(notch);
    let wheel_lbl = if caps.scroll_ok && v.scroll_enabled {
        let n = v.scroll_lines.clamp(WHEEL_MIN, WHEEL_MAX);
        format!("{n} ряд. / клац")
    } else {
        "Типово для програм (масштабування вимк.)".into()
    };
    [
        ("Профіль прискорення:", tr_accel_profile_label(loc, v.adaptive_profile).to_string()),
        (
            "Сира швидкість libinput:",
            format!("{speed:+.2} (поділка {notch}/{})", crate::sys_backends::MOUSE_NOTCHES),
        ),
        ("Швидкість коліщатка:", wheel_lbl),
    ]
}

pub fn tr_mp_wheel_summary(
    loc: &str,
    v: &MousePropsValues,
    caps: &MousePropsCapabilities,
) -> String {
    if is_uk(loc) {
        let rate = if caps.scroll_ok && v.scroll_enabled {
            let n = v.scroll_lines.clamp(WHEEL_MIN, WHEEL_MAX);
            format!("{n} ряд. / клац")
        } else {
            "Типово для програм (вимк.)".into()
        };
        format!("Прокрутка: {rate}")
    } else {
        let rate = if caps.scroll_ok && v.scroll_enabled {
            let n = v.scroll_lines.clamp(WHEEL_MIN, WHEEL_MAX);
            format!("{n} {} / notch", if n == 1 { "line" } else { "lines" })
        } else {
            "Application default (wheel scaling off)".into()
        };
        format!("Scrolling: {rate}")
    }
}

pub fn tr_mp_pointer_scheme_summary(loc: &str, v: &MousePropsValues) -> String {
    let theme = if v.cursor_theme.is_empty() {
        tr_for(loc, "Default")
    } else {
        v.cursor_theme.as_str()
    };
    if is_uk(loc) {
        format!("Схема вказівників: {theme} · {} пкс", v.cursor_size)
    } else {
        format!("Pointer scheme: {theme} · {} px", v.cursor_size)
    }
}

pub fn tr_mp_latency_note(loc: &str) -> &'static str {
    if is_uk(loc) {
        "nfua-wm тримає апаратну затримку курсора на рівні 0 кадрів: сервер дисплея малює вказівник як апаратний спрайт, незалежно від композитингу вікон."
    } else {
        CURSOR_LATENCY_NOTE
    }
}

pub fn format_mp_wheel_range(loc: &str) -> String {
    if is_uk(loc) {
        format!("({WHEEL_MIN}..{WHEEL_MAX} рядків за клац)")
    } else {
        format!("({WHEEL_MIN}..{WHEEL_MAX} lines per notch)")
    }
}

pub fn format_mp_wheel_helper_note(loc: &str, scroll_status: &str) -> String {
    if scroll_status.is_empty() {
        if is_uk(loc) {
            "Налаштовується через nfua-scroll (правила окремих програм не змінюються).".into()
        } else {
            "Configured via nfua-scroll (per-application rules remain unchanged).".into()
        }
    } else {
        let st = tr_scroll_status(loc, scroll_status);
        if is_uk(loc) {
            format!("Помічник коліщатка: {st}.")
        } else {
            format!("Wheel helper: {st}.")
        }
    }
}

pub fn tr_mp_dev_location(loc: &str, node: &str, id: &str) -> String {
    let n = if node == "unknown" && is_uk(loc) { "невідомо" } else { node };
    format!("{n} (ID {id})")
}

pub fn tr_mp_dev_props<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if raw == "Kernel input device (/sys/class/input)" {
        return Cow::Borrowed("Пристрій введення ядра (/sys/class/input)");
    }
    let s = raw
        .replace("Speed: ", "Швидкість: ")
        .replace("Profile: Adaptive", "Профіль: Адаптивний")
        .replace("Profile: Flat", "Профіль: Плаский")
        .replace("Left-handed: Yes", "Для лівші: Так")
        .replace("Left-handed: No", "Для лівші: Ні")
        .replace("Standard pointer", "Стандартний вказівник");
    Cow::Owned(s)
}

pub fn tr_esports_hz(loc: &str, hz: f64) -> String {
    let raw = if hz <= 0.0 {
        "0 Hz".to_string()
    } else if hz >= 995.0 {
        format!("{} Hz", hz.round() as i64)
    } else {
        format!("{hz:.0} Hz")
    };
    if is_uk(loc) {
        raw.replace("Hz", "Гц")
    } else {
        raw
    }
}

pub fn tr_esports_hz_u32(loc: &str, hz: u32) -> String {
    if is_uk(loc) {
        format!("{hz} Гц")
    } else {
        format!("{hz} Hz")
    }
}

pub fn tr_esports_ms(loc: &str, ms: f64) -> String {
    if is_uk(loc) {
        format!("{ms:.2} мс")
    } else {
        format!("{ms:.2} ms")
    }
}

pub fn tr_esports_target_ms(loc: &str, tier_hz: u32) -> String {
    let ms = 1000.0 / f64::from(tier_hz);
    if is_uk(loc) {
        format!("ціль {ms:.2} мс ({tier_hz} Гц)")
    } else {
        format!("target {ms:.2} ms ({tier_hz} Hz)")
    }
}

pub fn tr_esports_verdict(loc: &str, v: &FlatVerdict) -> String {
    if !is_uk(loc) {
        return v.label();
    }
    match *v {
        FlatVerdict::Collecting { slow, fast } => {
            let need = crate::mouseprops::mouse_esports::FLAT_MIN_SAMPLES;
            format!(
                "ЗБІР ДАНИХ: повільно {slow}/{need} · швидко {fast}/{need} (плавні й різкі рухи)"
            )
        }
        FlatVerdict::Verified { .. } => "ПІДТВЕРДЖЕНО 1:1 ПЛАСКИЙ — НУЛЬОВА АКСЕЛЕРАЦІЯ".into(),
        FlatVerdict::Accel { ratio } => {
            format!("ВИЯВЛЕНО АКСЕЛЕРАЦІЮ (Швидко/Повільно = {ratio:.2}x)")
        }
        FlatVerdict::Scaled { gain } => format!("МАСШТАБОВАНА ШВИДКІСТЬ (Коеф. = {gain:.2}x)"),
    }
}

pub fn format_esports_probe_error(loc: &str, err: &str) -> String {
    if is_uk(loc) {
        format!("Тест наживо недоступний: {err}")
    } else {
        format!("Live test unavailable: {err}")
    }
}

pub fn tr_esports_bus_label(loc: &str, raw: &str) -> String {
    if !is_uk(loc) {
        return raw.to_string();
    }
    raw.replace("Unknown bus speed", "Невідома швидкість шини")
        .replace("Mbps", "Мбіт/с")
        .replace("capped at 1000 Hz", "обмежено на 1000 Гц")
        .replace("capped at 125 Hz", "обмежено на 125 Гц")
        .replace("Unknown speed", "Невідома швидкість")
}

pub fn format_esports_device(loc: &str, name: &str, vid_pid: &str, extra: usize) -> String {
    let more = if extra > 0 {
        if is_uk(loc) {
            format!("  (+ще {extra})")
        } else {
            format!("  (+{extra} more)")
        }
    } else {
        String::new()
    };
    format!("{name} · {vid_pid}{more}")
}

pub fn format_esports_accel_scaled(loc: &str, flat: usize, devs: usize, speed: f64) -> String {
    if is_uk(loc) {
        format!("Адаптивно / Масштабовано ({flat}/{devs} пласких, швидк. {speed:.2})")
    } else {
        format!("Adaptive / Scaled ({flat}/{devs} flat, speed {speed:.2})")
    }
}

pub fn format_esports_autosuspend(loc: &str, other: &str) -> String {
    if is_uk(loc) {
        format!("Автопризупинення ({other} — може викликати мікростатери бездротових приймачів)")
    } else {
        format!("Autosuspend ({other} — may micro-stutter wireless receivers)")
    }
}

pub fn format_esports_hidraw(loc: &str, h: HidrawAccess) -> &'static str {
    match h {
        HidrawAccess::Ready => tr_for(loc, "WebHID / Wine Ready (hidraw read/write)"),
        HidrawAccess::Partial { .. } => "Partial hidraw",
        HidrawAccess::Denied => tr_for(loc, "No hidraw uaccess (configurators cannot connect)"),
        HidrawAccess::NoNodes => tr_for(loc, "No hidraw node for this device"),
    }
}

pub fn format_esports_hidraw_string(loc: &str, h: HidrawAccess) -> String {
    match h {
        HidrawAccess::Partial { ok, total } => {
            if is_uk(loc) {
                format!("Частковий доступ hidraw ({ok}/{total})")
            } else {
                format!("Partial hidraw access ({ok}/{total})")
            }
        }
        other => format_esports_hidraw(loc, other).to_string(),
    }
}

pub fn tr_pointer_note<'a>(loc: &str, raw: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) {
        return Cow::Borrowed(raw);
    }
    if raw == "xinput is not installed" {
        return Cow::Borrowed("xinput не встановлено");
    }
    if raw == "No libinput mouse detected; settings will be saved for the next connected mouse." {
        return Cow::Borrowed(
            "Миші libinput не виявлено; параметри буде збережено для наступної підключеної миші.",
        );
    }
    Cow::Borrowed(raw)
}

// ---------------------------------------------------------------------------
// Backend Status / Result Message Translation (preserves backend tests!)
// ---------------------------------------------------------------------------

/// Return `true` if a status banner/message represents an error or failure in any supported locale.
pub fn status_is_error(msg: &str) -> bool {
    let m = msg.to_lowercase();
    m.starts_with("failed")
        || m.starts_with("could not")
        || m.starts_with("cannot")
        || m.starts_with("unknown")
        || m.starts_with("не вдалося")
        || m.starts_with("невідом")
        || m.starts_with("помилка")
        || m.contains("error")
        || m.contains("refused")
        || m.contains("failed")
        || m.contains("could not")
        || m.contains("couldn't")
        || m.contains("not saved")
        || m.contains("не збережено")
        || m.contains("не знайдено")
        || m.contains("не є ")
        || m.contains("недійс")
        || m.contains("заборонено")
        || m.contains("відхил")
        || m.contains("unavailable")
        || m.contains("not a valid")
        || m.contains("invalid")
        || m.contains("not installed")
        || m.contains("не встановлен")
        || m.contains("denied")
        || m.contains("not permitted")
        || m.contains("unsupported")
        || m.contains("не підтримує")
        || m.contains("не застосов")
}

/// Translate runtime status/toast/error messages returned by backend helpers into `loc`.
pub fn translate_backend_message<'a>(loc: &str, msg: &'a str) -> Cow<'a, str> {
    if !is_uk(loc) || msg.is_empty() {
        return Cow::Borrowed(msg);
    }
    let exact = tr_dyn_for(loc, msg);
    if matches!(exact, Cow::Owned(_)) || !std::ptr::eq(exact.as_ref().as_ptr(), msg.as_ptr()) {
        return exact;
    }

    // Exact static messages from backends
    if let Some(uk) = match msg {
        "Opened." => Some("Відкрито."),
        "Display output disconnected." => Some("Відеовихід відключено."),
        "The previous display settings are back." => {
            Some("Попередні параметри дисплея відновлено.")
        }
        "The most-used list shows every program again." => {
            Some("У списку найчастіше використовуваних знову показуються всі програми.")
        }
        "System UI font and monospace font reset to Automatic (default)." => {
            Some("Системний шрифт інтерфейсу та моноширинний шрифт скинуто на «Автоматично (типово)».")
        }
        "AutoPlay set to Ask every time." => Some("Для Автовідтворення встановлено «Запитувати щоразу»."),
        "AutoPlay set to Take no action." => Some("Для Автовідтворення встановлено «Не виконувати дій»."),
        "Refresh rate / mode unchanged." => Some("Частота оновлення / режим не змінилися."),
        "Refreshing display telemetry..." => Some("Оновлення телеметрії дисплея..."),
        "Display outputs are still loading…" => Some("Відеовиходи ще завантажуються…"),
        "Connect at least two active monitors to match secondary scale." => {
            Some("Підключіть принаймні два активні монітори, щоб узгодити масштаб додаткового.")
        }
        "Secondary monitor scale already matches visual DPI." => {
            Some("Масштаб додаткового монітора вже відповідає візуальному DPI.")
        }
        "Checking for updates (nfua-install --updates check)…" => {
            Some("Перевірка оновлень (nfua-install --updates check)…")
        }
        "Update check complete." => Some("Перевірку оновлень завершено."),
        "Smooth gaming turned off." => Some("Плавну гру вимкнено."),
        "The monitor's refresh rate could not be read." => {
            Some("Не вдалося зчитати частоту оновлення монітора.")
        }
        "Variable refresh backend unavailable." => {
            Some("Серверна частина змінної частоти (VRR) недоступна.")
        }
        "Graphics driver refused variable refresh change." => {
            Some("Графічний драйвер відхилив зміну змінної частоти (VRR).")
        }
        "PowerMizer follows the power plan." => {
            Some("PowerMizer дотримується поточної схеми живлення.")
        }
        "PowerMizer stays on the chosen mode." => {
            Some("PowerMizer залишається в обраному режимі.")
        }
        "PowerMizer: nvidia-settings is not installed (the choice is saved)." => {
            Some("PowerMizer: nvidia-settings не встановлений (вибір збережено).")
        }
        "Polling and flatness tests reset." => Some("Тести частоти опитування та лінійності скинуто."),
        "Reset pointer scheme to default (click Apply or OK to save)." => {
            Some("Схему вказівників скинуто на типову (натисніть «Застосувати» або «Гаразд» для збереження).")
        }
        "Default apps unlocked." => Some("Типові програми розблоковано."),
        "Paint is never a default app (Open with only)" => {
            Some("Paint ніколи не є типовою програмою (лише «Відкрити за допомогою»)")
        }
        "Not a pointer theme name." => Some("Некоректна назва теми вказівників."),
        "No touchpad is connected" => Some("Сенсорну панель не підключено."),
        "No connected display output found." => Some("Не знайдено підключеного відеовиходу."),
        "Shell & menu style set to Classic." => Some("Стиль оболонки та меню встановлено: Класичний."),
        "Shell & menu style set to Modern (Soft Fluent)." => Some("Стиль оболонки та меню встановлено: Сучасний (Soft Fluent)."),
        "Settings applied." => Some("Параметри застосовано."),
        "Updated pointer location highlight." => Some("Підсвічування розташування вказівника оновлено."),
        "Applied." => Some("Застосовано."),
        _ => None,
    } {
        return Cow::Borrowed(uk);
    }

    // Dynamic message templates
    if msg.starts_with("Dry-run:") || msg.starts_with("Dry run:") {
        let translated = msg
            .replace("Dry-run:", "Пробний запуск:")
            .replace("Dry run:", "Пробний запуск:")
            .replace("would save active language ", "зберіг би активну мову ")
            .replace("would run `pkexec apt-get install -y ", "запустив би `pkexec apt-get install -y ")
            .replace("would write ", "записав би ")
            .replace("would open ", "відкрив би ")
            .replace("would run ", "виконав би ")
            .replace("would call ", "викликав би ")
            .replace("would set ", "встановив би ")
            .replace("would save ", "зберіг би ")
            .replace("blocked writing Proton frame cap outside test sandbox.", "заблоковано запис обмеження кадрів Proton поза пісочницею тестів.")
            .replace("blocked ", "заблоковано ")
            .replace("in automation/sandbox session.", "у сеансі автоматизації/пісочниці.");
        return Cow::Owned(translated);
    }

    let s = msg
        .replace("Display language applied: ", "Мову інтерфейсу застосовано: ")
        .replace(". Restart shell apps for full effect.", ". Перезапустіть програми оболонки для повного ефекту.")
        .replace("Settings will flip live; restart other shell apps for full effect.", "Параметри перемкнулися наживо; перезапустіть інші програми оболонки для повного ефекту.")
        .replace("Window frames colour set to ", "Колір рамок вікон встановлено на ")
        .replace("Taskbar tint set to ", "Відтінок панелі завдань встановлено на ")
        .replace("Live Wallpaper set to ", "Живі шпалери встановлено на ")
        .replace("Modern Color Palette set to ", "Сучасну палітру кольорів встановлено на ")
        .replace("Proton frame cap disabled (0 fps).", "Ліміт кадрів Proton вимкнено (0 FPS).")
        .replace("Proton frame cap set to ", "Ліміт кадрів Proton встановлено на ")
        .replace(" fps (applies at next login).", " FPS (діятиме з наступного входу).")
        .replace("Pinned GPU sync to fastest display (", "Синхронізацію GPU прив'язано до найшвидшого дисплея (")
        .replace("Disabled fastest-display GPU sync pin and removed ", "Прив'язку синхронізації GPU до найшвидшого дисплея вимкнено та видалено ")
        .replace("Color filter set to ", "Колірний фільтр встановлено: ")
        .replace("Color filter strength set to ", "Інтенсивність колірного фільтра встановлено: ")
        .replace("Speech rate set to ", "Швидкість мовлення встановлено: ")
        .replace("Opened installer for Orca screen reader (", "Відкрито інсталятор для екранного диктора Orca (")
        .replace("Opened installer for ", "Відкрито інсталятор для ")
        .replace("Sign out and back in after install to activate Fcitx5.", "Вийдіть і зайдіть знову після встановлення, щоб активувати Fcitx5.")
        .replace("Not everything applied: ", "Не все вдалося застосувати: ")
        .replace("Could not ", "Не вдалося ")
        .replace("could not ", "не вдалося ")
        .replace("Link verified: ", "Канал підтверджено: ")
        .replace("Link probe: ", "Зонд каналу: ")
        .replace("Link status: ", "Стан каналу: ")
        .replace("Smooth gaming is on: ", "Плавна гра увімкнена: ")
        .replace(" FPS cap with VSync. Running games follow at once.", " FPS + VSync. Запущені ігри підхоплять одразу.")
        .replace("PowerMizer set to ", "PowerMizer встановлено на ")
        .replace("GPU clocks applied — ", "Частоти GPU застосовано — ")
        .replace("CPU clocks applied — ", "Частоти CPU застосовано — ")
        .replace("GPU power limit set to ", "Ліміт потужності GPU встановлено на ")
        .replace("Variable refresh rate turned ", "Змінну частоту оновлення (VRR) ")
        .replace("Colour space set to ", "Колірний простір встановлено: ")
        .replace("Colour range set to ", "Діапазон кольорів встановлено: ")
        .replace("Bit depth / dithering set to ", "Глибину кольору / дизеринг встановлено: ")
        .replace("Max bit depth set to ", "Макс. глибину кольору встановлено: ")
        .replace("Default app set to ", "Типову програму встановлено: ")
        .replace("Default apps locked (", "Типові програми заблоковано (")
        .replace(" file types).", " типів файлів).")
        .replace("Brightness set to ", "Яскравість встановлено на ")
        .replace("Power profile set to ", "Профіль живлення встановлено: ")
        .replace("Charge limit set to ", "Ліміт заряду встановлено: ")
        .replace("CPU mitigations set to ", "Захисні механізми CPU встановлено: ")
        .replace(" for next reboot.", " для наступного перезавантаження.")
        .replace("Automatic updates turned ", "Автоматичні оновлення ")
        .replace("Cursor speed set to ", "Швидкість вказівника встановлено: ")
        .replace("Primary button set to ", "Основну кнопку встановлено: ")
        .replace("Middle-click paste ", "Вставку середньою кнопкою ")
        .replace("Wheel scaling ", "Масштабування коліщатка ")
        .replace("Pointer scheme set to ", "Схему вказівників встановлено: ")
        .replace("Double-click interval set to ", "Інтервал подвійного клацання встановлено: ")
        .replace("Pure flat 1:1 applied. ", "Чистий плаский режим 1:1 застосовано. ")
        .replace("Automatic sign-in turned on for ", "Автоматичний вхід увімкнено для ")
        .replace("Automatic sign-in turned off.", "Автоматичний вхід вимкнено.")
        .replace("Regional format locale set to ", "Локаль регіонального формату встановлено: ")
        .replace("Time zone set to ", "Часовий пояс встановлено: ")
        .replace("Hardware clock set to ", "Апаратний годинник встановлено: ")
        .replace("Notifications for ", "Сповіщення для ")
        .replace("GPU performance level set to ", "Рівень продуктивності GPU встановлено: ")
        .replace("Protanopia (Red-Weak)", "Протанопія (слабкість червоного)")
        .replace("Deuteranopia (Green-Weak)", "Дейтеранопія (слабкість зеленого)")
        .replace("Tritanopia (Blue-Yellow)", "Тританопія (синьо-жовтий)")
        .replace("Grayscale", "Відтінки сірого")
        .replace("Off (No filter)", "Вимк. (без фільтра)")
        .replace("Sync to VBlank set to ", "Синхронізацію VBlank встановлено: ")
        .replace("Allow Flipping set to ", "Allow Flipping встановлено: ")
        .replace("Variable refresh rate (Adaptive-Sync / VRR)", "Змінну частоту оновлення (Adaptive-Sync / VRR)")
        .replace("Screen Reader announcements", "Оголошення екранного диктора")
        .replace("Screen reader announcements", "Оголошення екранного диктора")
        .replace("AT-SPI2 Accessibility Bridge", "Міст доступності AT-SPI2")
        .replace("AT-SPI2 bridge", "Міст AT-SPI2")
        .replace("High Contrast Mode", "Режим високої контрастності")
        .replace("High contrast mode", "Режим високої контрастності")
        .replace("Always Show Keyboard Focus Rings", "Завжди показувати рамки фокуса клавіатури")
        .replace("Always show keyboard focus rings", "Завжди показувати рамки фокуса клавіатури")
        .replace("Reduce Motion", "Зменшення руху")
        .replace("Reduce motion", "Зменшення руху")
        .replace(" turned on.", " увімкнено.")
        .replace(" turned off.", " вимкнено.")
        .replace(" set to On.", " — Увімк.")
        .replace(" set to Off.", " — Вимк.")
        .replace("MHz", "МГц")
        .replace(" W", " Вт")
        .replace(" px", " пкс")
        .replace(" ms", " мс");
    if let Some(rest) = s.strip_prefix("Applied ") {
        let formatted = rest
            .replace(" at ", " на ")
            .replace(" on ", " на ")
            .replace(" Hz", " Гц");
        return Cow::Owned(format!("Застосовано {formatted}"));
    }
    Cow::Owned(s)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::catalog::{self, ItemKind, COMMUNITY_LINKS};
    use std::path::PathBuf;
    use std::sync::atomic::{AtomicU64, Ordering};

    static TMP_SEQ: AtomicU64 = AtomicU64::new(0);

    struct LocaleRestoreGuard {
        prev_loc: String,
        prev_file: Option<String>,
        tmp_dir: Option<PathBuf>,
    }

    impl LocaleRestoreGuard {
        fn enter(target_loc: &str, tmp_tag: Option<&str>) -> Self {
            let prev_loc = i18n::active_locale();
            let prev_file = std::env::var("NFUA_LOCALE_FILE").ok();
            let tmp_dir = tmp_tag.map(|tag| {
                let seq = TMP_SEQ.fetch_add(1, Ordering::Relaxed);
                let dir = std::env::temp_dir().join(format!(
                    "nfua-settings-l10n-test-{tag}-{}-{seq}",
                    std::process::id()
                ));
                let _ = std::fs::remove_dir_all(&dir);
                std::fs::create_dir_all(&dir).unwrap();
                let loc_file = dir.join("locale.json");
                unsafe {
                    std::env::set_var("NFUA_LOCALE_FILE", &loc_file);
                }
                dir
            });
            i18n::set_active_locale(target_loc).expect("set test locale");
            Self {
                prev_loc,
                prev_file,
                tmp_dir,
            }
        }
    }

    impl Drop for LocaleRestoreGuard {
        fn drop(&mut self) {
            let _ = i18n::set_active_locale(&self.prev_loc);
            unsafe {
                match &self.prev_file {
                    Some(v) => std::env::set_var("NFUA_LOCALE_FILE", v),
                    None => std::env::remove_var("NFUA_LOCALE_FILE"),
                }
            }
            if let Some(ref dir) = self.tmp_dir {
                let _ = std::fs::remove_dir_all(dir);
            }
        }
    }

    fn has_russian_letters(s: &str) -> bool {
        s.chars().any(|c| {
            matches!(
                c,
                '\u{044b}' | '\u{044d}' | '\u{0451}' | '\u{044a}'
                    | '\u{042b}' | '\u{042d}' | '\u{0401}' | '\u{042a}'
            )
        })
    }

    #[test]
    fn uk_chrome_categories_pages_and_items_are_translated() {
        let _g = crate::lang_picker::tests::ENV_LOCK.lock().unwrap();
        let _restore = LocaleRestoreGuard::enter("uk", None);

        // Required chrome, buttons, and Home Screen categories in Ukrainian
        assert_eq!(tr("Settings"), "Параметри");
        assert_eq!(tr("Find a setting"), "Знайти параметр");
        assert_eq!(tr("Home"), "Головна");
        assert_eq!(tr("System"), "Система");
        assert_eq!(tr("Devices"), "Пристрої");
        assert_eq!(tr("Network & Internet"), "Мережа та Інтернет");
        assert_eq!(tr("Personalisation"), "Персоналізація");
        assert_eq!(tr("Apps"), "Програми");
        assert_eq!(tr("Phone"), "Телефон");

        for label in [
            "Back", "Apply", "Reset", "Cancel", "Close", "Save", "Open", "Browse", "On", "Off", "OK",
        ] {
            let got = tr(label);
            assert_ne!(got, label, "chrome/button {label:?} leaked in English");
            assert!(!has_russian_letters(got), "Russian char in {got:?}");
        }

        // All 12 Home categories and their descriptions must resolve to native Ukrainian
        for cat in catalog::CATEGORIES {
            let t = tr(cat.title);
            let d = tr(cat.desc);
            assert_ne!(t, cat.title, "category title leaked: {:?}", cat.title);
            assert_ne!(d, cat.desc, "category desc leaked: {:?}", cat.desc);
            assert!(!has_russian_letters(t));
            assert!(!has_russian_letters(d));
        }

        // All 66 sidebar pages, section headers, items, descriptions, choices, and community links
        let hw = crate::sysdata::HardwareInfo::default();
        let allowed_verbatim = [
            "NFUA OS",
            "Ubuntu",
            "Bluetooth",
            "Wi-Fi",
            "Ethernet",
            "VPN",
            "USB",
            "DirectX",
            "Game Mode",
            "Xbox Game Bar",
            "Proton / Steam",
            "DDC/CI",
            "Paint",
            "HEVC (H.265)",
            "H.264",
            "AV1",
            "Large v3 Turbo",
            "Large v3",
            "GPU (CUDA)",
            "GitHub",
            "Discord",
        ];
        let mut leaks = Vec::new();
        let check = |raw: &str, ctx: String, leaks: &mut Vec<(String, String)>| {
            let trimmed = raw.trim();
            if trimmed.is_empty() {
                return;
            }
            let got = tr_dyn(trimmed);
            assert!(!has_russian_letters(&got), "Russian char in {ctx}: {got:?}");
            let has_alpha = trimmed.chars().any(|c| c.is_ascii_alphabetic());
            if has_alpha && got.as_ref() == trimmed && !allowed_verbatim.contains(&trimmed) {
                leaks.push((ctx, trimmed.to_string()));
            }
        };

        for page in catalog::PAGES {
            check(page.title, format!("page:{}.title", page.id), &mut leaks);
            for item in catalog::build_page_items(page.id, &hw) {
                check(item.label, format!("page:{}.item.{}.label", page.id, item.key), &mut leaks);
                check(item.desc, format!("page:{}.item.{}.desc", page.id, item.key), &mut leaks);
                check(item.reload, format!("page:{}.item.{}.reload", page.id, item.key), &mut leaks);
                match &item.kind {
                    ItemKind::Header { desc } | ItemKind::Expander { desc } => {
                        check(desc, format!("page:{}.item.{}.hdr_desc", page.id, item.key), &mut leaks);
                    }
                    ItemKind::Text { placeholder, .. } => {
                        check(placeholder, format!("page:{}.item.{}.ph", page.id, item.key), &mut leaks);
                    }
                    ItemKind::Button { button_text, .. } => {
                        check(button_text, format!("page:{}.item.{}.btn", page.id, item.key), &mut leaks);
                    }
                    ItemKind::Choice { options, .. } => {
                        for (val, lbl) in options {
                            let c_got = tr_choice_label(i18n::current_locale(), lbl);
                            assert!(!has_russian_letters(&c_got), "Russian in choice {c_got:?}");
                            if lbl.chars().any(|c| c.is_ascii_alphabetic())
                                && c_got.as_ref() == lbl.as_str()
                                && !allowed_verbatim.contains(&lbl.as_str())
                                && !lbl.ends_with(" px")
                                && !lbl.ends_with('%')
                                && !["Auto", "Custom", "Ubuntu", "NFUA OS", "Static", "Default"].contains(&val.as_str())
                            {
                                leaks.push((
                                    format!("page:{}.item.{}.choice.{val}", page.id, item.key),
                                    lbl.clone(),
                                ));
                            }
                        }
                    }
                    _ => {}
                }
            }
        }
        for (idx, (_slug, title_en, _url, desc_en)) in COMMUNITY_LINKS.iter().enumerate() {
            check(title_en, format!("community[{idx}].title"), &mut leaks);
            check(desc_en, format!("community[{idx}].desc"), &mut leaks);
        }
        assert!(leaks.is_empty(), "Untranslated English strings in uk ({}):\n{:#?}", leaks.len(), leaks);
    }

    #[test]
    fn locale_file_reload_flips_active_locale() {
        let _g = crate::lang_picker::tests::ENV_LOCK.lock().unwrap();
        let _restore = LocaleRestoreGuard::enter("en", Some("reload"));
        assert_eq!(i18n::current_locale(), "en");
        assert_eq!(tr("Settings"), "Settings");

        let loc_file = i18n::locale_file();
        i18n::save_locale_to(&loc_file, "uk").unwrap();
        let reloaded = i18n::reload_active_locale();
        assert_eq!(reloaded, "uk");
        assert_eq!(i18n::current_locale(), "uk");
        assert_eq!(tr("Settings"), "Параметри");

        i18n::save_locale_to(&loc_file, "en").unwrap();
        assert_eq!(i18n::reload_active_locale(), "en");
        assert_eq!(tr("Settings"), "Settings");
    }
}
