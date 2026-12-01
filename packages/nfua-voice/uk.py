"""Ukrainian commands: the spoken Ukrainian sentence -> the English command the rules know.

    uk.translate("Відкрий Хром.")        # "open chrome"
    uk.translate("Гучність 60")          # "volume 60"
    uk.translate("Open Chrome")          # unchanged (no Cyrillic)

Standard library only. Whole phrases first (longest first), then single words, then numbers in
words; what is left in Cyrillic (an app or game name said in Ukrainian) is transliterated, so
"Відкрий Дота" finds "Dota 2". The words after "надрукуй / напиши" (type) are kept as said.
"""
import re

# Phrases (lower case, apostrophes as ' ) -> English command words. Longest match wins.
PHRASES = {
    # verbs
    "відкрий": "open", "відкрити": "open", "запусти": "open", "запустити": "open", "увімкни": "open",
    "закрий": "close", "закрити": "close", "вийди з": "close", "заверши": "close",
    "згорни": "minimize", "згорнути": "minimize", "розгорни": "maximize", "розгорнути": "maximize",
    "віднови вікно": "restore the window", "перейди до": "switch to", "перейди в": "switch to",
    "переключись на": "switch to", "переключи на": "switch to", "покажи": "show",
    # the active window, desktops
    "закрий це вікно": "close this window", "закрий вікно": "close this window",
    "згорни все": "minimize everything", "покажи робочий стіл": "show desktop",
    "наступний робочий стіл": "next desktop", "попередній робочий стіл": "previous desktop",
    "новий робочий стіл": "new desktop", "робочий стіл": "desktop", "перегляд завдань": "task view",
    "прикріпи ліворуч": "snap left", "прикріпи праворуч": "snap right", "вліво": "left", "вправо": "right",
    "ліворуч": "left", "праворуч": "right",
    # sound
    "гучніше": "louder", "голосніше": "louder", "тихіше": "quieter", "зроби гучніше": "louder",
    "зроби тихіше": "quieter", "вимкни звук": "mute", "увімкни звук": "unmute", "без звуку": "mute",
    "гучність": "volume", "звук": "sound", "максимальна гучність": "max volume",
    # screen, media, other
    "яскравість": "brightness", "максимальна яскравість": "brightness max", "приглуши екран": "dim the screen",
    "зроби скріншот": "take a screenshot", "скріншот": "screenshot", "знімок екрана": "screenshot",
    "заблокуй комп'ютер": "lock the computer", "заблокуй екран": "lock the screen", "заблокуй": "lock",
    "наступний трек": "next track", "наступна пісня": "next track", "попередній трек": "previous track",
    "попередня пісня": "previous track", "пауза": "pause", "продовжи": "play", "відтвори": "play",
    "котра година": "what time is it", "скільки часу": "what time is it", "яка година": "what time is it",
    "яке сьогодні число": "whats the date", "яка сьогодні дата": "whats the date", "яка дата": "whats the date",
    "шукай": "search for", "знайди": "search for", "пошукай": "search for", "загугли": "google",
    "на ютубі": "on youtube", "в ютубі": "on youtube", "у ютубі": "on youtube", "в гуглі": "on google",
    "файли": "files", "в файлах": "in files",
    "постав таймер на": "set a timer for", "таймер на": "timer for", "нагадай мені через": "remind me in",
    "нагадай через": "remind me in", "скасуй таймери": "cancel all timers",
    "хвилин": "minutes", "хвилини": "minutes", "хвилину": "minute", "хвилина": "minute",
    "секунд": "seconds", "секунди": "seconds", "годин": "hours", "години": "hours", "годину": "hour",
    "розбуди мене о": "wake me at", "розбуди мене в": "wake me at", "розбуди о": "wake me at",
    "будильник на": "set an alarm for", "постав будильник на": "set an alarm for", "на будні": "on weekdays",
    "по буднях": "on weekdays", "на вихідні": "on weekends", "щодня": "every day",
    "запусти секундомір": "start the stopwatch", "увімкни секундомір": "start the stopwatch",
    "зупини секундомір": "stop the stopwatch", "скинь секундомір": "reset the stopwatch", "секундомір": "stopwatch",
    "коло": "lap", "почни фокус": "start focus", "запусти фокус": "start focus", "зупини фокус": "stop focus",
    "пауза фокусу": "pause focus", "почни помідор": "start a pomodoro", "пропусти перерву": "skip the break",
    "скільки залишилось": "how long is left", "скільки лишилось": "how long is left",
    "скасуй таймер": "cancel the timer", "скасуй усі таймери": "cancel all timers", "скасуй всі таймери": "cancel all timers",
    "поставь таймер на": "set a timer for", "таймер": "timer", "о": "at",
    "не турбувати": "do not disturb", "вимкни не турбувати": "turn off do not disturb",
    "режим гри": "game mode", "ігровий режим": "game mode", "увімкни режим гри": "turn on game mode",
    "вимкни режим гри": "turn off game mode",
    "зміни розкладку": "switch layout", "переключи розкладку": "switch layout", "зміни мову": "switch layout",
    "на англійську": "to english", "на українську": "to ukrainian",
    "що я можу сказати": "what can i say", "допомога": "help", "останні команди": "last commands",
    "скасуй": "cancel", "відміна": "cancel", "нічого": "nothing",
    "налаштування": "settings", "параметри": "settings",
    # common app and site names said in Ukrainian
    "хром": "chrome", "гугл хром": "google chrome", "браузер": "browser", "стім": "steam", "пейнт": "paint",
    "калькулятор": "calculator", "блокнот": "notepad", "провідник": "explorer", "термінал": "terminal",
    "диспетчер завдань": "task manager", "диспетчер пристроїв": "device manager", "ютуб": "youtube",
    "гугл": "google", "телеграм": "telegram", "дота": "dota", "торрент": "torrent",
    "завантаження": "downloads", "документи": "documents", "зображення": "pictures", "музика": "music",
    "кошик": "recycle bin", "і": "and", "та": "and", "на": "to", "до": "to", "мені": "me", "будь ласка": "please",
}
TYPE_WORDS = ("надрукуй", "напиши", "набери")

