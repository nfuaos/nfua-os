//! Localization helpers (`uk` + `en` + NFUA OS 12-language catalog delegation) for `nfua-tasksched-rs`.
//!
//! Only rendered UI display strings are localized here; backend unit/cron configs, D-Bus/IPC
//! actions, `--json` schemas, and CLI `--list` / `--keys` data stay canonical.

use crate::model::{self, DangerWarning, Task, Tools};
use std::borrow::Cow;

pub fn reload() {
    nfua_common_rs::i18n::reload_active_locale();
}

pub fn locale() -> &'static str {
    nfua_common_rs::i18n::current_locale()
}

pub fn is_uk() -> bool {
    locale() == "uk"
}

pub fn tr(key: &'static str) -> &'static str {
    let cat = nfua_common_rs::i18n::tr(key);
    if cat != key {
        return cat;
    }
    if is_uk() {
        if let Some(uk) = uk_fallback(key) {
            return uk;
        }
    }
    key
}

pub fn tr_dyn_or(text: &str) -> Cow<'_, str> {
    if locale() == "en" {
        return Cow::Borrowed(text);
    }
    let cat = nfua_common_rs::i18n::tr_dyn(text);
    if cat.as_ref() != text {
        return cat;
    }
    if is_uk() {
        if let Some(uk) = uk_fallback(text) {
            return Cow::Borrowed(uk);
        }
    }
    Cow::Borrowed(text)
}

