//! i18n helpers for `nfua-regedit-rs`: delegates first to `nfua_common_rs::i18n`
//! (13,245 catalog phrases across Ukrainian + 11 global languages) and supplies
//! complete Ukrainian (`"uk"`) fallbacks, plurals, and UI-boundary adapters for
//! dynamic guard/store/validation texts without altering backend or CLI schemas.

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
        // ---- Common buttons & statuses ----
        "OK" => "ОК",
        "Cancel" => "Скасувати",
        "Close" => "Закрити",
        "Yes" => "Так",
        "No" => "Ні",
        "Save" => "Зберегти",
        "Open" => "Відкрити",
        "Import" => "Імпортувати",
        "Export key first..." => "Спочатку експортувати розділ...",
        "Export first..." => "Спочатку експортувати...",

        // ---- Window & structural UI ----
        "Registry Editor" => "Редактор реєстру",
        "Computer" => "Комп'ютер",
        "(Default)" => "(За замовчуванням)",
        "(value not set)" => "(значення не задано)",
        "Read-only" => "Лише читання",
        "read-only" => "лише читання",
        "Name" => "Ім'я",
        "Type" => "Тип",
        "Data" => "Дані",
        "NFUA OS Desktop Shell" => "Стільниця NFUA OS",

        // ---- Menubar & menus ----
        "File" => "Файл",
        "Edit" => "Редагування",
        "View" => "Вигляд",
        "Favorites" => "Уподобання",
        "Help" => "Довідка",
        "Import..." => "Імпорт...",
        "Export..." => "Експорт...",
        "Load Hive..." => "Завантажити кущ...",
        "Unload Hive..." => "Вивантажити кущ...",
        "Connect Network Registry..." => "Підключити мережевий реєстр...",
        "Disconnect Network Registry..." => "Відключити мережевий реєстр...",
        "Print..." => "Друк...",
        "Exit" => "Вихід",
        "Modify..." => "Змінити...",
        "Modify Binary Data..." => "Змінити двійкові дані...",
        "New" => "Створити",
        "Key" => "Розділ",
        "Permissions..." => "Дозволи...",
        "Delete" => "Видалити",
        "Rename" => "Перейменувати",
        "Copy Key Name" => "Копіювати ім'я розділу",
        "Find..." => "Знайти...",
        "Find Next" => "Знайти далі",
        "Undo Last Change" => "Скасувати останню зміну",
        "Changes..." => "Зміни...",
        "Status Bar" => "Рядок стану",
        "Split" => "Розділити",
        "Address Bar" => "Рядок адреси",
        "Refresh" => "Оновити",
        "Add to Favorites..." => "Додати до уподобань...",
        "Remove Favorite..." => "Видалити з уподобань...",
        "Help Topics" => "Теми довідки",
        "About Registry Editor" => "Про Редактор реєстру",
        "Collapse" => "Згорнути",
        "Expand" => "Розгорнути",
        "Export" => "Експорт",

        // ---- Value kinds (NEW_KINDS) ----
        "String Value" => "Рядковий параметр",
        "Binary Value" => "Двійковий параметр",
        "DWORD (32-bit) Value" => "Параметр DWORD (32-розрядний)",
        "QWORD (64-bit) Value" => "Параметр QWORD (64-розрядний)",
        "Multi-String Value" => "Багаторядковий параметр",
        "Expandable String Value" => "Розширюваний рядковий параметр",
        "Boolean Value (0 / 1)" => "Логічне значення (0 / 1)",

        // ---- Dialogs ----
        "WARNING: this is a protected setting of this PC" => {
            "УВАГА: це захищене налаштування цього ПК"
        }
        "To go on, type " => "Щоб продовжити, введіть ",
        " below:" => " нижче:",
        "Edit String" => "Редагування рядка",
        "Edit DWORD (32-bit) Value" => "Редагування параметра DWORD (32 біт)",
        "Edit QWORD (64-bit) Value" => "Редагування параметра QWORD (64 біт)",
        "Edit Multi-String" => "Редагування багаторядкового параметра",
        "Value name:" => "Ім'я параметра:",
        "Value data:" => "Значення:",
        "Base" => "Система числення",
        "Hexadecimal" => "Шістнадцяткова",
        "Decimal" => "Десяткова",
        "This is a boolean: 1 = true, 0 = false." => "Це логічне значення: 1 = true, 0 = false.",
        "This value is a boolean: type 1 (true) or 0 (false)." => {
            "Це логічне значення: введіть 1 (true) або 0 (false)."
        }

        // Find dialog
        "Find" => "Пошук",
        "Find what:" => "Що шукати:",
        "Look at" => "Шукати в",
        "Keys" => "Розділах",
        "Values" => "Параметрах",
        "Match whole string only" => "Лише цілий рядок",

        // Favorites / Prompt / Export / Import
        "Add to Favorites" => "Додати до уподобань",
        "Favorite name:" => "Ім'я уподобання:",
        "Remove Favorites" => "Видалення уподобань",
        "Select Favorite(s):" => "Виберіть уподобання:",
        "Export Registry File" => "Експорт файлу реєстру",
        "Export to file:" => "Експортувати у файл:",
        "Import Registry File" => "Імпорт файлу реєстру",
        "Import from file:" => "Імпортувати з файлу:",

        // Changes dialog
        "Changes" => "Зміни",
        "Time" => "Час",
        "Change" => "Зміна",
        "Note" => "Примітка",
        "Old" => "Було",
        "(none)" => "(немає)",
        "rolled back" => "відкочено",
        "partial" => "частково",
        "failed" => "помилка",
        "Undo last change" => "Скасувати останню зміну",
        "Every change made with the Registry Editor, newest first. The old value was saved before each change; Undo puts back the newest change that is not undone yet." => {
            "Усі зміни, зроблені в Редакторі реєстру, спочатку найновіші. Попереднє значення збережено перед кожною зміною; «Скасувати» повертає найновішу нескасовану зміну."
        }
        "Not finished" => "Не завершено",
        "not finished" => "не завершено",
        "undone" => "скасовано",
        "key" => "розділ",
        "Undo puts back the newest change that is not undone yet." => {
            "Скасування повертає найновішу нескасовану зміну."
        }
        "The old value goes to the undo journal first (Edit > Undo Last Change)." => {
            "Старе значення спершу зберігається в журналі скасування (Редагування > Скасувати останню зміну)."
        }
        "(delete)" => "(видалити)",
        "PROTECTED (red warning)" => "ЗАХИЩЕНО (червоне попередження)",

        // Dialog titles & fixed bodies in lib.rs
        "Edit Value" => "Змінити параметр",
        "New Key" => "Створити розділ",
        "New Value" => "Створити параметр",
        "Rename Value" => "Перейменувати параметр",
        "Error Renaming Value" => "Помилка перейменування параметра",
        "Rename Key" => "Перейменувати розділ",
        "Error Renaming Key" => "Помилка перейменування розділу",
        "Confirm Value Delete" => "Підтвердження видалення параметра",
        "Error Deleting Values" => "Помилка видалення параметрів",
        "Confirm Key Delete" => "Підтвердження видалення розділу",
        "Error Deleting Key" => "Помилка видалення розділу",
        "Settings stores have no default value of a key: (Default) cannot be set here." => {
            "Сховища налаштувань не мають стандартного значення розділу: параметр (За замовчуванням) тут не задається."
        }
        "The shell apps define their own options: new values cannot be added, only changed (each through the app's --set)." => {
            "Програми оболонки самі визначають свої параметри: нові параметри додавати не можна, їх можна лише змінювати (через --set програми)."
        }
        "This key is part of the registry's own layout and cannot be renamed." => {
            "Цей розділ є частиною самої структури реєстру і не може бути перейменований."
        }
        "This key is part of the registry's own layout and cannot be deleted." => {
            "Цей розділ є частиною самої структури реєстру і не може бути видалений."
        }
        "Are you sure you want to permanently delete this key and all of its subkeys?" => {
            "Ви впевнені, що хочете остаточно видалити цей розділ та всі його підрозділи?"
        }
        "Export saves the key to a file first; File > Import puts it back." => {
            "Експорт спершу зберігає розділ у файл; «Файл > Імпорт» повертає його назад."
        }
        "Finished searching through the registry." => "Пошук у реєстрі завершено.",
        "There is no change to undo." => "Немає змін для скасування.",
        "The file changes careful keys: are you sure?" => {
            "Файл змінює важливі розділи: ви впевнені?"
        }

        // Store & session notes
        "NFUA OS settings file" => "Файл налаштувань NFUA OS",
        "NFUA OS system defaults" => "Системні типові налаштування NFUA OS",
        "dconf user database" => "База даних користувача dconf",
        "dconf system databases" => "Системні бази даних dconf",
        "the app's own options, changed through its --set" => {
            "власні параметри програми, змінюються через її --set"
        }
        "Started read-only (NFUA_REGEDIT_READONLY)." => {
            "Запущено в режимі лише читання (NFUA_REGEDIT_READONLY)."
        }
        "Started from an automated session on the real desktop: read-only. An automation session never edits real settings; changes are the user's own." => {
            "Запущено з автоматизованої сесії на реальній стільниці: лише читання. Сесія автоматизації не змінює реальні налаштування; зміни робить лише користувач."
        }
        "HKEY_LOCAL_MACHINE holds the system-wide defaults: read-only (they would need root, which the Registry Editor never uses)." => {
            "HKEY_LOCAL_MACHINE містить загальносистемні типові значення: лише читання (для запису потрібні права root, яких Редактор реєстру ніколи не використовує)."
        }
        "This key is part of the registry's own layout; open one of the keys below it." => {
            "Цей розділ є частиною структури реєстру; відкрийте один із підрозділів нижче."
        }
        "This part of the registry is read-only." => "Ця частина реєстру відкрита лише для читання.",
        "HKEY_LOCAL_MACHINE\\SOFTWARE\\dconf shows the system databases in /etc/dconf/db: read-only (root)." => {
            "HKEY_LOCAL_MACHINE\\SOFTWARE\\dconf показує системні бази даних у /etc/dconf/db: лише читання (root)."
        }

        // About dialog
        "Browse and edit desktop settings stores in a unified key and value tree." => {
            "Перегляд і редагування сховищ налаштувань стільниці у єдиному дереві розділів і параметрів."
        }
        "Edit NFUA OS settings files, dconf user keys, and live app options under HKEY_CURRENT_USER." => {
            "Редагуйте файли налаштувань NFUA OS, ключі користувача dconf і поточні параметри програм у HKEY_CURRENT_USER."
        }
        "View package defaults under HKEY_LOCAL_MACHINE (read-only)." => {
            "Переглядайте типові налаштування пакунків у HKEY_LOCAL_MACHINE (лише читання)."
        }
        "Import and export .reg files, save Favorites, and search keys, values, or data." => {
            "Імпортуйте та експортуйте .reg-файли, зберігайте уподобання та шукайте розділи, параметри або дані."
        }
        "Saves changes to an undo journal first (Edit > Changes) and warns before modifying protected keys." => {
            "Спочатку зберігає зміни в журналі скасування (Редагування > Зміни) та попереджає перед зміною захищених розділів."
        }
        "Find keys, values, or data" => "Знайти розділи, параметри або дані",
        "Find next match" => "Знайти наступний збіг",
        "Rename selected key or value" => "Перейменувати вибраний розділ або параметр",
        "Delete selected key or value" => "Видалити вибраний розділ або параметр",
        "Refresh tree and values" => "Оновити дерево та параметри",

        _ => key,
    }
}

