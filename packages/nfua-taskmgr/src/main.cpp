// Task Manager for Xfce.
//
// One process per user: the first launch opens the window and stays loaded after the window
// is closed (so the hotkey opens it instantly and App history keeps counting); every later
// launch only passes a short command to it over a Unix socket and exits.
#include "cpuread.h"
#include "displaywait.h"
#include "drm.h"
#include "core.h"
#include "mainwindow.h"
#include "procctl.h"
#include "theme.h"
#include "util.h"
#include <QApplication>
#include <QSocketNotifier>
#include <QElapsedTimer>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QFontDatabase>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSettings>
#include <QMenu>
#include <QMouseEvent>
#include <QPointingDevice>
#include <cerrno>
#include <csignal>
#include <malloc.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <vector>

#define TM_VERSION "1.0"

static qint64 nowNs()
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return qint64(ts.tv_sec) * 1000000000LL + ts.tv_nsec;
}

// The instance socket: $XDG_RUNTIME_DIR/nfua/taskmgr/instance[-<instance>].sock (the library's
// runtime folder). A copy started before the clean-up listens on $XDG_RUNTIME_DIR/<old>[-<instance>].sock:
// a launch that finds nobody on the new one asks that one too, so the two never run side by side
// (one copy, one tray graph) until the old one is restarted. MainWindow::socketPath() names the same file.
static std::string g_oldSock;
static std::string socketPathEarly()
{
    const char *dir = getenv("XDG_RUNTIME_DIR");
    const char *inst = getenv("NFUA_TASKMGR_INSTANCE");
    const std::string base = dir && *dir ? dir : "/tmp";
    const std::string tail = inst && *inst ? std::string("-") + inst : std::string();
    const QStringList olds = U::legacyNames(QStringLiteral("folder"), QStringLiteral("nfua-taskmgr"));
    if (!olds.isEmpty())
        g_oldSock = base + "/" + olds.first().toStdString() + tail + ".sock";
    const std::string folder = base + "/nfua/taskmgr";
    ::mkdir((base + "/nfua").c_str(), 0700);
    ::mkdir(folder.c_str(), 0700);
    return folder + "/instance" + tail + ".sock";
}

static bool isOurProcess(pid_t pid)
{
    char link[64], exe[512];
    snprintf(link, sizeof link, "/proc/%d/exe", int(pid));
    const ssize_t n = ::readlink(link, exe, sizeof exe - 1);
    if (n <= 0)
        return false;
    exe[n] = 0;
    if (strstr(exe, "nfua-taskmgr") != nullptr)
        return true;
    for (const QString &old : U::legacyNames(QStringLiteral("command"), QStringLiteral("nfua-taskmgr")))
        if (strstr(exe, qPrintable(old)) != nullptr)
            return true;
    return false;
}

static char procStateChar(pid_t pid)
{
    char path[64], buf[1024];
    snprintf(path, sizeof path, "/proc/%d/stat", int(pid));
    if (U::readFile(path, buf, sizeof buf) <= 0)
        return '\0';
    const char *close = strrchr(buf, ')');
    return (close && close[1] == ' ' && close[2]) ? close[2] : '\0';
}

static bool busyFileActive(const std::string &busyPath, pid_t pid)
{
    const int fd = ::open(busyPath.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return false;
    char buf[64]{};
    const ssize_t n = ::read(fd, buf, sizeof buf - 1);
    ::close(fd);
    if (n <= 0)
        return false;
    buf[n] = '\0';
    return atol(buf) == long(pid);
}

// Passes `cmd` to the running instance. 0 = done (reply in *reply), 1 = nobody is running,
// 2 = the running copy was frozen and has been removed.
static int askOne(const std::string &path, const std::string &cmd, std::string *reply)
{
    const int fd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return 1;
    struct sockaddr_un addr{};
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, path.c_str(), sizeof addr.sun_path - 1);
    if (::connect(fd, reinterpret_cast<struct sockaddr *>(&addr), sizeof addr) != 0) {
        ::close(fd);
        return 1;
    }
    struct ucred cred{};
    socklen_t len = sizeof cred;
    ::getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &len);   // works even when the other side is frozen
    const std::string line = cmd + "\n";
    if (::send(fd, line.data(), line.size(), MSG_NOSIGNAL) < 0) {
        ::close(fd);
        return 1;
    }
    // A healthy instance answers within milliseconds (showing the window: after its first
    // paint). No answer in 2.5 s = frozen, UNLESS a modal/background analysis job is active
    // and the process is not stopped/dead.
    std::string data;
    const qint64 deadline = nowNs() + 2500000000LL;
    bool closed = false;
    auto readMore = [&](int waitMs) -> bool {
        struct pollfd pfd{fd, POLLIN, 0};
        if (::poll(&pfd, 1, waitMs) <= 0)
            return false;
        char buf[65536];
        const ssize_t n = ::recv(fd, buf, sizeof buf, 0);
        if (n <= 0) {
            closed = true;
            return false;
        }
        data.append(buf, size_t(n));
        return true;
    };
    while (data.find('\n') == std::string::npos && !closed) {
        const int left = int((deadline - nowNs()) / 1000000);
        if (left <= 0)
            break;
        readMore(left);
    }
    const std::string busyPath = path + ".busy";
    if (data.empty() && !closed && cred.pid > 0 && isOurProcess(cred.pid)) {
        const qint64 busyDeadline = nowNs() + 15000000000LL;
        while (data.find('\n') == std::string::npos && !closed && nowNs() < busyDeadline) {
            const char st = procStateChar(cred.pid);
            if (st == 'T' || st == 't' || st == 'Z' || st == '\0' || !busyFileActive(busyPath, cred.pid))
                break;
            readMore(200);
        }
        if (data.empty() && !closed) {
            const char st = procStateChar(cred.pid);
            if (st != 'T' && st != 't' && st != 'Z' && st != '\0' && busyFileActive(busyPath, cred.pid)) {
                ::close(fd);
                *reply = "ok busy";
                return 0;                       // never SIGKILL an active modal/analysis instance
            }
        }
    }
    // Test replies can be long: read until the other side closes.
    while (!closed && data.find('\n') != std::string::npos) {
        if (!readMore(200))
            break;
    }
    ::close(fd);
    if (!data.empty()) {
        while (!data.empty() && (data.back() == '\n' || data.back() == '\r'))
            data.pop_back();
        *reply = data;
        return 0;
    }
    if (closed && cmd == "quit")
        return 0;
    if (cred.pid > 0 && isOurProcess(cred.pid)) {
        fprintf(stderr, "nfua-taskmgr: the running copy (PID %d) does not answer - replacing it\n", int(cred.pid));
        ::kill(cred.pid, SIGKILL);
        for (int i = 0; i < 80 && ::kill(cred.pid, 0) == 0; ++i)
            ::usleep(25000);
        ::unlink(path.c_str());
        ::unlink(busyPath.c_str());
        return 2;
    }
    return 1;
}

