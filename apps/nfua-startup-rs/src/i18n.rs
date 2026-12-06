//! i18n helpers for `nfua-startup-rs`: delegates first to `nfua_common_rs::i18n`
//! (13,245 catalog phrases across Ukrainian + 11 global languages) and supplies
//! complete Ukrainian (`"uk"`) fallbacks for every built-in catalog entry,
//! session profile, hardware status, modal dialog, menu item, and status bar,
//! while keeping internal IDs, CLI flags, desktop files, and `--json` schemas unchanged.

use crate::catalog::{CatalogItem, ItemKind};
use std::borrow::Cow;

pub fn reload() {
    let _ = nfua_common_rs::i18n::reload_active_locale();
}

pub fn is_uk() -> bool {
    matches!(nfua_common_rs::i18n::current_locale(), "uk" | "uk_UA" | "uk-UA")
}

pub fn uk_plural(n: usize, one: &'static str, few: &'static str, many: &'static str) -> &'static str {
    let mod100 = n % 100;
    if (11..=14).contains(&mod100) {
        many
    } else {
        match n % 10 {
            1 => one,
            2..=4 => few,
            _ => many,
        }
    }
}

pub fn tr(key: &'static str) -> &'static str {
    let cat = nfua_common_rs::i18n::tr(key);
    if cat != key {
        return cat;
    }
    if !is_uk() {
        return key;
    }
    match key {
        // ---- Window & Header ----
        "NFUA Startup" => "Автозавантаження NFUA",
        "NFUA OS" => "NFUA OS",
        "Dismiss" => "Приховати",
        "Profile:" => "Профіль:",
        "Undo profile" => "Скасувати профіль",
        "Custom" => "Користувацький",

        // ---- Filter & Sort ----
        "All" => "Усі",
        "Enabled" => "Увімкнені",
        "Running" => "Запущені",
        "Heaviest" => "Найважчі",
        "Sort: Category" => "Сорт.: категорія",
        "Sort: RAM ↓" => "Сорт.: ОЗП ↓",
        "Sort: Name" => "Сорт.: назва",
        "No matching startup items" => "Немає відповідних елементів автозавантаження",

        // ---- Row badges & details ----
        "pending: on" => "очікує: увімк.",
        "pending: off" => "очікує: вимк.",
        "essential" => "обов'язковий",
        "Actions" => "Дії",
        "Start" => "Запустити",
        "Stop" => "Зупинити",
        "Restart" => "Перезапустити",
        "Status" => "Стан",
        "How it starts" => "Як запускається",
        "Open .conf" => "Відкрити .conf",
        "Open .desktop" => "Відкрити .desktop",
        "Command" => "Команда",
        "Turning it off" => "Якщо вимкнути",
        "Turning it on" => "Якщо увімкнути",
        "none" => "немає",

        // ---- Kind texts ----
        "systemd timer. Off = the timer is disabled and stopped at once (disable --now); the service it runs is never touched, so running it by hand still works." => {
            "Таймер systemd. Вимк. = таймер вимикається й зупиняється одразу (disable --now); саму службу не зачеплено, тож її й надалі можна запускати вручну."
        }
        "Autostart entry (XDG). Off = Hidden=true is added to the file; the file itself stays." => {
            "Запис автозавантаження (XDG). Вимк. = у файл додається Hidden=true; сам файл лишається."
        }
        "Autostart entry written by the project itself. Off = the file is kept in NFUA Startup's stash." => {
            "Запис автозавантаження, створений самим проєктом. Вимк. = файл зберігається в сховищі Автозавантаження NFUA."
        }
        "A system autostart entry that is kept off by a user override (Hidden=true). On = the override is moved to NFUA Startup's stash." => {
            "Системний запис автозавантаження, пригнічений користувацьким перевизначенням (Hidden=true). Увімк. = перевизначення переноситься у сховище."
        }
        "systemd user unit. Off = systemctl --user disable (the unit file stays)." => {
            "Юніт користувача systemd. Вимк. = systemctl --user disable (файл юніта лишається)."
        }
        "systemd system unit. Off = disabled through systemd itself, after the administrator password (the unit file stays)." => {
            "Системний юніт systemd. Вимк. = вимикається через сам systemd після введення пароля адміністратора (файл юніта лишається)."
        }
        "systemd drop-in. Off = renamed to *.disabled (systemd reads only *.conf)." => {
            "Перевизначення (drop-in) systemd. Вимк. = перейменовується на *.disabled (systemd читає лише *.conf)."
        }

        // ---- Impact badges ----
        "Core shell · Required for desktop" => "Ядро оболонки · Потрібно для стільниці",
        "Kept off · Compatibility override" => "Тримається вимкненим · Сумісність",
        "Scheduled · Background timer" => "За розкладом · Фоновий таймер",
        "Important · Review before disabling" => "Важливо · Перегляньте перед вимкненням",
        "Optional · Safe to disable" => "Необов'язково · Можна безпечно вимкнути",

        // ---- Item statuses ----
        "Not installed" => "Не встановлено",
        "Scheduled" => "За розкладом",
        "Off (not scheduled)" => "Вимкнено (без розкладу)",
        "Enabled, timer not running" => "Увімкнено, таймер не запущено",
        "Waiting (timer)" => "Очікує (таймер)",
        "Active" => "Активно",
        "Off" => "Вимкнено",
        "Ran at login" => "Запускалося під час входу",
        "Did not run this session" => "Не запускалося в цій сесії",
        "Starts at login" => "Запускається під час входу",
        "Runs at login" => "Працює під час входу",
        "Kept off" => "Тримається вимкненим",
        "Not running" => "Не запущено",

        // ---- Footer & Context menu ----
        "Restore defaults" => "Відновити типові",
        "History" => "Історія",
        "Save" => "Зберегти",
        "Discard" => "Відхилити",
        "Save & Apply" => "Зберегти й застосувати",
        "Close" => "Закрити",
        "Refreshed startup state." => "Стан автозавантаження оновлено.",
        "Changes apply at the next login. “Save & Apply” also stops/starts them." => {
            "Зміни набудуть чинності під час наступного входу. «Зберегти й застосувати» також запустить або зупинить служби зараз."
        }
        "At login some saved choices were re-applied." => {
            "Під час входу деякі збережені параметри було застосовано повторно."
        }
        "Turn off at login" => "Вимкнути під час входу",
        "Turn on at login" => "Увімкнути під час входу",
        "Start now" => "Запустити зараз",
        "Stop now" => "Зупинити зараз",
        "Restart now" => "Перезапустити зараз",
        "About NFUA Startup" => "Про «Автозавантаження NFUA»",

        // ---- Modals & Dialogs ----
        "OK" => "ОК",
        "Cancel" => "Скасувати",
        "Apply" => "Застосувати",
        "Undo" => "Скасувати зміни",
        "Turn off an essential item?" => "Вимкнути обов'язковий елемент?",
        "Turn it off anyway?" => "Усе одно вимкнути?",
        "Turn off" => "Вимкнути",
        "Keep it on" => "Залишити ввімкненим",
        "Stopping it now closes its open windows." => "Зупинка зараз закриє його відкриті вікна.",
        "Back to how the projects installed them:" => "Повернути стан, як установили проєкти:",
        "Everything is already as the projects installed it. Saved choices will be forgotten, so later project installs decide again." => {
            "Усе вже відповідає початковому стану проєктів. Збережені вибори буде очищено, щоб наступні встановлення знову самі вирішували."
        }
        "Restore" => "Відновити",
        "Restore and apply now" => "Відновити й застосувати зараз",
        "Apply now" => "Застосувати зараз",
        "Some changes failed" => "Деякі зміни не вдалися",
        "Session profile" => "Профіль сесії",
        "Save or discard your unsaved changes first." => {
            "Спочатку збережіть або відхиліть незбережені зміни."
        }
        "Nothing changed through NFUA Startup yet." => {
            "Через «Автозавантаження NFUA» ще нічого не змінювалося."
        }
        "(empty file)" => "(порожній файл)",
        "File" => "Файл",

        // ---- Shortcuts & About ----
        "Keyboard Shortcuts" => "Комбінації клавіш",
        "Navigation" => "Навігація",
        "Up / Down / J / K" => "Вгору / Вниз / J / K",
        "Move selection" => "Перемістити вибір",
        "Home / End" => "Home / End",
        "Jump to first / last item" => "Перейти до першого / останнього елемента",
        "Space" => "Пробіл",
        "Toggle selected item" => "Перемкнути вибраний елемент",
        "Ctrl+S" => "Ctrl+S",
        "Save pending changes" => "Зберегти очікувані зміни",
        "Ctrl+F" => "Ctrl+F",
        "Focus search box" => "Фокус у рядок пошуку",
        "F5" => "F5",
        "Refresh inventory and live memory" => "Оновити список і поточну пам'ять",
        "Esc" => "Esc",
        "Clear search or close window" => "Очистити пошук або закрити вікно",
        "F1 / Shift+F1" => "F1 / Shift+F1",
        "Keyboard shortcuts / About" => "Комбінації клавіш / Про програму",
        "Refresh inventory" => "Оновити список",
        "Show keyboard shortcuts" => "Показати комбінації клавіш",
        "Manage NFUA OS login items, session profiles (Full, Balanced, Lite, Headless), and live startup memory." => {
            "Керування елементами входу NFUA OS, профілями сесії (Повний, Збалансований, Полегшений, Без монітора) та поточним споживанням пам'яті."
        }
        "Reversible XDG autostart, systemd user/system unit, and kept-off override management" => {
            "Зворотне керування XDG-автозавантаженням, юнітами systemd та пригніченими перевизначеннями"
        }
        "Real-time PSS memory badges and hardware-aware session profile recommendations" => {
            "Значки пам'яті PSS у реальному часі та рекомендації профілів за обладнанням"
        }
        "Zero-flicker 200% HiDPI native X11 rendering with Dark and Light theme sync" => {
            "Нативний рендеринг X11 у 200% HiDPI без мерехтіння із синхронізацією темної та світлої тем"
        }

        // ---- Catalog groups ----
        "Shell & UI" => "Оболонка та інтерфейс",
        "Tray apps" => "Програми в треї",
        "Helpers" => "Допоміжні служби",
        "System tweaks" => "Системні налаштування",
        "Xfce session" => "Сесія Xfce",
        "System items kept off" => "Системні (вимкнені)",
        "Xfce items kept off" => "Елементи Xfce (вимкнені)",
        "Other" => "Інше",

        // ---- Catalog owners ----
        "Xfce (turned off)" => "Xfce (вимкнено)",
        "Xfce (turned off by Power Options)" => "Xfce (вимкнено Параметрами живлення)",
        "system (turned off)" => "система (вимкнено)",
        "login cleanup 2026-11-13" => "очищення входу 2026-11-13",

        // ---- Profiles ----
        "Full" => "Повний",
        "Balanced" => "Збалансований",
        "Low-RAM" => "Низька ОЗП",
        "Lite" => "Легкий",
        "Headless server" => "Сервер без монітора",
        "Headless" => "Без екрана",

        _ => key,
    }
}

pub fn tr_dyn(s: &str) -> Cow<'_, str> {
    let cat = nfua_common_rs::i18n::tr_dyn(s);
    if cat.as_ref() != s {
        return cat;
    }
    if !is_uk() {
        return Cow::Borrowed(s);
    }
    let static_hit = tr_extra_uk(s);
    if !static_hit.is_empty() {
        return Cow::Borrowed(static_hit);
    }
    if let Some(dyn_hit) = translate_dyn_uk(s) {
        return Cow::Owned(dyn_hit);
    }
    Cow::Borrowed(s)
}

fn tr_extra_uk(s: &str) -> &'static str {
    match s {
        "Shell & UI" => tr("Shell & UI"),
        "Tray apps" => tr("Tray apps"),
        "Helpers" => tr("Helpers"),
        "System tweaks" => tr("System tweaks"),
        "Xfce session" => tr("Xfce session"),
        "Scheduled" => tr("Scheduled"),
        "System items kept off" => tr("System items kept off"),
        "Xfce items kept off" => tr("Xfce items kept off"),
        "Other" => tr("Other"),
        "Xfce (turned off)" => tr("Xfce (turned off)"),
        "Xfce (turned off by Power Options)" => tr("Xfce (turned off by Power Options)"),
        "system (turned off)" => tr("system (turned off)"),
        "login cleanup 2026-11-13" => tr("login cleanup 2026-11-13"),
        "not in the catalog" => "немає в каталозі",
        "package (not in the catalog)" => "пакунок (немає в каталозі)",
        "It is no longer started when you sign in." => {
            "Більше не запускається під час входу."
        }
        _ => "",
    }
}