pub fn tr_col_new() -> &'static str {
    if is_uk() {
        "Стало"
    } else {
        tr("New")
    }
}

pub fn plural_more(n: usize) -> String {
    if is_uk() {
        format!("+ще {n}")
    } else {
        format!("+{n} more")
    }
}

pub fn format_confirm_prompt(word: &str) -> (&'static str, &'static str) {
    if is_uk() {
        ("Щоб продовжити, введіть ", " нижче:")
    } else {
        let _ = word;
        ("To go on, type ", " below:")
    }
}

pub fn format_change_break_pc(what: &str) -> String {
    if is_uk() {
        format!("Зміна «{what}» може порушити налаштування цього ПК. Ви впевнені, що хочете продовжити?")
    } else {
        format!("Changing {what} can break this PC's setup. Are you sure you want to change it?")
    }
}

pub fn format_protected_refuse(what: &str) -> String {
    if is_uk() {
        format!("«{what}» захищено: Редактор реєстру не змінює цей параметр.")
    } else {
        format!("{what} is protected: the Registry Editor does not change it.")
    }
}

pub fn format_warn_sure(what: &str) -> String {
    if is_uk() {
        format!("«{what}»: ви впевнені, що хочете змінити це?")
    } else {
        format!("{what}: are you sure you want to change it?")
    }
}