// The new socket first; nobody there: a copy started before the clean-up, on the old socket.
static int askInstance(const std::string &path, const std::string &cmd, std::string *reply)
{
    const int rc = askOne(path, cmd, reply);
    if (rc != 1 || g_oldSock.empty() || ::access(g_oldSock.c_str(), F_OK) != 0)
        return rc;
    return askOne(g_oldSock, cmd, reply);
}

static int g_signalFds[2] = {-1, -1};
static void onSignal(int)
{
    const int savedErrno = errno;
    const char b = 1;
    const ssize_t ignored = ::write(g_signalFds[0], &b, 1);
    (void) ignored;
    errno = savedErrno;
}

static void printHelp()
{
    printf("Usage: nfua-taskmgr [command]\n\n"
           "Task Manager for Xfce: processes, performance, app history, startup items, users, details, services.\n\n"
           "  (no command)      open the window; if it is open and active, close it (hotkey toggle)\n"
           "  --show [TAB]      open the window (TAB: processes, performance, history, startup, users, details, services)\n"
           "  --hide            close the window, keep running in the background\n"
           "  --hidden          start in the background without opening the window\n"
           "  --resident        autostart: start the kept-ready copy as the user unit nfua-taskmgr (\"Task Manager\n"
           "                    (kept ready)\") with this session's environment, unless one already runs\n"
           "  --quit            close the window and exit the background process\n"
           "  --restart         exit the running copy and start a new one with the window open (add --hidden: in the\n"
           "                    background); the new copy is the user unit nfua-taskmgr with the session's environment\n"
           "                    (old numbered units are stopped first)\n"
           "  --unit-plan       the systemctl / systemd-run commands --restart and --resident run, as JSON (read only)\n"
           "  --status          state and every option as JSON (read only); exit code 1 if not running\n"
           "  --gpu-list [MS]   the GPUs the kernel's DRM layer shows, as JSON (read only; MS: read the\n"
           "                    per-process engine use twice, MS apart)\n"
           "  --cpu-list [N]    the CPU facts the Performance page reads beyond /proc/stat (hybrid core kinds, clock\n"
           "                    averages per kind, package temperature, throttle counters), as JSON (read only;\n"
           "                    N: read N times, 1 s apart)\n"
           "  --disk-list       which disk holds which mount points and which is the system disk, as JSON (read\n"
           "                    only; LUKS / LVM / md volumes are followed down to their physical disks)\n"
           "  --get KEY         print one option\n"
           "  --set KEY VALUE   change one option (also KEY=VALUE); applies at once to the running copy\n"           "  --keys [--json]   the options --get / --set take, as the shell's common key table (--json: for editors;\n"
           "                    read only, no window, no display, nothing read or written)\n"
           "  -V, --version     print the version\n"
           "  -h, --help        this text\n\n"
           "Environment: NFUA_TASKMGR_NO_BOOST=1 (no raised priority), NFUA_TASKMGR_TIMING=1 (start-up time),\n"
           "             NFUA_TASKMGR_STALL_LOG=1 (report GUI stalls), NFUA_TASKMGR_INSTANCE=name (separate copy),\n"
           "             NFUA_DISPLAY_WAIT=S (wait up to S seconds for the X display at the start, default 8, 0 = off;\n"
           "             no display: one line and exit 75)\n");
}

// Fault finding: every mouse button, focus, activation and menu show/hide event, as Qt delivers it.
// ---- options from outside while no copy runs: straight to the settings file
static QVariant fileValue(const QString &key)
{
    const QSettings ini(U::Settings::configFile(), QSettings::IniFormat);
    if (key == QLatin1String("themeMode"))
        return U::Settings::themeModeOf(ini.value(QStringLiteral("themeMode")), ini.value(QStringLiteral("whiteMode")));
    return U::Settings::typed(key, ini.value(U::Settings::iniKey(key)));
}
static int offlineSetting(const std::string &cmd, int argc, char **argv)
{
    const QList<QByteArray> words = QByteArray::fromStdString(cmd).split(' ');
    const QString key = QString::fromUtf8(QByteArray::fromPercentEncoding(words.value(1)));
    QVariant v;
    if (U::Settings::iniKey(key).isEmpty()) {
        fprintf(stderr, "nfua-taskmgr: %s\n", qPrintable(U::Settings::check(key, QString(), &v)));
        return 2;
    }
    if (words.value(0) == "set") {
        const QString err = U::Settings::check(key, QString::fromUtf8(QByteArray::fromPercentEncoding(words.value(2))), &v);
        if (!err.isEmpty()) {
            fprintf(stderr, "nfua-taskmgr: %s\n", qPrintable(err));
            return 2;
        }
        if (key == QLatin1String("font") && !v.toString().isEmpty()) {   // must be an installed family ("" = the shell's UI font)
            qputenv("QT_QPA_PLATFORM", "offscreen");
            QGuiApplication gui(argc, argv);
            QString family;
            const QStringList all = QFontDatabase::families();
            for (const QString &f : all)
                if (f.compare(v.toString(), Qt::CaseInsensitive) == 0)
                    family = f;
            if (family.isEmpty()) {
                fprintf(stderr, "nfua-taskmgr: font '%s' is not installed\n", qPrintable(v.toString()));
                return 2;
            }
            v = family;
        }
        QDir().mkpath(QFileInfo(U::Settings::configFile()).path());
        QSettings ini(U::Settings::configFile(), QSettings::IniFormat);    // written through a temp file + rename
        ini.setValue(U::Settings::iniKey(key), v);
        if (key == QLatin1String("themeMode"))              // the two forms of one choice stay in step
            ini.setValue(QStringLiteral("whiteMode"), v.toString() == QLatin1String("light") || v.toString() == QLatin1String("white"));
        else if (key == QLatin1String("whiteMode"))
            ini.setValue(QStringLiteral("themeMode"), v.toBool() ? QStringLiteral("light") : QStringLiteral("dark"));
        ini.sync();
        if (ini.status() != QSettings::NoError) {
            fprintf(stderr, "nfua-taskmgr: cannot write %s\n", qPrintable(U::Settings::configFile()));
            return 3;
        }
    }
    printf("%s\n", qPrintable(U::Settings::text(fileValue(key))));
    return 0;
}

