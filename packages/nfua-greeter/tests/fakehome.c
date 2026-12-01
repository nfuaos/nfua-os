/* Test-only LD_PRELOAD shim (built by the tests into the sandbox, never installed).
 *
 * `lightdm --test-mode` runs everything as the calling user and takes homes from the password
 * database: a test session would write the REAL ~/.dmrc and ~/.xsession-errors. It also runs its
 * greeter session under the calling user's NAME, so a test login with that name "returns to the
 * existing session" (the greeter's own) instead of starting one.
 *
 * So the shim:
 *  - adds ONE fake user, $FAKEHOME_USER (default "nfuatest"): same uid / gid as the caller, home
 *    $FAKEHOME_DIR, shell /bin/sh. Tests log in as that user only;
 *  - gives the calling uid's own entry the home $FAKEHOME_DIR too.
 * lightdm hands LD_PRELOAD (but not FAKEHOME_DIR) on to greeter and session processes: there the
 * home becomes /nonexistent/fakehome, so a test can never fall back to the real home.
 * Every other entry of the password database is unchanged.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <pwd.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static const char *fake_dir(void)
{
    const char *d = getenv("FAKEHOME_DIR");
    return (d && d[0] == '/') ? d : "/nonexistent/fakehome";
}

static const char *fake_user(void)
{
    const char *u = getenv("FAKEHOME_USER");
    return (u && *u) ? u : "nfuatest";
}

static struct passwd fake_pw;

static struct passwd *fake_entry(void)
{
    fake_pw.pw_name = (char *)fake_user();
    fake_pw.pw_passwd = (char *)"x";
    fake_pw.pw_uid = getuid();
    fake_pw.pw_gid = getgid();
    fake_pw.pw_gecos = (char *)"NFUA Test";
    fake_pw.pw_dir = (char *)fake_dir();
    fake_pw.pw_shell = (char *)"/bin/sh";
    return &fake_pw;
}

static struct passwd *patch(struct passwd *pw)
{
    if (pw && pw->pw_uid == getuid())
        pw->pw_dir = (char *)fake_dir();
    return pw;
}

static int patch_r(int rc, struct passwd *pwd, struct passwd **result)
{
    if (rc == 0 && result && *result && (*result)->pw_uid == getuid())
        pwd->pw_dir = (char *)fake_dir();
    return rc;
}

/* copies the fake entry into the caller's buffer (the _r contract) */
static int fake_r(struct passwd *pwd, char *buf, size_t buflen, struct passwd **result)
{
    struct passwd *f = fake_entry();
    const char *s[5] = { f->pw_name, f->pw_passwd, f->pw_gecos, f->pw_dir, f->pw_shell };
    char **d[5] = { &pwd->pw_name, &pwd->pw_passwd, &pwd->pw_gecos, &pwd->pw_dir, &pwd->pw_shell };
    size_t used = 0;
    for (int i = 0; i < 5; i++) {
        size_t n = strlen(s[i]) + 1;
        if (used + n > buflen) { *result = NULL; return ERANGE; }
        memcpy(buf + used, s[i], n);
        *d[i] = buf + used;
        used += n;
    }
    pwd->pw_uid = f->pw_uid;
    pwd->pw_gid = f->pw_gid;
    *result = pwd;
    return 0;
}

struct passwd *getpwnam(const char *name)
{
    static struct passwd *(*real)(const char *);
    if (strcmp(name, fake_user()) == 0)
        return fake_entry();
    if (!real) real = dlsym(RTLD_NEXT, "getpwnam");
    return patch(real(name));
}

struct passwd *getpwuid(uid_t uid)
{
    static struct passwd *(*real)(uid_t);
    if (!real) real = dlsym(RTLD_NEXT, "getpwuid");
    return patch(real(uid));
}

struct passwd *getpwent(void)
{
    static struct passwd *(*real)(void);
    if (!real) real = dlsym(RTLD_NEXT, "getpwent");
    return patch(real());
}

int getpwnam_r(const char *name, struct passwd *pwd, char *buf, size_t buflen, struct passwd **result)
{
    static int (*real)(const char *, struct passwd *, char *, size_t, struct passwd **);
    if (strcmp(name, fake_user()) == 0)
        return fake_r(pwd, buf, buflen, result);
    if (!real) real = dlsym(RTLD_NEXT, "getpwnam_r");
    return patch_r(real(name, pwd, buf, buflen, result), pwd, result);
}

int getpwuid_r(uid_t uid, struct passwd *pwd, char *buf, size_t buflen, struct passwd **result)
{
    static int (*real)(uid_t, struct passwd *, char *, size_t, struct passwd **);
    if (!real) real = dlsym(RTLD_NEXT, "getpwuid_r");
    return patch_r(real(uid, pwd, buf, buflen, result), pwd, result);
}
