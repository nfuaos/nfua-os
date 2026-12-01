// Data collection. Everything here runs on the sampler thread; the window only ever
// receives finished, immutable snapshots, so a slow /proc never stalls the GUI.
#pragma once
#include <QObject>
#include <QString>
#include <QVector>
#include <cmath>
#include <memory>
#include <vector>
#include <unordered_map>

struct ProcRec {
    int pid = 0, ppid = 0;
    uint uid = 0;
    quint64 start = 0;            // start time in clock ticks since boot (identity with pid)
    char state = 'S';
    qint8 nice = 0;
    bool kernel = false;
    bool mine = false;            // owned by the user running Task Manager
    int threads = 0;
    quint64 cpuTicks = 0;         // utime + stime
    float cpu = 0;                // % of the whole machine (all cores = 100)
    quint64 rssKb = 0, memKb = 0; // memKb = private (resident - shared)
    quint64 ioRead = 0, ioWrite = 0;
    float diskRate = 0;           // bytes/s read + written
    quint64 netBytes = 0;         // TCP bytes sent + received, accounted so far
    float netRate = 0;            // bytes/s
    float gpu = 0;                // % of the GPU (its busiest engine)
    quint8 gpuEngine = 0;         // low 4 bits: 0 none, 1 3D, 2 Video Encode, 3 Video Decode, 4 Compute,
                                  // 5 Copy, 6 Video Processing; high 4 bits: which GPU (N of "GPU N")
    quint64 vramKb = 0;
    quint64 sharedGpuKb = 0;      // system memory held for a GPU (fdinfo; "Shared GPU memory")
    QString name;                 // comm
    QString cmd;                  // command line (spaces between arguments)
    QString exe;                  // executable path ('' when not readable)
    QString cgroup;
};

struct DiskStat {
    QString dev;                  // nvme0n1, sda
    float activePct = 0, respMs = 0;
    double readBps = 0, writeBps = 0;
};
struct NetStat {
    QString dev;
    double rxBps = 0, txBps = 0;
    quint64 rxTotal = 0, txTotal = 0;
    int linkMbps = 0;             // negotiated link speed, 0 = unknown
};
struct GpuProc { int pid; float sm, enc, dec; quint64 vramKb; bool compute; };
// One GPU. NVIDIA cards: NVML through the helper (every number); other drivers: sysfs / fdinfo
// (DrmReader), with `has` telling which numbers the driver gives (the rest is shown as "—").
struct GpuStats {
    enum Has : unsigned { HEngines = 1, HVram = 2, HShared = 4, HTemp = 8, HPower = 16, HPowerLimit = 32, HFan = 64,
                          HClockGfx = 128, HClockMem = 256, HPcie = 512, HPcieTraffic = 1024, HAll = 2047 };
    bool present = false, alive = false;   // alive = the helper thread delivered fresh data
    bool nvml = false;                     // numbers from NVML (the helper); false = DRM reader
    int index = 0;                         // N of "GPU N"
    int sleep = 0;                         // DRM card: 1 powered down (runtime suspended), 2 unavailable (runtime PM error)
    bool videoUnsplit = false;             // i915 / xe: dec = "Video" (one class for decode and encode), enc = "Video Enhance"
    bool clockIdle = false;                // i915 / xe: the graphics clock reads 0 = idle (RC6)
    bool hasThrottle = false;              // i915 / xe throttle reasons exist (read only)
    QString throttle;                      // "No", "Yes, power limit (PL4)", "Yes, temperature" ...
    unsigned has = HAll;
    QString id = QStringLiteral("gpu");    // Performance page: "gpu" for GPU 0, "gpu:N" for the others
    QString slot;                          // PCI slot 0000:01:00.0 ('' unknown)
    QString name, driver, error;
    float util3d = 0, copy = 0, enc = 0, dec = 0;
    quint64 vramUsedKb = 0, vramTotalKb = 0;
    float tempC = 0, powerW = 0, powerLimitW = 0, fanPct = -1;
    int clockGfxMHz = 0, clockMemMHz = 0;
    int pcieGen = 0, pcieWidth = 0;
    float pcieRxKBps = 0, pcieTxKBps = 0;
    quint64 sharedUsedKb = 0, sharedTotalKb = 0;   // GTT (amdgpu)
    qint64 stampMs = 0;
    bool fresh = true;                     // read at this tick (false: the numbers of the last reading, kept while
                                           // the window is closed; the graphs get no sample from it)
    std::vector<GpuProc> procs;
};
struct SysStats {
    float cpu = 0, cpuKernel = 0;
    std::vector<float> core, coreKernel;
    float mhz = 0;                 // average of every logical CPU
    float mhzHeadline = 0;         // utilization-weighted headline clock (fallback: P+E peak on hybrid, average otherwise)
    float mhzP = 0, mhzE = 0, mhzPMax = 0, mhzEMax = 0;   // hybrid CPUs (P + E cores): averages + peaks; 0 = not hybrid
    std::vector<char> coreKind;    // hybrid CPUs: per logical CPU 1 = P core, 2 = E core; empty = not hybrid
    float cpuTempC = NAN;          // package temperature (read while the window is open); NaN = none
    int cpuThrottle = -1;          // thermal throttling: -1 not reported (or hidden), 0 no, 1 now (last 5 s)
    quint64 cpuThrottleCount = 0;  // package + core throttle events since boot
    int processes = 0, threads = 0;
    qint64 handles = 0;
    qint64 uptimeSec = 0;
    // kB, straight from /proc/meminfo
    qint64 memTotal = 0, memFree = 0, memAvail = 0, buffers = 0, cached = 0, sreclaim = 0, sunreclaim = 0,
           dirty = 0, writeback = 0, committed = 0, commitLimit = 0, swapTotal = 0, swapFree = 0, shmem = 0,
           zramOrig = 0, zramUsed = 0;
    std::vector<DiskStat> disks;
    std::vector<NetStat> nets;
    std::vector<GpuStats> gpus;   // GPU 0, GPU 1 ... (empty: no usable GPU)
    const GpuStats *firstGpu() const { return gpus.empty() ? nullptr : &gpus.front(); }
};