fn uk_plural(n: i64, one: &'static str, few: &'static str, many: &'static str) -> &'static str {
    let a = n.abs() % 100;
    let b = a % 10;
    if (11..=14).contains(&a) {
        many
    } else if b == 1 {
        one
    } else if (2..=4).contains(&b) {
        few
    } else {
        many
    }
}

fn uk_fallback(key: &str) -> Option<&'static str> {
    Some(match key {
        // Window & Header
        "Task Scheduler" => "Планувальник завдань",
        "New Task" => "Нове завдання",
        "Refresh" => "Оновити",
        "Search tasks, commands, timers..." => "Пошук завдань, команд, таймерів...",
        "All" => "Усі",
        "My Tasks" => "Мої завдання",
        "System Timers" => "Системні таймери",
        "Cron" => "Cron",
        "At Login" => "Під час входу",
        "Active only" => "Лише активні",
        "Disabled only" => "Лише вимкнені",
        "Failed only" => "Лише з помилкою",

        // Table & Empty states
        "Task" => "Завдання",
        "Status" => "Стан",
        "Triggers" => "Тригери",
        "Next Run" => "Наступний запуск",
        "Last Run" => "Останній запуск",
        "Actions" => "Дії",
        "No scheduled tasks match your current search or filter." => {
            "Жодне заплановане завдання не відповідає поточному пошуку чи фільтру."
        }
        "No tasks in this category yet." => "У цій категорії ще немає завдань.",
        "Show All Tasks" => "Показати всі завдання",
        "No trigger configured" => "Тригер не налаштовано",
        "Failed" => "Помилка",
        "Paused" => "Призупинено",
        "OK" => "ОК",
        "Never" => "Ніколи",
        "Run" => "Запуск",
        "Stop" => "Стоп",

        // Source / Status / Editability badges
        "My Task" => "Моє завдання",
        "User Timer" => "Таймер користувача",
        "Systemd" => "Systemd",
        "Login" => "Вхід",
        "Ready" => "Готово",
        "Running" => "Виконується",
        "Disabled" => "Вимкнено",
        "Editable · My Task" => "Можна змінювати · Моє завдання",
        "System Timer · Drop-in (Polkit)" => "Системний таймер · Drop-in (Polkit)",
        "Read-only System Timer" => "Системний таймер (лише читання)",
        "User Timer · Drop-in Editable" => "Таймер користувача · Drop-in можна змінювати",
        "System Cron · Editable (Polkit)" => "Системний Cron · Можна змінювати (Polkit)",
        "User Cron · Editable" => "Cron користувача · Можна змінювати",
        "Read-only Cron" => "Cron (лише читання)",
        "At Login · Managed by NFUA Startup" => "Під час входу · Керується через Автозапуск NFUA",

        // Trigger types
        "Cron schedule" => "Розклад Cron",
        "XDG Autostart (Login)" => "Автозапуск XDG (під час входу)",
        "Calendar timer (OnCalendar)" => "Календарний таймер (OnCalendar)",
        "Boot monotonic timer (OnBootSec)" => "Таймер завантаження (OnBootSec)",
        "Login monotonic timer (OnStartupSec)" => "Таймер входу (OnStartupSec)",
        "Calendar + Monotonic timer" => "Календарний + монотонний таймер",
        "Systemd timer" => "Таймер Systemd",

        // Inspector & Recent Activity
        "Recent Activity (24h)" => "Остання активність (24 год)",
        "Select a task above to inspect its schedule, command, and run history." => {
            "Виберіть завдання вище, щоб переглянути його розклад, команду та історію запусків."
        }
        "running" => "виконується",
        "Details" => "Деталі",
        "History" => "Історія",
        "Stop Task" => "Зупинити завдання",
        "Run Now" => "Запустити зараз",
        "Disable" => "Вимкнути",
        "Enable" => "Увімкнути",
        "Edit" => "Змінити",
        "Properties" => "Властивості",
        "Export" => "Експортувати",
        "Revert Schedule" => "Скинути розклад",
        "Open NFUA Startup" => "Відкрити Автозапуск NFUA",
        "Delete" => "Видалити",
        "COMMAND" => "КОМАНДА",
        "(no command recorded)" => "(команду не записано)",
        "SCHEDULE" => "РОЗКЛАД",
        "No triggers" => "Немає тригерів",
        "NEXT RUN" => "НАСТУПНИЙ ЗАПУСК",
        "LAST RUN" => "ОСТАННІЙ ЗАПУСК",
        "None" => "Немає",
        "Completed" => "Завершено",
        "Trigger" => "Тригер",
        "Scope" => "Область",
        "Author" => "Автор",
        "Result" => "Результат",
        "Unit" => "Юніт",
        "Source" => "Джерело",
        "File" => "Файл",
        "Notes" => "Нотатки",
        "Journal history is only available for systemd timers." => {
            "Історія журналу доступна лише для таймерів systemd."
        }

        // Menus
        "New Task..." => "Нове завдання...",
        "Guided Basic Task Wizard..." => "Майстер створення простого завдання...",
        "Show Details Card" => "Показувати панель деталей",
        "Theme" => "Тема",
        "Follow Shell" => "Як у системі",
        "Dark" => "Темна",
        "Light" => "Світла",
        "Style" => "Стиль",
        "Classic (Sharp)" => "Класичний (прямі кути)",
        "Modern (Rounded)" => "Сучасний (закруглений)",
        "About Task Scheduler" => "Про Планувальник завдань",
        "Exit" => "Вихід",
        "Edit Schedule / Command..." => "Змінити розклад / команду...",
        "Use unit file's default schedule" => "Використати типовий розклад з файлу юніта",
        "Export..." => "Експортувати...",

        // About & Delete / Errors
        "Modern schedule & automation manager for systemd user timers, system timers, cron jobs, and login tasks." => {
            "Сучасний менеджер розкладу та автоматизації для користувацьких і системних таймерів systemd, завдань cron і програм автозапуску."
        }
        "Filter tasks by category, live status, or instant full-text search" => {
            "Фільтрація завдань за категорією, станом наживо або миттєвим повнотекстовим пошуком"
        }
        "Toggle tasks on/off or trigger Run Now directly from each task card" => {
            "Увімкнення/вимкнення завдань або миттєвий запуск безпосередньо з рядка завдання"
        }
        "Inspect commands, raw directives, timestamps, and journal history" => {
            "Перегляд команд, сирих директив, часових міток та історії журналу"
        }
        "System timers and cron jobs require confirmation and polkit authentication" => {
            "Системні таймери та завдання cron вимагають підтвердження й автентифікації polkit"
        }
        "Ctrl+F / /" => "Ctrl+F / /",
        "Focus live search" => "Перейти до живого пошуку",
        "Ctrl+N" => "Ctrl+N",
        "Create a new task" => "Створити нове завдання",
        "F5" => "F5",
        "Refresh task list" => "Оновити список завдань",
        "Enter" => "Enter",
        "Open selected task properties" => "Відкрити властивості вибраного завдання",
        "Del / Delete" => "Delete",
        "Delete selected task" => "Видалити вибране завдання",
        "Delete Task" => "Видалити завдання",
        "Are you sure you want to delete this task?" => "Ви справді хочете видалити це завдання?",
        "Yes" => "Так",
        "No" => "Ні",
        "NFUA Startup is not installed." => "Автозапуск NFUA не встановлено.",
        "This task is read-only here." => "Тут це завдання відкрито лише для читання.",
        "Use Edit in the Inspector to change this schedule via a drop-in." => {
            "Використовуйте «Змінити» в інспекторі, щоб перевизначити цей розклад через drop-in."
        }

        // Dialogs common & spans
        "5 minutes" => "5 хвилин",
        "10 minutes" => "10 хвилин",
        "15 minutes" => "15 хвилин",
        "30 minutes" => "30 хвилин",
        "1 hour" => "1 година",
        "2 hours" => "2 години",
        "4 hours" => "4 години",
        "8 hours" => "8 годин",
        "12 hours" => "12 годин",
        "1 day" => "1 день",
        "3 days" => "3 дні",
        "30 seconds" => "30 секунд",
        "1 minute" => "1 хвилина",
        "Immediate" => "Негайно",
        "30s delay" => "Затримка 30 с",
        "1m delay" => "Затримка 1 хв",
        "5m delay" => "Затримка 5 хв",
        "One time" => "Одноразово",
        "Daily" => "Щодня",
        "Weekly" => "Щотижня",
        "Monthly" => "Щомісяця",
        "At startup" => "Під час запуску",
        "At login" => "Під час входу",
        "Custom" => "Власний",
        "Every hour" => "Щогодини",
        "At Startup" => "Під час запуску",

        // Create New Task & Properties dialogs
        "Create New Task" => "Створити нове завдання",
        "Creates a systemd user timer (nfua-task-*) you can toggle or edit anytime" => {
            "Створює таймер користувача systemd (nfua-task-*), який можна будь-коли увімкнути чи змінити"
        }
        "Task Name" => "Назва завдання",
        "e.g. Nightly Backup, Cleanup Cache..." => "напр., Нічне резервне копіювання, Очищення кешу...",
        "Command / Script" => "Команда / Скрипт",
        "Arguments (optional)" => "Аргументи (необов’язково)",
        "/usr/bin/my-script.sh" => "/usr/bin/my-script.sh",
        "--quiet" => "--quiet",
        "Schedule Trigger" => "Тригер розкладу",
        "Start at:" => "Почати о:",
        "Repeats every 1 hour indefinitely after the scheduled start time." => {
            "Повторюється щогодини безстроково після запланованого часу початку."
        }
        "Run daily at:" => "Запускати щодня о:",
        "Triggers once every day at the chosen 24-hour local time (HH:MM)." => {
            "Спрацьовує раз на день у вибраний 24-годинний місцевий час (ГГ:ХХ)."
        }
        "Run at:" => "Запускати о:",
        "Startup delay after login:" => "Затримка запуску після входу:",
        "Date:" => "Дата:",
        "YYYY-MM-DD" => "РРРР-ММ-ДД",
        "Time:" => "Час:",
        "Day(s):" => "Дні:",
        "1,15 or last" => "1,15 або last",
        "Triggers on your first login after the system boots (OnBootSec=0)." => {
            "Спрацьовує під час першого входу після завантаження системи (OnBootSec=0)."
        }
        "Run missed starts" => "Пропущені запуски",
        "AC power only" => "Лише від мережі",
        "Enable immediately" => "Увімкнути одразу",
        "Advanced..." => "Додатково...",
        "Cancel" => "Скасувати",
        "Create Task" => "Створити завдання",
        "General" => "Загальні",
        "Conditions" => "Умови",
        "Settings" => "Параметри",
        "Name" => "Назва",
        "Location" => "Розташування",
        "Description" => "Опис",
        "Account: SYSTEM (system manager service)" => "Обліковий запис: SYSTEM (служба системного менеджера)",
        "Security" => "Безпека",
        "Enabled" => "Увімкнено",
        "Schedule" => "Розклад",
        "New..." => "Створити...",
        "Edit..." => "Змінити...",
        "Action" => "Дія",
        "Command" => "Команда",
        "Start program" => "Запуск програми",
        "Conditions determine whether the task is allowed to start when its trigger fires." => {
            "Умови визначають, чи дозволено запускати завдання після спрацювання тригера."
        }
        "Start the task only if the computer is on AC power" => {
            "Запускати завдання, лише якщо комп’ютер підключено до мережі живлення"
        }
        "Idle, network, and wake-to-run conditions are not supported by systemd user timers." => {
            "Умови простою, мережі та пробудження не підтримуються користувацькими таймерами systemd."
        }
        "Run task as soon as possible after a scheduled start is missed" => {
            "Запускати завдання якомога швидше після пропущеного планового запуску"
        }
        "Random delay up to:" => "Випадкова затримка до:",
        "Stop if running longer than:" => "Зупинити, якщо виконується довше:",
        "Level" => "Рівень",
        "Date & Time" => "Дата і час",
        "Category" => "Категорія",
        "Message" => "Повідомлення",
        "Simple view" => "Простий вигляд",
        "Open unit file" => "Відкрити файл юніта",
        "Save" => "Зберегти",
        "Close" => "Закрити",

        // Trigger Dialog
        "Edit Trigger" => "Змінити тригер",
        "New Trigger" => "Новий тригер",
        "Begin the task:" => "Починати завдання:",
        "On a schedule" => "За розкладом",
        "Start:" => "Початок:",
        "Repeats every day." => "Повторюється щодня.",
        "Months (none = every month):" => "Місяці (жодного = щомісяця):",
        "Days:" => "Дні:",
        "Last" => "Ост.",
        "Runs when your user systemd manager starts at login." => {
            "Виконується, коли менеджер systemd користувача запускається під час входу."
        }
        "Runs at your first login after system boot." => {
            "Виконується під час вашого першого входу після завантаження системи."
        }
        "Advanced" => "Додатково",
        "Delay task for:" => "Відкласти завдання на:",
        "Repeat every:" => "Повторювати кожні:",

        // Action Dialog & Pickers
        "Edit Action" => "Змінити дію",
        "New Action" => "Нова дія",
        "Program / script" => "Програма / скрипт",
        "Browse..." => "Огляд...",
        "Working directory (optional)" => "Робочий каталог (необов’язково)",
        "Export task to folder" => "Експортувати завдання до теки",
        "Destination folder path" => "Шлях до цільової теки",
        "Choose program or script" => "Вибрати програму або скрипт",
        "Program or script path" => "Шлях до програми або скрипту",
        "Enter an existing folder path." => "Введіть шлях до наявної теки.",
        "Enter a path." => "Введіть шлях.",

        // Basic Wizard
        "Create Basic Task Wizard" => "Майстер створення простого завдання",
        "Create a Basic Task" => "Створення простого завдання",
        "Task Trigger" => "Тригер завдання",
        "Start a Program" => "Запуск програми",
        "Summary" => "Підсумок",
        "Program" => "Програма",
        "Finish" => "Готово",
        "When do you want the task to start?" => "Коли потрібно запускати завдання?",
        "When the computer starts" => "Під час запуску комп’ютера",
        "When I log on" => "Під час входу в систему",
        "Start every day at:" => "Запускати щодня о:",
        "Start at this time on the selected days:" => "Запускати в цей час у вибрані дні:",
        "Start on day 1 of every month at:" => "Запускати 1-го числа щомісяця о:",
        "Start once at:" => "Запустити одноразово о:",
        "Action to perform:" => "Дія для виконання:",
        "Start a program" => "Запустити програму",
        "Name:" => "Назва:",
        "Trigger:" => "Тригер:",
        "Action:" => "Дія:",
        "Open Properties after creation" => "Відкрити властивості після створення",
        "Back" => "Назад",
        "Next" => "Далі",
        "Enter a name for the task." => "Введіть назву завдання.",
        "The action needs a program." => "Для дії потрібно вказати програму.",

        // Timer & Cron Edit Dialogs
        "No trigger." => "Немає тригера.",
        "Timer directives (OnCalendar=, OnBootSec=, OnStartupSec=...)" => {
            "Директиви таймера (OnCalendar=, OnBootSec=, OnStartupSec=...)"
        }
        "Command / ExecStart" => "Команда / ExecStart",
        "Run missed starts as soon as possible (Persistent=true)" => {
            "Виконувати пропущені запуски якомога швидше (Persistent=true)"
        }
        "Random delay:" => "Випадкова затримка:",
        "seconds" => "секунд",
        "Schedule (min hour dom mon dow, or @daily / @reboot)" => {
            "Розклад (хв год дм міс дт або @daily / @reboot)"
        }
        "Run as user:" => "Користувач:",

        // Validation errors & misc
        "A task needs at least one trigger." => "Завдання має містити хоча б один тригер.",
        "A task needs at least one action." => "Завдання має містити хоча б одну дію.",
        "Enter the time of day as HH:MM." => "Введіть час доби у форматі ГГ:ХХ.",
        "Enter the date of the one-time trigger." => "Введіть дату одноразового тригера.",
        "Enter a valid date for the one-time trigger." => "Введіть коректну дату одноразового тригера.",
        "Start in folder cannot contain newlines or NUL bytes." => {
            "Робочий каталог не може містити переноси рядків або NUL-байти."
        }
        "Start in folder cannot end with a backslash." => {
            "Робочий каталог не може закінчуватися зворотною косою рискою."
        }
        "choose at least one day of the week" => "виберіть принаймні один день тижня",
        "choose at least one day of the month" => "виберіть принаймні один день місяця",
        "A task needs at least one trigger (a schedule line)." => {
            "Завдання має містити принаймні один тригер (рядок розкладу)."
        }
        "The command must be one line." => "Команда має бути в один рядок.",
        "The command must be one line and not empty." => {
            "Команда має бути непорожньою і в один рядок."
        }
        "A cron schedule has five fields: minute hour day month weekday." => {
            "Розклад cron має п’ять полів: хвилина година день місяць день_тижня."
        }
        "not a cron task" => "це не завдання cron",
        "All files|*" => "Усі файли|*",
        _ => return None,
    })
}

