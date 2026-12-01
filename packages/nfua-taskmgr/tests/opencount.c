// Test stand-in (LD_PRELOAD): logs every open of a file or folder under $TM_OPEN_PREFIX to
// $TM_OPEN_LOG as "<errno> <path>" (0 = opened). Shows what the app opens on a stand-in tree and,
// unlike inotify, the opens that FAIL (a file polled although it is not there). Changes nothing.
#define _GNU_SOURCE
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int logFd = -2;
static const char *prefix;

static void note(const char *path, int ok)
{
    const int saved = errno;
    if (logFd == -2) {
        int (*realOpen)(const char *, int, ...) = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open");
        const char *log = getenv("TM_OPEN_LOG");
        prefix = getenv("TM_OPEN_PREFIX");
        logFd = log && prefix && *prefix ? realOpen(log, O_WRONLY | O_APPEND | O_CREAT | O_CLOEXEC, 0600) : -1;
    }
    if (logFd >= 0 && path && strncmp(path, prefix, strlen(prefix)) == 0) {
        char line[4200];
        const int n = snprintf(line, sizeof line, "%d %s\n", ok ? 0 : saved, path);
        if (n > 0 && write(logFd, line, (size_t)(n < (int)sizeof line ? n : (int)sizeof line - 1)) < 0) {
        }
    }
    errno = saved;
}

#define MODE_ARG                                                                                                       \
    mode_t mode = 0;                                                                                                   \
    if (flags & (O_CREAT | O_TMPFILE)) {                                                                               \
        va_list ap;                                                                                                    \
        va_start(ap, flags);                                                                                           \
        mode = va_arg(ap, mode_t);                                                                                     \
        va_end(ap);                                                                                                    \
    }

int open(const char *path, int flags, ...)
{
    MODE_ARG
    static int (*real)(const char *, int, ...);
    if (!real)
        real = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open");
    const int fd = real(path, flags, mode);
    note(path, fd >= 0);
    return fd;
}
int open64(const char *path, int flags, ...)
{
    MODE_ARG
    static int (*real)(const char *, int, ...);
    if (!real)
        real = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open64");
    const int fd = real(path, flags, mode);
    note(path, fd >= 0);
    return fd;
}
int openat(int dir, const char *path, int flags, ...)
{
    MODE_ARG
    static int (*real)(int, const char *, int, ...);
    if (!real)
        real = (int (*)(int, const char *, int, ...))dlsym(RTLD_NEXT, "openat");
    const int fd = real(dir, path, flags, mode);
    note(path, fd >= 0);
    return fd;
}
int openat64(int dir, const char *path, int flags, ...)
{
    MODE_ARG
    static int (*real)(int, const char *, int, ...);
    if (!real)
        real = (int (*)(int, const char *, int, ...))dlsym(RTLD_NEXT, "openat64");
    const int fd = real(dir, path, flags, mode);
    note(path, fd >= 0);
    return fd;
}
FILE *fopen(const char *path, const char *mode)
{
    static FILE *(*real)(const char *, const char *);
    if (!real)
        real = (FILE * (*)(const char *, const char *)) dlsym(RTLD_NEXT, "fopen");
    FILE *f = real(path, mode);
    note(path, f != NULL);
    return f;
}
FILE *fopen64(const char *path, const char *mode)
{
    static FILE *(*real)(const char *, const char *);
    if (!real)
        real = (FILE * (*)(const char *, const char *)) dlsym(RTLD_NEXT, "fopen64");
    FILE *f = real(path, mode);
    note(path, f != NULL);
    return f;
}
DIR *opendir(const char *path)
{
    static DIR *(*real)(const char *);
    if (!real)
        real = (DIR * (*)(const char *)) dlsym(RTLD_NEXT, "opendir");
    DIR *d = real(path);
    note(path, d != NULL);
    return d;
}
