#include "drm.h"
#include "procctl.h"
#include <QElapsedTimer>
#include <algorithm>
#include <array>
#include <cstdlib>
#include <cerrno>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

namespace {
// Reads a small file whole ('' when missing or unreadable).
std::string readSmall(const std::string &path, size_t limit = 4096, int *err = nullptr)
{
    const int fd = ::open(path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        if (err)
            *err = errno;
        return {};
    }
    std::string out(limit, '\0');
    size_t got = 0;
    while (got < limit) {
        const ssize_t n = ::read(fd, out.data() + got, limit - got);
        if (n <= 0)
            break;
        got += size_t(n);
    }
    ::close(fd);
    out.resize(got);
    return out;
}
std::string trim(std::string s)
{
    while (!s.empty() && (s.back() == '\n' || s.back() == ' ' || s.back() == '\t'))
        s.pop_back();
    size_t i = 0;
    while (i < s.size() && (s[i] == ' ' || s[i] == '\t'))
        ++i;
    return s.substr(i);
}
std::string ueventField(const std::string &uevent, const char *key)
{
    const std::string k = std::string(key) + "=";
    size_t pos = 0;
    while (pos < uevent.size()) {
        size_t eol = uevent.find('\n', pos);
        if (eol == std::string::npos)
            eol = uevent.size();
        if (uevent.compare(pos, k.size(), k) == 0)
            return uevent.substr(pos + k.size(), eol - pos - k.size());
        pos = eol + 1;
    }
    return {};
}
std::string lower(std::string s)
{
    for (char &c : s)
        c = char(tolower(uchar(c)));
    return s;
}
bool startsWith(const std::string &s, const char *p) { return s.compare(0, strlen(p), p) == 0; }
// "1234 KiB" / "5 MiB" / "77" (bytes) -> KiB
unsigned long long memKb(const std::string &v)
{
    char *end = nullptr;
    const unsigned long long n = strtoull(v.c_str(), &end, 10);
    std::string unit = trim(end ? std::string(end) : std::string());
    if (unit == "KiB" || unit == "kB")
        return n;
    if (unit == "MiB")
        return n * 1024;
    if (unit == "GiB")
        return n * 1024 * 1024;
    return n / 1024;
}
}

bool DrmCard::fdinfo() const
{
    return driver == QLatin1String("amdgpu") || driver == QLatin1String("i915") || driver == QLatin1String("xe")
        || driver == QLatin1String("nouveau") || driver == QLatin1String("panfrost") || driver == QLatin1String("msm");
}

int DrmReader::engineClass(const std::string &name)
{
    const std::string n = lower(name);
    if (startsWith(n, "enc") || n.find("_enc") != std::string::npos || startsWith(n, "nvenc"))
        return 2;
    if (n == "video-enhance" || startsWith(n, "vecs") || startsWith(n, "vpe"))
        return 6;
    if (startsWith(n, "dec") || startsWith(n, "video") || startsWith(n, "vcs") || startsWith(n, "jpeg")
        || startsWith(n, "vcn") || startsWith(n, "uvd") || startsWith(n, "nvdec") || startsWith(n, "nvjpg"))
        return 3;
    if (startsWith(n, "compute") || startsWith(n, "ccs"))
        return 4;
    if (startsWith(n, "sdma") || startsWith(n, "copy") || startsWith(n, "bcs") || startsWith(n, "ce"))
        return 5;
    return 1;                       // gfx, render, rcs, gr, and whatever else draws
}

bool DrmReader::usable(unsigned vendor, const QString &driver)
{
    static const char *skip[] = {"simpledrm", "efidrm", "vesadrm", "virtio_gpu", "virtio-gpu", "vmwgfx", "qxl",
                                 "bochs-drm", "bochs", "cirrus", "cirrus-qemu", "vboxvideo", "hyperv_drm", "udl", "ast", "mgag200"};
    for (const char *s : skip)
        if (driver == QLatin1String(s))
            return false;
    return vendor == 0x10de || vendor == 0x1002 || vendor == 0x8086;
}

DrmReader::DrmReader()
{
    QByteArray env = qgetenv("NFUA_GPU_ROOT");
    if (env.isEmpty())
        env = qgetenv("NFUA_SYSROOT");
    root = env.isEmpty() ? std::string("/") : env.toStdString();
    if (root.back() != '/')
        root += '/';
}

// A device file that is not there (ENOENT / ENOTDIR) is noted once and never asked again: a driver
// without, say, a fan or a power reading would otherwise fail the same open every second.
std::string DrmReader::sysText(const std::string &path, size_t limit)
{
    if (absent.count(path))
        return {};
    int err = 0;
    std::string s = readSmall(path, limit, &err);
    if (err == ENOENT || err == ENOTDIR)
        absent.insert(path);
    return s;
}
bool DrmReader::sysNum(const std::string &path, double &v)
{
    const std::string s = sysText(path, 64);
    if (s.empty())
        return false;
    char *end = nullptr;
    v = strtod(s.c_str(), &end);
    return end != s.c_str();
}
DIR *DrmReader::sysDir(const std::string &path)
{
    if (absent.count(path))
        return nullptr;
    DIR *d = ::opendir(path.c_str());
    if (!d && (errno == ENOENT || errno == ENOTDIR))
        absent.insert(path);
    return d;
}
void DrmReader::forgetAbsent(const std::string &prefix)
{
    for (auto it = absent.begin(); it != absent.end();)
        it = it->compare(0, prefix.size(), prefix) == 0 ? absent.erase(it) : std::next(it);
}

