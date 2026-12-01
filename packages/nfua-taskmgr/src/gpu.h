// NVIDIA statistics, read by a small helper process (nfua-taskmgr-gpu) that this thread talks
// to over pipes. Nothing in Task Manager ever waits on the driver: readers take the last
// published result; a helper that does not answer in time is killed and replaced.
#pragma once
#include "sampler.h"
#include <QMutex>
#include <QThread>
#include <QWaitCondition>
#include <atomic>

// What the helper said last: one GpuStats per NVML device (NVML's order, `slot` = PCI slot).
struct NvReading {
    bool present = false, alive = false;   // present = NVML answered with devices
    QString error;
    std::vector<GpuStats> devs;            // kept (present = false) while the driver is lost
};

class GpuMonitor : public QThread {
public:
    GpuMonitor();
    ~GpuMonitor() override;
    void request(bool procs = true); // ask for one fresh reading (non-blocking); procs = per-process use too
    NvReading latest(int waitMs = 0); // last published reading; alive=false while the driver hangs
    void stop();
    int helperPid() const { return child.load(); }
    int restarts() const { return restartCount.load(); }
protected:
    void run() override;
private:
    bool spawn();
    void reap(bool kill);
    bool exchange(NvReading &out, int timeoutMs, bool procs);
    QMutex mutex;
    QWaitCondition cond, published;
    qint64 pendingSince = 0;
    NvReading stats;
    bool wanted = false, wantProcs = false;
    std::atomic<bool> quit{false};
    std::atomic<int> child{0}, restartCount{0};
    int toChild = -1, fromChild = -1;
    QString helperPath;
};