// ---- --restart: the new copy runs as its own systemd user unit with the session's environment
// (the old copy's, which was started at login), never the caller's shell or agent-session variables.
static bool dropFromUnitEnv(const std::string &name)
{
    static const char *drop[] = {"INVOCATION_ID", "JOURNAL_STREAM", "SYSTEMD_EXEC_PID", "MEMORY_PRESSURE_WATCH",
                                 "MEMORY_PRESSURE_WRITE", "NOTIFY_SOCKET", "MANAGERPID", "_"};
    if (name.empty() || U::isAgentEnvKey(name.c_str()))
        return true;
    for (const char *d : drop)
        if (name == d)
            return true;
    for (char c : name)
        if (!isalnum(static_cast<unsigned char>(c)) && c != '_')
            return true;
    return false;
}
// Fixed unit name (shell table notes/briefs/fixed-unit-names.md): nfua-taskmgr, "Task Manager (kept ready)".
// Old names it replaces: the numbered units of earlier versions.
static std::string unitName()
{
    std::string name = "nfua-taskmgr";
    if (const char *inst = getenv("NFUA_TASKMGR_INSTANCE")) {     // a separate copy (tests): its own unit
        std::string tail;
        for (const char *c = inst; *c; ++c)
            tail += isalnum(static_cast<unsigned char>(*c)) ? *c : '-';
        if (!tail.empty())
            name += "-" + tail;
    }
    return name;
}

// The unit's retry of a copy that found no X display (exit 75): tries in all, seconds between them.
constexpr int kUnitTries = 3;
constexpr int kRestartSec = 2;

// How long --resident / --restart wait for the unit's copy to answer: 5 s as before, plus, when that
// copy waits for the X display (xcb, $NFUA_DISPLAY_WAIT not 0), every try the unit may make. A copy
// that answers ends the wait at once, so on a working display nothing changes.
static double answerWaitSeconds(int argc, char **argv)
{
    double secs = 5;
    if (DisplayWait::platformIsX11(argc, argv)) {
        const double display = std::min(60.0, DisplayWait::waitSeconds());
        if (display > 0)
            secs += kUnitTries * display + (kUnitTries - 1) * kRestartSec;
    }
    return secs;
}

// The commands that start the kept-ready copy: stop + reset-failed the fixed unit and every old
// numbered one, then systemd-run under the fixed name. raw = the environment to give it (NUL-separated,
// the old copy's), empty = this process's own; agent-session and systemd's per-unit variables are dropped.
static std::vector<std::vector<std::string>> unitPlan(bool hidden, const QByteArray &raw, const std::string &self)
{
    std::vector<std::string> vars;
    if (!raw.isEmpty()) {
        for (const QByteArray &e : raw.split('\0'))
            if (!e.isEmpty())
                vars.push_back(e.toStdString());
    } else {
        for (char **e = environ; e && *e; ++e)
            vars.push_back(*e);
    }
    const std::string unit = unitName();
    std::vector<std::vector<std::string>> plan;
    // the old numbered units belong to the default copy only: a separate instance never stops them
    std::vector<std::string> names{unit + ".service"};
    if (!getenv("NFUA_TASKMGR_INSTANCE"))
        for (const QString &old : U::legacyNames(QStringLiteral("command"), QStringLiteral("nfua-taskmgr")))
            names.push_back(old.toStdString() + "-[0-9]*.service");
    for (const char *verb : {"stop", "reset-failed"}) {
        std::vector<std::string> c{"systemctl", "--user", "--quiet", verb};
        c.insert(c.end(), names.begin(), names.end());
        plan.push_back(c);
    }
    // A copy that finds no X display exits 75 (DisplayWait::require): the unit starts it again after
    // kRestartSec, at most kUnitTries starts in a minute (then it fails and is collected). Any other
    // exit, a crash too, is not restarted (as before).
    std::vector<std::string> args{"systemd-run", "--user", "--collect", "--quiet", "--unit=" + unit,
                                  "--description=Task Manager (kept ready)",
                                  "--property=RestartForceExitStatus=" + std::to_string(DisplayWait::ExTempFail),
                                  "--property=RestartSec=" + std::to_string(kRestartSec),
                                  "--property=StartLimitIntervalSec=60",
                                  "--property=StartLimitBurst=" + std::to_string(kUnitTries)};
    for (const std::string &v : vars) {
        const size_t eq = v.find('=');
        if (eq == std::string::npos || dropFromUnitEnv(v.substr(0, eq)))
            continue;
        args.push_back("--setenv=" + v);
    }
    args.push_back("--");
    args.push_back(self);
    args.push_back(hidden ? "--hidden" : "--show");
    plan.push_back(args);
    return plan;
}

static std::string selfExe()
{
    char exe[1024];
    const ssize_t n = ::readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0)
        return {};
    std::string self(exe, size_t(n));
    if (self.size() > 10 && self.compare(self.size() - 10, 10, " (deleted)") == 0)
        self.erase(self.size() - 10);                       // replaced by an update meanwhile: the new file
    return self;
}

