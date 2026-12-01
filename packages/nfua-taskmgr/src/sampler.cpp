#include "sampler.h"
#include "cpuread.h"
#include "drm.h"
#include "gpu.h"
#include "netacct.h"
#include "util.h"
#include <QElapsedTimer>
#include <QTimer>
#include <dirent.h>
#include <sys/resource.h>
#include <sys/stat.h>

const ProcRec *Snapshot::find(int pid) const
{
    auto it = std::lower_bound(procs.begin(), procs.end(), pid, [](const ProcRec &p, int v) { return p.pid < v; });
    return it != procs.end() && it->pid == pid ? &*it : nullptr;
}

namespace {
struct PState {
    quint64 start = 0, cpuTicks = 0;
    double lastT = 0;
    quint64 ioR = 0, ioW = 0, sharedKb = 0, netBytes = 0;
    bool ioBusy = false;          // the last I/O reading showed traffic
    double ioT = 0;
    float cpu = 0, diskRate = 0, netRate = 0;
    uint uid = 0;
    bool kernel = false, mine = false, metaTwice = false;
    quint8 idle = 0;              // consecutive readings without any CPU time used
    int fdStat = -1, fdStatm = -1, fdIo = -1;   // kept open: one pread per reading instead of open + read + close
    unsigned gen = 0;
    int slot = 0;                 // spreads the slow reads of idle processes over ticks
    char comm[20] = {0};
    ProcRec rec;                  // last full record (reused when a tick skips this process)
};
struct DiskPrev { quint64 rs = 0, ws = 0, rt = 0, wt = 0, rio = 0, wio = 0, ticks = 0; bool ok = false; };
struct NetPrev { quint64 rx = 0, tx = 0; bool ok = false; int linkMbps = -1; };
struct NvSeen { QString name, driver; };     // what NVML said of the NVIDIA GPU in a PCI slot

double monoSec()
{
    static QElapsedTimer t = [] { QElapsedTimer e; e.start(); return e; }();
    return t.nsecsElapsed() / 1e9;
}
}

struct Sampler::State {
    int openFds = 0, fdBudget = 0;
    // Reads a /proc/<pid>/... file through a descriptor that stays open while the process
    // lives (within the descriptor budget); falls back to open-read-close.
    ssize_t readKept(int &fd, const char *path, char *buf, size_t size)
    {
        if (fd < 0 && openFds < fdBudget) {
            fd = ::openat(procFd, path, O_RDONLY | O_CLOEXEC);
            if (fd >= 0)
                ++openFds;
        }
        if (fd < 0)
            return U::readAt(procFd, path, buf, size);
        const ssize_t n = ::pread(fd, buf, size - 1, 0);
        if (n <= 0) {                           // the process is gone (ESRCH)
            ::close(fd);
            fd = -1;
            --openFds;
            return -1;
        }
        buf[n] = 0;
        return n;
    }
    void closeFds(PState &ps)
    {
        for (int *fd : {&ps.fdStat, &ps.fdStatm, &ps.fdIo})
            if (*fd >= 0) {
                ::close(*fd);
                *fd = -1;
                --openFds;
            }
    }
    int procFd = -1;
    unsigned gen = 0;
    uint myUid = ::getuid();
    double lastTick = 0, lastProcScan = 0;
    std::unordered_map<int, PState> procs;
    CpuReader::StatSample cpuPrev;
    QHash<QString, DiskPrev> diskPrev;
    QHash<QString, NetPrev> netPrev;
    QStringList diskNames;
    double diskNamesAt = -100;
    CpuReader::Speeds mhz;            // all / P cores / E cores (hybrid CPUs; cpuread.h)
    CpuReader cpu;
    NetAccounting net;
    DrmReader drm;
    // NVIDIA: name and driver version NVML gave per PCI slot, shown while NVML is not asked
    // (some NVIDIA GPU sleeps); nvGated = it was not asked at the last tick.
    QHash<QString, NvSeen> nvSeen;
    bool nvGated = false;
    // Window closed: the GPUs of the last reading (kept, marked not fresh, on the ticks that read none),
    // the hidden GPU ticks so far (NVML is asked at every second one) and the time per-process GPU use
    // was last credited (what the next reading stands for).
    std::vector<GpuStats> lastGpus;
    unsigned hiddenGpuTicks = 0;
    double lastGpuCredit = 0;
    long pageKb = sysconf(_SC_PAGESIZE) / 1024;
    std::vector<char> big = std::vector<char>(1 << 17);
};

