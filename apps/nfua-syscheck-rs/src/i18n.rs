//! Localization helpers (`uk` + `en` + NFUA OS 12-language catalog delegation) for `nfua-syscheck-rs`.
//!
//! Only rendered GUI / desktop-notification display strings are localized here; backend scan structs,
//! `--json` schemas, CLI flags, and unit-tested backend strings stay canonical English.

use crate::audio_net::AudioNetScan;
use crate::checkup::{self, Overall, Report, Status, STEP_COUNT};
use crate::eac::{EacGate, EacScan};
use crate::esports_grade::{EsportsGradeReport, LatencyCheck};
use crate::gpu_display::{GpuDisplayScan, QuickVramTestResult};
use crate::hw_audit::HwAuditScan;
use crate::processes::ProcessScan;
use crate::shell_report::ShellScan;
use crate::storage_mem::{QuickRamTestResult, StorageMemScan};
use crate::stress::{self, StressKind};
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

pub fn uk_plural(n: i64, one: &'static str, few: &'static str, many: &'static str) -> &'static str {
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
        // Window, Chrome & Navigation
        "System Check" => "Перевірка системи",
        "Health Diagnostics" => "Діагностика справності",
        "NFUA OS" => "NFUA OS",
        "Processes, GPU & Gaming" => "Процеси, GPU та ігри",
        "Graphics, Display & Video" => "Графіка, дисплей і відео",
        "Audio & Network" => "Аудіо та мережа",
        "Storage, Memory & Packages" => "Диски, пам'ять і пакунки",
        "Shell Integrity & Export" => "Цілісність оболонки й звіт",
        "Stress & Stability" => "Стрес-тест і стабільність",
        "Full PC Checkup" => "Повна перевірка ПК",
        "Shell Integrity & Support Export" => "Цілісність оболонки та експорт звіту",
        "Stress & Stability Lab" => "Лабораторія навантаження та стабільності",
        "1-Click Full PC Checkup" => "Повна перевірка ПК в 1 клік",

        // Badges & Categories
        "PASS" => "ПРОЙДЕНО",
        "WARN" => "УВАГА",
        "FAIL" => "ЗБІЙ",
        "INFO" => "ІНФО",
        "ISSUE" => "ПРОБЛЕМА",
        "SKIP" => "ПРОПУСК",
        "SCAN" => "СКАН",
        "SCORE" => "БАЛ",
        "Processes" => "Процеси",
        "Hardware" => "Обладнання",
        "Graphics" => "Графіка",
        "VRAM" => "Відеопам'ять",
        "Display" => "Дисплей",
        "Audio" => "Аудіо",
        "Bluetooth" => "Bluetooth",
        "Network" => "Мережа",
        "Storage" => "Сховище",
        "Memory" => "Пам'ять",
        "Shell" => "Оболонка",
        "Anti-Cheat" => "Античит",

        // Hero Banner & Filter Bar
        "Scanning…" => "Сканування…",
        "Re-run Check" => "Повторити перевірку",
        "Export Report" => "Експортувати звіт",
        "Run Check Again" => "Запустити перевірку знову",
        "Scanning System Health…" => "Перевірка стану системи…",
        "Issues Found" => "Виявлено проблеми",
        "Attention Needed" => "Потрібна увага",
        "System Healthy" => "Система справна",
        "All" => "Усі",
        "Issues" => "Проблеми",
        "Warnings" => "Попередження",
        "Passed" => "Пройдено",
        "Across all 5 diagnostic areas" => "По всіх 5 розділах діагностики",
        "No failing checks — all scanned diagnostics are clear of critical errors." => {
            "Критичних збоїв немає — усі виконані перевірки без серйозних помилок."
        }
        "No warnings detected across processes, hardware, display, audio, storage, or shell." => {
            "Попереджень не виявлено у процесах, обладнанні, дисплеї, аудіо, дисках та оболонці."
        }
        "No checks have passed yet — diagnostics may still be scanning." => {
            "Жодна перевірка ще не завершилась — сканування може тривати."
        }
        "No diagnostic checks found." => "Діагностичних перевірок не знайдено.",
        "Show All Checks" => "Показати всі перевірки",
        "Open…" => "Відкрити…",

        // Diagnostic Card Titles & Actions
        "Invisible GPU Processes & Game Leftovers" => {
            "Приховані GPU-процеси та залишки ігор"
        }
        "Re-scan" => "Пересканувати",
        "Gaming Hardware Path & Latency Audit" => {
            "Аудит ігрового обладнання та затримок"
        }
        "Gaming Hardware Path & Latency Audit (Read-Only)" => {
            "Аудит шляху ігрового обладнання та затримок (лише читання)"
        }
        "GPU Driver, Decode, Vulkan & Environment" => {
            "Драйвер ГП, декодування, Vulkan і середовище"
        }
        "2-Tier GPU VRAM Health & Memory Test" => {
            "Дворівнева діагностика та тест VRAM ГП"
        }
        "VRAM Test" => "Тест VRAM",
        "Live Display Link, DSC & Cable Telemetry" => {
            "Телеметрія каналу дисплея, DSC і кабелю"
        }
        "Live Display Link, DSC & Cable Health Telemetry" => {
            "Телеметрія каналу дисплея, DSC і стану кабелю"
        }
        "Audio Stack (PipeWire & WirePlumber)" => {
            "Аудіостек (PipeWire і WirePlumber)"
        }
        "Audio Stack (PipeWire, WirePlumber, Dummy Output, BT HFP)" => {
            "Аудіостек (PipeWire, WirePlumber, фіктивний вихід, BT HFP)"
        }
        "Restart Audio" => "Перезапустити аудіо",
        "Bluetooth Controller (Firmware & USB Radio)" => {
            "Контролер Bluetooth (прошивка й USB-радіомодуль)"
        }
        "Network Troubleshooter (Link, Router & DNS)" => {
            "Діагностика мережі (канал, роутер і DNS)"
        }
        "Network Troubleshooter (Link → Router → DNS → Internet)" => {
            "Діагностика мережі (Канал → Роутер → DNS → Інтернет)"
        }
        "Flush DNS" => "Очистити DNS",
        "Storage, TRIM, NTFS & Packages" => "Сховище, TRIM, NTFS і пакунки",
        "Check SMART" => "Перевірити SMART",
        "Repair Packages" => "Відновити пакунки",
        "3-Tier RAM Diagnostics (EDAC, MCE & Live Test)" => {
            "Трирівнева діагностика ОЗП (EDAC, MCE і живий тест)"
        }
        "3-Tier RAM Diagnostics" => "Трирівнева діагностика ОЗП",
        "Quick RAM Test" => "Швидкий тест ОЗП",
        "Shell Integrity & Failed Systemd Units" => {
            "Цілісність оболонки та проблемні юніти systemd"
        }
        "Run Doctor" => "Запустити Doctor",
        "Restart Service" => "Перезапустити службу",
        "Copy Fix Command" => "Копіювати команду виправлення",
        "Re-check" => "Перевірити ще раз",
        "Anti-Cheat Readiness (Kernel & Boot Security)" => {
            "Готовність до античитів (ядро і безпека завантаження)"
        }

        // Placeholder & Diagnostic Pending Texts
        "Scanning running processes, hidden GPU handles, and Wine/Proton helpers…" => {
            "Сканування запущених процесів, прихованих дескрипторів ГП і помічників Wine/Proton…"
        }
        "Auditing USB controller topology and PCIe link widths…" => {
            "Перевірка топології USB-контролерів і ширини ліній PCIe…"
        }
        "Inspecting DRM adapters, Vulkan ICDs, and hardware video decode…" => {
            "Перевірка адаптерів DRM, Vulkan ICD та апаратного відеодекодування…"
        }
        "Scanning kernel DRM logs and GPU VRAM RAS counters…" => {
            "Сканування DRM-журналу ядра та лічильників RAS VRAM…"
        }
        "Reading EDID, SCDC, and DPCD display link telemetry…" => {
            "Зчитування телеметрії EDID, SCDC і DPCD каналу дисплея…"
        }
        "Checking PipeWire, WirePlumber, and default audio sink…" => {
            "Перевірка PipeWire, WirePlumber і типового пристрою виведення…"
        }
        "Inspecting kernel journal for USB Bluetooth firmware lockups…" => {
            "Пошук блокувань прошивки USB Bluetooth у журналі ядра…"
        }
        "Checking network interfaces, gateway route, and DNS resolvers…" => {
            "Перевірка мережевих інтерфейсів, маршруту шлюзу та DNS-серверів…"
        }
        "Checking filesystem capacity, TRIM timer, NTFS mounts, and dpkg/apt…" => {
            "Перевірка місця у ФС, таймера TRIM, томів NTFS і dpkg/apt…"
        }
        "Checking EDAC hardware ECC counters, MCE logs, OOM kills, and DMI…" => {
            "Перевірка лічильників EDAC ECC, журналу MCE, подій OOM і DMI…"
        }
        "Running nfua-shell --doctor and checking failed systemd units…" => {
            "Виконання nfua-shell --doctor і перевірка несправних юнітів systemd…"
        }
        "Checking Secure Boot, TPM, kernel lockdown, IOMMU, kexec, and boot parameters…" => {
            "Перевірка Secure Boot, TPM, блокування ядра, IOMMU, kexec і параметрів завантаження…"
        }
        "Scanning processes and gaming hardware…" => {
            "Сканування процесів та ігрового обладнання…"
        }
        "Scanning graphics, display links, and VRAM health…" => {
            "Сканування графіки, підключень дисплея та стану VRAM…"
        }
        "Testing link, gateway, DNS, and internet reachability…" => {
            "Перевірка каналу, шлюзу, DNS і доступу до інтернету…"
        }
        "Scanning audio stack…" => "Сканування аудіопідсистеми…",
        "Scanning network configuration…" => "Сканування конфігурації мережі…",
        "Scanning storage, SMART, and package health…" => {
            "Сканування дисків, SMART і цілісності пакунків…"
        }
        "Running shell integrity checks…" => "Перевірка цілісності оболонки…",
        "Click Scan Processes to inspect hidden GPU handles, Wine/Proton orphans, and wakeups." => {
            "Натисніть «Сканувати процеси», щоб перевірити приховані дескриптори ГП, залишки Wine/Proton і пробудження."
        }
        "On-demand pattern check has not been run yet." => {
            "Перевірку шаблонів VRAM на вимогу ще не запускали."
        }
        "Live RAM pattern test has not been run yet." => {
            "Живий тест шаблонів ОЗП ще не запускали."
        }
        "Running live RAM pattern test (preserving OS headroom)…" => {
            "Виконується живий тест шаблонів ОЗП (із запасом пам'яті для ОС)…"
        }
        "Recent watchdog/cleanup history: none yet." => {
            "Недавня історія нагляду й очищення: поки порожньо."
        }
        "Recent watchdog/cleanup history:" => "Недавня історія нагляду й очищення:",

        // Card Controls & Table Headers
        "Esports Latency Grade" => "Кіберспортивний клас затримки",
        "Re-audit" => "Повторний аудит",
        "Auditing direct scanout, display sync, idle RAM, timers, CPU governor & input…" => {
            "Аудит прямого виведення, синхронізації дисплея, вільної ОЗП, таймерів, регулятора ЦП і введення…"
        }
        "Checking…" => "Перевірка…",
        "Read-only check of this PC's boot security. Click a row to show or hide its fix." => {
            "Перевірка безпеки завантаження ПК (лише читання). Натисніть рядок, щоб показати або приховати спосіб виправлення."
        }
        "Read-only check of this PC's boot security." => {
            "Перевірка безпеки завантаження цього ПК (лише читання)."
        }
        "Scan Processes" => "Сканувати процеси",
        "Close Cleanly (SIGTERM)" => "Закрити коректно (SIGTERM)",
        "Ignore App" => "Ігнорувати програму",
        "Process" => "Процес",
        "PID" => "PID",
        "Idle / CPU" => "Простій / ЦП",
        "Reason" => "Причина",
        "No stuck hidden GPU processes or orphaned helpers detected." => {
            "Завислих прихованих GPU-процесів або осиротілих модулів не виявлено."
        }
        "Device" => "Пристрій",
        "Bus / Path" => "Шина / шлях",
        "Status" => "Стан",
        "Advice" => "Порада",
        "No USB gaming peripherals or PCIe GPU/NVMe devices detected." => {
            "Ігрових USB-пристроїв або пристроїв PCIe GPU/NVMe не виявлено."
        }
        "Scan Graphics" => "Сканувати графіку",
        "Run Quick VRAM Pattern Test" => "Запустити швидкий тест VRAM",
        "Output" => "Вихід",
        "Mode" => "Режим",
        "Link Rate" => "Швидкість",
        "Compression" => "Стиснення",
        "Cable Health" => "Кабель",
        "No active display connectors reported." => "Активних відеовиходів не знайдено.",
        "Restart Audio Stack" => "Перезапустити аудіостек",
        "Test Internet Reachability" => "Перевірити інтернет",
        "Flush DNS Cache" => "Очистити кеш DNS",
        "Check SMART & Packages" => "Перевірити SMART і пакунки",
        "Run Quick Live RAM Test" => "Запустити швидкий живий тест ОЗП",
        "Cancel" => "Скасувати",
        "Boot Memory Test & Instructions" => "Тест пам'яті під час завантаження",
        "Run Shell Doctor" => "Запустити Doctor оболонки",
        "Restart Failed Shell Service" => "Перезапустити проблемну службу оболонки",
        "Opt-In Background Watchdog (0 MB Idle RAM via Systemd Timer)" => {
            "Фоновий нагляд (0 МБ у простої через таймер systemd)"
        }
        "Enable background System Check timer (every 2-3 hours; skips fullscreen games)" => {
            "Увімкнути фоновий таймер перевірки системи (кожні 2–3 год; пропускає повноекранні ігри)"
        }
        "Watchdog mode:" => "Режим нагляду:",
        "Notify in Action Center (default, safest)" => {
            "Сповіщати в Центрі дій (типово, найбезпечніше)"
        }
        "Auto-close clearly stuck idle hidden GPU apps" => {
            "Автозакривати явно завислі фонові GPU-програми"
        }
        "Privacy-Scrubbed Support Report" => "Знеособлений звіт підтримки",
        "Copy Support Report" => "Копіювати звіт підтримки",
        "Save Support Report (.txt)…" => "Зберегти звіт (.txt)…",
        "Automatically removes username, home path, hostname, LAN/host IPs, MACs, serials, UUIDs, and tokens." => {
            "Автоматично видаляє ім'я користувача, домашній каталог, ім'я хоста, IP-адреси, MAC-адреси, серійні номери, UUID і токени."
        }

        // Modals, Dialogs & About
        "OK" => "ОК",
        "Close" => "Закрити",
        "Action Completed" => "Дію виконано",
        "Save Support Report" => "Зберегти звіт підтримки",
        "Select a flagged process row first." => "Спочатку виберіть рядок виявленого процесу.",
        "Close Cleanly" => "Закрити коректно",
        "Restart" => "Перезапустити",
        "Restart PipeWire and WirePlumber now? Active audio/calls may pause briefly." => {
            "Перезапустити PipeWire та WirePlumber зараз? Відтворення аудіо або дзвінки можуть ненадовго перерватися."
        }
        "No failed user systemd units or stopped shell services detected." => {
            "Несправних юнітів systemd користувача або зупинених служб оболонки не виявлено."
        }
        "Diagnostics are scanning; please try again in a moment." => {
            "Триває діагностика; будь ласка, спробуйте за мить."
        }
        "Privacy-scrubbed Support Report copied to clipboard." => {
            "Знеособлений звіт підтримки скопійовано до буфера обміну."
        }
        "Boot Memory Test" => "Тест пам'яті під час завантаження",
        "About System Check" => "Про Перевірку системи",
        "On-demand NFUA OS health diagnostics, hardware latency audit, and opt-in background watchdog." => {
            "Діагностика справності NFUA OS на вимогу, аудит апаратних затримок і фоновий нагляд за бажанням."
        }
        "Processes, GPU & Gaming latency audit ($NFUA_SYSROOT safe)" => {
            "Аудит процесів, ГП та ігрових затримок (безпечно з $NFUA_SYSROOT)"
        }
        "2-tier GPU VRAM health & Live Display Link / DSC telemetry" => {
            "Дворівнева діагностика VRAM і телеметрія каналу дисплея / DSC наживо"
        }
        "Audio, Bluetooth & 4-step Network troubleshooter" => {
            "Усунення несправностей аудіо, Bluetooth та 4-крокова діагностика мережі"
        }
        "3-tier RAM diagnostics, storage & privacy-scrubbed Support Export" => {
            "Трирівнева діагностика ОЗП, диски й експорт знеособленого звіту"
        }
        "Stress & Stability Lab: CPU, RAM, GPU and combined power burn with thermal cutoffs" => {
            "Лабораторія стабільності: навантаження ЦП, ОЗП, ГП та сумісний тест із термолімітами"
        }
        "1 – 6" => "1 – 6",
        "Switch diagnostic tab" => "Перемкнути вкладку діагностики",
        "Esc" => "Esc",
        "Stop a running stress test" => "Зупинити активний стрес-тест",
        "F5" => "F5",
        "Run All Checks" => "Запустити всі перевірки",
        "PgUp / PgDn" => "PgUp / PgDn",
        "Scroll page" => "Прокрутити сторінку",
        "Clear filter / close menu" => "Скинути фільтр / закрити меню",

        // Full PC Checkup tab (`checkup_ui.rs`)
        "Seven checks in one go: monitor link, USB polling, mouse flatness, CPU / RAM / GPU stress, then storage health, network jitter and anti-cheat readiness. Problems are listed first, each with where to look." => {
            "Сім перевірок за один запуск: підключення монітора, опитування USB, лінійність миші, навантаження ЦП / ОЗП / ГП, стан дисків, джитер мережі та готовність до античитів. Проблеми показуються першими із підказками."
        }
        "Burn length" => "Тривалість навантаження",
        "Normal · 10 s per burn" => "Звичайний · 10 с на цикл",
        "Quick · 3 s per burn" => "Швидкий · 3 с на тест",
        "STOP" => "СТОП",
        "Run 1-Click Full PC Checkup" => "Запустити повну перевірку в 1 клік",
        "Esc or STOP ends the checkup at once." => "Esc або СТОП негайно зупиняє перевірку.",
        "Leaving this tab or closing the window stops a running checkup." => {
            "Перехід на іншу вкладку або закриття вікна зупиняє перевірку."
        }
        "Working..." => "Виконання...",
        "USB" => "USB",
        "Mouse" => "Миша",
        "CPU" => "ЦП",
        "RAM" => "ОЗП",
        "GPU" => "ГП",
        "Disk · Net" => "Диск · Мережа",
        "RUNNING" => "ТРИВАЄ",
        "What's Good · What's Off · Where to Look" => {
            "Що в нормі · Що не так · Куди дивитись"
        }
        "Results appear below as each step finishes." => {
            "Результати з'являтимуться нижче після завершення кожного кроку."
        }
        "WHAT'S OFF · WHERE TO LOOK" => "ЩО НЕ ТАК · КУДИ ДИВИТИСЬ",
        "WHAT'S GOOD" => "ЩО В НОРМІ",
        "Open →" => "Відкрити →",
        "Monitor & Cable Link" => "Монітор і кабельне з'єднання",
        "USB Ports & Polling Cleanliness" => "Порти USB і якість опитування",
        "Mouse 1:1 Flatness" => "Лінійність миші 1:1",
        "CPU Stability Burn" => "Стрес-тест стабільності ЦП",
        "RAM Bit-Flip Check" => "Перевірка бітових помилок ОЗП",
        "GPU Thermal & Shader Stress" => "Термальне й шейдерне навантаження ГП",
        "Storage SMART, Network Jitter & Anti-Cheat" => {
            "SMART дисків, джитер мережі й античит"
        }

        // Stress & Stability tab (`stress_ui.rs`)
        "Hardware Stress & Stability" => "Апаратне навантаження та стабільність",
        "Finds unstable overclocks, undervolts, memory timings and weak cooling. Every test stops itself at its thermal limit, and Esc stops it at once." => {
            "Виявляє нестабільний розгін, андервольт, таймінги пам'яті та слабке охолодження. Кожен тест автоматично зупиняється за термолімітом, а Esc перериває його миттєво."
        }
        "CPU Burn" => "Навантаження ЦП",
        "RAM Test" => "Тест ОЗП",
        "GPU Burn" => "Навантаження ГП",
        "Power (CPU+GPU)" => "Живлення (ЦП+ГП)",
        "Per-core checksum burn" => "Перевірка контрольних сум по ядрах",
        "4-pattern bit-flip verify" => "4 шаблони, перевірка бітів",
        "Offscreen shader burn" => "Позаекранний шейдер-тест",
        "CPU + GPU together" => "ЦП + ГП одночасно",
        "1 min" => "1 хв",
        "5 min" => "5 хв",
        "15 min" => "15 хв",
        "30 min" => "30 хв",
        "Manual (∞)" => "Вручну (∞)",
        "All Cores" => "Усі ядра",
        "Half Cores" => "Половина ядер",
        "Single Core" => "Одне ядро",
        "75% RAM" => "75% ОЗП",
        "Duration" => "Тривалість",
        "Cores" => "Ядра",
        "RAM slice" => "Частка ОЗП",
        "GPU cutoff" => "Поріг ГП",
        "STOP TEST" => "ЗУПИНИТИ ТЕСТ",
        "Start Test" => "Запустити тест",
        "Esc or STOP TEST ends the run and frees every thread." => {
            "Esc або ЗУПИНИТИ ТЕСТ перериває запуск і звільняє всі потоки."
        }
        "Leaving this tab or closing the window stops a running test." => {
            "Перехід на іншу вкладку або закриття вікна зупиняє запущений тест."
        }
        "CPU TEMP" => "ТЕМП. ЦП",
        "CPU CLOCK" => "ЧАСТОТА ЦП",
        "MHz, average" => "МГц, середнє",
        "CPU PACKAGE" => "ПАКЕТ ЦП",
        "energy counter not readable" => "лічильник енергії недоступний",
        "watts" => "ват",
        "HW ERRORS" => "ЗБОЇ ЗАЛІЗА",
        "machine-check / ECC Δ" => "помилки MCE / ECC Δ",
        "GPU TEMP" => "ТЕМП. ГП",
        "GPU LOAD" => "ЗАВАНТ. ГП",
        "utilisation" => "завантаження",
        "GPU POWER" => "ЖИВЛЕННЯ ГП",
        "board watts" => "Вт споживання",
        "FPS" => "FPS",
        "offscreen render" => "позаекранний рендер",
        "FAN" => "ВЕНТИЛЯТОР",
        "GPU fan duty" => "оберти кулера ГП",
        "CORE / MEM" => "ЯДРО / ПАМ'ЯТЬ",
        "MHz" => "МГц",
        "THROTTLING" => "ТРОТТЛІНГ",
        "None" => "Немає",
        "clock limit reasons" => "причини зниження частот",
        "RENDERER" => "РЕНДЕРЕР",
        "Software" => "Програмний",
        "ERRORS" => "ПОМИЛКИ",
        "checksum + bit flips" => "суми + бітові збої",
        "CPU LOAD" => "ЗАВАНТ. ЦП",
        "whole system" => "уся система",
        "CHECKED BATCHES" => "ПЕРЕВІРЕНІ ПАРТІЇ",
        "vs golden checksums" => "проти еталонних сум",
        "THREADS" => "ПОТОКИ",
        "BIT-FLIP ERRORS" => "ПОМИЛКИ ІНВЕРСІЇ БІТІВ",
        "UNSTABLE RAM" => "НЕСТАБІЛЬНА ОЗП",
        "0 = pass" => "0 = норма",
        "TESTED" => "ПЕРЕВІРЕНО",
        "safe slice of free RAM" => "безпечна частка вільної ОЗП",
        "PATTERN" => "ШАБЛОН",
        "4 patterns, cycling" => "4 шаблони, циклічно",
        "PASSES" => "ПРОХОДИ",
        "completed patterns" => "завершено шаблонів",
        "BANDWIDTH" => "ПРОПУСК. ЗДАТН.",
        "Zeros / Ones" => "Нулі / Одиниці",
        "Checkerboard" => "Шахівниця",
        "Stride + Invert" => "Крок + Інверсія",
        "Random Verify" => "Випадк. перевірка",
        "Live Telemetry" => "Телеметрія наживо",
        "READY" => "ГОТОВО",
        "Choose a test and press Start Test. Live readings appear here twice a second." => {
            "Виберіть тест і натисніть «Запустити тест». Дані наживо оновлюються двічі на секунду."
        }
        "STOPPED SAFELY" => "БЕЗПЕЧНО ЗУПИНЕНО",
        "0 ERRORS — STABLE" => "0 ПОМИЛОК — СТАБІЛЬНО",
        "IDLE" => "ОЧІКУВАННЯ",
        "Elapsed 00:00" => "Минуло 00:00",
        "Duration: " => "Тривалість: ",
        "Done" => "Готово",
        "Manual — runs until stopped" => "Вручну — до зупинки",
        "Per-Core Status" => "Стан по ядрах",
        "every core matches its golden checksum" => {
            "усі ядра збігаються з еталонною контрольною сумою"
        }
        "GPU temperature (°C)" => "Температура ГП (°C)",
        "CPU temperature (°C)" => "Температура ЦП (°C)",
        "GPU load (%)" => "Завантаження ГП (%)",
        "CPU load (%)" => "Завантаження ЦП (%)",
        "History appears here while a test runs." => {
            "Графік з'явиться тут під час виконання тесту."
        }
        "All-Zeros & All-Ones" => "Усі нулі та всі одиниці",
        "Alternating Checkerboard" => "Чергування «шахівницею»",
        "64-Byte Cache-Line Stride & Inversion" => "64-байтовий крок кеш-лінії та інверсія",
        "Xoshiro256++ Random Fill + Verify" => "Випадкове заповнення Xoshiro256++ і звірка",

        // EAC titles & fixes
        "UEFI Secure Boot" => "Безпечне завантаження UEFI (Secure Boot)",
        "TPM 2.0 Device" => "Модуль TPM 2.0",
        "Measured Boot (SHA-256 PCRs)" => "Виміряне завантаження (SHA-256 PCR)",
        "Kernel Lockdown" => "Блокування ядра (Lockdown)",
        "BPF Linux Security Module" => "Модуль безпеки BPF LSM",
        "IOMMU Enabled (No Passthrough)" => "IOMMU увімкнено (без passthrough)",
        "kexec Disabled at Boot" => "kexec вимкнено під час завантаження",
        "Kernel Boot Parameters" => "Параметри завантаження ядра",
        "Enable UEFI Secure Boot in the firmware setup (UEFI / Standard mode, not CSM / Legacy)." => {
            "Увімкніть UEFI Secure Boot у налаштуваннях прошивки (режим UEFI / Standard, не CSM / Legacy)."
        }
        "Enable AMD fTPM / Intel PTT (TPM 2.0) under BIOS → Security → Trusted Computing." => {
            "Увімкніть AMD fTPM / Intel PTT (TPM 2.0) у BIOS → Security → Trusted Computing."
        }
        "Requires UEFI Secure Boot + TPM 2.0 enabled." => {
            "Потребує увімкнених UEFI Secure Boot і TPM 2.0."
        }
        "Automatically enabled when booting a signed kernel under UEFI Secure Boot." => {
            "Умикається автоматично при завантаженні підписаного ядра з UEFI Secure Boot."
        }
        "Boot an Ubuntu 26.04+ / NFUA OS kernel with BPF LSM enabled." => {
            "Завантажтеся з ядром Ubuntu 26.04+ / NFUA OS із підтримкою BPF LSM."
        }
        "Enable AMD-Vi / Intel VT-d (IOMMU) in BIOS and remove iommu=pt from kernel cmdline." => {
            "Увімкніть AMD-Vi / Intel VT-d (IOMMU) у BIOS і видаліть iommu=pt з командного рядка ядра."
        }
        "Add sysctl.kernel.kexec_load_disabled=1 to the kernel boot parameters, run sudo update-grub, and reboot." => {
            "Додайте sysctl.kernel.kexec_load_disabled=1 до параметрів завантаження ядра, виконайте sudo update-grub і перезавантажтесь."
        }
        "Copy the fix command, run it in a terminal, and reboot. It adds lockdown=integrity, sysctl.kernel.kexec_load_disabled=1, iommu.passthrough=0 and intel_iommu=on (AMD processors ignore the last one). Lockdown only loads signed kernel modules, so make sure your graphics driver is signed first." => {
            "Скопіюйте команду виправлення, виконайте її в терміналі та перезавантажтесь. Вона додає lockdown=integrity, sysctl.kernel.kexec_load_disabled=1, iommu.passthrough=0 та intel_iommu=on (процесори AMD ігнорують останній). У режимі Lockdown завантажуються лише підписані модулі ядра — переконайтесь, що драйвер графіки підписано."
        }

        // Esports titles & grades
        "Esports Ultra-Low Latency" => "Ультранизька кіберспортивна затримка",
        "Competitive Low Latency" => "Змагальна низька затримка",
        "Gaming Ready" => "Готово до ігор",
        "Standard Desktop" => "Звичайна стільниця",
        "High-Latency Stack" => "Висока затримка стека",
        "Uncomposited Direct Scanout" => "Пряме виведення без композитора",
        "Fastest Display Sync Pinning" => "Прив'язка синхронізації найшвидшого дисплея",
        "Idle RAM Footprint" => "Обсяг ОЗП у простої",
        "Zero Telemetry / Phone-Home" => "Відсутність телеметрії / збору даних",
        "CPU Governor & Timer Readiness" => "Регулятор ЦП і готовність таймерів",
        "High-Rate Mouse & Input Readiness" => "Готовність швидкої миші та введення",

        // Common static errors/messages
        "System Check advisory" => "Попередження Перевірки системи",
        _ => return None,
    })
}

