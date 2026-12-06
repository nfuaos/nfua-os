//! i18n helpers for `nfua-sysprop-rs`: delegates first to `nfua_common_rs::i18n`
//! (13,245 catalog phrases across Ukrainian + 11 global languages) and supplies
//! complete Ukrainian (`"uk"`) fallbacks and plural forms for every visible label,
//! dialog, warning, and status line without mutating backend schemas or IDs.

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
        "Apply" => "Застосувати",
        "Close" => "Закрити",
        "Yes" => "Так",
        "No" => "Ні",
        "Change" => "Змінити",
        "Change it" => "Змінити",
        "Change..." => "Змінити...",
        "Settings..." => "Параметри...",
        "Configure..." => "Налаштувати...",
        "Create..." => "Створити...",
        "Rename" => "Перейменувати",
        "More..." => "Додатково...",
        "Run now" => "Запустити зараз",
        "Restart Now" => "Перезавантажити зараз",
        "Restart Later" => "Перезавантажити пізніше",
        "New" => "Створити",
        "New..." => "Створити...",
        "Edit" => "Змінити",
        "Edit..." => "Змінити...",
        "Delete" => "Видалити",
        "Move Up" => "Вгору",
        "Move Down" => "Вниз",
        "Edit text..." => "Редагувати текст...",
        "Copy To" => "Копіювати в",
        "Change Type" => "Змінити тип",
        "Services..." => "Служби...",
        "Running" => "Виконується",
        "Listening (socket)" => "Очікує (сокет)",
        "Stopped" => "Зупинено",
        "Not installed" => "Не встановлено",
        "On" => "Увімк.",
        "Off" => "Вимк.",
        "Unknown" => "Невідомо",
        "Local" => "Локальний",
        "NFUA OS" => "NFUA OS",

        // ---- Widgets text input context menu ----
        "Cut" => "Вирізати",
        "Copy" => "Копіювати",
        "Paste" => "Вставити",
        "Select All" => "Виділити все",

        // ---- Main window & tabs ----
        "System Properties" => "Властивості системи",
        "Computer Name" => "Ім'я комп'ютера",
        "Hardware" => "Обладнання",
        "Advanced" => "Додатково",
        "System Protection" => "Захист системи",
        "Remote" => "Віддалений доступ",

        // ---- Tab 0: Computer Name ----
        "Computer Identity" => "Ідентифікація комп'ютера",
        "NFUA OS uses this information to identify your computer on the network" => {
            "NFUA OS використовує ці дані для ідентифікації вашого комп'ютера в мережі"
        }
        "Description:" => "Опис:",
        "For example: \"Kitchen Computer\" or \"Studio Workstation\"." => {
            "Наприклад: «Домашній ПК» або «Робоча станція»."
        }
        "Full computer name:" => "Повне ім'я комп'ютера:",
        "Workgroup:" => "Робоча група:",
        "WORKGROUP (Samba is not set up)" => "WORKGROUP (Samba не налаштовано)",
        "Name & Workgroup Settings" => "Параметри імені та робочої групи",
        "To rename this computer or change its domain or workgroup, click Change." => {
            "Щоб перейменувати комп'ютер або змінити домен чи робочу групу, натисніть «Змінити»."
        }
        "To use a wizard to join a domain or workgroup, click Network ID." => {
            "Щоб скористатися майстром приєднання до домену або робочої групи, натисніть «Мережевий ІД»."
        }
        "Network ID..." => "Мережевий ІД...",

        // ---- Tab 1: Hardware ----
        "Device Manager" => "Диспетчер пристроїв",
        "Inspect installed hardware devices, drivers, and power states" => {
            "Перегляд встановлених пристроїв, драйверів і станів живлення"
        }
        "The Device Manager lists all the hardware devices installed on your computer. Use it to inspect properties or enable and disable devices." => {
            "Диспетчер пристроїв містить список усього обладнання комп'ютера. Використовуйте його для перегляду властивостей, увімкнення або вимкнення пристроїв."
        }

        // ---- Tab 2: Advanced ----
        "Administrator privileges are required for system-wide settings below." => {
            "Для наведених нижче загальносистемних параметрів потрібні права адміністратора."
        }
        "Performance" => "Швидкодія",
        "Visual effects, processor scheduling, memory usage, and virtual memory" => {
            "Візуальні ефекти, планування процесора, пам'ять і віртуальна пам'ять"
        }
        "User Profiles" => "Профілі користувачів",
        "Desktop settings related to your sign-in" => {
            "Параметри робочого столу, пов'язані зі входом у систему"
        }
        "Startup and Recovery" => "Завантаження та відновлення",
        "System startup, boot timer, and dual-boot clock settings" => {
            "Завантаження системи, таймер меню і годинник подвійного завантаження"
        }
        "Environment Variables..." => "Змінні середовища...",

        // ---- Tab 3: System Protection ----
        "System Restore" => "Відновлення системи",
        "Undo unwanted system changes using restore points" => {
            "Скасування небажаних змін системи за допомогою точок відновлення"
        }
        "Revert your computer to an earlier system state without affecting personal files." => {
            "Поверніть систему до попереднього стану без впливу на особисті файли."
        }
        "System Restore..." => "Відновлення системи...",
        "Protection Settings" => "Параметри захисту",
        "Available Drives and Backups" => "Доступні диски та резервні копії",
        "Protection" => "Захист",
        "System disk (system)" => "Системний диск (system)",
        "The Restore points helper is not installed yet: run its installer from the Desktop (it asks for your password once)." => {
            "Помічник точок відновлення ще не встановлено: запустіть його інсталятор з Робочого столу (пароль знадобиться один раз)."
        }
        "Change restore settings, manage disk space, and delete restore points." => {
            "Змініть параметри відновлення, керуйте місцем на диску та видаляйте точки відновлення."
        }
        "Create a restore point right now for the system disk." => {
            "Створіть точку відновлення для системного диска просто зараз."
        }
        "See what the selected backup keeps, where, and how to restore from it." => {
            "Перегляньте, що зберігає вибрана резервна копія, де вона лежить і як з неї відновитися."
        }
        "Run the selected backup right now." => "Запустити вибрану резервну копію просто зараз.",

        // ---- Tab 4: Remote ----
        "Game & Desktop Streaming Host (Sunshine)" => "Сервер трансляції ігор і стільниці (Sunshine)",
        "Stream your desktop and games over your local network with hardware encoding." => {
            "Транслюйте робочий стіл та ігри локальною мережею з апаратним кодуванням."
        }
        "Status: Not installed" => "Стан: не встановлено",
        "Not installed. No streaming ports are open by default." => {
            "Не встановлено. Порти трансляції за замовчуванням закриті."
        }
        "Install Sunshine..." => "Встановити Sunshine...",
        "Start at login" => "Запускати при вході",
        "Stop Sunshine" => "Зупинити Sunshine",
        "Start Sunshine" => "Запустити Sunshine",
        "Open Pairing Web UI..." => "Вебінтерфейс підключення...",
        "Private Firewall..." => "Брандмауер...",
        "Connect to Another PC (Moonlight)" => "Підключення до іншого ПК (Moonlight)",
        "Connect to another PC running Sunshine or a compatible host.\nStatus: Not installed" => {
            "Підключіться до іншого ПК із Sunshine або сумісним сервером.\nСтан: не встановлено"
        }
        "Open Moonlight" => "Відкрити Moonlight",
        "Install Moonlight..." => "Встановити Moonlight...",
        "Remote Desktop & SSH" => "Віддалений робочий стіл і SSH",
        "Install OpenSSH..." => "Встановити OpenSSH...",
        "Stop SSH" => "Зупинити SSH",
        "Start SSH" => "Запустити SSH",
        "Open SSH Port (22)" => "Відкрити порт SSH (22)",
        "Close SSH Port (22)" => "Закрити порт SSH (22)",
        "Open Ports..." => "Відкрити порти...",
        "Port 22/tcp: Allowed (firewall on)" => "Порт 22/tcp: Дозволено (брандмауер увімк.)",
        "Port 22/tcp: Blocked (firewall on)" => "Порт 22/tcp: Заблоковано (брандмауер увімк.)",
        "Port 22/tcp: Not filtered (firewall off)" => "Порт 22/tcp: Не фільтрується (брандмауер вимк.)",
        "Port 22/tcp: Firewall status unknown" => "Порт 22/tcp: Стан брандмауера невідомий",
        "No command found to start Sunshine." => "Не знайдено команди для запуску Sunshine.",

        // ---- Main context menu / About / Shortcuts / Exit restart ----
        "Copy computer name" => "Копіювати ім'я комп'ютера",
        "Keyboard Shortcuts" => "Клавіатурні скорочення",
        "About System Properties" => "Про «Властивості системи»",
        "Navigation" => "Навігація",
        "Next tab" => "Наступна вкладка",
        "Previous tab" => "Попередня вкладка",
        "Switch tab" => "Перемкнути вкладку",
        "Switch tabs" => "Перемкнути вкладки",
        "OK / Apply" => "ОК / Застосувати",
        "Cancel / Close" => "Скасувати / Закрити",
        "Computer Name, Hardware, Advanced, System Protection, and Remote settings." => {
            "Ім'я комп'ютера, обладнання, додаткові параметри, захист системи та віддалений доступ."
        }
        "Environment Variables (~/.config/environment.d + /etc/environment via polkit)" => {
            "Змінні середовища (~/.config/environment.d + /etc/environment через polkit)"
        }
        "Environment Variables (~/.config/environment.d + /etc/environment)" => {
            "Змінні середовища (~/.config/environment.d + /etc/environment)"
        }
        "Startup & Recovery (GRUB menu, os-prober, dual-boot clock sync)" => {
            "Завантаження та відновлення (меню GRUB, os-prober, годинник подвійного завантаження)"
        }
        "Startup & Recovery (GRUB, os-prober, dual-boot clock)" => {
            "Завантаження та відновлення (GRUB, os-prober, годинник)"
        }
        "Performance Options, Virtual Memory & CPU Security Mitigations" => {
            "Параметри швидкодії, віртуальна пам'ять і захист ЦП"
        }
        "Performance Options, Virtual Memory & CPU Mitigations" => {
            "Швидкодія, віртуальна пам'ять і захист ЦП"
        }
        "You must restart your computer to apply these changes" => {
            "Щоб застосувати ці зміни, потрібно перезавантажити комп'ютер"
        }
        "You must restart your computer to apply these changes." => {
            "Щоб застосувати ці зміни, потрібно перезавантажити комп'ютер."
        }
        "Before restarting, save any open files and close all programs." => {
            "Перед перезавантаженням збережіть усі відкриті файли та закрийте програми."
        }
        "The computer description was not changed.\n\nThe password window was closed, so nothing was changed." => {
            "Опис комп'ютера не змінено.\n\nВікно введення пароля було закрито, тому нічого не змінено."
        }

        // ---- Shared dialog helpers ----
        "(no change)" => "(без змін)",
        "To undo it from a text console (Ctrl+Alt+F3):" => {
            "Щоб скасувати в текстовій консолі (Ctrl+Alt+F3):"
        }
        "Nothing was changed: the password window was closed." => {
            "Нічого не змінено: вікно пароля було закрито."
        }
        "Dismissed" => "Скасовано",

        // ---- Environment Variables & Sub-dialogs ----
        "Environment Variables" => "Змінні середовища",
        "New values apply to programs started after you sign out and back in." => {
            "Нові значення діятимуть для програм, запущених після повторного входу."
        }
        "System variables" => "Системні змінні",
        "Variable" => "Змінна",
        "Value" => "Значення",
        "Where does each variable come from?" => "Звідки походить кожна змінна?",
        "Variables of this session" => "Змінні цього сеансу",
        "Every variable programs started from the desktop get now, and the files or programs that set it. Greyed in the lists = set by the sign-in or another app." => {
            "Усі змінні, які зараз отримують програми з робочого столу, та файли чи програми, що їх задають. Сірим у списках — задані входом або іншою програмою."
        }
        "Active Session Variables" => "Активні змінні сеансу",
        "Comes from" => "Джерело",
        "Variable name:" => "Ім'я змінної:",
        "Variable value:" => "Значення змінної:",
        "A variable name has letters, digits and _ only, and does not start with a digit." => {
            "Ім'я змінної може містити лише латинські літери, цифри та _ і не може починатися з цифри."
        }
        "Use ${NAME} (or %NAME%) for another variable's value; $$ for a dollar sign." => {
            "Використовуйте ${NAME} (або %NAME%) для підстановки іншої змінної; $$ для знака долара."
        }
        "A system variable is read by the sign-in as it is: no $, quotes or backslashes." => {
            "Системна змінна зчитується при вході безпосередньо: без $, лапок і зворотних похилих рисок."
        }
        "Edit environment variable" => "Зміна змінної середовища",
        "Folders below the greyed row are searched after the system's." => {
            "Пошук у теках нижче сірого рядка виконується після системних."
        }
        "your user variables (only systemd services get it: programs started from the desktop keep the session's own value)" => {
            "ваші змінні користувача (отримають лише служби systemd; програми робочого столу збережуть власне значення сеансу)"
        }
        "your user variables (every program you start)" => {
            "ваші змінні користувача (кожна запущена вами програма)"
        }
        "/etc/environment: every account, sudo and ssh sign-ins" => {
            "/etc/environment: усі облікові записи, входи через sudo і ssh"
        }
        "It takes effect at the next sign-in." => "Набуде чинності після наступного входу.",
        "Change the system environment variables?" => "Змінити системні змінні середовища?",
        "System variables are in /etc/environment: every account on this PC gets them at sign-in, and so do sudo and ssh sign-ins (system services keep their own)." => {
            "Системні змінні містяться в /etc/environment: кожен обліковий запис на цьому ПК отримує їх під час входу, як і сеанси sudo та ssh (системні служби мають власні)."
        }
        "A copy of the file is kept first (/var/lib/nfua-sysprop/backups)." => {
            "Перед зміною зберігається резервна копія файлу (/var/lib/nfua-sysprop/backups)."
        }
        "You are asked for your password next." => "Далі система запитає ваш пароль.",

        // ---- Startup & Recovery dialog ----
        "The installed System Properties helper is older than this window." => {
            "Встановлений помічник властивостей системи старіший за це вікно."
        }
        "os-prober is not installed (package os-prober)." => {
            "os-prober не встановлено (пакет os-prober)."
        }
        "os-prober found no other system the last time the boot menu was made." => {
            "os-prober не знайшов інших систем під час останньої побудови меню завантаження."
        }
        "Off: other systems are not added to the boot menu." => {
            "Вимкнено: інші системи не додаються до меню завантаження."
        }
        "What os-prober put into the boot menu shows once the helper can read it." => {
            "Записи os-prober у меню завантаження з'являться, щойно помічник зможе їх прочитати."
        }
        "The list then shows only while you hold Esc as the PC starts." => {
            "Тоді список показується лише за утримання клавіші Esc під час запуску ПК."
        }
        "Default operating system:" => "Операційна система за замовчуванням:",
        "System startup" => "Завантаження системи",
        "Time to display list of OSes:" => "Час показу списку ОС:",
        "Time for recovery options:" => "Час показу параметрів відновлення:",
        "seconds" => "сек.",
        "Show other operating systems at startup" => "Показувати інші ОС під час запуску",
        "Look for them now..." => "Знайти їх зараз...",
        "Dual-boot systems may keep the hardware clock in local time while Linux uses UTC; when they differ, the clock is hours off after switching. For UTC, import the saved file and restart." => {
            "У подвійному завантаженні інша ОС може зберігати апаратний годинник у місцевому часі, а Linux — у UTC; через це час відрізняється на кілька годин. Для UTC імпортуйте збережений файл і перезавантажтеся."
        }
        "Hardware clock in UTC (requires RealTimeIsUniversal on the other OS)" => {
            "Апаратний годинник у UTC (потрібно RealTimeIsUniversal в іншій ОС)"
        }
        "Dual boot: keep the clock in step" => "Подвійне завантаження: синхронізація годинника",
        "Hardware clock in local time" => "Апаратний годинник у місцевому часі",
        "Save registry file..." => "Зберегти файл реєстру...",
        "System failure" => "Збій системи",
        "Write an event to the system log" => "Записати подію до системного журналу",
        "Automatically restart" => "Виконати автоматичне перезавантаження",
        "Write debugging information" => "Запис налагоджувальної інформації",
        "Automatic memory dump" => "Автоматичний дамп пам'яті",
        "Dump file:" => "Файл дампа:",
        "Overwrite any existing file" => "Перезаписувати наявний файл",
        "Disable automatic deletion when disk space is low" => {
            "Не видаляти автоматично за нестачі місця на диску"
        }
        "kdump is not installed, so Linux keeps no crash dumps here; after a kernel panic the PC restarts as the kernel decides." => {
            "kdump не встановлено, тому дампів аварій тут немає; після паніки ядра ПК перезавантажується за правилами ядра."
        }
        "Show changes..." => "Показати зміни...",
        "The file was not saved." => "Файл не збережено.",
        "os-prober found no other operating system on this PC's drives." => {
            "os-prober не знайшов інших операційних систем на дисках цього ПК."
        }
        "os-prober could not look for other systems." => {
            "os-prober не зміг знайти інші системи."
        }
        "What OK would write to /etc/default/grub (then update-grub rebuilds the boot menu; it also looks for other systems with os-prober):" => {
            "Що буде записано в /etc/default/grub після натискання ОК (далі update-grub перебудує меню завантаження та перевірить інші системи через os-prober):"
        }
        "Change how the hardware clock keeps time?" => {
            "Змінити режим апаратного годинника?"
        }
        "Some operating systems read the hardware clock as local time, Linux as UTC (world time). When they disagree, the clock is off by your time zone's hours after switching systems." => {
            "Деякі ОС зчитують апаратний годинник як місцевий час, а Linux — як UTC. Коли режими різні, час після перемикання систем зсувається на часовий пояс."
        }
        "Hardware clock in local time: another OS then shows the right time with no change there." => {
            "Апаратний годинник у місцевому часі: інша ОС показуватиме правильний час без додаткових налаштувань."
        }
        "Hardware clock in UTC: another OS needs the registry file (RealTimeIsUniversal=1), or its clock is off by your time zone's hours." => {
            "Апаратний годинник у UTC: для іншої ОС потрібен файл реєстру (RealTimeIsUniversal=1), інакше час зсунеться на години часового поясу."
        }
        "You are asked for your password (timedated)." => "Система запитає пароль (timedated).",
        "Now: UTC, as Linux keeps it; dual-boot OS needs RealTimeIsUniversal=1 to agree." => {
            "Зараз: UTC (стандарт Linux; іншій ОС потрібне RealTimeIsUniversal=1)."
        }
        "The hardware clock keeps UTC now. Save the registry file with \"Save registry file...\" below; OK closes this window." => {
            "Апаратний годинник тепер працює в UTC. Збережіть файл реєстру кнопкою «Зберегти файл реєстру...» нижче; ОК закриє це вікно."
        }
        "The hardware clock now keeps UTC.\n\nSave the registry file (the button in this dialog) and import it in the other OS, or its clock is off after the next switch." => {
            "Апаратний годинник тепер працює в UTC.\n\nЗбережіть файл реєстру (кнопка у цьому вікні) та імпортуйте його в іншій ОС, інакше її годинник показуватиме хибний час."
        }
        "Change how this PC starts?" => "Змінити параметри запуску цього ПК?",
        "A wrong default can start another system instead of this one." => {
            "Неправильний вибір за замовчуванням може запустити іншу систему замість цієї."
        }
        "/etc/default/grub is copied first; update-grub then rebuilds the boot menu, and if it fails both files are put back." => {
            "/etc/default/grub спершу резервується; далі update-grub перебудовує меню завантаження, і в разі помилки обидва файли відновлюються."
        }
        "You are asked for your password every time." => "Пароль запитується кожного разу.",
        "The boot menu was rebuilt." => "Меню завантаження перебудовано.",

        // ---- Performance Options + Virtual Memory + Mitigations ----
        "All visual effects apply live with zero full-screen compositor overhead — fullscreen games stay at native latency." => {
            "Усі візуальні ефекти застосовуються миттєво без навантаження від повноекранного композитора — повноекранні ігри зберігають нативну затримку."
        }
        "Virtual Memory" => "Віртуальна пам'ять",
        "Automatically manage paging file size for all drives" => {
            "Автоматично керувати розміром файлу довантаження для всіх дисків"
        }
        "Paging file size for each drive" => "Розмір файлу довантаження для кожного диска",
        "Drive [Volume Label]" => "Диск [мітка тому]",
        "Paging File Size (MB)" => "Файл довантаження (МБ)",
        "Custom size:" => "Користувацький розмір:",
        "System managed size" => "Розмір визначається системою",
        "No paging file" => "Без файлу довантаження",
        "Total paging file size for all drives" => "Загальний розмір файлу довантаження для всіх дисків",
        "Minimum allowed:" => "Мінімально допустимо:",
        "Recommended:" => "Рекомендовано:",
        "Currently allocated:" => "Зараз виділено:",
        "Swappiness / page-cluster:" => "Swappiness / page-cluster:",
        "Swap is tuned by hand; it is shown here, not changed." => {
            "Область підкачування налаштовано вручну; тут вона лише відображається."
        }
        "Performance Options" => "Параметри швидкодії",
        "Visual Effects" => "Візуальні ефекти",
        "Data Execution Prevention" => "Запобігання виконанню даних",
        "CPU Mitigations" => "Захист ЦП",
        "Select settings for the appearance and performance of NFUA OS on this computer" => {
            "Виберіть параметри оформлення та швидкодії NFUA OS для цього комп'ютера"
        }
        "Let NFUA OS choose what's best for my computer" => {
            "Дозволити NFUA OS обрати найкращі параметри"
        }
        "Adjust for best appearance" => "Забезпечити найкращий вигляд",
        "Adjust for best performance" => "Забезпечити найкращу швидкодію",
        "Custom:" => "Особливі параметри:",
        "Smooth edges of screen fonts" => "Згладжувати нерівності екранних шрифтів",
        "Rounded window corners" => "Заокруглені кути вікон",
        "Animate windows with Crisp Springs motion" => "Плавна пружинна анімація вікон Crisp Springs",
        "Snap windows automatically when dragged to screen edges" => {
            "Автоматично прикріплювати вікна при перетягуванні до країв екрана"
        }
        "Show Snap Assist to tile neighboring windows" => {
            "Показувати підказки розміщення сусідніх вікон"
        }
        "Show top-edge Snap Layouts bar when dragging windows" => {
            "Показувати верхню панель макетів при перетягуванні вікон"
        }
        "Show Snap Layouts grid when hovering Maximize" => {
            "Показувати сітку макетів при наведенні на «Розгорнути»"
        }
        "Hold Shift while dragging for power layout zones" => {
            "Утримувати Shift при перетягуванні для розширених зон макета"
        }
        "Resize adjacent snapped windows together" => {
            "Змінювати розмір суміжних прикріплених вікон разом"
        }
        "Remember last window position and size" => {
            "Запам'ятовувати останню позицію та розмір вікон"
        }
        "Show live window preview thumbnails on taskbar hover" => {
            "Показувати ескізи вікон при наведенні на панель завдань"
        }
        "Show thumbnails instead of icons on the desktop" => {
            "Показувати ескізи замість значків на робочому столі"
        }
        "Show content previews on folder icons" => {
            "Показувати попередній перегляд вмісту на значках тек"
        }
        "Use drop shadows for icon labels on the desktop" => {
            "Відкидати тіні підписів значків на робочому столі"
        }
        "Modern Titanium Neon shell style" => "Сучасний стиль оболонки Titanium Neon",
        "Processor scheduling" => "Розподіл ресурсів процесора",
        "Choose how to allocate processor resources." => {
            "Виберіть спосіб розподілу ресурсів процесора."
        }
        "Adjust for best performance of:" => "Оптимізувати швидкодію для:",
        "Programs" => "Програм",
        "Background services" => "Фонових служб",
        "Virtual memory" => "Віртуальна пам'ять",
        "A paging file is an area on the hard disk that NFUA OS uses as if it were RAM." => {
            "Файл довантаження (підкачування) — це область пам'яті, яку NFUA OS використовує як додаткову ОЗП."
        }
        "Data Execution Prevention (DEP)" => "Запобігання виконанню даних (DEP)",
        "Helps protect memory against damage from unauthorized code execution" => {
            "Допомагає захистити пам'ять від виконання несанкціонованого коду"
        }
        "Turn on DEP for essential NFUA OS programs and services only" => {
            "Увімкнути DEP лише для основних програм і служб NFUA OS"
        }
        "Turn on DEP for all programs and services except those I select:" => {
            "Увімкнути DEP для всіх програм і служб, крім вибраних:"
        }
        "Your computer's processor supports hardware-based DEP (the NX bit), and Linux uses it for all programs." => {
            "Процесор комп'ютера підтримує апаратний DEP (біт NX), і Linux використовує його для всіх програм."
        }
        "The NX bit was not found in /proc/cpuinfo." => "Біт NX не знайдено у /proc/cpuinfo.",
        "CPU security mitigations status" => "Стан апаратних заходів безпеки ЦП",
        "Boot policy (/etc/default/grub.d/60-nfua-mitigations.cfg)" => {
            "Політика завантаження (/etc/default/grub.d/60-nfua-mitigations.cfg)"
        }
        "On — Safe Default (recommended)" => "Увімкнено — безпечно за замовчуванням (рекомендовано)",
        "Off — Max Performance (mitigations=off)" => {
            "Вимкнено — максимальна швидкодія (mitigations=off)"
        }
        "Trade-off disclosure: Disabling CPU mitigations stops hardware and kernel protections against speculative-execution and side-channel leaks. Changes require a reboot and administrator password." => {
            "Попередження: вимкнення заходів безпеки ЦП відключає захист від атак спекулятивного виконання та сторонніх каналів. Потрібні пароль адміністратора та перезавантаження."
        }
        "Kernel CPU Vulnerability Status" => "Стан вразливостей ЦП у ядрі",
        "Vulnerability" => "Вразливість",
        "Status" => "Стан",
        "CPU Security Mitigations" => "Захист безпеки ЦП",
        "Enable CPU security mitigations (Safe Default)?" => {
            "Увімкнути заходи безпеки ЦП (безпечно за замовчуванням)?"
        }
        "Disable CPU security mitigations (mitigations=off)?" => {
            "Вимкнути заходи безпеки ЦП (mitigations=off)?"
        }
        "CPU speculative-execution mitigations will be restored to their safe defaults at the next boot." => {
            "Захист від спекулятивного виконання ЦП буде відновлено під час наступного завантаження."
        }
        "Disabling mitigations removes speculative-execution protections to maximize CPU speed. Never run untrusted code in this mode." => {
            "Вимкнення знімає захист від спекулятивного виконання задля максимальної швидкості ЦП. Ніколи не запускайте недовірений код у цьому режимі."
        }
        "Creates an atomic backup and runs update-grub (auto-rollback on error)." => {
            "Створює атомарну резервну копію та запускає update-grub (автовідкат у разі помилки)."
        }
        "Requires administrator authentication and a computer restart to take effect." => {
            "Вимагає автентифікації адміністратора та перезавантаження комп'ютера."
        }

        // ---- User Profiles Dialog ----
        "User profiles contain settings for desktops and other information related to your sign-in. A different profile can be created on each computer you use, or you can select a roaming profile." => {
            "Профілі користувачів містять параметри стільниць та інші відомості для входу. Для кожного комп'ютера можна створити окремий або переміщуваний профіль."
        }
        "Profiles stored on this computer" => "Профілі, збережені на цьому комп'ютері",
        "Name" => "Ім'я",
        "Size" => "Розмір",
        "Type" => "Тип",
        "Modified" => "Змінено",
        "To create new user accounts, open User Accounts in Control Panel." => {
            "Щоб створити нові облікові записи, відкрийте «Облікові записи» на панелі керування."
        }

        // ---- Computer Name / Domain Changes ----
        "Computer Name/Domain Changes" => "Зміна імені комп'ютера або домену",
        "The new computer name may contain only letters (a-z, A-Z), numbers (0-9) and hyphens (-), may not start or end with a hyphen and may not be only numbers." => {
            "Нове ім'я комп'ютера може містити лише латинські літери (a-z, A-Z), цифри (0-9) та дефіс (-), не може починатися чи закінчуватися дефісом або складатися лише з цифр."
        }
        "Change the name and network identity of this computer." => {
            "Змініть ім'я та мережеву ідентифікацію цього комп'ютера."
        }
        "Member of" => "Є членом",
        "Domain:" => "Домену:",
        "DNS Suffix and NetBIOS Computer Name" => "DNS-суфікс і NetBIOS-ім'я комп'ютера",
        "This name is used for interoperability with older computers and services (Samba's folder sharing)." => {
            "Це ім'я використовується для сумісності зі старішими комп'ютерами та службами (спільні теки Samba)."
        }
        "A copy of /etc/hostname and /etc/hosts is kept first; you are asked for your password." => {
            "Спершу зберігається копія /etc/hostname і /etc/hosts; система запитає ваш пароль."
        }

        _ => key,
    }
}

