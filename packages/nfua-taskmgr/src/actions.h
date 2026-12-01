// Things the tabs let the user do to processes, shared by Processes / Details / Users.
#pragma once
#include "core.h"
#include "procctl.h"
#include <QWidget>
#include <functional>

namespace Act {

struct EndRequest {
    QVector<Ctl::Target> targets;
    QString title;              // what the row is called ("Google Chrome (35)")
    bool group = false;         // group / tree: stop - rescan - kill
    bool tree = false;          // include descendants of the targets
    bool critical = false, hasSelf = false, partial = false;
    QVector<quint32> windows;   // closed politely first (apps)
    QSet<QString> sweepNames;
};
// Asks (always for risky targets, otherwise per the "always ask" option) and ends the task.
// Returns false when the user said no.
bool endTask(QWidget *parent, Core &core, EndRequest req);
void sendSignal(QWidget *parent, Core &core, const QVector<Ctl::Target> &targets, int sig, const QString &title);
void openFileLocation(QWidget *parent, const QString &exe);
void searchOnline(const QString &name, const QString &procName);
QString searchUrlTemplate();                   // Options key searchUrl, else the built-in default
QString searchUrlFor(const QString &words);    // the address Search online opens for WORDS
void showProperties(QWidget *parent, Core &core, int pid);
void restartClone(QWidget *parent, Core &core, int cloneIdx);
void runNewTask(QWidget *parent);
// A program with administrative privileges through polkit's pkexec (the session's agent asks for the
// password); false + why when it cannot even be asked (automation session, no pkexec, ...). A refusal by
// polkit (dismissed, not allowed, no agent) is reported later in a message of its own.
bool runAsAdministrator(QWidget *parent, const QString &program, const QStringList &args, QString *why);
QString pkexecProgram();
void setPriority(QWidget *parent, const Ctl::Target &t, int nice);
void setPriority(QWidget *parent, const QVector<Ctl::Target> &targets, const QString &title, int nice);
void chooseAffinity(QWidget *parent, const Ctl::Target &t);
void analyzeWaitChain(QWidget *parent, Core &core, int pid);
void openServices(const QString &unit = QString());   // nfua-services [--select UNIT]
// Resource Monitor (nfua-resmon [--tab cpu|memory|disk|network]) on the tab that matches a
// Performance page id (cpu, mem, disk:<dev>, net:<if>; the GPU page has none: its overview).
QStringList resourceMonitorArgs(const QString &perfPage);
bool resourceMonitorInstalled();                       // on the PATH (looked up at most every 3 s)
void openResourceMonitor(const QString &perfPage);
void openEventViewer(const QString &unit, bool userUnit);
QString describeTargets(const QVector<Ctl::Target> &targets);
// Message box in the app's style; objectName lets the tests find and read it.
int ask(QWidget *parent, const QString &name, const QString &title, const QString &text, const QString &info,
        const QString &yes, const QString &no, bool warning = false);
void info(QWidget *parent, const QString &title, const QString &text);
int activeBackgroundJobs();
void setBusyChanged(std::function<void()> cb);

} // namespace Act