namespace {
// "cardN" with digits only (not the connectors card0-HDMI-A-1, not renderD128)
bool cardEntry(const char *n)
{
    if (strncmp(n, "card", 4) != 0 || !n[4])
        return false;
    for (const char *p = n + 4; *p; ++p)
        if (*p < '0' || *p > '9')
            return false;
    return true;
}
QString fallbackName(const DrmCard &c)
{
    if (c.vendor == 0x1002)
        return QStringLiteral("AMD Radeon graphics");
    if (c.vendor == 0x8086)
        return QStringLiteral("Intel graphics");
    if (c.vendor == 0x10de)
        return c.nvidia() ? QStringLiteral("NVIDIA GPU") : QStringLiteral("NVIDIA graphics (%1)").arg(c.driver);
    return {};
}
}

namespace {
std::string hexId(unsigned v, int width)
{
    char b[16];
    snprintf(b, sizeof b, "%0*x", width, v);
    return b;
}
// Each line of a text file (no line end); stops when fn returns false.
template <class F> void eachLine(const std::string &path, F fn)
{
    FILE *f = ::fopen(path.c_str(), "re");
    if (!f)
        return;
    char *line = nullptr;
    size_t cap = 0;
    ssize_t n;
    while ((n = ::getline(&line, &cap, f)) >= 0) {
        while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r'))
            line[--n] = 0;
        if (!fn(std::string(line, size_t(n))))
            break;
    }
    ::free(line);
    ::fclose(f);
}
}

namespace {
// Intel iGPUs whose pci.ids line names only the chip ("0166  3rd Gen Core processor Graphics
// Controller"): the product name pci.ids gives a sibling id of the same graphics ("0162  IvyBridge GT2
// [HD Graphics 4000]"). Only the generations pci.ids leaves without one; later ones carry it in brackets.
const char *intelProduct(unsigned device)
{
    static const struct { unsigned short id; const char *name; } table[] = {
        {0x0102, "HD Graphics 2000"}, {0x0106, "HD Graphics"}, {0x0112, "HD Graphics 3000"},
        {0x0116, "HD Graphics 3000"}, {0x0122, "HD Graphics 3000"}, {0x0126, "HD Graphics 3000"},
        {0x0152, "HD Graphics 2500"}, {0x0156, "HD Graphics"}, {0x0162, "HD Graphics 4000"},
        {0x0166, "HD Graphics 4000"}, {0x016a, "HD Graphics P4000"},
        {0x0402, "HD Graphics"}, {0x0406, "HD Graphics"}, {0x0412, "HD Graphics 4600"}, {0x0416, "HD Graphics 4600"},
        {0x041e, "HD Graphics 4400"}, {0x0a06, "HD Graphics"}, {0x0a16, "HD Graphics 4400"}, {0x0a1e, "HD Graphics 4200"},
        {0x0a26, "HD Graphics 5000"}, {0x0a2e, "Iris Graphics 5100"}, {0x0d22, "Iris Pro Graphics 5200"},
        {0x0d26, "Iris Pro Graphics 5200"},
    };
    for (const auto &t : table)
        if (t.id == device)
            return t.name;
    return nullptr;
}
}

QString DrmReader::pciName(unsigned vendor, unsigned device, unsigned revision)
{
    if (!vendor || !device)
        return {};
    const unsigned long long key = (static_cast<unsigned long long>(vendor) << 32) | (device << 8) | (revision & 0xff);
    if (const auto it = pciNames.find(key); it != pciNames.end())
        return it->second;
    ++idsLookups;
    std::string found;
    if (vendor == 0x1002) {                      // "1506,\tC1,\tAMD Radeon 610M": device, revision, name
        const std::string dev = hexId(device, 4), rev = hexId(revision, 2);
        std::string anyRev;
        eachLine(root + "usr/share/libdrm/amdgpu.ids", [&](const std::string &line) {
            if (line.empty() || line[0] == '#')
                return true;
            const size_t a = line.find(','), b = a == std::string::npos ? a : line.find(',', a + 1);
            if (b == std::string::npos || lower(trim(line.substr(0, a))) != dev)
                return true;
            const std::string name = trim(line.substr(b + 1));
            if (lower(trim(line.substr(a + 1, b - a - 1))) == rev) {
                found = name;
                return false;
            }
            if (anyRev.empty())
                anyRev = name;
            return true;
        });
        if (found.empty())
            found = anyRev;
    }
    // pci.ids: "8086  Intel Corporation" then "\t46a6  Alder Lake-P GT2 [Iris Xe Graphics]": the part in
    // brackets is the product name, after the vendor's short name.
    for (const char *list : {"usr/share/hwdata/pci.ids", "usr/share/misc/pci.ids"}) {
        if (!found.empty())
            break;
        const std::string want = hexId(vendor, 4), wantDev = hexId(device, 4);
        bool inVendor = false;
        eachLine(root + list, [&](const std::string &line) {
            if (line.empty() || line[0] == '#')
                return true;
            if (line[0] != '\t') {
                if (inVendor)
                    return false;                // past this vendor's devices
                inVendor = line.size() > 6 && lower(line.substr(0, 4)) == want;
                return true;
            }
            if (!inVendor || line.size() <= 7 || line[1] == '\t' || lower(line.substr(1, 4)) != wantDev)
                return true;
            std::string name = trim(line.substr(6));
            const size_t lb = name.find('['), rb = name.rfind(']');
            if (lb != std::string::npos && rb != std::string::npos && rb > lb + 1)
                name = name.substr(lb + 1, rb - lb - 1);
            else if (const char *product = vendor == 0x8086 ? intelProduct(device) : nullptr)
                name = product;                  // the chip's line has no product name: the one of its siblings
            else if (name.size() > 11 && name.compare(name.size() - 11, 11, " Controller") == 0)
                name.resize(name.size() - 11);   // "... Integrated Graphics Controller" -> "... Integrated Graphics"
            const char *pre = vendor == 0x1002 ? "AMD " : vendor == 0x8086 ? "Intel " : vendor == 0x10de ? "NVIDIA " : "";
            if (*pre && !startsWith(name, pre))
                name = pre + name;
            found = name;
            return false;
        });
    }
    return pciNames[key] = QString::fromStdString(found);
}