pub fn format_change_not_made(err: &str) -> String {
    let e = tr_dyn_or(err);
    if is_uk() {
        format!("Зміну не внесено: {e}")
    } else {
        format!("The change was not made: {e}")
    }
}

pub fn format_value_missing(name: &str) -> String {
    if is_uk() {
        format!("Параметр {name} більше не існує (Вигляд > Оновити).")
    } else {
        format!("The value {name} no longer exists (View > Refresh).")
    }
}

pub fn format_cannot_edit_here(name: &str, tooltip: &str) -> String {
    let tip = tr_dyn_or(tooltip);
    if is_uk() {
        format!("{name} не можна редагувати тут: {tip}")
    } else {
        format!("{name} cannot be edited here: {tip}")
    }
}

pub fn format_saved_via_app_set(app: &str) -> String {
    if is_uk() {
        format!("Зберігається через власний параметр --set програми {app}, яка перевіряє значення.")
    } else {
        format!("Saved through {app}'s own --set, which checks the value.")
    }
}

pub fn format_adding_value_break(key_name: &str) -> String {
    if is_uk() {
        format!("Додавання параметра в «{key_name}» може порушити налаштування цього ПК. Ви впевнені?")
    } else {
        format!("Adding a value in {key_name} can break this PC's setup. Are you sure?")
    }
}

pub fn format_incomplete_undo(id: u64, what: &str) -> String {
    let w = change_what_tr(what);
    if is_uk() {
        format!("Не вдається скасувати ранішу зміну, оскільки зміна #{id} ({w}) не завершилася чисто.")
    } else {
        format!("Cannot undo an earlier change because change #{id} ({w}) did not finish cleanly.")
    }
}

pub fn format_undo_question(what: &str, target: &str, time: &str) -> String {
    let w = change_what_tr(what);
    if is_uk() {
        format!("Скасувати «{w}» для {target} ({time})?")
    } else {
        format!("Undo \"{w}\" of {target} ({time})?")
    }
}

pub fn format_undo_protected_suffix(text: &str) -> String {
    if is_uk() {
        format!("{text} Це змінює захищене налаштування.")
    } else {
        format!("{text} It changes a protected setting.")
    }
}

pub fn format_cannot_export(dest: &str, err: &str) -> String {
    let e = tr_dyn_or(err);
    if is_uk() {
        format!("Не вдається експортувати до {dest}: {e}")
    } else {
        format!("Cannot export to {dest}: {e}")
    }
}

pub fn format_cannot_import_err(src: &str, err: &str) -> String {
    let e = tr_dyn_or(err);
    if is_uk() {
        format!("Не вдається імпортувати {src}: {e}")
    } else {
        format!("Cannot import {src}: {e}")
    }
}

pub fn format_import_has_errors(src: &str) -> String {
    if is_uk() {
        format!("Не вдається імпортувати {src}: файл містить помилки.")
    } else {
        format!("Cannot import {src}: the file has errors.")
    }
}

pub fn format_import_nothing_new(src: &str) -> String {
    if is_uk() {
        format!("{src} не містить змін щодо реєстру: нічого імпортувати.")
    } else {
        format!("{src} holds nothing that differs from the registry: nothing to import.")
    }
}

pub fn format_import_all_readonly(src: &str) -> String {
    if is_uk() {
        format!("Не вдається імпортувати {src}: усі змінювані ним розділи доступні лише для читання. Нічого не записано.")
    } else {
        format!("Cannot import {src}: every key it changes is read-only here. Nothing was written.")
    }
}

pub fn format_import_nothing_written(src: &str) -> String {
    if is_uk() {
        format!("Не вдається імпортувати {src}: до реєстру нічого не записано.")
    } else {
        format!("Cannot import {src}: nothing was written to the registry.")
    }
}

