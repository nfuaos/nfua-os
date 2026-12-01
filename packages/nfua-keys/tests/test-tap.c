/* Logic tests of the tap state machine and the settings reader (no X server). */
#define TEST
#include <X11/X.h>
#include "../nfua-keys.c"
static int pass, fail;
#define CHECK(name, cond) do { if (cond) { pass++; printf("PASS: %s\n", name); } else { fail++; printf("FAIL: %s\n", name); } } while (0)

/* ---- protected processes: a stand-in /proc (proc_root) and a stand-in protected list */
static char fakeproc[256];
static void fake_proc(int pid, const char *comm, const char *const *argv)
{
    char d[512], f[600]; snprintf(d, sizeof d, "%s/%d", fakeproc, pid); mkdir(d, 0700);
    snprintf(f, sizeof f, "%s/comm", d); FILE *o = fopen(f, "w"); fprintf(o, "%s\n", comm); fclose(o);
    snprintf(f, sizeof f, "%s/cmdline", d); o = fopen(f, "w");
    for (int i = 0; argv[i]; i++) fwrite(argv[i], 1, strlen(argv[i]) + 1, o);
    fclose(o);
}
static void fake_proc_gone(int pid)
{
    char f[600];
    snprintf(f, sizeof f, "%s/%d/comm", fakeproc, pid); unlink(f);
    snprintf(f, sizeof f, "%s/%d/cmdline", fakeproc, pid); unlink(f);
    snprintf(f, sizeof f, "%s/%d", fakeproc, pid); rmdir(f);
}
static const char *script_of(const char *const *argv)
{
    static char cl[2048]; size_t len = 0;
    for (int i = 0; argv[i]; i++) { size_t k = strlen(argv[i]) + 1; memcpy(cl + len, argv[i], k); len += k; }
    cl[len] = 0;
    const char *r = interp_script(cl, len);
    return r ? r : "(none)";
}
#define ARGV(...) ((const char *const[]){__VA_ARGS__, NULL})
static void fresh(void) { memset(is_super, 0, sizeof is_super); is_super[133] = is_super[134] = 1; tap_reset(); limit_ms = 400; }
int main(void)
{
    fresh(); tap_press(133, 1000, 0); CHECK("lone tap fires", tap_release(133, 1100) == TAP_FIRE);
    fresh(); tap_press(134, 1000, 0); CHECK("right Win fires", tap_release(134, 1001) == TAP_FIRE);
    fresh(); tap_press(133, 1000, 0); CHECK("exactly the limit fires", tap_release(133, 1400) == TAP_FIRE);
    fresh(); tap_press(133, 1000, 0); CHECK("1 ms over the limit does not", tap_release(133, 1401) == TAP_LONG);
    fresh(); tap_press(133, 1000, 0); tap_press(53, 1050, 0); CHECK("x release is nothing", tap_release(53, 1060) == TAP_NONE);
             CHECK("Win+X is spoiled", tap_release(133, 1100) == TAP_SPOILED);
    fresh(); tap_press(133, 1000, 0); tap_button(1, 1); tap_button(1, 0); CHECK("click in between spoils", tap_release(133, 1100) == TAP_SPOILED);
    fresh(); tap_button(1, 1); tap_button(1, 0); tap_press(133, 1000, 0); CHECK("click before does not spoil", tap_release(133, 1100) == TAP_FIRE);
    fresh(); tap_press(133, 1000, 1); CHECK("another key or button held at press spoils", tap_release(133, 1100) == TAP_SPOILED);
    fresh(); tap_press(133, 1000, 0); tap_press(133, 1030, 0); tap_press(133, 1060, 0);
             CHECK("auto-repeat presses are ignored", tap_release(133, 1100) == TAP_FIRE);
    fresh(); tap_press(133, 1000, 0); tap_press(133, 1300, 0); CHECK("repeat does not restart the clock", tap_release(133, 1500) == TAP_LONG);
    fresh(); tap_press(133, 1000, 0); tap_press(134, 1010, 0); CHECK("first of both Win keys up: nothing", tap_release(133, 1050) == TAP_NONE);
             CHECK("both Win keys: spoiled", tap_release(134, 1060) == TAP_SPOILED);
    fresh(); CHECK("release without press is nothing", tap_release(133, 1000) == TAP_NONE);
    fresh(); tap_press(38, 900, 0); tap_press(133, 1000, 0); tap_release(38, 1010); /* 'a' held is reported by other_held in real use */
             CHECK("release of an older key does not spoil by itself", tap_release(133, 1100) == TAP_FIRE);
    fresh(); tap_press(133, 0xfffffff0UL, 0); CHECK("server time wrap", tap_release(133, 0x00000010UL) == TAP_FIRE);
    fresh(); tap_press(133, 1000, 0); tap_press(53, 1010, 0); tap_release(53, 1020); tap_release(133, 1030);
             tap_press(133, 2000, 0); CHECK("a tap after a combination fires", tap_release(133, 2050) == TAP_FIRE);
    fresh(); tap_press(133, 1000, 0); tap_release(133, 1050); CHECK("second release is nothing", tap_release(133, 1060) == TAP_NONE);
    fresh(); tap_press(0, 1, 0); tap_press(300, 1, 0); CHECK("codes out of range are ignored", tap_release(300, 2) == TAP_NONE);
    fresh(); limit_ms = 100; tap_press(133, 1000, 0); CHECK("limit follows the setting", tap_release(133, 1150) == TAP_LONG);
    { long n = 0; fresh(); for (int i = 0; i < 100000; i++) { tap_press(133, (unsigned long)i * 3, 0); n += tap_release(133, (unsigned long)i * 3 + 1) == TAP_FIRE; }
      CHECK("100000 fast taps = 100000 fires", n == 100000); }

    {   /* the server's view (km, mask) against our own at a Win press */
        char km[32]; memset(km, 0, sizeof km);
        fresh(); CHECK("nothing held", tap_other_held(133, km, 0) == 0);
        fresh(); km[50 >> 3] |= 1 << (50 & 7); CHECK("Shift down in the server's view", tap_other_held(133, km, 0) == 1); memset(km, 0, sizeof km);
        fresh(); tap_press(50, 900, 0); CHECK("Shift down in our view only (release still queued): held", tap_other_held(133, km, 0) == 1);
                 CHECK("... and forgotten, so a missed release costs one tap only", tap_other_held(133, km, 0) == 0);
        fresh(); CHECK("button down in the server's view", tap_other_held(133, km, Button1Mask) == 1);
        fresh(); tap_button(1, 1); CHECK("button down in our view only: held", tap_other_held(133, km, 0) == 1);
                 CHECK("... and forgotten", tap_other_held(133, km, 0) == 0);
        fresh(); km[133 >> 3] |= 1 << (133 & 7); CHECK("the Win key itself does not count", tap_other_held(133, km, 0) == 0); memset(km, 0, sizeof km);
        /* both Win keys, all four events already handled by the server when we read the first */
        fresh(); tap_press(133, 1000, tap_other_held(133, km, 0)); tap_press(134, 1001, tap_other_held(134, km, 0));
                 CHECK("both Win keys, server ahead: first up is nothing", tap_release(133, 1002) == TAP_NONE);
                 CHECK("both Win keys, server ahead: never a fire", tap_release(134, 1003) == TAP_SPOILED);
        /* Shift down, Win down, Shift up, Win up, server ahead */
        fresh(); tap_press(50, 1000, 0); tap_press(133, 1001, tap_other_held(133, km, 0)); tap_release(50, 1002);
                 CHECK("Shift then Win, server ahead: spoiled", tap_release(133, 1003) == TAP_SPOILED);
        fresh(); tap_button(1, 1); tap_press(133, 1001, tap_other_held(133, km, 0)); tap_button(1, 0);
                 CHECK("button then Win, server ahead: spoiled", tap_release(133, 1003) == TAP_SPOILED);
        /* a release we never saw: one tap lost, the next works */
        fresh(); tap_press(38, 100, 0); tap_press(133, 5000, tap_other_held(133, km, 0)); CHECK("stale key: this tap is spoiled", tap_release(133, 5050) == TAP_SPOILED);
                 tap_press(133, 6000, tap_other_held(133, km, 0)); CHECK("stale key: the next tap fires", tap_release(133, 6050) == TAP_FIRE);
    }
    struct settings s;
    CHECK("empty object = defaults", settings_parse("{}", &s) && s.enabled == 1 && s.timeout_ms == 400 && s.nexclude == 2 && s.naction == 0); settings_free(&s);
    CHECK("all keys", settings_parse("{\n \"enabled\": false, \"timeout_ms\": 250,\n \"exclude\": [\"mpv\", \"^Foo$\"], \"action\": [\"/bin/sh\", \"-c\", \"echo \\\"hi\\\" \\u0041\"]\n}\n", &s)
          && s.enabled == 0 && s.timeout_ms == 250 && s.nexclude == 2 && !strcmp(s.exclude[1], "^Foo$") && s.naction == 3 && !strcmp(s.action[2], "echo \"hi\" A")); settings_free(&s);
    CHECK("empty exclude list", settings_parse("{\"exclude\": []}", &s) && s.nexclude == 0); settings_free(&s);
    CHECK("unknown keys and nested values are skipped", settings_parse("{\"x\": {\"a\": [1, {\"b\": null}], \"c\": \"}\"}, \"timeout_ms\": 300, \"y\": -1.5e3}", &s) && s.timeout_ms == 300); settings_free(&s);
    CHECK("timeout out of range keeps the default", settings_parse("{\"timeout_ms\": 7}", &s) && s.timeout_ms == 400); settings_free(&s);
    CHECK("wrong types keep the defaults", settings_parse("{\"timeout_ms\": \"fast\", \"enabled\": 1, \"exclude\": [1, 2], \"action\": \"x\"}", &s) && s.timeout_ms == 400 && s.enabled == 1 && s.nexclude == 2 && s.naction == 0); settings_free(&s);
    CHECK("cut-off text is refused", !settings_parse("{\"timeout_ms\": 300", &s)); settings_free(&s);
    CHECK("not an object is refused", !settings_parse("[1]", &s)); settings_free(&s);
    CHECK("empty text is refused", !settings_parse("", &s)); settings_free(&s);
    CHECK("rubbish after the object is refused", !settings_parse("{} x", &s)); settings_free(&s);
    CHECK("unterminated string is refused", !settings_parse("{\"exclude\": [\"abc]}", &s)); settings_free(&s);

    /* ---- Ctrl+Alt+Del chord (keycodes as in Xvfb's us map: Ctrl 37/105, Alt 64/108, Delete 119, KP 91) */
    #define CADFRESH() do { fresh(); memset(is_ctrl, 0, 256); memset(is_alt, 0, 256); memset(is_del, 0, 256); \
        is_ctrl[37] = is_ctrl[105] = 1; is_alt[64] = is_alt[108] = 1; is_del[119] = is_del[91] = 1; } while (0)
    char km[32];
    #define KM(...) do { int ks_[] = {__VA_ARGS__}; memset(km, 0, 32); for (unsigned i_ = 0; i_ < sizeof ks_ / sizeof *ks_; i_++) if (ks_[i_]) km[ks_[i_] >> 3] |= (char)(1 << (ks_[i_] & 7)); } while (0)
    CADFRESH(); tap_press(37, 1, 0); tap_press(64, 2, 0); CHECK("cad: Ctrl_L+Alt_L+Delete fires (own view)", cad_press(119, NULL, 0) == 1);
    CADFRESH(); tap_press(105, 1, 0); tap_press(108, 2, 0); CHECK("cad: Ctrl_R+Alt_R+KP_Delete fires", cad_press(91, NULL, 0) == 1);
    CADFRESH(); KM(37, 64, 119); CHECK("cad: held only in the server's view (missed presses) fires", cad_press(119, km, 0) == 1);
    CADFRESH(); CHECK("cad: Delete alone does not fire", cad_press(119, NULL, 0) == 0);
    CADFRESH(); tap_press(37, 1, 0); CHECK("cad: Ctrl+Delete does not fire", cad_press(119, NULL, 0) == 0);
    CADFRESH(); tap_press(64, 1, 0); CHECK("cad: Alt+Delete does not fire", cad_press(119, NULL, 0) == 0);
    CADFRESH(); tap_press(37, 1, 0); tap_press(64, 2, 0); cad_press(119, NULL, 0);
             CHECK("cad: auto-repeat (Delete still down) does not fire again", cad_press(119, NULL, 0) == 0);
             CHECK("cad: repeat flag alone blocks too", (cad_release(119), cad_press(119, NULL, 1)) == 0);
             cad_release(119); CHECK("cad: after the release a new press fires", cad_press(119, NULL, 0) == 1);
    CADFRESH(); tap_press(37, 1, 0); tap_press(64, 2, 0); cad_press(119, NULL, 0); /* release missed */
             tap_release(64, 3); tap_press(64, 4, 0); cad_press(64, NULL, 0);
             CHECK("cad: a missed Delete release is forgotten at the next other key press", cad_press(119, NULL, 0) == 1);
    CADFRESH(); tap_press(37, 1, 0); tap_press(64, 2, 0); tap_release(37, 3); KM(64, 119);
             CHECK("cad: Ctrl released in both views does not fire", (kdown[37] = 0, cad_press(119, km, 0)) == 0);
    CADFRESH(); tap_press(133, 1, 0); tap_press(37, 2, 0); tap_press(64, 3, 0); cad_press(119, NULL, 0); tap_press(119, 4, 0);
             CHECK("cad: Win held does not matter, and the chord spoils the Win tap", tap_release(133, 50) == TAP_SPOILED);
    settings_parse("{}", &s); CHECK("cad settings: defaults on, 300 ms", s.cad_enabled == 1 && s.cad_ack_ms == 300); settings_free(&s);
    settings_parse("{\"cad_enabled\": false, \"cad_ack_ms\": 750}", &s); CHECK("cad settings: read", s.cad_enabled == 0 && s.cad_ack_ms == 750); settings_free(&s);
    settings_parse("{\"cad_ack_ms\": 50}", &s); CHECK("cad settings: ack below 100 ms is ignored", s.cad_ack_ms == 300); settings_free(&s);
    settings_parse("{\"cad_ack_ms\": 2001}", &s); CHECK("cad settings: ack above 2000 ms is ignored", s.cad_ack_ms == 300); settings_free(&s);

    /* ---- Force-kill protection: the script of an interpreter started with options (H-15) */
    #define SCRIPT_IS(name, want, ...) CHECK("interp_script: " name, !strcmp(script_of(ARGV(__VA_ARGS__)), want))
    SCRIPT_IS("python3 x.py", "/a/x.py", "python3", "/a/x.py");
    SCRIPT_IS("python3 -I x.py", "/a/x.py", "/usr/bin/python3", "-I", "/a/x.py");
    SCRIPT_IS("python3 -u -B x.py", "/a/x.py", "python3", "-u", "-B", "/a/x.py", "--flag");
    SCRIPT_IS("python3 -IuB x.py (one cluster)", "/a/x.py", "python3.14", "-IuB", "/a/x.py");
    SCRIPT_IS("python3 -OO -E -s x.py", "/a/x.py", "python3", "-OO", "-E", "-s", "/a/x.py");
    SCRIPT_IS("python3 -W ignore x.py (value in the next word)", "/a/x.py", "python3", "-W", "ignore", "/a/x.py");
    SCRIPT_IS("python3 -Wignore -X dev x.py", "/a/x.py", "python3", "-Wignore", "-X", "dev", "/a/x.py");
    SCRIPT_IS("python3 -uX importtime x.py (value after a cluster)", "/a/x.py", "python3", "-uX", "importtime", "/a/x.py");
    SCRIPT_IS("python3 --check-hash-based-pycs never x.py", "/a/x.py", "python3", "--check-hash-based-pycs", "never", "/a/x.py");
    SCRIPT_IS("python3 -- -x.py", "-x.py", "python3", "--", "-x.py");
    SCRIPT_IS("python3 -c CODE: no file", "(none)", "python3", "-c", "import x", "/a/x.py");
    SCRIPT_IS("python3 -Ic CODE: no file", "(none)", "python3", "-Ic", "import x", "/a/x.py");
    SCRIPT_IS("python3 -m MODULE: no file", "(none)", "python3", "-m", "pkg", "/a/x.py");
    SCRIPT_IS("python3 - (stdin): no file", "(none)", "python3", "-", "/a/x.py");
    SCRIPT_IS("python3 with options only", "(none)", "python3", "-I", "-u");
    SCRIPT_IS("bash -e x.sh", "/a/x.sh", "/bin/bash", "-e", "/a/x.sh");
    SCRIPT_IS("bash -o pipefail +o posix --norc x.sh", "/a/x.sh", "bash", "-o", "pipefail", "+o", "posix", "--norc", "/a/x.sh");
    SCRIPT_IS("bash --rcfile F x.sh", "/a/x.sh", "bash", "--rcfile", "/a/rc", "/a/x.sh");
    SCRIPT_IS("sh -c CODE: no file", "(none)", "sh", "-c", "x", "/a/x.sh");
    SCRIPT_IS("perl -w -I lib x.pl", "/a/x.pl", "perl", "-w", "-I", "lib", "/a/x.pl");
    SCRIPT_IS("perl -Ilib -Mstrict x.pl", "/a/x.pl", "perl", "-Ilib", "-Mstrict", "/a/x.pl");
    SCRIPT_IS("perl -e CODE: no file", "(none)", "perl", "-e", "1", "/a/x.pl");
    SCRIPT_IS("not an interpreter", "(none)", "/usr/bin/mygame", "/a/x.py");
    {
        snprintf(fakeproc, sizeof fakeproc, "/tmp/nfua-keys-test-XXXXXX");
        if (!mkdtemp(fakeproc)) { CHECK("stand-in /proc folder", 0); goto prot_done; }
        char lst[300]; snprintf(lst, sizeof lst, "%s/protected.txt", fakeproc);
        FILE *o = fopen(lst, "w"); fputs("# stand-in list\nnfua-cad\nnfua-power\n", o); fclose(o);
        setenv("NFUA_KEYS_PROTECTED", lst, 1); setenv("NFUA_KEYS_TEST", "1", 1);
        proc_root = fakeproc;
        char why[200];
        struct { const char *name; int want; const char *comm; const char *const *argv; } pc[] = {
            { "python3 run.py of a protected project", 1, "python3", ARGV("/usr/bin/python3", "/h/Claude/nfua-cad/run.py") },
            { "python3 -I run.py of a protected project", 1, "python3", ARGV("/usr/bin/python3", "-I", "/h/Claude/nfua-cad/run.py") },
            { "python3 -u -B run.py", 1, "python3", ARGV("python3", "-u", "-B", "/h/Claude/nfua-cad/run.py") },
            { "python3 -W ignore -X dev run.py", 1, "python3", ARGV("python3", "-W", "ignore", "-X", "dev", "/h/Claude/nfua-cad/run.py") },
            { "python3 -I with the protected file name", 1, "python3", ARGV("python3", "-I", "/opt/x/nfua-power.py") },
            { "bash -e start.sh of a protected project", 1, "bash", ARGV("/bin/bash", "-e", "/h/Claude/nfua-power/start.sh") },
            { "protected comm", 1, "nfua-cad", ARGV("/h/bin/nfua-cad", "--x") },
            { "python3 -I run.py of another project: killable", 0, "python3", ARGV("python3", "-I", "/h/Claude/mygame/run.py") },
            { "python3 -c with a protected path as an argument: killable", 0, "python3", ARGV("python3", "-c", "x", "/h/Claude/nfua-cad/run.py") },
            { "a game: killable", 0, "mygame", ARGV("/h/Games/mygame", "/h/Claude/nfua-cad/run.py") },
        };
        for (unsigned i = 0; i < sizeof pc / sizeof *pc; i++) {
            fake_proc(4242, pc[i].comm, pc[i].argv);
            char nm[300]; snprintf(nm, sizeof nm, "protected_pid: %s", pc[i].name);
            why[0] = 0;
            CHECK(nm, protected_pid(4242, why, sizeof why) == pc[i].want && (!pc[i].want || !strncmp(why, "protected: ", 11)));
            fake_proc_gone(4242);
        }
        CHECK("protected_pid: a process that is gone counts as protected", protected_pid(4242, why, sizeof why) == 1 && strstr(why, "gone"));
        proc_root = "/proc";
        CHECK("protected_pid: the helper itself", protected_pid((int)getpid(), why, sizeof why) == 1);
        unsetenv("NFUA_KEYS_PROTECTED"); unsetenv("NFUA_KEYS_TEST");
        unlink(lst); rmdir(fakeproc);
    }