QString DrmReader::nameOf(const DrmCard &c)
{
    const QString n = c.nvidia() ? QString() : pciName(c.vendor, c.device, c.revision);   // NVIDIA: NVML names it
    return n.isEmpty() ? fallbackName(c) : n;
}

// The names of the cardN entries, sorted: a directory listing, nothing of a device is read.
std::string DrmReader::cardNames() const
{
    std::vector<std::string> names;
    if (DIR *d = ::opendir((root + "sys/class/drm/").c_str())) {
        while (const dirent *e = ::readdir(d))
            if (cardEntry(e->d_name))
                names.push_back(e->d_name);
        ::closedir(d);
    }
    std::sort(names.begin(), names.end());
    std::string out;
    for (const std::string &n : names)
        out += n + ',';
    return out;
}

// What only an awake card can tell without being woken up: product name (amdgpu), hwmon folder,
// PCIe link ("16.0 GT/s PCIe", width "16"). The link drops with power saving, so it is read again
// at every rescan while the card is awake.
void DrmReader::readMeta(DrmCard &c)
{
    const std::string dev = c.dir + "/device/";
    const std::string product = trim(sysText(dev + "product_name", 256));
    c.name = !product.empty() ? QString::fromStdString(product) : nameOf(c);
    c.hwmon.clear();
    if (DIR *h = sysDir(dev + "hwmon")) {
        std::vector<std::string> names;
        while (const dirent *he = ::readdir(h))
            if (strncmp(he->d_name, "hwmon", 5) == 0)
                names.push_back(he->d_name);
        ::closedir(h);
        std::sort(names.begin(), names.end());
        if (!names.empty())
            c.hwmon = dev + "hwmon/" + names.front() + "/";
    }
    if (!c.throttleLooked && c.videoUnsplit()) {   // Intel: the throttle reason files, listed once
        c.throttleLooked = true;
        const bool xe = c.driver == QLatin1String("xe");
        const std::string dir = xe ? dev + "tile0/gt0/freq0/throttle/" : c.dir + "/gt/gt0/";
        const char *pre = xe ? "reason_" : "throttle_reason_";
        if (DIR *t = sysDir(dir)) {
            while (const dirent *e = ::readdir(t)) {
                const std::string n = e->d_name;
                if (n.rfind(pre, 0) == 0)
                    c.throttle.emplace_back(n.substr(strlen(pre)), dir + n);
                else if (xe && n == "status")
                    c.throttle.emplace_back("status", dir + n);
            }
            ::closedir(t);
            std::sort(c.throttle.begin(), c.throttle.end());
        }
    }
    c.pcieGen = c.pcieWidth = 0;
    double speed = 0, width = 0;
    if (sysNum(dev + "current_link_speed", speed) && sysNum(dev + "current_link_width", width) && width > 0) {
        c.pcieGen = speed >= 60 ? 6 : speed >= 30 ? 5 : speed >= 15 ? 4 : speed >= 7.5 ? 3 : speed >= 4.5 ? 2 : speed > 0 ? 1 : 0;
        c.pcieWidth = int(width);
    }
    c.metaRead = true;
}