pub fn day_name(idx: usize) -> &'static str {
    const UK_DAYS: [&str; 7] = [
        "Понеділок",
        "Вівторок",
        "Середа",
        "Четвер",
        "П’ятниця",
        "Субота",
        "Неділя",
    ];
    let en = crate::sched::DAYS.get(idx).copied().unwrap_or("");
    if is_uk() {
        UK_DAYS.get(idx).copied().unwrap_or(en)
    } else {
        tr(en)
    }
}

pub fn day_abbr(idx: usize) -> &'static str {
    const UK_ABBR: [&str; 7] = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"];
    let en = crate::sched::DAY_ABBR.get(idx).copied().unwrap_or("");
    if is_uk() {
        UK_ABBR.get(idx).copied().unwrap_or(en)
    } else {
        tr(en)
    }
}

pub fn month_name(idx: usize) -> &'static str {
    const UK_MONTHS: [&str; 12] = [
        "Січень",
        "Лютий",
        "Березень",
        "Квітень",
        "Травень",
        "Червень",
        "Липень",
        "Серпень",
        "Вересень",
        "Жовтень",
        "Листопад",
        "Грудень",
    ];
    let en = crate::sched::MONTHS.get(idx).copied().unwrap_or("");
    if is_uk() {
        UK_MONTHS.get(idx).copied().unwrap_or(en)
    } else {
        tr(en)
    }
}