pub fn severity_badge(key: &'static str) -> &'static str {
    tr(key)
}

pub fn hero_passed_pill(n: usize) -> String {
    if is_uk() {
        format!("{n} пройдено")
    } else {
        format!("{n} {}", tr("Passed"))
    }
}

pub fn hero_warnings_pill(n: usize) -> String {
    if is_uk() {
        format!(
            "{n} {}",
            uk_plural(n as i64, "попередження", "попередження", "попереджень")
        )
    } else if n == 1 {
        format!("{n} Warning")
    } else {
        format!("{n} {}", tr("Warnings"))
    }
}

pub fn hero_errors_pill(n: usize) -> String {
    if is_uk() {
        format!(
            "{n} {}",
            uk_plural(n as i64, "помилка", "помилки", "помилок")
        )
    } else if n == 1 {
        format!("{n} Error")
    } else {
        format!("{n} Errors")
    }
}

pub fn hero_scan_meta(
    scans_inflight: usize,
    last_scan_time: Option<&str>,
    total: usize,
    esports: Option<&EsportsGradeReport>,
) -> String {
    let esports_tail = esports
        .map(|eg| {
            if is_uk() {
                format!(
                    " · Кіберспортивний клас: {} ({}/100)",
                    eg.grade.as_str(),
                    eg.score
                )
            } else {
                format!(" · {}: {} ({}/100)", tr("Esports Latency Grade"), eg.grade.as_str(), eg.score)
            }
        })
        .unwrap_or_default();
    if is_uk() {
        if scans_inflight > 0 {
            format!(
                "Виконується діагностика ({scans_inflight} {})…",
                uk_plural(scans_inflight as i64, "активна", "активні", "активних")
            )
        } else if let Some(ts) = last_scan_time {
            format!(
                "Останнє сканування: {ts} · {total} {} перевірено{esports_tail}",
                uk_plural(total as i64, "пункт", "пункти", "пунктів")
            )
        } else {
            format!(
                "{total} {} діагностики готово{esports_tail}",
                uk_plural(total as i64, "перевірка", "перевірки", "перевірок")
            )
        }
    } else if scans_inflight > 0 {
        format!("Running diagnostics ({scans_inflight} active)…")
    } else if let Some(ts) = last_scan_time {
        format!("Last scan: {ts} · {total} checks verified{esports_tail}")
    } else {
        format!("{total} diagnostic checks ready{esports_tail}")
    }
}

pub fn filter_chip_label(key: &'static str, count: usize) -> String {
    format!("{} ({count})", tr(key))
}

pub fn filter_tab_hint(tab_name: &'static str) -> String {
    if is_uk() {
        format!("Вкладка: {}", tr(tab_name))
    } else {
        format!("Tab: {}", tr(tab_name))
    }
}

// ---------------------------------------------------------------------------
// Safety & Modal Translations
// ---------------------------------------------------------------------------

pub fn safety_tr(why: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(why);
    }
    if let Some(rest) = why.strip_prefix("Started from an agent session (") {
        if let Some(keys) = rest.strip_suffix("): system fixes, restarts, timer toggles, and boot-test triggers are disabled.") {
            return Cow::Owned(format!(
                "Запущено із сеансу агента ({keys}): системні виправлення, перезапуски, перемикач таймера та тест завантаження вимкнено."
            ));
        }
    }
    if why == "Read-only mode ($NFUA_SYSCHECK_READONLY): nothing is changed." {
        return Cow::Borrowed("Режим лише читання ($NFUA_SYSCHECK_READONLY): зміни заборонено.");
    }
    if why == "Test harness mode: system mutations are disabled." {
        return Cow::Borrowed("Тестовий режим: зміни в системі вимкнено.");
    }
    if why == "Could not verify process ancestor chain (/proc): refusing privileged action (fail closed)." {
        return Cow::Borrowed("Не вдалося перевірити ланцюжок батьківських процесів (/proc): привілейовану дію відхилено.");
    }
    if let Some(rest) = why.strip_prefix("Ancestor process ") {
        if let Some(hit) = rest.strip_suffix(" runs inside an agent session: refusing privileged action.") {
            return Cow::Owned(format!(
                "Батьківський процес {hit} працює в сеансі агента: привілейовану дію відхилено."
            ));
        }
    }
    Cow::Borrowed(why)
}