struct Snapshot {
    qint64 timeMs = 0;            // monotonic
    double dt = 1;                // seconds since the previous snapshot
    double gpuDt = 1;             // seconds the per-process GPU readings stand for (0 = none this time)
    bool gpuLive = true;          // GPU 0's figure is read at every tick: the window is open, or the tray
                                  // copy reads it for its tooltip (GPU 0 = an NVIDIA display card)
    bool hasProcs = false;
    std::vector<ProcRec> procs;   // sorted by pid
    SysStats sys;
    double scanMs = 0;            // cost of producing it
    const ProcRec *find(int pid) const;
};
using SnapshotPtr = std::shared_ptr<const Snapshot>;
Q_DECLARE_METATYPE(SnapshotPtr)

class QTimer;
class GpuMonitor;
class NetAccounting;
struct NvReading;

class Sampler : public QObject {
    Q_OBJECT
public:
    explicit Sampler(GpuMonitor *gpu);
    ~Sampler() override;
public slots:
    // intervalMs <= 0 pauses. wantProcs = full process list each tick; background = when the
    // list is not wanted, still scan it once a minute (App history accounting). windowVisible =
    // the window is open (what only the Performance page shows, e.g. temperatures, is read then).
    // tray = the tray icon is on (a hidden copy then ticks at the update speed for the CPU figures).
    void configure(int intervalMs, bool wantProcs, bool background, bool windowVisible = true, bool tray = false);
    void sampleNow();
signals:
    void snapshot(SnapshotPtr snap);
private:
    struct State;
    void tick();
    void scanProcs(Snapshot &s, double now);
    void readSystem(Snapshot &s, double dt);
    void mergeGpus(Snapshot &s, const NvReading &nv, bool withHelper, bool nvGated);
    std::unique_ptr<State> d;
    QTimer *timer = nullptr;
    GpuMonitor *gpu;
    bool wantProcs = false, background = false, windowVisible = true, trayOn = false;
};