pub fn tr_dyn<'a>(s: &'a str) -> Cow<'a, str> {
    let cat = nfua_common_rs::i18n::tr_dyn(s);
    if cat.as_ref() != s {
        return cat;
    }
    if !is_uk() {
        return Cow::Borrowed(s);
    }
    let tr_s = tr_exact_uk(s);
    if tr_s != s {
        return Cow::Borrowed(tr_s);
    }
    if let Some(rest) = s.strip_prefix("Compressed swap in RAM (").and_then(|x| x.strip_suffix(')')) {
        return Cow::Owned(format!("Стиснена підкачка в ОЗП ({rest})"));
    }
    if let Some(rest) = s.strip_suffix(" on the system drive") {
        return Cow::Owned(format!("{rest} на системному диску"));
    }
    if let Some(rest) = s.strip_suffix(" (yours)") {
        return Cow::Owned(format!("{rest} (ваш)"));
    }
    if let Some(rest) = s.strip_prefix("Managed by ") {
        return Cow::Owned(format!("Керується: {rest}"));
    }
    if let Some(rest) = s.strip_prefix("Set by ") {
        return Cow::Owned(format!("Задано: {rest}"));
    }
    if let Some(rest) = s.strip_prefix("From the package file ") {
        if let Some((p, _)) = rest.split_once(": set a system variable of the same name to override it") {
            return Cow::Owned(format!("З файлу пакета {p}: створіть однойменну системну змінну, щоб перевизначити її"));
        }
    }
    Cow::Borrowed(s)
}

