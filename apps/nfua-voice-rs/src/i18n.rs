//! Internationalization adapter for `nfua-voice-rs`, delegating to `nfua_common_rs::i18n`
//! with complete Ukrainian (`uk`) fallbacks for UI, HUD pill, and desktop notifications.
//! Internal parser grammars, daemon wire commands, CLI flags, voice.log records, and `--json`
//! schemas stay canonical.

use crate::osd::PillState;
use nfua_common_rs::i18n;

pub fn reload() -> String {
    i18n::reload_active_locale()
}

pub fn locale() -> &'static str {
    i18n::current_locale()
}

pub fn is_uk() -> bool {
    locale() == "uk"
}

pub fn tr(en: &'static str) -> &'static str {
    let cat = i18n::tr(en);
    if cat != en || !is_uk() {
        return cat;
    }
    uk_fallback(en).unwrap_or(en)
}

fn uk_fallback(en: &str) -> Option<&'static str> {
    Some(match en {
        "Voice Commands" => "Голосові команди",
        "What you can say" => "Що можна сказати",
        "Recent commands" => "Останні команди",
        "Your names" => "Ваші імена",
        "the Voice Commands key" => "клавіша голосових команд",
        "No commands yet." => "Команд ще немає.",
        "Run again" => "Запустити знову",
        "Say a name of your own for an app, a site (url:https://...) or a folder (folder:~/Path)." => {
            "Скажіть власну назву для програми, сайту (url:https://...) або теки (folder:~/Path)."
        }
        "Remove" => "Вилучити",
        "spoken name" => "голосова назва",
        "Say it" => "Вимовити",
        "desktop-id | url:... | folder:..." => "desktop-id | url:... | folder:...",
        "Add" => "Додати",
        "Saved" => "Збережено",
        "Use `nfua-voice --listen-once --for name` to dictate a spoken name" => {
            "Виконайте `nfua-voice --listen-once --for name`, щоб продиктувати голосову назву"
        }

        // Parse cheat sheet group headings (`parse::HELP`)
        "Apps" => "Програми",
        "Open windows and desktops" => "Відкриті вікна та робочі столи",
        "Sound" => "Звук",
        "Screen" => "Екран",
        "Media" => "Медіа",
        "Web and files" => "Веб і файли",
        "Typing and settings" => "Введення тексту та параметри",
        "Clock" => "Годинник",
        "Other" => "Інше",

        // OSD defaults and proof-sheet samples
        "Listening…  say a command  (Menu: done)" => {
            "Слухаю…  промовте команду  (Menu: готово)"
        }
        "Working…" => "Обробка…",
        "\"Open Paint\"  Opening Paint" => "«Відкрити Paint»  Відкриваю Paint",
        "\"Close Notepad\"  Notepad isn't open" => {
            "«Закрити Блокнот»  Блокнот не відкрито"
        }
        "\"Next trek\"  Did you mean \"Next track\"? Press Menu to run it" => {
            "«Наступний трак»  Можливо, «Наступний трек»? Натисніть Menu, щоб виконати"
        }

        // Daemon / executor outcomes rendered on OSD / history rows / notifications
        "Timer" => "Таймер",
        "Reminder" => "Нагадування",
        "Cancelled" => "Скасовано",
        "Didn't hear a command" => "Команду не почуто",
        "Didn't catch a command" => "Не вдалося розпізнати команду",
        "Not a command" => "Не є командою",
        "No window is active" => "Немає активного вікна",
        "No timer is running" => "Жоден таймер не запущено",
        "No media player is running" => "Жоден медіапрогравач не запущено",
        "Could not read the volume" => "Не вдалося отримати рівень гучності",
        "Could not set the timer" => "Не вдалося задати таймер",
        "The Clock is not installed" => "Програму «Годинник» не встановлено",
        "The Notification Center did not answer" => "Центр сповіщень не відповів",
        "The desktops did not answer" => "Робочі столи не відповіли",
        "Task View did not answer" => "Подання завдань не відповіло",
        "Game Mode did not answer" => "Ігровий режим не відповів",
        "Could not type the text" => "Не вдалося ввести текст",
        "This PC has no brightness control" => "На цьому ПК немає керування яскравістю",
        "Could not change the brightness" => "Не вдалося змінити яскравість",
        "There is only one keyboard layout" => "Доступна лише одна розкладка клавіатури",
        "Nothing to open" => "Немає що відкривати",
        _ => return None,
    })
}

pub fn or_join(items: &[String]) -> String {
    if is_uk() {
        items.join(" або ")
    } else {
        items.join(" or ")
    }
}

