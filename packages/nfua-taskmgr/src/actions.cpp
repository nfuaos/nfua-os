#include "actions.h"
#include "theme.h"
#include "util.h"
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusPendingCallWatcher>
#include <QFileSystemWatcher>
#include <QPointer>
#include <atomic>
#include <cerrno>
#include <csignal>
#include <dirent.h>
#include <memory>
#include <sys/stat.h>

namespace Act {

namespace {
std::atomic<int> g_activeJobs{0};
std::function<void()> g_busyCb;

void notifyBusy()
{
    if (g_busyCb)
        g_busyCb();
}

struct BusyGuard {
    BusyGuard() { g_activeJobs.fetch_add(1); notifyBusy(); }
    ~BusyGuard() { g_activeJobs.fetch_sub(1); notifyBusy(); }
    BusyGuard(const BusyGuard &) = delete;
    BusyGuard &operator=(const BusyGuard &) = delete;
};
} // namespace

int activeBackgroundJobs() { return g_activeJobs.load(); }
void setBusyChanged(std::function<void()> cb) { g_busyCb = std::move(cb); }

int ask(QWidget *parent, const QString &name, const QString &title, const QString &text, const QString &infoText,
        const QString &yes, const QString &no, bool warning)
{
    BusyGuard busy;
    QMessageBox box(parent);
    box.setObjectName(name);
    box.setWindowTitle(title);
    box.setIconPixmap(Theme::messageIcon(warning ? 1 : 0, Theme::P(36)));
    box.setText(text);
    box.setInformativeText(infoText);
    QPushButton *y = box.addButton(yes, QMessageBox::AcceptRole);
    QPushButton *n = box.addButton(no, QMessageBox::RejectRole);
    y->setObjectName(QStringLiteral("yes"));
    n->setObjectName(QStringLiteral("no"));
    box.setDefaultButton(n);                 // Enter never confirms a destructive question
    box.setEscapeButton(n);
    box.exec();
    return box.clickedButton() == y;
}
void info(QWidget *parent, const QString &title, const QString &text)
{
    BusyGuard busy;
    QMessageBox box(parent);
    box.setObjectName(QStringLiteral("info"));
    box.setWindowTitle(title);
    box.setIconPixmap(Theme::messageIcon(2, Theme::P(36)));
    box.setText(text);
    box.addButton(QStringLiteral("OK"), QMessageBox::AcceptRole)->setObjectName(QStringLiteral("yes"));
    box.exec();
}

QString describeTargets(const QVector<Ctl::Target> &targets)
{
    // Names with counts, most frequent first: "chrome ×35, crashpad_handler ×2".
    QHash<QString, int> counts;
    QStringList order;
    for (const Ctl::Target &t : targets) {
        if (!counts.contains(t.name))
            order << t.name;
        ++counts[t.name];
    }
    std::stable_sort(order.begin(), order.end(), [&](const QString &a, const QString &b) { return counts[a] > counts[b]; });
    QStringList parts;
    for (int i = 0; i < order.size() && i < 8; ++i)
        parts << (counts[order[i]] > 1 ? QStringLiteral("%1 ×%2").arg(order[i]).arg(counts[order[i]]) : order[i]);
    if (order.size() > 8)
        parts << QStringLiteral("and %1 more programs").arg(order.size() - 8);
    return parts.join(QStringLiteral(", "));
}

static void reportResult(QWidget *parent, const Ctl::Result &r, const QString &title)
{
    if (!r.errors.isEmpty())
        QMessageBox::warning(parent, QStringLiteral("Unable to end process"),
                             QStringLiteral("The operation could not be completed for %1.\n\n%2").arg(title, r.errors.join(QLatin1Char('\n'))));
}

static void killInBackground(QWidget *parent, Core &core, const EndRequest &req,
                             const QHash<pid_t, quint64> &known, quint64 minStart)
{
    // Off the GUI thread: sweeping /proc for a fork bomb's children can take a while.
    auto *result = new Ctl::Result;
    g_activeJobs.fetch_add(1);
    notifyBusy();
    QThread *t = QThread::create([req, result, known, minStart] {
        *result = req.group ? Ctl::killGroup(req.targets, req.sweepNames, known, minStart) : Ctl::signalTargets(req.targets, SIGKILL);
    });
    QPointer<QWidget> guard(parent);
    Core *c = &core;
    QObject::connect(t, &QThread::finished, c, [t, result, guard, c, title = req.title] {
        g_activeJobs.fetch_sub(1);
        notifyBusy();
        if (guard)
            reportResult(guard, *result, title);
        delete result;
        t->deleteLater();
        c->refreshNow();
    });
    t->start();
}

bool endTask(QWidget *parent, Core &core, EndRequest req)
{
    if (req.targets.isEmpty())
        return false;
    const uint me = ::getuid();
    QStringList others;
    for (const Ctl::Target &t : std::as_const(req.targets))
        if (t.uid != me && !others.contains(U::userName(t.uid)))
            others << U::userName(t.uid);
    if (req.tree && core.snap) {            // add what the targets have started
        QSet<int> have;
        for (const Ctl::Target &t : std::as_const(req.targets))
            have.insert(t.pid);
        bool grew = true;
        while (grew) {
            grew = false;
            for (const ProcRec &p : core.snap->procs)
                if (!have.contains(p.pid) && have.contains(p.ppid) && !p.kernel) {
                    have.insert(p.pid);
                    req.targets.append(Ctl::Target{p.pid, p.start, p.uid, p.name, p.exe, p.cgroup});
                    grew = true;
                }
        }
        req.group = true;
    }
    QHash<pid_t, quint64> known;
    quint64 minStart = 0;
    if (req.group && !req.sweepNames.isEmpty()) {
        const quint64 hz = static_cast<quint64>(qMax(1L, U::clockTicks()));
        if (core.isSnapStale()) {
            known = Ctl::readKnownProcs();
            const quint64 nowTicks = U::currentBootTicks();
            minStart = nowTicks > hz ? nowTicks - hz : 0;
        } else if (core.snap) {
            for (const ProcRec &p : core.snap->procs)
                known.insert(p.pid, p.start);
            minStart = core.snap->bootTicks > hz ? core.snap->bootTicks - hz : 0;
        }
    }
    const bool risky = req.critical || req.hasSelf || !others.isEmpty();
    if (risky || U::cfg().flag(QStringLiteral("confirmEndTask"), true)) {
        QString text, detail;
        if (req.targets.size() == 1) {
            text = QStringLiteral("Do you want to end \"%1\"?").arg(req.title.isEmpty() ? req.targets.first().name : req.title);
            detail = QStringLiteral("Process: %1.\n\nIf an open program is associated with this process, it will close and you will lose any unsaved data.").arg(req.targets.first().name);
        } else {
            text = QStringLiteral("Do you want to end \"%1\"?").arg(req.title);
            detail = QStringLiteral("This ends %1 processes: %2.\n\nOpen programs among them will close and you will lose any unsaved data.")
                         .arg(req.targets.size()).arg(describeTargets(req.targets));
        }
        if (req.partial)
            detail += QStringLiteral("\n\nOnly the processes shown by the current search are included.");
        if (req.critical)
            detail += QStringLiteral("\n\nWarning: this is a part of the desktop session or the system itself. Ending it can log you out, freeze the desktop or shut the computer down.");
        if (req.hasSelf)
            detail += QStringLiteral("\n\nThis includes Task Manager itself.");
        if (!others.isEmpty())
            detail += QStringLiteral("\n\nSome of these belong to another user (%1). Without administrator rights the request will most likely be rejected.").arg(others.join(QStringLiteral(", ")));
        if (!ask(parent, QStringLiteral("confirmEnd"), QStringLiteral("Task Manager"), text, detail,
                 req.targets.size() == 1 ? QStringLiteral("End process") : QStringLiteral("End processes"), QStringLiteral("Cancel"), risky))
            return false;
    }
    if (!req.windows.isEmpty() && !req.critical) {
        // An app: ask its windows to close first (settings get saved), end what is left 2 s later.
        for (quint32 w : std::as_const(req.windows))
            core.x.closeWindow(w);
        QPointer<QWidget> guard(parent);
        Core *c = &core;
        req.windows.clear();
        req.group = true;
        QTimer::singleShot(2000, c, [guard, c, req, known, minStart] { killInBackground(guard, *c, req, known, minStart); });
        return true;
    }
    killInBackground(parent, core, req, known, minStart);
    return true;
}

void sendSignal(QWidget *parent, Core &core, const QVector<Ctl::Target> &targets, int sig, const QString &title)
{
    const Ctl::Result r = Ctl::signalTargets(targets, sig);
    reportResult(parent, r, title);
    core.refreshNow();
}

void openFileLocation(QWidget *parent, const QString &exe)
{
    QString path = exe;
    if (path.endsWith(QLatin1String(" (deleted)")))
        path.chop(10);
    if (path.isEmpty() || !QFile::exists(path)) {
        info(parent, QStringLiteral("Open file location"), QStringLiteral("The location of this program's file is not available."));
        return;
    }
    // The file-manager interface selects the file in the folder (the shell's file manager answers it).
    // Nobody answering (no file manager on the bus, its start failed, an error, no answer in 8 s):
    // the folder opens through xdg-open instead. send() alone cannot tell: it only queues the call.
    const QString folder = QFileInfo(path).absolutePath();
    QDBusConnection bus = QDBusConnection::sessionBus();
    if (!bus.isConnected()) {
        Ctl::startDetached(QStringLiteral("xdg-open"), {folder});
        return;
    }
    QDBusMessage m = QDBusMessage::createMethodCall(QStringLiteral("org.freedesktop.FileManager1"), QStringLiteral("/org/freedesktop/FileManager1"),
                                                    QStringLiteral("org.freedesktop.FileManager1"), QStringLiteral("ShowItems"));
    m << QStringList{QUrl::fromLocalFile(path).toString()} << QString();
    auto *watch = new QDBusPendingCallWatcher(bus.asyncCall(m, 8000), qApp);
    QObject::connect(watch, &QDBusPendingCallWatcher::finished, qApp, [watch, folder] {
        if (watch->isError())
            Ctl::startDetached(QStringLiteral("xdg-open"), {folder});
        watch->deleteLater();
    });
}

// Search online: the address template of Options key searchUrl ({q} = the search words), empty =
// the built-in default, a search engine that needs no account and keeps no profile of the user.
static const char kDefaultSearchUrl[] = "https://duckduckgo.com/?q={q}";
QString searchUrlTemplate()
{
    const QString t = U::cfg().value(QStringLiteral("searchUrl")).toString().trimmed();
    return t.isEmpty() ? QString::fromLatin1(kDefaultSearchUrl) : t;
}
QString searchUrlFor(const QString &words)
{
    QString url = searchUrlTemplate();
    url.replace(QLatin1String("{q}"), QString::fromLatin1(QUrl::toPercentEncoding(words.simplified())));
    return url;
}
void searchOnline(const QString &name, const QString &procName)
{
    QString q = procName;
    if (!name.isEmpty() && name != procName)
        q += QLatin1Char(' ') + name;
    Ctl::startDetached(QStringLiteral("xdg-open"), {searchUrlFor(q)});
}

void setPriority(QWidget *parent, const QVector<Ctl::Target> &targets, const QString &title, int nice)
{
    if (targets.isEmpty())
        return;
    const QString label = title.isEmpty() ? targets.first().name : title;
    if (nice <= -20 && !ask(parent, QStringLiteral("confirmPriority"), QStringLiteral("Task Manager"),
                            QStringLiteral("Do you want to change the priority of \"%1\"?").arg(label),
                            QStringLiteral("Changing the priority of certain processes could cause system instability."),
                            QStringLiteral("Change priority"), QStringLiteral("Cancel"), true))
        return;
    QString err;
    for (const Ctl::Target &t : targets) {
        QString one;
        if (!Ctl::renice(t, nice, &one) && err.isEmpty())
            err = one.isEmpty() ? t.name : one;
    }
    if (!err.isEmpty()) {
        const QString msg = nice < 0 && !err.endsWith(QLatin1String("has already ended"))
            ? QStringLiteral("The priority could not be changed.\n\n%1\n\nRaising a priority above Normal needs administrator rights.").arg(err)
            : QStringLiteral("The priority could not be changed.\n\n%1").arg(err);
        QMessageBox::warning(parent, QStringLiteral("Unable to change priority"), msg);
    }
}

void setPriority(QWidget *parent, const Ctl::Target &t, int nice)
{
    setPriority(parent, {t}, t.name, nice);
}

void chooseAffinity(QWidget *parent, const Ctl::Target &t)
{
    const QVector<int> cur = Ctl::affinity(t.pid);
    if (cur.isEmpty()) {
        info(parent, QStringLiteral("Processor affinity"), QStringLiteral("The processor affinity of \"%1\" is not available.").arg(t.name));
        return;
    }
    QDialog d(parent);
    d.setObjectName(QStringLiteral("affinity"));
    d.setWindowTitle(QStringLiteral("Processor affinity"));
    auto *lay = new QVBoxLayout(&d);
    lay->addWidget(new QLabel(QStringLiteral("Which processors are allowed to run \"%1\"?").arg(t.name)));
    auto *all = new QCheckBox(QStringLiteral("<All Processors>"));
    lay->addWidget(all);
    auto *gridBox = new QWidget;
    auto *grid = new QGridLayout(gridBox);
    grid->setContentsMargins(0, 0, 0, 0);
    QVector<QCheckBox *> boxes;
    // (tests: NFUA_TASKMGR_TEST_CPUS draws a bigger computer's list; only Cancel is pressed there)
    const int testCpus = qEnvironmentVariableIsSet("NFUA_TASKMGR_TEST") ? qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST_CPUS") : 0;
    const int n = testCpus > 0 ? testCpus : U::cpuCount();
    const int rows = (n + 3) / 4;
    for (int i = 0; i < n; ++i) {
        auto *b = new QCheckBox(QStringLiteral("CPU %1").arg(i));
        b->setObjectName(QStringLiteral("cpu%1").arg(i));
        b->setChecked(cur.contains(i));
        grid->addWidget(b, i % rows, i / rows);
        boxes << b;
    }
    // Many processors: the list scrolls, the dialog stays on a small screen (1366 x 768)
    auto *scroll = new QScrollArea;
    scroll->setObjectName(QStringLiteral("cpuList"));
    scroll->setFrameShape(QFrame::NoFrame);
    scroll->setWidgetResizable(true);
    scroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    scroll->setWidget(gridBox);
    const QSize need = gridBox->sizeHint();
    const int room = Theme::fitToScreen(parent, QSize(need.width(), 100000)).height() - Theme::P(140);   // label, buttons, frame
    scroll->setMinimumWidth(need.width() + scroll->verticalScrollBar()->sizeHint().width());
    scroll->setMinimumHeight(qMin(need.height(), qMax(Theme::P(120), room)));
    lay->addWidget(scroll, 1);
    all->setChecked(cur.size() == n);
    QObject::connect(all, &QCheckBox::clicked, &d, [&boxes](bool on) {
        for (QCheckBox *b : boxes)
            b->setChecked(on);
    });
    auto *bb = new QDialogButtonBox(QDialogButtonBox::Ok | QDialogButtonBox::Cancel);
    bb->button(QDialogButtonBox::Ok)->setObjectName(QStringLiteral("yes"));
    bb->button(QDialogButtonBox::Cancel)->setObjectName(QStringLiteral("no"));
    lay->addWidget(bb);
    QObject::connect(bb, &QDialogButtonBox::accepted, &d, &QDialog::accept);
    QObject::connect(bb, &QDialogButtonBox::rejected, &d, &QDialog::reject);
    if (d.exec() != QDialog::Accepted)
        return;
    QVector<int> cpus;
    for (int i = 0; i < n && i < U::cpuCount(); ++i)
        if (boxes[i]->isChecked())
            cpus << i;
    QString err;
    if (!Ctl::setAffinity(t, cpus, &err))
        QMessageBox::warning(parent, QStringLiteral("Processor affinity"), err.isEmpty() ? QStringLiteral("The affinity could not be changed.") : err);
}

// ------------------------------------------------------------------ properties
static QLabel *valueLabel(const QString &text)
{
    auto *l = new QLabel(text);
    l->setTextInteractionFlags(Qt::TextSelectableByMouse);
    l->setWordWrap(true);
    return l;
}

void showProperties(QWidget *parent, Core &core, int pid)
{
    const ProcRec *pp = core.snap ? core.snap->find(pid) : nullptr;
    if (!pp) {
        info(parent, QStringLiteral("Properties"), QStringLiteral("This process has already ended."));
        return;
    }
    const ProcRec p = *pp;
    const Ident id = core.apps.identify(p);
    auto *d = new QDialog(parent);
    d->setAttribute(Qt::WA_DeleteOnClose);
    d->setObjectName(QStringLiteral("properties"));
    d->setWindowTitle(QStringLiteral("%1 Properties").arg(id.name));
    d->resize(Theme::fitToScreen(parent, QSize(Theme::P(520), Theme::P(600))));
    auto *lay = new QVBoxLayout(d);
    auto *tabs = new QTabWidget;
    lay->addWidget(tabs);
    auto *general = new QWidget;
    general->setObjectName(QStringLiteral("page"));
    auto *form = new QFormLayout(general);
    form->setLabelAlignment(Qt::AlignLeft);
    form->setHorizontalSpacing(Theme::P(18));
    QString exe = p.exe;
    const QFileInfo fi(exe);
    const ProcRec *par = core.snap->find(p.ppid);
    const qint64 startMs = U::bootTimeMs() + qint64(double(p.start) / U::clockTicks() * 1000);
    QString cwd = QFile::symLinkTarget(QStringLiteral("/proc/%1/cwd").arg(pid));
    const int fds = QDir(QStringLiteral("/proc/%1/fd").arg(pid)).entryList(QDir::NoDotAndDotDot | QDir::AllEntries | QDir::System).size();
    QStringList aff;
    const QVector<int> cpus = Ctl::affinity(pid);
    for (int c : cpus)
        aff << QString::number(c);
    form->addRow(QStringLiteral("Name:"), valueLabel(id.name));
    form->addRow(QStringLiteral("Process name:"), valueLabel(p.name));
    form->addRow(QStringLiteral("Type:"), valueLabel(p.kernel ? QStringLiteral("Kernel thread") : Apps::isInterpreter(p.name) ? QStringLiteral("Script") : QStringLiteral("Application")));
    form->addRow(QStringLiteral("Location:"), valueLabel(exe.isEmpty() ? QStringLiteral("Not available") : exe));
    if (fi.exists()) {
        form->addRow(QStringLiteral("Size:"), valueLabel(QStringLiteral("%1 (%2 bytes)").arg(U::fmtBytes(double(fi.size())), U::num(qulonglong(fi.size())))));
        form->addRow(QStringLiteral("Modified:"), valueLabel(U::dateText(fi.lastModified(), true)));
    }
    form->addRow(QStringLiteral("PID:"), valueLabel(QString::number(pid)));
    form->addRow(QStringLiteral("Parent:"), valueLabel(par ? QStringLiteral("%1 (%2)").arg(par->name).arg(par->pid) : QString::number(p.ppid)));
    form->addRow(QStringLiteral("User:"), valueLabel(U::userName(p.uid)));
    form->addRow(QStringLiteral("Started:"), valueLabel(U::dateText(QDateTime::fromMSecsSinceEpoch(startMs), true)));
    form->addRow(QStringLiteral("CPU time:"), valueLabel(U::fmtCpuTime(double(p.cpuTicks) / U::clockTicks())));
    form->addRow(QStringLiteral("Memory:"), valueLabel(QStringLiteral("%1 private, %2 in total").arg(U::fmtMemMB(double(p.memKb)), U::fmtMemMB(double(p.rssKb)))));
    form->addRow(QStringLiteral("Threads:"), valueLabel(QString::number(p.threads)));
    form->addRow(QStringLiteral("Handles:"), valueLabel(fds > 0 ? QString::number(fds) : QStringLiteral("Not available")));
    form->addRow(QStringLiteral("Priority:"), valueLabel(QStringLiteral("%1 (nice %2)").arg(Ctl::priorityName(p.nice)).arg(p.nice)));
    form->addRow(QStringLiteral("Affinity:"), valueLabel(cpus.size() == U::cpuCount() ? QStringLiteral("All processors") : aff.join(QStringLiteral(", "))));
    form->addRow(QStringLiteral("Folder:"), valueLabel(cwd.isEmpty() ? QStringLiteral("Not available") : cwd));
    form->addRow(QStringLiteral("Service / unit:"), valueLabel(core.apps.unitOf(p.cgroup).isEmpty() ? QStringLiteral("None") : core.apps.unitOf(p.cgroup)));
    auto *cmd = new QPlainTextEdit(p.cmd);
    cmd->setReadOnly(true);
    cmd->setMaximumHeight(Theme::P(84));
    form->addRow(QStringLiteral("Command line:"), cmd);
    tabs->addTab(general, QStringLiteral("General"));

    auto *env = new QPlainTextEdit;
    env->setReadOnly(true);
    env->setLineWrapMode(QPlainTextEdit::NoWrap);
    QByteArray raw = U::slurp(QStringLiteral("/proc/%1/environ").arg(pid), 1 << 18);
    QStringList vars = QString::fromUtf8(raw).split(QChar(0), Qt::SkipEmptyParts);
    vars.sort();
    env->setPlainText(vars.isEmpty() ? QStringLiteral("The environment of this process is not available.") : vars.join(QLatin1Char('\n')));
    tabs->addTab(env, QStringLiteral("Environment"));

    auto *bb = new QDialogButtonBox(QDialogButtonBox::Close);
    bb->button(QDialogButtonBox::Close)->setObjectName(QStringLiteral("yes"));
    QObject::connect(bb, &QDialogButtonBox::rejected, d, &QDialog::close);
    lay->addWidget(bb);
    d->show();
}

// ------------------------------------------------------------------ resident clones
void restartClone(QWidget *parent, Core &core, int idx)
{
    if (idx < 0 || idx >= core.apps.clones().size())
        return;
    const CloneItem c = core.apps.clones()[idx];
    QString detail = QStringLiteral("It is closed with its own quit command and started again the way it starts at login.");
    if (c.closesWindows)
        detail += QStringLiteral("\n\nIts open windows will close.");
    if (c.essential)
        detail += QStringLiteral("\n\nThis is an essential part of the desktop; it will be missing for a moment.");
    if (!ask(parent, QStringLiteral("confirmRestart"), QStringLiteral("Task Manager"), QStringLiteral("Restart \"%1\"?").arg(c.name), detail,
             QStringLiteral("Restart"), QStringLiteral("Cancel"), c.essential))
        return;
    auto *proc = new QProcess(parent);
    Ctl::configureChild(*proc);
    QPointer<QWidget> guard(parent);
    Core *cp = &core;
    QObject::connect(proc, &QProcess::finished, proc, [proc, guard, cp, name = c.name](int code, QProcess::ExitStatus) {
        const QString err = QString::fromUtf8(proc->readAllStandardError()).trimmed();
        proc->deleteLater();
        if (code != 0 && guard)
            QMessageBox::warning(guard, QStringLiteral("Restart"), QStringLiteral("\"%1\" could not be restarted.\n\n%2").arg(name, err.right(600)));
        cp->refreshNow();
    });
    QObject::connect(proc, &QProcess::errorOccurred, proc, [proc, guard, cp, name = c.name](QProcess::ProcessError e) {
        if (e != QProcess::FailedToStart)
            return;
        proc->deleteLater();
        if (guard)
            QMessageBox::warning(guard, QStringLiteral("Restart"), QStringLiteral("\"%1\" could not be restarted.\n\npython3 could not be started.").arg(name));
        cp->refreshNow();
    });
    proc->start(QStringLiteral("python3"), {Apps::bridgePath(), QStringLiteral("restart"), c.id});
}

// Services (services.msc, nfua-services): the whole list, or opened on one unit
void openServices(const QString &unit)
{
    QStringList args;
    if (!unit.isEmpty())
        args << QStringLiteral("--select") << unit;
    QStringList cands{QStringLiteral("nfua-services")};
    cands << U::legacyNames(QStringLiteral("command"), QStringLiteral("nfua-services"));
    if (!Ctl::startDetached(U::command(cands), args))
        QMessageBox::warning(nullptr, QStringLiteral("Task Manager"), QStringLiteral("Services could not be opened (nfua-services is not installed)."));
}

QStringList resourceMonitorArgs(const QString &perfPage)
{
    QString tab;
    if (perfPage == QLatin1String("cpu"))
        tab = QStringLiteral("cpu");
    else if (perfPage == QLatin1String("mem"))
        tab = QStringLiteral("memory");
    else if (perfPage.startsWith(QLatin1String("disk:")))
        tab = QStringLiteral("disk");
    else if (perfPage.startsWith(QLatin1String("net:")))
        tab = QStringLiteral("network");
    return tab.isEmpty() ? QStringList() : QStringList{QStringLiteral("--tab"), tab};
}
bool resourceMonitorInstalled()
{
    static QElapsedTimer age;
    static bool found = false;
    if (!age.isValid() || age.elapsed() > 3000) {         // the footer asks every second
        found = !QStandardPaths::findExecutable(QStringLiteral("nfua-resmon")).isEmpty();
        age.start();
    }
    return found;
}
void openResourceMonitor(const QString &perfPage)
{
    // the session's environment (not this app's own Qt scaling settings), as for every program started from here
    if (!Ctl::startDetached(QStringLiteral("nfua-resmon"), resourceMonitorArgs(perfPage)))
        QMessageBox::warning(nullptr, QStringLiteral("Task Manager"), QStringLiteral("Resource Monitor could not be opened (nfua-resmon is not installed)."));
}

void openEventViewer(const QString &unit, bool userUnit)
{
    QStringList args{Apps::bridgePath(), QStringLiteral("eventlog"), unit};
    if (userUnit)
        args << QStringLiteral("--user");
    Ctl::startDetached(QStringLiteral("python3"), args);
}

// ------------------------------------------------------------------ administrator tasks (polkit)
// "Create this task with administrative privileges" goes through polkit's pkexec: the session's
// polkit agent asks for the password in a dialog of its own (a fresh install has a password sudo,
// where `sudo -n` only failed silently). pkexec clears the environment, so the display variables are
// handed on through env. pkexec's verdict (126 = dialog dismissed / wrong password, 127 = not
// allowed / no agent) comes back through a small status file in our runtime folder, watched with
// inotify (no polling): the dialog has closed long before the user answers the password prompt.
namespace {

class AdminRuns : public QObject {
public:
    struct Run { QString shown; QPointer<QWidget> parent; };
    QString dir;
    QFileSystemWatcher *watch = nullptr;
    QHash<QString, Run> pending;            // status file -> what was started
    int counter = 0;