pub fn confirm_close_proc(name: &str, pid: i32) -> String {
    if is_uk() {
        format!("Надіслати сигнал коректного завершення (SIGTERM) процесу {name} (PID {pid})?")
    } else {
        format!("Send a clean shutdown signal (SIGTERM) to {name} (PID {pid})?")
    }
}

pub fn confirm_restart_unit(unit: &str, is_systemd_unit: bool) -> String {
    if is_uk() {
        if is_systemd_unit {
            format!("Перезапустити проблемний юніт користувача «{unit}»?")
        } else {
            format!("Перезапустити зупинену службу оболонки «{unit}»?")
        }
    } else if is_systemd_unit {
        format!("Restart failed user unit '{unit}'?")
    } else {
        format!("Restart stopped shell service '{unit}'?")
    }
}

pub fn clipboard_eac_msg(copied: bool, cmd: &str, footer_en: &str) -> String {
    let body = if is_uk() {
        if copied {
            format!("Скопійовано до буфера обміну. Закрийте це вікно, вставте команду в термінал і перезавантажте ПК:\n\n{cmd}")
        } else {
            format!("Буфер обміну недоступний. Виконайте цю команду в терміналі й перезавантажте ПК:\n\n{cmd}")
        }
    } else if copied {
        format!("Copied to clipboard. Close this message, paste the command into a terminal, then restart the PC:\n\n{cmd}")
    } else {
        format!("The clipboard is not available. Run this in a terminal, then restart the PC:\n\n{cmd}")
    };
    let footer = eac_copy_footer_tr(footer_en);
    format!("{body}{footer}")
}

pub fn saved_report_msg(ok: bool, detail: &str) -> String {
    if is_uk() {
        if ok {
            format!("Звіт підтримки збережено до {detail}")
        } else {
            format!("Не вдалося зберегти звіт підтримки: {detail}")
        }
    } else if ok {
        format!("Saved Support Report to {detail}")
    } else {
        format!("Could not save Support Report: {detail}")
    }
}

pub fn action_msg_tr(msg: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(msg);
    }
    if msg == "Refused in agent/test session." || msg == "Refused in read-only session." {
        return Cow::Borrowed("Відхилено в сеансі агента або режимі лише читання.");
    }
    if let Some(rest) = msg.strip_prefix("PID ") {
        if rest.ends_with(" failed safety gates (mapped window, tray, active CPU, protected, or ignored).") {
            let pid = rest.split_whitespace().next().unwrap_or("");
            return Cow::Owned(format!(
                "PID {pid} не пройшов перевірку безпеки (видиме вікно, трей, активне ЦП, захищений або ігнорований)."
            ));
        }
    }
    if let Some(err) = msg.strip_prefix("Failed to send SIGTERM: ") {
        return Cow::Owned(format!("Не вдалося надіслати SIGTERM: {err}"));
    }
    if let Some(rest) = msg.strip_prefix("Sent clean SIGTERM to ") {
        return Cow::Owned(format!("Надіслано коректний SIGTERM до {rest}"));
    }
    if msg == "Audio stack restarted (pipewire, pipewire-pulse, wireplumber)." {
        return Cow::Borrowed("Аудіостек перезапущено (pipewire, pipewire-pulse, wireplumber).");
    }
    if msg == "System DNS cache flushed." {
        return Cow::Borrowed("Системний кеш DNS очищено.");
    }
    if msg == "systemctl not found." {
        return Cow::Borrowed("Не знайдено systemctl.");
    }
    if msg == "resolvectl is not installed." {
        return Cow::Borrowed("resolvectl не встановлено.");
    }
    if msg == "No service selected." {
        return Cow::Borrowed("Службу не вибрано.");
    }
    if msg == "Restart failed." {
        return Cow::Borrowed("Не вдалося перезапустити.");
    }
    if let Some(e) = msg.strip_prefix("Restart failed: ") {
        return Cow::Owned(format!("Не вдалося перезапустити: {e}"));
    }
    if let Some(t) = msg.strip_prefix("Restarted user unit ") {
        return Cow::Owned(format!("Перезапущено юніт користувача {t}"));
    }
    if let Some(t) = msg.strip_prefix("Restarted ") {
        return Cow::Owned(format!("Перезапущено {t}"));
    }
    if msg == "Failed to flush DNS." {
        return Cow::Borrowed("Не вдалося очистити DNS.");
    }
    if let Some(e) = msg.strip_prefix("Failed to flush DNS: ") {
        return Cow::Owned(format!("Не вдалося очистити DNS: {e}"));
    }
    if let Some(rest) = msg.strip_prefix("Background System Check timer ") {
        if rest == "enabled." {
            return Cow::Borrowed("Фоновий таймер перевірки системи увімкнено.");
        }
        if rest == "disabled." {
            return Cow::Borrowed("Фоновий таймер перевірки системи вимкнено.");
        }
    }
    if msg == "Failed to update timer." {
        return Cow::Borrowed("Не вдалося оновити таймер.");
    }
    if let Some(e) = msg.strip_prefix("Failed to update timer: ") {
        return Cow::Owned(format!("Не вдалося оновити таймер: {e}"));
    }
    if let Some(cmd) = msg.strip_prefix("Direct pkexec elevation is disabled. Run in Terminal: ") {
        return Cow::Owned(format!(
            "Пряме підвищення прав pkexec вимкнено. Виконайте в терміналі: {cmd}"
        ));
    }
    if msg == "No memtest86+ boot entry found in /boot/grub/grub.cfg (install package memtest86+)." {
        return Cow::Borrowed("Пункт memtest86+ не знайдено у /boot/grub/grub.cfg (встановіть пакунок memtest86+).");
    }
    if let Some(rest) = msg.strip_prefix("Direct pkexec elevation is disabled. To boot '") {
        if let Some((entry, cmd)) = rest.split_once("' once, run in Terminal: ") {
            return Cow::Owned(format!(
                "Пряме підвищення прав pkexec вимкнено. Щоб завантажити «{entry}» один раз, виконайте в терміналі: {cmd}"
            ));
        }
    }
    if let Some(why) = safety_tr_opt(msg) {
        return Cow::Owned(why);
    }
    Cow::Borrowed(msg)
}

fn safety_tr_opt(msg: &str) -> Option<String> {
    match safety_tr(msg) {
        Cow::Owned(s) => Some(s),
        Cow::Borrowed(b) if b != msg => Some(b.to_string()),
        _ => None,
    }
}

pub fn watchdog_advisory_tr(count: usize, names: &[&str]) -> String {
    if is_uk() {
        format!(
            "Виявлено {count} {} GPU/ігрових процесів у простої: {}",
            uk_plural(count as i64, "прихований неактивний", "приховані неактивні", "прихованих неактивних"),
            names.join(", ")
        )
    } else {
        format!(
            "{count} idle hidden GPU/game process(es) detected: {}",
            names.join(", ")
        )
    }
}

// ---------------------------------------------------------------------------
// Tab 0: Esports Latency Grade & EAC
// ---------------------------------------------------------------------------

pub fn esports_sub_tr(r: &EsportsGradeReport) -> String {
    if is_uk() {
        format!(
            "{}/100 · {} · черга композитора: {} {}",
            r.score,
            tr(r.grade.title()),
            r.compositor_queue_frames,
            uk_plural(r.compositor_queue_frames as i64, "кадр", "кадри", "кадрів")
        )
    } else {
        format!(
            "{}/100 · {} · {}-frame compositor queue",
            r.score,
            r.grade.title(),
            r.compositor_queue_frames
        )
    }
}

pub fn esports_check_metric_tr(chk: &LatencyCheck) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(&chk.metric);
    }
    let m = chk.metric.as_str();
    match chk.id {
        "direct_scanout" => {
            if let Some(wm) = m.strip_prefix("0-frame queue · ") {
                return Cow::Owned(format!("Черга 0 кадрів · {wm}"));
            }
            if m == "Unverified (no X11)" {
                return Cow::Borrowed("Не перевірено (немає X11)");
            }
            if let Some(rest) = m.strip_prefix("Compositor ON · >=1-frame queue (") {
                if let Some(wm) = rest.strip_suffix(')') {
                    return Cow::Owned(format!("Композитор УВІМК. · черга >=1 кадр ({wm})"));
                }
            }
        }
        "display_sync" => {
            if let Some(dev_hz) = m.strip_suffix(" pinned") {
                if let Some((dev, hz)) = dev_hz.split_once(" @ ") {
                    return Cow::Owned(format!("{dev} @ {hz} закріплено"));
                }
            }
            if m == "Mixed-Hz unpinned" {
                return Cow::Borrowed("Змішана частота без прив'язки");
            }
            if let Some(rest) = m.strip_suffix(" native sync") {
                return Cow::Owned(format!("{rest} нативна синхр."));
            }
            if let Some(hz) = m.strip_suffix(" sync") {
                return Cow::Owned(format!("{hz} синхронізація"));
            }
            if m == "Headless / unverified" {
                return Cow::Borrowed("Без дисплея / не перевірено");
            }
            if m.contains("low refresh") {
                return Cow::Owned(m.replace("low refresh", "низька частота"));
            }
            if m.contains(" (max ") {
                return Cow::Owned(m.replace(" (max ", " (макс. "));
            }
        }
        "idle_ram" => {
            let s = m
                .replace("shell RSS", "RSS оболонки")
                .replace("free", "вільно")
                .replace("used", "зайнято");
            if m == "Meminfo unavailable" {
                return Cow::Borrowed("Meminfo недоступний");
            }
            return Cow::Owned(s);
        }
        "zero_telemetry" => {
            if m == "Timers unverified" {
                return Cow::Borrowed("Таймери не перевірено");
            }
            if m.starts_with("0 telemetry · ") {
                return Cow::Owned(
                    m.replace("0 telemetry · ", "0 телеметрії · ")
                        .replace("background timers", "фонових таймерів")
                        .replace("timers (heavy)", "таймерів (навантаження)")
                        .replace("timers", "таймерів"),
                );
            }
            if let Some((num, tail)) = m.split_once(" telemetry timer(s): ") {
                if let Ok(n) = num.parse::<i64>() {
                    return Cow::Owned(format!(
                        "{n} {} телеметрії: {tail}",
                        uk_plural(n, "таймер", "таймери", "таймерів")
                    ));
                }
            }
        }
        "cpu_governor" => {
            let s = m
                .replace("clock: unknown", "годинник: невідомо")
                .replace("clock:", "таймер:")
                .replace("fixed / no cpufreq", "фіксована / без cpufreq")
                .replace("unavailable", "недоступно");
            return Cow::Owned(s);
        }
        "input_readiness" => {
            let s = m
                .replace("WM unknown", "WM невідомий")
                .replace("nfua-scroll off", "nfua-scroll вимк.")
                .replace("nfua-scroll n/a", "nfua-scroll н/д")
                .replace("pointer unqueried", "вказівник не опитано")
                .replace("Flat 1:1", "Прямий 1:1")
                .replace("Flat (non-zero speed)", "Прямий (ненульова швидк.)")
                .replace("Adaptive accel ON", "Адапт. прискорення УВІМК.");
            return Cow::Owned(s);
        }
        _ => {}
    }
    Cow::Borrowed(m)
}

pub fn esports_check_advice_tr(chk: &LatencyCheck) -> Cow<'_, str> {
    if !is_uk() || chk.advice.is_empty() {
        return Cow::Borrowed(&chk.advice);
    }
    let a = chk.advice.as_str();
    match a {
        "Run inside your desktop session to confirm 0-frame uncomposited scanout." => {
            Cow::Borrowed("Запустіть у стільничній сесії для підтвердження прямого виведення (0 кадрів).")
        }
        "Disable desktop compositing (F12) or switch to nfua-wm for 0-frame scanout." => {
            Cow::Borrowed("Вимкніть композитор стільниці (F12) або перейдіть на nfua-wm для 0-кадрової затримки.")
        }
        "Upgrade primary output to 120+ Hz for optimal frame intervals." => {
            Cow::Borrowed("Виберіть дисплей із частотою 120+ Гц для мінімального інтервалу кадрів.")
        }
        "120+ Hz display cuts scanout frame latency in half." => {
            Cow::Borrowed("Дисплей 120+ Гц зменшує затримку виведення кадру вдвічі.")
        }
        "Select the highest supported refresh mode in Display Settings." => {
            Cow::Borrowed("Установіть найвищу підтримувану частоту оновлення в Параметрах дисплея.")
        }
        "Check Display Settings in an active X11 session." => {
            Cow::Borrowed("Перевірте Параметри дисплея в активному сеансі X11.")
        }
        "Close background apps or heavy services before competitive play." => {
            Cow::Borrowed("Закрийте фонові програми чи важкі служби перед змагальною грою.")
        }
        "Free memory headroom to avoid page-reclaim stalls." => {
            Cow::Borrowed("Звільніть запас пам'яті, щоб уникнути пауз підкачки сторінок.")
        }
        "Close memory-heavy background apps immediately." => {
            Cow::Borrowed("Негайно закрийте фонові програми, що споживають багато ОЗП.")
        }
        "Verify /proc is mounted." => Cow::Borrowed("Перевірте, чи змонтовано /proc."),
        "Disable non-essential periodic timers to minimize background wakeups." => {
            Cow::Borrowed("Вимкніть зайві періодичні таймери, щоб зменшити фонові пробудження.")
        }
        "Audit active systemd timers and disable unused scheduled tasks." => {
            Cow::Borrowed("Перевірте активні таймери systemd та вимкніть непотрібні завдання.")
        }
        "Run in a systemd session to audit active background timers." => {
            Cow::Borrowed("Запустіть у сеансі systemd для аудиту активних фонових таймерів.")
        }
        "Switch scaling_governor to performance for tournament consistency." => {
            Cow::Borrowed("Перемкніть scaling_governor у режим performance для стабільного часу кадру.")
        }
        "Set scaling_governor=performance or EPP=performance for lowest latency." => {
            Cow::Borrowed("Установіть scaling_governor=performance або EPP=performance для мінімальної затримки.")
        }
        "Switch /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor to performance." => {
            Cow::Borrowed("Перемкніть /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor у режим performance.")
        }
        "Verify cpufreq kernel driver or fixed BIOS frequency." => {
            Cow::Borrowed("Перевірте драйвер cpufreq або фіксовану частоту ЦП у BIOS.")
        }
        "Use performance governor for predictable frame times." => {
            Cow::Borrowed("Використовуйте регулятор performance для стабільного часу кадрів.")
        }
        _ => {
            if let Some(list) = a.strip_prefix("Disable background phone-home timers (") {
                if let Some(inner) = list.strip_suffix(").") {
                    return Cow::Owned(format!("Вимкніть фонові таймери телеметрії ({inner})."));
                }
            }
            if let Some(rest) = a.strip_prefix("Raise primary monitor refresh rate to ") {
                if let Some(hz) = rest.strip_suffix(" Hz in Display Settings.") {
                    return Cow::Owned(format!(
                        "Підніміть частоту оновлення головного монітора до {hz} Гц у Параметрах дисплея."
                    ));
                }
            }
            if a.contains("60-nfua-display-sync.conf") {
                return Cow::Borrowed("Увімкніть фіксацію синхронізації дисплея в Параметрах, щоб створити ~/.config/environment.d/60-nfua-display-sync.conf.");
            }
            let s = a
                .replace(
                    "Run nfua-wm for 0-frame hardware cursor sprite latency.",
                    "Використовуйте nfua-wm для 0-кадрової затримки апаратного курсора.",
                )
                .replace(
                    "Start nfua-scroll-watch for deterministic wheel notches.",
                    "Запустіть nfua-scroll-watch для точних кроків коліщатка.",
                )
                .replace(
                    "Connect an X11 mouse to verify 1:1 flat acceleration.",
                    "Підключіть X11-мишу для перевірки лінійного профілю 1:1.",
                )
                .replace(
                    "Set mouse pointer speed to 0.00 for true 1:1 raw tracking.",
                    "Встановіть швидкість вказівника 0.00 для точного руху 1:1.",
                )
                .replace(
                    "Switch libinput pointer profile to Flat (0, 1) and speed 0.00.",
                    "Перемкніть профіль libinput у Flat (0, 1) і швидкість 0.00.",
                )
                .replace(
                    "Clocksource is ",
                    "Джерело часу: ",
                )
                .replace(
                    " (prefer tsc for lowest syscall/timer overhead).",
                    " (бажано tsc для найменших накладних витрат).",
                );
            Cow::Owned(s)
        }
    }
}

