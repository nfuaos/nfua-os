// GPUs as the kernel's DRM layer shows them: which cards exist (sysfs), the numbers non-NVIDIA
// drivers publish there (amdgpu, i915, xe, nouveau), and per-process engine use from
// /proc/<pid>/fdinfo (drm-engine-* / drm-cycles-*). Plain file reads, no root, no helper.
// Every path is taken under $NFUA_GPU_ROOT (else $NFUA_SYSROOT, unset = "/"; the rule of
// nfua_common.gpu), so tests run on stand-in trees.
// Runs on the sampler thread only.
#pragma once
#include "pmu.h"
#include <QString>
#include <cmath>
#include <dirent.h>
#include <map>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

struct DrmCard {
    int card = -1;                 // N of /sys/class/drm/cardN
    QString slot;                  // PCI slot, lower case (0000:03:00.0)
    unsigned vendor = 0, device = 0, revision = 0;   // PCI ids (the kernel's own record: wake-free)
    QString driver, name;
    bool bootVga = false;
    // device/power/runtime_status (read without waking the card; '' = no runtime PM file).
    // suspended / suspending = powered down, error = runtime PM failed (unavailable until a
    // reboot): nothing else of the device is read then (product_name, PCIe link, hwmon and the
    // driver's numbers would resume it), name / link / hwmon stay the cached ones.
    std::string power;
    bool asleep() const { return power == "suspended" || power == "suspending" || power == "error"; }
    bool powerError() const { return power == "error"; }
    bool nvidia() const { return driver == QLatin1String("nvidia"); }
    bool fdinfo() const;           // the driver reports drm-engine-* / drm-cycles-* per client
    // i915 / xe: one video engine class (decode and encode alike) plus video enhance, no split
    bool videoUnsplit() const { return driver == QLatin1String("i915") || driver == QLatin1String("xe"); }
    bool gfxIdle = false;          // i915 / xe: the actual clock reads 0 (the GPU sits in its RC6 / C6 idle state)
    // Numbers: NaN = the driver does not give it.
    float busy = NAN;              // gpu_busy_percent
    double vramUsedKb = NAN, vramTotalKb = NAN, gttUsedKb = NAN, gttTotalKb = NAN;
    float tempC = NAN, powerW = NAN, powerCapW = NAN, fanPct = NAN, gfxMHz = NAN, memMHz = NAN;
    int pcieGen = 0, pcieWidth = 0;
    // Engine totals of every readable client this round (% per class, see DrmReader::engineClass).
    float engines[7] = {0, 0, 0, 0, 0, 0, 0};
    bool clientsSeen = false;      // some client of this card was ever read
    bool enginesSeen = false;      // ... with engine counters (drm-engine-* / drm-cycles-*): engine numbers exist
    // Old i915 (fdinfo clients without engine counters): the engines come from the driver's PMU
    // (Pmu::, in the app or through the cap_perfmon helper). "" = not asked, else perf / helper / none.
    std::string pmu;
    bool pmuLive = false;          // engines[] hold the PMU's busy shares at this reading
    // System memory the clients of this card hold for it (fdinfo drm-resident-system* / -gtt, each
    // client once): the "Shared GPU memory" of a card without a GTT figure in sysfs (Intel); NaN = none.
    double clientSharedKb = NAN;
    // internal
    std::string dir, hwmon;        // .../class/drm/cardN, .../hwmon/hwmonM ('' none)
    bool metaRead = false;         // product name, hwmon folder and PCIe link were read while it was awake
    // i915 gt/gt0/throttle_reason_* / xe device/tile0/gt0/freq0/throttle/reason_*: reason -> file
    // (found once while awake; "status" = any), and what they said at the last read.
    std::vector<std::pair<std::string, std::string>> throttle;
    std::vector<std::pair<std::string, bool>> throttleNow;
    bool throttleLooked = false;
    double energyUj = -1, energyT = 0;
};

