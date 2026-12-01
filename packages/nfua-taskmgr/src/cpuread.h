// What the CPU page needs beyond /proc/stat: which logical CPUs are performance (P) and which
// efficiency (E) cores on a hybrid CPU, the clock averages per kind, the package temperature.
// Plain file reads, no root. Files that are not there are looked for once, never polled.
// Every system path is taken under $NFUA_SYSROOT (unset = "/"), so tests run on stand-in trees.
// Runs on the sampler thread (the static path helpers anywhere).
#pragma once
#include <cstdint>
#include <string>
#include <vector>

class CpuReader {
public:
    CpuReader();
    // An absolute system path ("/proc/cpuinfo") under $NFUA_SYSROOT.
    static std::string path(const char *abs);
    static bool fakeRoot();
    // Per logical CPU: 0 = not a hybrid CPU (or not listed), 1 = P core, 2 = E core. From
    // /sys/devices/cpu_core/cpus and /sys/devices/cpu_atom/cpus (the kernel's two PMU types of a
    // hybrid CPU), read once: both must list CPUs, else nothing is hybrid.
    const std::vector<char> &kinds();
    bool hybrid() { return !kinds().empty(); }
    // Clock averages from the text of /proc/cpuinfo: every logical CPU, and on a hybrid CPU the
    // P cores and the E cores apart (0 = no such kind). The average of all says little there:
    // loaded P cores at 3 GHz and idle E cores at 1 GHz average to 2 GHz, which no core runs at.
    struct Speeds {
        float all = 0, p = 0, e = 0, pMax = 0, eMax = 0, peak = 0;
        std::vector<float> perCore;   // MHz per logical CPU index (0 if absent)
    };
    Speeds speeds(const char *cpuinfo);
    // Utilization-weighted headline clock (MHz), falling back to P+E peak on hybrid CPUs or
    // all-core average on homogeneous CPUs when per-core busy deltas are unavailable or zero.
    static float headlineMhz(const Speeds &sp, const std::vector<float> &coreBusy);
    // /proc/stat parsed by logical CPU ID N (0 <= N < 4096) so sparse offline CPUs match Speeds::perCore.
    struct StatSample {
        struct Cpu { uint64_t busy = 0, kernel = 0, total = 0; bool present = false; };
        Cpu total;
        std::vector<Cpu> byId;
        std::vector<int> onlineIds;
    };
    static StatSample parseStat(const char *buf);
    static std::vector<float> busyById(const StatSample &prev, const StatSample &cur);
    // "0-7,9,11-12" (the kernel's CPU list format) -> what of each listed CPU
    static void markList(std::vector<char> &kind, const char *list, char what);
    int kindReads = 0;                                  // tests: how often the kind files were read
    // Package temperature in °C, NaN = no sensor. The sensor is chosen once (hwmon "coretemp":
    // "Package id 0"; "k10temp": Tdie, else Tctl; else the thermal zone "x86_pkg_temp"); a sensor
    // whose file stops answering is dropped, not polled again.
    float temperature();
    std::string tempSensor() { findSensor(); return sensorName; }   // "coretemp Package id 0" ('' none)
    int sensorScans = 0;                                // tests: how often the sensors were looked for
    // Thermal throttling (x86 thermal_throttle/*_throttle_count, read only). The files are looked
    // for once (cpu0 has none: nothing is ever read). state: -1 no such files, 0 not throttling,
    // 1 a count rose within the last 5 s. withCores: the per-core counts too (else the package ones).
    struct Throttle { int state = -1; unsigned long long package = 0, core = 0; };
    Throttle throttle(double now, bool withCores);
    int throttleScans = 0;                              // tests
private:
    std::vector<std::string> pkgFiles, coreFiles;
    bool throttleLooked = false;
    unsigned long long lastPkg = 0, lastCore = 0;
    double risenAt = -100;
    bool countsSeen = false;
    void findSensor();
    bool sensorLooked = false;
    std::string sensorFile, sensorName;
    std::vector<char> kind;
    bool kindsRead = false;
};