pub fn folder_label(folder: &str) -> String {
    let f = match folder {
        "" | "Task Scheduler Library" => "Task Scheduler Library",
        other => other,
    };
    if is_uk() {
        match f {
            "Task Scheduler Library" => "Бібліотека планувальника завдань".to_string(),
            "Task Scheduler (Local)" => "Планувальник завдань (локальний)".to_string(),
            "NFUA shell" => "Оболонка NFUA".to_string(),
            "User timers" => "Таймери користувача".to_string(),
            "System timers" => "Системні таймери".to_string(),
            "Cron" => "Cron".to_string(),
            "At log on" => "Під час входу".to_string(),
            other => tr_dyn_or(other).into_owned(),
        }
    } else {
        tr_dyn_or(f).into_owned()
    }
}

pub fn location_label(loc: &str) -> String {
    if loc == "\\" {
        return "\\".to_string();
    }
    if let Some(rest) = loc.strip_prefix('\\') {
        format!("\\{}", folder_label(rest))
    } else {
        folder_label(loc)
    }
}

pub fn scope_label(scope: &str) -> &'static str {
    if is_uk() {
        match scope {
            "user" => "користувач",
            "system" => "система",
            _ => "невідомо",
        }
    } else {
        match scope {
            "user" => "user",
            "system" => "system",
            _ => "other",
        }
    }
}

pub fn format_summary_pill(kind: &str, count: usize) -> String {
    if is_uk() {
        let lbl = match kind {
            "active" => uk_plural(count as i64, "активне", "активні", "активних"),
            "disabled" => uk_plural(count as i64, "вимкнене", "вимкнені", "вимкнених"),
            _ => uk_plural(count as i64, "помилка", "помилки", "помилок"),
        };
        format!("{count} {lbl}")
    } else {
        match kind {
            "active" => format!("{count} {}", tr("Active")),
            "disabled" => format!("{count} {}", tr("Disabled")),
            _ => format!("{count} {}", tr("Failed")),
        }
    }
}

pub fn format_tasks_count(vis: usize, total: usize) -> String {
    let vs = crate::sched::format_num(vis as i64);
    let ts = crate::sched::format_num(total as i64);
    if is_uk() {
        let noun = uk_plural(total as i64, "завдання", "завдання", "завдань");
        format!("{vs} з {ts} {noun}")
    } else {
        format!("{vs} of {ts} tasks")
    }
}

pub fn format_read_warnings(n: usize) -> String {
    if is_uk() {
        let noun = uk_plural(
            n as i64,
            "попередження читання",
            "попередження читання",
            "попереджень читання",
        );
        format!("{n} {noun}")
    } else {
        format!("{n} read warning(s)")
    }
}

pub fn format_overview_status(
    total: usize,
    ok: usize,
    running: usize,
    stopped: usize,
    failed: usize,
    time_str: &str,
) -> String {
    let t = crate::sched::format_num(total as i64);
    let o = crate::sched::format_num(ok as i64);
    let r = crate::sched::format_num(running as i64);
    let s = crate::sched::format_num(stopped as i64);
    let f = crate::sched::format_num(failed as i64);
    if is_uk() {
        let runs_noun = uk_plural(total as i64, "запуск", "запуски", "запусків");
        let fail_noun = uk_plural(failed as i64, "помилка", "помилки", "помилок");
        format!(
            "За 24 год: {t} {runs_noun} ({o} успішно · {r} виконується · {s} зупинено · {f} {fail_noun})  ·  Оновлено {time_str}"
        )
    } else {
        format!(
            "Last 24h: {t} runs ({o} ok · {r} running · {s} stopped · {f} failed)  ·  Refreshed {time_str}"
        )
    }
}

pub fn format_relative_next(next_run: Option<f64>) -> Option<String> {
    let ts = next_run?;
    if ts <= 0.0 {
        return None;
    }
    let diff = ts - crate::sched::now_epoch();
    if diff <= -60.0 {
        return Some(crate::sched::format_datetime(Some(ts)));
    }
    if diff < 60.0 {
        return Some(if is_uk() { "<1 хв".to_string() } else { "in <1m".to_string() });
    }
    let total_mins = (diff / 60.0).floor() as i64;
    let days = total_mins / (60 * 24);
    let hours = (total_mins / 60) % 24;
    let mins = total_mins % 60;
    if days > 30 {
        return Some(crate::sched::format_date(ts));
    }
    if is_uk() {
        if days > 0 {
            if hours > 0 {
                Some(format!("за {days}д {hours}г"))
            } else {
                Some(format!("за {days}д"))
            }
        } else if hours > 0 {
            if mins > 0 {
                Some(format!("за {hours}г {mins}хв"))
            } else {
                Some(format!("за {hours}г"))
            }
        } else {
            Some(format!("за {mins} хв"))
        }
    } else if days > 0 {
        if hours > 0 {
            Some(format!("in {days}d {hours}h"))
        } else {
            Some(format!("in {days}d"))
        }
    } else if hours > 0 {
        if mins > 0 {
            Some(format!("in {hours}h {mins}m"))
        } else {
            Some(format!("in {hours}h"))
        }
    } else {
        Some(format!("in {mins}m"))
    }
}

pub fn format_events_count(n: usize) -> String {
    let ns = crate::sched::format_num(n as i64);
    if is_uk() {
        let noun = uk_plural(n as i64, "подія", "події", "подій");
        format!("{ns} {noun}")
    } else {
        format!("{ns} events")
    }
}

