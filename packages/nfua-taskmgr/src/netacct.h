// Per-process network use without root: the kernel's sock_diag interface reports byte
// counters for every TCP socket; sockets are matched to processes through /proc/<pid>/fd.
// UDP (QUIC, games, DNS) has no per-socket counters in the kernel, so it is not included.
//
// A full listing makes the kernel walk its whole connection table (tens of ms on a machine
// with a lot of RAM, however few connections there are), so it is done only every few
// seconds, to find new connections; in between, the known sockets are asked one by one,
// which is a direct lookup each.
#pragma once
#include <QtGlobal>
#include <linux/inet_diag.h>
#include <unordered_map>
#include <vector>

class NetAccounting {
public:
    NetAccounting();
    ~NetAccounting();
    // pids: the user's own processes (candidates for owning sockets). Adds the bytes moved
    // since the last call to delta[pid]. Spends at most ~1.5 ms looking for socket owners.
    void update(int procFd, const std::vector<int> &pids, std::unordered_map<int, quint64> &delta);
    double lastFullMs = 0;          // cost of the last full listing
private:
    struct Sock {
        quint64 bytes = 0, pending = 0;
        int pid = 0;                // 0 = owner not found yet, -1 = another user's
        unsigned gen = 0;
        quint8 family = 0;
        struct inet_diag_sockid id{};
    };
    bool dump(int family);
    void queryKnown();
    void handle(const struct nlmsghdr *h, bool fromDump);
    void findOwners(int procFd, const std::vector<int> &pids, std::unordered_map<int, quint64> &delta);
    int fd = -1;
    unsigned gen = 0;
    bool first = true;
    bool needOwners = false;
    size_t cursor = 0;
    uint myUid;
    double nextFull = 0, fullEvery = 2.0;
    std::unordered_map<quint32, Sock> socks;      // by socket inode
    std::unordered_map<int, quint64> *out = nullptr;
};