fn tr_exact_uk(s: &str) -> &str {
    match s {
        "The System Properties helper is not installed: run nfua-sysprop's installer." => {
            "Помічник властивостей системи не встановлено: запустіть інсталятор nfua-sysprop."
        }
        "Started from an automation session (agent marker variables): this window only shows the settings. To change something, open System Properties from the Start menu, the Control Panel or the Run box (sysdm.cpl)." => {
            "Запущено із сеансу автоматизації: це вікно працює лише для перегляду. Щоб змінити параметри, відкрийте «Властивості системи» з меню Пуск, Панелі керування або вікна «Виконати» (sysdm.cpl)."
        }
        "Read-only mode ($NFUA_SYSPROP_READONLY): nothing is changed." => {
            "Режим лише для читання ($NFUA_SYSPROP_READONLY): зміни заборонені."
        }
        "Inside a test harness only the stand-in services may be changed." => {
            "У тестовому середовищі дозволено змінювати лише імітовані служби."
        }
        "On — Safe Default" => "Увімкнено — безпечно за замовчуванням",
        "Off — Max Performance" => "Вимкнено — максимальна швидкодія",
        "LightDM, at sign-in" => "LightDM, при вході",
        "your account (/etc/passwd), at sign-in" => "ваш обліковий запис (/etc/passwd), при вході",
        "your account, at sign-in" => "ваш обліковий запис, при вході",
        "systemd-logind, at sign-in" => "systemd-logind, при вході",
        "LightDM (the chosen session)" => "LightDM (обраний сеанс)",
        "systemd (the user's session bus)" => "systemd (шина сеансу користувача)",
        "startxfce4 / Xsession" => "startxfce4 / Xsession",
        "startxfce4 / Xsession (60x11-common_xdg_path)" => "startxfce4 / Xsession (60x11-common_xdg_path)",
        "the shell" => "оболонка",
        "your language setting (/etc/default/locale, ~/.pam_environment)" => {
            "налаштування мови (/etc/default/locale, ~/.pam_environment)"
        }
        "your language setting" => "налаштування мови",
        "the SSH agent (Xsession 90x11-common_ssh-agent / gnome-keyring)" => {
            "SSH-агент (Xsession 90x11-common_ssh-agent / gnome-keyring)"
        }
        "the GPG agent" => "GPG-агент",
        "a program started before this one (not in any sign-in file)" => {
            "програма, запущена раніше за цю (не у файлах входу)"
        }
        "Settings > Display > Scale and layout (~/.xsessionrc)" => {
            "Параметри > Дисплей > Масштаб і макет (~/.xsessionrc)"
        }
        "~/.xsessionrc: the Qt look (qt6ct), kept by the coordinator" => {
            "~/.xsessionrc: оформлення Qt (qt6ct), підтримується координатором"
        }
        other => tr_if_known_key(other),
    }
}

