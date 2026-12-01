// Acting on processes: signals pinned to PID + start time, group kill, priority, affinity,
// own priority boost, starting programs at normal priority.
#pragma once
#include <QSet>
#include <QString>
#include <QStringList>
#include <QVector>
#include <sys/types.h>

namespace Ctl {

struct Target {
    pid_t pid = 0;
    quint64 start = 0;      // start time in clock ticks; 0 = do not verify
    uint uid = 0;
    QString name;
};
struct Result {
    int sent = 0, gone = 0, swept = 0;
    QStringList errors;
};

// Sends a signal to each target only if it is still the process that was listed.
Result signalTargets(const QVector<Target> &targets, int sig);
// Kills a group so that nothing it starts meanwhile survives: stop everything, look for
// children the stopped ones had already started (and new same-named processes of the same
// users that are not in `known`), stop those too, repeat; then kill all of them.
Result killGroup(const QVector<Target> &targets, const QSet<QString> &sweepNames, const QSet<pid_t> &known);
quint64 startTimeOf(pid_t pid);
bool renice(const Target &t, int nice, QString *error);
bool setAffinity(const Target &t, const QVector<int> &cpus, QString *error);   // all threads
QVector<int> affinity(pid_t pid);
QString priorityName(int nice);

extern long originalNoFile;                            // the descriptor limit we were started with (-1 = unchanged)
void boostOwnPriority();                               // nice -10 via RealtimeKit, on a helper thread
// Starts a detached program at nice 0 with the default CPU set (not our boosted priority).
bool startDetached(const QString &program, const QStringList &args, const QString &cwd = QString());

} // namespace Ctl