static int runArgv(std::vector<std::string> args)
{
    std::vector<char *> av;
    for (std::string &a : args)
        av.push_back(a.data());
    av.push_back(nullptr);
    const pid_t child = ::fork();
    if (child < 0)
        return -1;
    if (child == 0) {
        ::execvp(av[0], av.data());
        _exit(127);
    }
    int st = 0;
    while (::waitpid(child, &st, 0) < 0 && errno == EINTR) {}
    return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}

static bool startAsUnit(long, bool hidden, const QByteArray &raw)
{
    if (getenv("NFUA_TASKMGR_TEST") || getenv("NFUA_TASKMGR_NO_UNIT"))
        return false;
    const std::string self = selfExe();
    if (self.empty())
        return false;
    const auto plan = unitPlan(hidden, raw, self);
    for (size_t i = 0; i + 1 < plan.size(); ++i)
        runArgv(plan[i]);                                   // stopping what is not there is fine
    return runArgv(plan.back()) == 0;
}

static bool answersWithin(const std::string &sock, double secs, std::string *reply)
{
    const qint64 end = nowNs() + qint64(secs * 1e9);
    do {
        if (askInstance(sock, "ping", reply) == 0)
            return true;
        ::usleep(50000);
    } while (nowNs() < end);
    return false;
}

class EventLog : public QObject {
public:
    EventLog(const QString &path, QObject *parent) : QObject(parent), file(path)
    {
        if (!file.open(QIODevice::WriteOnly | QIODevice::Append))
            fprintf(stderr, "nfua-taskmgr: cannot write the event log\n");
        clock.start();
    }
    bool eventFilter(QObject *o, QEvent *e) override
    {
        QByteArray line;
        switch (e->type()) {
        case QEvent::MouseButtonPress:
        case QEvent::MouseButtonRelease:
        case QEvent::MouseButtonDblClick: {
            auto *m = static_cast<QMouseEvent *>(e);
            line = QByteArray(e->type() == QEvent::MouseButtonPress ? "press" : e->type() == QEvent::MouseButtonRelease ? "release" : "dblclick")
                   + " button=" + QByteArray::number(int(m->button())) + " buttons=" + QByteArray::number(int(m->buttons()))
                   + " pos=" + QByteArray::number(m->position().x()) + "," + QByteArray::number(m->position().y())
                   + " global=" + QByteArray::number(m->globalPosition().x()) + "," + QByteArray::number(m->globalPosition().y())
                   + " source=" + QByteArray::number(int(m->source())) + " flags=" + QByteArray::number(int(m->flags()))
                   + " ts=" + QByteArray::number(qulonglong(m->timestamp()))
                   + " dev=" + (m->pointingDevice() ? m->pointingDevice()->name().toUtf8() + "/" + QByteArray::number(int(m->pointingDevice()->type())) : QByteArray("-"))
                   + " spont=" + QByteArray::number(int(e->spontaneous())) + " acc=" + QByteArray::number(int(e->isAccepted()));
            break;
        }
        case QEvent::Show: case QEvent::Hide: case QEvent::Close:
            if (!o->isWidgetType() || !static_cast<QWidget *>(o)->isWindow())
                return false;
            line = e->type() == QEvent::Show ? "show" : e->type() == QEvent::Hide ? "hide" : "close";
            break;
        case QEvent::WindowActivate: line = "windowActivate"; break;
        case QEvent::WindowDeactivate: line = "windowDeactivate"; break;
        case QEvent::FocusIn: line = "focusIn reason=" + QByteArray::number(int(static_cast<QFocusEvent *>(e)->reason())); break;
        case QEvent::FocusOut: line = "focusOut reason=" + QByteArray::number(int(static_cast<QFocusEvent *>(e)->reason())); break;
        case QEvent::ApplicationStateChange: line = "appState " + QByteArray::number(int(QGuiApplication::applicationState())); break;
        case QEvent::TabletPress: case QEvent::TabletRelease: line = "TABLET " + QByteArray::number(int(e->type())); break;
        case QEvent::TouchBegin: case QEvent::TouchEnd: case QEvent::TouchCancel: line = "TOUCH " + QByteArray::number(int(e->type())); break;
        case QEvent::Leave: case QEvent::Enter:
            if (!o->isWindowType())
                return false;
            line = e->type() == QEvent::Enter ? "enter" : "leave";
            break;
        case QEvent::UngrabMouse: line = "ungrabMouse"; break;
        case QEvent::GrabMouse: line = "grabMouse"; break;
        default: return false;
        }
        file.write(QByteArray::number(clock.elapsed() / 1000.0, 'f', 3) + " " + line + "  -> " + o->metaObject()->className()
                   + (o->objectName().isEmpty() ? QByteArray() : "#" + o->objectName().toUtf8())
                   + (qobject_cast<QMenu *>(o) ? " \"" + static_cast<QMenu *>(o)->title().toUtf8() + "\"" : QByteArray()) + "\n");
        file.flush();
        return false;
    }
private:
    QFile file;
    QElapsedTimer clock;
};

// --gpu-list [MS]: the cards, their sysfs numbers and (read twice MS apart) per-process engine use
// from fdinfo. NVIDIA numbers come from the helper only while the window runs, not here.
QByteArray diskProbe();   // tab_perf.cpp

