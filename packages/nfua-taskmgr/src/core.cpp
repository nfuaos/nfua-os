#include "core.h"
#include "history.h"
#include "util.h"
#include <QElapsedTimer>

Core::Core()
{
    history = new AppHistory;
    speedIdx = qBound(0, U::cfg().num(QStringLiteral("updateSpeed"), 1), 3);
}
Core::~Core() { delete history; }

void Core::start()
{
    sampler = new Sampler(&gpu);
    sampler->moveToThread(&thread);
    connect(&thread, &QThread::finished, sampler, &QObject::deleteLater);
    connect(sampler, &Sampler::snapshot, this, &Core::onSnapshot, Qt::QueuedConnection);
    thread.setObjectName(QStringLiteral("sampler"));
    thread.start();
    gpu.start();
    apps.loadAsync();
    connect(&apps, &Apps::changed, this, [this] {
        if (snap && snap->hasProcs) {
            groups = apps.buildGroups(*snap, wins);
            emit updated();
        }
    });
}

void Core::shutdown()
{
    history->save();
    thread.quit();
    thread.wait(1500);
    sampler = nullptr;
    gpu.stop();
}

bool Core::isSnapStale() const
{
    if (!snap || speedIdx == 3)
        return true;
    const qint64 maxAge = qMax<qint64>(3000, qint64(intervalMs()) * 2);
    return (U::monoMs() - snap->timeMs) > maxAge;
}

int Core::intervalMs() const
{
    static const int ms[] = {500, 1000, 4000, 0};
    return ms[speedIdx];
}

void Core::setSpeed(int s)
{
    const int next = qBound(0, s, 3);
    const bool changed = next != speedIdx;
    speedIdx = next;
    U::cfg().set(QStringLiteral("updateSpeed"), speedIdx);
    setDemand(visible, wantProcs, trayOn);
    if (changed)
        emit speedChanged(speedIdx);
}

void Core::setDemand(bool vis, bool procs, bool tray)
{
    trayOn = tray;
    const bool wasVisible = visible;
    visible = vis;
    wantProcs = procs;
    int interval = intervalMs();
    bool p = procs;
    const bool keep = U::cfg().flag(QStringLiteral("appHistory"), true);
    if (!vis) {
        // Hidden: nothing but a slow tick for the App history accounting (or nothing at all).
        interval = keep ? 60000 : 0;
        p = keep;
        // The tray graph needs the (cheap) system reading, but not every second while nobody looks at
        // the window: one reading every kTrayHiddenMs (each bar is the average since the last one, so
        // no load is missed); showing the window reads at once and goes back to the update speed.
        if (tray && intervalMs() > 0) {
            interval = qMax(intervalMs(), kTrayHiddenMs);
            p = false;
        }
    }
    tickInterval = interval;
    if (sampler)
        QMetaObject::invokeMethod(sampler, [s = sampler, interval, p, keep, vis, tray] { s->configure(interval, p, keep, vis, tray); }, Qt::QueuedConnection);
    if (vis && (!wasVisible || procs))
        refreshNow();
}

void Core::refreshNow()
{
    if (sampler)
        QMetaObject::invokeMethod(sampler, &Sampler::sampleNow, Qt::QueuedConnection);
}

const Group *Core::groupOfPid(int pid) const
{
    if (!snap)
        return nullptr;
    for (const Group &g : groups)
        for (int i : g.procs)
            if (snap->procs[i].pid == pid)
                return &g;
    return nullptr;
}

void Core::onSnapshot(SnapshotPtr s)
{
    QElapsedTimer t;
    t.start();
    // A snapshot without the process list must not wipe the list the tabs still show.
    const bool keepProcs = !s->hasProcs && snap && snap->hasProcs;
    if (keepProcs) {
        auto merged = std::make_shared<Snapshot>(*s);
        merged->procs = snap->procs;
        merged->hasProcs = true;
        merged->sys.processes = s->sys.processes;
        s = merged;
    }
    const bool freshProcs = !keepProcs && s->hasProcs;
    snap = s;
    const SysStats &y = s->sys;
    hist.cpu.push(y.cpu);
    hist.cpuKernel.push(y.cpuKernel);
    hist.mem.push(y.memTotal > 0 ? float(100.0 * (y.memTotal - y.memAvail) / y.memTotal) : 0);
    if (hist.core.size() != y.core.size()) {
        hist.core.assign(y.core.size(), Ring());
        hist.coreKernel.assign(y.core.size(), Ring());
    }
    for (size_t i = 0; i < y.core.size(); ++i) {
        hist.core[i].push(y.core[i]);
        hist.coreKernel[i].push(y.coreKernel[i]);
    }
    for (const DiskStat &d : y.disks) {
        hist.diskActive[d.dev].push(d.activePct);
        hist.diskRead[d.dev].push(float(d.readBps));
        hist.diskWrite[d.dev].push(float(d.writeBps));
    }
    for (const NetStat &n : y.nets) {
        hist.netRx[n.dev].push(float(n.rxBps));
        hist.netTx[n.dev].push(float(n.txBps));
    }
    for (const GpuStats &g : y.gpus) {
        if (!g.present || !g.fresh)              // not read at this tick (window closed): no sample
            continue;
        GpuRings &r = hist.gpu[g.id];
        r.util3d.push(g.util3d);
        r.copy.push(g.copy);
        r.enc.push(g.enc);
        r.dec.push(g.dec);
        r.vram.push(g.vramTotalKb ? float(100.0 * g.vramUsedKb / g.vramTotalKb) : 0);
        r.power.push(g.powerW);
        r.temp.push(g.tempC);
        r.fan.push(qMax(0.f, float(g.fanPct)));
        // Shared GPU memory: of its total (amdgpu GTT), else of half the RAM (what the system may lend the GPU)
        const double sharedTop = g.sharedTotalKb ? double(g.sharedTotalKb) : y.memTotal / 2.0;
        r.shared.push(sharedTop > 0 ? float(qMin(100.0, 100.0 * double(g.sharedUsedKb) / sharedTop)) : 0.f);
    }
    if (freshProcs) {
        if (visible && wantProcs) {
            wins = x.list();
            x.forget(wins);
        } else {
            wins.clear();
        }
        groups = apps.buildGroups(*s, wins);
        if (U::cfg().flag(QStringLiteral("appHistory"), true))
            history->account(*s, groups);
    }
    emit updated();
    const qint64 us = t.nsecsElapsed() / 1000;
    worstUpdateUs = qMax(worstUpdateUs, us);
    lastStallMs = us / 1000;
}