prot_done:
    /* ---- the shell's ui font role for the fallback menu (no family named in the code) */
    {
        char out[128];
        struct { const char *in, *want; } fn[] = {
            { "Sans 10", "Sans" }, { "Family Name 9", "Family Name" }, { "Family Name Bold Italic 10", "Family Name" },
            { "Family Semi-Bold 11.5", "Family" }, { "Family, Medium 9", "Family" }, { "Family 12px", "Family" },
            { "Bold", "Bold" }, { "  Family Name  ", "Family Name" }, { "Family2", "Family2" },
        };
        for (unsigned i = 0; i < sizeof fn / sizeof *fn; i++) {
            font_family_of(fn[i].in, out, sizeof out);
            char nm[200]; snprintf(nm, sizeof nm, "font name \"%s\" -> family \"%s\" (got \"%s\")", fn[i].in, fn[i].want, out);
            CHECK(nm, !strcmp(out, fn[i].want));
        }
        out[0] = 0; CHECK("roles file: \"ui\": \"Family\"", roles_ui("{\"mono\": \"M\", \"ui\": \"Free Sans X\"}", out, sizeof out) && !strcmp(out, "Free Sans X"));
        out[0] = 0; CHECK("roles file: \"ui\": {\"size\": 9, \"family\": ...}", roles_ui("{\"ui\": {\"size\": 9, \"family\": \"Fam\"}}", out, sizeof out) && !strcmp(out, "Fam"));
        out[0] = 0; CHECK("roles file without ui: none", !roles_ui("{\"mono\": {\"family\": \"M\"}, \"x\": [1, 2]}", out, sizeof out));
        out[0] = 0; CHECK("roles file broken: none", !roles_ui("{\"ui\": ", out, sizeof out) && !out[0]);
        out[0] = 0; CHECK("roles file \"ui\": \"\": none", !roles_ui("{\"ui\": \"\"}", out, sizeof out));
        const char *xml = "<?xml version=\"1.0\"?>\n<channel name=\"xsettings\" version=\"1.0\">\n"
                          "  <property name=\"Net\" type=\"empty\">\n    <property name=\"ThemeName\" type=\"string\" value=\"T\"/>\n  </property>\n"
                          "  <property name=\"Gtk\" type=\"empty\">\n    <property name=\"MonospaceFontName\" type=\"string\" value=\"Mono 9\"/>\n"
                          "    <property name=\"FontName\" type=\"string\" value=\"A &amp; B Sans Bold 10\"/>\n  </property>\n</channel>\n";
        desktop_ui_font(xml, out, sizeof out);
        CHECK("xsettings Gtk/FontName: family, entity decoded, style + size cut (\"A & B Sans\")", !strcmp(out, "A & B Sans"));
        desktop_ui_font("<channel><property name=\"Gtk\" type=\"empty\"><property name=\"FontName\" type=\"empty\"/></property></channel>", out, sizeof out);
        CHECK("xsettings FontName typed empty: none", !out[0]);
        desktop_ui_font("<channel><property name=\"Gtk\" type=\"empty\"></property><property name=\"X\" type=\"empty\"><property name=\"FontName\" type=\"string\" value=\"Q 9\"/></property></channel>", out, sizeof out);
        CHECK("xsettings FontName outside Gtk: none", !out[0]);
        /* the order of the sources, in a throwaway config folder */
        char dir[] = "/tmp/test-tap-fonts-XXXXXX";
        if (mkdtemp(dir)) {
            char p[300], q[300], x[300];
            snprintf(p, sizeof p, "%s/nfua", dir); mkdir(p, 0700);
            snprintf(p, sizeof p, "%s/nfua/shell", dir); mkdir(p, 0700);
            snprintf(p, sizeof p, "%s/nfua/shell/font-roles.json", dir);
            snprintf(q, sizeof q, "%s/xfce4", dir); mkdir(q, 0700);
            snprintf(q, sizeof q, "%s/xfce4/xfconf", dir); mkdir(q, 0700);
            snprintf(q, sizeof q, "%s/xfce4/xfconf/xfce-perchannel-xml", dir); mkdir(q, 0700);
            snprintf(x, sizeof x, "%s/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml", dir);
            setenv("XDG_CONFIG_HOME", dir, 1); unsetenv("NFUA_SHELL_FONT_ROLES_FILE");
            const char *src;
            ui_font_choice(out, sizeof out, &src);
            CHECK("ui choice: no roles file, no xsettings: none", !out[0] && !*src);
            FILE *o = fopen(x, "w"); fputs(xml, o); fclose(o);
            ui_font_choice(out, sizeof out, &src);
            CHECK("ui choice: the desktop's font when no roles file", !strcmp(out, "A & B Sans") && !strcmp(src, "desktop"));
            o = fopen(p, "w"); fputs("{\"ui\": \"Role Family\"}", o); fclose(o);
            ui_font_choice(out, sizeof out, &src);
            CHECK("ui choice: the roles file wins", !strcmp(out, "Role Family") && !strcmp(src, "file"));
            o = fopen(p, "w"); fputs("{\"mono\": \"M\"}", o); fclose(o);
            ui_font_choice(out, sizeof out, &src);
            CHECK("ui choice: roles file without ui: the desktop's font", !strcmp(out, "A & B Sans") && !strcmp(src, "desktop"));
            snprintf(q, sizeof q, "%s/other.json", dir);
            o = fopen(q, "w"); fputs("{\"ui\": {\"family\": \"Env Family\"}}", o); fclose(o);
            setenv("NFUA_SHELL_FONT_ROLES_FILE", q, 1);
            ui_font_choice(out, sizeof out, &src);
            CHECK("ui choice: $NFUA_SHELL_FONT_ROLES_FILE is read instead", !strcmp(out, "Env Family") && !strcmp(src, "file"));
            unsetenv("NFUA_SHELL_FONT_ROLES_FILE"); unsetenv("XDG_CONFIG_HOME");
            unlink(q); unlink(p); unlink(x);
            snprintf(q, sizeof q, "%s/xfce4/xfconf/xfce-perchannel-xml", dir); rmdir(q);
            snprintf(q, sizeof q, "%s/xfce4/xfconf", dir); rmdir(q);
            snprintf(q, sizeof q, "%s/xfce4", dir); rmdir(q);
            snprintf(p, sizeof p, "%s/nfua/shell", dir); rmdir(p);
            snprintf(p, sizeof p, "%s/nfua", dir); rmdir(p);
            rmdir(dir);
        } else CHECK("mkdtemp for the font tests", 0);
    }
    /* ---- session_locked() env overrides (requires NFUA_KEYS_TEST=1), lockscreen markers, and bounded query (AUD-03) */
    {
        unsetenv("NFUA_KEYS_TEST");
        unsetenv("NFUA_KEYS_LOCKED");

        char dir[] = "/tmp/test-tap-lock-XXXXXX";
        if (mkdtemp(dir)) {
            char p1[320], p2[320], mk[360];
            const char *old_xdg = getenv("XDG_RUNTIME_DIR");
            char *saved_xdg = old_xdg ? strdup(old_xdg) : NULL;
            snprintf(p1, sizeof p1, "%s/nfua", dir); mkdir(p1, 0700);
            snprintf(p2, sizeof p2, "%s/nfua/lockscreen", dir); mkdir(p2, 0700);
            snprintf(mk, sizeof mk, "%s/locked-%d", p2, (int)getpid());
            FILE *mf = fopen(mk, "w"); if (mf) fclose(mf);
            setenv("XDG_RUNTIME_DIR", dir, 1);
            CHECK("session_locked: live XDG_RUNTIME_DIR lockscreen marker -> 1", session_locked() == 1);
            setenv("NFUA_KEYS_LOCKED", "0", 1);
            CHECK("session_locked: NFUA_KEYS_LOCKED=0 ignored without NFUA_KEYS_TEST=1", session_locked() == 1);
            setenv("NFUA_KEYS_TEST", "1", 1);
            CHECK("session_locked: NFUA_KEYS_LOCKED=0 overrides marker with NFUA_KEYS_TEST=1", session_locked() == 0);
            setenv("NFUA_KEYS_LOCKED", "1", 1);
            CHECK("session_locked: NFUA_KEYS_LOCKED=1 -> 1", session_locked() == 1);
            setenv("NFUA_KEYS_LOCKED", "true", 1);
            CHECK("session_locked: NFUA_KEYS_LOCKED=true -> 1", session_locked() == 1);
            setenv("NFUA_KEYS_LOCKED", "0", 1);
            CHECK("session_locked: NFUA_KEYS_LOCKED=0 -> 0", session_locked() == 0);
            setenv("NFUA_KEYS_LOCKED", "false", 1);
            CHECK("session_locked: NFUA_KEYS_LOCKED=false -> 0", session_locked() == 0);
            unsetenv("NFUA_KEYS_LOCKED");
            unsetenv("NFUA_KEYS_TEST");
            unlink(mk);
            CHECK("session_locked: removed marker -> marker helper returns 0", lockscreen_marker_up() == 0);
            if (saved_xdg) { setenv("XDG_RUNTIME_DIR", saved_xdg, 1); free(saved_xdg); }
            else unsetenv("XDG_RUNTIME_DIR");
            rmdir(p2); rmdir(p1); rmdir(dir);
        } else CHECK("mkdtemp for lockscreen marker test", 0);

        /* /tmp/nfua-lockscreen-<uid> fallback marker */
        char tmpdir[128], tmpmk[256];
        snprintf(tmpdir, sizeof tmpdir, "/tmp/nfua-lockscreen-%d", (int)getuid());
        int created_tmpdir = (mkdir(tmpdir, 0700) == 0);
        snprintf(tmpmk, sizeof tmpmk, "%s/locked-%d", tmpdir, (int)getpid());
        FILE *tf = fopen(tmpmk, "w"); if (tf) fclose(tf);
        CHECK("lockscreen_marker_up: /tmp/nfua-lockscreen-<uid> marker -> 1", lockscreen_marker_up() == 1);
        unlink(tmpmk);
        if (created_tmpdir) rmdir(tmpdir);

        long t0_l = mono_ms();
        int sl = session_locked();
        long dt_l = mono_ms() - t0_l;
        CHECK("session_locked: unset completes safely within 200 ms", (sl == 0 || sl == 1) && dt_l < 200);

        /* Fail-closed fallback when D-Bus query (busctl + gdbus) fails/unavailable */
        char fdir[] = "/tmp/test-tap-failclosed-XXXXXX";
        if (mkdtemp(fdir)) {
            const char *old_path = getenv("PATH");
            char *saved_path = old_path ? strdup(old_path) : NULL;
            const char *old_xdg2 = getenv("XDG_RUNTIME_DIR");
            char *saved_xdg2 = old_xdg2 ? strdup(old_xdg2) : NULL;
            char fbin[320], fb[360], fg[360];
            snprintf(fbin, sizeof fbin, "%s/bin", fdir);
            mkdir(fbin, 0700);
            snprintf(fb, sizeof fb, "%s/busctl", fbin);
            snprintf(fg, sizeof fg, "%s/gdbus", fbin);
            FILE *bf = fopen(fb, "w");
            if (bf) { fputs("#!/bin/sh\nexit 1\n", bf); fclose(bf); chmod(fb, 0755); }
            FILE *gf = fopen(fg, "w");
            if (gf) { fputs("#!/bin/sh\nexit 1\n", gf); fclose(gf); chmod(fg, 0755); }
            setenv("PATH", fbin, 1);
            setenv("XDG_RUNTIME_DIR", fdir, 1);
            unsetenv("NFUA_KEYS_LOCKED");
            setenv("NFUA_KEYS_TEST", "1", 1);
            CHECK("session_locked: fails open (0) when D-Bus fails under NFUA_KEYS_TEST=1 without marker", session_locked() == 0);
            unsetenv("NFUA_KEYS_TEST");
            CHECK("session_locked: fails open (0) when D-Bus fails without NFUA_KEYS_TEST and without marker", session_locked() == 0);

            /* inotify lock_watch: detects dynamic marker creation/removal with zero busctl forks */
            struct lock_watch lw;
            int cfg_dirty = 0;
            lock_watch_init(&lw, -1);
            CHECK("lock_watch: initialized inotify fd", lw.ino >= 0);
            CHECK("lock_watch: fails open (0) with no marker and broken busctl",
                  lock_watch_is_locked(&lw, -1, NULL, &cfg_dirty) == 0);
            char n1[320], n2[340], nmk[380];
            snprintf(n1, sizeof n1, "%s/nfua", fdir);
            snprintf(n2, sizeof n2, "%s/nfua/lockscreen", fdir);
            snprintf(nmk, sizeof nmk, "%s/locked-%d", n2, (int)getpid());
            mkdir(n1, 0700);
            mkdir(n2, 0700);
            FILE *nmf = fopen(nmk, "w"); if (nmf) fclose(nmf);
            CHECK("lock_watch: detects dynamic lockscreen marker via inotify -> 1",
                  lock_watch_is_locked(&lw, -1, NULL, &cfg_dirty) == 1);
            unlink(nmk);
            CHECK("lock_watch: detects marker removal via inotify -> 0",
                  lock_watch_is_locked(&lw, -1, NULL, &cfg_dirty) == 0);
            rmdir(n2); rmdir(n1);
            lock_watch_close(&lw);

            if (saved_path) { setenv("PATH", saved_path, 1); free(saved_path); }
            else unsetenv("PATH");
            if (saved_xdg2) { setenv("XDG_RUNTIME_DIR", saved_xdg2, 1); free(saved_xdg2); }
            else unsetenv("XDG_RUNTIME_DIR");
            unlink(fb); unlink(fg); rmdir(fbin); rmdir(fdir);
        } else CHECK("mkdtemp for fail-closed test", 0);
    }
    printf("%d passed, %d failed\n", pass, fail);
    return fail != 0;
}