pub fn format_import_success(src: &str) -> String {
    if is_uk() {
        format!("Розділи та параметри з {src} успішно додано до реєстру.")
    } else {
        format!("Keys and values contained in {src} have been successfully added to the registry.")
    }
}

fn tr_static_probe(s: &str) -> &'static str {
    match s {
        "OK" => tr("OK"),
        "Cancel" => tr("Cancel"),
        "Close" => tr("Close"),
        "Yes" => tr("Yes"),
        "No" => tr("No"),
        "Save" => tr("Save"),
        "Open" => tr("Open"),
        "Import" => tr("Import"),
        "Read-only" => tr("Read-only"),
        "read-only" => tr("read-only"),
        "Computer" => tr("Computer"),
        "(Default)" => tr("(Default)"),
        "(value not set)" => tr("(value not set)"),
        "NFUA OS settings file" => tr("NFUA OS settings file"),
        "NFUA OS system defaults" => tr("NFUA OS system defaults"),
        "dconf user database" => tr("dconf user database"),
        "dconf system databases" => tr("dconf system databases"),
        "the app's own options, changed through its --set" => {
            tr("the app's own options, changed through its --set")
        }
        "Started read-only (NFUA_REGEDIT_READONLY)." => {
            tr("Started read-only (NFUA_REGEDIT_READONLY).")
        }
        "Started from an automated session on the real desktop: read-only. An automation session never edits real settings; changes are the user's own." => {
            tr("Started from an automated session on the real desktop: read-only. An automation session never edits real settings; changes are the user's own.")
        }
        "HKEY_LOCAL_MACHINE holds the system-wide defaults: read-only (they would need root, which the Registry Editor never uses)." => {
            tr("HKEY_LOCAL_MACHINE holds the system-wide defaults: read-only (they would need root, which the Registry Editor never uses).")
        }
        "This key is part of the registry's own layout; open one of the keys below it." => {
            tr("This key is part of the registry's own layout; open one of the keys below it.")
        }
        "This part of the registry is read-only." => tr("This part of the registry is read-only."),
        "HKEY_LOCAL_MACHINE\\SOFTWARE\\dconf shows the system databases in /etc/dconf/db: read-only (root)." => {
            tr("HKEY_LOCAL_MACHINE\\SOFTWARE\\dconf shows the system databases in /etc/dconf/db: read-only (root).")
        }
        _ => "",
    }
}

pub fn tr_dyn_or(s: &str) -> Cow<'_, str> {
    let cat = nfua_common_rs::i18n::tr_dyn(s);
    if cat.as_ref() != s {
        return cat;
    }
    let probed = tr_static_probe(s);
    if !probed.is_empty() {
        return Cow::Borrowed(probed);
    }
    if !is_uk() {
        return Cow::Borrowed(s);
    }
    if let Some(t) = translate_dynamic_uk(s) {
        return Cow::Owned(t);
    }
    Cow::Borrowed(s)
}

