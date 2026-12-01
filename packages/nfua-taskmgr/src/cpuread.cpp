#include "cpuread.h"
#include "util.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <dirent.h>

namespace {
std::string rootDir()
{
    const char *env = getenv("NFUA_SYSROOT");
    std::string r = env && *env ? env : "/";
    if (r.back() != '/')
        r += '/';
    return r;
}
}

CpuReader::CpuReader() = default;

std::string CpuReader::path(const char *abs)
{
    static const std::string root = rootDir();
    return root + (abs[0] == '/' ? abs + 1 : abs);
}

bool CpuReader::fakeRoot() { return path("/") != "/"; }

void CpuReader::markList(std::vector<char> &kind, const char *list, char what)
{
    const char *p = list;
    while (*p) {
        char *end = nullptr;
        const long a = strtol(p, &end, 10);
        if (end == p || a < 0)
            break;
        long b = a;
        if (*end == '-')
            b = strtol(end + 1, &end, 10);
        for (long i = a; i <= b && i < 4096; ++i) {
            if (size_t(i) >= kind.size())
                kind.resize(size_t(i) + 1, 0);
            kind[size_t(i)] = what;
        }
        p = end;
        while (*p == ',' || *p == ' ' || *p == '\n')
            ++p;
    }
}

const std::vector<char> &CpuReader::kinds()
{
    if (kindsRead)
        return kind;
    kindsRead = true;
    ++kindReads;
    char pList[512], eList[512];
    if (U::readFile(path("/sys/devices/cpu_core/cpus").c_str(), pList, sizeof pList) > 0
        && U::readFile(path("/sys/devices/cpu_atom/cpus").c_str(), eList, sizeof eList) > 0) {
        markList(kind, pList, 1);
        markList(kind, eList, 2);
        const bool both = std::find(kind.begin(), kind.end(), 1) != kind.end() && std::find(kind.begin(), kind.end(), 2) != kind.end();
        if (!both)
            kind.clear();
    }
    return kind;
}

CpuReader::Speeds CpuReader::speeds(const char *buf)
{
    const std::vector<char> &k = kinds();
    double sum = 0, sumP = 0, sumE = 0, maxP = 0, maxE = 0, maxAll = 0;
    int n = 0, nP = 0, nE = 0;
    long cpu = -1;
    Speeds s;
    // One pass over the lines: "processor : N" opens a CPU's block, its "cpu MHz : X" line follows.
    for (const char *line = buf; line && *line;) {
        const char *eol = strchr(line, '\n');
        if (strncmp(line, "processor", 9) == 0) {
            if (const char *c = strchr(line, ':'); c && (!eol || c < eol))
                cpu = strtol(c + 1, nullptr, 10);
        } else if (strncmp(line, "cpu MHz", 7) == 0) {
            if (const char *c = strchr(line, ':'); c && (!eol || c < eol)) {
                const double v = strtod(c + 1, nullptr);
                sum += v;
                if (v > maxAll)
                    maxAll = v;
                ++n;
                if (cpu >= 0 && cpu < 4096) {
                    if (size_t(cpu) >= s.perCore.size())
                        s.perCore.resize(size_t(cpu) + 1, 0.f);
                    s.perCore[size_t(cpu)] = float(v);
                }
                const char kind = cpu >= 0 && size_t(cpu) < k.size() ? k[size_t(cpu)] : 0;
                if (kind == 1) {
                    sumP += v;
                    if (v > maxP)
                        maxP = v;
                    ++nP;
                } else if (kind == 2) {
                    sumE += v;
                    if (v > maxE)
                        maxE = v;
                    ++nE;
                }
            }
        }
        line = eol ? eol + 1 : nullptr;
    }
    if (n) {
        s.all = float(sum / n);
        s.peak = float(maxAll);
    }
    if (nP && nE) {
        s.p = float(sumP / nP);
        s.e = float(sumE / nE);
        s.pMax = float(maxP);
        s.eMax = float(maxE);
    }
    return s;
}

