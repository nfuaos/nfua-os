#include "procctl.h"
#include "theme.h"
#include "util.h"
#include <QDBusConnection>
#include <QDBusMessage>
#include <QHash>
#include <QProcess>
#include <QThread>
#include <atomic>
#include <cerrno>
#include <csignal>
#include <dirent.h>
#include <sched.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>

namespace Ctl {
namespace {

struct StatInfo { quint64 start = 0; pid_t ppid = 0; char comm[20] = {0}; bool ok = false; };

StatInfo readStat(int procFd, pid_t pid)
{
    StatInfo info;
    char path[40], buf[1024];
    snprintf(path, sizeof path, "%d/stat", static_cast<int>(pid));
    if (U::readAt(procFd, path, buf, sizeof buf) <= 0)
        return info;
    const char *open = strchr(buf, '(');
    const char *close = strrchr(buf, ')');   // comm may itself contain ')' and spaces
    if (!open || !close || close < open)
        return info;
    const size_t n = qMin<size_t>(close - open - 1, sizeof info.comm - 1);
    memcpy(info.comm, open + 1, n);
    const char *p = close + 1;
    for (int field = 3; *p; ++field) {
        while (*p == ' ')
            ++p;
        if (field == 4)
            info.ppid = static_cast<pid_t>(strtol(p, nullptr, 10));
        if (field == 22) {
            info.start = strtoull(p, nullptr, 10);
            info.ok = true;
            break;
        }
        while (*p && *p != ' ')
            ++p;
    }
    return info;
}

// 0 = sent, 1 = already gone or a different process now, -1 = error (errno).
int signalChecked(int procFd, pid_t pid, quint64 start, int sig)
{
    if (pid <= 1)
        return 1;
    // The pidfd pins the process: once its start time is confirmed through /proc while we
    // hold the fd, the signal cannot reach a later process that was given the same PID.
    const int pidfd = static_cast<int>(::syscall(SYS_pidfd_open, pid, 0));
    if (pidfd < 0 && errno == ESRCH)
        return 1;
    if (start != 0) {
        const StatInfo now = readStat(procFd, pid);
        if (!now.ok || now.start != start) {
            if (pidfd >= 0)
                ::close(pidfd);
            return 1;
        }
    }
    int rc;
    if (pidfd >= 0) {
        rc = static_cast<int>(::syscall(SYS_pidfd_send_signal, pidfd, sig, nullptr, 0));
        const int saved = errno;
        ::close(pidfd);
        errno = saved;
    } else {
        rc = ::kill(pid, sig);
    }
    return rc == 0 ? 0 : errno == ESRCH ? 1 : -1;
}

void addError(Result &r, const Target &t)
{
    const int err = errno;
    if (r.errors.size() < 12)
        r.errors << QStringLiteral("%1 (PID %2): %3").arg(t.name.isEmpty() ? QStringLiteral("?") : t.name).arg(t.pid).arg(QString::fromLocal8Bit(strerror(err)));
    else if (r.errors.size() == 12)
        r.errors << QStringLiteral("...");
}
int openProc() { return ::open("/proc", O_RDONLY | O_DIRECTORY | O_CLOEXEC); }

} // namespace

quint64 startTimeOf(pid_t pid)
{
    const int fd = openProc();
    if (fd < 0)
        return 0;
    const StatInfo i = readStat(fd, pid);
    ::close(fd);
    return i.ok ? i.start : 0;
}

Result signalTargets(const QVector<Target> &targets, int sig)
{
    Result r;
    const int fd = openProc();
    const pid_t self = ::getpid();
    for (const Target &t : targets) {
        if (t.pid == self && sig != SIGTERM && sig != SIGKILL)
            continue;               // never stop / pause ourselves
        // Test hook (see the sampler): the stand-in for another user's process refuses the
        // signal the way the kernel would, without anything being sent.
        static const QString testForeign = qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST")
            ? qEnvironmentVariable("NFUA_TASKMGR_TEST_FOREIGN") : QString();
        if (!testForeign.isEmpty() && t.name == testForeign) {
            errno = EPERM;
            addError(r, t);
            continue;
        }
        const int rc = signalChecked(fd, t.pid, t.start, sig);
        if (rc == 0)
            ++r.sent;
        else if (rc == 1)
            ++r.gone;
        else
            addError(r, t);
    }
    if (fd >= 0)
        ::close(fd);
    return r;
}

Result killGroup(const QVector<Target> &targets, const QSet<QString> &sweepNames,
                 const QHash<pid_t, quint64> &known, quint64 minStart)
{
    Result r;
    const int fd = openProc();
    if (fd < 0)
        return signalTargets(targets, SIGKILL);
    const pid_t self = ::getpid();
    QHash<pid_t, Target> all;
    QSet<uint> uids;
    QSet<QByteArray> names, targetExes, targetCgroups;
    for (const QString &n : sweepNames)
        names.insert(n.toUtf8().left(15));
    for (const Target &t : targets) {
        uids.insert(t.uid);
        if (!t.exe.isEmpty())
            targetExes.insert(t.exe.toUtf8());
        if (!t.cgroup.isEmpty())
            targetCgroups.insert(t.cgroup.toUtf8());
    }
    auto readCgroup = [](int procFd, pid_t pid) -> QByteArray {
        char path[40], buf[1024];
        snprintf(path, sizeof path, "%d/cgroup", static_cast<int>(pid));
        const ssize_t n = U::readAt(procFd, path, buf, sizeof buf);
        if (n <= 0)
            return {};
        const char *p = (strncmp(buf, "0::", 3) == 0) ? buf : strstr(buf, "\n0::");
        if (!p)
            return {};
        if (*p == '\n')
            ++p;
        p += 3;
        const char *end = strchr(p, '\n');
        return QByteArray(p, end ? static_cast<int>(end - p) : static_cast<int>(strlen(p))).trimmed();
    };
    auto readExe = [](int procFd, pid_t pid) -> QByteArray {
        char path[40], buf[1024];
        snprintf(path, sizeof path, "%d/exe", static_cast<int>(pid));
        const ssize_t n = ::readlinkat(procFd, path, buf, sizeof buf - 1);
        if (n <= 0)
            return {};
        return QByteArray(buf, static_cast<int>(n));
    };
    QVector<Target> fresh = targets;
    // A stopped process cannot fork, so each round can only find what was started before
    // the previous round's SIGSTOPs landed: this converges.
    for (int round = 0; round < 16 && !fresh.isEmpty(); ++round) {
        for (const Target &t : std::as_const(fresh)) {
            if (t.pid == self || t.pid <= 1 || all.contains(t.pid))
                continue;
            const int stopRc = signalChecked(fd, t.pid, t.start, SIGSTOP);
            if (stopRc == 1) {
                ++r.gone;
                continue;
            }
            all.insert(t.pid, t);
        }
        fresh.clear();
        const int dfd = ::dup(fd);
        if (dfd < 0)
            break;
        DIR *dir = ::fdopendir(dfd);
        if (!dir) {
            ::close(dfd);
            break;
        }
        ::rewinddir(dir);
        while (const struct dirent *e = ::readdir(dir)) {
            if (e->d_name[0] < '1' || e->d_name[0] > '9')
                continue;
            const pid_t pid = static_cast<pid_t>(atoi(e->d_name));
            if (pid <= 1 || pid == self || all.contains(pid))
                continue;
            const StatInfo info = readStat(fd, pid);
            if (!info.ok)
                continue;
            const bool child = all.contains(info.ppid);
            bool sameName = false;
            if (!child && !names.isEmpty() && names.contains(QByteArray(info.comm))) {
                const bool seenBefore = known.contains(pid) && known.value(pid) == info.start;
                if (!seenBefore && (minStart == 0 || info.start >= minStart))
                    sameName = true;
            }
            if (!child && !sameName)
                continue;
            struct stat sb{};
            if (::fstatat(fd, e->d_name, &sb, 0) != 0)
                continue;
            if (sameName) {
                if (!uids.contains(sb.st_uid))
                    continue;
                if (!targetExes.isEmpty()) {
                    const QByteArray exe = readExe(fd, pid);
                    if (exe.isEmpty() || !targetExes.contains(exe))
                        continue;
                }
                if (!targetCgroups.isEmpty()) {
                    const QByteArray cg = readCgroup(fd, pid);
                    if (cg.isEmpty() || !targetCgroups.contains(cg))
                        continue;
                }
            }
            Target t;
            t.pid = pid;
            t.start = info.start;
            t.uid = sb.st_uid;
            t.name = QString::fromUtf8(info.comm);
            fresh.append(t);
        }
        ::closedir(dir);
        r.swept += fresh.size();
    }
    for (auto it = all.cbegin(); it != all.cend(); ++it) {
        const int rc = signalChecked(fd, it->pid, it->start, SIGKILL);
        if (rc == 0)
            ++r.sent;
        else if (rc == 1)
            ++r.gone;
        else {
            addError(r, *it);
            const int saved = errno;        // not ours to kill: at least do not leave it frozen
            signalChecked(fd, it->pid, it->start, SIGCONT);
            errno = saved;
        }
    }
    ::close(fd);
    return r;
}

QHash<pid_t, quint64> readKnownProcs()
{
    QHash<pid_t, quint64> out;
    const int fd = openProc();
    if (fd < 0)
        return out;
    DIR *dir = ::fdopendir(fd);
    if (!dir) {
        ::close(fd);
        return out;
    }
    while (const struct dirent *e = ::readdir(dir)) {
        if (e->d_name[0] < '1' || e->d_name[0] > '9')
            continue;
        const pid_t pid = static_cast<pid_t>(atoi(e->d_name));
        if (pid <= 1)
            continue;
        const StatInfo info = readStat(fd, pid);
        if (info.ok)
            out.insert(pid, info.start);
    }
    ::closedir(dir);
    return out;
}

bool renice(const Target &t, int nice, QString *error)
{
    if (t.pid <= 0 || (t.start && startTimeOf(t.pid) != t.start)) {
        if (error)
            *error = QStringLiteral("%1 has already ended").arg(t.name);
        return false;
    }
    // Every thread: on Linux nice is per thread, whereas Task Manager priority is per process.
    bool ok = true;
    int err = 0;
    const QStringList tids = QDir(QStringLiteral("/proc/%1/task").arg(t.pid)).entryList(QDir::Dirs | QDir::NoDotAndDotDot);
    bool anyTid = false;
    for (const QString &tid : tids) {
        bool parsed = false;
        const id_t tidNum = static_cast<id_t>(tid.toUInt(&parsed));
        if (!parsed || tidNum == 0)
            continue;
        anyTid = true;
        if (::setpriority(PRIO_PROCESS, tidNum, nice) != 0 && errno != ESRCH) {
            ok = false;
            err = errno;
        }
    }
    if (!anyTid) {
        if (error)
            *error = QStringLiteral("%1 has already ended").arg(t.name);
        return false;
    }
    if (!ok && error)
        *error = QStringLiteral("%1 (PID %2): %3").arg(t.name).arg(t.pid).arg(QString::fromLocal8Bit(strerror(err)));
    return ok;
}

QVector<int> affinity(pid_t pid)
{
    QVector<int> cpus;
    cpu_set_t set;
    CPU_ZERO(&set);
    if (::sched_getaffinity(pid, sizeof set, &set) == 0)
        for (int i = 0; i < CPU_SETSIZE; ++i)
            if (CPU_ISSET(i, &set))
                cpus << i;
    return cpus;
}

bool setAffinity(const Target &t, const QVector<int> &cpus, QString *error)
{
    if (cpus.isEmpty() || (t.start && startTimeOf(t.pid) != t.start)) {
        if (error)
            *error = cpus.isEmpty() ? QStringLiteral("At least one processor must be selected") : QStringLiteral("%1 has already ended").arg(t.name);
        return false;
    }
    cpu_set_t set;
    CPU_ZERO(&set);
    for (int c : cpus)
        CPU_SET(c, &set);
    bool ok = true;
    int err = 0;
    const QStringList tids = QDir(QStringLiteral("/proc/%1/task").arg(t.pid)).entryList(QDir::Dirs | QDir::NoDotAndDotDot);
    for (const QString &tid : tids) {
        if (::sched_setaffinity(tid.toInt(), sizeof set, &set) != 0 && errno != ESRCH) {
            ok = false;
            err = errno;
        }
    }
    if (!ok && error)
        *error = QStringLiteral("%1 (PID %2): %3").arg(t.name).arg(t.pid).arg(QString::fromLocal8Bit(strerror(err)));
    return ok && !tids.isEmpty();
}

QString priorityName(int nice)
{
    if (nice <= -20) return QStringLiteral("Realtime");
    if (nice <= -10) return QStringLiteral("High");
    if (nice < 0) return QStringLiteral("Above normal");
    if (nice == 0) return QStringLiteral("Normal");
    if (nice < 15) return QStringLiteral("Below normal");
    return QStringLiteral("Low");
}

// ------------------------------------------------------------------ own priority
static bool rtkitRaise(QDBusConnection &bus, qulonglong pid, qulonglong tid, int nice)
{
    QDBusMessage m = QDBusMessage::createMethodCall(QStringLiteral("org.freedesktop.RealtimeKit1"), QStringLiteral("/org/freedesktop/RealtimeKit1"),
                                                    QStringLiteral("org.freedesktop.RealtimeKit1"), QStringLiteral("MakeThreadHighPriorityWithPID"));
    m << pid << tid << nice;
    return bus.call(m, QDBus::Block, 3000).type() == QDBusMessage::ReplyMessage;
}

static std::atomic<bool> g_wantBoost{false};
static std::atomic<bool> g_boostInFlight{false};

void setVisiblePriority(bool visible)
{
    constexpr int kNice = -10;
    const pid_t pid = ::getpid();
    if (!visible || qEnvironmentVariableIntValue("NFUA_TASKMGR_NO_BOOST") != 0) {
        g_wantBoost.store(false);
        const QStringList tids = QDir(QStringLiteral("/proc/self/task")).entryList(QDir::Dirs | QDir::NoDotAndDotDot);
        for (const QString &t : tids) {
            const id_t tid = static_cast<id_t>(t.toUInt());
            if (tid && ::getpriority(PRIO_PROCESS, tid) < 0)
                ::setpriority(PRIO_PROCESS, tid, 0);
        }
        if (::getpriority(PRIO_PROCESS, 0) < 0)
            ::setpriority(PRIO_PROCESS, 0, 0);
        return;
    }
    g_wantBoost.store(true);
    if (::getpriority(PRIO_PROCESS, static_cast<id_t>(pid)) <= kNice)
        return;
    // Raise ONLY the main GUI thread (never sampler or gpu threads).
    if (::setpriority(PRIO_PROCESS, static_cast<id_t>(pid), kNice) == 0)
        return;
    if (g_boostInFlight.exchange(true))
        return;
    const qulonglong upid = static_cast<qulonglong>(pid);
    // On a helper thread with a private connection: a system bus that does not answer may
    // only ever stall this helper, never the window.
    QThread *helper = QThread::create([upid, pid] {
        const QString name = QStringLiteral("nfua-taskmgr-rtkit");
        {
            QDBusConnection bus = QDBusConnection::connectToBus(QDBusConnection::SystemBus, name);
            if (bus.isConnected() && g_wantBoost.load())
                rtkitRaise(bus, upid, upid, kNice);
        }
        QDBusConnection::disconnectFromBus(name);
        if (!g_wantBoost.load())
            ::setpriority(PRIO_PROCESS, static_cast<id_t>(pid), 0);
        g_boostInFlight.store(false);
    });
    QObject::connect(helper, &QThread::finished, helper, &QObject::deleteLater);
    helper->start();
}

void boostOwnPriority() { setVisiblePriority(true); }

long originalNoFile = -1;

void configureChild(QProcess &p)
{
    p.setChildProcessModifier([] {
        ::setpriority(PRIO_PROCESS, 0, 0);
        if (originalNoFile > 0) {
            struct rlimit rl{};
            if (::getrlimit(RLIMIT_NOFILE, &rl) == 0) {
                rl.rlim_cur = static_cast<rlim_t>(originalNoFile);
                ::setrlimit(RLIMIT_NOFILE, &rl);
            }
        }
    });
}

bool startDetached(const QString &program, const QStringList &args, const QString &cwd)
{
    QProcess p;
    p.setProgram(program);
    p.setArguments(args);
    if (!cwd.isEmpty())
        p.setWorkingDirectory(cwd);
    p.setProcessEnvironment(Theme::childEnvironment());   // not our private Qt scaling settings
    p.setStandardInputFile(QProcess::nullDevice());
    p.setStandardOutputFile(QProcess::nullDevice());
    p.setStandardErrorFile(QProcess::nullDevice());
    // Runs between fork and exec: async-signal-safe calls only.
    configureChild(p);
    return p.startDetached();
}

} // namespace Ctl