static QJsonObject drmCardJson(const DrmCard &c)
{
    auto n = [](double v) { return std::isnan(v) ? QJsonValue() : QJsonValue(v); };
    QJsonObject j;
    j["card"] = c.card;
    j["slot"] = c.slot;
    j["vendor"] = QStringLiteral("0x%1").arg(c.vendor, 4, 16, QLatin1Char('0'));
    j["device"] = QStringLiteral("0x%1").arg(c.device, 4, 16, QLatin1Char('0'));
    j["revision"] = QStringLiteral("0x%1").arg(c.revision, 2, 16, QLatin1Char('0'));
    j["driver"] = c.driver;
    j["name"] = c.name;
    j["bootVga"] = c.bootVga;
    j["power"] = QString::fromStdString(c.power);
    j["asleep"] = c.asleep();
    j["busy"] = n(c.busy);
    j["vramUsedKb"] = n(c.vramUsedKb);
    j["vramTotalKb"] = n(c.vramTotalKb);
    j["gttUsedKb"] = n(c.gttUsedKb);
    j["gttTotalKb"] = n(c.gttTotalKb);
    j["tempC"] = n(c.tempC);
    j["powerW"] = n(c.powerW);
    j["powerCapW"] = n(c.powerCapW);
    j["fanPct"] = n(c.fanPct);
    j["gfxMHz"] = n(c.gfxMHz);
    j["gfxIdle"] = c.gfxIdle;
    j["memMHz"] = n(c.memMHz);
    j["pcieGen"] = c.pcieGen;
    j["pcieWidth"] = c.pcieWidth;
    j["clientsSeen"] = c.clientsSeen;
    j["enginesSeen"] = c.enginesSeen;
    j["pmu"] = QString::fromStdString(c.pmu);
    j["clientSharedKb"] = n(c.clientSharedKb);
    QJsonObject thr;
    for (const auto &[reason, on] : c.throttleNow)
        thr[QString::fromStdString(reason)] = on;
    j["throttle"] = c.throttle.empty() ? QJsonValue() : QJsonValue(thr);
    QJsonArray eng;
    for (float e : c.engines)
        eng.append(e);
    j["engines"] = eng;
    return j;
}

static QByteArray drmProbe(int ms)
{
    DrmReader r;
    QElapsedTimer t;
    t.start();
    QJsonObject o;
    // Tests only (NFUA_TASKMGR_TEST=1): NFUA_TASKMGR_TEST_DRM_STEPS="o,wh,h" runs one update per
    // step, 12 simulated seconds apart (past the 10 s card clock), o = window open, h = hidden;
    // "w" first = wait until the test removes $NFUA_GPU_ROOT/step-wait (it changes the tree then).
    const QByteArray steps = getenv("NFUA_TASKMGR_TEST") ? qgetenv("NFUA_TASKMGR_TEST_DRM_STEPS") : QByteArray();
    if (!steps.isEmpty()) {
        QByteArray rootDir = qgetenv("NFUA_GPU_ROOT");
        if (!rootDir.endsWith('/'))
            rootDir += '/';
        const QByteArray flag = rootDir + "step-wait";
        QJsonArray out;
        double now = 0.001;
        for (const QByteArray &step : steps.split(',')) {
            if (step.startsWith('w')) {
                if (FILE *f = fopen(flag.constData(), "w"))
                    fclose(f);
                for (int i = 0; i < 1000 && ::access(flag.constData(), F_OK) == 0; ++i)
                    ::usleep(20000);
            }
            r.update(now, false, step.endsWith('h'));
            now += 12;
            QJsonObject st;
            QJsonArray cs;
            for (const DrmCard &c : r.cards())
                cs.append(drmCardJson(c));
            st["cards"] = cs;
            st["cardScans"] = r.cardScans;
            st["idsLookups"] = r.idsLookups;
            st["nvidia"] = r.nvidiaPresent();
            st["nvidiaAsleep"] = r.nvidiaAsleep();
            out.append(st);
        }
        o["steps"] = out;
        return QJsonDocument(o).toJson(QJsonDocument::Compact);
    }
    r.update(0.001, true);
    if (ms > 0) {
        ::usleep(useconds_t(ms) * 1000);
        r.update(0.001 + t.nsecsElapsed() / 1e9, true);
    }
    QJsonArray cards;
    for (const DrmCard &c : r.cards()) {
        QJsonObject j = drmCardJson(c);
        if (const PmuSource *p = r.pmuOf(c.slot))      // old i915: where the engine numbers come from, or why none
            j["pmuWhy"] = QString::fromStdString(p->why);
        cards.append(j);
    }
    o["cards"] = cards;
    o["pmuHelper"] = QString::fromStdString(r.pmuHelper());
    QJsonObject procs;
    for (const auto &[pid, u] : r.procUse()) {
        QJsonObject j;
        j["card"] = u.card;
        j["busy"] = u.busy;
        j["engine"] = u.engine;
        j["vramKb"] = double(u.vramKb);
        j["sharedKb"] = double(u.sharedKb);
        procs[QString::number(pid)] = j;
    }
    o["procs"] = procs;
    o["nvidia"] = r.nvidiaPresent();
    o["nvidiaAsleep"] = r.nvidiaAsleep();
    QJsonArray nvOnly;                             // NVIDIA GPUs of proc/driver/nvidia/gpus without a DRM card
    for (const DrmReader::NvOnly &g : r.nvidiaWithoutCard())
        nvOnly.append(QJsonObject{{"slot", g.slot}, {"power", QString::fromStdString(g.power)}, {"asleep", g.asleep()}});
    o["nvidiaWithoutCard"] = nvOnly;
    o["drmFds"] = r.drmFdCount;
    o["fdScanMs"] = r.lastFdScanMs;
    o["updateMs"] = r.lastScanMs;
    o["cardScans"] = r.cardScans;
    o["idsLookups"] = r.idsLookups;
    return QJsonDocument(o).toJson(QJsonDocument::Compact);
}

