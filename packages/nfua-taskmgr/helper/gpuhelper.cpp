// nfua-taskmgr-gpu: reads the NVIDIA GPUs through NVML for Task Manager (every device, in NVML's
// order, each with its PCI slot so Task Manager can match it to its DRM card).
//
// A process of its own on purpose: the driver library costs ~20 MB and a call into a hung
// driver never returns. Here both stay out of Task Manager: it asks by writing one byte to
// our stdin, we answer with one record on stdout; if we do not answer in time it kills us
// and starts a new helper. We exit when stdin closes or the parent dies.
#include "../src/gpuwire.h"
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <dlfcn.h>
#include <map>
#include <string>
#include <utility>
#include <vector>
#include <signal.h>
#include <sys/prctl.h>
#include <unistd.h>
#include <vector>

namespace {
struct NvUtil { unsigned gpu, memory; };
struct NvMem { unsigned long long total, free, used; };
struct NvProcInfo { unsigned pid; unsigned long long usedGpuMemory; unsigned gpuInstanceId, computeInstanceId; };
struct NvProcUtil { unsigned pid; unsigned long long timeStamp; unsigned smUtil, memUtil, encUtil, decUtil; };
struct NvPci { char busIdLegacy[16]; unsigned domain, bus, device, pciDeviceId, pciSubSystemId; char busId[32]; };
constexpr int NV_OK = 0, NV_NOT_FOUND = 6, NV_INSUFFICIENT = 7;

struct Api {
    int (*init)() = nullptr;
    int (*shutdown)() = nullptr;
    int (*count)(unsigned *) = nullptr;
    int (*handle)(unsigned, void **) = nullptr;
    int (*devName)(void *, char *, unsigned) = nullptr;
    int (*driverVersion)(char *, unsigned) = nullptr;
    int (*util)(void *, NvUtil *) = nullptr;
    int (*mem)(void *, NvMem *) = nullptr;
    int (*enc)(void *, unsigned *, unsigned *) = nullptr;
    int (*dec)(void *, unsigned *, unsigned *) = nullptr;
    int (*temp)(void *, int, unsigned *) = nullptr;
    int (*power)(void *, unsigned *) = nullptr;
    int (*powerLimit)(void *, unsigned *) = nullptr;
    int (*fan)(void *, unsigned *) = nullptr;
    int (*clock)(void *, int, unsigned *) = nullptr;
    int (*pcieGen)(void *, unsigned *) = nullptr;
    int (*pcieWidth)(void *, unsigned *) = nullptr;
    int (*pcieThroughput)(void *, int, unsigned *) = nullptr;
    int (*gfxProcs)(void *, unsigned *, NvProcInfo *) = nullptr;
    int (*computeProcs)(void *, unsigned *, NvProcInfo *) = nullptr;
    int (*procUtil)(void *, NvProcUtil *, unsigned *, unsigned long long) = nullptr;
    int (*pci)(void *, NvPci *) = nullptr;
} api;

// One NVML device and what is remembered between polls (costly readings are rationed per device).
struct Dev {
    void *h = nullptr;
    char name[96] = {0}, busId[32] = {0};
    unsigned long long lastProcStamp = 0;
    unsigned round = 0, procRound = 0;
    GpuWire last;
    std::map<unsigned, GpuWireProc> procs;
};
constexpr unsigned kMaxDevs = 16;
void *lib = nullptr;
std::vector<Dev> devs;
char driver[32] = {0};
time_t lastTry = 0;

bool openNvml()
{
    if (!lib) {
        // Tests: a stand-in NVML (tests/fakenvml.c) with the devices of a stand-in GPU tree.
        const char *fake = getenv("NFUA_TASKMGR_TEST") && getenv("NFUA_TASKMGR_TEST_NVML") ? getenv("NFUA_TASKMGR_TEST_NVML") : nullptr;
        lib = dlopen(fake ? fake : "libnvidia-ml.so.1", RTLD_NOW | RTLD_LOCAL);
        if (!lib)
            return false;
#define NV(field, name) api.field = reinterpret_cast<decltype(api.field)>(dlsym(lib, name))
        NV(init, "nvmlInit_v2"); NV(shutdown, "nvmlShutdown"); NV(count, "nvmlDeviceGetCount_v2");
        NV(handle, "nvmlDeviceGetHandleByIndex_v2"); NV(devName, "nvmlDeviceGetName");
        NV(driverVersion, "nvmlSystemGetDriverVersion"); NV(util, "nvmlDeviceGetUtilizationRates");
        NV(mem, "nvmlDeviceGetMemoryInfo"); NV(enc, "nvmlDeviceGetEncoderUtilization");
        NV(dec, "nvmlDeviceGetDecoderUtilization"); NV(temp, "nvmlDeviceGetTemperature");
        NV(power, "nvmlDeviceGetPowerUsage"); NV(powerLimit, "nvmlDeviceGetEnforcedPowerLimit");
        NV(fan, "nvmlDeviceGetFanSpeed"); NV(clock, "nvmlDeviceGetClockInfo");
        NV(pcieGen, "nvmlDeviceGetCurrPcieLinkGeneration"); NV(pcieWidth, "nvmlDeviceGetCurrPcieLinkWidth");
        NV(pcieThroughput, "nvmlDeviceGetPcieThroughput");
        NV(gfxProcs, "nvmlDeviceGetGraphicsRunningProcesses_v3");
        NV(computeProcs, "nvmlDeviceGetComputeRunningProcesses_v3");
        NV(procUtil, "nvmlDeviceGetProcessUtilization");
        NV(pci, "nvmlDeviceGetPciInfo_v3");
#undef NV
        if (!api.init || !api.count || !api.handle || !api.util)
            return false;
    }
    if (api.init() != NV_OK)
        return false;
    unsigned n = 0;
    devs.clear();
    if (api.count(&n) == NV_OK)
        for (unsigned i = 0; i < n && i < kMaxDevs; ++i) {
            Dev d;
            if (api.handle(i, &d.h) != NV_OK)
                continue;
            if (api.devName)
                api.devName(d.h, d.name, sizeof d.name);
            NvPci pci{};
            if (api.pci && api.pci(d.h, &pci) == NV_OK) {
                // NVML spells the domain with 8 digits ("00000000:01:00.0"); DRM with 4
                const char *dot = strrchr(pci.busId, '.');
                snprintf(d.busId, sizeof d.busId, "%04x:%02x:%02x.%c", pci.domain & 0xffff, pci.bus, pci.device,
                         dot && dot[1] ? char(tolower(dot[1])) : '0');
            }
            devs.push_back(d);
        }
    if (devs.empty()) {
        api.shutdown();
        return false;
    }
    if (api.driverVersion)
        api.driverVersion(driver, sizeof driver);
    return true;
}

// What a request byte asks for: bit 0 = the device readings (always), bit 1 = per-process use.
// Timed on a current NVIDIA card (driver 595): per-process utilisation 1.9 ms, PCIe throughput 0.8 ms
// each direction (and 20 ms of waiting), process lists 0.55 ms, fan 0.3 ms, the rest ~0.2 ms
// together. So the costly ones are not asked for at every poll.
bool poll(Dev &d, GpuWire &o, std::vector<GpuWireProc> &out, bool wantProcs)
{
    void *dev = d.h;
    unsigned &round = d.round;
    GpuWire &last = d.last;
    std::map<unsigned, GpuWireProc> &procs = d.procs;
    unsigned long long &lastProcStamp = d.lastProcStamp;
    ++round;
    NvUtil u{};
    if (api.util(dev, &u) != NV_OK)
        return false;               // GPU lost / driver reloaded: reconnect
    o.ok = 1;
    snprintf(o.name, sizeof o.name, "%s", d.name);
    snprintf(o.busId, sizeof o.busId, "%s", d.busId);
    snprintf(o.driver, sizeof o.driver, "%s", driver);
    o.util3d = float(u.gpu);
    o.copy = float(u.memory);
    NvMem m{};
    if (api.mem && api.mem(dev, &m) == NV_OK) {
        o.vramUsedKb = m.used / 1024;
        o.vramTotalKb = m.total / 1024;
    }
    unsigned v = 0, period = 0;
    if (api.enc && api.enc(dev, &v, &period) == NV_OK) o.enc = float(v);
    if (api.dec && api.dec(dev, &v, &period) == NV_OK) o.dec = float(v);
    if (api.temp && api.temp(dev, 0, &v) == NV_OK) o.tempC = float(v);
    if (api.power && api.power(dev, &v) == NV_OK) o.powerW = v / 1000.0f;
    if (api.powerLimit && api.powerLimit(dev, &v) == NV_OK) o.powerLimitW = v / 1000.0f;
    o.fanPct = last.fanPct;
    if (api.fan && (round % 4 == 1 || last.ok == 0) && api.fan(dev, &v) == NV_OK) o.fanPct = float(v);
    if (api.clock && api.clock(dev, 0, &v) == NV_OK) o.clockGfxMHz = int(v);
    if (api.clock && api.clock(dev, 2, &v) == NV_OK) o.clockMemMHz = int(v);
    o.pcieGen = last.pcieGen;
    o.pcieWidth = last.pcieWidth;
    o.pcieTxKBps = last.pcieTxKBps;
    o.pcieRxKBps = last.pcieRxKBps;
    if (round % 8 == 1 || last.ok == 0) {
        if (api.pcieGen && api.pcieGen(dev, &v) == NV_OK) o.pcieGen = int(v);
        if (api.pcieWidth && api.pcieWidth(dev, &v) == NV_OK) o.pcieWidth = int(v);
        if (api.pcieThroughput && api.pcieThroughput(dev, 0, &v) == NV_OK) o.pcieTxKBps = float(v);
        if (api.pcieThroughput && api.pcieThroughput(dev, 1, &v) == NV_OK) o.pcieRxKBps = float(v);
    }
    last = o;
    if (!wantProcs) {
        procs.clear();
        return true;
    }
    // Per process: memory from the running-process lists (every sixth time), load from the
    // utilisation samples (every third time); in between the last values stand.
    unsigned &procRound = d.procRound;
    ++procRound;
    const bool lists = procRound % 6 == 1 || procs.empty();
    const bool utils = procRound % 3 == 1;
    if (lists)
        for (auto &kv : procs)
            kv.second.vramKb = 0, kv.second.compute = 0;
    for (int pass = 0; lists && pass < 2; ++pass) {
        auto fn = pass == 0 ? api.gfxProcs : api.computeProcs;
        if (!fn)
            continue;
        static NvProcInfo list[512];
        unsigned n = 512;
        if (fn(dev, &n, list) != NV_OK)
            continue;
        for (unsigned i = 0; i < n && i < 512; ++i) {
            GpuWireProc &p = procs[list[i].pid];
            p.pid = int(list[i].pid);
            if (list[i].usedGpuMemory != ~0ULL && list[i].usedGpuMemory / 1024 > p.vramKb)
                p.vramKb = list[i].usedGpuMemory / 1024;
            if (pass == 1)
                p.compute = 1;
        }
    }
    if (api.procUtil && utils) {
        for (auto &kv : procs)
            kv.second.sm = kv.second.enc = kv.second.dec = 0;
        static NvProcUtil samples[512];
        unsigned n = 512;
        const int rc = api.procUtil(dev, samples, &n, lastProcStamp);
        if (rc == NV_OK) {
            std::map<unsigned, unsigned long long> newest;      // several samples per pid: keep the newest
            unsigned long long maxStamp = lastProcStamp;
            for (unsigned i = 0; i < n && i < 512; ++i) {
                const NvProcUtil &s = samples[i];
                if (s.timeStamp > maxStamp)
                    maxStamp = s.timeStamp;
                if (s.timeStamp < newest[s.pid])
                    continue;
                newest[s.pid] = s.timeStamp;
                GpuWireProc &p = procs[s.pid];
                p.pid = int(s.pid);
                p.sm = float(s.smUtil > 100 ? 100 : s.smUtil);
                p.enc = float(s.encUtil > 100 ? 100 : s.encUtil);
                p.dec = float(s.decUtil > 100 ? 100 : s.decUtil);
            }
            // Next time only samples from the last ~3.5 s, so idle processes drop back to 0.
            lastProcStamp = maxStamp > 3500000 ? maxStamp - 3500000 : 0;
        } else if (rc != NV_NOT_FOUND && rc != NV_INSUFFICIENT) {
            lastProcStamp = 0;
        }
    }
    for (auto it = procs.begin(); it != procs.end();) {
        if (it->second.vramKb == 0 && it->second.sm == 0 && it->second.enc == 0 && it->second.dec == 0 && lists) {
            it = procs.erase(it);                // gone from the GPU
            continue;
        }
        out.push_back(it->second);
        ++it;
    }
    o.nprocs = unsigned(out.size());
    return true;
}

bool writeAll(const void *data, size_t size)
{
    const char *p = static_cast<const char *>(data);
    while (size > 0) {
        const ssize_t n = write(STDOUT_FILENO, p, size);
        if (n <= 0)
            return false;
        p += n;
        size -= size_t(n);
    }
    return true;
}
} // namespace