float CpuReader::headlineMhz(const Speeds &sp, const std::vector<float> &coreBusy)
{
    const size_t n = std::min(sp.perCore.size(), coreBusy.size());
    double wSum = 0.0, wfSum = 0.0;
    for (size_t i = 0; i < n; ++i) {
        const float mhz = sp.perCore[i];
        const float w = coreBusy[i];
        if (mhz > 0.f && w > 0.f) {
            wSum += double(w);
            wfSum += double(w) * double(mhz);
        }
    }
    if (wSum > 0.0)
        return float(wfSum / wSum);
    const bool hybrid = sp.p > 0.f && sp.e > 0.f;
    if (hybrid)
        return std::max({sp.pMax, sp.eMax, sp.peak, sp.p, sp.e});
    return sp.all;
}

CpuReader::StatSample CpuReader::parseStat(const char *buf)
{
    StatSample out;
    for (const char *p = buf; p && strncmp(p, "cpu", 3) == 0;) {
        const char *eol = strchr(p, '\n');
        const char *q = nullptr;
        long id = -1;
        if (p[3] == ' ' || p[3] == '\t') {
            q = p + 3;
        } else if (p[3] >= '0' && p[3] <= '9') {
            char *end = nullptr;
            id = strtol(p + 3, &end, 10);
            if (end > p + 3 && (*end == ' ' || *end == '\t') && id >= 0 && id < 4096)
                q = end;
        }
        if (q) {
            uint64_t v[8] = {0};
            for (auto &x : v) {
                while (*q == ' ' || *q == '\t')
                    ++q;
                if (*q == '\n' || !*q)
                    break;
                char *end = nullptr;
                x = strtoull(q, &end, 10);
                if (end == q)
                    break;
                q = end;
            }
            StatSample::Cpu c;
            c.total = v[0] + v[1] + v[2] + v[3] + v[4] + v[5] + v[6] + v[7];
            c.busy = c.total - v[3] - v[4];
            c.kernel = v[2] + v[5] + v[6];
            c.present = true;
            if (id < 0) {
                out.total = c;
            } else {
                if (size_t(id) >= out.byId.size())
                    out.byId.resize(size_t(id) + 1);
                out.byId[size_t(id)] = c;
                out.onlineIds.push_back(int(id));
            }
        }
        p = eol ? eol + 1 : nullptr;
    }
    return out;
}

std::vector<float> CpuReader::busyById(const StatSample &prev, const StatSample &cur)
{
    std::vector<float> out(cur.byId.size(), 0.f);
    const size_t n = std::min(prev.byId.size(), cur.byId.size());
    for (size_t i = 0; i < n; ++i) {
        const auto &a = prev.byId[i];
        const auto &b = cur.byId[i];
        if (!a.present || !b.present || b.total <= a.total)
            continue;
        const uint64_t db = b.busy > a.busy ? b.busy - a.busy : 0;
        const uint64_t dt = b.total - a.total;
        out[i] = float(std::clamp(100.0 * double(db) / double(dt), 0.0, 100.0));
    }
    return out;
}

namespace {
std::string text(const std::string &path, size_t limit = 128)
{
    std::vector<char> b(limit + 1);
    if (U::readFile(path.c_str(), b.data(), b.size()) <= 0)
        return {};
    std::string s(b.data());
    while (!s.empty() && (s.back() == '\n' || s.back() == ' '))
        s.pop_back();
    return s;
}
std::vector<std::string> entries(const std::string &dir, const char *prefix)
{
    std::vector<std::string> out;
    if (DIR *d = ::opendir(dir.c_str())) {
        const size_t n = strlen(prefix);
        while (const dirent *e = ::readdir(d))
            if (strncmp(e->d_name, prefix, n) == 0)
                out.push_back(e->d_name);
        ::closedir(d);
    }
    std::sort(out.begin(), out.end(), [n = strlen(prefix)](const std::string &a, const std::string &b) {
        return atoi(a.c_str() + n) < atoi(b.c_str() + n);
    });
    return out;
}
}