pub fn eac_summary_tr(e: &EacScan) -> String {
    if !is_uk() {
        return e.summary.clone();
    }
    if e.ready {
        format!("{}/{} готово", e.passed, e.total)
    } else {
        let missing = e.total.saturating_sub(e.passed);
        format!(
            "{}/{} — {missing} {}",
            e.passed,
            e.total,
            uk_plural(missing as i64, "пункт потребує уваги", "пункти потребують уваги", "пунктів потребують уваги")
        )
    }
}

pub fn eac_gate_detail_tr(g: &EacGate) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(&g.detail);
    }
    let d = g.detail.as_str();
    match d {
        "Secure Boot is enabled." => Cow::Borrowed("Secure Boot увімкнено."),
        "Secure Boot is turned off." => Cow::Borrowed("Secure Boot вимкнено."),
        "Secure Boot is turned off: the firmware is in Setup Mode (no platform key enrolled). Restore the factory keys in the firmware setup." => {
            Cow::Borrowed("Secure Boot вимкнено: прошивка перебуває в Setup Mode (відсутній ключ платформи). Відновіть заводські ключі в налаштуваннях UEFI.")
        }
        "The system was started in legacy BIOS mode, not UEFI." => {
            Cow::Borrowed("Систему завантажено в застарілому режимі BIOS замість UEFI.")
        }
        "Secure Boot is enabled (reported by mokutil)." => {
            Cow::Borrowed("Secure Boot увімкнено (за даними mokutil).")
        }
        "Secure Boot is turned off (reported by mokutil)." => {
            Cow::Borrowed("Secure Boot вимкнено (за даними mokutil).")
        }
        "The Secure Boot state could not be read." => {
            Cow::Borrowed("Не вдалося зчитати стан Secure Boot.")
        }
        "No TPM device found." => Cow::Borrowed("Пристрій TPM не знайдено."),
        "The SHA-256 PCR 0 value is empty." => Cow::Borrowed("Значення SHA-256 PCR 0 порожнє."),
        "SHA-256 PCR 0 is all zeros: the firmware measured nothing." => {
            Cow::Borrowed("SHA-256 PCR 0 містить лише нулі: прошивка не виконала вимірювань.")
        }
        "SHA-256 PCR measurements are present." => {
            Cow::Borrowed("Вимірювання SHA-256 PCR присутні.")
        }
        "Lockdown mode: integrity." => Cow::Borrowed("Режим блокування ядра: integrity."),
        "Lockdown mode: confidentiality." => Cow::Borrowed("Режим блокування ядра: confidentiality."),
        "Kernel lockdown is off." => Cow::Borrowed("Блокування ядра (lockdown) вимкнено."),
        "The BPF LSM is active and kernel BTF type data is present." => {
            Cow::Borrowed("BPF LSM активний, дані типів BTF ядра наявні.")
        }
        "The BPF LSM is active, but /sys/kernel/btf/vmlinux is missing, so BPF security programs may not load." => {
            Cow::Borrowed("BPF LSM активний, але /sys/kernel/btf/vmlinux відсутній — програми безпеки BPF можуть не завантажуватись.")
        }
        "The BPF LSM is not in the active LSM list." => {
            Cow::Borrowed("BPF LSM відсутній у списку активних модулів LSM.")
        }
        "No active IOMMU found." => Cow::Borrowed("Активний контролер IOMMU не знайдено."),
        "Loading another kernel with kexec is disabled." => {
            Cow::Borrowed("Завантаження іншого ядра через kexec вимкнено.")
        }
        "kexec is still enabled." => Cow::Borrowed("kexec досі увімкнено."),
        _ => {
            if let Some(rest) = d.strip_prefix("TPM 2.0 is active (") {
                if let Some(node) = rest.strip_suffix(").") {
                    return Cow::Owned(format!("TPM 2.0 активний ({node})."));
                }
            }
            if let Some(rest) = d.strip_prefix("TPM version ") {
                if let Some((v, _)) = rest.split_once(" found; version 2 is required.") {
                    return Cow::Owned(format!("Виявлено TPM версії {v}; потрібна версія 2."));
                }
            }
            if let Some(rest) = d.strip_prefix("Boot parameter found: ") {
                if let Some(b) = rest.strip_suffix('.') {
                    return Cow::Owned(format!("Виявлено параметр завантаження: {b}."));
                }
            }
            if let Some((n_s, _)) = d.split_once(" IOMMU unit(s) active, no passthrough parameter.") {
                if let Ok(n) = n_s.parse::<i64>() {
                    return Cow::Owned(format!(
                        "{n} {} IOMMU активно, параметр passthrough відсутній.",
                        uk_plural(n, "модуль", "модулі", "модулів")
                    ));
                }
            }
            if let Some(rest) = d.strip_prefix("All ") {
                if let Some((n, list)) = rest.split_once(" present: ") {
                    return Cow::Owned(format!("Усі {n} наявні: {list}"));
                }
            }
            if let Some((m, rest)) = d.split_once(" of ") {
                if let Some((req, list)) = rest.split_once(" missing: ") {
                    return Cow::Owned(format!("Бракує {m} із {req}: {list}"));
                }
            }
            if let Some(what) = d.strip_suffix(" is not available.") {
                let what_uk = eac_what_uk(what);
                return Cow::Owned(format!("{what_uk} недоступний."));
            }
            if let Some((what, rest)) = d.split_once(" could not be read (") {
                let what_uk = eac_what_uk(what);
                return Cow::Owned(format!("{what_uk} не вдалося прочитати ({rest}"));
            }
            Cow::Borrowed(d)
        }
    }
}

fn eac_what_uk(what: &str) -> &str {
    match what {
        "The TPM version" => "Версія TPM",
        "The SHA-256 PCR bank" => "Банк SHA-256 PCR",
        "The kernel lockdown state" => "Стан блокування ядра",
        "The active LSM list" => "Список активних LSM",
        "The kernel command line" => "Командний рядок ядра",
        "The kexec_load_disabled setting" => "Параметр kexec_load_disabled",
        _ => what,
    }
}

pub fn eac_fix_prefix() -> &'static str {
    if is_uk() {
        "\nВиправлення: "
    } else {
        "\nFix: "
    }
}

pub fn eac_warning_tr(warn: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(warn);
    }
    if let Some(rest) = warn.strip_prefix("WARNING: out-of-tree graphics driver loaded (") {
        if let Some((gpus, tail)) = rest.split_once("). ") {
            let undo = tail
                .split("To undo the fix: ")
                .nth(1)
                .map(|u| format!("Щоб скасувати зміну: {}", u.replace(" — then reboot.", " — потім перезавантажтесь.")))
                .unwrap_or_default();
            return Cow::Owned(format!(
                "ПОПЕРЕДЖЕННЯ: завантажено сторонній драйвер графіки ({gpus}). lockdown=integrity дозволяє лише підписані модулі: якщо драйвер не підписано ключем, зареєстрованим у Secure Boot (MOK), наступне завантаження може завершитись чорним екраном або базовим відеорежимом. {undo}"
            ));
        }
    }
    if let Some(rest) = warn.strip_prefix("WARNING: out-of-tree or unsigned kernel modules are loaded (") {
        if let Some((which, tail)) = rest.split_once("). ") {
            let which_uk = which.replace("kernel taint flags 4096 / 8192", "прапорці taint ядра 4096 / 8192");
            let undo = tail
                .split("To undo the fix: ")
                .nth(1)
                .map(|u| format!("Щоб скасувати зміну: {}", u.replace(" — then reboot.", " — потім перезавантажтесь.")))
                .unwrap_or_default();
            return Cow::Owned(format!(
                "ПОПЕРЕДЖЕННЯ: завантажено сторонні або непідписані модулі ядра ({which_uk}). lockdown=integrity відхиляє модулі без зареєстрованого підпису, тож вони можуть не завантажитись. {undo}"
            ));
        }
    }
    Cow::Borrowed(warn)
}

pub fn eac_copy_footer_tr(footer: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(footer);
    }
    if let Some(cmd) = footer.strip_prefix("\n\nTo undo: ") {
        return Cow::Owned(format!("\n\nЩоб скасувати: {cmd}"));
    }
    if let Some(w) = footer.strip_prefix("\n\n") {
        return Cow::Owned(format!("\n\n{}", eac_warning_tr(w)));
    }
    Cow::Borrowed(footer)
}

// ---------------------------------------------------------------------------
// Unified Diagnostic Item Detail Formatting (UI Boundary)
// ---------------------------------------------------------------------------

pub fn diag_detail_tr(
    tab_idx: usize,
    category: &str,
    data: &crate::shell_report::FullReportData,
    canonical_detail: &str,
) -> Cow<'static, str> {
    if !is_uk() {
        return Cow::Owned(canonical_detail.to_string());
    }
    let s = match (tab_idx, category) {
        (0, "Processes") => match &data.processes {
            None => tr("Scanning running processes, hidden GPU handles, and Wine/Proton helpers…").to_string(),
            Some(p) => {
                let n_stuck = p.stuck_gpu.len();
                let n_orph = p.orphans.len();
                let n_wake = if p.is_laptop { p.high_wakeup.len() } else { 0 };
                if n_stuck > 0 || n_orph > 0 {
                    format!(
                        "Виявлено: {n_stuck} {} прихованих GPU-процесів і {n_orph} {} Wine/Proton.",
                        uk_plural(n_stuck as i64, "завислий", "завислі", "завислих"),
                        uk_plural(n_orph as i64, "осиротілий помічник", "осиротілі помічники", "осиротілих помічників")
                    )
                } else if n_wake > 0 {
                    format!(
                        "Завислих GPU-процесів немає; помічено {n_wake} фонових {} із частими пробудженнями.",
                        uk_plural(n_wake as i64, "процес", "процеси", "процесів")
                    )
                } else {
                    "0 завислих прихованих GPU-процесів і 0 осиротілих ігрових модулів.".into()
                }
            }
        },
        (0, "Hardware") => match &data.hw_audit {
            None => tr("Auditing USB controller topology and PCIe link widths…").to_string(),
            Some(hw) => {
                let usb_warn = hw.usb_peripherals.iter().filter(|u| u.severity == "warn").count();
                let pcie_warn = hw.pcie_devices.iter().filter(|p| p.status == "warn").count();
                let any_info = hw.usb_peripherals.iter().any(|u| u.severity == "info")
                    || hw.pcie_devices.iter().any(|p| p.status == "info");
                let total_dev = hw.usb_peripherals.len() + hw.pcie_devices.len();
                if hw.has_warnings {
                    format!(
                        "{usb_warn} попереджень затримки USB, {pcie_warn} попереджень каналу PCIe серед {total_dev} пристроїв."
                    )
                } else if any_info {
                    format!(
                        "Перевірено USB-пристроїв: {} · PCIe-пристроїв: {} (інформаційні нотатки топології).",
                        hw.usb_peripherals.len(),
                        hw.pcie_devices.len()
                    )
                } else {
                    format!(
                        "USB-пристроїв: {} · PCIe-пристроїв: {} — усі на прямих справних лініях.",
                        hw.usb_peripherals.len(),
                        hw.pcie_devices.len()
                    )
                }
            }
        },
        (1, "Graphics") => match &data.gpu_display {
            None => tr("Inspecting DRM adapters, Vulkan ICDs, and hardware video decode…").to_string(),
            Some(gd) => {
                let real_count = gd.cards.iter().filter(|c| c.real_gpu).count();
                if real_count == 0 {
                    "Апаратного драйвера ГП не виявлено (ризик програмного рендерингу).".into()
                } else if gd.vulkan_icds.is_empty() {
                    format!(
                        "Сімейство драйверів: {} · JSON-файлів Vulkan ICD не знайдено.",
                        gd.driver_family
                    )
                } else {
                    format!(
                        "Драйвер: {} · Vulkan ICD: {} · VA-API: {} · NVDEC: {}",
                        gd.driver_family,
                        gd.vulkan_icds.len(),
                        if gd.vaapi_ready { "Готово" } else { "Ні" },
                        if gd.nvdec_ready { "Готово" } else { "Ні" }
                    )
                }
            }
        },
        (1, "VRAM") => match &data.gpu_display {
            None => tr("Scanning kernel DRM logs and GPU VRAM RAS counters…").to_string(),
            Some(gd) => {
                if !gd.vram.ok {
                    gd.vram
                        .errors
                        .iter()
                        .take(2)
                        .map(|e| translate_vram_error_uk(e))
                        .collect::<Vec<_>>()
                        .join(" · ")
                } else {
                    format!(
                        "Перевірено адаптерів ГП: {} · помилок Xid, RAS чи зависань ГП не виявлено.",
                        gd.vram.cards.len()
                    )
                }
            }
        },
        (1, "Display") => match &data.gpu_display {
            None => tr("Reading EDID, SCDC, and DPCD display link telemetry…").to_string(),
            Some(gd) => {
                let n_conn = gd.display_links.connectors.len();
                if gd.display_links.any_cable_errors {
                    format!(
                        "Підключених виходів: {n_conn} · Виявлено помилки HDMI CED або символьні помилки DisplayPort."
                    )
                } else if gd.display_links.any_dsc {
                    format!("Підключених виходів: {n_conn} · Стиснення DSC активне · Стан кабелю ОК.")
                } else {
                    format!("Підключених виходів: {n_conn} · Чистий канал без стиснення, 0 помилок.")
                }
            }
        },
        (2, "Audio") => match &data.audio_net {
            None => tr("Checking PipeWire, WirePlumber, and default audio sink…").to_string(),
            Some(an) => {
                if an.audio.dummy_output {
                    "Типовий пристрій виведення — фіктивний (auto_null): реальний звуковий пристрій не активний.".into()
                } else if !an.audio.ok {
                    translate_audio_issues_uk(&an.audio.issues)
                } else {
                    format!("Типовий вихід: {} · PipeWire і WirePlumber справні.", an.audio.default_sink)
                }
            }
        },
        (2, "Bluetooth") => match &data.audio_net {
            None => tr("Inspecting kernel journal for USB Bluetooth firmware lockups…").to_string(),
            Some(an) => {
                if an.bluetooth.lockup_detected {
                    "Виявлено блокування завантаження прошивки Bluetooth (-19) — потрібне повне вимкнення живлення.".into()
                } else if !an.bluetooth.ok {
                    translate_bt_issues_uk(&an.bluetooth.issues)
                } else {
                    "Блокувань прошивки або USB-радіомодуля Bluetooth не виявлено.".into()
                }
            }
        },
        (2, "Network") => match &data.audio_net {
            None => tr("Checking network interfaces, gateway route, and DNS resolvers…").to_string(),
            Some(an) => {
                if !an.network.link_ok || !an.network.router_ok || !an.network.dns_ok
                    || an.network.stuck_vpn_dns || !an.network.ok
                {
                    translate_net_issues_uk(&an.network.issues)
                } else {
                    format!(
                        "Канал активний · Шлюз {} · DNS-серверів: {} · {}",
                        an.network.gateway_iface.as_deref().unwrap_or("активний"),
                        an.network.nameservers.len(),
                        translate_net_status_uk(&an.network.internet_status)
                    )
                }
            }
        },
        (3, "Storage") => match &data.storage_mem {
            None => tr("Checking filesystem capacity, TRIM timer, NTFS mounts, and dpkg/apt…").to_string(),
            Some(sm) => {
                let mut notes = sm.storage.issues.clone();
                notes.extend(sm.packages.issues.clone());
                if !notes.is_empty() {
                    translate_storage_notes_uk(&notes)
                } else {
                    let root_s = sm
                        .storage
                        .root
                        .as_ref()
                        .map(|r| format!("{:.1} ГБ вільно ({:.1}% зайнято)", r.free_gb, r.used_pct))
                        .unwrap_or_else(|| "корінь ОК".into());
                    format!(
                        "Корінь: {root_s} · TRIM: {} · Пакунки ОК.",
                        translate_status_word_uk(&sm.storage.trim_timer)
                    )
                }
            }
        },
        (3, "Memory") => match &data.storage_mem {
            None => tr("Checking EDAC hardware ECC counters, MCE logs, OOM kills, and DMI…").to_string(),
            Some(sm) => {
                if !sm.ram.ok || !sm.ram.issues.is_empty() {
                    translate_ram_issues_uk(&sm.ram.issues)
                } else {
                    let avail = sm
                        .ram
                        .available_mb
                        .map(|v| format!("{v} МБ"))
                        .unwrap_or_else(|| "Невідомо".into());
                    format!(
                        "{} МБ усього ({avail} вільно) · EDAC UE=0 · OOM=0 · MCE=0.",
                        sm.ram.total_mb
                    )
                }
            }
        },
        (4, "Shell") => match &data.shell {
            None => tr("Running nfua-shell --doctor and checking failed systemd units…").to_string(),
            Some(sh) => format!(
                "{} · Проблемні юніти: {} користувача / {} системні · Недавніх збоїв: {}.",
                translate_doctor_summary_uk(&sh.doctor.summary),
                sh.failed_units.user.len(),
                sh.failed_units.system.len(),
                sh.crashes.len()
            ),
        },
        (0, "Anti-Cheat") => match &data.eac {
            None => tr("Checking Secure Boot, TPM, kernel lockdown, IOMMU, kexec, and boot parameters…").to_string(),
            Some(e) if e.ready => eac_summary_tr(e),
            Some(e) => {
                let names: Vec<&str> = e
                    .gates
                    .iter()
                    .filter(|g| !g.ok())
                    .map(|g| tr(g.title))
                    .collect();
                format!("{}: {}.", eac_summary_tr(e), names.join(", "))
            }
        },
        _ => canonical_detail.to_string(),
    };
    Cow::Owned(s)
}