int main()
{
    prctl(PR_SET_PDEATHSIG, SIGKILL);       // never outlive Task Manager
    if (getppid() == 1)
        return 0;
    signal(SIGPIPE, SIG_IGN);
    // Test hooks (never set in normal use): pretend the driver hangs / the GPU is lost once.
    const int hangMs = getenv("NFUA_TASKMGR_TEST_GPU_HANG_MS") ? atoi(getenv("NFUA_TASKMGR_TEST_GPU_HANG_MS")) : 0;
    const int hangAfter = getenv("NFUA_TASKMGR_TEST_GPU_HANG_AFTER") ? atoi(getenv("NFUA_TASKMGR_TEST_GPU_HANG_AFTER")) : 0;
    const char *hangFlag = getenv("NFUA_TASKMGR_TEST_GPU_HANG_FLAG");   // hang only while this file exists
    const bool lossOnce = getenv("NFUA_TASKMGR_TEST_GPU_LOSS") != nullptr;
    bool opened = false;
    int polls = 0;
    char byte;
    while (read(STDIN_FILENO, &byte, 1) == 1) {
        ++polls;
        if (hangMs > 0 && polls > hangAfter && (!hangFlag || access(hangFlag, F_OK) == 0))
            usleep(useconds_t(hangMs) * 1000);
        std::vector<GpuWire> ws;
        std::vector<std::vector<GpuWireProc>> procs;
        if (!opened && time(nullptr) - lastTry >= 5) {
            lastTry = time(nullptr);
            opened = openNvml();
        }
        if (opened && lossOnce && polls == 3) {
            api.shutdown();                  // as after a driver reload: the next request reconnects
            devs.clear();
            opened = false;
            lastTry = 0;
        } else if (opened) {
            ws.resize(devs.size());
            procs.resize(devs.size());
            for (size_t i = 0; i < devs.size() && opened; ++i)
                if (!poll(devs[i], ws[i], procs[i], (byte & 2) != 0)) {
                    api.shutdown();          // one device lost = the driver went away: reconnect all
                    devs.clear();
                    opened = false;
                }
        }
        if (!opened) {
            ws.assign(1, GpuWire());
            procs.assign(1, {});
        }
        bool ok = true;
        for (size_t i = 0; i < ws.size() && ok; ++i) {
            ws[i].count = unsigned(ws.size());
            ok = writeAll(&ws[i], sizeof ws[i]) && (procs[i].empty() || writeAll(procs[i].data(), procs[i].size() * sizeof(GpuWireProc)));
        }
        if (!ok)
            break;
    }
    if (opened)
        api.shutdown();
    return 0;
}