// vendor, uevent, the driver link, boot_vga and power/runtime_status come from the kernel's own
// records of the device and never wake it; the rest (readMeta) only while the card is awake.
void DrmReader::scanCards()
{
    ++cardScans;
    std::vector<DrmCard> found;
    std::vector<std::string> names;
    const std::string base = root + "sys/class/drm/";
    if (DIR *d = ::opendir(base.c_str())) {
        while (const dirent *e = ::readdir(d)) {
            const char *n = e->d_name;
            if (!cardEntry(n))
                continue;
            names.push_back(n);
            DrmCard c;
            c.card = atoi(n + 4);
            c.dir = base + n;
            const std::string dev = c.dir + "/device/";
            c.vendor = unsigned(strtoul(readSmall(dev + "vendor", 64).c_str(), nullptr, 16));
            const std::string uevent = readSmall(dev + "uevent");
            char link[512];
            const ssize_t ln = ::readlink((dev + "driver").c_str(), link, sizeof link - 1);
            std::string drv;
            if (ln > 0) {
                link[ln] = 0;
                const char *slash = strrchr(link, '/');
                drv = slash ? slash + 1 : link;
            } else {
                drv = ueventField(uevent, "DRIVER");
            }
            c.driver = QString::fromStdString(drv);
            if (!usable(c.vendor, c.driver))
                continue;
            c.slot = QString::fromStdString(lower(ueventField(uevent, "PCI_SLOT_NAME")));
            const DrmCard *was = nullptr;
            for (const DrmCard &old : list)
                if (old.card == c.card) {
                    c.energyUj = old.energyUj;          // keep the energy counter across rescans
                    c.energyT = old.energyT;
                    c.clientsSeen = old.clientsSeen;
                    c.enginesSeen = old.enginesSeen;
                    c.pmu = old.pmu;
                    if (old.slot == c.slot && old.vendor == c.vendor && old.driver == c.driver)
                        was = &old;
                }
            if (was) {                                  // the same device: its ids cannot have changed
                c.device = was->device;
                c.revision = was->revision;
                c.bootVga = was->bootVga;
                c.throttle = was->throttle;
                c.throttleLooked = was->throttleLooked;
            } else {                                    // the kernel's record of the PCI device: wake-free
                forgetAbsent(c.dir + "/");              // another device under this name: ask its files afresh
                c.bootVga = trim(sysText(dev + "boot_vga", 16)) == "1";
                c.device = unsigned(strtoul(readSmall(dev + "device", 64).c_str(), nullptr, 16));
                c.revision = unsigned(strtoul(readSmall(dev + "revision", 64).c_str(), nullptr, 16));
            }
            c.power = trim(sysText(dev + "power/runtime_status", 32));
            if (!c.asleep()) {
                readMeta(c);
            } else if (was) {                           // asleep: what was read while it was awake
                c.name = was->name;
                c.hwmon = was->hwmon;
                c.pcieGen = was->pcieGen;
                c.pcieWidth = was->pcieWidth;
                c.metaRead = was->metaRead;
            } else {                                    // asleep since it was first seen: the PCI ids' name
                c.name = nameOf(c);
            }
            found.push_back(std::move(c));
        }
        ::closedir(d);
    }
    // GPU 0 is the card that drives the screen (boot_vga: the primary adapter is listed first),
    // then card order: a laptop whose discrete card is card0 still shows its iGPU as GPU 0.
    std::stable_sort(found.begin(), found.end(), [](const DrmCard &a, const DrmCard &b) {
        return a.bootVga != b.bootVga ? a.bootVga : a.card < b.card;
    });
    std::sort(names.begin(), names.end());
    std::string now;
    for (const std::string &n : names)
        now += n + ',';
    if (now != scannedNames)                       // cards came or went (a driver loaded): ask the NVIDIA list again
        absent.erase(root + "proc/driver/nvidia/gpus");
    scannedNames = now;
    list = std::move(found);
    // NVIDIA: the driver's own list of its GPUs (a directory listing of procfs, opens no device)
    // and the cards bound to it. Never dev/nvidiactl (audit H-19).
    std::vector<std::string> nvGpus;
    if (DIR *g = sysDir(root + "proc/driver/nvidia/gpus")) {
        while (const dirent *e = ::readdir(g))
            if (e->d_name[0] != '.')
                nvGpus.push_back(lower(e->d_name));
        ::closedir(g);
    }
    std::sort(nvGpus.begin(), nvGpus.end());
    nvPresent = !nvGpus.empty();
    anyFdinfo = false;
    for (const DrmCard &c : list) {
        nvPresent = nvPresent || (c.vendor == 0x10de && c.nvidia());
        anyFdinfo = anyFdinfo || c.fdinfo();
    }
    std::vector<NvOnly> only;
    for (const std::string &slot : nvGpus) {
        const QString s = QString::fromStdString(slot);
        if (std::none_of(list.begin(), list.end(), [&s](const DrmCard &c) { return c.nvidia() && c.slot == s; }))
            only.push_back(NvOnly{s, {}});
    }
    nvOnly = std::move(only);
}

bool DrmReader::NvOnly::asleep() const { return power == "suspended" || power == "suspending" || power == "error"; }