pub fn intro_keys_line(press: &str) -> String {
    if is_uk() {
        format!(
            "Натисніть {press}, промовте одну з цих команд і зупиніться. Натисніть ще раз, щоб завершити миттєво."
        )
    } else {
        format!("Press {press}, say one of these, stop talking. Press it again to end at once.")
    }
}

pub fn help_group(group: &'static str) -> &'static str {
    tr(group)
}

pub fn pill_default_text(state: PillState) -> &'static str {
    let raw = state.default_text();
    if raw.is_empty() {
        ""
    } else {
        tr(raw)
    }
}

pub fn timer_up_body(human: &str) -> String {
    if is_uk() {
        format!("{human} минуло")
    } else {
        format!("{human} are up")
    }
}

pub fn osd_error_line(err: &str) -> String {
    if is_uk() {
        format!("Помилка: {err}")
    } else {
        format!("Error: {err}")
    }
}

pub fn osd_heard_name(name: &str) -> String {
    if is_uk() {
        format!("Почуто «{name}»")
    } else {
        format!("Heard \"{name}\"")
    }
}

pub fn translate_action_error(err: &str) -> String {
    if !is_uk() {
        return err.to_string();
    }
    match err {
        "add_alias wants NAME=TARGET" => "Дія add_alias очікує НАЗВА=ЦІЛЬ".to_string(),
        "add_alias wants NAME=TARGET (one line, no #)" => {
            "Дія add_alias очікує НАЗВА=ЦІЛЬ (один рядок, без #)".to_string()
        }
        "remove_alias wants the NAME" => "Дія remove_alias очікує НАЗВУ".to_string(),
        other => {
            if let Some(rest) = other.strip_prefix("no spoken name ") {
                format!("Немає голосової назви {rest}")
            } else if other.contains("never changes your spoken names") {
                "Сеанс автоматизації або тест ніколи не змінює ваші голосові назви".to_string()
            } else if let Some(rest) = other.strip_prefix("unknown action ") {
                format!("Невідома дія {rest}")
            } else {
                other.to_string()
            }
        }
    }
}

fn translate_outcome_phrase(say: &str) -> String {
    let cat = i18n::tr_dyn(say);
    if cat != say {
        return cat.into_owned();
    }
    if !is_uk() {
        return say.to_string();
    }
    if let Some(uk) = uk_fallback(say) {
        return uk.to_string();
    }
    if let Some(rest) = say.strip_prefix("Opening ") {
        return format!("Відкриваю {rest}");
    }
    if let Some(rest) = say.strip_prefix("Closing ") {
        return format!("Закриваю {rest}");
    }
    if let Some(rest) = say.strip_prefix("Minimizing ") {
        return format!("Згортаю {rest}");
    }
    if let Some(rest) = say.strip_prefix("Could not start ") {
        return format!("Не вдалося запустити {rest}");
    }
    if let Some(rest) = say.strip_prefix("Could not open ") {
        return format!("Не вдалося відкрити {rest}");
    }
    if let Some(rest) = say.strip_prefix("Error: ") {
        return format!("Помилка: {}", translate_outcome_phrase(rest));
    }
    if let Some(rest) = say.strip_prefix("Heard \"") {
        if let Some(name) = rest.strip_suffix('"') {
            return format!("Почуто «{name}»");
        }
    }
    if let Some(rest) = say.strip_prefix("Did you mean \"") {
        if let Some(sug) = rest.strip_suffix("\"? Press Menu to run it") {
            return format!("Можливо, «{sug}»? Натисніть Menu, щоб виконати");
        }
    }
    if let Some(app) = say.strip_suffix(" isn't open") {
        return format!("{app} не відкрито");
    }
    if let Some(app) = say.strip_suffix(" is gone") {
        return format!("Програму {app} не знайдено");
    }
    if let Some(app) = say.strip_suffix(" is not playing any sound") {
        return format!("{app} зараз не відтворює звук");
    }
    if let Some(rest) = say.strip_prefix("Volume ") {
        if let Some((pct, old)) = rest.split_once(" (was ") {
            if let Some(old_pct) = old.strip_suffix(')') {
                return format!("Гучність {pct} (було {old_pct})");
            }
        }
        return format!("Гучність {rest}");
    }
    say.to_string()
}

pub fn translate_osd_label(raw: &str) -> String {
    let cat = i18n::tr_dyn(raw);
    if cat != raw {
        return cat.into_owned();
    }
    if !is_uk() {
        return raw.to_string();
    }
    if let Some(uk) = uk_fallback(raw) {
        return uk.to_string();
    }
    if let Some(inner) = raw.strip_prefix('"') {
        if let Some((spoken, outcome)) = inner.split_once("\"  ") {
            let tr_out = translate_outcome_phrase(outcome);
            return format!("«{spoken}»  {tr_out}");
        }
    }
    translate_outcome_phrase(raw)
}