// ---------------------------------------------------------------------------
// AppState Display Card & Table Formatters
// ---------------------------------------------------------------------------

pub fn format_history_ui(hist: &[serde_json::Value]) -> String {
    if hist.is_empty() {
        return tr("Recent watchdog/cleanup history: none yet.").into();
    }
    let mut lines = vec![tr("Recent watchdog/cleanup history:").to_string()];
    for h in hist.iter().rev() {
        let tm = h.get("time").and_then(serde_json::Value::as_str).unwrap_or("?");
        let act_raw = h.get("action").and_then(serde_json::Value::as_str).unwrap_or("?");
        let act = if is_uk() {
            match act_raw {
                "notify" => "сповіщення",
                "dry_run" => "пробний запуск",
                "close_cleanly" => "коректне закриття",
                other => other,
            }
        } else {
            act_raw
        };
        let detail = h
            .get("app")
            .and_then(serde_json::Value::as_str)
            .map(str::to_string)
            .or_else(|| h.get("found").map(|v| v.to_string()))
            .unwrap_or_default();
        lines.push(format!("{tm} — {act} ({detail})"));
    }
    lines.join("\n")
}

pub fn format_proc_summary_ui(proc: &ProcessScan) -> String {
    if !is_uk() {
        let mut parts = vec![
            format!("{} stuck hidden GPU process(es)", proc.stuck_gpu.len()),
            format!("{} orphaned Wine/Proton helper(s)", proc.orphans.len()),
        ];
        if proc.is_laptop {
            parts.push(format!("{} high-wakeup process(es)", proc.high_wakeup.len()));
        }
        if !proc.ignore_list.is_empty() {
            parts.push(format!("ignored: {}", proc.ignore_list.join(", ")));
        }
        return parts.join(" · ");
    }
    let mut parts = vec![
        format!(
            "{} {} прихованих GPU-процесів",
            proc.stuck_gpu.len(),
            uk_plural(proc.stuck_gpu.len() as i64, "завислий", "завислі", "завислих")
        ),
        format!(
            "{} {} Wine/Proton",
            proc.orphans.len(),
            uk_plural(proc.orphans.len() as i64, "осиротілий помічник", "осиротілі помічники", "осиротілих помічників")
        ),
    ];
    if proc.is_laptop {
        parts.push(format!(
            "{} {} із частими пробудженнями",
            proc.high_wakeup.len(),
            uk_plural(proc.high_wakeup.len() as i64, "процес", "процеси", "процесів")
        ));
    }
    if !proc.ignore_list.is_empty() {
        parts.push(format!("ігноровано: {}", proc.ignore_list.join(", ")));
    }
    parts.join(" · ")
}

pub fn translate_proc_reason(r: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(r);
    }
    match r {
        "0 mapped windows" => Cow::Borrowed("0 видимих вікон"),
        "not in tray" => Cow::Borrowed("немає в треї"),
        "holds GPU/VRAM device handle" => Cow::Borrowed("утримує дескриптор GPU/VRAM"),
        "Orphaned Wine/Proton helper (no active game in prefix)" => {
            Cow::Borrowed("Осиротілий модуль Wine/Proton (у префіксі немає активної гри)")
        }
        _ => {
            if let Some(rest) = r.strip_prefix("idle ") {
                if let Some((min, _)) = rest.split_once(" min (<=2% CPU)") {
                    return Cow::Owned(format!("простій {min} хв (<=2% ЦП)"));
                }
            }
            Cow::Borrowed(r)
        }
    }
}

pub fn format_hw_rows_ui(hw_aud: &HwAuditScan) -> Vec<[String; 4]> {
    let mut rows = Vec::new();
    for u in &hw_aud.usb_peripherals {
        let status = if u.issues.is_empty() {
            if is_uk() {
                "Чисто".to_string()
            } else {
                "Clean".to_string()
            }
        } else if is_uk() {
            u.issues
                .iter()
                .map(|i| translate_usb_issue_uk(i))
                .collect::<Vec<_>>()
                .join(", ")
        } else {
            u.issues.join(", ")
        };
        let advice = if is_uk() {
            translate_usb_advice_uk(&u.advice)
        } else {
            u.advice.clone()
        };
        let ctrl = if is_uk() {
            translate_ctrl_label_uk(&u.controller_label)
        } else {
            u.controller_label.clone()
        };
        rows.push([u.name.clone(), ctrl, status, advice]);
    }
    for p in &hw_aud.pcie_devices {
        let (note, adv) = if is_uk() {
            (
                translate_pcie_note_uk(&p.note),
                if p.advice.is_empty() {
                    "Справний канал".into()
                } else {
                    translate_pcie_advice_uk(&p.advice)
                },
            )
        } else {
            (
                p.note.clone(),
                if p.advice.is_empty() {
                    "Healthy link".into()
                } else {
                    p.advice.clone()
                },
            )
        };
        rows.push([format!("{} ({})", p.dev_type, p.driver), p.bdf.clone(), note, adv]);
    }
    rows
}

pub fn format_gpu_info_ui(gd: &GpuDisplayScan) -> String {
    if !is_uk() {
        let card_names = if gd.cards.is_empty() {
            "None".to_string()
        } else {
            gd.cards
                .iter()
                .map(|c| format!("{} ({})", c.name, if c.driver.is_empty() { "none" } else { &c.driver }))
                .collect::<Vec<_>>()
                .join(", ")
        };
        let comp = match gd.compositor_on {
            Some(true) => "ON",
            Some(false) => "OFF",
            None => "Unknown",
        };
        let mut lines = vec![
            format!(
                "Cards: {} | Driver family: {} | Hybrid dual-GPU: {}",
                card_names,
                gd.driver_family,
                if gd.hybrid_dual_gpu { "Yes" } else { "No" }
            ),
            format!(
                "VA-API: {} | NVDEC: {} | {}",
                if gd.vaapi_ready { "Ready" } else { "No" },
                if gd.nvdec_ready { "Ready" } else { "No" },
                gd.av1_status
            ),
            format!(
                "Vulkan ICDs: {} | 32-bit multiarch libs: {} | Controller udev rules: {} | Compositor: {} | Scale: {:.1}x",
                gd.vulkan_icds.len(),
                if gd.has_32bit_libs { "Present" } else { "Missing" },
                if gd.controller_udev_rules { "Present" } else { "Missing" },
                comp,
                gd.shell_scale
            ),
        ];
        if !gd.issues.is_empty() {
            lines.push(format!("Issues: {}", gd.issues.join("; ")));
        }
        return lines.join("\n");
    }

    let card_names = if gd.cards.is_empty() {
        "Немає".to_string()
    } else {
        gd.cards
            .iter()
            .map(|c| {
                format!(
                    "{} ({})",
                    translate_gpu_card_name_uk(&c.name),
                    if c.driver.is_empty() { "немає" } else { &c.driver }
                )
            })
            .collect::<Vec<_>>()
            .join(", ")
    };
    let comp = match gd.compositor_on {
        Some(true) => "УВІМК.",
        Some(false) => "ВИМК.",
        None => "Невідомо",
    };
    let av1_uk = gd
        .av1_status
        .replace("AV1 hardware decode supported (VA-API)", "Апаратне декодування AV1 підтримується (VA-API)")
        .replace("VA-API active (no AV1 profile reported)", "VA-API активний (профіль AV1 не знайдено)")
        .replace("Check via vainfo/NVDEC", "Перевірте через vainfo/NVDEC");
    let mut lines = vec![
        format!(
            "Адаптери: {} | Сімейство драйверів: {} | Гібридна пара ГП: {}",
            card_names,
            gd.driver_family,
            if gd.hybrid_dual_gpu { "Так" } else { "Ні" }
        ),
        format!(
            "VA-API: {} | NVDEC: {} | {av1_uk}",
            if gd.vaapi_ready { "Готово" } else { "Ні" },
            if gd.nvdec_ready { "Готово" } else { "Ні" }
        ),
        format!(
            "Vulkan ICD: {} | 32-бітні бібліотеки multiarch: {} | Правила udev геймпадів: {} | Композитор: {} | Масштаб: {:.1}x",
            gd.vulkan_icds.len(),
            if gd.has_32bit_libs { "Є" } else { "Відсутні" },
            if gd.controller_udev_rules { "Є" } else { "Відсутні" },
            comp,
            gd.shell_scale
        ),
    ];
    if !gd.issues.is_empty() {
        let iss: Vec<String> = gd.issues.iter().map(|i| translate_gpu_issue_uk(i)).collect();
        lines.push(format!("Проблеми: {}", iss.join("; ")));
    }
    lines.join("\n")
}

pub fn format_vram_ui(gd: &GpuDisplayScan) -> String {
    let mut vlines = Vec::new();
    for vc in &gd.vram.cards {
        if !vc.state.is_empty() && vc.state != "awake" {
            let st = if is_uk() {
                translate_status_word_uk(&vc.state)
            } else {
                vc.state.clone()
            };
            vlines.push(format!("{}: {st}", vc.name));
        } else {
            let tot = vc
                .vram_total_mb
                .map(|v| format!("{v} {}", if is_uk() { "МБ" } else { "MB" }))
                .unwrap_or_else(|| if is_uk() { "Невідомо".into() } else { "Unknown".into() });
            let usd = vc
                .vram_used_mb
                .map(|v| format!("{v} {}", if is_uk() { "МБ" } else { "MB" }))
                .unwrap_or_else(|| "?".into());
            let ue = vc
                .ras_ue
                .map(|v| v.to_string())
                .unwrap_or_else(|| if is_uk() { "н/д".into() } else { "n/a".into() });
            let ce = vc
                .ras_ce
                .map(|v| v.to_string())
                .unwrap_or_else(|| if is_uk() { "н/д".into() } else { "n/a".into() });
            if is_uk() {
                vlines.push(format!(
                    "{}: VRAM зайнято {usd} / {tot} усього (RAS UE={ue} CE={ce})",
                    vc.name
                ));
            } else {
                vlines.push(format!(
                    "{}: VRAM {usd} used / {tot} total (RAS UE={ue} CE={ce})",
                    vc.name
                ));
            }
        }
    }
    if !gd.vram.errors.is_empty() {
        if is_uk() {
            let errs: Vec<String> = gd.vram.errors.iter().map(|e| translate_vram_error_uk(e)).collect();
            vlines.push(format!("Помилки ядра/VRAM: {}", errs.join(" | ")));
        } else {
            vlines.push(format!("Kernel/VRAM Errors: {}", gd.vram.errors.join(" | ")));
        }
    } else if is_uk() {
        vlines.push("Рівень 1 (ядро/DRM VRAM): помилок Xid, RAS або зависань ГП не виявлено.".into());
    } else {
        vlines.push("Tier 1 kernel/DRM VRAM scan: No Xid, RAS, or GPU hang errors detected.".into());
    }
    vlines.join("\n")
}

pub fn format_vram_test_result_ui(res: &QuickVramTestResult) -> String {
    if !res.ran {
        if is_uk() {
            return translate_vram_skip_uk(&res.skipped_reason);
        }
        return res.skipped_reason.clone();
    }
    let ren = res.renderer.as_deref().unwrap_or(if is_uk() { "ГП" } else { "GPU" });
    if res.ok {
        if is_uk() {
            format!(
                "ПРОЙДЕНО ({ren}): перевірено {} МБ шаблонів буфера VRAM, 0 помилок.",
                res.tested_mb.unwrap_or(0)
            )
        } else {
            format!(
                "PASSED ({ren}): tested {} MB VRAM buffer patterns with 0 errors.",
                res.tested_mb.unwrap_or(0)
            )
        }
    } else if is_uk() {
        format!(
            "ЗБІЙ ({ren}): виявлено розбіжностей під час тесту VRAM: {}!",
            res.mismatches.unwrap_or(0)
        )
    } else {
        format!(
            "FAILED ({ren}): {} mismatch(es) detected during VRAM pattern test!",
            res.mismatches.unwrap_or(0)
        )
    }
}

pub fn format_disp_rows_ui(gd: &GpuDisplayScan) -> Vec<[String; 5]> {
    gd.display_links
        .connectors
        .iter()
        .map(|c| {
            let (mode, link, dsc, cable) = if is_uk() {
                (
                    translate_status_word_uk(&c.mode),
                    c.link
                        .replace("lanes", "ліній")
                        .replace("Active link", "Активний канал")
                        .replace("Unknown", "Невідомо")
                        .replace("Legacy HDMI", "Старий HDMI")
                        .replace("EDID max", "макс. EDID"),
                    translate_dsc_uk(&c.dsc_state),
                    translate_cable_uk(&c.cable_health),
                )
            } else {
                (
                    c.mode.clone(),
                    c.link.clone(),
                    c.dsc_state.clone(),
                    c.cable_health.clone(),
                )
            };
            [
                format!("{} ({})", c.connector, c.monitor),
                mode,
                link,
                dsc,
                cable,
            ]
        })
        .collect()
}

pub fn format_audio_ui(an: &AudioNetScan) -> String {
    let svcs = if an.audio.services.is_empty() {
        if is_uk() {
            "не перевірялись".to_string()
        } else {
            "none checked".to_string()
        }
    } else {
        an.audio
            .services
            .iter()
            .map(|(k, v)| {
                let sv = if is_uk() { translate_status_word_uk(v) } else { v.clone() };
                format!("{k}={sv}")
            })
            .collect::<Vec<_>>()
            .join(", ")
    };
    if is_uk() {
        let mut alines = vec![
            format!(
                "Типовий вихід: {} | Фіктивний вихід: {}",
                an.audio.default_sink,
                if an.audio.dummy_output { "ТАК (Проблема)" } else { "Ні" }
            ),
            format!("Служби: {svcs}"),
        ];
        if !an.audio.issues.is_empty() {
            alines.push(format!("Проблеми: {}", translate_audio_issues_uk(&an.audio.issues)));
        }
        alines.join("\n")
    } else {
        let mut alines = vec![
            format!(
                "Default sink: {} | Dummy Output: {}",
                an.audio.default_sink,
                if an.audio.dummy_output { "YES (Problem)" } else { "No" }
            ),
            format!("Services: {svcs}"),
        ];
        if !an.audio.issues.is_empty() {
            alines.push(format!("Issues: {}", an.audio.issues.join(" ")));
        }
        alines.join("\n")
    }
}

pub fn format_bt_ui(an: &AudioNetScan) -> String {
    if is_uk() {
        let mut blines = if an.bluetooth.ok {
            vec!["Контролер Bluetooth: ОК (блокувань завантаження прошивки не виявлено)".into()]
        } else {
            vec!["Контролер Bluetooth: виявлено блокування завантаження прошивки (-19)".into()]
        };
        if !an.bluetooth.issues.is_empty() {
            blines.push(format!("Проблеми: {}", translate_bt_issues_uk(&an.bluetooth.issues)));
        }
        if !an.bluetooth.tip.is_empty() {
            blines.push(format!("Порада відновлення: {}", translate_bt_tip_uk(&an.bluetooth.tip)));
        }
        blines.join("\n")
    } else {
        let mut blines = if an.bluetooth.ok {
            vec!["Bluetooth controller: OK (no firmware download lockup detected)".into()]
        } else {
            vec!["Bluetooth controller: Firmware download lockup (-19) detected".into()]
        };
        if !an.bluetooth.issues.is_empty() {
            blines.push(format!("Issues: {}", an.bluetooth.issues.join(" ")));
        }
        if !an.bluetooth.tip.is_empty() {
            blines.push(format!("Recovery tip: {}", an.bluetooth.tip));
        }
        blines.join("\n")
    }
}

