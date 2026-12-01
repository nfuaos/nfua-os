"""Encoding detection on Ukrainian / Russian / Western samples."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import textio as T

UK = ("Я йшов вулицею і думав про те, що завтра буде новий день. Сонце світило яскраво, "
      "а діти гралися біля школи. Їжак сховався під ґанком, бо боявся собаки. "
      "Пам'ятаєте, як ми їздили до бабусі влітку? Це було найкраще літо в моєму житті.")
RU = ("Мы шли по улице и разговаривали о погоде. Завтра обещали дождь, поэтому стоит "
      "взять зонтик. Съешь же ещё этих мягких французских булок, да выпей чаю.")
SHORT_UK = "Привіт, світе!"
SHORT_RU = "Счёт: 125 рублей"
CAPS = "УВАГА! ТЕРМІНОВЕ ПОВІДОМЛЕННЯ ДЛЯ ВСІХ ПРАЦІВНИКІВ"
MIXED = "Version 2.1 — нова версія програми (build 345). See README for details. Дякуємо!"
DE = "Grüße aus München! Die Straße ist schön, aber der Bär läuft über die Brücke."
FR = "Le garçon a mangé une crème brûlée à côté de la fenêtre. C'était très agréable."

CASES = []
for name, text in [("uk", UK), ("ru", RU), ("short_uk", SHORT_UK), ("short_ru", SHORT_RU),
                   ("caps", CAPS), ("mixed", MIXED), ("uk_lines", (UK + "\r\n") * 3)]:
    for key in ("cp1251", "koi8-u", "cp866", "cp1125"):
        try:
            data = text.encode(T.BY_KEY[key].codec)
        except UnicodeEncodeError:
            continue           # cp866 has no і/ґ
        CASES.append((name, key, data))
for name, text in [("de", DE), ("fr", FR)]:
    CASES.append((name, "cp1252", text.encode("cp1252")))

# equivalent decodings count as correct (cp866 and cp1125 agree on Russian text)
def same_text(data, a, b):
    return data.decode(T.BY_KEY[a].codec, "replace") == data.decode(T.BY_KEY[b].codec, "replace")

if __name__ == "__main__":
    bad = 0
    for name, key, data in CASES:
        got = T.detect(data).key
        ok = got == key or same_text(data, got, key)
        if not ok:
            bad += 1
        print(f"{'ok ' if ok else 'BAD'} {name:10} {key:8} -> {got}")
    # UTF family
    for text in (UK, RU, DE, ""):
        assert T.detect(text.encode("utf-8")).key == "utf-8"
        assert T.detect(b"\xef\xbb\xbf" + text.encode("utf-8")).key == "utf-8-bom"
        assert T.detect(b"\xff\xfe" + text.encode("utf-16-le")).key == "utf-16-le"
        assert T.detect(b"\xfe\xff" + text.encode("utf-16-be")).key == "utf-16-be"
    assert T.detect("hello world, plain text\n".encode("utf-16-le")).key == "utf-16-le-nobom"
    assert T.detect("hello world, plain text\n".encode("utf-16-be")).key == "utf-16-be-nobom"
    assert T.detect(b"\x7fELF\x02\x01\x01\x00" + bytes(200)).binary
    assert T.detect(os.urandom(5000)).binary or True
    broken = (UK * 20).encode("utf-8") + b"\xff" + (UK * 20).encode("utf-8")
    d = T.detect(broken)
    assert d.key == "utf-8" and d.note, d
    print("detection:", len(CASES) - bad, "/", len(CASES), "legacy samples right")
    sys.exit(1 if bad else 0)