void DrmReader::readCard(DrmCard &c, double now)
{
    std::fill(std::begin(c.engines), std::end(c.engines), 0.f);
    const std::string dev = c.dir + "/device/";
    if (c.nvidia()) {                              // NVML has every number (asked only while no NVIDIA GPU sleeps)
        c.power = trim(sysText(dev + "power/runtime_status", 32));
        if (!c.metaRead && !c.asleep())            // first seen asleep: read the rest once it is awake
            readMeta(c);
        return;
    }
    // Asleep (or runtime PM failed): every number below would resume the card, so none is read.
    c.power = trim(sysText(dev + "power/runtime_status", 32));
    if (c.asleep()) {
        c.busy = c.tempC = c.powerW = c.powerCapW = c.fanPct = c.gfxMHz = c.memMHz = NAN;
        c.vramUsedKb = c.vramTotalKb = c.gttUsedKb = c.gttTotalKb = NAN;
        c.energyUj = -1;                           // no power rate across the sleep
        return;
    }
    if (!c.metaRead)
        readMeta(c);
    double v = 0;
    const bool amd = c.driver == QLatin1String("amdgpu") || c.driver == QLatin1String("radeon");
    if (amd) {
        c.busy = sysNum(dev + "gpu_busy_percent", v) ? float(v) : NAN;
        c.vramUsedKb = sysNum(dev + "mem_info_vram_used", v) ? v / 1024 : NAN;
        c.vramTotalKb = sysNum(dev + "mem_info_vram_total", v) ? v / 1024 : NAN;
        c.gttUsedKb = sysNum(dev + "mem_info_gtt_used", v) ? v / 1024 : NAN;
        c.gttTotalKb = sysNum(dev + "mem_info_gtt_total", v) ? v / 1024 : NAN;
    } else if (c.driver == QLatin1String("i915")) {
        // act = 0 while the GPU sits in RC6 (its idle power state): "idle", not 0 MHz
        const bool act = sysNum(c.dir + "/gt_act_freq_mhz", v);
        c.gfxIdle = act && v <= 0;
        c.gfxMHz = act || sysNum(c.dir + "/gt_cur_freq_mhz", v) ? float(v) : NAN;
    } else if (c.driver == QLatin1String("xe")) {
        const std::string f = dev + "tile0/gt0/freq0/";
        const bool act = sysNum(f + "act_freq", v);
        c.gfxIdle = act && v <= 0;
        c.gfxMHz = act || sysNum(f + "cur_freq", v) ? float(v) : NAN;
    }
    c.throttleNow.clear();
    if (detail)                                    // throttle reasons: only while the window is open
        for (const auto &[reason, file] : c.throttle) {
            double on = 0;
            c.throttleNow.emplace_back(reason, sysNum(file, on) && on > 0);
        }
    c.tempC = c.powerW = c.powerCapW = c.fanPct = NAN;
    if (amd)
        c.gfxMHz = c.memMHz = NAN;
    if (c.hwmon.empty())
        return;
    const std::string &h = c.hwmon;
    if (sysNum(h + "temp1_input", v))
        c.tempC = float(v / 1000);
    if (sysNum(h + "power1_average", v) || sysNum(h + "power1_input", v))
        c.powerW = float(v / 1e6);
    else if (sysNum(h + "energy1_input", v)) {   // i915 / xe: energy counter, power = its rate
        if (c.energyUj >= 0 && now > c.energyT && v >= c.energyUj)
            c.powerW = float((v - c.energyUj) / 1e6 / (now - c.energyT));
        c.energyUj = v;
        c.energyT = now;
    }
    if (sysNum(h + "power1_cap", v) || sysNum(h + "power1_max", v))
        c.powerCapW = v > 0 ? float(v / 1e6) : NAN;
    if (sysNum(h + "pwm1", v))
        c.fanPct = float(qBound(0.0, v / 255 * 100, 100.0));
    if (amd) {
        if (sysNum(h + "freq1_input", v))
            c.gfxMHz = float(v / 1e6);
        if (sysNum(h + "freq2_input", v))
            c.memMHz = float(v / 1e6);
    }
}

void DrmReader::scanPid(int pid, PidFds &p)
{
    p.fds.clear();
    const std::string fdDir = root + "proc/" + std::to_string(pid) + "/fd";
    const int dfd = ::open(fdDir.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dfd < 0)
        return;                                    // another user's process: not readable
    DIR *fds = ::fdopendir(dfd);
    if (!fds) {
        ::close(dfd);
        return;
    }
    char link[64];
    while (const dirent *f = ::readdir(fds)) {
        if (f->d_name[0] < '0' || f->d_name[0] > '9')
            continue;
        const ssize_t n = ::readlinkat(dfd, f->d_name, link, sizeof link - 1);
        if (n > 9 && memcmp(link, "/dev/dri/", 9) == 0)
            p.fds.push_back(atoi(f->d_name));
    }
    ::closedir(fds);
}

// Which descriptors of which process point at a DRM device (see PidFds for the schedule).
void DrmReader::scanFds(double now)
{
    QElapsedTimer t;
    t.start();
    ++gen;
    const std::string proc = root + "proc/";
    DIR *d = ::opendir(proc.c_str());
    if (!d)
        return;
    drmFdCount = 0;
    while (const dirent *e = ::readdir(d)) {
        if (e->d_name[0] < '1' || e->d_name[0] > '9')
            continue;
        const int pid = atoi(e->d_name);
        auto [it, fresh] = drmFds.try_emplace(pid);
        PidFds &p = it->second;
        p.gen = gen;
        if (fresh || now >= p.next) {
            scanPid(pid, p);
            p.next = now + (fresh ? 4.0 : 24.0 + double(pid % 13));
        }
        drmFdCount += int(p.fds.size());
    }
    ::closedir(d);
    for (auto it = drmFds.begin(); it != drmFds.end();)
        it = it->second.gen == gen ? std::next(it) : drmFds.erase(it);
    lastFdScanMs = t.nsecsElapsed() / 1e6;
}