pub fn format_net_ui(an: &AudioNetScan) -> String {
    if is_uk() {
        let mut nlines = vec![
            format!(
                "1. Канал: {} (інтерфейсів: {})",
                if an.network.link_ok { "ОК" } else { "ВИМК." },
                an.network.interfaces.len()
            ),
            format!(
                "2. Роутер/Шлюз: {} ({})",
                if an.network.router_ok { "ОК" } else { "Відсутній" },
                an.network.gateway_iface.as_deref().unwrap_or("немає")
            ),
            format!(
                "3. DNS: {} (серверів: {}){}",
                if an.network.dns_ok { "ОК" } else { "Відсутній" },
                an.network.nameservers.len(),
                if an.network.stuck_vpn_dns {
                    " [Виявлено завислий DNS VPN!]"
                } else {
                    ""
                }
            ),
            format!("4. Інтернет: {}", translate_net_status_uk(&an.network.internet_status)),
        ];
        if !an.network.issues.is_empty() {
            nlines.push(format!("Проблеми: {}", translate_net_issues_uk(&an.network.issues)));
        }
        nlines.join("\n")
    } else {
        let mut nlines = vec![
            format!(
                "1. Link: {} ({} interface(s))",
                if an.network.link_ok { "OK" } else { "DOWN" },
                an.network.interfaces.len()
            ),
            format!(
                "2. Router/Gateway: {} ({})",
                if an.network.router_ok { "OK" } else { "Missing" },
                an.network.gateway_iface.as_deref().unwrap_or("none")
            ),
            format!(
                "3. DNS: {} ({} server(s)){}",
                if an.network.dns_ok { "OK" } else { "Missing" },
                an.network.nameservers.len(),
                if an.network.stuck_vpn_dns {
                    " [Stuck VPN DNS detected!]"
                } else {
                    ""
                }
            ),
            format!("4. Internet: {}", an.network.internet_status),
        ];
        if !an.network.issues.is_empty() {
            nlines.push(format!("Issues: {}", an.network.issues.join(" ")));
        }
        nlines.join("\n")
    }
}

pub fn format_storage_ui(sm: &StorageMemScan) -> String {
    let mut slines = Vec::new();
    if is_uk() {
        if let Some(ref rf) = sm.storage.root {
            slines.push(format!(
                "Корінь (/): {:.2} ГБ вільно ({:.1}% зайнято)",
                rf.free_gb, rf.used_pct
            ));
        }
        if let Some(ref ef) = sm.storage.efi {
            slines.push(format!(
                "EFI (/boot/efi): {} МБ вільно ({:.1}% зайнято)",
                ef.free_mb, ef.used_pct
            ));
        }
        slines.push(format!(
            "Таймер SSD TRIM: {} | NVMe-пристроїв: {} | NTFS лише для читання: {}",
            translate_status_word_uk(&sm.storage.trim_timer),
            sm.storage.nvme.len(),
            sm.storage.ntfs_ro.len()
        ));
        if !sm.storage.smart.is_empty() {
            let s = sm
                .storage
                .smart
                .iter()
                .map(|x| {
                    format!(
                        "{} ({}, знос {})",
                        x.device,
                        if x.healthy { "ОК" } else { "УВАГА" },
                        translate_wear_uk(&x.wear)
                    )
                })
                .collect::<Vec<_>>()
                .join(", ");
            slines.push(format!("SMART: {s}"));
        }
        slines.push(format!(
            "Пакунки (dpkg --audit / apt check): {}",
            if sm.packages.ok { "ОК" } else { "Потребують ремонту" }
        ));
        let mut all_notes = sm.storage.issues.clone();
        all_notes.extend(sm.packages.issues.clone());
        if !all_notes.is_empty() {
            slines.push(format!("Примітки: {}", translate_storage_notes_uk(&all_notes)));
        }
        return slines.join("\n");
    }

    if let Some(ref rf) = sm.storage.root {
        slines.push(format!(
            "Root (/): {:.2} GB free ({:.1}% used)",
            rf.free_gb, rf.used_pct
        ));
    }
    if let Some(ref ef) = sm.storage.efi {
        slines.push(format!(
            "EFI (/boot/efi): {} MB free ({:.1}% used)",
            ef.free_mb, ef.used_pct
        ));
    }
    slines.push(format!(
        "SSD TRIM timer: {} | NVMe devices: {} | Read-only NTFS mounts: {}",
        sm.storage.trim_timer,
        sm.storage.nvme.len(),
        sm.storage.ntfs_ro.len()
    ));
    if !sm.storage.smart.is_empty() {
        let s = sm
            .storage
            .smart
            .iter()
            .map(|x| format!("{} ({}, wear {})", x.device, if x.healthy { "OK" } else { "WARN" }, x.wear))
            .collect::<Vec<_>>()
            .join(", ");
        slines.push(format!("SMART: {s}"));
    }
    slines.push(format!(
        "Packages (dpkg --audit / apt check): {}",
        if sm.packages.ok { "OK" } else { "Needs Repair" }
    ));
    let mut all_notes = sm.storage.issues.clone();
    all_notes.extend(sm.packages.issues.clone());
    if !all_notes.is_empty() {
        slines.push(format!("Notes: {}", all_notes.join(" ")));
    }
    slines.join("\n")
}

pub fn format_ram_ui(sm: &StorageMemScan) -> String {
    if is_uk() {
        let avail = sm
            .ram
            .available_mb
            .map(|v| format!("{v} МБ"))
            .unwrap_or_else(|| "Невідомо".into());
        let ch = match sm.ram.dmi.channel_mode.as_str() {
            "Single-channel" => "Одноканальний",
            "Dual/Multi-channel" => "Дво-/Багатоканальний",
            "Unknown" => "Невідомо",
            other => other,
        };
        let mut rlines = vec![
            format!(
                "Усього ОЗП: {} МБ | Доступно: {avail} | Режим каналів: {ch}",
                sm.ram.total_mb
            ),
            format!(
                "Стан (рівень 1): EDAC CE={} UE={} | Події OOM={} | Журнал MCE={} | Завантажувальний memtest86+: {}",
                sm.ram.edac_ce,
                sm.ram.edac_ue,
                sm.ram.oom_kills,
                sm.ram.mce_errors.len(),
                sm.ram.memtest_entry.as_deref().unwrap_or("Не встановлено")
            ),
        ];
        if !sm.ram.issues.is_empty() {
            rlines.push(format!("Попередження: {}", translate_ram_issues_uk(&sm.ram.issues)));
        }
        return rlines.join("\n");
    }

    let avail = sm
        .ram
        .available_mb
        .map(|v| format!("{v} MB"))
        .unwrap_or_else(|| "Unknown".into());
    let mut rlines = vec![
        format!(
            "Total RAM: {} MB | Available: {avail} | Channel mode: {}",
            sm.ram.total_mb, sm.ram.dmi.channel_mode
        ),
        format!(
            "Tier 1 Health: EDAC CE={} UE={} | OOM kills={} | MCE logs={} | Boot memtest86+: {}",
            sm.ram.edac_ce,
            sm.ram.edac_ue,
            sm.ram.oom_kills,
            sm.ram.mce_errors.len(),
            sm.ram.memtest_entry.as_deref().unwrap_or("Not installed")
        ),
    ];
    if !sm.ram.issues.is_empty() {
        rlines.push(format!("Warnings: {}", sm.ram.issues.join(" ")));
    }
    rlines.join("\n")
}

pub fn format_ram_test_result_ui(res: &QuickRamTestResult) -> String {
    if !is_uk() {
        return res.message.clone();
    }
    let m = res.message.as_str();
    if m == "Skipped: available RAM is unknown or 0 MB (None)." {
        return "Пропущено: обсяг вільної ОЗП невідомий або дорівнює 0 МБ.".into();
    }
    if m.starts_with("Skipped: available RAM is unknown or 0 MB (") {
        return "Пропущено: обсяг вільної ОЗП невідомий або дорівнює 0 МБ.".into();
    }
    if let Some(rest) = m.strip_prefix("Skipped: available RAM (") {
        if let Some((mb, _)) = rest.split_once(" MB) is below safe headroom.") {
            return format!("Пропущено: обсяг вільної ОЗП ({mb} МБ) нижчий за безпечний резерв.");
        }
    }
    if m == "Skipped: mmap allocation failed." {
        return "Пропущено: не вдалося виділити буфер mmap.".into();
    }
    if m == "Quick RAM test cancelled." {
        return "Швидкий тест ОЗП скасовано.".into();
    }
    if let Some(rest) = m.strip_prefix("Passed (") {
        if let Some((mb, _)) = rest.split_once(" MB tested, 0 bit errors).") {
            return format!("Пройдено (перевірено {mb} МБ, 0 бітових помилок).");
        }
    }
    if let Some(rest) = m.strip_prefix("FAILED: ") {
        if let Some((errs, tail)) = rest.split_once(" bit mismatch(es) in ") {
            if let Some(mb) = tail.strip_suffix(" MB live test!") {
                return format!("ЗБІЙ: виявлено {errs} бітових розбіжностей у {mb} МБ живого тесту!");
            }
        }
    }
    m.to_string()
}

pub fn format_shell_ui(sh: &ShellScan) -> String {
    let none = if is_uk() { "немає" } else { "none" };
    let fmt_list = |v: &[String]| -> String {
        if v.is_empty() {
            none.into()
        } else {
            v.join(", ")
        }
    };
    if is_uk() {
        [
            format!("nfua-shell --doctor: {}", translate_doctor_summary_uk(&sh.doctor.summary)),
            format!(
                "Проблемні юніти systemd: користувача={} | системні={}",
                fmt_list(&sh.failed_units.user),
                fmt_list(&sh.failed_units.system)
            ),
            format!("Зупинені служби оболонки: {}", fmt_list(&sh.doctor.stopped_residents)),
            format!(
                "Недавні журнали збоїв (~/.cache/nfua/*/crash.log): {} програм(и)",
                sh.crashes.len()
            ),
        ]
        .join("\n")
    } else {
        [
            format!("nfua-shell --doctor: {}", sh.doctor.summary),
            format!(
                "Failed systemd units: user={} | system={}",
                fmt_list(&sh.failed_units.user),
                fmt_list(&sh.failed_units.system)
            ),
            format!("Stopped shell residents: {}", fmt_list(&sh.doctor.stopped_residents)),
            format!(
                "Recent crash logs (~/.cache/nfua/*/crash.log): {} app(s)",
                sh.crashes.len()
            ),
        ]
        .join("\n")
    }
}

// ---------------------------------------------------------------------------
// Full PC Checkup (`checkup_ui.rs`) UI Boundary Formatting
// ---------------------------------------------------------------------------

pub fn checkup_about_total(secs: u64) -> String {
    if is_uk() {
        format!("Близько {secs} с загалом · навантаження ЦП, ОЗП і ГП зупиняються за термолімітом")
    } else {
        format!("About {secs} s in total · CPU, RAM and GPU burns stop at their thermal limits")
    }
}

pub fn checkup_step_label_tr(index: usize) -> String {
    let title = checkup::STEPS.get(index).map_or("", |s| tr(s.title));
    if is_uk() {
        format!("Крок {}/{}: {title}...", index + 1, STEP_COUNT)
    } else {
        format!("Step {}/{}: {title}...", index + 1, STEP_COUNT)
    }
}

pub fn checkup_live_tr(live: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(live);
    }
    match live {
        "Working..." => Cow::Borrowed("Виконання..."),
        "Reading drive health..." => Cow::Borrowed("Читання стану накопичувачів..."),
        "Checking network link and router jitter..." => {
            Cow::Borrowed("Перевірка мережевого каналу та джитеру роутера...")
        }
        "Anti-Cheat readiness..." => Cow::Borrowed("Перевірка готовності до античитів..."),
        "Finished" => Cow::Borrowed("Завершено"),
        "Stopped by user" => Cow::Borrowed("Зупинено користувачем"),
        _ => {
            let s = live
                .replace(" · CPU ", " · ЦП ")
                .replace(" · GPU ", " · ГП ")
                .replace(" pass(es)", " проход.")
                .replace(" error(s)", " помил.")
                .replace(" GiB", " ГіБ");
            Cow::Owned(s)
        }
    }
}

pub fn checkup_elapsed_tr(mmss: &str) -> String {
    if is_uk() {
        format!("Минуло {mmss}")
    } else {
        format!("Elapsed {mmss}")
    }
}

pub fn checkup_sandbox_note(secs: u64) -> String {
    if is_uk() {
        format!(
            "Безпечна пісочниця: запущено із сеансу агента, тестів або режиму лише читання — навантаження обмежено {secs} с, крок ГП пропущено."
        )
    } else {
        format!(
            "Safe sandbox: started from an agent session, test harness, or read-only mode — burns are capped at {secs} s and the GPU stress step is skipped."
        )
    }
}

pub fn checkup_chip_status_tr(s: Status) -> &'static str {
    tr(s.pill())
}

pub fn checkup_short_chip_tr(id: &str) -> &'static str {
    let key = match id {
        "display" => "Display",
        "usb" => "USB",
        "mouse" => "Mouse",
        "cpu" => "CPU",
        "ram" => "RAM",
        "gpu" => "GPU",
        _ => "Disk · Net",
    };
    tr(key)
}

pub fn checkup_verdict_tr(r: &Report) -> String {
    if !is_uk() {
        return r.headline.clone();
    }
    match r.overall {
        Overall::Critical => format!(
            "ВИЯВЛЕНО {} {} — РЕКОМЕНДОВАНО ВИПРАВИТИ",
            r.issues,
            uk_plural(r.issues as i64, "КРИТИЧНУ ПРОБЛЕМУ", "КРИТИЧНІ ПРОБЛЕМИ", "КРИТИЧНИХ ПРОБЛЕМ")
        ),
        Overall::Attention => format!(
            "{} {} УВАГИ — ДИВ. ПІДКАЗКИ НИЖЧЕ",
            r.warnings,
            uk_plural(r.warnings as i64, "ПУНКТ ПОТРЕБУЄ", "ПУНКТИ ПОТРЕБУЮТЬ", "ПУНКТІВ ПОТРЕБУЮТЬ")
        ),
        Overall::Stopped => {
            let ran = r.results.len().saturating_sub(r.skipped);
            format!("ПЕРЕВІРКУ ЗУПИНЕНО — ВИКОНАНО {ran}/{STEP_COUNT} КРОКІВ")
        }
        Overall::AllClear => {
            if r.skipped > 0 {
                format!(
                    "УСЕ ГАРАЗД — ПК ГОТОВИЙ ДО КІБЕРСПОРТУ ({}/{STEP_COUNT} пройдено · {} пропущено)",
                    r.passed, r.skipped
                )
            } else {
                format!(
                    "УСЕ ГАРАЗД — ПК ГОТОВИЙ ДО КІБЕРСПОРТУ ({}/{STEP_COUNT} пройдено)",
                    r.passed
                )
            }
        }
    }
}

pub fn checkup_checking_head(done: usize) -> String {
    if is_uk() {
        format!("ПЕРЕВІРКА — ВИКОНАНО {done}/{STEP_COUNT} КРОКІВ")
    } else {
        format!("CHECKING — {done}/{STEP_COUNT} STEPS DONE")
    }
}

pub fn checkup_summary_sub(r: &Report) -> String {
    if is_uk() {
        let q = if r.quick { " · швидкий режим" } else { "" };
        format!(
            "{} пройдено · {} {} · {} {} · {} пропущено · завершено за {:.1} с{q}",
            r.passed,
            r.warnings,
            uk_plural(r.warnings as i64, "попередження", "попередження", "попереджень"),
            r.issues,
            uk_plural(r.issues as i64, "проблема", "проблеми", "проблем"),
            r.skipped,
            r.elapsed_s
        )
    } else {
        format!(
            "{} passed · {} warning{} · {} issue{} · {} skipped · finished in {:.1} s{}",
            r.passed,
            r.warnings,
            if r.warnings == 1 { "" } else { "s" },
            r.issues,
            if r.issues == 1 { "" } else { "s" },
            r.skipped,
            r.elapsed_s,
            if r.quick { " · quick mode" } else { "" }
        )
    }
}