void CpuReader::findSensor()
{
    if (sensorLooked)
        return;
    sensorLooked = true;
    ++sensorScans;
    // hwmon: the CPU driver's folder, then the label of the reading wanted (tempN_label)
    const std::string hw = path("/sys/class/hwmon/");
    std::string best, bestName;
    int rank = 0;                                   // 3 coretemp package / k10temp Tdie, 2 Tctl, 1 a package of another number
    for (const std::string &h : entries(hw, "hwmon")) {
        const std::string dir = hw + h + "/", drv = text(dir + "name");
        if (drv != "coretemp" && drv != "k10temp")
            continue;
        for (const std::string &f : entries(dir, "temp")) {
            if (f.size() < 7 || f.compare(f.size() - 6, 6, "_label") != 0)
                continue;
            const std::string label = text(dir + f), input = dir + f.substr(0, f.size() - 6) + "_input";
            int r = 0;
            if (drv == "coretemp")
                r = label == "Package id 0" ? 3 : label.rfind("Package id", 0) == 0 ? 1 : 0;
            else
                r = label == "Tdie" ? 3 : label == "Tctl" ? 2 : 0;
            if (r > rank) {
                rank = r;
                best = input;
                bestName = drv + " " + label;
            }
        }
        if (rank == 3)
            break;
    }
    if (best.empty()) {                             // no CPU hwmon driver: the package thermal zone
        const std::string tz = path("/sys/class/thermal/");
        for (const std::string &z : entries(tz, "thermal_zone"))
            if (text(tz + z + "/type") == "x86_pkg_temp") {
                best = tz + z + "/temp";
                bestName = "thermal zone x86_pkg_temp";
                break;
            }
    }
    sensorFile = best;
    sensorName = bestName;
}

float CpuReader::temperature()
{
    findSensor();
    if (sensorFile.empty())
        return NAN;
    const std::string t = text(sensorFile, 32);
    char *end = nullptr;
    const double v = strtod(t.c_str(), &end);
    if (t.empty() || end == t.c_str()) {            // the sensor went away: not looked at again
        sensorFile.clear();
        sensorName.clear();
        return NAN;
    }
    return float(v / 1000.0);
}

CpuReader::Throttle CpuReader::throttle(double now, bool withCores)
{
    Throttle t;
    if (!throttleLooked) {
        throttleLooked = true;
        ++throttleScans;
        const std::string sys = path("/sys/devices/system/cpu/");
        std::vector<std::string> pkgsSeen;
        if (!text(sys + "cpu0/thermal_throttle/core_throttle_count").empty()) {
            for (const std::string &cpu : entries(sys, "cpu")) {
                if (cpu.size() < 4 || cpu[3] < '0' || cpu[3] > '9')
                    continue;
                const std::string dir = sys + cpu + "/thermal_throttle/";
                coreFiles.push_back(dir + "core_throttle_count");
                const std::string pkg = text(sys + cpu + "/topology/physical_package_id");
                if (std::find(pkgsSeen.begin(), pkgsSeen.end(), pkg) == pkgsSeen.end()) {   // one per package
                    pkgsSeen.push_back(pkg);
                    pkgFiles.push_back(dir + "package_throttle_count");
                }
            }
        }
    }
    if (coreFiles.empty())
        return t;
    auto sum = [](const std::vector<std::string> &files) {
        unsigned long long n = 0;
        for (const std::string &f : files)
            n += strtoull(text(f, 32).c_str(), nullptr, 10);
        return n;
    };
    const unsigned long long pkg = sum(pkgFiles), core = withCores ? sum(coreFiles) : lastCore;
    if (countsSeen && (pkg > lastPkg || core > lastCore))
        risenAt = now;
    countsSeen = true;
    lastPkg = pkg;
    lastCore = core;
    t.state = now - risenAt <= 5.0 ? 1 : 0;
    t.package = pkg;
    t.core = core;
    return t;
}
