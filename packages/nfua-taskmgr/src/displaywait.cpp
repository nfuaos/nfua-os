// Waiting for the X display before QApplication exists (see displaywait.h). A port of the library's
// nfua_common.x11 probe / wait_for_display / require_display; the messages are the same.
#include "displaywait.h"
#include <X11/Xauth.h>
#include <arpa/inet.h>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include <vector>

namespace DisplayWait {
namespace {

constexpr int FirstTestDisplay = 100;     // inside a harness only :100 and up (and socket paths)

double mono()
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return double(ts.tv_sec) + ts.tv_nsec / 1e9;
}

std::string env(const char *name)
{
    const char *v = getenv(name);
    return v ? std::string(v) : std::string();
}

std::string trim(const std::string &s)
{
    const size_t a = s.find_first_not_of(" \t\r\n\f\v");
    if (a == std::string::npos)
        return {};
    return s.substr(a, s.find_last_not_of(" \t\r\n\f\v") - a + 1);
}

bool allDigits(const std::string &s)
{
    if (s.empty())
        return false;
    for (char c : s)
        if (c < '0' || c > '9')
            return false;
    return true;
}

std::string fmtG(const char *fmt, double v)
{
    char b[64];
    snprintf(b, sizeof b, fmt, v);
    return b;
}

std::string errText(int e)
{
    return e == ETIMEDOUT ? std::string("timed out") : std::string(strerror(e));
}

// `[host]:N[.S]`, `unix:N`, or a socket path (`/path/sock`, `/path/sock:N`); host "" = this machine.
bool parseDisplay(const std::string &raw, std::string *host, int *number, std::string *path)
{
    const std::string name = trim(raw);
    host->clear();
    path->clear();
    *number = 0;
    if (name.empty())
        return false;
    if (name[0] == '/') {
        struct stat st;
        if (::stat(name.c_str(), &st) == 0) {
            *path = name;
            return true;
        }
        const size_t c = name.rfind(':');
        if (c != std::string::npos && c > 0) {
            const std::string rest = name.substr(c + 1);
            const std::string num = rest.substr(0, rest.find('.'));
            if (allDigits(num)) {
                *path = name.substr(0, c);
                *number = atoi(num.c_str());
                return true;
            }
        }
        *path = name;
        return true;
    }
    const size_t c = name.rfind(':');
    if (c == std::string::npos)
        return false;
    std::string h = name.substr(0, c);
    if (!h.empty() && h.back() == ':')          // DECnet "host::N": not served here
        return false;
    std::string rest = name.substr(c + 1);
    const std::string num = rest.substr(0, rest.find('.'));
    if (!allDigits(num))
        return false;
    *number = atoi(num.c_str());
    *host = h == "unix" ? std::string() : h;
    return true;
}

// Wait until FD is ready for EVENTS, at most TIMEOUT seconds. 1 ready, 0 timed out, -1 error (errno).
int waitFd(int fd, short events, double timeout)
{
    const double end = mono() + timeout;
    for (;;) {
        const double left = end - mono();
        if (left <= 0)
            return 0;
        struct pollfd p{fd, events, 0};
        const int r = ::poll(&p, 1, int(std::ceil(left * 1000)));
        if (r > 0)
            return 1;
        if (r == 0)
            return 0;
        if (errno != EINTR)
            return -1;
    }
}

int connectOne(int family, const struct sockaddr *sa, socklen_t len, double timeout, int *err)
{
    const int fd = ::socket(family, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) {
        *err = errno;
        return -1;
    }
    if (::connect(fd, sa, len) == 0)
        return fd;
    if (errno == EINPROGRESS) {
        const int r = waitFd(fd, POLLOUT, timeout);
        if (r == 1) {
            int e = 0;
            socklen_t l = sizeof e;
            ::getsockopt(fd, SOL_SOCKET, SO_ERROR, &e, &l);
            if (e == 0)
                return fd;
            *err = e;
        } else {
            *err = r == 0 ? ETIMEDOUT : errno;
        }
    } else {
        *err = errno;
    }
    ::close(fd);
    return -1;
}

int connectUnix(const std::string &where, bool abstract, double timeout, int *err)
{
    struct sockaddr_un sa{};
    sa.sun_family = AF_UNIX;
    const size_t off = abstract ? 1 : 0;
    if (where.size() + off >= sizeof sa.sun_path) {
        *err = ENAMETOOLONG;
        return -1;
    }
    memcpy(sa.sun_path + off, where.data(), where.size());
    const socklen_t len = socklen_t(offsetof(struct sockaddr_un, sun_path) + off + where.size() + (abstract ? 0 : 1));
    return connectOne(AF_UNIX, reinterpret_cast<const struct sockaddr *>(&sa), len, timeout, err);
}

// libxcb's order on Linux: the abstract socket, then the file; a TCP host on port 6000 + N.
int connectTo(const std::string &host, int number, const std::string &path, double timeout, int *err)
{
    if (!path.empty())
        return connectUnix(path, false, timeout, err);
    if (host.empty()) {
        const std::string file = "/tmp/.X11-unix/X" + std::to_string(number);
        const int fd = connectUnix(file, true, timeout, err);
        return fd >= 0 ? fd : connectUnix(file, false, timeout, err);
    }
    struct addrinfo hints{}, *res = nullptr;
    hints.ai_family = host.find(':') != std::string::npos ? AF_INET6 : AF_INET;
    hints.ai_socktype = SOCK_STREAM;
    const int rc = ::getaddrinfo(host.c_str(), std::to_string(6000 + number).c_str(), &hints, &res);
    if (rc != 0 || !res) {
        *err = EHOSTUNREACH;
        return -1;
    }
    const int fd = connectOne(res->ai_family, res->ai_addr, res->ai_addrlen, timeout, err);
    ::freeaddrinfo(res);
    return fd;
}

void pad(std::string *b)
{
    while (b->size() % 4)
        b->push_back('\0');
}

// The Xauthority entry libxcb would send (MIT-MAGIC-COOKIE-1 only): FamilyLocal + host name for this
// machine, else the peer's address; libXau takes FamilyWild entries and an empty number as wildcards.
void cookie(int fd, const std::string &host, int number, std::string *aname, std::string *data)
{
    aname->clear();
    data->clear();
    char me[256] = {0};
    ::gethostname(me, sizeof me - 1);
    unsigned short family = FamilyLocal;
    std::string addr = me;
    if (!host.empty() && host != "localhost" && host != me) {
        struct sockaddr_storage ss{};
        socklen_t l = sizeof ss;
        if (::getpeername(fd, reinterpret_cast<struct sockaddr *>(&ss), &l) == 0) {
            if (ss.ss_family == AF_INET) {
                const auto *in = reinterpret_cast<const struct sockaddr_in *>(&ss);
                if ((ntohl(in->sin_addr.s_addr) >> 24) != 127) {
                    family = 0;                           // FamilyInternet (X.h)
                    addr.assign(reinterpret_cast<const char *>(&in->sin_addr), 4);
                }
            } else if (ss.ss_family == AF_INET6) {
                const auto *in6 = reinterpret_cast<const struct sockaddr_in6 *>(&ss);
                if (!IN6_IS_ADDR_LOOPBACK(&in6->sin6_addr)) {
                    family = 6;                           // FamilyInternet6 (X.h)
                    addr.assign(reinterpret_cast<const char *>(&in6->sin6_addr), 16);
                }
            }
        }
    }
    const std::string num = std::to_string(number);
    char type[] = "MIT-MAGIC-COOKIE-1";
    char *types[] = {type};
    int lens[] = {int(sizeof type - 1)};
    Xauth *a = XauGetBestAuthByAddr(family, (unsigned short)addr.size(), addr.data(), (unsigned short)num.size(),
                                    num.data(), 1, types, lens);
    if (!a)
        return;
    aname->assign(a->name, a->name_length);
    data->assign(a->data, a->data_length);
    XauDisposeAuth(a);
}

bool sendAll(int fd, const std::string &b, double timeout, int *err)
{
    size_t done = 0;
    while (done < b.size()) {
        const ssize_t n = ::send(fd, b.data() + done, b.size() - done, MSG_NOSIGNAL);
        if (n > 0) {
            done += size_t(n);
            continue;
        }
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            const int r = waitFd(fd, POLLOUT, timeout);
            if (r == 1)
                continue;
            *err = r == 0 ? ETIMEDOUT : errno;
            return false;
        }
        *err = n < 0 ? errno : EPIPE;
        return false;
    }
    return true;
}

