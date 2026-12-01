/* Logic tests of the settings reader and the rule choice (no X server). */
#define TEST
#include "../nfua-scroll.c"
static int pass, fail;
#define CHECK(name, cond) do { if (cond) { pass++; printf("PASS: %s\n", name); } else { fail++; printf("FAIL: %s\n", name); } } while (0)
int main(void)
{
    struct settings s; int r;
    settings_defaults(&s);
    CHECK("defaults: 3 lines, on, 3 rules", s.enabled && s.lines == 3 && s.modifier_once && s.nrules == 3);
    CHECK("no window: default lines", pick_lines(&s, 0, "", "", &r) == 3 && r == -1);
    CHECK("any other program: default lines", pick_lines(&s, 0, "Google-chrome", "google-chrome", &r) == 3 && r == -1);
    CHECK("Explorer: 2", pick_lines(&s, 0, "nfua-explorer", "nfua-explorer", &r) == 2 && r == 0);
    CHECK("the default Explorer rule is ^nfua-explorer$=2", !strcmp(s.rules[0].text, "^nfua-explorer$=2"));
    CHECK("a class that only contains the Explorer's name: default",
          pick_lines(&s, 0, "nfua-explorer-copy", "x", &r) == 3 && pick_lines(&s, 0, "nfua-explorer|other", "x", &r) == 3);
    CHECK("cs2: plain", pick_lines(&s, 0, "cs2", "cs2", &r) == 1 && r == 1);
    CHECK("Proton game steam_app_730: plain", pick_lines(&s, 0, "steam_app_730", "steam_app_730", &r) == 1 && r == 1);
    CHECK("mpv: plain", pick_lines(&s, 0, "mpv", "gl", &r) == 1 && r == 2);
    CHECK("match on the instance name too", pick_lines(&s, 0, "Something", "mpv", &r) == 1);
    CHECK("no case", pick_lines(&s, 0, "MPV", "x", &r) == 1);
    CHECK("modifier held: once per notch", pick_lines(&s, 1, "Google-chrome", "x", &r) == 1 && r == -2);
    CHECK("modifier held in the Explorer: once per notch", pick_lines(&s, 1, "nfua-explorer", "x", &r) == 1 && r == -2);
    CHECK("modifier held in a game: still plain, by its rule", pick_lines(&s, 1, "cs2", "x", &r) == 1 && r == 1);
    s.modifier_once = 0;
    CHECK("modifier_once off: modifier changes nothing", pick_lines(&s, 1, "Google-chrome", "x", &r) == 3 && r == -1);
    s.modifier_once = 1; s.enabled = 0;
    CHECK("switched off: always 1", pick_lines(&s, 0, "Google-chrome", "x", &r) == 1 && r == -3 && pick_lines(&s, 0, "nfua-explorer", "x", &r) == 1);
    settings_free(&s);
    for (int n = 1; n <= 10; n++) {
        char t[64]; snprintf(t, sizeof t, "{\"lines\": %d}", n);
        int ok = settings_parse(t, &s) && pick_lines(&s, 0, "x", "x", NULL) == n;
        settings_free(&s);
        if (!ok) { CHECK("lines 1..10 accepted", 0); }
    }
    CHECK("lines 1..10 accepted", 1);
    CHECK("lines 0 keeps the default", settings_parse("{\"lines\": 0}", &s) && s.lines == 3); settings_free(&s);
    CHECK("lines 11 keeps the default", settings_parse("{\"lines\": 11}", &s) && s.lines == 3); settings_free(&s);
    CHECK("lines 2.5 keeps the default", settings_parse("{\"lines\": 2.5}", &s) && s.lines == 3); settings_free(&s);
    CHECK("lines as text keeps the default", settings_parse("{\"lines\": \"4\"}", &s) && s.lines == 3); settings_free(&s);
    CHECK("all keys", settings_parse("{\"enabled\": false, \"lines\": 5, \"modifier_once\": false, \"rules\": [\"foo=7\", \"^Bar$=leave\"]}", &s)
          && !s.enabled && s.lines == 5 && !s.modifier_once && s.nrules == 2 && s.rules[0].lines == 7 && s.rules[1].lines == 1); 
    s.enabled = 1;
    CHECK("first match wins", pick_lines(&s, 0, "foobar", "Bar", &r) == 7 && r == 0);
    settings_free(&s);
    CHECK("empty rule list: no rules", settings_parse("{\"rules\": []}", &s) && s.nrules == 0 && pick_lines(&s, 0, "mpv", "mpv", NULL) == 3); settings_free(&s);
    CHECK("expression with '=' inside: split at the last one", settings_parse("{\"rules\": [\"a=b=4\"]}", &s) && s.nrules == 1 && s.rules[0].lines == 4 && pick_lines(&s, 0, "xa=bx", "", NULL) == 4); settings_free(&s);
    CHECK("unusable rules are skipped and counted, the others stay", settings_parse("{\"rules\": [\"((=3\", \"x=0\", \"x=11\", \"x\", \"=3\", \"ok=2\", \"x=two\"]}", &s) && s.nrules == 1 && s.nbad == 6 && s.rules[0].lines == 2); settings_free(&s);
    CHECK("broken text is refused, defaults returned", !settings_parse("{\"lines\": 5", &s) && s.lines == 3 && s.nrules == 3); settings_free(&s);
    CHECK("not an object is refused", !settings_parse("7", &s)); settings_free(&s);
    CHECK("custom Explorer-like rule kept as written",
          settings_parse("{\"rules\": [\"foo=7\", \"^nfua-explorer$=2\", \"^other$=4\"]}", &s) && s.nrules == 3 &&
          !strcmp(s.rules[1].text, "^nfua-explorer$=2") && !strcmp(s.rules[2].text, "^other$=4") &&
          pick_lines(&s, 0, "nfua-explorer", "x", NULL) == 2 && pick_lines(&s, 0, "other", "x", NULL) == 4 &&
          pick_lines(&s, 0, "foo", "x", NULL) == 7); settings_free(&s);
    CHECK("unknown keys are skipped", settings_parse("{\"zzz\": [1, {\"a\": \"]\"}], \"lines\": 4}", &s) && s.lines == 4); settings_free(&s);
    printf("%d passed, %d failed\n", pass, fail);
    return fail != 0;
}