fn translate_dyn_uk(s: &str) -> Option<String> {
    if let Some(rest) = s.strip_prefix("Stopped with: ") {
        return Some(format!("Зупиняється командою: {rest}"));
    }
    if s == "read-only engine" {
        return Some("Рушій у режимі лише читання".into());
    }
    if let Some(id) = s
        .strip_suffix(" is marked essential.")
    {
        return Some(format!("{id} позначено як обов'язковий елемент."));
    }
    if let Some(rest) = s.strip_prefix("no profile backup: nothing to undo") {
        let _ = rest;
        return Some("Немає резервної копії профілю: нічого скасовувати.".into());
    }
    if let Some(rest) = s.strip_prefix("refused: read-only in an ") {
        return Some(format!("відхилено: режим лише читання ({rest})"));
    }
    if let Some((who, tail)) = s.split_once(": ") {
        let tail_uk = match tail {
            "started" => Some("запущено"),
            "restarted" => Some("перезапущено"),
            "stopped" => Some("зупинено"),
            "timer stopped" => Some("таймер зупинено"),
            "takes effect at next login" => Some("набуде чинності під час наступного входу"),
            "will start at login" => Some("запускатиметься під час входу"),
            "won't start at login" => Some("не запускатиметься під час входу"),
            "unchanged on disk" => Some("без змін на диску"),
            "already running" => Some("вже запущено"),
            "no command" => Some("немає команди"),
            _ => None,
        };
        if let Some(t) = tail_uk {
            return Some(format!("{who}: {t}"));
        }
    }
    None
}