// --cpu-list [N]: what CpuReader makes of $NFUA_SYSROOT (default /): read N times, 1 s apart
// (later readings show what is read again and what was looked up once).
static QByteArray cpuProbe(int reads)
{
    CpuReader r;
    QJsonArray steps;
    std::vector<char> buf(1 << 17);
    CpuReader::StatSample prevStat;
    bool statChecked = false, haveStat = false;
    for (int i = 0; i < qBound(1, reads, 30); ++i) {
        if (i)
            ::usleep(1000000);
        QJsonObject st;
        CpuReader::Speeds sp;
        if (U::readFile(CpuReader::path("/proc/cpuinfo").c_str(), buf.data(), buf.size()) > 0)
            sp = r.speeds(buf.data());
        std::vector<float> coreBusy;
        if (!statChecked || haveStat) {
            const bool ok = U::readFile(CpuReader::path("/proc/stat").c_str(), buf.data(), buf.size()) > 0;
            statChecked = true;
            haveStat = ok;
            if (ok) {
                CpuReader::StatSample cur = CpuReader::parseStat(buf.data());
                if (!prevStat.byId.empty())
                    coreBusy = CpuReader::busyById(prevStat, cur);
                prevStat = std::move(cur);
            }
        }
        st["mhz"] = sp.all;
        st["mhzP"] = sp.p;
        st["mhzE"] = sp.e;
        st["mhzPMax"] = sp.pMax;
        st["mhzEMax"] = sp.eMax;
        st["mhzHeadline"] = CpuReader::headlineMhz(sp, coreBusy);
        const CpuReader::Throttle th = r.throttle(i, true);
        st["throttle"] = th.state;
        st["throttlePackage"] = double(th.package);
        st["throttleCore"] = double(th.core);
        const float t = r.temperature();
        st["tempC"] = std::isnan(t) ? QJsonValue() : QJsonValue(t);
        steps.append(st);
    }
    QJsonObject o = steps.last().toObject();
    QJsonArray kinds;
    for (char k : r.kinds())
        kinds.append(int(k));
    o["kinds"] = kinds;
    o["hybrid"] = r.hybrid();
    o["kindReads"] = r.kindReads;
    o["tempSensor"] = QString::fromStdString(r.tempSensor());
    o["sensorScans"] = r.sensorScans;
    o["throttleScans"] = r.throttleScans;
    o["steps"] = steps;
    return QJsonDocument(o).toJson(QJsonDocument::Compact);
}

// Started under an old command (a link to nfua-taskmgr until the rename's clean-up): start over once under the
// rename's clean-up; Xfce hotkeys and other apps may still call it): start over once under the
// program's own name, so the process name, its command line and the window class are
// nfua-taskmgr whichever name was called. Only when the program file itself is nfua-taskmgr.
static void reexecUnderOwnName(char *argv[])
{
    char exe[1024];
    const ssize_t n = ::readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0 || !argv[0])
        return;
    exe[n] = 0;
    const char *base = strrchr(exe, '/');
    base = base ? base + 1 : exe;
    const char *called = strrchr(argv[0], '/');
    called = called ? called + 1 : argv[0];
    if (strcmp(base, "nfua-taskmgr") != 0 || strcmp(called, "nfua-taskmgr") == 0)
        return;
    argv[0] = exe;
    ::execv(exe, argv);                             // on failure: just go on under the called name
}