pub fn guard_reason_uk(s: &str) -> &'static str {
    match s {
        "The window manager's compositor is off by default in this shell: turned on here it starts at once and at every log-in (frame pacing and input lag in games and video players change)." => {
            "Композитор віконного менеджера у цій оболонці типово вимкнений: після ввімкнення тут він запускатиметься одразу й при кожному вході (зміниться синхронізація кадрів і затримка введення в іграх і відеоплеєрах)."
        }
        "The window manager reads this file at every start: a value it cannot use leaves windows without frames, focus or snapping until it is fixed." => {
            "Віконний менеджер зчитує цей файл при кожному запуску: некоректне значення залишить вікна без рамок, фокусу або прилипання до виправлення."
        }
        "The session starts this window manager at every log-in: a wrong name means no window frames after the next log-in." => {
            "Сесія запускає цей віконний менеджер при кожному вході: неправильна назва означає відсутність рамок вікон після наступного входу."
        }
        "The session starts these services at every log-in (taskbar, desktop, notifications): a wrong list leaves the desktop half started after the next log-in." => {
            "Сесія запускає ці служби при кожному вході (панель завдань, стільниця, сповіщення): неправильний список залишить стільницю запущеною лише частково."
        }
        "Monitor modes, refresh rates and placement: a mode the screen cannot show leaves it black." => {
            "Режими монітора, частота оновлення та розташування: режим, який екран не підтримує, залишить його чорним."
        }
        "The screen scale is set in more than one place that must agree; the shell's apps and the window frames are drawn for it." => {
            "Масштаб екрана задається у кількох місцях, які мають збігатися; під нього малюються програми оболонки та рамки вікон."
        }
        "The font DPI belongs to the screen scale: changing it alone makes text a different size from everything else." => {
            "DPI шрифтів пов'язаний із масштабом екрана: зміна лише його зробить розмір тексту неузгодженим з усім іншим."
        }
        "GTK 4 / libadwaita apps take the screen scale from here; it must agree with the session's scale." => {
            "Програми GTK 4 / libadwaita беруть масштаб екрана звідси; він має збігатися з масштабом сесії."
        }
        "Text scale of GTK 4 apps, part of the screen scale." => {
            "Масштаб тексту програм GTK 4, частина загального масштабу екрана."
        }
        "Power Options decide what the power button does, sleep and screen blanking: a wrong value can power the computer off at a touch or never blank the screen." => {
            "Параметри живлення визначають дію кнопки живлення, сон і гасіння екрана: неправильне значення може вимкнути ПК одним дотиком або ніколи не гасити екран."
        }
        "Keyboard shortcuts are kept by the shell's keyboard shortcut tool (nfua-keybinder), which writes these files; a change made only here can be lost or undone when it writes them again." => {
            "Комбінації клавіш зберігаються інструментом оболонки (nfua-keybinder), який перезаписує ці файли; зміна лише тут може загубитися при наступному записі."
        }
        "The session's global hotkeys: a wrong entry can take a key away from every app." => {
            "Глобальні гарячі клавіші сесії: неправильний запис може перехопити клавішу в усіх програм."
        }
        "Key repeat delay and rate: extreme values make the keyboard unusable until they are changed back." => {
            "Затримка та швидкість повтору клавіш: крайні значення роблять клавіатуру непридатною для використання, доки їх не повернуть назад."
        }
        "The XKB options decide how the keyboard layout is switched and what extra keys do." => {
            "Параметри XKB визначають спосіб перемикання розкладки клавіатури та дію додаткових клавіш."
        }
        "The lock screen guards the session: a wrong value can keep it from locking, or lock at once." => {
            "Екран блокування захищає сесію: неправильне значення може завадити блокуванню або блокувати одразу."
        }
        "Window manager data (remembered window spots and the like)." => {
            "Дані віконного менеджера (запам'ятовані позиції вікон тощо)."
        }
        "Session settings decide the look the session starts with (themes, cursor, fonts) and what starts at log-in." => {
            "Налаштування сесії визначають початковий вигляд (теми, курсор, шрифти) і те, що запускається при вході."
        }
        "The window frames are the shell's own theme (nfua-frames)." => {
            "Рамки вікон — власна тема оболонки (nfua-frames)."
        }
        "The shell-wide theme (dark / light, accent colour) all apps follow." => {
            "Загальнооболонкова тема (темна / світла, колір акценту), якої дотримуються всі програми."
        }
        "The UI fonts are chosen by the shell's font roles and the font smoothing switch." => {
            "Шрифти інтерфейсу визначаються ролями шрифтів оболонки та перемикачем згладжування."
        }
        "The UI fonts are chosen by the shell's font roles." => {
            "Шрифти інтерфейсу визначаються ролями шрифтів оболонки."
        }
        "The taskbar's layout and buttons." => "Макет і кнопки панелі завдань.",
        "Settings app data (display modes, storage, window spots)." => {
            "Дані програми «Параметри» (режими екрана, сховище, позиції вікон)."
        }
        "The UI font is chosen by the shell's font roles." => {
            "Шрифт інтерфейсу визначається ролями шрифтів оболонки."
        }
        "The UI fonts are chosen on purpose." => "Шрифти інтерфейсу підібрано навмисно.",
        _ => "",
    }
}

fn guard_tool_uk(s: &str) -> &'static str {
    match s {
        "Settings > System > Display (the compositor switch)." => {
            "Параметри > Система > Дисплей (перемикач композитора)."
        }
        "Settings > Personalization and Settings > System > Multitasking." => {
            "Параметри > Персоналізація та Параметри > Система > Багатозадачність."
        }
        "Settings > System (session)." => "Параметри > Система (сесія).",
        "Startup apps (nfua-startup) for programs started at log-in." => {
            "Програми автозавантаження (nfua-startup) для програм, що запускаються під час входу."
        }
        "Settings > System > Display (nfua-settings display), which keeps the old mode if you do not confirm." => {
            "Параметри > Система > Дисплей (nfua-settings display), який повертає попередній режим без підтвердження."
        }
        "Settings > System > Display." => "Параметри > Система > Дисплей.",
        "Power Options (nfua-power)." => "Параметри живлення (nfua-power).",
        "Settings > Keyboard shortcuts (nfua-keybinder)." => {
            "Параметри > Комбінації клавіш (nfua-keybinder)."
        }
        "Settings > Devices > Keyboard." => "Параметри > Пристрої > Клавіатура.",
        "Settings > Time & Language > Keyboard." => "Параметри > Час і мова > Клавіатура.",
        "Settings > Accounts > Sign-in options." => "Параметри > Облікові записи > Варіанти входу.",
        "Settings > Personalization." => "Параметри > Персоналізація.",
        "Settings > Personalization > Window frames." => "Параметри > Персоналізація > Рамки вікон.",
        "Settings > Personalization > Colours." => "Параметри > Персоналізація > Кольори.",
        "Settings > Fonts." => "Параметри > Шрифти.",
        "Settings > Personalization > Taskbar." => "Параметри > Персоналізація > Панель завдань.",
        "Settings." => "Параметри.",
        _ => "",
    }
}

pub fn rule_text_tr(rule: &crate::guards::Rule) -> String {
    if !is_uk() {
        return rule.text();
    }
    let r = guard_reason_uk(rule.reason);
    let reason = if r.is_empty() { rule.reason } else { r };
    if rule.tool.is_empty() {
        reason.to_string()
    } else {
        let t = guard_tool_uk(rule.tool);
        let tool = if t.is_empty() { rule.tool } else { t };
        format!("{reason}\n\nВикористовуйте замість цього: {tool}")
    }
}

pub fn guard_reason_short_uk(reason: &str, max_chars: usize) -> String {
    let text = if is_uk() {
        let uk = guard_reason_uk(reason);
        if uk.is_empty() { reason } else { uk }
    } else {
        reason
    };
    text.chars().take(max_chars).collect()
}

pub fn format_import_preview_note_careful(reason: &str) -> String {
    let short = guard_reason_short_uk(reason, 60);
    if is_uk() {
        format!("обережно: {short}")
    } else {
        format!("careful: {short}")
    }
}