// The PMU source of one old i915 card (see Pmu::): opened in the app when the kernel allows it,
// else through the helper nfua-taskmgr-gpu-pmu, else none ("—" on the page). Closed while the window
// is closed (an open busy event keeps the driver's sampling timer running).
struct PmuSource {
    int state = 0;                         // 0 not tried, 1 perf in the app, 2 helper, -1 no source
    std::string why;                       // why there is none
    Pmu::Events ev;                        // state 1
    int pid = -1, toChild = -1, fromChild = -1;   // state 2
    std::vector<std::string> names;        // the engines, in the reading's order
    std::vector<unsigned long long> prev;
    double prevT = -1;
    bool helperSeen = false;               // the installed helper existed when it was last tried
    void close();
    // Owns the events, the pipes and the child: all ended when it goes away (map node, never moved or
    // copied: a copy would close the same descriptors and reap the same child twice).
    PmuSource() = default;
    PmuSource(const PmuSource &) = delete;
    PmuSource &operator=(const PmuSource &) = delete;
    PmuSource(PmuSource &&) = delete;
    PmuSource &operator=(PmuSource &&) = delete;
    ~PmuSource() { close(); }
};

struct DrmProcUse {
    int card = -1;                 // index into DrmReader::cards()
    float busy = 0;                // % of the busiest engine on that card
    quint8 engine = 0;             // class of that engine (1 3D ... 6 Video Processing; i915 / xe: 7 Video, 8 Video Enhance)
    quint64 vramKb = 0;            // summed over every card
    quint64 sharedKb = 0;          // system memory held for the GPU ("Shared GPU memory"), summed likewise
};