// One recv with a timeout: bytes read, 0 = closed, -1 = error (*err; ETIMEDOUT for the timeout).
ssize_t recvSome(int fd, char *buf, size_t len, double timeout, int *err)
{
    for (;;) {
        const int r = waitFd(fd, POLLIN, timeout);
        if (r != 1) {
            *err = r == 0 ? ETIMEDOUT : errno;
            return -1;
        }
        const ssize_t n = ::recv(fd, buf, len, 0);
        if (n >= 0)
            return n;
        if (errno != EINTR && errno != EAGAIN && errno != EWOULDBLOCK) {
            *err = errno;
            return -1;
        }
    }
}

bool harnessActive()
{
    const char *n = getenv("NFUA_HARNESS");
    return n && *n;
}

bool fatal(const std::string &why)
{
    return why.rfind("no DISPLAY", 0) == 0 || why.rfind("cannot read DISPLAY", 0) == 0
           || why.rfind("a test never connects", 0) == 0;
}

void sleepFor(double secs)
{
    const double end = mono() + secs;
    for (;;) {
        const double left = end - mono();
        if (left <= 0)
            return;
        struct timespec ts;
        ts.tv_sec = time_t(left);
        ts.tv_nsec = long((left - double(ts.tv_sec)) * 1e9);
        if (::nanosleep(&ts, nullptr) == 0)
            return;
    }
}

