#include "netacct.h"
#include <QElapsedTimer>
#include <cerrno>
#include <cstddef>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>
#include <linux/sock_diag.h>
#include <linux/tcp.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

static double monoSec()
{
    static QElapsedTimer t = [] { QElapsedTimer e; e.start(); return e; }();
    return t.nsecsElapsed() / 1e9;
}

NetAccounting::NetAccounting() : myUid(::getuid())
{
    fd = ::socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_SOCK_DIAG);
    if (fd >= 0) {
        struct timeval tv{0, 200000};       // a silent kernel must not block the sampler
        ::setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        int buf = 1 << 20;
        ::setsockopt(fd, SOL_SOCKET, SO_RCVBUF, &buf, sizeof buf);
    }
}
NetAccounting::~NetAccounting()
{
    if (fd >= 0)
        ::close(fd);
}

// One socket record: remember it, bill what it moved since we last saw it.
void NetAccounting::handle(const struct nlmsghdr *h, bool fromDump)
{
    const auto *m = static_cast<const struct inet_diag_msg *>(NLMSG_DATA(h));
    int alen = static_cast<int>(h->nlmsg_len) - static_cast<int>(NLMSG_LENGTH(sizeof *m));
    quint64 total = 0;
    bool have = false;
    for (auto *a = reinterpret_cast<const struct rtattr *>(m + 1); RTA_OK(a, alen); a = RTA_NEXT(a, alen)) {
        if (a->rta_type != INET_DIAG_INFO)
            continue;
        const size_t need = offsetof(struct tcp_info, tcpi_bytes_received) + sizeof(__u64);
        if (RTA_PAYLOAD(a) < need)
            continue;
        struct tcp_info ti;
        memset(&ti, 0, sizeof ti);
        memcpy(&ti, RTA_DATA(a), qMin(sizeof ti, static_cast<size_t>(RTA_PAYLOAD(a))));
        total = ti.tcpi_bytes_acked + ti.tcpi_bytes_received;
        have = true;
    }
    if (!have || m->idiag_inode == 0)
        return;
    auto it = socks.find(m->idiag_inode);
    if (it == socks.end()) {
        if (!fromDump)
            return;
        Sock s;
        // Sockets that already existed at the first look have history we must not bill to
        // this second; later ones are new, so all their bytes count.
        s.bytes = first ? total : 0;
        s.pid = m->idiag_uid == myUid ? 0 : -1;       // other users' sockets: owner not readable
        s.family = m->idiag_family;
        s.id = m->id;
        it = socks.emplace(m->idiag_inode, s).first;
    }
    Sock &s = it->second;
    s.gen = gen;
    if (total > s.bytes) {
        const quint64 d = total - s.bytes;
        s.bytes = total;
        if (s.pid > 0)
            (*out)[s.pid] += d;
        else if (s.pid == 0) {
            s.pending += d;
            needOwners = true;
        }
    }
}

bool NetAccounting::dump(int family)
{
    struct {
        struct nlmsghdr nlh;
        struct inet_diag_req_v2 req;
    } msg{};
    msg.nlh.nlmsg_len = sizeof msg;
    msg.nlh.nlmsg_type = SOCK_DIAG_BY_FAMILY;
    msg.nlh.nlmsg_flags = NLM_F_REQUEST | NLM_F_DUMP;
    msg.req.sdiag_family = static_cast<__u8>(family);
    msg.req.sdiag_protocol = IPPROTO_TCP;
    msg.req.idiag_ext = 1 << (INET_DIAG_INFO - 1);
    msg.req.idiag_states = ~0u & ~(1u << 10);          // everything but listening sockets (TCP_LISTEN = 10)
    if (::send(fd, &msg, sizeof msg, 0) < 0)
        return false;
    alignas(8) char buf[32768];
    for (;;) {
        const ssize_t len = ::recv(fd, buf, sizeof buf, 0);
        if (len <= 0)
            return false;
        int left = static_cast<int>(len);
        for (auto *h = reinterpret_cast<struct nlmsghdr *>(buf); NLMSG_OK(h, static_cast<unsigned>(left)); h = NLMSG_NEXT(h, left)) {
            if (h->nlmsg_type == NLMSG_DONE)
                return true;
            if (h->nlmsg_type == NLMSG_ERROR)
                return false;
            handle(h, true);
        }
    }
}