pub fn format_events_recorded(n: usize) -> String {
    let ns = crate::sched::format_num(n as i64);
    if is_uk() {
        let noun = uk_plural(n as i64, "записана подія", "записані події", "записаних подій");
        format!("{ns} {noun}")
    } else {
        format!("{ns} events recorded")
    }
}

pub fn history_level_tr(level: &str) -> Cow<'_, str> {
    if !is_uk() {
        return tr_dyn_or(level);
    }
    match level {
        "Error" => Cow::Borrowed("Помилка"),
        "Warning" => Cow::Borrowed("Попередження"),
        "Information" => Cow::Borrowed("Інформація"),
        other => tr_dyn_or(other),
    }
}

pub fn history_category_tr(cat: &str) -> Cow<'_, str> {
    if !is_uk() {
        return tr_dyn_or(cat);
    }
    match cat {
        "Trigger" => Cow::Borrowed("Тригер"),
        "Task Started" => Cow::Borrowed("Завдання запущено"),
        "Task completed" => Cow::Borrowed("Завдання завершено"),
        "Task failed" => Cow::Borrowed("Помилка завдання"),
        "Action start failed" => Cow::Borrowed("Не вдалося запустити дію"),
        "Action completed" => Cow::Borrowed("Дію завершено"),
        "Action completed with an error" => Cow::Borrowed("Дію завершено з помилкою"),
        "Action failed to start" => Cow::Borrowed("Дія не запустилася"),
        "Output" => Cow::Borrowed("Вивід"),
        other => tr_dyn_or(other),
    }
}

pub fn history_op_tr(op: &str) -> Cow<'_, str> {
    if !is_uk() {
        return tr_dyn_or(op);
    }
    match op {
        "Info" => Cow::Borrowed("Інфо"),
        other => tr_dyn_or(other),
    }
}

pub fn history_message_tr(msg: &str) -> String {
    if !is_uk() {
        return msg.to_string();
    }
    if let Some(rest) = msg.strip_prefix("The journal could not be read: ") {
        return format!("Не вдалося прочитати журнал: {rest}");
    }
    msg.to_string()
}

pub fn format_exit_short(code: i32) -> String {
    if is_uk() {
        format!("Код {code}")
    } else {
        format!("Exit {code}")
    }
}

pub fn translate_result(res: &str) -> String {
    if !is_uk() || res.is_empty() {
        return res.to_string();
    }
    if res == model::HRESULT_OK {
        return "Операцію успішно завершено. (0x0)".to_string();
    }
    if res == model::HRESULT_RUNNING {
        return "Завдання зараз виконується. (0x41301)".to_string();
    }
    if res == model::HRESULT_NEVER {
        return "Завдання ще не запускалося. (0x41303)".to_string();
    }
    if res == "No end recorded" {
        return "Завершення не зафіксовано".to_string();
    }
    if res == "The task was terminated: it ran longer than allowed. (0x41306)" {
        return "Завдання перервано: воно виконувалося довше дозволеного часу. (0x41306)".to_string();
    }
    if res == "The task was started too often. (0x800710E0)" {
        return "Завдання запускалося надто часто. (0x800710E0)".to_string();
    }
    if let Some(rest) = res.strip_prefix("The task was ended by a signal") {
        let trimmed = rest.trim_end_matches(". (0x41306)");
        return format!("Завдання завершено сигналом{trimmed}. (0x41306)");
    }
    if let Some(inner) = res
        .strip_prefix("The task's conditions were not met (")
        .and_then(|s| s.strip_suffix("). (0x8004131F)"))
    {
        return format!("Умови запуску завдання не виконано ({inner}). (0x8004131F)");
    }
    if let Some(rest) = res.strip_prefix("Exit code ") {
        return format!("Код виходу {rest}");
    }
    if let Some(inner) = res
        .strip_prefix("Failed (")
        .and_then(|s| s.strip_suffix("). (0x1)"))
    {
        return format!("Помилка ({inner}). (0x1)");
    }
    res.to_string()
}

pub fn translate_sched_text(s: &str) -> String {
    if !is_uk() || s.is_empty() {
        return s.to_string();
    }
    if s == "Multiple triggers defined" {
        return "Задано кілька тригерів".to_string();
    }
    // Split chained triggers if joined with " · " or " and "
    if s.contains(" · ") {
        return s
            .split(" · ")
            .map(translate_sched_text)
            .collect::<Vec<_>>()
            .join(" · ");
    }
    if let Some((a, b)) = s.split_once(" - ") {
        return format!("{} — {}", translate_sched_clause(a), translate_sched_clause(b));
    }
    translate_sched_clause(s)
}

fn translate_span_words_uk(text: &str) -> String {
    let tokens: Vec<&str> = text.split_whitespace().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < tokens.len() {
        if i + 1 < tokens.len() {
            if let Ok(n) = tokens[i].parse::<i64>() {
                let unit = match tokens[i + 1] {
                    "day" | "days" => Some(uk_plural(n, "день", "дні", "днів")),
                    "hour" | "hours" => Some(uk_plural(n, "година", "години", "годин")),
                    "minute" | "minutes" => Some(uk_plural(n, "хвилина", "хвилини", "хвилин")),
                    "second" | "seconds" => Some(uk_plural(n, "секунда", "секунди", "секунд")),
                    _ => None,
                };
                if let Some(u) = unit {
                    out.push(format!("{n} {u}"));
                    i += 2;
                    continue;
                }
            }
        }
        out.push(tokens[i].to_string());
        i += 1;
    }
    out.join(" ")
}

fn translate_span_words_acc_uk(text: &str) -> String {
    let tokens: Vec<&str> = text.split_whitespace().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < tokens.len() {
        if i + 1 < tokens.len() {
            if let Ok(n) = tokens[i].parse::<i64>() {
                let unit = match tokens[i + 1] {
                    "day" | "days" => Some(uk_plural(n, "день", "дні", "днів")),
                    "hour" | "hours" => Some(uk_plural(n, "годину", "години", "годин")),
                    "minute" | "minutes" => Some(uk_plural(n, "хвилину", "хвилини", "хвилин")),
                    "second" | "seconds" => Some(uk_plural(n, "секунду", "секунди", "секунд")),
                    _ => None,
                };
                if let Some(u) = unit {
                    out.push(format!("{n} {u}"));
                    i += 2;
                    continue;
                }
            }
        }
        out.push(tokens[i].to_string());
        i += 1;
    }
    out.join(" ")
}