pub fn group_tr(group: &str) -> Cow<'_, str> {
    tr_dyn(group)
}

pub fn owner_tr(owner: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(owner);
    }
    match owner {
        "Xfce session" => Cow::Borrowed("Сесія Xfce"),
        other => tr_dyn(other),
    }
}

pub fn profile_pill_tr(id: &str, fallback: &str) -> String {
    let cat = nfua_common_rs::i18n::tr_dyn(fallback);
    if cat.as_ref() != fallback {
        return cat.into_owned();
    }
    if !is_uk() {
        return fallback.to_string();
    }
    match id {
        "full" => "Повний".into(),
        "balanced" => "Збалансований".into(),
        "low-ram" => "Полегшений".into(),
        "headless" => "Без монітора".into(),
        _ => tr_dyn(fallback).into_owned(),
    }
}

pub fn profile_title_tr(id: &str, fallback: &str) -> String {
    if !is_uk() {
        return nfua_common_rs::i18n::tr_dyn(fallback).into_owned();
    }
    match id {
        "full" => "Повний".into(),
        "balanced" => "Збалансований".into(),
        "low-ram" => "Низька ОЗП".into(),
        "headless" => "Сервер без монітора".into(),
        _ => fallback.into(),
    }
}

pub fn profile_note_tr(note: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(note);
    }
    match note {
        "Phone Link is left alone: with no paired phone it exits right after login." => {
            Cow::Borrowed("Зв'язок із телефоном не чіпається: без прив'язаного телефона він завершується одразу після входу.")
        }
        "The Snip Print watcher stays on (about 3 MB): without it Print does nothing while a menu, game or VM holds the keyboard. Only the pre-loaded screenshot tool is off; Print starts it." => {
            Cow::Borrowed("Спостерігач Print у Snip лишається ввімкненим (близько 3 МБ): без нього клавіша Print не спрацює, доки меню, гра чи ВМ утримують клавіатуру. Вимкнено лише попередньо завантажений інструмент знімків — Print запускатиме його за потреби.")
        }
        "Overlay hotkeys stay on (~1.5 MB helper); the capture daemon only starts on demand." => {
            Cow::Borrowed("Гарячі клавіші оверлею лишаються ввімкненими (помічник ~1.5 МБ); демон захоплення запускається лише за вимогою.")
        }
        "Search index memory cap: not set. NFUA Search has no setting for its memory or index size and no --set command; a follow-up for the search project." => {
            Cow::Borrowed("Обмеження пам'яті пошукового індексу не задане: у «Пошуку NFUA» немає параметра ліміту пам'яті або розміру індексу чи команди --set.")
        }
        "Target: an idle shell under 600 MB. The estimate is measured on this computer as it runs now (at its own screen scale); a 4 GB laptop at 100 % should need less, but that is not measured." => {
            Cow::Borrowed("Ціль: оболонка в простої до 600 МБ. Оцінку виміряно на цьому комп'ютері в поточному стані (за його масштабу екрана); ноутбук із 4 ГБ на 100% масштабу потребуватиме менше.")
        }
        _ => Cow::Borrowed(note),
    }
}

