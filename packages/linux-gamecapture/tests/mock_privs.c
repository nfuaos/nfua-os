#define _GNU_SOURCE

#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <sys/auxv.h>
#include <sys/socket.h>
#include <unistd.h>

uid_t geteuid(void)
{
    const char *v = getenv("GC_TEST_EUID");
    if (v && v[0] != '\0') {
        return (uid_t)strtoul(v, NULL, 10);
    }
    uid_t (*real_fn)(void) = (uid_t (*)(void))dlsym(RTLD_NEXT, "geteuid");
    return real_fn();
}

uid_t getuid(void)
{
    const char *v = getenv("GC_TEST_UID");
    if (v && v[0] != '\0') {
        return (uid_t)strtoul(v, NULL, 10);
    }
    uid_t (*real_fn)(void) = (uid_t (*)(void))dlsym(RTLD_NEXT, "getuid");
    return real_fn();
}

gid_t getegid(void)
{
    const char *v = getenv("GC_TEST_EGID");
    if (v && v[0] != '\0') {
        return (gid_t)strtoul(v, NULL, 10);
    }
    gid_t (*real_fn)(void) = (gid_t (*)(void))dlsym(RTLD_NEXT, "getegid");
    return real_fn();
}

gid_t getgid(void)
{
    const char *v = getenv("GC_TEST_GID");
    if (v && v[0] != '\0') {
        return (gid_t)strtoul(v, NULL, 10);
    }
    gid_t (*real_fn)(void) = (gid_t (*)(void))dlsym(RTLD_NEXT, "getgid");
    return real_fn();
}

unsigned long getauxval(unsigned long type)
{
    if (type == AT_SECURE) {
        const char *v = getenv("GC_TEST_AT_SECURE");
        if (v && v[0] != '\0') {
            return strtoul(v, NULL, 10);
        }
    }
    unsigned long (*real_fn)(unsigned long) =
        (unsigned long (*)(unsigned long))dlsym(RTLD_NEXT, "getauxval");
    return real_fn(type);
}

int getsockopt(int sockfd, int level, int optname, void *optval, socklen_t *optlen)
{
    int (*real_fn)(int, int, int, void *, socklen_t *) =
        (int (*)(int, int, int, void *, socklen_t *))dlsym(RTLD_NEXT, "getsockopt");

    if (level == SOL_SOCKET && optname == SO_PEERCRED) {
        const char *fail = getenv("GC_TEST_PEERCRED_FAIL");
        if (fail && fail[0] == '1') {
            errno = EINVAL;
            return -1;
        }
        int rc = real_fn(sockfd, level, optname, optval, optlen);
        const char *uid_ov = getenv("GC_TEST_PEERCRED_UID");
        if (rc == 0 && uid_ov && uid_ov[0] != '\0' &&
            optval && optlen && *optlen >= (socklen_t)sizeof(struct ucred)) {
            ((struct ucred *)optval)->uid = (uid_t)strtoul(uid_ov, NULL, 10);
        }
        return rc;
    }

    return real_fn(sockfd, level, optname, optval, optlen);
}