pub fn checkup_where_to_look(advice: &str) -> String {
    if advice.is_empty() {
        return String::new();
    }
    if is_uk() {
        format!("Куди дивитись: {}", checkup_advice_tr(advice))
    } else {
        format!("Where to look: {advice}")
    }
}

pub fn checkup_metrics_tr(metrics: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(metrics);
    }
    match metrics {
        "Not run — checkup stopped" => Cow::Borrowed("Не виконано — перевірку зупинено"),
        "No hardware GPU driver · software rendering" => {
            Cow::Borrowed("Немає апаратного драйвера ГП · програмний рендеринг")
        }
        "No connected display link found" => Cow::Borrowed("Підключений дисплей не знайдено"),
        "No USB mouse or receiver found" => Cow::Borrowed("USB-мишу або приймач не знайдено"),
        "No libinput pointer found" => Cow::Borrowed("Вказівник libinput не знайдено"),
        "No X display to query" => Cow::Borrowed("Немає X11-дисплея для запиту"),
        "xinput is not available" => Cow::Borrowed("xinput недоступний"),
        "Skipped in sandbox" => Cow::Borrowed("Пропущено в пісочниці"),
        _ => {
            let s = metrics
                .replace("Active link", "Активний канал")
                .replace("Unknown", "Невідомо")
                .replace("Uncompressed", "Без стиснення")
                .replace("DSC Active", "DSC активний")
                .replace("Hz unknown", "Гц невідомо")
                .replace(" (max ", " (макс. ")
                .replace(" Hz", " Гц")
                .replace("Gbps", "Гбіт/с")
                .replace("Mbps", "Мбіт/с")
                .replace("Hz capable", "Гц макс.")
                .replace("Always Awake", "Завжди активний")
                .replace("Autosuspend On", "Автопризупинення УВІМК.")
                .replace("via hub", "через концентратор")
                .replace("CPU-Direct", "Напряму до ЦП")
                .replace("Chipset", "Чипсет")
                .replace("Integrated", "Інтегр.")
                .replace("Adaptive", "Адаптивне")
                .replace("Flat", "Пряме")
                .replace(" · speed ", " · швидк. ")
                .replace(" threads", " поток.")
                .replace(" checksum error(s)", " помил. контр. сум")
                .replace(" MCE · peak ", " MCE · пік ")
                .replace(" pattern pass(es)", " проход. шаблонів")
                .replace(" GB/s", " ГБ/с")
                .replace(" GiB", " ГіБ")
                .replace(" bit flip(s)", " бітов. збоїв")
                .replace("sandbox caps", "ліміти пісочниці")
                .replace("renderer unknown", "рендерер невідомий")
                .replace(" peak ", " пік ")
                .replace("drive(s) healthy", "диск(и) справні")
                .replace("drive(s) FAILING", "диск(и) НЕСПРАВНІ")
                .replace("Network down", "Мережа вимкнена")
                .replace("Link up", "Канал є")
                .replace(" · DNS ok", " · DNS ок")
                .replace("Router ", "Роутер ")
                .replace(" · jitter ", " · джитер ")
                .replace(" · Anti-Cheat ", " · Античит ")
                .replace(" мс", " ms");
            Cow::Owned(s)
        }
    }
}

pub fn checkup_advice_tr(advice: &str) -> Cow<'_, str> {
    if !is_uk() || advice.is_empty() {
        return Cow::Borrowed(advice);
    }
    match advice {
        "Desktop and games render on the CPU: install / repair the GPU driver." => {
            Cow::Borrowed("Стільниця та ігри рендеряться на ЦП: встановіть або оновіть драйвер ГП.")
        }
        "No monitor reported over DRM / RandR." => {
            Cow::Borrowed("DRM / RandR не повідомляє про жоден монітор.")
        }
        "Plug in a USB mouse / receiver to grade its port." => {
            Cow::Borrowed("Підключіть USB-мишу або приймач, щоб перевірити порт.")
        }
        "No relative pointer reported by the X server." => {
            Cow::Borrowed("Сервер X11 не повідомляє про жоден відносний вказівник.")
        }
        "Run the checkup inside the desktop session." => {
            Cow::Borrowed("Запустіть перевірку всередині стільничного сеансу.")
        }
        "Install the xinput tool to read pointer settings." => {
            Cow::Borrowed("Встановіть утиліту xinput для читання параметрів миші.")
        }
        "Wrong results under load: back off the CPU overclock / undervolt and retest" => {
            Cow::Borrowed("Помилки обчислень під навантаженням: зменште розгін / андервольт ЦП і повторіть тест")
        }
        "Thermal cutoff hit: check the cooler mount, paste and fan curve" => {
            Cow::Borrowed("Спрацював термоліміт: перевірте кріплення кулера, термопасту й криву обертів")
        }
        "Stopped before the end" => Cow::Borrowed("Зупинено до завершення"),
        "Bit flips found: relax memory timings / the memory overclock profile, then run a long RAM Test" => {
            Cow::Borrowed("Знайдено бітові збої: послабте таймінги / профіль розгону ОЗП та запустіть тривалий тест ОЗП")
        }
        "Stopped at the CPU thermal cutoff: check cooling" => {
            Cow::Borrowed("Зупинено за термолімітом ЦП: перевірте охолодження")
        }
        "GPU load is off in agent / test sessions" => {
            Cow::Borrowed("Навантаження ГП вимкнене в сеансі агента чи тестах")
        }
        "Software renderer: games run on the CPU — install / repair the GPU driver" => {
            Cow::Borrowed("Програмний рендерер: ігри працюють на ЦП — встановіть або оновіть драйвер ГП")
        }
        "GPU thermal cutoff hit: clean the fans / check the card's cooling" => {
            Cow::Borrowed("Спрацював термоліміт ГП: очистіть вентилятори / перевірте охолодження карти")
        }
        "No active network link" => Cow::Borrowed("Немає активного мережевого підключення"),
        "Link up but no default router" => Cow::Borrowed("Канал є, але відсутній типовий роутер"),
        "No DNS servers configured" => Cow::Borrowed("DNS-сервери не налаштовані"),
        _ => {
            let s = advice
                .replace(" runs at ", " працює на ")
                .replace(" but supports ", ", але підтримує ")
                .replace(": raise the refresh rate", ": підвищте частоту оновлення")
                .replace(" logged ", " зафіксував ")
                .replace(" link errors: reseat or replace the cable", " помилок каналу: перепідключіть або замініть кабель")
                .replace(" sits behind a hub: plug it straight into a rear root port", " підключено через хаб: вставте напряму в задній порт плати")
                .replace(" is capped at ", " обмежено швидкістю ")
                .replace(" (1000 Hz max)", " (макс. 1000 Гц)")
                .replace(" has USB autosuspend on: set it Always Awake", " має увімкнене автопризупинення USB: увімкніть «Завжди активний»")
                .replace(" has no raw HID (hidraw) access for its config tools", " не має доступу до hidraw для утиліт налаштування")
                .replace(" shares its controller with audio / webcam / hub traffic: move it to Bus ", " ділить контролер із трафіком аудіо / камери / хабу: перемістіть на шину ")
                .replace(" uses adaptive acceleration: switch to Flat", " використовує адаптивне прискорення: перемкніть на Пряме (Flat)")
                .replace(" speed is ", " має швидкість ")
                .replace(": set it to 0.00 for true 1:1", ": встановіть 0.00 для точного 1:1")
                .replace("CPU reached ", "ЦП досяг ")
                .replace("): improve cooling", "): покращте охолодження")
                .replace("GPU reached ", "ГП досяг ")
                .replace("): improve case airflow", "): покращте вентиляцію корпусу")
                .replace("GPU burn could not run: ", "Тест ГП не запустився: ")
                .replace("SMART reports failing drive(s): ", "SMART повідомляє про несправні накопичувачі: ")
                .replace(" — back up now", " — негайно створіть резервну копію")
                .replace("Router jitter ", "Джитер роутера ")
                .replace(": prefer a wired link or a less busy Wi-Fi channel", ": надайте перевагу дротовому з'єднанню або менш завантаженому каналу Wi-Fi")
                .replace("Anti-Cheat readiness ", "Готовність до античитів ")
                .replace(": open the checklist for the missing items", ": відкрийте список для перегляду відсутніх пунктів");
            Cow::Owned(s)
        }
    }
}

pub fn checkup_start_err_tr(err: &str) -> String {
    if !is_uk() {
        return err.to_string();
    }
    if let Some(e) = err.strip_prefix("Could not start the checkup: ") {
        format!("Не вдалося запустити перевірку: {e}")
    } else if let Some(e) = err.strip_prefix("Could not open Settings (") {
        format!("Не вдалося відкрити Параметри ({e}")
    } else {
        err.to_string()
    }
}

// ---------------------------------------------------------------------------
// Stress & Stability (`stress_ui.rs`) UI Boundary Formatting
// ---------------------------------------------------------------------------

pub fn stress_mode_subtitle(idx: usize) -> &'static str {
    let key = match idx {
        0 => "Per-core checksum burn",
        1 => "4-pattern bit-flip verify",
        2 => "Offscreen shader burn",
        _ => "CPU + GPU together",
    };
    tr(key)
}

pub fn stress_cutoff_hint(kind: StressKind, cpu_c: f32, gpu_c: f32) -> String {
    if is_uk() {
        match kind {
            StressKind::Cpu | StressKind::Ram => format!("Термоліміт ЦП {cpu_c:.0} °C"),
            StressKind::Gpu => format!("Термоліміт ГП {gpu_c:.0} °C"),
            StressKind::Power => format!("Термоліміт ЦП {cpu_c:.0} °C · ГП {gpu_c:.0} °C"),
        }
    } else {
        match kind {
            StressKind::Cpu | StressKind::Ram => format!("CPU cutoff {cpu_c:.0} °C"),
            StressKind::Gpu => format!("GPU cutoff {gpu_c:.0} °C"),
            StressKind::Power => format!("CPU cutoff {cpu_c:.0} °C · GPU cutoff {gpu_c:.0} °C"),
        }
    }
}

pub fn stress_sandbox_note(secs: u64, threads: usize, ram_mib: u64) -> String {
    if is_uk() {
        format!(
            "Безпечна пісочниця: запущено із сеансу агента, тестів або режиму лише читання — запуски обмежено {secs} с, {threads} потоками ЦП та {ram_mib} МіБ ОЗП, без навантаження на ГП."
        )
    } else {
        format!(
            "Safe sandbox: started from an agent session, test harness, or read-only mode — runs are capped at {secs} s, {threads} CPU threads and {ram_mib} MiB RAM, and the GPU is not loaded."
        )
    }
}

pub fn stress_tile_cutoff(cutoff: f32) -> String {
    if is_uk() {
        format!("ліміт {cutoff:.0} °C")
    } else {
        format!("cutoff {cutoff:.0} °C")
    }
}

pub fn stress_tile_peak_cutoff(peak: &str, cutoff: f32) -> String {
    if is_uk() {
        format!("пік {peak} · ліміт {cutoff:.0}")
    } else {
        format!("peak {peak} · cutoff {cutoff:.0}")
    }
}

pub fn stress_tile_pinned(pinned: usize) -> String {
    if is_uk() {
        format!("{pinned} закріплено за ядром")
    } else {
        format!("{pinned} pinned to their core")
    }
}

pub fn stress_tile_threads(threads: usize) -> String {
    if is_uk() {
        format!(
            "{threads} {}",
            uk_plural(threads as i64, "потік", "потоки", "потоків")
        )
    } else {
        format!("{threads} threads")
    }
}

pub fn stress_renderer_kind_tr(software: bool) -> &'static str {
    if software {
        tr("Software")
    } else if is_uk() {
        "Апаратний"
    } else {
        "Hardware"
    }
}

pub fn stress_throttle_val_tr(r: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(r);
    }
    let s = r
        .replace("power cap", "ліміт живлення")
        .replace("hardware slowdown", "апаратне зниження")
        .replace("thermal (software)", "термічний (прогр.)")
        .replace("thermal (hardware)", "термічний (апар.)")
        .replace("power brake", "гальмування живлення")
        .replace("display clock", "частота дисплея");
    Cow::Owned(s)
}

pub fn stress_error_banner_head(n: u64) -> String {
    if is_uk() {
        format!(
            "ВИЯВЛЕНО {n} {}",
            uk_plural(n as i64, "ПОМИЛКУ", "ПОМИЛКИ", "ПОМИЛОК")
        )
    } else {
        format!("{n} ERROR{} DETECTED", if n == 1 { "" } else { "S" })
    }
}

pub fn stress_mce_detail(n: u64) -> String {
    if is_uk() {
        format!(
            "Ядро зафіксувало нових подій machine-check / ECC під час тесту: {n}."
        )
    } else {
        format!("The kernel logged {n} new machine-check / ECC event(s) during the run.")
    }
}

pub fn stress_running_detail(kind: StressKind) -> String {
    if is_uk() {
        format!(
            "{} триває — поки що кожен результат збігається з еталоном.",
            tr(kind.label())
        )
    } else {
        format!(
            "{} running — every result matches its reference so far.",
            kind.label()
        )
    }
}

pub fn stress_reason_tr(reason: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(reason);
    }
    match reason {
        "Stopped by user" => Cow::Borrowed("Зупинено користувачем"),
        "Stopped by user (Esc)" => Cow::Borrowed("Зупинено користувачем (Esc)"),
        "Stopped: window closed" => Cow::Borrowed("Зупинено: вікно закрито"),
        "Stopped: left the Stress & Stability tab" => {
            Cow::Borrowed("Зупинено: перехід з вкладки Стрес-тесту")
        }
        "Stopped: all workers ended" => Cow::Borrowed("Зупинено: усі потоки завершились"),
        "Stopped: could not reserve the RAM slice" => {
            Cow::Borrowed("Зупинено: не вдалося зарезервувати частку ОЗП")
        }
        _ => {
            if let Some(rest) = reason.strip_prefix("Stopped safely: CPU hit ") {
                if let Some(t) = rest.strip_suffix(" °C thermal limit") {
                    return Cow::Owned(format!(
                        "Безпечно зупинено: ЦП досяг термоліміту {t} °C"
                    ));
                }
            }
            if let Some(rest) = reason.strip_prefix("Stopped safely: GPU hit ") {
                if let Some(t) = rest.strip_suffix(" °C thermal limit") {
                    return Cow::Owned(format!(
                        "Безпечно зупинено: ГП досяг термоліміту {t} °C"
                    ));
                }
            }
            if let Some(dur) = reason.strip_prefix("Completed: ") {
                if let Some(d) = dur.strip_suffix(" duration reached") {
                    let d_uk = d.replace(" min", " хв").replace(" s", " с");
                    return Cow::Owned(format!("Завершено: досягнуто тривалості {d_uk}"));
                }
            }
            if let Some(e) = reason.strip_prefix("GPU burn could not run: ") {
                return Cow::Owned(format!("Навантаження ГП не запустилось: {e}"));
            }
            if let Some(rest) = reason.strip_prefix("Core #") {
                return Cow::Owned(
                    format!("Ядро #{rest}")
                        .replace("checksum mismatch in batch", "розбіжність контрольної суми в партії")
                        .replace("expected", "очікувалось")
                        .replace("got", "отримано"),
                );
            }
            if let Some(rest) = reason.strip_prefix("RAM bit flip — ") {
                return Cow::Owned(format!("Бітовий збій ОЗП — {rest}"));
            }
            Cow::Borrowed(reason)
        }
    }
}

pub fn stress_note_tr(note: &str) -> Cow<'_, str> {
    if !is_uk() {
        return Cow::Borrowed(note);
    }
    if note == "GPU half of the power burn skipped in this session." {
        return Cow::Borrowed("Частину навантаження ГП у цьому сеансі пропущено.");
    }
    if note.starts_with("Sandbox caps: ") {
        return Cow::Owned(stress_sandbox_note(
            stress::SANDBOX_MAX_SECS,
            stress::SANDBOX_MAX_THREADS,
            stress::SANDBOX_MAX_RAM_BYTES / (1024 * 1024),
        ));
    }
    Cow::Borrowed(note)
}

pub fn stress_banner_state_tr(running: bool, mmss: &str) -> String {
    if is_uk() {
        if running {
            format!("ВИКОНУЄТЬСЯ · {mmss}")
        } else {
            format!("ЗАВЕРШЕНО · {mmss}")
        }
    } else if running {
        format!("RUNNING · {mmss}")
    } else {
        format!("FINISHED · {mmss}")
    }
}

pub fn stress_remaining_tr(mmss: &str) -> String {
    if is_uk() {
        format!("Залишилось {mmss}")
    } else {
        format!("Remaining {mmss}")
    }
}