int main(int argc, char *argv[])
{
    // First of all: every mode writes to pipes (the GPU / PMU helpers, also --gpu-list's PMU probe,
    // a closed stdout). A reader that went away gives EPIPE, never a SIGPIPE death.
    ::signal(SIGPIPE, SIG_IGN);
    reexecUnderOwnName(argv);
    const qint64 started = nowNs();
    std::string cmd = "toggle";
    bool startHidden = false, restart = false, clientOnly = false, resident = false, unitPlanOnly = false;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "-h" || a == "--help") {
            printHelp();
            return 0;
        }
        if (a == "-V" || a == "--version") {
            printf("Task Manager (nfua-taskmgr) " TM_VERSION "\n");
            return 0;
        }
        if (a == "--keys") {                               // the key table: pure, before anything else is looked at
            if (i + 1 == argc) {
                printf("%s\n", U::Settings::keysTable().constData());
                return 0;
            }
            if (i + 2 == argc && strcmp(argv[i + 1], "--json") == 0) {
                printf("%s\n", U::Settings::keysJson().constData());
                return 0;
            }
            fprintf(stderr, "nfua-taskmgr: usage: nfua-taskmgr --keys [--json]\n");
            return 2;
        }
        if (a == "--save-icon" && i + 1 < argc) {          // used by install.py: the app icon as a PNG
            qputenv("QT_QPA_PLATFORM", "offscreen");
            QGuiApplication gui(argc, argv);
            return Theme::appIcon().pixmap(256, 256).save(QString::fromLocal8Bit(argv[i + 1])) ? 0 : 1;
        }
        if (a == "--tray-render" && i + 2 < argc) {        // tests: the tray meter at SIZE for a history "v,v,..." (oldest first)
            qputenv("QT_QPA_PLATFORM", "offscreen");
            QGuiApplication gui(argc, argv);
            const QString out = QString::fromLocal8Bit(argv[i + 1]);
            const int size = i + 3 < argc ? atoi(argv[i + 3]) : 32;
            Ring cpu;
            for (const QByteArray &v : QByteArray(argv[i + 2]).split(','))
                if (!v.isEmpty())
                    cpu.push(v.toFloat());
            return size >= 8 && size <= 256 && trayMeter(size, cpu).save(out) ? 0 : 1;
        }
        if (a == "--show") {
            cmd = "show";
            if (i + 1 < argc && argv[i + 1][0] != '-')
                cmd += std::string(" ") + argv[++i];
        } else if (a == "--hide") {
            cmd = "hide";
            clientOnly = true;
        } else if (a == "--quit") {
            cmd = "quit";
            clientOnly = true;
        } else if (a == "--status") {
            cmd = "status";
            clientOnly = true;
        } else if (a == "--hidden") {
            startHidden = true;
            cmd = "ping";
        } else if (a == "--restart") {
            restart = true;
        } else if (a == "--resident") {                // autostart: the kept-ready copy as unit nfua-taskmgr
            resident = true;
            startHidden = true;
            cmd = "ping";
        } else if (a == "--unit-plan") {               // read only: the commands --restart / --resident run, as JSON
            unitPlanOnly = true;
        } else if (a == "--region-sample" && i + 1 < argc) {   // tests: what a locale's format prints, as JSON
            const qint64 secs = i + 2 < argc ? QByteArray(argv[i + 2]).toLongLong() : 1794665109;
            fputs(QJsonDocument(U::Region::sample(QString::fromLocal8Bit(argv[i + 1]), secs)).toJson(QJsonDocument::Compact).constData(), stdout);
            fputc('\n', stdout);
            return 0;
        } else if (a == "--gpu-list") {                    // read only: the GPUs the DRM reader sees, as JSON
            const int ms = i + 1 < argc && argv[i + 1][0] != '-' ? atoi(argv[++i]) : 0;
            fputs(drmProbe(ms).constData(), stdout);
            fputc('\n', stdout);
            return 0;
        } else if (a == "--cpu-list") {                    // read only: the CPU reader's view, as JSON
            const int n = i + 1 < argc && argv[i + 1][0] != '-' ? atoi(argv[++i]) : 1;
            fputs(cpuProbe(n).constData(), stdout);
            fputc('\n', stdout);
            return 0;
        } else if (a == "--disk-list") {                   // read only: disk -> mount points and the system disk, as JSON
            fputs(diskProbe().constData(), stdout);
            fputc('\n', stdout);
            return 0;
        } else if (a == "--get" && i + 1 < argc) {
            cmd = "get " + QByteArray(argv[++i]).toPercentEncoding().toStdString();
            clientOnly = true;
        } else if (a == "--set" && i + 1 < argc) {       // --set KEY VALUE  or  --set KEY=VALUE
            QByteArray key = argv[++i], value;
            const int eq = key.indexOf('=');
            if (eq > 0) {
                value = key.mid(eq + 1);
                key.truncate(eq);
            } else if (i + 1 < argc) {
                value = argv[++i];
            } else {
                fprintf(stderr, "nfua-taskmgr: --set KEY VALUE\n");
                return 2;
            }
            cmd = "set " + key.toPercentEncoding().toStdString() + " " + value.toPercentEncoding().toStdString();
            clientOnly = true;
        } else if (a == "--get" || a == "--set") {
            fprintf(stderr, "nfua-taskmgr: %s KEY%s\n", a.c_str(), a == "--set" ? " VALUE" : "");
            return 2;
        } else if (a == "--test" && i + 1 < argc) {      // --test "<words>": forwarded to the test hook
            cmd = std::string("T ") + argv[++i];
            clientOnly = true;
        }
    }
    // Memory: two threads pass snapshots to each other, which otherwise leaves glibc holding
    // on to freed blocks. Bigger buffers go straight back to the system when freed.
    // Room for keeping one /proc descriptor per process open (see the sampler).
    struct rlimit nofile{};
    if (::getrlimit(RLIMIT_NOFILE, &nofile) == 0 && nofile.rlim_cur < 65536) {
        Ctl::originalNoFile = static_cast<long>(nofile.rlim_cur);
        nofile.rlim_cur = qMin<rlim_t>(nofile.rlim_max, 65536);
        ::setrlimit(RLIMIT_NOFILE, &nofile);
    }
    mallopt(M_ARENA_MAX, 2);
    mallopt(M_MMAP_THRESHOLD, 96 * 1024);
    mallopt(M_TRIM_THRESHOLD, 192 * 1024);
    if (unitPlanOnly) {
        QJsonArray out;
        for (const auto &one : unitPlan(startHidden, QByteArray(), selfExe())) {
            QJsonArray a;
            for (const std::string &x : one)
                a.append(QString::fromStdString(x));
            out.append(a);
        }
        fputs(QJsonDocument(out).toJson(QJsonDocument::Compact).constData(), stdout);
        fputc('\n', stdout);
        return 0;
    }
    const std::string sock = socketPathEarly();
    std::string reply;
    const bool setting = cmd.rfind("get ", 0) == 0 || cmd.rfind("set ", 0) == 0;
    if (resident && askInstance(sock, "ping", &reply) != 0 && startAsUnit(0, true, QByteArray())) {
        const double secs = answerWaitSeconds(argc, argv);
        if (answersWithin(sock, secs, &reply))          // until the unit's copy answers
            return 0;
        fprintf(stderr, "nfua-taskmgr: the kept-ready copy did not answer within %g s\n", secs);
        return 1;
    }
    if (restart) {
        long oldPid = 0;
        if (askInstance(sock, "status", &reply) == 0) {
            const size_t at = reply.find("\"pid\":");
            if (at != std::string::npos)
                oldPid = atol(reply.c_str() + at + 6);
        }
        // The session environment is read from the old copy before it goes.
        QByteArray keptEnv;
        if (oldPid > 0)
            keptEnv = U::slurp(QStringLiteral("/proc/%1/environ").arg(oldPid), 1 << 20);
        askInstance(sock, "quit", &reply);
        for (int i = 0; i < 100 && (::access(sock.c_str(), F_OK) == 0 || ::access(g_oldSock.c_str(), F_OK) == 0); ++i)
            ::usleep(20000);
        if (startAsUnit(keptEnv.isEmpty() ? 0 : -1, startHidden, keptEnv)) {
            const double secs = answerWaitSeconds(argc, argv);
            if (answersWithin(sock, secs, &reply))      // until the new copy answers
                return 0;
            fprintf(stderr, "nfua-taskmgr: the new copy did not answer within %g s\n", secs);
            return 1;
        }
        // No systemd user manager (or a test): this process becomes the new copy, without the caller's agent-session variables.
        std::vector<char *> clean;
        bool dirty = false;
        for (char **e = environ; e && *e; ++e) {
            if (U::isAgentEnvEntry(*e))
                dirty = true;
            else
                clean.push_back(*e);
        }
        clean.push_back(nullptr);
        if (dirty) {                                    // start over as a plain launch with the cleaned environment
            const std::string exeStr = selfExe();
            if (!exeStr.empty()) {
                std::vector<char> exeBuf(exeStr.begin(), exeStr.end());
                exeBuf.push_back('\0');
                char show[] = "--show", hidden[] = "--hidden";
                char *av[] = {exeBuf.data(), startHidden ? hidden : show, nullptr};
                ::execve(exeBuf.data(), av, clean.data());
            }
        }
        cmd = startHidden ? "ping" : "show";
    }
    // Only one process may become the instance: the lock decides between simultaneous launches.
    const std::string lockPath = sock + ".lock";
    int lockFd = -1;
    bool displayChecked = false;
    for (int attempt = 0; attempt < 60; ++attempt) {
        const int rc = askInstance(sock, cmd, &reply);
        if (rc == 0) {
            if (setting) {
                while (!reply.empty() && (reply.back() == '\n' || reply.back() == '\r'))
                    reply.pop_back();
                if (reply.rfind("ok", 0) != 0) {
                    fprintf(stderr, "nfua-taskmgr: %s\n", reply.rfind("error ", 0) == 0 ? reply.c_str() + 6 : reply.c_str());
                    return 2;
                }
                printf("%s\n", reply.size() > 3 ? reply.c_str() + 3 : "");
                return 0;
            }
            if (cmd == "status" || cmd.rfind("T ", 0) == 0)
                printf("%s\n", reply.c_str());
            if (getenv("NFUA_TASKMGR_TIMING"))
                fprintf(stderr, "nfua-taskmgr: answered in %.1f ms (%s)\n", (nowNs() - started) / 1e6, reply.substr(0, 40).c_str());
            return 0;
        }
        if (clientOnly) {
            if (setting)
                return offlineSetting(cmd, argc, argv);
            if (cmd == "status") {                      // not running: the saved options, read only
                QJsonObject o;
                o["running"] = false;
                for (const QString &k : U::Settings::keys())
                    o[k] = QJsonValue::fromVariant(fileValue(k));
                printf("%s\n", QJsonDocument(o).toJson(QJsonDocument::Compact).constData());
            }
            return cmd == "status" || cmd.rfind("T ", 0) == 0 ? 1 : 0;
        }
        // About to become the instance: the X display must answer first (no SIGABRT + core in Qt's xcb
        // plugin when X is slow or restarting: one line and exit 75 instead). Before the lock, so a
        // launch that waits never holds up another one; after a real wait, ask for a copy again first.
        if (!displayChecked) {
            displayChecked = true;
            if (DisplayWait::require("nfua-taskmgr", argc, argv) > 1)
                continue;
        }
        lockFd = ::open(lockPath.c_str(), O_RDWR | O_CREAT | O_CLOEXEC, 0600);
        if (lockFd >= 0 && ::flock(lockFd, LOCK_EX | LOCK_NB) == 0)
            break;                                  // we are the instance
        if (lockFd >= 0)
            ::close(lockFd);
        lockFd = -1;
        ::usleep(50000);                            // another launch is starting up: ask it in a moment
    }

    // ---- become the instance
    Theme::initScale();                             // hard-pixel text: own scaling instead of Qt's
    QApplication app(argc, argv);
    app.setApplicationName(QStringLiteral("nfua-taskmgr"));
    app.setApplicationDisplayName(QStringLiteral("Task Manager"));
    app.setDesktopFileName(QStringLiteral("nfua-taskmgr"));
    app.setQuitOnLastWindowClosed(false);
    app.setWindowIcon(Theme::appIcon());
    // no family saved (or an empty one) = the shell's UI font role (Theme::shellUiFamily)
    Theme::setFont(U::cfg().value(QStringLiteral("font/family"), QString()).toString(), U::cfg().value(QStringLiteral("font/size"), 9).toDouble());
    U::ShellTheme::reload();                        // the shell's dark / light file (MainWindow watches it)
    {
        const QString mode = U::Settings::themeMode();
        Theme::setLight(mode == QLatin1String("light") || mode == QLatin1String("white") || (mode == QLatin1String("follow") && U::ShellTheme::light()));
    }
    Theme::apply(app);

    // NFUA_TASKMGR_EVENT_LOG=<file>: what the app sees of the mouse, focus and menus (fault finding)
    // (also on while the file ~/.config/nfua/taskmgr/event-log exists: then ~/.cache/nfua/taskmgr/events.log)
    QString eventLog = qEnvironmentVariable("NFUA_TASKMGR_EVENT_LOG");
    if (eventLog.isEmpty() && QFile::exists(U::cfg().dir() + QStringLiteral("/event-log")))
        eventLog = U::cfg().cacheDir() + QStringLiteral("/events.log");
    if (!eventLog.isEmpty()) {
        if (QFileInfo(eventLog).size() > 5 * 1024 * 1024)
            QFile::rename(eventLog, eventLog + QStringLiteral(".old")) || QFile::remove(eventLog);
        app.installEventFilter(new EventLog(eventLog, &app));
    }

    Core core;
    MainWindow w(core);
    w.startedNs = started;
    // The shell's UI font: asked from the library once the window is up (no program on the start path)
    QTimer::singleShot(400, &w, [&w] { Theme::askShellUiFamily(&w, [&w] { w.shellFontChanged(); }); });
    if (!w.listen(QString::fromStdString(sock)))
        fprintf(stderr, "nfua-taskmgr: cannot listen on %s - later launches will open a second copy\n", sock.c_str());

    // SIGTERM / SIGINT / SIGHUP (logout, kill, Ctrl+C): save settings and leave normally. The
    // handler only writes a byte; the work happens in the event loop.
    if (::socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, g_signalFds) == 0) {
        auto *notifier = new QSocketNotifier(g_signalFds[1], QSocketNotifier::Read, &app);
        QObject::connect(notifier, &QSocketNotifier::activated, &w, [&w, notifier] {
            notifier->setEnabled(false);
            w.quitApp();
        });
        struct sigaction sa{};
        sa.sa_handler = onSignal;
        sigemptyset(&sa.sa_mask);
        sa.sa_flags = SA_RESTART;
        for (int sig : {SIGTERM, SIGINT, SIGHUP})
            ::sigaction(sig, &sa, nullptr);
    }

    core.start();
    if (!startHidden) {
        if (cmd.rfind("show ", 0) == 0)
            w.command(QByteArray::fromStdString(cmd), -1);
        w.showWindow();
    } else {
        w.updateDemand();
    }
    QTimer::singleShot(4000, &app, [] { malloc_trim(0); });    // hand back what start-up needed
    const int rc = app.exec();
    U::cfg().saveNow();
    // Leave without running static destructors: a GPU helper thread stuck in the driver must
    // not be able to hold up the exit.
    fflush(nullptr);
    ::unlink(sock.c_str());
    ::unlink((sock + ".busy").c_str());
    _exit(rc);
}