Sampler::Sampler(GpuMonitor *g) : d(new State), gpu(g)
{
    qRegisterMetaType<SnapshotPtr>("SnapshotPtr");
    d->procFd = ::open("/proc", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    struct rlimit rl{};
    if (::getrlimit(RLIMIT_NOFILE, &rl) == 0)
        d->fdBudget = qMax(0, int(qMin<rlim_t>(rl.rlim_cur, 1 << 20)) - 400);
}
Sampler::~Sampler()
{
    for (auto &kv : d->procs)
        d->closeFds(kv.second);
    if (d->procFd >= 0)
        ::close(d->procFd);
}

void Sampler::configure(int intervalMs, bool procs, bool bg, bool vis, bool tray)
{
    background = bg;
    if (windowVisible && !vis)
        d->drm.windowClosed();                   // an open i915 busy event keeps the driver's sampling timer going
    windowVisible = vis;
    trayOn = tray;
    if (!timer) {
        timer = new QTimer(this);
        timer->setTimerType(Qt::CoarseTimer);
        connect(timer, &QTimer::timeout, this, &Sampler::tick);
    }
    wantProcs = procs;
    if (intervalMs <= 0)
        timer->stop();
    else if (!timer->isActive() || timer->interval() != intervalMs)
        timer->start(intervalMs);
}
void Sampler::sampleNow() { tick(); }

void Sampler::tick()
{
    QElapsedTimer cost;
    cost.start();
    auto snap = std::make_shared<Snapshot>();
    const double now = monoSec();
    snap->timeMs = static_cast<qint64>(now * 1000);
    snap->dt = d->lastTick > 0 ? qMax(0.05, now - d->lastTick) : 1.0;
    d->lastTick = now;
    ++d->gen;
    // Hidden (slow background ticks, one a minute): the GPU is read every second tick, by a helper
    // that is started for it and leaves again.
    const bool slowTick = timer && timer->interval() >= 20000;
    const bool scan = wantProcs || (background && now - d->lastProcScan > 59.0);
    // Window closed: the GPUs are read only on the App history tick (the once-a-minute process scan,
    // also inside the tray copy's ticks at the update speed) and at the very first tick (finds the
    // cards). In between the tray copy reads no GPU file and asks NVML nothing: a reading every
    // second keeps a laptop's discrete GPU from runtime-suspending. Except the tooltip's GPU figure
    // when GPU 0 is an NVIDIA display card (boot_vga; it drives the screen, so it is awake anyway, like
    // this PC's card): then NVIDIA's wake-free runtime_status and NVML at every tick, as before.
    const bool hidden = !windowVisible;
    const bool gpuTick = windowVisible || slowTick || scan || d->gen == 1;
    const bool trayGpu = hidden && trayOn && d->drm.displayNvidiaFirst();
    const bool nvTick = gpuTick || trayGpu;
    // Cards and their sysfs numbers every GPU tick (a few small files; nothing of a card that sleeps);
    // per-process fdinfo while the window is open or the list is read. NVIDIA cards are read by
    // the helper. Hidden: the card list is looked at again only when its cardN entries change.
    if (gpuTick)
        d->drm.update(now, windowVisible || scan, hidden);
    else if (trayGpu)
        d->drm.updateNvidiaPower();
    // NVML (its start in the helper and every query) resumes a sleeping NVIDIA GPU: while any NVIDIA
    // GPU's runtime_status says it sleeps, NVML is not asked at all (audit H-19 / H-09); the cards
    // show "Powered down" / "Unavailable" with the name NVML gave while they were awake.
    const bool nvGated = gpu && d->drm.nvidiaPresent() && d->drm.nvidiaAsleep();
    const bool haveNv = nvTick && gpu && d->drm.nvidiaPresent() && !nvGated;
    const bool woke = haveNv && d->nvGated;
    if (nvTick)
        d->nvGated = nvGated;
    const bool slowNv = hidden && !trayGpu;           // the helper is started for this request and leaves again
    const bool askGpu = haveNv && (!slowNv || d->hiddenGpuTicks++ % 2 == 0);
    if (askGpu)
        gpu->request(scan);                      // per-process GPU use only when the list is read
    readSystem(*snap, snap->dt);
    if (scan)
        scanProcs(*snap, now);
    snap->gpuLive = windowVisible || trayGpu;
    if (!nvTick) {                               // the last reading, not fresh: nothing of a GPU was touched
        snap->gpuDt = 0;
        snap->sys.gpus = d->lastGpus;
        for (GpuStats &g : snap->sys.gpus) {
            g.fresh = false;
            g.procs.clear();
        }
        snap->scanMs = cost.nsecsElapsed() / 1e6;
        emit snapshot(snap);
        return;
    }
    if (windowVisible)
        d->hiddenGpuTicks = 0;
    NvReading nv;
    if (haveNv) {
        // Only the very first reading (and the first after a sleep) is worth a (bounded) wait;
        // later ticks use what is there.
        nv = gpu->latest(slowNv ? (askGpu ? 400 : 0) : d->gen <= 2 || woke ? 40 : 8);
        if (slowNv && !askGpu)
            for (GpuStats &g : nv.devs)
                g.procs.clear();                 // no fresh per-process reading this time
    } else if (gpu) {
        nv.error = QStringLiteral("NVIDIA driver not available");
    }
    // What the per-process GPU readings stand for: a tick while the window is open; closed, the time
    // since the last credited reading (NVML's when it is asked: every second hidden GPU tick).
    const bool credit = windowVisible || (scan && (askGpu || !haveNv));
    snap->gpuDt = !credit ? 0 : windowVisible || d->lastGpuCredit <= 0 ? snap->dt : qBound(0.0, now - d->lastGpuCredit, 300.0);
    if (credit)
        d->lastGpuCredit = now;
    mergeGpus(*snap, nv, gpu != nullptr, nvGated);
    if (!gpuTick)                                // tray tooltip tick: only NVML's numbers are new
        for (GpuStats &g : snap->sys.gpus)
            g.fresh = g.fresh && g.nvml && haveNv;
    d->lastGpus = snap->sys.gpus;
    snap->scanMs = cost.nsecsElapsed() / 1e6;
    emit snapshot(snap);
}

// ---------------------------------------------------------------------------- GPUs
// One entry per usable DRM card, in card order (GPU 0, GPU 1 ...). An NVIDIA card takes the
// NVML device with its PCI slot; any other card the DRM reader's numbers. NVML devices without a
// DRM card (nvidia-drm not loaded) come last; with a stand-in tree ($NFUA_GPU_ROOT) the tree
// alone decides which cards exist.
static GpuStats fromDrm(const DrmCard &c)
{
    GpuStats g;
    g.present = g.alive = true;
    g.nvml = false;
    g.has = 0;
    g.name = c.name;
    g.driver = c.driver;
    g.slot = c.slot;
    if (c.asleep()) {                    // nothing read from a sleeping card: no numbers at all
        g.sleep = c.powerError() ? 2 : 1;
        return g;
    }
    // engine numbers exist: the driver's busy figure, clients with engine counters, or (old i915) the PMU;
    // none of them = no utilisation source: "—", never a flat 0 %
    if (!std::isnan(c.busy) || c.enginesSeen || c.pmuLive) {
        g.has |= GpuStats::HEngines;
        g.util3d = !std::isnan(c.busy) ? c.busy : qMin(100.f, c.engines[1] + c.engines[4]);
        g.copy = c.engines[5];
        if (c.videoUnsplit()) {          // one video class, no decode / encode split: Video, Video Enhance
            g.videoUnsplit = true;
            g.dec = c.engines[3];
            g.enc = c.engines[6];
        } else {
            g.enc = c.engines[2];
            g.dec = qMin(100.f, c.engines[3] + c.engines[6]);
        }
    }
    if (!std::isnan(c.vramUsedKb) && !std::isnan(c.vramTotalKb) && c.vramTotalKb > 0) {
        g.has |= GpuStats::HVram;
        g.vramUsedKb = quint64(c.vramUsedKb);
        g.vramTotalKb = quint64(c.vramTotalKb);
    }
    if (!std::isnan(c.gttUsedKb) && !std::isnan(c.gttTotalKb) && c.gttTotalKb > 0) {
        g.has |= GpuStats::HShared;
        g.sharedUsedKb = quint64(c.gttUsedKb);
        g.sharedTotalKb = quint64(c.gttTotalKb);
    } else if (!std::isnan(c.clientSharedKb)) {   // no GTT figure (Intel): what the clients hold, no total
        g.has |= GpuStats::HShared;
        g.sharedUsedKb = quint64(c.clientSharedKb);
        g.sharedTotalKb = 0;
    }
    if (!std::isnan(c.tempC)) { g.has |= GpuStats::HTemp; g.tempC = c.tempC; }
    if (!std::isnan(c.powerW)) { g.has |= GpuStats::HPower; g.powerW = c.powerW; }
    if (!std::isnan(c.powerCapW)) { g.has |= GpuStats::HPowerLimit; g.powerLimitW = c.powerCapW; }
    g.fanPct = -1;
    if (!std::isnan(c.fanPct)) { g.has |= GpuStats::HFan; g.fanPct = c.fanPct; }
    if (!std::isnan(c.gfxMHz)) { g.has |= GpuStats::HClockGfx; g.clockGfxMHz = qRound(c.gfxMHz); g.clockIdle = c.gfxIdle; }
    if (!std::isnan(c.memMHz)) { g.has |= GpuStats::HClockMem; g.clockMemMHz = qRound(c.memMHz); }
    if (c.pcieGen > 0) { g.has |= GpuStats::HPcie; g.pcieGen = c.pcieGen; g.pcieWidth = c.pcieWidth; }
    if (!c.throttle.empty()) {                    // i915 / xe throttle reasons: what limits the clock now
        g.hasThrottle = true;
        QStringList why;
        QStringList pl;
        bool any = false;
        for (const auto &[reason, on] : c.throttleNow) {
            if (!on)
                continue;
            any = true;
            if (reason.rfind("pl", 0) == 0)
                pl << QString::fromStdString(reason).toUpper();
            else if (reason == "thermal" || reason == "prochot" || reason == "ratl" || reason == "vr_thermalert") {
                if (!why.contains(QStringLiteral("temperature")))
                    why << QStringLiteral("temperature");
            } else if (reason == "vr_tdc") {
                if (!why.contains(QStringLiteral("current limit")))
                    why << QStringLiteral("current limit");
            }
        }
        if (!pl.isEmpty())
            why.prepend(QStringLiteral("power limit (%1)").arg(pl.join(QStringLiteral(", "))));
        g.throttle = !any ? QStringLiteral("No") : why.isEmpty() ? QStringLiteral("Yes") : QStringLiteral("Yes, ") + why.join(QStringLiteral(", "));
    }
    return g;
}

// An NVIDIA GPU while NVML is not asked: asleep = "Powered down" / "Unavailable" like any sleeping
// card; awake (another NVIDIA GPU sleeps) = no numbers, says why. Name / driver as NVML last gave them.
static GpuStats nvidiaUnread(const QString &slot, const QString &drmName, bool asleep, bool powerError,
                             const QHash<QString, NvSeen> &seen)
{
    GpuStats g;
    const auto it = seen.constFind(slot);
    g.slot = slot;
    g.name = it != seen.constEnd() && !it->name.isEmpty() ? it->name : drmName.isEmpty() ? QStringLiteral("NVIDIA GPU") : drmName;
    g.driver = it != seen.constEnd() && !it->driver.isEmpty() ? it->driver : QStringLiteral("nvidia");
    if (asleep) {
        g.present = g.alive = true;
        g.nvml = false;
        g.has = 0;
        g.sleep = powerError ? 2 : 1;
    } else {
        g.nvml = true;
        g.error = QStringLiteral("Not read while another NVIDIA GPU is powered down");
    }
    return g;
}

void Sampler::mergeGpus(Snapshot &snap, const NvReading &nv, bool withHelper, bool nvGated)
{
    const DrmReader &drm = d->drm;
    std::vector<GpuStats> &out = snap.sys.gpus;
    if (nv.present)
        for (const GpuStats &g : nv.devs)
            if (!g.slot.isEmpty())
                d->nvSeen[g.slot] = NvSeen{g.name, g.driver};
    std::vector<char> used(nv.devs.size(), 0);
    std::vector<int> drmToOut(drm.cards().size(), -1);
    int nvidiaCards = 0;
    for (const DrmCard &c : drm.cards())
        nvidiaCards += c.nvidia();
    for (size_t ci = 0; ci < drm.cards().size(); ++ci) {
        const DrmCard &c = drm.cards()[ci];
        if (!c.nvidia()) {
            drmToOut[ci] = int(out.size());
            out.push_back(fromDrm(c));
            continue;
        }
        if (nvGated) {
            drmToOut[ci] = int(out.size());
            out.push_back(nvidiaUnread(c.slot, c.name, c.asleep(), c.powerError(), d->nvSeen));
            continue;
        }
        int k = -1;
        for (size_t i = 0; i < nv.devs.size() && k < 0; ++i)
            if (!used[i] && !c.slot.isEmpty() && nv.devs[i].slot == c.slot)
                k = int(i);
        if (k < 0 && nvidiaCards == 1 && nv.devs.size() == 1 && !used[0])
            k = 0;                                   // slots spelled differently: the only one is the one
        GpuStats g;
        if (k >= 0) {
            g = nv.devs[size_t(k)];
            used[size_t(k)] = 1;
        } else {
            g.nvml = true;
            g.name = c.name;
            g.driver = QStringLiteral("nvidia");
            g.error = !withHelper ? QString() : nv.error.isEmpty() ? QStringLiteral("NVIDIA driver not available") : nv.error;
        }
        if (g.slot.isEmpty())
            g.slot = c.slot;
        drmToOut[ci] = int(out.size());
        out.push_back(std::move(g));
    }
    if (nvGated) {                                   // NVIDIA GPUs without a DRM card, from the driver's list
        for (const DrmReader::NvOnly &g : drm.nvidiaWithoutCard())
            out.push_back(nvidiaUnread(g.slot, QString(), g.asleep(), g.powerError(), d->nvSeen));
    } else {                                         // with a stand-in tree only those of its driver list
        const auto &only = drm.nvidiaWithoutCard();
        for (size_t i = 0; i < nv.devs.size(); ++i)
            if (!used[i] && (!drm.fakeRoot() || std::any_of(only.begin(), only.end(),
                                                             [&](const DrmReader::NvOnly &g) { return g.slot == nv.devs[i].slot; })))
                out.push_back(nv.devs[i]);
    }
    for (size_t i = 0; i < out.size(); ++i) {
        out[i].index = int(i);
        out[i].id = i == 0 ? QStringLiteral("gpu") : QStringLiteral("gpu:%1").arg(i);
    }
    if (!snap.hasProcs)
        return;
    auto rec = [&snap](int pid) -> ProcRec * {
        auto it = std::lower_bound(snap.procs.begin(), snap.procs.end(), pid, [](const ProcRec &p, int v) { return p.pid < v; });
        return it == snap.procs.end() || it->pid != pid ? nullptr : &*it;
    };
    // A process on several GPUs shows its busiest engine (and that GPU); memory is summed.
    auto credit = [](ProcRec *p, float busy, int engine, int index, quint64 vramKb, quint64 sharedKb = 0) {
        p->vramKb += vramKb;
        p->sharedGpuKb += sharedKb;
        if (engine && (p->gpuEngine == 0 || busy > p->gpu)) {
            p->gpu = busy;
            p->gpuEngine = quint8((qMin(index, 15) << 4) | engine);
        }
    };
    for (const GpuStats &g : out) {
        if (!g.nvml || !g.present || !g.alive)
            continue;
        for (const GpuProc &gp : g.procs) {
            ProcRec *p = rec(gp.pid);
            if (!p)
                continue;
            const float busy = qMax(gp.sm, qMax(gp.enc, gp.dec));
            const int engine = busy <= 0 ? (gp.vramKb ? (gp.compute ? 4 : 1) : 0)
                               : gp.enc >= gp.sm && gp.enc >= gp.dec ? 2 : gp.dec > gp.sm ? 3 : (gp.compute ? 4 : 1);
            credit(p, busy, engine, g.index, gp.vramKb);
        }
    }
    for (const auto &[pid, u] : drm.procUse()) {
        if (u.card < 0 || size_t(u.card) >= drmToOut.size() || drmToOut[size_t(u.card)] < 0)
            continue;
        if (ProcRec *p = rec(pid))
            credit(p, u.busy, u.engine, drmToOut[size_t(u.card)], u.vramKb, u.sharedKb);
    }
}

// ---------------------------------------------------------------------------- processes
static inline const char *skipField(const char *p)
{
    while (*p && *p != ' ')
        ++p;
    while (*p == ' ')
        ++p;
    return p;
}

void Sampler::scanProcs(Snapshot &s, double now)
{
    State &st = *d;
    const int procFd = st.procFd;
    if (procFd < 0)
        return;
    DIR *dir = ::fdopendir(::dup(procFd));
    if (!dir)
        return;
    ::rewinddir(dir);
    const long hz = U::clockTicks();
    const int ncpu = U::cpuCount();
    const unsigned gen = st.gen;
    const bool kernelTick = gen % 4 == 0;      // kernel threads: every fourth tick is plenty
    s.procs.reserve(st.procs.size() + 32);
    std::vector<int> myPids;
    myPids.reserve(256);
    char buf[4096], path[64];

    while (const struct dirent *e = ::readdir(dir)) {
        if (e->d_name[0] < '1' || e->d_name[0] > '9')
            continue;
        const int pid = atoi(e->d_name);
        auto found = st.procs.find(pid);
        if (found != st.procs.end()) {
            PState &known = found->second;
            // Kernel threads are read every fourth tick, processes that have been idle for a
            // while every second one (half of them each tick): the previous reading stands in.
            if ((known.kernel && !kernelTick) || (!known.kernel && known.idle >= 3 && ((gen + unsigned(pid)) & 1))) {
                known.gen = gen;
                s.procs.push_back(known.rec);
                if (known.mine && !known.kernel)
                    myPids.push_back(pid);
                continue;
            }
        }
        snprintf(path, sizeof path, "%d/stat", pid);
        if (found != st.procs.end() ? st.readKept(found->second.fdStat, path, buf, 1024) <= 0 : U::readAt(procFd, path, buf, 1024) <= 0)
            continue;
        const char *open = strchr(buf, '(');
        const char *close = strrchr(buf, ')');
        if (!open || !close || close < open)
            continue;
        // After ')': state(3) ppid(4) pgrp session tty tpgid flags(9) minflt cminflt majflt cmajflt
        // utime(14) stime(15) cutime cstime priority nice(19) threads(20) itreal starttime(22) vsize rss(24)
        const char *p = close + 2;
        const char state = *p;
        p = skipField(p);
        const int ppid = atoi(p);
        for (int i = 0; i < 5; ++i)
            p = skipField(p);
        const unsigned long flags = strtoul(p, nullptr, 10);
        for (int i = 0; i < 5; ++i)
            p = skipField(p);
        const quint64 utime = strtoull(p, nullptr, 10);
        p = skipField(p);
        const quint64 stime = strtoull(p, nullptr, 10);
        for (int i = 0; i < 4; ++i)
            p = skipField(p);
        const int nice = atoi(p);
        p = skipField(p);
        const int threads = atoi(p);
        p = skipField(p);
        p = skipField(p);
        const quint64 start = strtoull(p, nullptr, 10);
        p = skipField(p);
        p = skipField(p);
        const quint64 rssKb = strtoull(p, nullptr, 10) * st.pageKb;

        const size_t commLen = qMin<size_t>(close - open - 1, 16);
        bool fresh = false;
        if (found == st.procs.end()) {
            found = st.procs.emplace(pid, PState{}).first;
            fresh = true;
        } else if (found->second.start != start) {
            st.closeFds(found->second);
            found->second = PState{};           // the PID was reused by another process
            fresh = true;
        }
        PState &ps = found->second;
        const bool commChanged = fresh || strncmp(ps.comm, open + 1, commLen) != 0 || ps.comm[commLen] != 0;
        ProcRec &r = ps.rec;
        if (fresh) {
            ps.start = start;
            ps.kernel = (flags & 0x00200000) != 0 || pid == 2;   // PF_KTHREAD
            ps.slot = pid & 7;
            ps.cpuTicks = utime + stime;
            ps.lastT = now;
            struct stat sb{};
            if (::fstatat(procFd, e->d_name, &sb, 0) == 0)
                ps.uid = sb.st_uid;
            ps.mine = ps.uid == st.myUid;
            r.pid = pid;
            r.start = start;
            r.uid = ps.uid;
            r.kernel = ps.kernel;
            r.mine = ps.mine;
        }
        // Test hook: the test's own dummy with this name stands in for another user's (root's)
        // process, so no test ever needs root to start one (only with the test hook on).
        static const QByteArray testForeign = qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST")
            ? qgetenv("NFUA_TASKMGR_TEST_FOREIGN") : QByteArray();
        if (commChanged && !testForeign.isEmpty() && commLen == size_t(testForeign.size())
                && memcmp(open + 1, testForeign.constData(), commLen) == 0) {
            ps.uid = 0;
            ps.mine = false;
            r.uid = 0;
            r.mine = false;
        }
        // Name, command line, executable, cgroup: once per program image. A just-forked
        // process still shows its parent's image, so look a second time on the next tick.
        if (commChanged || !ps.metaTwice) {
            if (!commChanged)
                ps.metaTwice = true;
            memcpy(ps.comm, open + 1, commLen);
            ps.comm[commLen] = 0;
            r.name = QString::fromUtf8(ps.comm);
            if (!ps.kernel) {
                snprintf(path, sizeof path, "%d/cmdline", pid);
                ssize_t n = U::readAt(procFd, path, buf, sizeof buf);
                if (n > 0) {
                    while (n > 0 && buf[n - 1] == 0)
                        --n;
                    for (ssize_t i = 0; i < n; ++i)
                        if (buf[i] == 0)
                            buf[i] = ' ';
                    r.cmd = QString::fromUtf8(buf, static_cast<int>(n));
                } else {
                    r.cmd.clear();
                }
                snprintf(path, sizeof path, "%d/exe", pid);
                n = ::readlinkat(procFd, path, buf, sizeof buf - 1);
                r.exe = n > 0 ? QString::fromUtf8(buf, static_cast<int>(n)) : QString();
                snprintf(path, sizeof path, "%d/cgroup", pid);
                n = U::readAt(procFd, path, buf, sizeof buf);
                if (n > 0) {
                    const char *c = strstr(buf, "0::");
                    c = c ? c + 3 : buf;
                    const char *end = strchr(c, '\n');
                    r.cgroup = QString::fromUtf8(c, static_cast<int>(end ? end - c : strlen(c)));
                }
                // Test hook: the test's own dummies with these names stand in for processes of a
                // system unit ("NAME=/system.slice/x.scope;NAME2=..."), so no test needs root to start one.
                static const QHash<QByteArray, QString> testCgroups = [] {
                    QHash<QByteArray, QString> h;
                    if (qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST"))
                        for (const QByteArray &one : qgetenv("NFUA_TASKMGR_TEST_CGROUP").split(';'))
                            if (const int eq = one.indexOf('='); eq > 0)
                                h.insert(one.left(eq), QString::fromUtf8(one.mid(eq + 1)));
                    return h;
                }();
                if (!testCgroups.isEmpty())
                    if (auto it = testCgroups.constFind(QByteArray(ps.comm)); it != testCgroups.constEnd())
                        r.cgroup = *it;
            }
        }
        ps.gen = gen;
        r.ppid = ppid;
        r.state = state;
        r.nice = static_cast<qint8>(nice);
        r.threads = threads;
        r.rssKb = rssKb;
        const quint64 ticks = utime + stime;
        const double dt = now - ps.lastT;
        const bool active = ticks != ps.cpuTicks;
        ps.idle = active ? 0 : quint8(qMin(250, ps.idle + 1));
        if (dt > 0.01) {
            ps.cpu = static_cast<float>(qBound(0.0, double(ticks - qMin(ticks, ps.cpuTicks)) / hz / dt / ncpu * 100.0, 100.0));
            ps.cpuTicks = ticks;
            ps.lastT = now;
        }
        r.cpuTicks = ticks;
        r.cpu = ps.cpu;

        if (!ps.kernel) {
            // The shared part of the memory moves slowly: every fourth tick is enough (the
            // resident size itself is fresh from stat). I/O counters: every tick while the
            // process is doing I/O, every second tick while it only uses CPU, rarely when idle.
            const bool slotTurn = ((gen + ps.slot) & 7) == 0;
            const bool memTurn = fresh || ((gen + ps.slot) & 3) == 0;
            const bool turn = fresh || slotTurn || (active && (ps.ioBusy || ((gen + ps.slot) & 1) == 0));
            if (memTurn) {                       // private memory = resident - shared
                snprintf(path, sizeof path, "%d/statm", pid);
                if (st.readKept(ps.fdStatm, path, buf, 128) > 0) {
                    const char *q = skipField(buf);
                    q = skipField(q);
                    ps.sharedKb = strtoull(q, nullptr, 10) * st.pageKb;
                }
            }
            r.memKb = rssKb > ps.sharedKb ? rssKb - ps.sharedKb : 0;
            if (ps.mine) {
                myPids.push_back(pid);
                if (turn) {
                    snprintf(path, sizeof path, "%d/io", pid);
                    if (st.readKept(ps.fdIo, path, buf, 512) > 0) {
                        const quint64 rb = static_cast<quint64>(qMax(0LL, U::fieldValue(buf, "read_bytes")));
                        const quint64 wb = static_cast<quint64>(qMax(0LL, U::fieldValue(buf, "write_bytes")));
                        const double idt = now - ps.ioT;
                        if (ps.ioT > 0 && idt > 0.01)
                            ps.diskRate = static_cast<float>(double((rb - qMin(rb, ps.ioR)) + (wb - qMin(wb, ps.ioW))) / idt);
                        ps.ioBusy = rb != ps.ioR || wb != ps.ioW;
                        ps.ioR = rb;
                        ps.ioW = wb;
                        ps.ioT = now;
                    }
                } else if (now - ps.ioT > 2.5 * s.dt) {
                    ps.diskRate = 0;             // idle since the last look
                }
                r.ioRead = ps.ioR;
                r.ioWrite = ps.ioW;
                r.diskRate = ps.diskRate;
            }
        }
        s.procs.push_back(r);
    }
    ::closedir(dir);

    // Network: TCP byte counters per socket, matched to their owners.
    std::unordered_map<int, quint64> delta;
    st.net.update(procFd, myPids, delta);
    const double pdt = st.lastProcScan > 0 ? qMax(0.05, now - st.lastProcScan) : s.dt;
    st.lastProcScan = now;
    for (auto &kv : delta) {
        auto it = st.procs.find(kv.first);
        if (it != st.procs.end())
            it->second.netBytes += kv.second;
    }
    std::sort(s.procs.begin(), s.procs.end(), [](const ProcRec &a, const ProcRec &b) { return a.pid < b.pid; });
    for (ProcRec &r : s.procs) {
        if (!r.mine)
            continue;
        PState &ps = st.procs[r.pid];
        auto dit = delta.find(r.pid);
        ps.netRate = dit != delta.end() ? static_cast<float>(dit->second / pdt) : 0;
        ps.rec.netRate = r.netRate = ps.netRate;
        ps.rec.netBytes = r.netBytes = ps.netBytes;
    }
    for (auto it = st.procs.begin(); it != st.procs.end();) {
        if (it->second.gen != gen) {
            st.closeFds(it->second);
            it = st.procs.erase(it);
        } else {
            ++it;
        }
    }
    s.hasProcs = true;
    s.sys.processes = static_cast<int>(s.procs.size());
}

// ---------------------------------------------------------------------------- system
void Sampler::readSystem(Snapshot &s, double dt)
{
    State &st = *d;
    SysStats &y = s.sys;
    const double now0 = monoSec();
    char *buf = st.big.data();
    const size_t cap = st.big.size();

    // CPU
    std::vector<float> coreBusyById;
    if (U::readFile(CpuReader::path("/proc/stat").c_str(), buf, cap) > 0) {
        CpuReader::StatSample cur = CpuReader::parseStat(buf);
        auto pct = [](uint64_t a, uint64_t b, uint64_t ta, uint64_t tb) {
            return tb > ta ? static_cast<float>(qBound(0.0, 100.0 * double(b - qMin(a, b)) / double(tb - ta), 100.0)) : 0.f;
        };
        if (st.cpuPrev.total.present && cur.total.present) {
            y.cpu = pct(st.cpuPrev.total.busy, cur.total.busy, st.cpuPrev.total.total, cur.total.total);
            y.cpuKernel = pct(st.cpuPrev.total.kernel, cur.total.kernel, st.cpuPrev.total.total, cur.total.total);
            coreBusyById = CpuReader::busyById(st.cpuPrev, cur);
            y.core.reserve(cur.onlineIds.size());
            y.coreKernel.reserve(cur.onlineIds.size());
            for (int id : cur.onlineIds) {
                const size_t idx = size_t(id);
                y.core.push_back(idx < coreBusyById.size() ? coreBusyById[idx] : 0.f);
                const bool havePrev = idx < st.cpuPrev.byId.size() && st.cpuPrev.byId[idx].present;
                y.coreKernel.push_back(havePrev ? pct(st.cpuPrev.byId[idx].kernel, cur.byId[idx].kernel,
                                                      st.cpuPrev.byId[idx].total, cur.byId[idx].total) : 0.f);
            }
        } else {
            y.core.assign(cur.onlineIds.size(), 0.f);
            y.coreKernel = y.core;
        }
        st.cpuPrev = std::move(cur);
    }
    // Clock speed: read each tick while visible so frequency shifts show at once, else every 10th tick.
    if (windowVisible || st.gen % 10 == 1 || st.mhz.all <= 0) {
        if (U::readFile(CpuReader::path("/proc/cpuinfo").c_str(), buf, cap) > 0)
            st.mhz = st.cpu.speeds(buf);
    }
    y.mhz = st.mhz.all;
    y.mhzP = st.mhz.p;
    y.mhzE = st.mhz.e;
    y.mhzPMax = st.mhz.pMax;
    y.mhzEMax = st.mhz.eMax;
    y.mhzHeadline = CpuReader::headlineMhz(st.mhz, coreBusyById);
    y.coreKind = st.cpu.kinds();
    if (windowVisible) {                          // small files; the hidden copy (tray icon) does not need them
        y.cpuTempC = st.cpu.temperature();
        const CpuReader::Throttle th = st.cpu.throttle(monoSec(), st.gen % 5 == 1);
        y.cpuThrottle = th.state;
        y.cpuThrottleCount = th.package + th.core;
    }
    if (U::readFile("/proc/loadavg", buf, 128) > 0)
        if (const char *slash = strchr(buf, '/'))
            y.threads = atoi(slash + 1);
    if (U::readFile("/proc/sys/fs/file-nr", buf, 128) > 0)
        y.handles = strtoll(buf, nullptr, 10);
    if (U::readFile("/proc/uptime", buf, 128) > 0)
        y.uptimeSec = strtoll(buf, nullptr, 10);
    if (!wantProcs && !(background && now0 - d->lastProcScan > 59.0)) {   // cheap count: names only, nothing opened
        if (DIR *dir = ::fdopendir(::dup(st.procFd))) {
            ::rewinddir(dir);
            int n = 0;
            while (const struct dirent *e = ::readdir(dir))
                n += e->d_name[0] >= '1' && e->d_name[0] <= '9';
            ::closedir(dir);
            y.processes = n;
        }
    }

    // Memory
    if (U::readFile("/proc/meminfo", buf, cap) > 0) {
        y.memTotal = U::fieldValue(buf, "MemTotal");
        y.memFree = U::fieldValue(buf, "MemFree");
        y.memAvail = U::fieldValue(buf, "MemAvailable");
        y.buffers = U::fieldValue(buf, "Buffers");
        y.cached = U::fieldValue(buf, "Cached");
        y.sreclaim = U::fieldValue(buf, "SReclaimable");
        y.sunreclaim = U::fieldValue(buf, "SUnreclaim");
        y.dirty = U::fieldValue(buf, "Dirty");
        y.writeback = U::fieldValue(buf, "Writeback");
        y.committed = U::fieldValue(buf, "Committed_AS");
        y.commitLimit = U::fieldValue(buf, "CommitLimit");
        y.swapTotal = U::fieldValue(buf, "SwapTotal");
        y.swapFree = U::fieldValue(buf, "SwapFree");
        y.shmem = U::fieldValue(buf, "Shmem");
    }
    if (U::readFile("/sys/block/zram0/mm_stat", buf, 256) > 0) {
        const char *q = buf;
        while (*q == ' ')
            ++q;
        y.zramOrig = strtoll(q, nullptr, 10) / 1024;
        q = skipField(q);
        q = skipField(q);
        y.zramUsed = strtoll(q, nullptr, 10) / 1024;
    }

    // Disks: whole devices only
    const double now = monoSec();
    if (now - st.diskNamesAt > 10) {
        st.diskNamesAt = now;
        st.diskNames.clear();
        const QStringList names = QDir(QStringLiteral("/sys/block")).entryList(QDir::Dirs | QDir::NoDotAndDotDot, QDir::Name);
        for (const QString &n : names)
            if (!n.startsWith(QLatin1String("loop")) && !n.startsWith(QLatin1String("ram")) && !n.startsWith(QLatin1String("zram"))
                && !n.startsWith(QLatin1String("dm-")) && !n.startsWith(QLatin1String("sr")) && !n.startsWith(QLatin1String("md")))
                st.diskNames << n;
    }
    if (U::readFile("/proc/diskstats", buf, cap) > 0) {
        const char *p = buf;
        while (p && *p) {
            const char *line = p;
            p = strchr(p, '\n');
            if (p)
                ++p;
            while (*line == ' ')
                ++line;
            const char *q = skipField(skipField(line));
            const char *nameEnd = strchr(q, ' ');
            if (!nameEnd)
                continue;
            const QString dev = QString::fromLatin1(q, static_cast<int>(nameEnd - q));
            if (!st.diskNames.contains(dev))
                continue;
            quint64 f[11] = {0};
            q = skipField(q);
            for (auto &x : f) {
                x = strtoull(q, nullptr, 10);
                q = skipField(q);
            }
            // f: 0 reads 1 merged 2 sectors 3 ms | 4 writes 5 merged 6 sectors 7 ms | 8 inflight 9 io_ticks
            DiskPrev &pv = st.diskPrev[dev];
            DiskStat ds;
            ds.dev = dev;
            if (pv.ok && dt > 0) {
                ds.readBps = double(f[2] - qMin(f[2], pv.rs)) * 512 / dt;
                ds.writeBps = double(f[6] - qMin(f[6], pv.ws)) * 512 / dt;
                ds.activePct = static_cast<float>(qBound(0.0, double(f[9] - qMin(f[9], pv.ticks)) / (dt * 10.0), 100.0));
                const quint64 ios = (f[0] - qMin(f[0], pv.rio)) + (f[4] - qMin(f[4], pv.wio));
                const quint64 ms = (f[3] - qMin(f[3], pv.rt)) + (f[7] - qMin(f[7], pv.wt));
                ds.respMs = ios ? static_cast<float>(double(ms) / double(ios)) : 0;
            }
            pv = DiskPrev{f[2], f[6], f[3], f[7], f[0], f[4], f[9], true};
            y.disks.push_back(ds);
        }
    }

    // Network adapters
    static const QByteArray netDevFile = (U::netRoot() + QStringLiteral("/proc/net/dev")).toLocal8Bit();
    if (U::readFile(netDevFile.constData(), buf, cap) > 0) {
        const char *p = strchr(buf, '\n');
        p = p ? strchr(p + 1, '\n') : nullptr;
        while (p && *++p) {
            const char *line = p;
            while (*line == ' ')
                ++line;
            const char *colon = strchr(line, ':');
            p = strchr(p, '\n');
            if (!colon || (p && colon > p))
                continue;
            const QString dev = QString::fromLatin1(line, static_cast<int>(colon - line));
            if (!U::isValidNetDev(dev) || dev == QLatin1String("lo"))
                continue;
            const char *q = colon + 1;
            while (*q == ' ')
                ++q;
            const quint64 rx = strtoull(q, nullptr, 10);
            for (int i = 0; i < 8; ++i)
                q = skipField(q);
            const quint64 tx = strtoull(q, nullptr, 10);
            NetPrev &pv = st.netPrev[dev];
            NetStat ns;
            ns.dev = dev;
            if ((pv.linkMbps < 0 || st.gen % 30 == 0) && U::netShown(dev)) {
                char sp[32];
                const QByteArray speedPath = U::netSys(dev, "speed").toLocal8Bit();
                pv.linkMbps = U::readFile(speedPath.constData(), sp, sizeof sp) > 0 ? qMax(0, atoi(sp)) : 0;
            }
            ns.linkMbps = qMax(0, pv.linkMbps);
            ns.rxTotal = rx;
            ns.txTotal = tx;
            if (pv.ok && dt > 0) {
                ns.rxBps = double(rx - qMin(rx, pv.rx)) / dt;
                ns.txBps = double(tx - qMin(tx, pv.tx)) / dt;
            }
            pv.rx = rx;
            pv.tx = tx;
            pv.ok = true;
            y.nets.push_back(ns);
        }
    }
}