pub fn change_what_tr(what: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(what);
    }
    match what {
        "Modify" => Cow::Borrowed("Зміна"),
        "New value" | "New Value" => Cow::Borrowed("Новий параметр"),
        "Rename value" => Cow::Borrowed("Перейменування параметра"),
        "Rename key" => Cow::Borrowed("Перейменування розділу"),
        "Delete value" => Cow::Borrowed("Видалення параметра"),
        "Delete key" => Cow::Borrowed("Видалення розділу"),
        _ => {
            if let Some(rest) = what.strip_prefix("Import ") {
                Cow::Owned(format!("Імпорт {rest}"))
            } else {
                Cow::Borrowed(what)
            }
        }
    }
}

pub fn address_display_text(raw: &str) -> Cow<'_, str> {
    let comp = tr("Computer");
    if comp == "Computer" {
        return Cow::Borrowed(raw);
    }
    if raw == "Computer" {
        return Cow::Borrowed(comp);
    }
    if let Some(rest) = raw.strip_prefix("Computer\\") {
        return Cow::Owned(format!("{comp}\\{rest}"));
    }
    Cow::Borrowed(raw)
}

pub fn status_display(raw: &str) -> Cow<'_, str> {
    if !is_uk() && tr("Computer") == "Computer" {
        return Cow::Borrowed(raw);
    }
    if let Some((base, rhs)) = raw.split_once("   \u{2014}  ") {
        let base_tr = address_display_text(base);
        let parts: Vec<String> = rhs
            .split("; ")
            .map(|p| tr_dyn_or(p).into_owned())
            .collect();
        Cow::Owned(format!("{base_tr}   \u{2014}  {}", parts.join("; ")))
    } else {
        address_display_text(raw)
    }
}

pub fn plural_protected_settings(n: usize) -> &'static str {
    if is_uk() {
        uk_plural(
            n,
            "захищене налаштування",
            "захищених налаштування",
            "захищених налаштувань",
        )
    } else if n == 1 {
        "protected setting"
    } else {
        "protected settings"
    }
}

pub fn format_import_intro(filename: &str, count: usize) -> String {
    if is_uk() {
        let word = uk_plural(count, "параметр", "параметри", "параметрів");
        format!(
            "{filename} змінює {count} {word}. Нічого ще не записано; старі значення спочатку потраплять у журнал скасування."
        )
    } else {
        format!(
            "{filename} changes {count} value{}. Nothing has been written yet; the old values go to the undo journal first.",
            if count == 1 { "" } else { "s" }
        )
    }
}

pub fn format_undo_detail(n: usize, changed_count: usize) -> String {
    if is_uk() {
        let word = uk_plural(n, "параметр", "параметри", "параметрів");
        let verb = uk_plural(n, "повернеться", "повернуться", "повернуться");
        let mut s = format!("{n} {word} {verb} до попереднього стану.");
        if changed_count > 0 {
            let cw = uk_plural(changed_count, "параметр з них знову змінився", "параметри з них знову змінилися", "параметрів з них знову змінилися");
            s.push_str(&format!(
                "\n\n{changed_count} {cw} після того (іншою програмою або пізнішим редагуванням): скасування все одно поверне попереднє значення."
            ));
        }
        s
    } else {
        let mut s = format!(
            "{n} value{} go{} back to what {} before.",
            if n == 1 { "" } else { "s" },
            if n == 1 { "es" } else { "" },
            if n == 1 { "it was" } else { "they were" }
        );
        if changed_count > 0 {
            s.push_str(&format!(
                "\n\n{changed_count} of them changed again since (by another program or later edit): undo puts the old value back anyway."
            ));
        }
        s
    }
}

pub fn format_delete_values_confirm(count: usize) -> String {
    if is_uk() {
        let target = if count == 1 {
            "цей параметр"
        } else {
            "ці параметри"
        };
        format!(
            "Видалення деяких параметрів реєстру може спричинити нестабільність системи. Ви впевнені, що хочете остаточно видалити {target}?"
        )
    } else {
        format!(
            "Deleting certain registry values could cause system instability. Are you sure you want to permanently delete {}?",
            if count == 1 { "this value" } else { "these values" }
        )
    }
}

pub fn format_import_protected_prompt(base: &str, count: usize) -> String {
    if is_uk() {
        let what = plural_protected_settings(count);
        format!("{base} змінює {count} {what} цього ПК. Ви впевнені, що хочете імпортувати файл?")
    } else {
        format!(
            "{base} changes {count} protected setting{} of this PC. Are you sure you want to import it?",
            if count == 1 { "" } else { "s" }
        )
    }
}

fn array_elem_name_uk(en: &str) -> &'static str {
    match en {
        "strings" => "рядків",
        "32-bit integers" => "32-розрядних цілих",
        "unsigned 32-bit integers" => "беззнакових 32-розрядних цілих",
        "booleans" => "логічних значень",
        "doubles" => "дійсних чисел",
        "64-bit integers" => "64-розрядних цілих",
        "unsigned 64-bit integers" => "беззнакових 64-розрядних цілих",
        "16-bit integers" => "16-розрядних цілих",
        "unsigned 16-bit integers" => "беззнакових 16-розрядних цілих",
        "bytes" => "байтів",
        _ => "",
    }
}