pub fn item_name<'a>(it: &'a CatalogItem) -> Cow<'a, str> {
    if let Some(stripped) = it.name.strip_suffix(" (disabled)") {
        if is_uk() {
            return Cow::Owned(format!("{stripped} (вимкнено)"));
        }
    }
    let cat = nfua_common_rs::i18n::tr_dyn(&it.name);
    if cat.as_ref() != it.name {
        return cat;
    }
    if !is_uk() {
        return Cow::Borrowed(&it.name);
    }
    match it.id.as_str() {
        "startmenu" => Cow::Borrowed("Меню «Пуск» (у фоні)"),
        "explorer" => Cow::Borrowed("Провідник (швидкий старт)"),
        "photoviewer" => Cow::Borrowed("Переглядач фото (у фоні)"),
        "fmproxy" => Cow::Borrowed("Провідник як системний файловий менеджер"),
        "searchd" => Cow::Borrowed("Служба пошуку (searchd + індексатор)"),
        "searchflyout" => Cow::Borrowed("Панель пошуку (Win+S, у фоні)"),
        "taskmgr" => Cow::Borrowed("Диспетчер завдань (у фоні)"),
        "alttab" => Cow::Borrowed("Перемикач вікон Alt+Tab"),
        "clipboard" => Cow::Borrowed("Історія буфера обміну (Win+V)"),
        "actioncenter" => Cow::Borrowed("Центр дій"),
        "eventwatcher" => Cow::Borrowed("Спостерігач журналу подій у треї"),
        "snipdaemon" => Cow::Borrowed("Інструмент знімків екрана (Print, Win+Shift+S)"),
        "snipwatch" => Cow::Borrowed("Спостерігач клавіші Print для Snip"),
        "nfua-scroll" => Cow::Borrowed("Швидкість коліщатка миші"),
        "nfua-osd" => Cow::Borrowed("Індикатор гучності та яскравості"),
        "nfua-cad" => Cow::Borrowed("Екран Ctrl+Alt+Del"),
        "nfua-power" => Cow::Borrowed("Обробник кнопки живлення (Параметри живлення)"),
        "nfua-lockscreen" => Cow::Borrowed("Екран блокування (Win+L)"),
        "nfua-keys" => Cow::Borrowed("Натискання клавіші Win відкриває меню «Пуск»"),
        "nfua-network-agent" => Cow::Borrowed("Агент паролів мережі"),
        "nfua-keybinder-remaps" => Cow::Borrowed("Перепризначення клавіш Key Binder"),
        "nfua-phonelink" => Cow::Borrowed("Зв'язок із телефоном (у фоні)"),
        "nfua-games-steam-watch" => Cow::Borrowed("Ігрова бібліотека: налаштування Steam"),
        "nfua-restore-result" => Cow::Borrowed("Точки відновлення: результат після відновлення"),
        "nfua-edge-grab" => Cow::Borrowed("Крайова зона зміни розміру вікон"),
        "nfua-polkit-agent" => Cow::Borrowed("Агент автентифікації адміністратора"),
        "nfua-presets" => Cow::Borrowed("Колесо профілів продуктивності"),
        "nfua-sticky" => Cow::Borrowed("Нотатки (Sticky Notes)"),
        "nfua-overlay" => Cow::Borrowed("Гарячі клавіші оверлею NFUA"),
        "xfce-session-target" => Cow::Borrowed("Цільовий юніт сесії systemd (Xfce)"),
        "nfua-taskbar" => Cow::Borrowed("Панель завдань"),
        "nfua-desktop" => Cow::Borrowed("Стільниця"),
        "xfce-lock" => Cow::Borrowed("Блокувальник екрана Xfce (старий)"),
        "sys-geoclue" => Cow::Borrowed("Агент геолокації GeoClue"),
        "sys-spice" => Cow::Borrowed("Гостьовий агент SPICE"),
        "sys-xiccd" => Cow::Borrowed("Демон профілів кольору xiccd"),
        "xfce-clipman" => Cow::Borrowed("Буфер обміну Xfce Clipman"),
        "xfce-power-manager" => Cow::Borrowed("Менеджер живлення Xfce"),
        "xfce-notifyd" => Cow::Borrowed("Демон сповіщень Xfce"),
        _ => Cow::Borrowed(&it.name),
    }
}