fn translate_days_str_uk(days: &str) -> String {
    days.split(", ")
        .map(|d| match d.trim() {
            "Monday" => "понеділок",
            "Tuesday" => "вівторок",
            "Wednesday" => "середу",
            "Thursday" => "четвер",
            "Friday" => "п’ятницю",
            "Saturday" => "суботу",
            "Sunday" => "неділю",
            other => other,
        })
        .collect::<Vec<_>>()
        .join(", ")
}

fn translate_months_str_gen_uk(months: &str) -> String {
    if months == "every month" {
        return "кожного місяця".to_string();
    }
    months
        .split(", ")
        .map(|m| match m.trim() {
            "January" => "січня",
            "February" => "лютого",
            "March" => "березня",
            "April" => "квітня",
            "May" => "травня",
            "June" => "червня",
            "July" => "липня",
            "August" => "серпня",
            "September" => "вересня",
            "October" => "жовтня",
            "November" => "листопада",
            "December" => "грудня",
            other => other,
        })
        .collect::<Vec<_>>()
        .join(", ")
}

fn translate_sched_clause(s: &str) -> String {
    if let Some(rest) = s.strip_prefix("After the task first runs: ") {
        let capitalized_or_same = translate_sched_clause(rest);
        return format!("Після першого запуску завдання: {capitalized_or_same}");
    }
    if s == "After triggered, repeat every " {
        return "Після спрацювання повторювати безстроково.".to_string();
    }
    if let Some(inner) = s
        .strip_prefix("After triggered, repeat every ")
        .and_then(|r| r.strip_suffix(" indefinitely."))
    {
        return format!(
            "Після спрацювання повторювати кожні {} безстроково.",
            translate_span_words_acc_uk(inner)
        );
    }
    if let Some(inner) = s
        .strip_prefix("after triggered, repeat every ")
        .and_then(|r| r.strip_suffix(" indefinitely."))
    {
        return format!(
            "повторювати кожні {} безстроково.",
            translate_span_words_acc_uk(inner)
        );
    }
    if let Some(inner) = s
        .strip_prefix("After triggered, repeat every ")
        .and_then(|r| r.strip_suffix('.'))
    {
        if let Some((step, dur)) = inner.split_once(" for a duration of ") {
            return format!(
                "Після спрацювання повторювати кожні {} протягом {}.",
                translate_span_words_acc_uk(step),
                translate_span_words_acc_uk(dur)
            );
        }
    }
    if let Some(inner) = s
        .strip_prefix("After each run, repeat ")
        .and_then(|r| r.strip_suffix(" after it ended, indefinitely."))
    {
        return format!(
            "Після кожного запуску повторювати через {} після завершення, безстроково.",
            translate_span_words_acc_uk(inner)
        );
    }
    if let Some(inner) = s
        .strip_prefix("after each run, repeat ")
        .and_then(|r| r.strip_suffix(" after it ended, indefinitely."))
    {
        return format!(
            "повторювати через {} після завершення, безстроково.",
            translate_span_words_acc_uk(inner)
        );
    }
    if s == "At system startup" {
        return "Під час запуску системи".to_string();
    }
    if let Some(rest) = s.strip_prefix("At system startup (delay ") {
        if let Some(d) = rest.strip_suffix(')') {
            return format!("Під час запуску системи (затримка {})", translate_span_words_uk(d));
        }
    }
    if s == "At log on" {
        return "Під час входу".to_string();
    }
    if let Some(rest) = s.strip_prefix("At log on (delay ") {
        if let Some(d) = rest.strip_suffix(')') {
            return format!("Під час входу (затримка {})", translate_span_words_uk(d));
        }
    }
    if let Some(rest) = s.strip_prefix("At log on of ") {
        if let Some((user, d)) = rest.split_once(" (delay ") {
            let d = d.trim_end_matches(')');
            return format!("Під час входу користувача {user} (затримка {})", translate_span_words_uk(d));
        }
        return format!("Під час входу користувача {rest}");
    }
    if s == "At task creation/modification" {
        return "Під час створення або зміни завдання".to_string();
    }
    if let Some(rest) = s.strip_prefix("At task creation/modification (delay ") {
        if let Some(d) = rest.strip_suffix(')') {
            return format!(
                "Під час створення або зміни завдання (затримка {})",
                translate_span_words_uk(d)
            );
        }
    }
    if let Some(raw) = s.strip_prefix("On a schedule: ") {
        return format!("За розкладом: {raw}");
    }
    if s == "Every minute" {
        return "Щохвилини".to_string();
    }
    if s == "Every hour" {
        return "Щогодини".to_string();
    }
    if let Some(rest) = s.strip_prefix("Every ") {
        if let Some(mins) = rest.strip_suffix(" minutes") {
            return format!("Кожні {mins} хв");
        }
        if let Some(hrs) = rest.strip_suffix(" hours") {
            return format!("Кожні {hrs} год");
        }
        if let Some((mv, tail)) = rest
            .strip_prefix("hour at ")
            .and_then(|r| r.split_once(" minutes past"))
        {
            return format!("Щогодини на {mv}-й хвилині{tail}");
        }
    }
    if let Some(rest) = s.strip_prefix("At ") {
        if let Some((clock, tail_part)) = rest.split_once(" every day") {
            return format!("О {clock} щодня{tail_part}");
        }
        if let Some((clock, right)) = rest.split_once(" every ") {
            if let Some((days, tail)) = right.split_once(" of every week") {
                return format!("О {clock} щотижня ({}){tail}", translate_days_str_uk(days));
            }
            if let Some((_days, months)) = right.split_once(" of ") {
                let (m_str, tz) = split_tz_tail(months);
                return format!(
                    "О {clock} щодня {}{tz}",
                    translate_months_str_gen_uk(m_str.strip_prefix("day ").unwrap_or(m_str))
                );
            }
        }
        if let Some((clock, right)) = rest.split_once(" on the last day of ") {
            let (m_str, tz) = split_tz_tail(right);
            return format!(
                "О {clock} в останній день {}{tz}",
                translate_months_str_gen_uk(m_str)
            );
        }
        if let Some((clock, right)) = rest.split_once(" on day ") {
            if let Some((days, months)) = right.split_once(" of ") {
                let (m_str, tz) = split_tz_tail(months);
                return format!(
                    "О {clock} {days}-го числа ({}){tz}",
                    translate_months_str_gen_uk(m_str)
                );
            }
        }
        if let Some((clock, date)) = rest.split_once(" on ") {
            return format!("О {clock}, {date}");
        }
    }
    s.to_string()
}

