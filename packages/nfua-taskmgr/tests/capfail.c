// Test stand-in (LD_PRELOAD) for the PMU helper: simulates kernel refusals or logs
// fixed perf_event_open calls and AT_SECURE handling.
// $TM_FAIL_CAPSET set: syscall(SYS_capset, ...) fails with EPERM.
// $TM_FAIL_NNP set: prctl(PR_SET_NO_NEW_PRIVS, ...) fails with EINVAL.
// $TM_LOG_PERF set: logs SYS_perf_event_open / SYS_capset / PR_SET_NO_NEW_PRIVS calls.
// $TM_FAKE_PERF_FD set: SYS_perf_event_open returns a readable /dev/zero fd.
// $TM_FAKE_AT_SECURE set: getauxval(AT_SECURE) returns 1.
// Only for the unprivileged build copy: a program with a file capability ignores LD_PRELOAD.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/perf_event.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/auxv.h>
#include <sys/prctl.h>
#include <sys/syscall.h>

static void log_perf_line(const char *line)
{
    const char *path = getenv("TM_LOG_PERF");
    if (!path || !*path)
        return;
    FILE *f = fopen(path, "a");
    if (!f)
        return;
    fputs(line, f);
    fclose(f);
}

long syscall(long number, ...)
{
    va_list ap;
    va_start(ap, number);
    long a[6];
    for (int i = 0; i < 6; ++i)
        a[i] = va_arg(ap, long);
    va_end(ap);
    if (number == SYS_perf_event_open) {
        const struct perf_event_attr *attr = (const struct perf_event_attr *)(unsigned long)a[0];
        if (attr && getenv("TM_LOG_PERF")) {
            char buf[512];
            snprintf(buf, sizeof buf,
                     "perf type=%u config=%llu pid=%d cpu=%d group=%d flags=%#lx "
                     "sample_type=%llu sample_period=%llu bp_addr=%#llx bp_type=%u bp_len=%llu read_format=%llu\n",
                     (unsigned)attr->type, (unsigned long long)attr->config,
                     (int)a[1], (int)a[2], (int)a[3], (unsigned long)a[4],
                     (unsigned long long)attr->sample_type, (unsigned long long)attr->sample_period,
                     (unsigned long long)attr->bp_addr, (unsigned)attr->bp_type,
                     (unsigned long long)attr->bp_len, (unsigned long long)attr->read_format);
            log_perf_line(buf);
        }
        if (getenv("TM_FAKE_PERF_FD"))
            return open("/dev/zero", O_RDONLY | O_CLOEXEC);
    }
    if (number == SYS_capset) {
        log_perf_line("capset\n");
        if (getenv("TM_FAIL_CAPSET")) {
            errno = EPERM;
            return -1;
        }
    }
    long (*real)(long, ...) = (long (*)(long, ...))dlsym(RTLD_NEXT, "syscall");
    return real(number, a[0], a[1], a[2], a[3], a[4], a[5]);
}

int prctl(int option, ...)
{
    va_list ap;
    va_start(ap, option);
    unsigned long a[4];
    for (int i = 0; i < 4; ++i)
        a[i] = va_arg(ap, unsigned long);
    va_end(ap);
    if (option == PR_SET_NO_NEW_PRIVS) {
        log_perf_line("nnp\n");
        if (getenv("TM_FAIL_NNP")) {
            errno = EINVAL;
            return -1;
        }
    }
    int (*real)(int, ...) = (int (*)(int, ...))dlsym(RTLD_NEXT, "prctl");
    return real(option, a[0], a[1], a[2], a[3]);
}

unsigned long getauxval(unsigned long type)
{
    if (type == AT_SECURE && getenv("TM_FAKE_AT_SECURE"))
        return 1;
    unsigned long (*real)(unsigned long) = (unsigned long (*)(unsigned long))dlsym(RTLD_NEXT, "getauxval");
    return real(type);
}