pub fn item_desc<'a>(it: &'a CatalogItem) -> Cow<'a, str> {
    if !is_uk() {
        return nfua_common_rs::i18n::tr_dyn(&it.desc);
    }
    match it.id.as_str() {
        "startmenu" => Cow::Borrowed("Тримає меню «Пуск» завантаженим, щоб клавіша Win відкривала його приблизно за 20 мс"),
        "explorer" => Cow::Borrowed("Тримає Провідник завантаженим, щоб теки відкривалися миттєво"),
        "photoviewer" => Cow::Borrowed("Тримає Переглядач фото завантаженим, щоб зображення відкривалися за ~30 мс"),
        "fmproxy" => Cow::Borrowed("Відповідає на запити D-Bus файлового менеджера, тож «Показати в теці», значки стільниці та Кошик відкриваються в Провіднику"),
        "searchd" => Cow::Borrowed("Підтримує індекс імен і вмісту файлів та відповідає на кожен пошук: Win+S, пошук у меню «Пуск» і панель пошуку в Провіднику"),
        "searchflyout" => Cow::Borrowed("Тримає панель пошуку завантаженою, щоб Win+S відкривав її миттєво"),
        "taskmgr" => Cow::Borrowed("Тримає Диспетчер завдань у фоні (майже без навантаження на ЦП), щоб Ctrl+Shift+Esc відкривав його одразу, а історія програм рахувалася з моменту входу"),
        "alttab" => Cow::Borrowed("Перемикач вікон Alt+Tab (запис автозавантаження запускає його як юніт користувача)"),
        "clipboard" => Cow::Borrowed("Спливна панель та історія буфера обміну по Win+V"),
        "actioncenter" => Cow::Borrowed("Історія сповіщень і панель Win+A"),
        "eventwatcher" => Cow::Borrowed("Значок у треї та сповіщення про нові критичні події й помилки"),
        "snipdaemon" => Cow::Borrowed("Тримає інструмент знімків завантаженим, щоб Print відкривав накладання за ~17 мс (через юніт nfua-snip)"),
        "snipwatch" => Cow::Borrowed("Забезпечує роботу клавіші Print, навіть коли меню, гра чи ВМ утримують клавіатуру"),
        "nfua-scroll" => Cow::Borrowed("Задає кількість рядків прокручування на один крок коліщатка для кожної програми; масштабує пропатчений X-драйвер"),
        "nfua-osd" => Cow::Borrowed("Спливний індикатор гучності та яскравості; лишається завантаженим у стані очікування, коли прихований"),
        "nfua-cad" => Cow::Borrowed("Екран Ctrl+Alt+Del, підготовлений заздалегідь для миттєвої появи за ~15 мс навіть поверх ігор"),
        "nfua-power" => Cow::Borrowed("Утримує інгібітор кнопки живлення logind і виконує дію з Параметрів живлення після натискання кнопки"),
        "nfua-lockscreen" => Cow::Borrowed("Екран блокування: блокує по Win+L, за командою logind або в простої; єдиний блокувальник у NFUA OS"),
        "nfua-keys" => Cow::Borrowed("Одиночне натискання клавіші Win відкриває меню «Пуск» (власний помічник із сирими подіями, без фіктивних натискань)"),
        "nfua-network-agent" => Cow::Borrowed("Відповідає NetworkManager, коли для Wi-Fi, VPN чи корпоративної мережі потрібен пароль"),
        "nfua-keybinder-remaps" => Cow::Borrowed("Застосовує перепризначення клавіш під час входу; запис існує лише тоді, коли задано перепризначення"),
        "nfua-phonelink" => Cow::Borrowed("Показує сповіщення, файли та буфер обміну телефона на ПК (юніт користувача nfua-phonelink)"),
        "nfua-games-steam-watch" => Cow::Borrowed("Налаштовує щойно встановлені ігри Steam, поки Steam закритий; виходить одразу, якщо автоналаштування вимкнене"),
        "nfua-restore-result" => Cow::Borrowed("Показує результат відновлення один раз після наступного входу; інакше завершується миттєво (~80 мс)"),
        "nfua-edge-grab" => Cow::Borrowed("Невидима зона шириною 6 пікс. зовні межі кожного вікна для зручної зміни розміру (8 пікс. із рамкою)"),
        "nfua-polkit-agent" => Cow::Borrowed("Показує запит пароля адміністратора, коли програма або налаштування потребують підвищених прав"),
        "nfua-presets" => Cow::Borrowed("Тримає колесо профілів продуктивності завантаженим, щоб середній клік на стільниці відкривав його одразу (юніт nfua-presets-wheel)"),
        "nfua-sticky" => Cow::Borrowed("Повторно відкриває незакриті нотатки та запускає значок у треї під час входу (юніт nfua-sticky-tray)"),
        "nfua-overlay" => Cow::Borrowed("Перехоплює гарячі клавіші оверлею поверх ігор і показує індикатор стану (юніт nfua-overlay-keys)"),
        "xfce-session-target" => Cow::Borrowed("Запускає graphical-session.target в Xfce для юнітів користувача, що залежать від нього"),
        "nfua-taskbar" => Cow::Borrowed("Панель завдань: кнопка «Пуск», кнопки вікон, трей, гучність і годинник; замінює панель Xfce"),
        "nfua-desktop" => Cow::Borrowed("Шпалери та значки стільниці на базі Провідника; замінює xfdesktop"),
        "xfce-lock" => Cow::Borrowed("xfce4-screensaver як попередній блокувальник екрана; інсталятор екрана блокування вимкнув його автозапуск"),
        "sys-geoclue" => Cow::Borrowed("Служба визначення розташування"),
        "sys-spice" => Cow::Borrowed("Потрібно лише всередині віртуальної машини"),
        "sys-xiccd" => Cow::Borrowed("Завантажує ICC-профілі кольору для екранів X (Xfce)"),
        "xfce-clipman" => Cow::Borrowed("Менеджер буфера обміну Xfce"),
        "xfce-power-manager" => Cow::Borrowed("xfce4-power-manager; замінений службою «Параметри живлення»"),
        "xfce-notifyd" => Cow::Borrowed("Спливні сповіщення Xfce (xfce4-notifyd)"),
        _ => tr_dyn(&it.desc),
    }
}