void DrmReader::readFdinfo(double now)
{
    use.clear();
    const std::string proc = root + "proc/";
    std::unordered_set<std::string> cardClients;            // a client shared by processes counts once per card
    std::vector<double> cardShared(list.size(), NAN);
    auto addShared = [](double &to, double kb) { to = std::isnan(to) ? kb : to + kb; };
    int onlyFdinfoCard = -1, fdinfoCards = 0;
    for (size_t i = 0; i < list.size(); ++i)
        if (list[i].fdinfo()) {
            onlyFdinfoCard = int(i);
            ++fdinfoCards;
        }
    for (auto it = drmFds.begin(); it != drmFds.end(); ++it) {
        const int pid = it->first;
        std::vector<int> &fds = it->second.fds;
        if (fds.empty())
            continue;
        std::unordered_set<std::string> seen;                // several descriptors can share one client
        std::vector<std::array<float, 7>> perCard(list.size(), std::array<float, 7>{});
        std::vector<char> cardSeen(list.size(), 0);
        quint64 vram = 0, shared = 0;
        bool anyClient = false;
        for (size_t k = 0; k < fds.size();) {
            const std::string text = readSmall(proc + std::to_string(pid) + "/fdinfo/" + std::to_string(fds[k]), 8192);
            if (text.empty()) {                              // closed, or the process is gone
                fds.erase(fds.begin() + long(k));
                continue;
            }
            ++k;
            std::string pdev, client;
            std::map<std::string, unsigned long long> ns, cyc, tot, cap;
            unsigned long long resident = 0, memory = 0, sharedRes = 0, sharedTot = 0;
            bool hasResident = false, hasShared = false, hasSharedRes = false;
            size_t pos = 0;
            while (pos < text.size()) {
                size_t eol = text.find('\n', pos);
                if (eol == std::string::npos)
                    eol = text.size();
                const std::string line = text.substr(pos, eol - pos);
                pos = eol + 1;
                if (!startsWith(line, "drm-"))
                    continue;
                const size_t colon = line.find(':');
                if (colon == std::string::npos)
                    continue;
                const std::string key = line.substr(4, colon - 4), val = trim(line.substr(colon + 1));
                if (key == "pdev")
                    pdev = lower(val);
                else if (key == "client-id")
                    client = val;
                else if (startsWith(key, "engine-capacity-"))
                    cap[key.substr(16)] = strtoull(val.c_str(), nullptr, 10);
                else if (startsWith(key, "engine-"))
                    ns[key.substr(7)] = strtoull(val.c_str(), nullptr, 10);
                else if (startsWith(key, "total-cycles-"))
                    tot[key.substr(13)] = strtoull(val.c_str(), nullptr, 10);
                else if (startsWith(key, "cycles-"))
                    cyc[key.substr(7)] = strtoull(val.c_str(), nullptr, 10);
                else if (startsWith(key, "resident-vram") || startsWith(key, "resident-local")) {
                    resident += memKb(val);
                    hasResident = true;
                } else if (startsWith(key, "memory-vram") || startsWith(key, "memory-local")) {
                    memory += memKb(val);
                } else if (startsWith(key, "resident-system") || key == "resident-gtt") {
                    // system memory held for the GPU: i915 "system0", xe "system" / "gtt", amdgpu "gtt"
                    sharedRes += memKb(val);
                    hasShared = hasSharedRes = true;
                } else if (startsWith(key, "total-system") || key == "total-gtt" || key == "memory-gtt") {
                    sharedTot += memKb(val);
                    hasShared = true;
                }
            }
            if (client.empty() || !seen.insert(pdev + '/' + client).second)
                continue;
            int ci = -1;
            for (size_t c = 0; c < list.size(); ++c)
                if (!pdev.empty() && list[c].slot.toStdString() == pdev)
                    ci = int(c);
            if (ci < 0 && (pdev.empty() || fdinfoCards == 1))
                ci = fdinfoCards == 1 ? onlyFdinfoCard : -1;
            if (ci < 0)
                continue;
            anyClient = true;
            cardSeen[size_t(ci)] = 1;
            list[size_t(ci)].clientsSeen = true;
            if (!ns.empty() || !cyc.empty())          // old i915 (ring submission) has clients without them
                list[size_t(ci)].enginesSeen = true;
            vram += hasResident ? resident : memory;
            const quint64 sharedKb = hasSharedRes ? sharedRes : sharedTot;
            shared += sharedKb;
            Prev &p = prev[std::to_string(pid) + '/' + pdev + '/' + client];
            std::array<float, 7> busy{};
            const double dt = now - p.t;
            if (p.t > 0 && dt > 0.01) {
                for (const auto &[name, v] : ns) {
                    auto old = p.a.find("n:" + name);
                    if (old == p.a.end() || v < old->second)
                        continue;
                    const unsigned long long c = cap.count(name) && cap[name] > 0 ? cap[name] : 1;
                    const float pct = float(double(v - old->second) / (dt * 1e9) * 100.0 / double(c));
                    float &slot = busy[size_t(engineClass(name))];
                    slot = qMin(100.f, slot + pct);
                }
                for (const auto &[name, v] : cyc) {
                    auto old = p.a.find("c:" + name);
                    auto oldT = p.b.find(name);
                    auto nowT = tot.find(name);
                    if (old == p.a.end() || oldT == p.b.end() || nowT == tot.end() || v < old->second || nowT->second <= oldT->second)
                        continue;
                    const float pct = float(double(v - old->second) / double(nowT->second - oldT->second) * 100.0);
                    float &slot = busy[size_t(engineClass(name))];
                    slot = qMin(100.f, slot + pct);
                }
            }
            p.a.clear();
            for (const auto &[name, v] : ns)
                p.a["n:" + name] = v;
            for (const auto &[name, v] : cyc)
                p.a["c:" + name] = v;
            p.b = tot;
            p.t = now;
            p.gen = gen;
            const bool firstForCard = cardClients.insert(pdev + '/' + client).second;
            if (firstForCard && hasShared)
                addShared(cardShared[size_t(ci)], double(sharedKb));
            for (size_t e = 1; e < 7; ++e) {
                perCard[size_t(ci)][e] = qMin(100.f, perCard[size_t(ci)][e] + busy[e]);
                if (firstForCard)
                    list[size_t(ci)].engines[e] = qMin(100.f, list[size_t(ci)].engines[e] + busy[e]);
            }
        }
        if (anyClient) {
            DrmProcUse u;
            u.vramKb = vram;
            u.sharedKb = shared;
            float best = -1;
            for (size_t c = 0; c < perCard.size(); ++c)
                for (size_t e = 1; e < 7 && cardSeen[c]; ++e)
                    if (perCard[c][e] > best) {
                        best = perCard[c][e];
                        u.card = int(c);
                        u.engine = quint8(e);
                    }
            u.busy = qMax(0.f, best);
            if (u.busy <= 0)           // nothing busy: engine 3D on the card it has clients on (as NVML's lists)
                u.engine = 1;
            if (u.card >= 0 && list[size_t(u.card)].videoUnsplit())   // i915 / xe: "Video" / "Video Enhance"
                u.engine = u.engine == 3 ? 7 : u.engine == 6 ? 8 : u.engine;
            use.emplace(pid, u);
        }
    }
    for (auto p = prev.begin(); p != prev.end();)
        p = p->second.gen == gen ? std::next(p) : prev.erase(p);
    for (size_t i = 0; i < list.size(); ++i)
        list[i].clientSharedKb = cardShared[i];
}