pub fn stress_cores_sub_tr(total: usize, pinned: usize, bad: usize) -> String {
    if is_uk() {
        let tail = if bad == 0 {
            tr("every core matches its golden checksum").to_string()
        } else {
            format!(
                "{bad} {} повернули хибну контрольну суму",
                uk_plural(bad as i64, "ядро", "ядра", "ядер")
            )
        };
        format!(
            "{total} {}, {pinned} закріплено · {tail}",
            uk_plural(total as i64, "потік", "потоки", "потоків")
        )
    } else if bad == 0 {
        format!("{total} threads, {pinned} pinned · every core matches its golden checksum")
    } else {
        format!("{total} threads, {pinned} pinned · {bad} core(s) returned a wrong checksum")
    }
}

pub fn stress_sw_renderer_warn(renderer: &str) -> String {
    if is_uk() {
        format!(
            "Програмний рендерер ({renderer}): апаратний контекст ГП недоступний, тому це навантаження виконується на ЦП і не перевіряє відеокарту."
        )
    } else {
        format!(
            "Software renderer ({renderer}): no hardware GPU context is available, so this load runs on the CPU and says nothing about the graphics card."
        )
    }
}

pub fn stress_sparkline_cutoff(cutoff: f32) -> String {
    if is_uk() {
        format!("ліміт {cutoff:.0} °C")
    } else {
        format!("cutoff {cutoff:.0} °C")
    }
}

// ---------------------------------------------------------------------------
// Internal Ukrainian Pattern Translators for Dynamic Backend Findings
// ---------------------------------------------------------------------------

fn translate_status_word_uk(s: &str) -> String {
    match s {
        "enabled" => "увімкнено".into(),
        "disabled" => "вимкнено".into(),
        "static" => "статичний".into(),
        "active" => "активна".into(),
        "inactive" => "неактивна".into(),
        "unknown" | "Unknown" => "невідомо".into(),
        "suspended" | "asleep (power saving)" => "призупинено (енергозбереження)".into(),
        "powered down" => "вимкнено живлення".into(),
        "unavailable" => "недоступно".into(),
        "awake" => "активний".into(),
        other => other.to_string(),
    }
}

fn translate_wear_uk(s: &str) -> String {
    if s == "Requires admin tool (unprivileged sysfs)" {
        "потрібна утиліта адміна (обмежений sysfs)".into()
    } else {
        s.to_string()
    }
}

fn translate_ctrl_label_uk(s: &str) -> String {
    s.replace("CPU-direct xHCI", "Прямий до ЦП xHCI")
        .replace("Chipset / add-in PCIe xHCI", "Чипсет / плата розширення PCIe xHCI")
        .replace("Chipset PCIe switch xHCI", "Комутатор чипсета PCIe xHCI")
        .replace("Chipset PCIe switch", "Комутатор чипсета PCIe")
        .replace("Unknown USB controller", "Невідомий USB-контролер")
        .replace("PCIe hops", "переходів PCIe")
}

fn translate_usb_issue_uk(s: &str) -> String {
    s.replace("Through USB hub", "Через USB-концентратор")
        .replace("USB autosuspend is 'auto' (may add wake stutter)", "Автопризупинення USB у стані 'auto' (можливі мікрофризи)")
        .replace("On chipset PCIe switch", "На комутаторі PCIe чипсета")
        .replace("Shares xHCI controller with", "Ділить контролер xHCI з:")
}

fn translate_usb_advice_uk(s: &str) -> String {
    match s {
        "Plug directly into a rear motherboard USB port instead of a monitor or external hub." => {
            "Підключіть напряму в задній порт материнської плати замість монітора чи зовнішнього хабу."
        }
        "Move to a CPU-direct rear USB port (usually upper rear I/O) away from audio/webcam/USB storage." => {
            "Перенесіть у прямий до ЦП задній порт USB (зазвичай верхня панель), подалі від аудіо/камери/дисків."
        }
        "Move high-bandwidth audio/webcam/USB drive to a different USB controller bank." => {
            "Перепідключіть аудіо/вебкамеру/USB-накопичувач на інший контролер USB."
        }
        "Set USB power control to 'on' (disable autosuspend) if pointer wakes sluggishly." => {
            "Встановіть керування живленням USB у 'on' (вимкніть автопризупинення), якщо миша прокидається із затримкою."
        }
        "Direct clean path." => "Прямий чистий шлях.",
        other => other,
    }
    .to_string()
}

fn translate_pcie_note_uk(s: &str) -> String {
    s.replace("Integrated / no PCIe slot link", "Інтегрований / без слоту PCIe")
        .replace("Full link", "Повний канал")
        .replace("Link width downgraded:", "Ширина каналу знижена:")
        .replace("active (device supports", "активно (пристрій підтримує")
        .replace("Idle power-saving speed (", "Енергоощадна швидкість у простої (")
        .replace(", full ", ", повна ширина ")
        .replace(" width; max ", "; макс. ")
        .replace("Link speed ", "Швидкість каналу ")
        .replace("(device max ", "(макс. пристрою ")
}

fn translate_pcie_advice_uk(s: &str) -> String {
    match s {
        "Ensure the GPU is in the primary top x16 CPU slot and check BIOS/riser seating." => {
            "Переконайтесь, що ГП вставлено у верхній слот x16 ЦП, і перевірте контакт або райзер."
        }
        "Check M.2 slot lane sharing in motherboard manual (chipset/SATA sharing)." => {
            "Перевірте розподіл ліній M.2 у посібнику материнської плати."
        }
        "Verify M.2/PCIe slot generation (CPU-direct Gen4/Gen5 vs chipset Gen3 slot)." => {
            "Перевірте покоління слоту M.2/PCIe (прямий Gen4/Gen5 ЦП або чипсетний Gen3)."
        }
        other => other,
    }
    .to_string()
}

fn translate_gpu_card_name_uk(s: &str) -> String {
    match s {
        "NVIDIA graphics" => "Графіка NVIDIA".into(),
        "AMD Radeon graphics" => "Графіка AMD Radeon".into(),
        "Intel graphics" => "Графіка Intel".into(),
        _ => s.to_string(),
    }
}

fn translate_gpu_issue_uk(s: &str) -> String {
    match s {
        "No hardware GPU driver detected (llvmpipe/software fallback risk)" => {
            "Не виявлено апаратного драйвера ГП (ризик програмного рендерингу llvmpipe)".into()
        }
        "No Vulkan ICD JSON files found in /usr/share/vulkan/icd.d" => {
            "Не знайдено JSON-файлів Vulkan ICD у /usr/share/vulkan/icd.d".into()
        }
        "Display link / HDMI CED or DP symbol errors detected (try a shorter certified cable)" => {
            "Виявлено помилки каналу дисплея HDMI CED або DP (спробуйте коротший сертифікований кабель)".into()
        }
        other => other.to_string(),
    }
}

fn translate_vram_error_uk(s: &str) -> String {
    s.replace("uncorrectable RAS VRAM error(s)", "невиправних помилок RAS VRAM")
        .replace("uncorrectable remapped VRAM rows", "невиправних переназначених рядків VRAM")
}

fn translate_vram_skip_uk(s: &str) -> String {
    match s {
        "Skipped on offscreen platform (no hardware VRAM context)." => {
            "Пропущено на позаекранній платформі (немає апаратного контексту VRAM).".into()
        }
        "No active X11 display for OpenGL VRAM context." => {
            "Немає активного X11-дисплея для контексту OpenGL VRAM.".into()
        }
        "Skipped (unverified: OpenGL/GLX libraries unavailable)." => {
            "Пропущено (не перевірено: бібліотеки OpenGL/GLX недоступні).".into()
        }
        "Skipped (unverified: GLX symbols unavailable in active runtime)." => {
            "Пропущено (не перевірено: символи GLX недоступні).".into()
        }
        "Skipped: could not open X11 display for GLX context." => {
            "Пропущено: не вдалося відкрити X11-дисплей для контексту GLX.".into()
        }
        "Skipped: no GLX Pbuffer FBConfig available." => {
            "Пропущено: немає доступної конфігурації GLX Pbuffer FBConfig.".into()
        }
        "Skipped: offscreen OpenGL pbuffer unavailable." => {
            "Пропущено: позаекранний буфер OpenGL pbuffer недоступний.".into()
        }
        "Skipped: OpenGL context unavailable." => {
            "Пропущено: контекст OpenGL недоступний.".into()
        }
        "Skipped (unverified: OpenGL buffer readback API unavailable in active context)." => {
            "Пропущено (не перевірено: API зворотної перевірки буфера OpenGL недоступне).".into()
        }
        "Skipped (unverified: could not allocate test GPU buffer)." => {
            "Пропущено (не перевірено: не вдалося виділити тестовий буфер ГП).".into()
        }
        _ => {
            if let Some(rest) = s.strip_prefix("Software renderer (") {
                if let Some((ren, _)) = rest.split_once(") active") {
                    return format!(
                        "Активний програмний рендерер ({ren}) — фізичну перевірку VRAM пропущено."
                    );
                }
            }
            s.to_string()
        }
    }
}

fn translate_dsc_uk(s: &str) -> String {
    match s {
        "DSC Active" => "DSC активне".into(),
        "Uncompressed" => "Без стиснення".into(),
        "Unknown" => "Невідомо".into(),
        other => other.to_string(),
    }
}

fn translate_cable_uk(s: &str) -> String {
    if s == "OK" {
        return "ОК".into();
    }
    if let Some(rest) = s.strip_prefix("Warning: ") {
        if let Some((n, _)) = rest.split_once(" link errors detected") {
            return format!("Увага: виявлено {n} помилок каналу");
        }
    }
    s.to_string()
}

fn translate_audio_issues_uk(issues: &[String]) -> String {
    issues
        .iter()
        .map(|s| {
            if s == "Default audio output is Dummy Output (auto_null) — no real sound device active." {
                "Типовий аудіовихід — фіктивний (auto_null): реальний звуковий пристрій не активний.".into()
            } else if let Some(rest) = s.strip_prefix("Audio service ") {
                rest.replace(" is ", ": стан — ").replace("Audio service ", "Аудіослужба ")
            } else if let Some(rest) = s.strip_prefix("Bluetooth headset in low-quality HFP/HSP call profile (") {
                let name = rest.strip_suffix(").").unwrap_or(rest);
                format!("Гарнітура Bluetooth у низькоякісному профілі дзвінків HFP/HSP ({name}).")
            } else {
                s.clone()
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn translate_bt_issues_uk(issues: &[String]) -> String {
    issues
        .iter()
        .map(|s| {
            if s == "Bluetooth firmware download recovery failed (-19) on USB controller (btusb)." {
                "Помилка відновлення завантаження прошивки Bluetooth (-19) на USB-контролері (btusb).".into()
            } else {
                s.clone()
            }
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn translate_bt_tip_uk(tip: &str) -> String {
    if tip.starts_with("Intel AX200/AX201 Bluetooth controllers") {
        "Контролери Bluetooth Intel AX200/AX201 можуть блокуватись після теплого перезавантаження з іншої ОС. Повністю вимкніть живлення на 10 секунд (холодний старт), щоб скинути USB-модуль Bluetooth.".into()
    } else {
        tip.to_string()
    }
}

fn translate_net_status_uk(s: &str) -> String {
    if s == "Reachable (DNS resolved)" {
        return "Доступний (DNS працює)".into();
    }
    if s == "Skipped (offline/fast scan)" {
        return "Пропущено (офлайн/швидке сканування)".into();
    }
    if let Some(rest) = s.strip_prefix("Unreachable (DNS lookup timed out after ") {
        let secs = rest.strip_suffix(')').unwrap_or(rest);
        return format!("Недоступний (тайм-аут запиту DNS після {secs})");
    }
    if let Some(e) = s.strip_prefix("Unreachable (") {
        let inner = e.strip_suffix(')').unwrap_or(e);
        return format!("Недоступний ({inner})");
    }
    s.to_string()
}

fn translate_net_issues_uk(issues: &[String]) -> String {
    issues
        .iter()
        .map(|s| match s.as_str() {
            "No active network link (Ethernet unplugged or Wi-Fi disconnected)." => {
                "Немає активного мережевого каналу (кабель Ethernet витягнуто або Wi-Fi вимкнено).".into()
            }
            "Link is up, but no default router/gateway route was found." => {
                "Канал активний, але не знайдено маршрут типового шлюзу/роутера.".into()
            }
            "No DNS nameservers configured in /etc/resolv.conf." => {
                "DNS-сервери не налаштовані у /etc/resolv.conf.".into()
            }
            "Possible stuck VPN DNS routing (~.) with VPN interface down." => {
                "Ймовірно зависла маршрутизація VPN DNS (~.) за вимкненого VPN-інтерфейсу.".into()
            }
            other => other.to_string(),
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn translate_storage_notes_uk(notes: &[String]) -> String {
    notes
        .iter()
        .map(|s| {
            if s == "dpkg --audit reported unconfigured/broken packages." {
                return "dpkg --audit виявив ненастроєні або пошкоджені пакунки.".into();
            }
            if s == "apt-get check reported broken dependencies." {
                return "apt-get check виявив порушені залежності.".into();
            }
            if let Some(rest) = s.strip_prefix("Root filesystem (/) is low on space (") {
                return format!("На кореневому розділі (/) мало місця ({rest}")
                    .replace(" used, ", " зайнято, ")
                    .replace(" MB free).", " МБ вільно).");
            }
            if let Some(rest) = s.strip_prefix("/boot/efi is critically low on space (") {
                return format!("На /boot/efi критично мало місця ({rest}")
                    .replace(" MB free).", " МБ вільно).");
            }
            if let Some(st) = s.strip_prefix("SSD TRIM timer (fstrim.timer) is ") {
                let st = st.trim_end_matches('.');
                return format!(
                    "Таймер SSD TRIM (fstrim.timer): {}.",
                    translate_status_word_uk(st)
                );
            }
            if let Some(rest) = s.strip_prefix("Read-only NTFS drive(s) detected (") {
                let devs = rest.split("):").next().unwrap_or("");
                return format!(
                    "Виявлено томи NTFS лише для читання ({devs}): швидкий запуск або гібернація іншої ОС блокує розділи NTFS. Повністю вимкніть іншу ОС для безпечного запису."
                );
            }
            s.clone()
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn translate_ram_issues_uk(issues: &[String]) -> String {
    issues
        .iter()
        .map(|s| {
            if s == "Machine Check Exception (MCE) memory hardware errors logged." {
                return "Зафіксовано апаратні помилки пам'яті Machine Check Exception (MCE).".into();
            }
            if s == "RAM appears to be running in Single-channel mode (reduced memory bandwidth)." {
                return "Схоже, ОЗП працює в одноканальному режимі (знижена пропускна здатність).".into();
            }
            if let Some(rest) = s.strip_prefix("EDAC reported ") {
                if let Some((n, _)) = rest.split_once(" uncorrectable hardware memory error(s)!") {
                    return format!("EDAC зафіксував невиправних апаратних помилок пам'яті: {n}!");
                }
                if let Some((n, _)) = rest.split_once(" correctable memory ECC error(s).") {
                    return format!("EDAC зафіксував виправних помилок ECC пам'яті: {n}.");
                }
            }
            if let Some(rest) = s.strip_prefix("Kernel recorded ") {
                if let Some((n, _)) = rest.split_once(" out-of-memory (OOM) process kill(s) this boot.") {
                    return format!("Ядро зафіксувало аварійних завершень процесів (OOM) за це завантаження: {n}.");
                }
            }
            if s.contains(" running at ") && s.contains(" below rated ") {
                return s
                    .replace(" running at ", " працює на ")
                    .replace(" below rated ", " замість номінальних ")
                    .replace(" (check XMP/EXPO in BIOS).", " (перевірте XMP/EXPO в BIOS).");
            }
            s.clone()
        })
        .collect::<Vec<_>>()
        .join(" ")
}

fn translate_doctor_summary_uk(s: &str) -> String {
    if s == "All shell checks OK" {
        return "Усі перевірки оболонки ОК".into();
    }
    if s == "Skipped in test environment." {
        return "Пропущено в тестовому середовищі.".into();
    }
    if s == "nfua-shell not found." {
        return "nfua-shell не знайдено.".into();
    }
    if s == "nfua-shell --doctor failed." {
        return "nfua-shell --doctor завершився з помилкою.".into();
    }
    if let Some((n, _)) = s.split_once(" issue(s) reported") {
        if let Ok(cnt) = n.trim().parse::<i64>() {
            return format!(
                "Виявлено {} {}",
                cnt,
                uk_plural(cnt, "проблему", "проблеми", "проблем")
            );
        }
    }
    s.to_string()
}