std::string platformOf(int argc, char **argv)
{
    std::string plat = env("QT_QPA_PLATFORM");
    for (int i = 1; i + 1 < argc; ++i)                       // Qt's own `-platform NAME` wins over the variable
        if (strcmp(argv[i], "-platform") == 0 || strcmp(argv[i], "--platform") == 0)
            plat = argv[i + 1];
    return plat;
}

} // namespace

bool platformIsX11(int argc, char **argv)
{
    const std::string plat = platformOf(argc, argv);
    bool any = false;
    size_t at = 0;
    while (at <= plat.size()) {
        size_t semi = plat.find(';', at);
        if (semi == std::string::npos)
            semi = plat.size();
        const std::string one = trim(plat.substr(at, semi - at));
        if (!one.empty()) {
            any = true;
            if (trim(one.substr(0, one.find(':'))) == "xcb")
                return true;
        }
        at = semi + 1;
    }
    if (any)
        return false;
    // Nothing named: Qt's default is xcb here; only without DISPLAY in a Wayland session does Qt choose itself.
    return !(env("DISPLAY").empty() && !env("WAYLAND_DISPLAY").empty());
}

double waitSeconds()
{
    const char *v = getenv("NFUA_DISPLAY_WAIT");
    if (!v || !*v)
        return DefaultWait;
    const std::string t = trim(v);
    char *end = nullptr;
    errno = 0;
    const double d = strtod(t.c_str(), &end);
    if (t.empty() || !end || *end != 0)
        return DefaultWait;
    if (std::isnan(d) || d <= 0)
        return 0;
    return d;
}