pub fn item_off_means<'a>(it: &'a CatalogItem) -> Cow<'a, str> {
    if !is_uk() {
        return nfua_common_rs::i18n::tr_dyn(&it.off_means);
    }
    match it.id.as_str() {
        "startmenu" => Cow::Borrowed("Клавіша Win і кнопка панелі працюватимуть і далі: перше натискання запустить меню (холодний старт, кілька сотень мс), після чого воно залишиться завантаженим."),
        "explorer" => Cow::Borrowed("Провідник і далі відкриватиметься; перше вікно після входу відкриватиметься трохи довше. Зупинка зараз закриє відкриті вікна Провідника."),
        "photoviewer" => Cow::Borrowed("Зображення й далі відкриватимуться в Переглядачі фото; перше після входу відкриється на ~250 мс повільніше. Зупинка зараз закриє відкриті вікна Переглядача фото."),
        "fmproxy" => Cow::Borrowed("Не запускається при вході, але D-Bus усе одно запустить його під час першого запиту теки (файли активації лишаються)."),
        "searchd" => Cow::Borrowed("Немає пошуку з індексом: Win+S шукатиме лише програми, параметри й веб, а Провідник скануватиме теки напряму. Індекс збережеться на диску й оновиться після наступного запуску служби."),
        "searchflyout" => Cow::Borrowed("Win+S і кнопка пошуку працюватимуть: перше натискання запустить панель пошуку (~0,5 с), після чого вона лишиться в пам'яті."),
        "taskmgr" => Cow::Borrowed("Диспетчер завдань усе одно відкриватиметься по Ctrl+Shift+Esc (близько 70 мс). Історія програм почне рахуватися лише після першого запуску. Зупинка зараз закриє відкрите вікно."),
        "alttab" => Cow::Borrowed("Перемикач не запуститься при вході й Alt+Tab не працюватиме: штатну прив'язку Alt+Tab у xfwm4 вимкнено під час встановлення."),
        "clipboard" => Cow::Borrowed("Демон зупиниться й не стартуватиме при вході. Прив'язка Win+V збережеться й запускатиме його за запитом."),
        "actioncenter" => Cow::Borrowed("Центр дій є сервером сповіщень: без автозапуску D-Bus усе одно підніме його при першому сповіщенні (із невеликою затримкою)."),
        "eventwatcher" => Cow::Borrowed("Не буде значка в треї та сповіщень про критичні події; сам Переглядач подій працюватиме."),
        "snipdaemon" => Cow::Borrowed("Print працюватиме (разовий запуск), але повільніше (~250 мс до появи рамки). Snip залишає резидентну копію на 4 с після першого Print."),
        "snipwatch" => Cow::Borrowed("Print працюватиме через глобальну гарячу клавішу Xfce, але не спрацює, доки меню, гра або ВМ перехоплюють клавіатуру."),
        "nfua-scroll" => Cow::Borrowed("Коліщатко миші прокручуватиме по 1 кроку всюди. Більше нічого не змінюється."),
        "nfua-osd" => Cow::Borrowed("Перше натискання клавіші гучності в сесії запустить індикатор (~0,4 с затримки один раз). Гучність змінюватиметься як завжди."),
        "nfua-cad" => Cow::Borrowed("Ctrl+Alt+Del запускатиме сторінку з нуля (~0,5 с), а спершу може з'явитися базове запасне меню."),
        "nfua-power" => Cow::Borrowed("Без обробника натискання кнопки живлення може МИТТЄВО вимикати ПК (стандартна дія logind). Для повернення запустіть nfua-power/install.py --undo замість простого вимкнення тут."),
        "nfua-lockscreen" => Cow::Borrowed("Win+L і блокування за бездіяльності не працюватимуть: екран ніколи не блокуватиметься."),
        "nfua-keys" => Cow::Borrowed("Одиночне натискання Win нічого не робитиме; Alt+F1 і кнопка «Пуск» на панелі все одно відкриватимуть меню. Комбінації Win+клавіша не зачеплені."),
        "nfua-network-agent" => Cow::Borrowed("Агент не зможе запитувати паролі, а паролі зі зв'язки ключів не передаватимуться NetworkManager; збережені для цього комп'ютера мережі й далі працюватимуть."),
        "nfua-keybinder-remaps" => Cow::Borrowed("Перепризначення не завантажаться під час входу: клавіші працюватимуть як типові, доки не виконаєте `nfua-keybinder --apply-remaps`."),
        "nfua-phonelink" => Cow::Borrowed("Зупиняється лише Зв'язок із телефоном: без сповіщень, передавання файлів чи спільного буфера, доки не відкриєте програму знову."),
        "nfua-games-steam-watch" => Cow::Borrowed("Щойно встановлені ігри Steam не налаштовуватимуться автоматично після входу; ручне налаштування в Ігровій бібліотеці лишається доступним. Безпечно вимкнути."),
        "nfua-restore-result" => Cow::Borrowed("Після відновлення його підсумок не з'явиться автоматично при вході; результат завжди доступний у Точках відновлення."),
        "nfua-edge-grab" => Cow::Borrowed("У Xfce розмір вікон змінюватиметься лише за видиму рамку 2 пікс. або через Alt+ПКМ-перетягування."),
        "nfua-polkit-agent" => Cow::Borrowed("Без агента автентифікації програми та налаштування, що потребують прав адміністратора, не зможуть запитати пароль і одразу завершаться помилкою."),
        "nfua-presets" => Cow::Borrowed("Середній клік на стільниці все одно відкриватиме колесо (холодний запуск трохи повільніший). Нічого не змінюється, доки ви не оберете профіль."),
        "nfua-sticky" => Cow::Borrowed("Відкриті нотатки не відновляться автоматично при вході й не з'явиться значок у треї; нотатки можна відкрити з меню «Пуск»."),
        "nfua-overlay" => Cow::Borrowed("Гарячі клавіші оверлею (Alt+Z, запис/повтор) не відстежуватимуться після входу; запуск із меню «Пуск» лишається доступним."),
        "xfce-session-target" => Cow::Borrowed("Xfce не запускає graphical-session.target самостійно: без цього юніти користувача, прив'язані до нього, запускатимуться без позначення активної графічної сесії."),
        "nfua-taskbar" => Cow::Borrowed("Панель Xfce вилучено зі списку входу, тому без цього елемента Xfce запуститься взагалі без панелі завдань! Для повернення панелі Xfce виконайте install.py --undo."),
        "nfua-desktop" => Cow::Borrowed("xfdesktop вилучено зі списку входу, тому без цього елемента Xfce запуститься без шпалер і значків стільниці! Для повернення xfdesktop виконайте install.py --undo."),
        "xfce-lock" => Cow::Borrowed("Замінено на екран блокування NFUA OS: одночасне ввімкнення дасть два блокувальники. Для повернення скористайтеся install.py --undo."),
        "sys-geoclue" | "sys-spice" => Cow::Borrowed("Лишається вимкненим, як налаштовано раніше."),
        "sys-xiccd" => Cow::Borrowed("Лишається вимкненим; профілів ICC не встановлено, тому завантажувати нічого."),
        "xfce-clipman" => Cow::Borrowed("Історія буфера обміну (Win+V) вже керує буфером обміну: два менеджери конфліктуватимуть за відновлення буфера."),
        "xfce-power-manager" => Cow::Borrowed("Обробник Параметрів живлення керує кнопкою живлення: якщо ввімкнути обидва, реагуватимуть обоє."),
        "xfce-notifyd" => Cow::Borrowed("У Xfce сервером сповіщень є Центр дій (через D-Bus). Сповіщеннями може володіти лише одна програма."),
        _ => tr_dyn(&it.off_means),
    }
}

pub fn item_confirm<'a>(it: &'a CatalogItem) -> Option<Cow<'a, str>> {
    let raw = it.confirm.as_deref().filter(|s| !s.is_empty())?;
    if !is_uk() {
        return Some(Cow::Borrowed(raw));
    }
    let uk = match it.id.as_str() {
        "nfua-power" => "Вимкнення цього обробника може змусити кнопку живлення МИТТЄВО ВИМИКАТИ ПК (стандартна дія logind). Краще скористайтеся `install.py --undo`.",
        "nfua-lockscreen" => "Win+L і блокування за бездіяльності не працюватимуть: екран ніколи не блокуватиметься. Для відновлення попереднього блокувальника скористайтеся `install.py --undo`.",
        "nfua-taskbar" => "Xfce запуститься без жодної панелі завдань (панель Xfce вилучено з автозавантаження). Для повернення виконайте `nfua-taskbar/install.py --undo`.",
        "nfua-desktop" => "Xfce запуститься без стільниці (без шпалер і значків; xfdesktop вилучено з автозавантаження). Для повернення виконайте `nfua-desktop/install.py --undo`.",
        "xfce-session-target" => "graphical-session.target ніколи не активується в Xfce; юніти, які чекають на нього, запустяться не по порядку або не запустяться.",
        "nfua-polkit-agent" => "Під час входу не запуститься жоден агент автентифікації Polkit, тож запити пароля адміністратора в системних програмах завершаться помилкою.",
        "xfce-lock" => "Без екрана блокування NFUA OS кнопка «Блокувати» та Win+L не діятимуть (жоден блокувальник не відповідатиме на loginctl lock-session).",
        _ => raw,
    };
    Some(Cow::Borrowed(uk))
}