fn tr_if_known_key(s: &str) -> &str {
    match s {
        "Install OpenSSH..." => tr("Install OpenSSH..."),
        "Stop SSH" => tr("Stop SSH"),
        "Start SSH" => tr("Start SSH"),
        "Open SSH Port (22)" => tr("Open SSH Port (22)"),
        "Close SSH Port (22)" => tr("Close SSH Port (22)"),
        "Open Ports..." => tr("Open Ports..."),
        "Port 22/tcp: Allowed (firewall on)" => tr("Port 22/tcp: Allowed (firewall on)"),
        "Port 22/tcp: Blocked (firewall on)" => tr("Port 22/tcp: Blocked (firewall on)"),
        "Port 22/tcp: Not filtered (firewall off)" => tr("Port 22/tcp: Not filtered (firewall off)"),
        "Port 22/tcp: Firewall status unknown" => tr("Port 22/tcp: Firewall status unknown"),
        "Unknown" => tr("Unknown"),
        "Running" => tr("Running"),
        "On" => tr("On"),
        "Off" => tr("Off"),
        "Local" => tr("Local"),
        _ => s,
    }
}

pub fn format_size(bytes: u64) -> String {
    let raw = crate::sysinfo::format_size(bytes);
    if !is_uk() {
        return raw;
    }
    if let Some(n) = raw.strip_suffix(" GB") {
        format!("{n} ГБ")
    } else if let Some(n) = raw.strip_suffix(" MB") {
        format!("{n} МБ")
    } else if let Some(n) = raw.strip_suffix(" KB") {
        format!("{n} КБ")
    } else if let Some(n) = raw.strip_suffix(" B") {
        format!("{n} Б")
    } else {
        raw
    }
}