bool probe(const std::string &name, double timeout, bool setup, std::string *why)
{
    std::string host, path;
    int number = 0;
    if (!parseDisplay(name, &host, &number, &path)) {
        *why = name.empty() ? std::string("no DISPLAY") : "cannot read DISPLAY '" + name + "'";
        return false;
    }
    if (harnessActive() && path.empty() && number < FirstTestDisplay) {
        *why = "a test never connects to " + name + " (only :" + std::to_string(FirstTestDisplay) + " and up)";
        return false;
    }
    int err = 0;
    const int fd = connectTo(host, number, path, timeout, &err);
    if (fd < 0) {
        *why = "cannot connect (" + errText(err) + ")";
        return false;
    }
    if (!setup) {
        ::close(fd);
        why->clear();
        return true;
    }
    std::string aname, data;
    cookie(fd, host, number, &aname, &data);
    std::string req;
    req.push_back(char(0x6C));                               // 'l': little-endian
    req.push_back('\0');
    auto put16 = [&req](unsigned v) { req.push_back(char(v & 0xff)); req.push_back(char((v >> 8) & 0xff)); };
    put16(11);
    put16(0);
    put16(unsigned(aname.size()));
    put16(unsigned(data.size()));
    put16(0);
    std::string n = aname, d = data;
    pad(&n);
    pad(&d);
    req += n + d;
    bool ok = false;
    if (!sendAll(fd, req, timeout, &err)) {
        *why = err == ETIMEDOUT ? "no answer within " + fmtG("%.2g", timeout) + " s" : "connection broke (" + errText(err) + ")";
    } else {
        unsigned char head[8];
        size_t got = 0;
        bool broke = false;
        while (got < sizeof head) {
            const ssize_t r = recvSome(fd, reinterpret_cast<char *>(head) + got, sizeof head - got, timeout, &err);
            if (r == 0) {
                *why = "the server closed the connection";
                broke = true;
                break;
            }
            if (r < 0) {
                *why = err == ETIMEDOUT ? "no answer within " + fmtG("%.2g", timeout) + " s" : "connection broke (" + errText(err) + ")";
                broke = true;
                break;
            }
            got += size_t(r);
        }
        if (!broke) {
            if (head[0] == 1) {
                ok = true;
                why->clear();
            } else if (head[0] == 2) {
                *why = "the server asks for more authentication";
            } else {
                std::string reason;
                if (head[1]) {
                    std::vector<char> buf(head[1]);
                    const ssize_t r = recvSome(fd, buf.data(), buf.size(), timeout, &err);
                    if (r > 0)
                        reason = trim(std::string(buf.data(), size_t(r)));
                }
                *why = "refused: " + (reason.empty() ? std::string("no reason given") : reason);
            }
        }
    }
    ::close(fd);
    return ok;
}

Outcome waitFor(const std::string &name, double timeout, double interval)
{
    Outcome out;
    const double start = mono();
    const double end = start + std::max(0.0, timeout);
    for (;;) {
        ++out.tries;
        const double left = end - mono();
        out.ok = probe(name, std::max(0.05, std::min(1.0, left)), out.tries > 1, &out.why);
        if (out.ok || fatal(out.why))
            break;
        const double rest = end - mono();
        if (rest <= 0)
            break;
        sleepFor(std::min(std::max(0.01, interval), rest));
    }
    out.seconds = mono() - start;
    return out;
}

int require(const char *app, int argc, char **argv)
{
    if (!platformIsX11(argc, argv))
        return 0;
    const double secs = waitSeconds();
    if (secs <= 0)                                           // $NFUA_DISPLAY_WAIT=0: switched off
        return 0;
    const std::string name = env("DISPLAY");
    const Outcome o = waitFor(name, secs);
    if (o.ok) {
        if (o.tries > 1)
            fprintf(stderr, "%s: display %s answered after %.1f s (%d tries)\n", app, name.c_str(), o.seconds, o.tries);
        return o.tries;
    }
    fprintf(stderr, "%s: no X display %s after %g s (%s); exit %d so it can be started again\n", app,
            name.empty() ? "(DISPLAY not set)" : name.c_str(), secs, o.why.empty() ? "unknown" : o.why.c_str(), ExTempFail);
    fflush(nullptr);
    _exit(ExTempFail);
}

} // namespace DisplayWait
