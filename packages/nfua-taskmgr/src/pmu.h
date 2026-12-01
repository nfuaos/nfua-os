// Busy time of an i915 GPU's engines from the driver's perf PMU (events <engine>-busy, nanoseconds).
// For old Intel iGPUs (Ivy Bridge / Haswell, ring submission) whose fdinfo has no per-client engine
// counters, so the card has no other utilisation source. Reading the PMU never wakes the GPU (the driver
// samples only while the GPU is awake anyway).
//
// The kernel lets a process open these system-wide events only with CAP_PERFMON (or with
// kernel.perf_event_paranoid <= 0). So: opened in the app itself when that is allowed, else through the
// optional helper nfua-taskmgr-gpu-pmu (installed by `install.py --pmu-helper` with cap_perfmon on the
// file), else there is no source and the page says "—".
//
// Used by the DRM reader (sampler thread) and by the helper (helper/pmuhelper.cpp); no Qt.
#pragma once
#include <string>
#include <vector>

namespace Pmu {

// The engines asked for, in the order the helper reports them; class as DrmReader::engineClass.
struct Engine { const char *name; int cls; };
extern const Engine kEngines[];
extern const int kEngineCount;

// A PCI slot as the kernel writes it (0000:00:02.0), lower case; anything else is refused.
bool validSlot(const std::string &slot);

// The opened events of one card. root = "/" or a stand-in tree ("sys/bus/event_source/devices/...").
struct Events {
    std::vector<int> fds;              // one per opened engine (-1 = that engine has no event)
    std::vector<std::string> names;    // engine names of the opened ones ("rcs0" ...)
    std::string why;                   // why nothing was opened ("" = opened)
    bool denied = false;               // the kernel refused (EACCES / EPERM): no permission
    bool ok() const { return why.empty(); }
    void close();
    // Owns its descriptors: closed when it goes away, never copied (a copy would close them twice);
    // a move hands them over and leaves the source empty.
    Events() = default;
    Events(const Events &) = delete;
    Events &operator=(const Events &) = delete;
    Events(Events &&o) noexcept;
    Events &operator=(Events &&o) noexcept;
    ~Events() { close(); }
};
// The PMU of the card in SLOT: "i915" (integrated) or "i915_<slot with ':' as '_'>" (newer kernels for
// discrete cards), its type, the events' config words and the CPU to open them on.
Events open(const std::string &root, const std::string &slot);
// Every opened event's busy nanoseconds, in Events::names order; false when a read failed.
bool read(const Events &e, std::vector<unsigned long long> &ns);

}