void DrmReader::readNvOnlyPower()
{
    for (NvOnly &g : nvOnly) {                     // the PCI device's own record: wake-free as well
        g.power = trim(sysText(root + "sys/bus/pci/devices/" + g.slot.toStdString() + "/power/runtime_status", 32));
        nvAsleep = nvAsleep || g.asleep();
    }
}

void DrmReader::updateNvidiaPower()
{
    nvAsleep = false;
    for (DrmCard &c : list)
        if (c.nvidia()) {
            c.power = trim(sysText(c.dir + "/device/power/runtime_status", 32));
            nvAsleep = nvAsleep || c.asleep();
        }
    readNvOnlyPower();
}

void DrmReader::update(double now, bool procs, bool hidden)
{
    QElapsedTimer t;
    t.start();
    if (now - cardsAt >= 10) {
        cardsAt = now;
        if (!hidden || cardScans == 0 || cardNames() != scannedNames)
            scanCards();
    }
    detail = !hidden;
    nvAsleep = false;
    for (DrmCard &c : list) {
        readCard(c, now);
        nvAsleep = nvAsleep || (c.nvidia() && c.asleep());
    }
    readNvOnlyPower();
    if (procs && anyFdinfo) {
        scanFds(now);
        readFdinfo(now);
    } else if (!anyFdinfo) {
        use.clear();
        drmFds.clear();
    }
    if (hidden) {
        closePmus();
    } else {
        for (DrmCard &c : list) {
            c.pmuLive = false;
            // an i915 card whose clients have no engine counters (Ivy Bridge, Haswell): its PMU
            if (c.driver == QLatin1String("i915") && !c.asleep() && c.clientsSeen && !c.enginesSeen)
                readPmu(c, now);
        }
    }
    lastScanMs = t.nsecsElapsed() / 1e6;
}

// ---------------------------------------------------------------------------- the PMU of old i915 cards
void PmuSource::close()
{
    ev.close();
    if (toChild >= 0)
        ::close(toChild);                         // end of input: the helper leaves
    if (fromChild >= 0)
        ::close(fromChild);
    toChild = fromChild = -1;
    if (pid > 0) {
        int st = 0;
        for (int i = 0; i < 20 && ::waitpid(pid, &st, WNOHANG) == 0; ++i)
            ::usleep(5000);
        if (::waitpid(pid, &st, WNOHANG) == 0) {   // our own child, by pid
            ::kill(pid, SIGKILL);
            ::waitpid(pid, &st, 0);
        }
    }
    pid = -1;
    prev.clear();
    prevT = -1;
    if (state > 0)
        state = 0;                                // opened again when the window opens
}

void DrmReader::closePmus()
{
    for (auto &[slot, p] : pmus)
        p.close();
}

const PmuSource *DrmReader::pmuOf(const QString &slot) const
{
    const auto it = pmus.find(slot.toStdString());
    return it == pmus.end() ? nullptr : &it->second;
}

std::string DrmReader::pmuHelper() const
{
    if (qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST")) {
        const QByteArray own = qgetenv("NFUA_TASKMGR_PMU_HELPER");
        if (!own.isEmpty())
            return own.toStdString();
    }
    if (fakeRoot())                               // a stand-in tree: never the real helper (it reads the real /sys)
        return {};
    // baked in by CMake (TM_PMU_HELPER): /usr/local/libexec/nfua-taskmgr/... for the user install's --pmu-helper,
    // /usr/libexec/nfua/nfua-taskmgr-gpu-pmu for the package (its postinst gives it cap_perfmon)
    static const char *installed = TM_PMU_HELPER;
    return ::access(installed, X_OK) == 0 ? installed : std::string();
}

namespace {
// One line from the helper within MS milliseconds ('' on timeout / end).
std::string lineFrom(int fd, int ms)
{
    std::string out;
    char c;
    while (out.size() < 512) {
        pollfd p{fd, POLLIN, 0};
        if (::poll(&p, 1, ms) <= 0)
            return {};
        if (::read(fd, &c, 1) != 1)
            return {};
        if (c == '\n')
            return out;
        out += c;
    }
    return {};
}
}