// Asks the kernel about each known socket of ours directly (no table walk). Sockets that
// are gone answer with an error and are dropped.
void NetAccounting::queryKnown()
{
    struct Req {
        struct nlmsghdr nlh;
        struct inet_diag_req_v2 req;
    };
    std::vector<quint32> inodes;
    inodes.reserve(socks.size());
    for (const auto &kv : socks)
        if (kv.second.pid >= 0)
            inodes.push_back(kv.first);
    QElapsedTimer clock;
    clock.start();
    constexpr size_t kBatch = 48;
    alignas(8) char buf[32768];
    for (size_t start = 0; start < inodes.size(); start += kBatch) {
        if (clock.nsecsElapsed() > 2500000)
            break;                                  // very many sockets: the rest keep their gen until the next full listing
        Req reqs[kBatch];
        const size_t n = qMin(kBatch, inodes.size() - start);
        for (size_t i = 0; i < n; ++i) {
            const Sock &s = socks[inodes[start + i]];
            Req &r = reqs[i];
            memset(&r, 0, sizeof r);
            r.nlh.nlmsg_len = sizeof r;
            r.nlh.nlmsg_type = SOCK_DIAG_BY_FAMILY;
            r.nlh.nlmsg_flags = NLM_F_REQUEST;
            r.nlh.nlmsg_seq = static_cast<__u32>(start + i + 1);
            r.req.sdiag_family = s.family;
            r.req.sdiag_protocol = IPPROTO_TCP;
            r.req.idiag_ext = 1 << (INET_DIAG_INFO - 1);
            r.req.idiag_states = ~0u;
            r.req.id = s.id;
        }
        if (::send(fd, reqs, n * sizeof(Req), 0) < 0)
            return;
        size_t answered = 0;
        while (answered < n) {
            const ssize_t len = ::recv(fd, buf, sizeof buf, 0);
            if (len <= 0)
                return;
            int left = static_cast<int>(len);
            for (auto *h = reinterpret_cast<struct nlmsghdr *>(buf); NLMSG_OK(h, static_cast<unsigned>(left)); h = NLMSG_NEXT(h, left)) {
                ++answered;
                const size_t idx = h->nlmsg_seq - 1;
                if (h->nlmsg_type == NLMSG_ERROR) {
                    if (idx < inodes.size())
                        socks.erase(inodes[idx]);   // closed since the last look
                    continue;
                }
                if (h->nlmsg_type == SOCK_DIAG_BY_FAMILY)
                    handle(h, false);
            }
        }
    }
}

void NetAccounting::findOwners(int procFd, const std::vector<int> &pids, std::unordered_map<int, quint64> &delta)
{
    if (pids.empty())
        return;
    QElapsedTimer clock;
    clock.start();
    size_t open = 0;
    for (const auto &kv : socks)
        if (kv.second.pid == 0 && kv.second.pending)
            ++open;
    const size_t n = pids.size();
    for (size_t step = 0; step < n && open > 0; ++step) {
        if (clock.nsecsElapsed() > 1500000)
            break;                                  // continue from here on the next tick
        const int pid = pids[cursor % n];
        cursor = (cursor + 1) % n;
        char path[40];
        snprintf(path, sizeof path, "%d/fd", pid);
        const int dfd = ::openat(procFd, path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (dfd < 0)
            continue;
        DIR *dir = ::fdopendir(dfd);
        if (!dir) {
            ::close(dfd);
            continue;
        }
        while (const struct dirent *e = ::readdir(dir)) {
            if (e->d_name[0] == '.')
                continue;
            char link[64];
            const ssize_t len = ::readlinkat(dfd, e->d_name, link, sizeof link - 1);
            if (len < 10 || memcmp(link, "socket:[", 8) != 0)
                continue;
            link[len] = 0;
            const quint32 inode = static_cast<quint32>(strtoul(link + 8, nullptr, 10));
            auto it = socks.find(inode);
            if (it == socks.end() || it->second.pid != 0)
                continue;
            it->second.pid = pid;
            if (it->second.pending) {
                delta[pid] += it->second.pending;
                it->second.pending = 0;
                --open;
            }
        }
        ::closedir(dir);
    }
    needOwners = open > 0;
}

void NetAccounting::update(int procFd, const std::vector<int> &pids, std::unordered_map<int, quint64> &delta)
{
    if (fd < 0)
        return;
    out = &delta;
    const double now = monoSec();
    if (now >= nextFull) {
        ++gen;
        QElapsedTimer t;
        t.start();
        const bool ok = dump(AF_INET) && dump(AF_INET6);
        lastFullMs = t.nsecsElapsed() / 1e6;
        if (ok) {
            for (auto it = socks.begin(); it != socks.end();)
                it = it->second.gen != gen ? socks.erase(it) : std::next(it);
            first = false;
        }
        // Keep the listings to about a tenth of a percent of one core: 2 s apart when they
        // are cheap, up to 30 s when the kernel's table is huge.
        fullEvery = qBound(2.0, lastFullMs / 1000.0 * 1200.0, 30.0);
        nextFull = now + fullEvery;
    } else {
        queryKnown();
    }
    if (needOwners)
        findOwners(procFd, pids, delta);
}