pub fn item_warn<'a>(it: &'a CatalogItem) -> Option<Cow<'a, str>> {
    let raw = it.warn.as_deref().filter(|s| !s.is_empty())?;
    if !is_uk() {
        return Some(Cow::Borrowed(raw));
    }
    let uk = match it.id.as_str() {
        "alttab" => "Щоб повернути перемикач xfwm4, запустіть `nfua-alttab/install.py --undo` замість звичайного вимкнення тут.",
        "actioncenter" => "Щоб повністю вимкнути його, спершу поверніть демон сповіщень Xfce і видаліть `org.freedesktop.Notifications.service`, інакше D-Bus знову запускатиме Центр дій.",
        _ => raw,
    };
    Some(Cow::Borrowed(uk))
}

pub fn item_warn_on<'a>(it: &'a CatalogItem) -> Option<Cow<'a, str>> {
    let raw = it.warn_on.as_deref().filter(|s| !s.is_empty())?;
    if !is_uk() {
        return Some(Cow::Borrowed(raw));
    }
    let uk = match it.id.as_str() {
        "xfce-clipman" => "Лишається вимкненим: Історія буфера обміну (Win+V) вже керує буфером обміну.",
        "xfce-power-manager" => "Лишається вимкненим: кнопка живлення може поводитися непередбачувано, якщо працюють два менеджери одночасно.",
        "xfce-notifyd" => "Лишається вимкненим: Центр дій обслуговує сповіщення в Xfce.",
        _ => raw,
    };
    Some(Cow::Borrowed(uk))
}

pub fn fmt_mem(b: u64) -> String {
    if b >= 1024 * 1024 * 1024 {
        let unit = if is_uk() { "ГБ" } else { "GB" };
        format!("{:.1} {unit}", b as f64 / (1024.0 * 1024.0 * 1024.0))
    } else {
        let unit = if is_uk() { "МБ" } else { "MB" };
        format!("{:.0} {unit}", b as f64 / (1024.0 * 1024.0))
    }
}

pub fn fmt_ms(ms: f64) -> String {
    if ms >= 1000.0 {
        let unit = if is_uk() { "с" } else { "s" };
        format!("{:.2} {unit}", ms / 1000.0)
    } else {
        let unit = if is_uk() { "мс" } else { "ms" };
        format!("{ms:.0} {unit}")
    }
}

pub fn plural_items(n: usize) -> &'static str {
    if is_uk() {
        uk_plural(n, "елемент", "елементи", "елементів")
    } else if n == 1 {
        "item"
    } else {
        "items"
    }
}

pub fn plural_changes(n: usize) -> &'static str {
    if is_uk() {
        uk_plural(n, "зміна", "зміни", "змін")
    } else if n == 1 {
        "change"
    } else {
        "changes"
    }
}

pub fn kind_text(it: &CatalogItem) -> &'static str {
    if it.scheduled {
        return tr("systemd timer. Off = the timer is disabled and stopped at once (disable --now); the service it runs is never touched, so running it by hand still works.");
    }
    match it.kind {
        ItemKind::Xdg => tr("Autostart entry (XDG). Off = Hidden=true is added to the file; the file itself stays."),
        ItemKind::XdgGen => tr("Autostart entry written by the project itself. Off = the file is kept in NFUA Startup's stash."),
        ItemKind::KeptOff => tr("A system autostart entry that is kept off by a user override (Hidden=true). On = the override is moved to NFUA Startup's stash."),
        ItemKind::UserUnit => tr("systemd user unit. Off = systemctl --user disable (the unit file stays)."),
        ItemKind::SystemUnit => tr("systemd system unit. Off = disabled through systemd itself, after the administrator password (the unit file stays)."),
        ItemKind::DropIn => tr("systemd drop-in. Off = renamed to *.disabled (systemd reads only *.conf)."),
    }
}

pub fn format_summary(on: usize, n: usize, running_cnt: usize, pss: u64, src: &str) -> String {
    if is_uk() {
        let p_word = uk_plural(running_cnt, "процес", "процеси", "процесів");
        format!(
            "Налаштовані програми, що запускаються під час входу  ·  увімкнено {on} з {n}  ·  зараз працює {running_cnt} {p_word}, {} {src}",
            fmt_mem(pss)
        )
    } else {
        format!(
            "Custom things that start when you log in  ·  {on} of {n} items start at login  ·  {running_cnt} processes running now, {} {src}",
            fmt_mem(pss)
        )
    }
}

pub fn format_group_count(on: usize, n: usize, g_pss: u64) -> String {
    if is_uk() {
        if g_pss > 0 {
            format!("{on} з {n} увімк. · {} PSS", fmt_mem(g_pss))
        } else {
            format!("{on} з {n} увімк.")
        }
    } else if g_pss > 0 {
        format!("{on} of {n} on · {} PSS", fmt_mem(g_pss))
    } else {
        format!("{on} of {n} on")
    }
}

pub fn format_flat_head(by_ram: bool, count: usize) -> String {
    if is_uk() {
        let w = plural_items(count);
        if by_ram {
            format!("Сортування: за ОЗП ↓ · {count} {w}")
        } else {
            format!("Сортування: за назвою · {count} {w}")
        }
    } else if by_ram {
        format!("Sorted by RAM ↓ · {count} items")
    } else {
        format!("Sorted by Name · {count} items")
    }
}

pub fn format_search_placeholder(count: usize) -> String {
    if is_uk() {
        format!("Пошук серед {count} {}…", plural_items(count))
    } else {
        format!("Search {count} items…")
    }
}

pub fn format_only_desktop(only: &str, kept_off: bool, on_disk: bool) -> String {
    if is_uk() {
        let tail = if kept_off {
            if on_disk { "працює у своєму вході" } else { "тримається вимк." }
        } else if on_disk {
            "запускається у своєму вході"
        } else {
            "вимк."
        };
        format!("Лише {only} · {tail}")
    } else {
        let tail = if kept_off {
            if on_disk { "runs at its login" } else { "kept off" }
        } else if on_disk {
            "starts at its login"
        } else {
            "off"
        };
        format!("{only} only · {tail}")
    }
}

