// The shared state every tab reads: the newest snapshot, the process groups built from it,
// graph histories and the helpers.
#pragma once
#include "apps.h"
#include "gpu.h"
#include "sampler.h"
#include "xwins.h"
#include <QObject>
#include <QThread>
#include <map>

// Graph history: 900 samples (15 minutes at Normal speed); a graph shows the newest 30 / 60 / 120 / 300 / 900.
struct Ring {
    enum { Capacity = 900 };
    std::vector<float> v;
    int head = 0, count = 0;
    unsigned pushes = 0;                           // total samples ever (moves the grid lines)
    explicit Ring(int n = Capacity) : v(n, 0.f) {}
    void push(float x) { v[head] = x; head = (head + 1) % int(v.size()); count = qMin(count + 1, int(v.size())); ++pushes; }
    float at(int i) const { return v[(head - count + i + 2 * int(v.size())) % int(v.size())]; }   // 0 = oldest
    float last() const { return count ? at(count - 1) : 0; }
    float maxValue(int newest) const { float m = 0; for (int i = qMax(0, count - newest); i < count; ++i) m = qMax(m, at(i)); return m; }
    int size() const { return count; }
    int capacity() const { return int(v.size()); }
};

struct GpuRings { Ring util3d, copy, enc, dec, vram, power, temp, fan, shared; };
struct PerfHistory {
    Ring cpu, cpuKernel, mem;
    std::map<QString, GpuRings> gpu;          // by page id (gpu, gpu:1 ...)
    std::vector<Ring> core, coreKernel;
    // std::map: the graphs keep pointers to these rings, which must survive later insertions
    std::map<QString, Ring> diskActive, diskRead, diskWrite, netRx, netTx;
};

class AppHistory;

class Core : public QObject {
    Q_OBJECT
public:
    Core();
    ~Core() override;
    void start();
    void shutdown();
    // What the window currently needs; hidden = slow accounting ticks only.
    void setDemand(bool visible, bool procs, bool tray = false);   // tray: keep the CPU reading live while hidden
    void setSpeed(int speed);                 // 0 high, 1 normal, 2 low, 3 paused
    int speed() const { return speedIdx; }
    int intervalMs() const;
    static constexpr int kTrayHiddenMs = 2000;   // the tray copy's reading while the window is hidden / minimised
    int tickMs() const { return tickInterval; }  // the sampler's current interval (0 = stopped)
    bool isSnapStale() const;                    // true when Paused or snapshot is older than 2 intervals (min 3 s)
    void refreshNow();

    SnapshotPtr snap;
    std::vector<Group> groups;
    QVector<WinInfo> wins;
    PerfHistory hist;
    Apps apps;
    XWins x;
    GpuMonitor gpu;
    AppHistory *history = nullptr;
    qint64 lastStallMs = 0, worstUpdateUs = 0;
    const Group *groupOfPid(int pid) const;
signals:
    void updated();                           // a new snapshot (and groups) is in place
    void speedChanged(int speed);             // update speed changed (menu or footer pill)
private:
    void onSnapshot(SnapshotPtr s);
    void apply();
    Sampler *sampler = nullptr;
    QThread thread;
    bool visible = false, wantProcs = false, trayOn = false;
    int speedIdx = 1;
    int tickInterval = 0;
};