bool DrmReader::startPmuHelper(PmuSource &p, const std::string &slot)
{
    const std::string path = pmuHelper();
    p.helperSeen = !path.empty();
    if (path.empty())
        return false;
    int in[2], out[2];
    if (::pipe2(in, O_CLOEXEC) != 0)
        return false;
    if (::pipe2(out, O_CLOEXEC) != 0) {
        ::close(in[0]);
        ::close(in[1]);
        return false;
    }
    const pid_t pid = ::fork();
    if (pid < 0) {
        for (int fd : {in[0], in[1], out[0], out[1]})
            ::close(fd);
        return false;
    }
    if (pid == 0) {                               // child: async-signal-safe calls only
        ::signal(SIGPIPE, SIG_DFL);               // the app ignores it; the helper gets the usual default
        ::setpriority(PRIO_PROCESS, 0, 0);
        if (Ctl::originalNoFile > 0) {
            struct rlimit rl{};
            if (::getrlimit(RLIMIT_NOFILE, &rl) == 0) {
                rl.rlim_cur = static_cast<rlim_t>(Ctl::originalNoFile);
                ::setrlimit(RLIMIT_NOFILE, &rl);
            }
        }
        ::dup2(in[0], STDIN_FILENO);
        ::dup2(out[1], STDOUT_FILENO);
        char *const argv[] = {const_cast<char *>(path.c_str()), const_cast<char *>(slot.c_str()), nullptr};
        ::execv(path.c_str(), argv);
        ::_exit(127);
    }
    ::close(in[0]);
    ::close(out[1]);
    p.pid = pid;
    p.toChild = in[1];
    p.fromChild = out[0];
    const std::string hello = lineFrom(p.fromChild, 2000);
    if (hello.rfind("ok", 0) != 0) {
        p.why = hello.rfind("no ", 0) == 0 ? "helper: " + hello.substr(3) : "the helper did not answer";
        p.close();
        return false;
    }
    p.names.clear();
    size_t pos = 2;
    while (pos < hello.size()) {
        const size_t sp = hello.find(' ', pos + 1);
        const std::string n = trim(hello.substr(pos, sp == std::string::npos ? std::string::npos : sp - pos));
        if (!n.empty())
            p.names.push_back(n);
        pos = sp == std::string::npos ? hello.size() : sp;
    }
    if (p.names.empty()) {                        // "ok" without one engine: nothing to read, so nothing kept
        p.why = "the helper opened no engine";    // (its pipes and the child itself ended here, not at the window's close)
        p.close();
        return false;
    }
    return true;
}

void DrmReader::readPmu(DrmCard &c, double now)
{
    const std::string slot = c.slot.toStdString();
    PmuSource &p = pmus[slot];
    if (p.state < 0 && !p.helperSeen && !pmuHelper().empty())
        p.state = 0;                              // the helper was installed since: try again
    if (p.state == 0) {
        p.why.clear();
        if (!fakeRoot()) {                        // in the app, when the kernel allows it (CAP_PERFMON / paranoid <= 0)
            p.ev = Pmu::open(root, slot);
            if (p.ev.ok()) {
                p.state = 1;
                p.names = p.ev.names;
            } else {
                p.why = p.ev.why;
            }
        }
        if (p.state == 0)
            p.state = startPmuHelper(p, slot) ? 2 : -1;
        if (p.state < 0 && p.why.empty())
            p.why = "no source (install.py --pmu-helper)";
        c.pmu = p.state == 1 ? "perf" : p.state == 2 ? "helper" : "none";
    }
    if (p.state <= 0)
        return;
    std::vector<unsigned long long> ns;
    bool ok = false;
    if (p.state == 1) {
        ok = Pmu::read(p.ev, ns);
    } else {
        ok = ::write(p.toChild, "r\n", 2) == 2;
        const std::string line = ok ? lineFrom(p.fromChild, 500) : std::string();
        ns.clear();
        const char *q = line.c_str();
        while (ok && *q) {
            char *end = nullptr;
            ns.push_back(strtoull(q, &end, 10));
            if (end == q)
                break;
            q = end;
            while (*q == ' ')
                ++q;
        }
        ok = ok && ns.size() == p.names.size();
    }
    // A helper that died makes this write fail with EPIPE: SIGPIPE is ignored for the whole program
    // (main), so a dead helper never takes Task Manager with it.
    if (!ok) {                                    // the source went away: none until the next start
        p.close();
        p.state = -1;
        p.why = "the PMU stopped answering";
        c.pmu = "none";
        return;
    }
    if (p.prevT >= 0 && now > p.prevT && p.prev.size() == ns.size()) {
        const double wall = (now - p.prevT) * 1e9;
        for (size_t i = 0; i < ns.size(); ++i) {
            int cls = 0;
            for (int k = 0; k < Pmu::kEngineCount; ++k)
                if (p.names[i] == Pmu::kEngines[k].name)
                    cls = Pmu::kEngines[k].cls;
            if (cls <= 0 || ns[i] < p.prev[i])
                continue;
            c.engines[cls] = qMin(100.f, c.engines[cls] + float(double(ns[i] - p.prev[i]) / wall * 100.0));
        }
        c.pmuLive = true;
    }
    p.prev = ns;
    p.prevT = now;
}