pub fn format_running_pid(pid_str: &str, pss_mem: Option<(&str, &str)>) -> String {
    if is_uk() {
        match pss_mem {
            Some((mem, src)) => format!("Працює · PID {pid_str} · {mem} {src}"),
            None => format!("Працює · PID {pid_str}"),
        }
    } else {
        match pss_mem {
            Some((mem, src)) => format!("Running · PID {pid_str} · {mem} {src}"),
            None => format!("Running · PID {pid_str}"),
        }
    }
}

pub fn format_scheduled_next(trimmed: &str) -> String {
    if is_uk() {
        format!("За розкладом · далі {trimmed}")
    } else {
        format!("Scheduled · next {trimmed}")
    }
}

pub fn format_ran_exit(code: &str) -> String {
    if is_uk() {
        format!("Запускалося при вході (код {code})")
    } else {
        format!("Ran at login (exit {code})")
    }
}

pub fn format_cost_start_cpu(ms_str: &str) -> String {
    if is_uk() {
        format!("старт {ms_str} ЦП")
    } else {
        format!("start {ms_str} CPU")
    }
}

pub fn format_cost_took(ms_str: &str) -> String {
    if is_uk() {
        format!("тривало {ms_str}")
    } else {
        format!("took {ms_str}")
    }
}

pub fn format_saved_msg(saved: usize, failed: usize, bk: &str) -> String {
    if is_uk() {
        let ch = plural_changes(saved);
        let fail_tail = if failed > 0 {
            format!(" Помилок: {failed}.")
        } else {
            String::new()
        };
        format!("Збережено {saved} {ch}.{fail_tail} Резервні копії в {bk}.")
    } else {
        format!(
            "Saved {saved} change(s).{} Backups in {bk}.",
            if failed > 0 { format!(" {failed} failed.") } else { String::new() }
        )
    }
}

pub fn format_initial_check_msg(short: &str, fixed_count: usize) -> String {
    if is_uk() {
        if fixed_count == 0 {
            format!("Перевірка входу {short}: усі збережені параметри дотримано.")
        } else {
            let w = uk_plural(fixed_count, "параметр", "параметри", "параметрів");
            format!("Перевірка входу {short}: повторно застосовано {fixed_count} {w}.")
        }
    } else if fixed_count == 0 {
        format!("Login check ran {short}: all saved choices held.")
    } else {
        format!("Login check ran {short}: re-applied {fixed_count} choice(s).")
    }
}

pub fn format_banner_names(names: &[String]) -> String {
    if names.is_empty() {
        tr("At login some saved choices were re-applied.").into()
    } else if is_uk() {
        format!("Під час входу збережений вибір відновлено: {}", names.join("; "))
    } else {
        format!("At login the saved choice won again: {}", names.join("; "))
    }
}

pub fn format_save_btn(n_pending: usize) -> String {
    if n_pending > 0 {
        format!("{} ({n_pending})", tr("Save"))
    } else {
        tr("Save").into()
    }
}

pub fn format_not_installed(name: &str) -> String {
    if is_uk() {
        format!("{name}  (не встановлено)")
    } else {
        format!("{name}  (not installed)")
    }
}

pub fn format_det_start_cost(time_str: &str, bits: &[String]) -> String {
    if is_uk() {
        format!("Вартість запуску (виміряно через ~30 с після входу, {time_str}): {}", bits.join(", "))
    } else {
        format!("Start cost (measured ~30 s after login, {time_str}): {}", bits.join(", "))
    }
}

pub fn format_det_next_run(next: Option<&str>, last: Option<&str>) -> String {
    let next_s = next.unwrap_or_else(|| tr("none"));
    if is_uk() {
        let last_s = last.map(|l| format!(" · останній: {l}")).unwrap_or_default();
        format!("Наступний запуск: {next_s}{last_s}")
    } else {
        let last_s = last.map(|l| format!(" · last: {l}")).unwrap_or_default();
        format!("Next run: {next_s}{last_s}")
    }
}

pub fn format_det_unit_label(is_system: bool, scheduled: bool, unit: &str) -> String {
    if is_uk() {
        let scope = if is_system { "системний " } else { "користувацький " };
        let kind = if scheduled { "таймер " } else { "юніт " };
        format!("{scope}{kind}{unit}")
    } else {
        let scope = if is_system { "system " } else { "user " };
        let kind = if scheduled { "timer " } else { "unit " };
        format!("{scope}{kind}{unit}")
    }
}

pub fn format_unsaved_desc(n: usize) -> String {
    if is_uk() {
        format!("список автозавантаження ({n} {})", plural_changes(n))
    } else {
        format!("the startup list ({n} {})", plural_changes(n))
    }
}

pub fn format_profile_switch_desc(prof_title: &str, mb: i64, target_str: &str) -> String {
    if is_uk() {
        format!(
            "Перемкнути на «{prof_title}» (оболонка в простої ~{mb} МБ PSS{target_str}). Поточні налаштування спершу буде збережено в резервну копію; «Скасувати профіль» поверне саме їх. Набуде чинності під час наступного входу."
        )
    } else {
        format!(
            "Switch to {prof_title} (idle shell ~{mb} MB PSS{target_str}). The current choices are backed up first; “Undo profile” goes back to exactly them. Takes effect at the next login."
        )
    }
}

pub fn format_profile_target(t: u64, met: bool) -> String {
    if is_uk() {
        format!("; ціль до {t} МБ: {}", if met { "досягнуто" } else { "не досягнуто" })
    } else {
        format!("; target under {t} MB: {}", if met { "met" } else { "not met" })
    }
}

pub fn format_profile_undo_desc(prof_title: &str, tm: &str, n_changes: usize) -> String {
    if is_uk() {
        format!(
            "Повернутися до налаштувань до «{prof_title}» ({tm}): {n_changes} {}.",
            plural_changes(n_changes)
        )
    } else {
        format!("Back to the choices from before {prof_title} ({tm}): {n_changes} change(s).")
    }
}