fn split_tz_tail(s: &str) -> (&str, &str) {
    if let Some(idx) = s.rfind(" (") {
        if s.ends_with(')') {
            return (&s[..idx], &s[idx..]);
        }
    }
    (s, "")
}

pub fn format_exported_files(names: &[String]) -> String {
    if is_uk() {
        format!("Експортовані файли завдання:\n{}", names.join("\n"))
    } else {
        format!("Exported task files:\n{}", names.join("\n"))
    }
}

pub fn format_nothing_else_changed(err: &str) -> String {
    let e_tr = translate_error(err);
    if is_uk() {
        format!("{e_tr}\n\nБільше нічого не змінено.")
    } else {
        format!("{e_tr}\n\nNothing else was changed.")
    }
}

pub fn format_unit_not_found(name: &str) -> String {
    if is_uk() {
        format!("Файл юніта для «{name}» не знайдено.")
    } else {
        format!("The unit file of {name} was not found.")
    }
}

pub fn format_unit_open_err(e: &std::io::Error) -> String {
    if is_uk() {
        format!("Не вдалося відкрити файл юніта: {e}")
    } else {
        format!("The unit file could not be opened: {e}")
    }
}

pub fn format_autoruns_start_err(e: &std::io::Error) -> String {
    if is_uk() {
        format!("Не вдалося запустити Автозапуск NFUA: {e}")
    } else {
        format!("NFUA Startup could not be started: {e}")
    }
}

pub fn format_about_footer(prefix: &str, log_path: &std::path::Path) -> String {
    if is_uk() {
        format!(
            "Створені тут завдання є користувацькими таймерами з назвою {prefix}*; зміни записуються до {}.",
            log_path.display()
        )
    } else {
        format!(
            "Tasks created here are user timers named {prefix}*; changes are logged to {}.",
            log_path.display()
        )
    }
}

pub fn readonly_props_reason(task: &Task) -> String {
    if !is_uk() {
        let mut r = "This task was not created in Task Scheduler: these pages are read-only. ".to_string();
        if task.kind == "logon" {
            r.push_str("Use NFUA Startup to change login programs.");
        } else if task.has_op("change") && task.kind == "cron" {
            r.push_str("Use Edit in the Inspector to modify this cron line.");
        } else if task.has_op("change") {
            r.push_str("Use Edit in the Inspector to override triggers or command via a drop-in.");
        } else {
            r.push_str("This cron file is read-only.");
        }
        if task.admin {
            r.push_str(" System tasks require confirmation and polkit authentication.");
        }
        return r;
    }

    let mut r = "Це завдання створено не в Планувальнику завдань: ці вкладки доступні лише для читання. ".to_string();
    if task.kind == "logon" {
        r.push_str("Щоб змінювати програми входу, скористайтеся Автозапуском NFUA.");
    } else if task.has_op("change") && task.kind == "cron" {
        r.push_str("Натисніть «Змінити» в інспекторі, щоб відредагувати цей рядок cron.");
    } else if task.has_op("change") {
        r.push_str("Натисніть «Змінити» в інспекторі, щоб перевизначити тригери або команду через drop-in.");
    } else {
        r.push_str("Цей файл cron доступний лише для читання.");
    }
    if task.admin {
        r.push_str(" Системні завдання вимагають підтвердження й автентифікації polkit.");
    }
    r
}

pub fn delete_question(t: &Task) -> String {
    if !is_uk() {
        if t.kind == "cron" {
            let line = t.cron.as_ref().map(|c| c.line).unwrap_or(0);
            return format!(
                "Are you sure you want to delete this task?\n\nLine {line} of your crontab is removed; a copy of the crontab is kept first."
            );
        }
        if t.owned {
            return "Are you sure you want to delete this task?".to_string();
        }
        let ud = model::unit_dir();
        if std::path::Path::new(&t.fragment).parent() == Some(ud.as_path()) {
            return format!(
                "Are you sure you want to delete this task?\n\n{} is moved to {} (its service file stays).",
                t.unit,
                model::app_data().join("deleted").display()
            );
        }
        return format!(
            "Are you sure you want to delete this task?\n\n{} comes from a package: it is masked (systemd refuses to start it) until you unmask it.",
            t.unit
        );
    }

    if t.kind == "cron" {
        let line = t.cron.as_ref().map(|c| c.line).unwrap_or(0);
        return format!(
            "Ви справді хочете видалити це завдання?\n\nРядок {line} вашого crontab буде видалено; перед цим буде збережено копію crontab."
        );
    }
    if t.owned {
        return "Ви справді хочете видалити це завдання?".to_string();
    }
    let ud = model::unit_dir();
    if std::path::Path::new(&t.fragment).parent() == Some(ud.as_path()) {
        return format!(
            "Ви справді хочете видалити це завдання?\n\n{} буде переміщено до {} (його файл служби залишиться).",
            t.unit,
            model::app_data().join("deleted").display()
        );
    }
    format!(
        "Ви справді хочете видалити це завдання?\n\n{} походить із пакета: юніт буде замасковано (systemd відмовлятиметься його запускати), доки ви його не розмаскуєте.",
        t.unit
    )
}

