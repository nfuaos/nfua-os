#include "gpu.h"
#include "gpuwire.h"
#include "procctl.h"
#include <QCoreApplication>
#include <QElapsedTimer>
#include <QFileInfo>
#include <csignal>
#include <fcntl.h>
#include <poll.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>

static qint64 nowMs()
{
    static QElapsedTimer t = [] { QElapsedTimer e; e.start(); return e; }();
    return t.elapsed();
}

GpuMonitor::GpuMonitor()
{
    setObjectName(QStringLiteral("gpu"));          // the thread's name (tests count its wake-ups)
    const QString env = qEnvironmentVariable("NFUA_TASKMGR_GPU_HELPER");
    helperPath = env.isEmpty() ? QCoreApplication::applicationDirPath() + QStringLiteral("/nfua-taskmgr-gpu") : env;
}
GpuMonitor::~GpuMonitor() { stop(); }

void GpuMonitor::stop()
{
    if (!isRunning())
        return;
    quit = true;
    {
        QMutexLocker lock(&mutex);
        cond.wakeAll();
    }
    if (!wait(1500)) {              // the thread only ever blocks in poll() with a timeout
        const int pid = child.load();
        if (pid > 0)
            ::kill(pid, SIGKILL);
        wait(500);
    }
}

void GpuMonitor::request(bool procs)
{
    QMutexLocker lock(&mutex);
    wantProcs = wantProcs || procs;
    if (pendingSince == 0)
        pendingSince = nowMs();     // oldest request that has no answer yet
    wanted = true;
    cond.wakeOne();
}

NvReading GpuMonitor::latest(int waitMs)
{
    QMutexLocker lock(&mutex);
    // A short, bounded wait for the answer to the request just made (normally a few ms).
    if (waitMs > 0 && pendingSince != 0)
        published.wait(&mutex, waitMs);
    NvReading s = stats;
    s.alive = s.present && (pendingSince == 0 || nowMs() - pendingSince < 4000);
    if (s.present && !s.alive)
        s.error = QStringLiteral("GPU driver is not answering");
    for (GpuStats &g : s.devs) {
        g.present = s.present;
        g.alive = s.alive;
        g.error = s.error;
    }
    return s;
}

bool GpuMonitor::spawn()
{
    if (qEnvironmentVariableIntValue("NFUA_TASKMGR_NO_GPU") || !QFileInfo(helperPath).isExecutable())
        return false;
    int in[2], out[2];
    if (::pipe2(in, O_CLOEXEC) != 0)
        return false;
    if (::pipe2(out, O_CLOEXEC) != 0) {
        ::close(in[0]);
        ::close(in[1]);
        return false;
    }
    const QByteArray path = helperPath.toLocal8Bit();
    const pid_t pid = ::fork();
    if (pid < 0) {
        for (int fd : {in[0], in[1], out[0], out[1]})
            ::close(fd);
        return false;
    }
    if (pid == 0) {                 // child: async-signal-safe calls only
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
        char *const argv[] = {const_cast<char *>(path.constData()), nullptr};
        ::execv(path.constData(), argv);
        ::_exit(127);
    }
    ::close(in[0]);
    ::close(out[1]);
    toChild = in[1];
    fromChild = out[0];
    child = pid;
    return true;
}

void GpuMonitor::reap(bool killIt)
{
    const int pid = child.exchange(0);
    if (toChild >= 0)
        ::close(toChild);           // closing its stdin tells a healthy helper to leave
    if (fromChild >= 0)
        ::close(fromChild);
    toChild = fromChild = -1;
    if (pid <= 0)
        return;
    if (killIt)
        ::kill(pid, SIGKILL);
    int status = 0;
    for (int i = 0; i < 40; ++i) {
        if (::waitpid(pid, &status, WNOHANG) != 0)
            return;
        ::usleep(5000);
        if (i == 20)
            ::kill(pid, SIGKILL);
    }
    if (::waitpid(pid, &status, WNOHANG) == 0 && zombies.size() < 64)
        zombies.push_back(pid);
}

void GpuMonitor::reapZombies()
{
    for (auto it = zombies.begin(); it != zombies.end();) {
        int status = 0;
        if (::waitpid(*it, &status, WNOHANG) != 0)
            it = zombies.erase(it);
        else
            ++it;
    }
}

static bool readAll(int fd, void *data, size_t size, qint64 deadline)
{
    char *p = static_cast<char *>(data);
    while (size > 0) {
        const qint64 left = deadline - nowMs();
        if (left <= 0)
            return false;
        struct pollfd pfd{fd, POLLIN, 0};
        const int rc = ::poll(&pfd, 1, int(left));
        if (rc <= 0)
            return false;
        const ssize_t n = ::read(fd, p, size);
        if (n <= 0)
            return false;
        p += n;
        size -= size_t(n);
    }
    return true;
}