NUMBERS = {
    "нуль": 0, "один": 1, "одна": 1, "одну": 1, "два": 2, "дві": 2, "три": 3, "чотири": 4, "п'ять": 5,
    "шість": 6, "сім": 7, "вісім": 8, "дев'ять": 9, "десять": 10, "одинадцять": 11, "дванадцять": 12,
    "п'ятнадцять": 15, "двадцять": 20, "тридцять": 30, "сорок": 40, "п'ятдесят": 50, "шістдесят": 60,
    "сімдесят": 70, "вісімдесят": 80, "дев'яносто": 90, "сто": 100,
}

# Transliteration for names (г -> g: in names it is mostly an English g, "Телеграм", "Гугл").
LATIN = {"а": "a", "б": "b", "в": "v", "г": "g", "ґ": "g", "д": "d", "е": "e", "є": "ye", "ж": "zh", "з": "z",
         "и": "y", "і": "i", "ї": "yi", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
         "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh",
         "щ": "shch", "ь": "", "ю": "yu", "я": "ya", "'": "", "ё": "yo", "ы": "y", "э": "e", "ъ": ""}

_CYR = re.compile(r"[а-щьюяєіїґ]", re.I)


def has_cyrillic(text):
    return bool(_CYR.search(text or ""))


def _words(text):
    t = (text or "").lower().replace("’", "'").replace("ʼ", "'").replace("`", "'")
    return re.findall(r"[a-zа-щьюяєіїґ0-9']+", t)


def translate(text):
    """The English command words for a Ukrainian sentence; TEXT itself when it has no Cyrillic."""
    return translate_map(text)[0]


def restore(value, back):
    """VALUE (a search query, a reminder) with the transliterated words put back as they were said."""
    return " ".join(back.get(w, w) for w in (value or "").split())


def translate_map(text):
    """(English command words, {transliterated word: the word as said}) for a Ukrainian sentence;
    (TEXT, {}) when it has no Cyrillic. "надрукуй <words>" becomes "type <words as said>"."""
    back = {}
    if not has_cyrillic(text):
        return text, back
    m = re.match(r"^\W*(%s)\W+(.+?)\s*$" % "|".join(TYPE_WORDS), text.strip(), re.I | re.S)
    if m:
        return "type " + m.group(2), back
    words = _words(text)
    out, i = [], 0
    keys = sorted(PHRASES, key=lambda k: -len(k.split()))
    while i < len(words):
        for k in keys:
            n = len(k.split())
            if words[i:i + n] == k.split():
                out.append(PHRASES[k])
                i += n
                break
        else:
            w = words[i]
            if w in NUMBERS:
                val = NUMBERS[w]
                nxt = words[i + 1] if i + 1 < len(words) else ""
                if val >= 20 and val % 10 == 0 and NUMBERS.get(nxt, 99) < 10:
                    val += NUMBERS[nxt]
                    i += 1
                out.append(str(val))
            elif _CYR.search(w):
                latin = "".join(LATIN.get(ch, ch) for ch in w)
                back[latin] = w
                out.append(latin)
            else:
                out.append(w)
            i += 1
    return " ".join(out), back