fn translate_dynamic_uk(s: &str) -> Option<String> {
    // 1. Value tooltips
    match s {
        "A boolean (true / false), shown as a DWORD: 1 = true, 0 = false." => {
            return Some("Логічне значення (true / false), показано як DWORD: 1 = true, 0 = false.".into());
        }
        "A floating point number (double), shown as a string." => {
            return Some("Дійсне число з плаваючою комою (double), показано як рядок.".into());
        }
        "A signed 32-bit integer." => return Some("Ціле 32-розрядне число зі знаком.".into()),
        "An unsigned 32-bit integer." => return Some("Беззнакове 32-розрядне ціле число.".into()),
        "A signed 16-bit integer." => return Some("Ціле 16-розрядне число зі знаком.".into()),
        "An unsigned 16-bit integer." => return Some("Беззнакове 16-розрядне ціле число.".into()),
        "A byte (0 to 255)." => return Some("Байт (від 0 до 255).".into()),
        "A signed 64-bit integer." => return Some("Ціле 64-розрядне число зі знаком.".into()),
        "An unsigned 64-bit integer." => return Some("Беззнакове 64-розрядне ціле число.".into()),
        "An app setting that is a JSON object or a mixed list: read-only here." => {
            return Some("Параметр програми, що є JSON-об'єктом або змішаним списком: тут лише для читання.".into());
        }
        _ => {}
    }
    if let Some(rest) = s
        .strip_prefix("An array of mixed types (")
        .and_then(|r| r.strip_suffix("): shown as REG_MULTI_SZ, read-only here."))
    {
        return Some(format!(
            "Масив змішаних типів ({rest}): показано як REG_MULTI_SZ, тут лише для читання."
        ));
    }
    if let Some(rest) = s
        .strip_prefix("An array of ")
        .and_then(|r| r.strip_suffix(", one item per line."))
    {
        let uk = array_elem_name_uk(rest);
        let name = if uk.is_empty() { rest } else { uk };
        return Some(format!("Масив ({name}), по одному елементу на рядок."));
    }
    if let Some(rest) = s
        .strip_prefix("A GVariant of type ")
        .and_then(|r| r.strip_suffix(", edited as GVariant text."))
    {
        return Some(format!("GVariant типу {rest}, редагується як текст GVariant."));
    }

    // 2. BadValue & parse errors from values.rs
    if s == "Value data is empty." {
        return Some("Дані параметра порожні.".into());
    }
    if s == "A boolean takes 1 (true) or 0 (false)." {
        return Some("Логічний параметр приймає 1 (true) або 0 (false).".into());
    }
    if s == "Not a finite number." {
        return Some("Число не є скінченним.".into());
    }
    if let Some(rest) = s.strip_prefix("Not an integer type: ") {
        return Some(format!("Не цілочисловий тип: {rest}"));
    }
    if let Some((tok, base_word)) = s
        .strip_suffix(" number.")
        .and_then(|p| p.rsplit_once(" is not a "))
    {
        let b = match base_word {
            "hexadecimal" => "шістнадцятковим",
            "decimal" => "десятковим",
            other => other,
        };
        return Some(format!("{tok} не є {b} числом."));
    }
    if let Some(mid) = s
        .strip_prefix("The number must be between ")
        .and_then(|r| r.strip_suffix(" for this type."))
    {
        if let Some((lo, hi)) = mid.split_once(" and ") {
            return Some(format!("Число для цього типу має бути від {lo} до {hi}."));
        }
    }
    if let Some(tok) = s.strip_suffix(" is not a number (use a point for decimals).") {
        return Some(format!("{tok} не є числом (використовуйте крапку для десяткових дробів)."));
    }
    if let Some(other) = s
        .strip_prefix("Items of type ")
        .and_then(|r| r.strip_suffix(" cannot be typed here."))
    {
        return Some(format!("Елементи типу {other} тут не можна вводити вручну."));
    }
    if let Some(rest) = s.strip_prefix("Not a GVariant of type ") {
        return Some(format!("Не є GVariant типу {rest}"));
    }

    // 3. Read-only / store messages / nfua_config / stores
    if let Some(roots) = s
        .strip_prefix("HKEY_LOCAL_MACHINE\\SOFTWARE\\NFUA shows the system-wide NFUA OS defaults from ")
        .and_then(|r| r.strip_suffix(": they belong to the installed packages and would need root, which the Registry Editor never uses."))
    {
        return Some(format!(
            "HKEY_LOCAL_MACHINE\\SOFTWARE\\NFUA показує загальносистемні типові налаштування NFUA OS із {roots}: вони належать встановленим пакункам і потребували б прав root, яких Редактор реєстру ніколи не використовує."
        ));
    }
    if let Some(rest) = s.strip_prefix("The dconf database ") {
        if let Some((db, err)) = rest.split_once(" cannot be read: ") {
            return Some(format!("Не вдається прочитати базу dconf {db}: {err}"));
        }
    }
    if s == "A name cannot be empty or contain \"/\" or \"\\\"." {
        return Some("Ім'я не може бути порожнім або містити «/» чи «\\».".into());
    }
    if s == "A dconf value name cannot be empty or contain \"/\"." {
        return Some("Ім'я параметра dconf не може бути порожнім або містити «/».".into());
    }
    if s == "dconf cannot store a JSON value." {
        return Some("dconf не може зберігати JSON-значення.".into());
    }
    if let Some(e) = s.strip_prefix("dconf encoding failed: ") {
        return Some(format!("Помилка кодування dconf: {e}"));
    }
    if let Some(e) = s.strip_prefix("dconf did not take the change: ") {
        return Some(format!("dconf не прийняв зміну: {e}"));
    }
    if let Some(e) = s.strip_prefix("The session bus cannot be reached: ") {
        return Some(format!("Не вдається підключитися до шини сесії: {e}"));
    }
    if s == "No NFUA OS settings folder is set." {
        return Some("Теку налаштувань NFUA OS не задано.".into());
    }
    if s == "This key is a settings folder: values live inside a settings file's key (for example NFUA\\wm\\config)." {
        return Some("Цей розділ є текою налаштувань: параметри містяться всередині розділу файлу налаштувань (наприклад, NFUA\\wm\\config).".into());
    }
    if s == "A value name cannot be empty." {
        return Some("Ім'я параметра не може бути порожнім.".into());
    }
    if let Some(name) = s.strip_suffix(" looks like a secret: such values are hidden here on purpose and are changed only in their own app.") {
        return Some(format!(
            "{name} виглядає як секрет: такі значення приховані тут навмисно і змінюються лише у власній програмі."
        ));
    }
    if s == "Values live inside a settings file's key." {
        return Some("Параметри містяться всередині розділу файлу налаштувань.".into());
    }
    if let Some(rest) = s.strip_prefix("Settings files left out: ") {
        return Some(format!("Пропущені файли налаштувань: {rest}"));
    }
    if let Some(shown) = s.strip_suffix(" is a symbolic link: not written.") {
        return Some(format!("{shown} є символічним посиланням: не записано."));
    }
    if let Some(shown) = s.strip_suffix(" is not a regular file.") {
        return Some(format!("{shown} не є звичайним файлом."));
    }
    if let Some(shown) = s.strip_suffix(" is too large to edit here.") {
        return Some(format!("{shown} завеликий для редагування тут."));
    }
    if let Some(e) = s.strip_prefix("Not changed, the settings file is damaged: ") {
        return Some(format!("Не змінено, файл налаштувань пошкоджено: {e}"));
    }
    if let Some(part) = s
        .strip_prefix('"')
        .and_then(|r| r.strip_suffix("\" is a value in the settings file, not a key."))
    {
        return Some(format!("«{part}» є параметром у файлі налаштувань, а не розділом."));
    }
    if let Some(name) = s
        .strip_prefix('"')
        .and_then(|r| r.strip_suffix("\" is a key in the settings file: a value cannot replace it."))
    {
        return Some(format!("«{name}» є розділом у файлі налаштувань: параметр не може замінити його."));
    }
    if s == "Unknown registry store." {
        return Some("Невідоме сховище реєстру.".into());
    }
    if s == "The shell apps' keys are their own: new keys cannot be made here." {
        return Some("Розділи програм оболонки є їхніми власними: створювати тут нові розділи не можна.".into());
    }
    if s == "The Registry Editor cannot create the key: the key name already exists." {
        return Some("Редактор реєстру не може створити розділ: розділ із таким іменем уже існує.".into());
    }
    if s == "The shell apps' keys are their own: they cannot be deleted here." {
        return Some("Розділи програм оболонки є їхніми власними: видаляти їх тут не можна.".into());
    }
    if s == "The shell apps' keys are their own: they cannot be renamed here." {
        return Some("Розділи програм оболонки є їхніми власними: перейменовувати їх тут не можна.".into());
    }
    if let Some(rest) = s.strip_prefix("This key is a whole settings file of an app: it cannot be ") {
        if let Some((verb, _)) = rest.split_once(" here (change or delete its values instead).") {
            let uk_verb = match verb {
                "deleted" => "видалений",
                "renamed" => "перейменований",
                other => other,
            };
            return Some(format!(
                "Цей розділ є цілим файлом налаштувань програми: його не можна {uk_verb} тут (натомість змінюйте або видаляйте його параметри)."
            ));
        }
    }
    if let Some(rest) = s.strip_prefix("The Registry Editor cannot rename ") {
        if let Some((old, _)) = rest.split_once(". Specify a value name that is not empty.") {
            return Some(format!(
                "Редактор реєстру не може перейменувати {old}. Укажіть непорожнє ім'я параметра."
            ));
        }
        if let Some((old, _)) = rest.split_once(". The specified value name already exists. Type another name and try again.") {
            return Some(format!(
                "Редактор реєстру не може перейменувати {old}. Указане ім'я параметра вже існує. Введіть інше ім'я та повторіть спробу."
            ));
        }
        if let Some((old, _)) = rest.split_once(". The specified key name already exists. Type another name and try again.") {
            return Some(format!(
                "Редактор реєстру не може перейменувати {old}. Указане ім'я розділу вже існує. Введіть інше ім'я та повторіть спробу."
            ));
        }
    }
    if let Some(name) = s
        .strip_prefix("The value ")
        .and_then(|r| r.strip_suffix(" no longer exists (View > Refresh)."))
    {
        return Some(format!("Параметр {name} більше не існує (Вигляд > Оновити)."));
    }
    if let Some(dest) = s.strip_prefix("Exported to ") {
        return Some(format!("Експортовано до {dest}"));
    }
    if let Some(miss) = s.strip_prefix("Cannot find ") {
        return Some(format!("Не вдається знайти {miss}"));
    }
    if let Some((reason, tool)) = s.split_once("\n\nUse instead: ") {
        let r_uk = guard_reason_uk(reason);
        let t_uk = guard_tool_uk(tool);
        if !r_uk.is_empty() || !t_uk.is_empty() {
            let rr = if r_uk.is_empty() { reason } else { r_uk };
            let tt = if t_uk.is_empty() { tool } else { t_uk };
            return Some(format!("{rr}\n\nВикористовуйте замість цього: {tt}"));
        }
    } else {
        let r_uk = guard_reason_uk(s);
        if !r_uk.is_empty() {
            return Some(r_uk.to_string());
        }
    }

    None
}
