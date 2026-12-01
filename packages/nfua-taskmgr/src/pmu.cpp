#include "pmu.h"
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <linux/perf_event.h>
#include <sys/syscall.h>
#include <type_traits>
#include <unistd.h>
#include <utility>

namespace Pmu {

static_assert(!std::is_copy_constructible_v<Events> && !std::is_copy_assignable_v<Events>,
              "Pmu::Events owns descriptors: a copy would close them twice");
static_assert(std::is_nothrow_move_constructible_v<Events> && std::is_nothrow_move_assignable_v<Events>);

const Engine kEngines[] = {{"rcs0", 1}, {"bcs0", 5}, {"vcs0", 3}, {"vecs0", 6}};
const int kEngineCount = int(sizeof kEngines / sizeof kEngines[0]);

namespace {
std::string slurp(const std::string &path)
{
    const int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return {};
    char buf[256];
    const ssize_t n = ::read(fd, buf, sizeof buf - 1);
    ::close(fd);
    if (n <= 0)
        return {};
    std::string s(buf, size_t(n));
    while (!s.empty() && (s.back() == '\n' || s.back() == ' '))
        s.pop_back();
    return s;
}
bool isDir(const std::string &path)
{
    const int fd = ::open(path.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0)
        return false;
    ::close(fd);
    return true;
}
// "config=0x10000" (possibly with more terms after a comma): the config word; false = not that form.
bool configOf(const std::string &text, unsigned long long &config)
{
    const char *p = strstr(text.c_str(), "config=");
    if (!p)
        return false;
    p += 7;
    char *end = nullptr;
    errno = 0;
    config = strtoull(p, &end, 0);
    return end != p && errno == 0 && (*end == 0 || *end == ',' || *end == '\n');
}
}

bool validSlot(const std::string &s)
{
    // dddd:bb:dd.f, hex digits, lower case
    if (s.size() != 12 || s[4] != ':' || s[7] != ':' || s[10] != '.')
        return false;
    for (size_t i = 0; i < s.size(); ++i) {
        if (i == 4 || i == 7 || i == 10)
            continue;
        const char c = s[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')))
            return false;
    }
    return true;
}

void Events::close()
{
    for (int &fd : fds)
        if (fd >= 0) {
            ::close(fd);
            fd = -1;
        }
    fds.clear();
    names.clear();
}

Events::Events(Events &&o) noexcept
    : fds(std::move(o.fds)), names(std::move(o.names)), why(std::move(o.why)), denied(o.denied)
{
    o.fds.clear();
    o.names.clear();
}

Events &Events::operator=(Events &&o) noexcept
{
    if (this != &o) {
        close();                                  // ours first: never left open behind the new ones
        fds = std::move(o.fds);
        names = std::move(o.names);
        why = std::move(o.why);
        denied = o.denied;
        o.fds.clear();
        o.names.clear();
    }
    return *this;
}

Events open(const std::string &root, const std::string &slot)
{
    Events e;
    if (!validSlot(slot)) {
        e.why = "not a PCI slot";
        return e;
    }
    const std::string base = root + "sys/bus/event_source/devices/";
    std::string dev = slot;
    for (char &c : dev)
        if (c == ':')
            c = '_';
    std::string dir = base + "i915_" + dev;            // a discrete card on newer kernels
    if (!isDir(dir))
        dir = base + "i915";                          // the integrated card
    if (!isDir(dir)) {
        e.why = "i915 PMU missing";
        return e;
    }
    char *end = nullptr;
    const std::string typeText = slurp(dir + "/type");
    const unsigned long type = strtoul(typeText.c_str(), &end, 10);
    if (typeText.empty() || *end) {
        e.why = "PMU type missing";
        return e;
    }
    int cpu = 0;                                      // the PMU's own CPU ("0", or "0-15": its first)
    const std::string mask = slurp(dir + "/cpumask");
    if (!mask.empty())
        cpu = atoi(mask.c_str());
    bool anyEvent = false;
    for (int i = 0; i < kEngineCount; ++i) {
        unsigned long long config = 0;
        if (!configOf(slurp(dir + "/events/" + kEngines[i].name + "-busy"), config))
            continue;
        anyEvent = true;
        perf_event_attr attr{};
        attr.type = unsigned(type);
        attr.size = sizeof attr;
        attr.config = config;
        attr.read_format = 0;
        const long fd = syscall(SYS_perf_event_open, &attr, -1, cpu, -1, PERF_FLAG_FD_CLOEXEC);
        if (fd < 0) {
            if (errno == EACCES || errno == EPERM)
                e.denied = true;
            continue;
        }
        e.fds.push_back(int(fd));
        e.names.push_back(kEngines[i].name);
    }
    if (e.fds.empty())
        e.why = !anyEvent ? "busy events missing" : e.denied ? "not permitted (needs CAP_PERFMON or perf_event_paranoid <= 0)"
                                                        : "the events did not open";
    return e;
}

bool read(const Events &e, std::vector<unsigned long long> &ns)
{
    ns.assign(e.fds.size(), 0);
    for (size_t i = 0; i < e.fds.size(); ++i) {
        unsigned long long v = 0;
        if (::read(e.fds[i], &v, sizeof v) != ssize_t(sizeof v))
            return false;
        ns[i] = v;
    }
    return true;
}

}