pub fn mb_unit() -> &'static str {
    if is_uk() { "МБ" } else { "MB" }
}

pub fn unit_priority(mb: u64, priority: i32) -> String {
    if is_uk() {
        format!("{mb} МБ (пріоритет {priority})")
    } else {
        format!("{mb} (priority {priority})")
    }
}

pub fn restore_detail_tr(st: &serde_json::Value) -> String {
    if !is_uk() {
        return crate::sysinfo::restore_detail(st);
    }
    if let Some(err) = st.get("error").and_then(serde_json::Value::as_str) {
        return format!("Точки відновлення не відповідають: {err}");
    }
    let prot = st.get("protection").and_then(serde_json::Value::as_bool).unwrap_or(false);
    let n = st.get("points").and_then(serde_json::Value::as_u64).unwrap_or(0);
    let mut text = if !prot && n == 0 {
        "Захист вимкнено: точки відновлення не створюються.".to_string()
    } else if n == 0 {
        "Точок відновлення ще немає.".to_string()
    } else {
        let used = st
            .get("used_bytes")
            .and_then(serde_json::Value::as_u64)
            .map(format_size)
            .unwrap_or_else(|| "розмір ще не виміряно".into());
        let noun = uk_plural(n as usize, "точка відновлення", "точки відновлення", "точок відновлення");
        let mut s = format!("{n} {noun}, використано {used}");
        if let Some(new) = st.get("newest").and_then(serde_json::Value::as_object) {
            let when = new
                .get("time")
                .and_then(serde_json::Value::as_f64)
                .map(crate::sysinfo::format_timestamp)
                .or_else(|| new.get("created").and_then(serde_json::Value::as_str).map(String::from))
                .unwrap_or_default();
            let desc = new.get("description").and_then(serde_json::Value::as_str).unwrap_or("");
            s.push_str(&format!("; найновіша: {when} {desc}"));
        }
        format!("{}.", s.trim_end())
    };
    if let Some(id) = st
        .get("pending")
        .and_then(|p| p.get("id"))
        .and_then(serde_json::Value::as_str)
    {
        text.push_str(&format!("\nВідновлення до {id} запуститься при наступному старті."));
    }
    if !crate::sysinfo::restore_helper_ok(st) {
        text.push('\n');
        text.push_str(tr(crate::sysinfo::RESTORE_NO_HELPER));
    }
    text
}