bool GpuMonitor::exchange(NvReading &o, int timeoutMs, bool withProcs)
{
    const char byte = withProcs ? 3 : 1;
    if (::write(toChild, &byte, 1) != 1)
        return false;
    const qint64 deadline = nowMs() + timeoutMs;
    uint32_t count = 1;
    for (uint32_t i = 0; i < count; ++i) {
        GpuWire w;
        if (!readAll(fromChild, &w, sizeof w, deadline) || w.magic != kGpuMagic || w.nprocs > 4096 || w.count < 1 || w.count > 16)
            return false;
        count = w.count;
        std::vector<GpuWireProc> procs(w.nprocs);
        if (w.nprocs && !readAll(fromChild, procs.data(), procs.size() * sizeof(GpuWireProc), deadline))
            return false;
        if (!w.ok)
            continue;
        o.present = true;
        w.name[sizeof w.name - 1] = 0;
        w.driver[sizeof w.driver - 1] = 0;
        w.busId[sizeof w.busId - 1] = 0;
        GpuStats g;
        g.present = g.alive = g.nvml = true;
        g.name = QString::fromLatin1(w.name);
        g.driver = QString::fromLatin1(w.driver);
        g.slot = QString::fromLatin1(w.busId);
        g.util3d = w.util3d;
        g.copy = w.copy;
        g.enc = w.enc;
        g.dec = w.dec;
        g.vramUsedKb = w.vramUsedKb;
        g.vramTotalKb = w.vramTotalKb;
        g.tempC = w.tempC;
        g.powerW = w.powerW;
        g.powerLimitW = w.powerLimitW;
        g.fanPct = w.fanPct;
        g.clockGfxMHz = w.clockGfxMHz;
        g.clockMemMHz = w.clockMemMHz;
        g.pcieGen = w.pcieGen;
        g.pcieWidth = w.pcieWidth;
        g.pcieRxKBps = w.pcieRxKBps;
        g.pcieTxKBps = w.pcieTxKBps;
        g.procs.reserve(procs.size());
        for (const GpuWireProc &p : procs)
            g.procs.push_back(GpuProc{p.pid, p.sm, p.enc, p.dec, p.vramKb, p.compute != 0});
        o.devs.push_back(std::move(g));
    }
    o.alive = o.present;
    if (!o.present)
        o.error = QStringLiteral("NVIDIA driver not available");
    return true;
}

void GpuMonitor::run()
{
    int timeoutMs = qEnvironmentVariableIntValue("NFUA_TASKMGR_GPU_TIMEOUT_MS");
    if (timeoutMs <= 0)
        timeoutMs = 3000;
    qint64 lastSpawn = -100000;
    bool askProcs = false;
    while (!quit) {
        reapZombies();
        {
            QMutexLocker lock(&mutex);
            // Nobody asked for 20 s (window hidden): let the helper go, with its ~20 MB. Without a
            // helper there is nothing to time out: sleep until the next request (no wake-up every
            // 20 s for ever, e.g. on a computer without an NVIDIA GPU, which never asks at all).
            while (!wanted && !quit) {
                if (child.load() <= 0) {
                    cond.wait(&mutex);
                } else if (!cond.wait(&mutex, 20000) && !wanted && child.load() > 0) {
                    lock.unlock();
                    reap(false);
                    lock.relock();
                }
            }
            wanted = false;
            askProcs = wantProcs;
            wantProcs = false;
        }
        if (quit)
            break;
        if (child.load() <= 0) {
            const bool tooSoon = nowMs() - lastSpawn < 2000;
            if (!tooSoon)
                lastSpawn = nowMs();
            if (tooSoon || !spawn()) {
                QMutexLocker lock(&mutex);
                if (!tooSoon) {
                    stats = NvReading();
                    stats.error = QStringLiteral("GPU helper is not available");
                }
                pendingSince = 0;
                published.wakeAll();
                continue;
            }
        }
        NvReading fresh;
        if (!exchange(fresh, timeoutMs, askProcs)) {
            // No answer in time (a call hangs inside the driver) or the helper died: remove
            // it; the next request starts a new one - that is the reconnect.
            reap(true);
            ++restartCount;
            QMutexLocker lock(&mutex);
            stats.alive = false;
            stats.error = QStringLiteral("GPU driver is not answering - reconnecting");
            for (GpuStats &g : stats.devs)
                g.procs.clear();
            pendingSince = 0;
            published.wakeAll();
            continue;
        }
        for (GpuStats &g : fresh.devs)
            g.stampMs = nowMs();
        QMutexLocker lock(&mutex);
        if (!fresh.present && !stats.devs.empty()) {   // keep the cards (names) on screen while it reconnects
            fresh.devs = std::move(stats.devs);
            for (GpuStats &g : fresh.devs)
                g.procs.clear();
        }
        stats = std::move(fresh);
        pendingSince = 0;
        published.wakeAll();
    }
    reap(false);
    reapZombies();
}