class DrmReader {
public:
    DrmReader();
    ~DrmReader() { closePmus(); }                     // no PMU helper or event outlives the reader
    DrmReader(const DrmReader &) = delete;
    DrmReader &operator=(const DrmReader &) = delete;
    // Cards (list rescanned every 10 s) and their sysfs numbers; with procs also the fdinfo of
    // every readable process (the list of DRM descriptors per process is rebuilt every 8 s).
    // hidden (the window is closed): the cards are rescanned only when the names of the
    // cardN entries change, never on the 10 s clock.
    void update(double now, bool procs, bool hidden = false);
    // Only the runtime_status of the NVIDIA GPUs (wake-free), for nvidiaAsleep(): the tray copy's
    // ticks between two readings, when NVML is asked for the tooltip's figure (displayNvidiaFirst).
    void updateNvidiaPower();
    // GPU 0 is an NVIDIA card that drives the screen (boot_vga): awake anyway, like this PC's card.
    bool displayNvidiaFirst() const { return !list.empty() && list.front().nvidia() && list.front().bootVga; }
    const std::vector<DrmCard> &cards() const { return list; }
    const std::unordered_map<int, DrmProcUse> &procUse() const { return use; }
    // NVIDIA's own driver drives a GPU (audit H-19, the rule of nfua_common.gpu.nvidia_present()):
    // proc/driver/nvidia/gpus has an entry, or a card with vendor 0x10de is bound to the driver
    // "nvidia". dev/nvidiactl alone does not count: a static device node exists on computers
    // without an NVIDIA GPU, and every NVML start there makes the kernel log an error.
    bool nvidiaPresent() const { return nvPresent; }
    // Some NVIDIA GPU sleeps (power/runtime_status suspended / suspending / error, read wake-free at
    // every update): NVML must not be asked at all then, its start and every query resume the GPU.
    bool nvidiaAsleep() const { return nvAsleep; }
    // NVIDIA GPUs of proc/driver/nvidia/gpus without a DRM card (nvidia-drm not loaded): PCI slot and
    // the runtime_status of sys/bus/pci/devices/<slot> (read at every update like a card's).
    struct NvOnly { QString slot; std::string power; bool asleep() const; bool powerError() const { return power == "error"; } };
    const std::vector<NvOnly> &nvidiaWithoutCard() const { return nvOnly; }
    bool fakeRoot() const { return root != "/"; }
    double lastScanMs = 0, lastFdScanMs = 0;           // cost of the last update / descriptor rescan
    int drmFdCount = 0;
    int cardScans = 0;                                 // full card scans so far (tests)
    int idsLookups = 0;                                // reads of the PCI id lists so far (tests)
    void windowClosed() { closePmus(); }             // the window closed: the PMU sources end at once
    const PmuSource *pmuOf(const QString &slot) const;  // the PMU source of an i915 card (nullptr = never asked)
    // The helper that may read the PMU (installed by install.py --pmu-helper; tests: $NFUA_TASKMGR_PMU_HELPER
    // with NFUA_TASKMGR_TEST=1); '' = none to use (also under a stand-in tree without the test's own).
    std::string pmuHelper() const;
    size_t absentFiles() const { return absent.size(); }   // device files found missing (tests)
    // 1 3D, 2 Video Encode, 3 Video Decode, 4 Compute, 5 Copy, 6 Video Processing
    static int engineClass(const std::string &name);
    static bool usable(unsigned vendor, const QString &driver);
private:
    void scanCards();
    void readNvOnlyPower();                            // runtime_status of the NVIDIA GPUs without a card (nvAsleep |=)
    void readCard(DrmCard &c, double now);
    void readMeta(DrmCard &c);                         // wakes a sleeping card: only when awake
    // A name for a card without product_name, from its PCI ids (wake-free): libdrm's amdgpu.ids for
    // AMD (device + revision, the names the graphics stack shows), else pci.ids; '' = none known.
    // Looked up once per id triple (the files are large), under the same root.
    QString pciName(unsigned vendor, unsigned device, unsigned revision);
    std::unordered_map<unsigned long long, QString> pciNames;
    QString nameOf(const DrmCard &c);                  // pciName, else the plain vendor name
    std::string cardNames() const;                     // "card0,card1": wake-free list check
    // Device files read through these: a missing one (ENOENT / ENOTDIR) is remembered and never
    // opened again (no polling of what a driver does not have); forgotten when another device takes the card's name.
    std::string sysText(const std::string &path, size_t limit = 4096);
    bool sysNum(const std::string &path, double &v);
    DIR *sysDir(const std::string &path);
    void forgetAbsent(const std::string &prefix);
    std::unordered_set<std::string> absent;
    void readPmu(DrmCard &c, double now);              // old i915: the engines from the PMU
    void closePmus();                                  // the window closed
    bool startPmuHelper(PmuSource &p, const std::string &slot);
    std::map<std::string, PmuSource> pmus;             // by PCI slot
    void scanFds(double now);
    void readFdinfo(double now);
    std::string root;
    std::vector<DrmCard> list;
    double cardsAt = -100;
    std::string scannedNames;                          // cardNames() of the last scan
    bool nvPresent = false, nvAsleep = false, anyFdinfo = false;
    std::vector<NvOnly> nvOnly;
    bool detail = true;                                // the window is open (update(..., hidden = false))
    // pid -> descriptors pointing at /dev/dri/*. Finding them costs a readlink per descriptor
    // (~22 ms for 15 000 descriptors here), so a process is looked at when it is new, again 4 s
    // later, then every ~30 s (spread over the ticks); in between only its fdinfo files are read.
    struct PidFds { std::vector<int> fds; double next = 0; unsigned gen = 0; };
    std::unordered_map<int, PidFds> drmFds;
    void scanPid(int pid, PidFds &p);
    struct Prev { std::map<std::string, unsigned long long> a, b; double t = 0; unsigned gen = 0; };
    std::unordered_map<std::string, Prev> prev;          // "pid/pdev/client" -> last counters
    unsigned gen = 0;
    std::unordered_map<int, DrmProcUse> use;
};