pub fn source_list_tr(from: &str) -> String {
    if !is_uk() {
        return from.to_string();
    }
    from.split("; ")
        .map(|part| tr_dyn(part).into_owned())
        .collect::<Vec<_>>()
        .join("; ")
}

pub fn helper_reason_tr(raw: &str) -> String {
    if !is_uk() {
        return raw.to_string();
    }
    let clean = raw
        .trim_end()
        .strip_suffix(" (it reads the boot menu, which only root may read, and changes it).")
        .unwrap_or(raw);
    let head = tr_dyn(clean);
    let head_t = head.trim_end().trim_end_matches('.');
    format!("{head_t} (він читає та змінює меню завантаження, доступне лише root).")
}

pub fn risk_words_tr(kind: crate::rules::RiskKind, name: &str) -> (String, &'static str) {
    if !is_uk() {
        let (a, b) = kind.words(name);
        return (a, b);
    }
    match kind {
        crate::rules::RiskKind::Session => (
            format!("{name} задається самим входом у систему (LightDM, systemd, ваш обліковий запис)."),
            "Якщо значення хибне, наступний вхід може не відкрити жодного вікна або втратити ваші теки.",
        ),
        crate::rules::RiskKind::Loader => (
            format!("{name} змушує програми спершу завантажувати або виконувати додатковий код (бібліотеку, модуль, плагін чи скрипт)."),
            "Помилковий код може заблокувати запуск програм, sudo і вхід у систему та виконується з правами кожного користувача.",
        ),
        crate::rules::RiskKind::Path => (
            format!("{name} визначає, де система шукає всі команди."),
            "Без /usr/bin і /bin не працюватимуть вхід, sudo та більшість команд; зайва або відносна тека попереду може підмінити системні утиліти, зокрема для root.",
        ),
    }
}