pub fn warning_tr(task: &Task, op: &str, tools: &Tools) -> Option<DangerWarning> {
    let orig = model::warning(task, op, tools)?;
    if !is_uk() {
        return Some(orig);
    }
    let verb = match op {
        "run" => "Запустити",
        "end" => "Зупинити",
        "enable" => "Увімкнути",
        "disable" => "Вимкнути",
        "delete" => "Видалити",
        "change" => "Змінити",
        "revert" => "Повернути початковий розклад файлу юніта для",
        _ => return Some(orig),
    };
    let q = format!("{verb} «{}»?", task.name);
    if task.kind == "cron" && task.admin {
        let etc = task.cron.as_ref().map(|c| c.etc.as_str()).unwrap_or("");
        let user = task
            .cron
            .as_ref()
            .and_then(|c| c.user.as_deref())
            .unwrap_or("root");
        let pkg = model::package_of(tools, etc);
        let mut text = format!("{q}\n\nЦе рядок системного файлу {etc}: cron запускає його від імені {user}.");
        if !pkg.is_empty() {
            text.push_str(&format!(
                " Файл належить пакету {pkg}: під час наступного оновлення dpkg запитає, чи зберегти змінений файл, чи взяти версію з пакета."
            ));
        }
        text.push_str(&format!(
            "\n\nВесь файл спершу копіюється в {}. systemd попросить ваш пароль (polkit).",
            model::app_data().join("backups").display()
        ));
        return Some(DangerWarning {
            head: "Попередження: це змінює системний файл.".to_string(),
            text,
        });
    }
    if task.kind == "timer" && task.admin {
        let what = match op {
            "run" => "запускає завдання зараз так, як його виконує система (зазвичай від root).".to_string(),
            "end" => "зупиняє запущене завдання.".to_string(),
            "enable" => "знову дозволяє запуск завдання за розкладом.".to_string(),
            "disable" => "зупиняє запуск за розкладом (до повторного увімкнення).".to_string(),
            "delete" => {
                let real = model::etc_path(&task.fragment);
                if real.starts_with("/etc/systemd/system/") {
                    format!(
                        "видаляє {real} (копія зберігається в {}; відновлення потребує прав root).",
                        model::app_data().join("deleted").display()
                    )
                } else {
                    format!(
                        "маскує таймер: файл пакета залишається, а systemd відмовляється його запускати до розмаскування (скасувати: Увімкнути після `systemctl unmask {}`).",
                        task.unit
                    )
                }
            }
            "change" => format!(
                "записує drop-in у /etc/systemd/system/{}.d/{}: початковий файл юніта не змінюється, видалення drop-in поверне все назад.",
                task.unit,
                model::DROPIN
            ),
            "revert" => "видаляє drop-in конфігурації, створені цією програмою.".to_string(),
            _ => String::new(),
        };
        let pkg = if task.fragment.starts_with("/usr/") || task.fragment.starts_with("/lib/") {
            model::package_of(tools, &task.fragment)
        } else {
            String::new()
        };
        let of_pkg = if pkg.is_empty() {
            String::new()
        } else {
            format!(" з пакета {pkg}")
        };
        let text = format!(
            "{q}\n\nЦе системне завдання{of_pkg}: ця дія {what} systemd попросить ваш пароль (polkit)."
        );
        return Some(DangerWarning {
            head: "Попередження: це змінює системне завдання.".to_string(),
            text,
        });
    }
    if task.folder == "NFUA shell" && matches!(op, "end" | "disable" | "delete" | "change") {
        let prog = task
            .actions
            .first()
            .map(crate::units::action_text)
            .unwrap_or_else(|| task.unit.clone());
        return Some(DangerWarning {
            head: "Попередження: це завдання належить оболонці NFUA.".to_string(),
            text: format!(
                "{q}\n\nВоно запускає одну з власних програм оболонки ({prog}); без нього оболонка може працювати неналежно."
            ),
        });
    }
    Some(orig)
}

pub fn format_props_title(name: &str) -> String {
    if is_uk() {
        format!("{name} — Властивості")
    } else {
        format!("{name} — Properties")
    }
}

pub fn format_edit_title(name: &str) -> String {
    if is_uk() {
        format!("Редагування: {name}")
    } else {
        format!("Edit {name}")
    }
}

pub fn format_user_account(user: &str) -> String {
    if is_uk() {
        format!("Користувач: {user} (виконується після входу в систему)")
    } else {
        format!("User account: {user} (runs when logged on)")
    }
}

pub fn format_schedule_preview(text: &str) -> String {
    if is_uk() {
        format!("Розклад: {text}")
    } else {
        format!("Schedule: {text}")
    }
}

pub fn format_cwd_tag(start_in: &str) -> String {
    if is_uk() {
        format!("  [тека: {start_in}]")
    } else {
        format!("  [cwd: {start_in}]")
    }
}

pub fn format_timer_dropin_note(where_path: &str, orig_unit: &str, is_system: bool) -> String {
    if is_uk() {
        let mut note = format!(
            "Записує drop-in до {where_path} (початковий юніт {orig_unit} залишається без змін)."
        );
        if is_system {
            note.push_str(" Системні таймери вимагають автентифікації polkit.");
        }
        note
    } else {
        let mut note = format!(
            "Writes a drop-in to {where_path} (original unit {orig_unit} is untouched)."
        );
        if is_system {
            note.push_str(" System timers require polkit authentication.");
        }
        note
    }
}

pub fn format_cron_edit_note(line: usize, system: bool, etc: &str) -> String {
    if is_uk() {
        let where_str = if system { etc } else { "вашого crontab" };
        let mut note = format!("Оновлює рядок {line} з {where_str} (перед цим створюється копія).");
        if system {
            note.push_str(" Редагування системного cron вимагає автентифікації polkit.");
        }
        note
    } else {
        let where_str = if system { etc } else { "your crontab" };
        let mut note = format!("Updates line {line} of {where_str} (backed up first).");
        if system {
            note.push_str(" System cron edits require polkit authentication.");
        }
        note
    }
}

pub fn translate_error(err: &str) -> String {
    if !is_uk() {
        return err.to_string();
    }
    if let Some(uk) = uk_fallback(err) {
        return uk.to_string();
    }
    if err == "the action needs a program" {
        return "Для дії потрібно вказати програму.".to_string();
    }
    if let Some(rest) = err.strip_prefix("the arguments cannot be read: ") {
        return format!("Не вдалося розібрати аргументи: {rest}");
    }
    if let Some(rest) = err.strip_prefix("Unknown trigger ") {
        return format!("Невідомий тригер {rest}");
    }
    if let Some(rest) = err.strip_prefix("Not a schedule line: ") {
        return format!("Некоректний рядок розкладу: {rest}");
    }
    if let Some(rest) = err.strip_prefix("Not a time span: ") {
        return format!("Некоректний інтервал часу: {rest}");
    }
    if let Some(rest) = err.strip_prefix("Unknown schedule ") {
        return format!("Невідомий розклад {rest}");
    }
    if let Some(rest) = err.strip_prefix("Not a cron schedule: ") {
        return format!("Некоректний розклад cron: {rest}");
    }
    if let Some(rest) = err.strip_prefix("Not a user name: ") {
        return format!("Некоректне ім’я користувача: {rest}");
    }
    if err.starts_with("This service runs ") && err.contains(" commands:") {
        return err
            .replace("This service runs ", "Ця служба запускає ")
            .replace(" commands: change them in its unit file.", " команд: змініть їх у її файлі юніта.");
    }
    err.to_string()
}