    static AdminRuns &self()
    {
        static AdminRuns *a = new AdminRuns;
        return *a;
    }
    bool prepare(QString *why)
    {
        if (dir.isEmpty()) {
            const QString base = qEnvironmentVariable("XDG_RUNTIME_DIR");
            if (base.isEmpty() || !QFileInfo(base).isDir()) {
                *why = QStringLiteral("There is no runtime folder for this session (XDG_RUNTIME_DIR).");
                return false;
            }
            const QString inst = qEnvironmentVariable("NFUA_TASKMGR_INSTANCE");
            dir = base + QStringLiteral("/nfua/taskmgr/admin") + (inst.isEmpty() ? QString() : QLatin1Char('-') + inst);
        }
        if (!QDir().mkpath(dir) || ::chmod(QFile::encodeName(dir).constData(), 0700) != 0) {
            *why = QStringLiteral("The folder %1 could not be made.").arg(dir);
            return false;
        }
        // Status files of an earlier copy of the Task Manager that is gone: nobody waits for them.
        for (const QString &n : QDir(dir).entryList(QDir::Files)) {
            const int pid = n.section(QLatin1Char('-'), 0, 0).toInt();
            if (pid > 0 && pid != ::getpid() && ::kill(pid, 0) != 0 && errno == ESRCH)
                QFile::remove(dir + QLatin1Char('/') + n);
        }
        if (!watch) {
            watch = new QFileSystemWatcher(this);
            connect(watch, &QFileSystemWatcher::directoryChanged, this, [this] { collect(); });
        }
        if (!watch->directories().contains(dir))
            watch->addPath(dir);
        return true;
    }
    QString next() { return dir + QStringLiteral("/%1-%2").arg(::getpid()).arg(++counter); }
    void collect()
    {
        for (auto it = pending.begin(); it != pending.end();) {
            QFile f(it.key());
            if (!f.exists()) {
                ++it;
                continue;
            }
            QByteArray text;
            if (f.open(QIODevice::ReadOnly))
                text = f.read(8192);
            f.close();
            f.remove();
            const Run run = it.value();
            it = pending.erase(it);
            report(run, text);
        }
        if (pending.isEmpty() && watch)
            watch->removePaths(watch->directories());     // nothing to wait for: no inotify watch left
    }
    static void report(const Run &run, const QByteArray &text)
    {
        const int at = text.lastIndexOf("nfua-taskmgr-exit=");
        const int code = at >= 0 ? text.mid(at + 18).trimmed().toInt() : -1;
        const QString said = QString::fromLocal8Bit(at >= 0 ? text.left(at) : text).trimmed();
        // pkexec's own verdicts; any other exit code is the program's own business (it did run)
        const bool pkexecSaid = said.contains(QLatin1String("Error executing command as another user"));
        if (code != 126 && !(code == 127 && pkexecSaid))
            return;
        QString why;
        if (said.contains(QLatin1String("No authentication agent"), Qt::CaseInsensitive))
            why = QStringLiteral("No password dialog could be shown: no polkit authentication agent is running in this session.");
        else if (code == 126 || said.contains(QLatin1String("dismissed"), Qt::CaseInsensitive))
            why = QStringLiteral("The password dialog was closed or the password was not accepted.");
        else
            why = QStringLiteral("The system's policy (polkit) did not allow it.");
        QString last;                          // pkexec's own line, else the last one
        for (const QString &line : said.split(QLatin1Char('\n')))
            if (line.contains(QLatin1String("Error executing command as another user")) || (last.isEmpty() && !line.trimmed().isEmpty()))
                last = line.trimmed();
        if (!said.contains(QLatin1String("Error executing command as another user")))
            last = said.section(QLatin1Char('\n'), -1).trimmed();
        auto *box = new QMessageBox(QMessageBox::Warning, QStringLiteral("Create new task"),
                                    QStringLiteral("\"%1\" was not started with administrative privileges.").arg(run.shown),
                                    QMessageBox::Close, run.parent ? run.parent->window() : nullptr);
        box->setObjectName(QStringLiteral("adminRefused"));
        box->setInformativeText(why + (last.isEmpty() ? QString() : QStringLiteral("\n\n") + last.right(300)));
        box->setAttribute(Qt::WA_DeleteOnClose);
        box->show();
    }
};

// The display / scaling variables a graphical program needs, for env behind pkexec.
QStringList adminEnvironment()
{
    const QProcessEnvironment env = Theme::childEnvironment();
    QStringList out;
    static const char *const keep[] = {"DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "LANG", "LANGUAGE", "LC_ALL",
                                       "QT_SCREEN_SCALE_FACTORS", "QT_SCALE_FACTOR", "QT_AUTO_SCREEN_SCALE_FACTOR", "GDK_SCALE", "GDK_DPI_SCALE"};
    for (const char *k : keep) {
        const QString name = QString::fromLatin1(k);
        if (env.contains(name) && !env.value(name).isEmpty() && !env.value(name).contains(QLatin1Char('\n')))
            out << name + QLatin1Char('=') + env.value(name);
    }
    if (!env.contains(QStringLiteral("XAUTHORITY"))) {          // X's default cookie file, named for root
        const QString def = QDir::homePath() + QStringLiteral("/.Xauthority");
        if (QFileInfo::exists(def))
            out << QStringLiteral("XAUTHORITY=") + def;
    }
    return out;
}

} // namespace

QString pkexecProgram()
{
    if (qEnvironmentVariableIsSet("NFUA_TASKMGR_PKEXEC"))       // tests: a stand-in (or "" = not installed)
        return qEnvironmentVariable("NFUA_TASKMGR_PKEXEC");
    return QStandardPaths::findExecutable(QStringLiteral("pkexec"));
}

bool runAsAdministrator(QWidget *parent, const QString &program, const QStringList &args, QString *why)
{
    const QString marker = U::automationSessionVar();
    if (!marker.isEmpty()) {
        *why = QStringLiteral("Tasks with administrative privileges are not started from an %1 (%2 is set). "
                              "Start them from your own session.").arg(U::automationLabel(), marker);
        return false;
    }
    const QString pkexec = pkexecProgram();
    if (pkexec.isEmpty() || !QFileInfo(pkexec).isExecutable()) {
        *why = QStringLiteral("Administrative privileges are asked through polkit's pkexec, which is not installed.");
        return false;
    }
    // A test session never reaches the real (set-user-ID) pkexec: its password dialog would come up
    // on the user's own screen.
    struct stat st{};
    if (qEnvironmentVariableIsSet("NFUA_TASKMGR_TEST") && ::stat(QFile::encodeName(pkexec).constData(), &st) == 0 && (st.st_mode & S_ISUID)) {
        *why = QStringLiteral("A test session does not use the real pkexec (%1).").arg(pkexec);
        return false;
    }
    const QString env = QStandardPaths::findExecutable(QStringLiteral("env"));
    if (env.isEmpty() || program.contains(QLatin1Char('='))) {
        *why = QStringLiteral("The program cannot be handed to pkexec (%1).").arg(program);
        return false;
    }
    AdminRuns &runs = AdminRuns::self();
    if (!runs.prepare(why))
        return false;
    const QString status = runs.next();
    // sh: pkexec's (and so the program's) error output, the last 4 KB of it, then the exit code, into
    // the status file once it is all over; the program's normal output is not kept.
    static const QString script = QStringLiteral(
        "f=$1; shift; { \"$@\" 2>&1 >/dev/null; echo \"nfua-taskmgr-exit=$?\"; } | tail -c 4096 >\"$f.part\"; mv -f \"$f.part\" \"$f\"");
    QStringList shArgs{QStringLiteral("-c"), script, QStringLiteral("nfua-taskmgr-admin"), status, pkexec, env};
    shArgs << adminEnvironment() << program << args;
    if (!Ctl::startDetached(QStringLiteral("/bin/sh"), shArgs, QDir::homePath())) {
        *why = QStringLiteral("pkexec could not be started.");
        return false;
    }
    runs.pending.insert(status, AdminRuns::Run{QFileInfo(program).fileName(), parent ? parent->window() : nullptr});
    return true;
}

// ------------------------------------------------------------------ run new task
void runNewTask(QWidget *parent)
{
    QDialog d(parent);
    d.setObjectName(QStringLiteral("runTask"));
    d.setWindowTitle(QStringLiteral("Create new task"));
    d.setMinimumWidth(Theme::P(420));
    auto *lay = new QVBoxLayout(&d);
    auto *intro = new QLabel(QStringLiteral("Type the name of a program, folder, document, or Internet resource, and it will be opened for you."));
    intro->setWordWrap(true);
    lay->addWidget(intro);
    auto *row = new QHBoxLayout;
    row->addWidget(new QLabel(QStringLiteral("Open:")));
    auto *box = new QComboBox;
    box->setObjectName(QStringLiteral("command"));
    box->setEditable(true);
    box->setInsertPolicy(QComboBox::NoInsert);
    box->addItems(U::cfg().value(QStringLiteral("runHistory")).toStringList());
    box->setCurrentText(QString());
    row->addWidget(box, 1);
    lay->addLayout(row);
    auto *admin = new QCheckBox(QStringLiteral("Create this task with administrative privileges."));
    admin->setObjectName(QStringLiteral("admin"));
    lay->addWidget(admin);
    auto *bb = new QDialogButtonBox(QDialogButtonBox::Ok | QDialogButtonBox::Cancel);
    QPushButton *browse = bb->addButton(QStringLiteral("Browse..."), QDialogButtonBox::ActionRole);
    bb->button(QDialogButtonBox::Ok)->setObjectName(QStringLiteral("yes"));
    bb->button(QDialogButtonBox::Cancel)->setObjectName(QStringLiteral("no"));
    lay->addWidget(bb);
    QObject::connect(bb, &QDialogButtonBox::accepted, &d, &QDialog::accept);
    QObject::connect(bb, &QDialogButtonBox::rejected, &d, &QDialog::reject);
    QObject::connect(browse, &QPushButton::clicked, &d, [&] {
        const QString f = QFileDialog::getOpenFileName(&d, QStringLiteral("Browse"), QDir::homePath(), QString(), nullptr, QFileDialog::DontUseNativeDialog);
        if (!f.isEmpty())
            box->setCurrentText(U::shellQuote(f));
    });
    box->setFocus();
    while (d.exec() == QDialog::Accepted) {
        const QString text = box->currentText().trimmed();
        if (text.isEmpty())
            continue;
        bool ok = false;
        const QString expanded = text.startsWith(QLatin1String("~/")) ? QDir::homePath() + text.mid(1) : text;
        const QStringList parts = U::splitCommand(expanded);
        const QString prog = parts.value(0);
        const QString found = QStandardPaths::findExecutable(prog);
        const bool isUrl = text.contains(QLatin1String("://"));
        if (admin->isChecked() && !found.isEmpty()) {
            QString why;
            ok = runAsAdministrator(parent, found, parts.mid(1), &why);
            if (!ok) {
                QMessageBox::warning(&d, QStringLiteral("Create new task"), QStringLiteral("\"%1\" could not be started with administrative privileges.\n\n%2").arg(text, why));
                continue;
            }
        } else if (!isUrl && !found.isEmpty() && !QFileInfo(expanded).isDir()) {
            ok = Ctl::startDetached(found, parts.mid(1), QDir::homePath());
        } else if (isUrl || QFile::exists(expanded) || (parts.size() == 1 && QFile::exists(prog))) {
            ok = Ctl::startDetached(QStringLiteral("xdg-open"), {isUrl ? text : (QFile::exists(expanded) ? expanded : prog)});
        }
        if (ok) {
            QStringList hist = U::cfg().value(QStringLiteral("runHistory")).toStringList();
            hist.removeAll(text);
            hist.prepend(text);
            U::cfg().set(QStringLiteral("runHistory"), QStringList(hist.mid(0, 20)));
            return;
        }
        QMessageBox::warning(&d, text, QStringLiteral("Cannot find '%1'. Make sure you typed the name correctly, and then try again.").arg(text));
    }
}

// ------------------------------------------------------------------ wait chain
namespace {

struct SysName { int nr; const char *name; int kind; };   // kind: 0 other, 1 fd in arg0, 2 wait for child, 3 lock (futex), 4 idle wait, 5 sleep, 6 file lock
const SysName kSys[] = {
    {0, "read", 1}, {1, "write", 1}, {17, "pread64", 1}, {18, "pwrite64", 1}, {19, "readv", 1}, {20, "writev", 1},
    {7, "poll", 4}, {23, "select", 4}, {270, "pselect6", 4}, {271, "ppoll", 4}, {232, "epoll_wait", 4}, {281, "epoll_pwait", 4},
    {441, "epoll_pwait2", 4}, {202, "futex", 3}, {449, "futex_waitv", 3}, {61, "wait4", 2}, {247, "waitid", 2},
    {35, "nanosleep", 5}, {230, "clock_nanosleep", 5}, {34, "pause", 5}, {130, "rt_sigsuspend", 5}, {128, "rt_sigtimedwait", 5},
    {43, "accept", 1}, {288, "accept4", 1}, {45, "recvfrom", 1}, {47, "recvmsg", 1}, {299, "recvmmsg", 1}, {44, "sendto", 1},
    {46, "sendmsg", 1}, {42, "connect", 1}, {73, "flock", 6}, {72, "fcntl", 6}, {74, "fsync", 1}, {75, "fdatasync", 1},
    {16, "ioctl", 1}, {426, "io_uring_enter", 4}, {208, "io_getevents", 4}, {219, "restart_syscall", 5}, {257, "openat", 0},
    {3, "close", 1}, {62, "kill", 0}, {186, "gettid", 0}};

struct Wait {
    QString summary;            // "waiting to read from a pipe"
    QVector<int> blockers;      // processes it is waiting for
    bool blocked = false;       // true = held up by something specific (not just idle)
};

QByteArray readPriv(const QString &path, bool *usedSudo, bool &sudoRefused, const std::atomic<bool> &cancel)
{
    QByteArray data = U::slurp(path, 8192);
    if (!data.isEmpty() || sudoRefused || cancel.load())
        return data;
    // Reading another process's current system call needs ptrace rights. A read-only look: sudo -n
    // (never prompts) where it works without a password; anywhere else the details are "not
    // available" (asked once per look, not once per thread: every refusal is a line in the auth log).
    QProcess p;
    Ctl::configureChild(p);
    p.start(QStringLiteral("sudo"), {QStringLiteral("-n"), QStringLiteral("cat"), path});
    if (!p.waitForStarted(500)) {
        sudoRefused = true;
        return {};
    }
    int waited = 0;
    while (p.state() != QProcess::NotRunning && waited < 1500) {
        if (cancel.load()) {
            p.kill();
            p.waitForFinished(200);
            return {};
        }
        if (p.waitForFinished(50))
            break;
        waited += 50;
    }
    if (p.state() == QProcess::NotRunning && p.exitStatus() == QProcess::NormalExit && p.exitCode() == 0) {
        if (usedSudo)
            *usedSudo = true;
        return p.readAllStandardOutput();
    }
    if (p.state() == QProcess::NotRunning && p.readAllStandardError().contains("sudo:"))
        sudoRefused = true;                  // sudo itself refused (not cat: the thread may just have ended)
    p.kill();
    p.waitForFinished(200);
    return {};
}

// Other processes that have the same pipe / file open (the far end of a pipe).
QVector<int> holdersOf(const QString &link, int notPid, const Snapshot &snap, bool wantWriters, bool wantReaders,
                       const std::atomic<bool> &cancel)
{
    QVector<int> out;
    const QByteArray target = link.toUtf8();
    for (const ProcRec &p : snap.procs) {
        if (cancel.load())
            break;
        if (p.pid == notPid || p.kernel || !p.mine)
            continue;
        const QString dirPath = QStringLiteral("/proc/%1/fd").arg(p.pid);
        DIR *dir = ::opendir(dirPath.toUtf8().constData());
        if (!dir)
            continue;
        while (const struct dirent *e = ::readdir(dir)) {
            if (e->d_name[0] == '.')
                continue;
            char buf[512];
            const ssize_t n = ::readlinkat(::dirfd(dir), e->d_name, buf, sizeof buf - 1);
            if (n != target.size() || memcmp(buf, target.constData(), n) != 0)
                continue;
            if (wantWriters != wantReaders) {
                const QByteArray info = U::slurp(QStringLiteral("/proc/%1/fdinfo/%2").arg(p.pid).arg(QString::fromLatin1(e->d_name)), 512);
                const int at = info.indexOf("flags:");
                const int mode = at >= 0 ? int(info.mid(at + 6).trimmed().split('\n').value(0).toLong(nullptr, 8) & 3) : 2;
                if ((wantWriters && mode == 0) || (wantReaders && mode == 1))
                    continue;
            }
            out << p.pid;
            break;
        }
        ::closedir(dir);
    }
    return out;
}

Wait analyzeThread(int pid, int tid, const Snapshot &snap, bool *usedSudo, bool &sudoRefused, const std::atomic<bool> &cancel)
{
    Wait w;
    if (cancel.load())
        return w;
    const QByteArray stat = U::slurp(QStringLiteral("/proc/%1/task/%2/stat").arg(pid).arg(tid), 1024);
    const int close = stat.lastIndexOf(')');
    const char state = close > 0 && close + 2 < stat.size() ? stat[close + 2] : '?';
    if (state == 'R') {
        w.summary = QStringLiteral("Running");
        return w;
    }
    if (state == 'T' || state == 't') {
        w.summary = state == 'T' ? QStringLiteral("Suspended (stopped by a signal); resume it to let it continue") : QStringLiteral("Stopped by a debugger");
        w.blocked = true;
        return w;
    }
    if (state == 'Z') {
        w.summary = QStringLiteral("Ended; waiting for its parent to collect it");
        return w;
    }
    const QString wchan = QString::fromLatin1(U::slurp(QStringLiteral("/proc/%1/task/%2/wchan").arg(pid).arg(tid), 128)).trimmed();
    const QByteArray sc = readPriv(QStringLiteral("/proc/%1/task/%2/syscall").arg(pid).arg(tid), usedSudo, sudoRefused, cancel).trimmed();
    if (cancel.load())
        return w;
    if (state == 'D') {
        w.summary = QStringLiteral("Waiting for the disk or a device (uninterruptible)") + (wchan.isEmpty() || wchan == QLatin1String("0") ? QString() : QStringLiteral(" in %1").arg(wchan));
        w.blocked = true;
        return w;
    }
    if (sc.isEmpty() || sc == "running") {
        w.summary = sc.isEmpty() ? QStringLiteral("Sleeping (details not available: reading them needs administrator rights)") : QStringLiteral("Running");
        return w;
    }
    const QList<QByteArray> f = sc.split(' ');
    const int nr = f.value(0).toInt();
    const qulonglong a0 = f.value(1).toULongLong(nullptr, 16), a1 = f.value(2).toULongLong(nullptr, 16);
    const SysName *sn = nullptr;
    for (const SysName &s : kSys)
        if (s.nr == nr)
            sn = &s;
    const QString call = sn ? QString::fromLatin1(sn->name) : QStringLiteral("system call %1").arg(nr);
    const int kind = sn ? sn->kind : 0;
    if (kind == 2) {
        for (const ProcRec &p : snap.procs)
            if (p.ppid == pid)
                w.blockers << p.pid;
        w.summary = w.blockers.isEmpty() ? QStringLiteral("Waiting for a child process to end (%1)").arg(call)
                                         : QStringLiteral("Waiting for %1 child process%2 to end (%3)").arg(w.blockers.size()).arg(w.blockers.size() > 1 ? "es" : "").arg(call);
        w.blocked = !w.blockers.isEmpty();
    } else if (kind == 3) {
        w.summary = QStringLiteral("Waiting for a lock or a signal from another thread (futex)");
    } else if (kind == 4) {
        w.summary = QStringLiteral("Idle: waiting for events (%1)").arg(call);
    } else if (kind == 5) {
        w.summary = QStringLiteral("Sleeping on a timer or waiting for a signal (%1)").arg(call);
    } else if (kind == 1 || kind == 6) {
        const QString link = QFile::symLinkTarget(QStringLiteral("/proc/%1/fd/%2").arg(pid).arg(a0));
        QString raw;
        {
            char buf[512];
            const ssize_t n = ::readlink(QStringLiteral("/proc/%1/fd/%2").arg(pid).arg(a0).toUtf8().constData(), buf, sizeof buf - 1);
            if (n > 0)
                raw = QString::fromUtf8(buf, int(n));
        }
        const bool reading = call.startsWith(QLatin1String("read")) || call.startsWith(QLatin1String("recv")) || call == QLatin1String("pread64") || call == QLatin1String("accept") || call == QLatin1String("accept4");
        if (kind == 6) {
            const bool waits = call == QLatin1String("flock") || a1 == 7 || a1 == 38;
            struct stat sb{};
            if (waits && ::stat(QStringLiteral("/proc/%1/fd/%2").arg(pid).arg(a0).toUtf8().constData(), &sb) == 0) {
                // /proc/locks: "1: FLOCK ADVISORY WRITE 1234 08:02:5377 0 EOF"
                const QByteArray locks = U::slurp(QStringLiteral("/proc/locks"), 1 << 18);
                const QByteArray ino = QByteArray(":") + QByteArray::number(qulonglong(sb.st_ino)) + ' ';
                for (const QByteArray &line : locks.split('\n')) {
                    if (!line.contains(ino) || line.contains("->"))
                        continue;
                    const QList<QByteArray> cols = line.simplified().split(' ');
                    const int holder = cols.value(4).toInt();
                    if (holder > 0 && holder != pid && !w.blockers.contains(holder))
                        w.blockers << holder;
                }
            }
            w.summary = waits ? QStringLiteral("Waiting for a file lock on %1").arg(raw.isEmpty() ? QStringLiteral("a file") : raw) : QStringLiteral("In %1 on %2").arg(call, raw);
            w.blocked = waits;
        } else if (raw.startsWith(QLatin1String("pipe:"))) {
            w.blockers = holdersOf(raw, pid, snap, reading, !reading, cancel);
            w.summary = reading ? QStringLiteral("Waiting to read from a pipe") : QStringLiteral("Waiting to write to a pipe (the reader is not taking the data)");
            w.blocked = true;
        } else if (raw.startsWith(QLatin1String("socket:"))) {
            w.summary = reading ? QStringLiteral("Waiting for data from a network or local connection (%1)").arg(call) : QStringLiteral("Waiting on a connection (%1)").arg(call);
        } else if (raw.startsWith(QLatin1String("/dev/pts/")) || raw.startsWith(QLatin1String("/dev/tty"))) {
            w.summary = reading ? QStringLiteral("Waiting for input from the terminal %1").arg(raw) : QStringLiteral("Writing to the terminal %1").arg(raw);
        } else {
            Q_UNUSED(link);
            w.summary = QStringLiteral("In %1 on %2").arg(call, raw.isEmpty() ? QStringLiteral("descriptor %1").arg(a0) : raw);
        }
    } else {
        w.summary = QStringLiteral("In %1").arg(call);
    }
    if (!wchan.isEmpty() && wchan != QLatin1String("0") && kind == 0)
        w.summary += QStringLiteral(" (%1)").arg(wchan);
    return w;
}

struct WaitNode {
    int pid = 0;
    QString threadLabel;        // non-empty for thread rows
    int threadCount = 0;
    bool ended = false;
    bool alreadyListed = false;
    QString status;
    QVector<WaitNode> children;
};

struct WaitJobResult {
    WaitNode root;
    bool anyBlocked = false;
    bool waitsForOthers = false;
};

WaitNode buildChain(int pid, const Snapshot &snap, QSet<int> &seen, int depth, bool *usedSudo,
                    bool &sudoRefused, bool *anyBlocked, const std::atomic<bool> &cancel)
{
    WaitNode node;
    node.pid = pid;
    if (cancel.load())
        return node;
    const ProcRec *p = snap.find(pid);
    if (!p) {
        node.ended = true;
        return node;
    }
    if (seen.contains(pid)) {
        node.alreadyListed = true;
        node.status = QStringLiteral("Already listed above");
        return node;
    }
    seen.insert(pid);
    // Main thread first; other threads are summarised when they wait on something specific.
    QStringList tids = QDir(QStringLiteral("/proc/%1/task").arg(pid)).entryList(QDir::Dirs | QDir::NoDotAndDotDot);
    std::sort(tids.begin(), tids.end(), [](const QString &a, const QString &b) { return a.toInt() < b.toInt(); });
    node.threadCount = tids.size();
    const Wait main = analyzeThread(pid, pid, snap, usedSudo, sudoRefused, cancel);
    node.status = main.summary;
    if (main.blocked && anyBlocked)
        *anyBlocked = true;
    QVector<int> next = main.blockers;
    int extra = 0, inspected = 0;
    for (const QString &t : std::as_const(tids)) {
        if (cancel.load() || extra >= 12 || inspected >= 32)
            break;
        const int tid = t.toInt();
        if (tid == pid)
            continue;
        ++inspected;
        const Wait w = analyzeThread(pid, tid, snap, usedSudo, sudoRefused, cancel);
        if (!w.blocked)
            continue;
        ++extra;
        const QString comm = QString::fromUtf8(U::slurp(QStringLiteral("/proc/%1/task/%2/comm").arg(pid).arg(tid), 64)).trimmed();
        WaitNode tn;
        tn.pid = pid;
        tn.threadLabel = QStringLiteral("Thread %1 (%2)").arg(tid).arg(comm);
        tn.status = w.summary;
        node.children.append(std::move(tn));
        for (int b : w.blockers)
            if (!next.contains(b))
                next << b;
    }
    if (depth < 5)
        for (int i = 0; i < next.size() && i < 12 && !cancel.load(); ++i)
            node.children.append(buildChain(next[i], snap, seen, depth + 1, usedSudo, sudoRefused, anyBlocked, cancel));
    return node;
}

void populateWaitTree(QTreeWidgetItem *parentItem, QTreeWidget *tree, const WaitNode &node, const Snapshot &snap, Core &core)
{
    auto *item = parentItem ? new QTreeWidgetItem(parentItem) : new QTreeWidgetItem(tree);
    item->setData(0, Qt::UserRole, node.pid);
    if (!node.threadLabel.isEmpty()) {
        item->setText(0, node.threadLabel);
        item->setText(1, node.status);
        return;
    }
    if (node.ended) {
        item->setText(0, QStringLiteral("PID %1 (ended)").arg(node.pid));
        return;
    }
    const ProcRec *p = snap.find(node.pid);
    QString title = p ? QStringLiteral("%1 (PID %2)").arg(core.apps.identify(*p).name).arg(node.pid)
                      : QStringLiteral("PID %1").arg(node.pid);
    if (node.threadCount > 1)
        title += QStringLiteral(", %1 threads").arg(node.threadCount);
    item->setText(0, title);
    item->setText(1, node.status);
    for (const WaitNode &child : node.children)
        populateWaitTree(item, tree, child, snap, core);
    item->setExpanded(true);
}

} // namespace

void analyzeWaitChain(QWidget *parent, Core &core, int pid)
{
    if (!core.snap || !core.snap->find(pid)) {
        info(parent, QStringLiteral("Analyze wait chain"), QStringLiteral("This process has already ended."));
        return;
    }
    auto *d = new QDialog(parent);
    d->setAttribute(Qt::WA_DeleteOnClose);
    d->setObjectName(QStringLiteral("waitChain"));
    d->setWindowTitle(QStringLiteral("Analyze wait chain"));
    d->resize(Theme::fitToScreen(parent, QSize(Theme::P(820), Theme::P(440))));
    auto *lay = new QVBoxLayout(d);
    auto *head = new QLabel;
    head->setObjectName(QStringLiteral("summary"));
    head->setWordWrap(true);
    lay->addWidget(head);
    auto *tree = new QTreeWidget;
    tree->setObjectName(QStringLiteral("chain"));
    tree->setHeaderLabels({QStringLiteral("Process"), QStringLiteral("Waiting for")});
    tree->setRootIsDecorated(true);
    tree->header()->resizeSection(0, Theme::P(310));
    tree->setIndentation(Theme::P(20));
    lay->addWidget(tree, 1);
    auto *row = new QHBoxLayout;
    auto *refresh = new QPushButton(QStringLiteral("Refresh"));
    auto *end = new QPushButton(QStringLiteral("End process"));
    end->setObjectName(QStringLiteral("endProcess"));
    auto *closeBtn = new QPushButton(QStringLiteral("Close"));
    closeBtn->setObjectName(QStringLiteral("yes"));
    row->addWidget(refresh);
    row->addStretch(1);
    row->addWidget(end);
    row->addWidget(closeBtn);
    lay->addLayout(row);

    struct JobState {
        std::shared_ptr<std::atomic<bool>> cancel = std::make_shared<std::atomic<bool>>(false);
        uint64_t gen = 0;
    };
    auto state = std::make_shared<JobState>();
    QObject::connect(d, &QObject::destroyed, d, [state] {
        state->cancel->store(true);
    });

    Core *c = &core;
    auto fill = [d, head, tree, refresh, end, c, pid, state] {
        state->cancel->store(true);
        state->cancel = std::make_shared<std::atomic<bool>>(false);
        const uint64_t myGen = ++state->gen;
        auto cancel = state->cancel;

        tree->clear();
        end->setEnabled(false);
        const SnapshotPtr snap = c->snap;
        if (!snap)
            return;
        head->setText(QStringLiteral("Analyzing wait chain..."));
        refresh->setEnabled(false);
        const bool noSudo = qEnvironmentVariableIntValue("NFUA_TASKMGR_NO_SUDO") != 0;
        const int testDelayMs = qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST")
            ? qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST_WAITCHAIN_DELAY_MS") : 0;

        auto *res = new WaitJobResult;
        g_activeJobs.fetch_add(1);
        notifyBusy();
        QThread *worker = QThread::create([pid, snap, noSudo, testDelayMs, cancel, res] {
            if (testDelayMs > 0) {
                for (int elapsed = 0; elapsed < testDelayMs && !cancel->load(); elapsed += 50)
                    QThread::msleep(static_cast<unsigned long>(qMin(50, testDelayMs - elapsed)));
            }
            if (cancel->load())
                return;
            QSet<int> seen;
            bool usedSudo = false;
            bool sudoRefused = noSudo;
            res->root = buildChain(pid, *snap, seen, 0, &usedSudo, sudoRefused, &res->anyBlocked, *cancel);
            for (const WaitNode &child : res->root.children)
                if (child.pid != pid)
                    res->waitsForOthers = true;
        });
        QPointer<QDialog> guard(d);
        QObject::connect(worker, &QThread::finished, qApp, [worker, res, guard, head, tree, refresh, end, c, pid, snap, state, myGen, cancel] {
            g_activeJobs.fetch_sub(1);
            notifyBusy();
            worker->deleteLater();
            if (!guard || myGen != state->gen || cancel->load()) {
                delete res;
                return;
            }
            tree->clear();
            populateWaitTree(nullptr, tree, res->root, *snap, *c);
            const ProcRec *p = snap->find(pid);
            const QString name = p ? c->apps.identify(*p).name : QString::number(pid);
            head->setText(res->waitsForOthers ? QStringLiteral("\"%1\" is waiting for another process. The processes below it in the tree are the ones it waits for; ending one of them may let it continue.").arg(name)
                          : res->anyBlocked ? QStringLiteral("\"%1\" is held up, but not by another process.").arg(name)
                                            : QStringLiteral("\"%1\" is not waiting for another process.").arg(name));
            refresh->setEnabled(true);
            end->setEnabled(false);
            delete res;
        });
        worker->start();
    };
    QObject::connect(refresh, &QPushButton::clicked, d, fill);
    QObject::connect(closeBtn, &QPushButton::clicked, d, &QDialog::close);
    QObject::connect(tree, &QTreeWidget::currentItemChanged, d, [=](QTreeWidgetItem *it) { end->setEnabled(it != nullptr); });
    QObject::connect(end, &QPushButton::clicked, d, [=] {
        const QTreeWidgetItem *it = tree->currentItem();
        const ProcRec *p = it && c->snap ? c->snap->find(it->data(0, Qt::UserRole).toInt()) : nullptr;
        if (!p)
            return;
        const Ident &id = c->apps.identify(*p);
        EndRequest req;
        req.targets << Ctl::Target{p->pid, p->start, p->uid, p->name, p->exe, p->cgroup};
        req.title = id.name;
        req.critical = id.critical || id.sessionPart;
        req.hasSelf = p->pid == ::getpid();
        if (endTask(d, *c, req))
            QTimer::singleShot(700, d, fill);
    });
    fill();
    d->show();
}

} // namespace Act
