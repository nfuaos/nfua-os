#include "util.h"
#include <QCoreApplication>
#include <QFileInfo>
#include <QFileSystemWatcher>
#include <QJsonDocument>
#include <QJsonObject>
#include <QStandardPaths>
#include <functional>
#include <pwd.h>
#include <langinfo.h>
#include <cstring>
#include <unistd.h>
#include <locale.h>
#include <climits>
#include <ctime>
#include <QHash>
#include <sys/sysinfo.h>

namespace U {

// The library's shell-wide files (dark / light, regional format): $XDG_CONFIG_HOME/nfua/shell once it
// exists, before that any legacy folder from legacy-names.txt (the library's folder rule).
// Another app's command, new name first (the library's apps.command): the first of NAMES found on
// PATH or in ~/.local/bin, else the first name (the caller's error message names it).
QString commonDir()
{
    static const QString dir = [] {
        const QString env = qEnvironmentVariable("NFUA_COMMON");
        if (!env.isEmpty() && QFileInfo::exists(env + QStringLiteral("/nfua_common/data/automation.txt")))
            return env;
#ifdef TM_COMMON_DIR
        return QStringLiteral(TM_COMMON_DIR);
#else
        return QDir::cleanPath(QStringLiteral(TM_SOURCE_DIR "/../nfua-common"));
#endif
    }();
    return dir;
}

QStringList legacyNames(const QString &kind, const QString &newName)
{
    struct Row { QString kind, neu; QStringList olds; };
    static const QList<Row> rows = [] {
        QList<Row> out;
        QStringList files{commonDir() + QStringLiteral("/nfua_common/data/legacy-names.txt")};
        const QString appsDir = qEnvironmentVariable("NFUA_APPS_DIR");
        files << (appsDir.isEmpty()
                  ? QDir::cleanPath(QStringLiteral(TM_SOURCE_DIR "/../nfua-shell/legacy-names.txt"))
                  : appsDir + QStringLiteral("/nfua-shell/legacy-names.txt"));
        for (const QString &path : files) {
            QFile f(path);
            if (!f.open(QIODevice::ReadOnly))
                continue;
            for (const QByteArray &raw : f.readAll().split('\n')) {
                const QByteArray line = raw.left(raw.indexOf('#') < 0 ? raw.size() : raw.indexOf('#')).simplified();
                const QList<QByteArray> w = line.split(' ');
                if (w.size() < 3)
                    continue;
                Row r{QString::fromUtf8(w[0]), QString::fromUtf8(w[1]), {}};
                for (int i = 2; i < w.size(); ++i)
                    r.olds << QString::fromUtf8(w[i]);
                out.append(r);
            }
        }
        return out;
    }();
    QStringList out;
    for (const Row &r : rows)
        if (r.kind == kind && r.neu == newName)
            for (const QString &o : r.olds)
                if (!out.contains(o))
                    out << o;
    return out;
}

QString command(const QStringList &names)
{
    const QStringList extra{QDir::homePath() + QStringLiteral("/.local/bin")};
    for (const QString &n : names) {
        QString p = QStandardPaths::findExecutable(n);
        if (p.isEmpty())
            p = QStandardPaths::findExecutable(n, extra);
        if (!p.isEmpty())
            return p;
    }
    return names.value(0);
}

QString shellDir()
{
    const QString base = QStandardPaths::writableLocation(QStandardPaths::GenericConfigLocation);
    const QString neu = base + QStringLiteral("/nfua/shell");
    if (QFileInfo::exists(neu))
        return neu;
    for (const QString &oldName : legacyNames(QStringLiteral("config"), QStringLiteral("nfua/shell"))) {
        const QString old = base + QLatin1Char('/') + oldName;
        if (QFileInfo::exists(old))
            return old;
    }
    return neu;
}

QByteArray slurp(const QString &path, qint64 limit)
{
    QFile f(path);
    if (!f.open(QIODevice::ReadOnly))
        return {};
    return f.read(limit);
}

const QString &netRoot()
{
    static const QString root = [] {
        QString r = qEnvironmentVariable("NFUA_SYSROOT");
        while (r.endsWith(QLatin1Char('/')))
            r.chop(1);
        return !r.isEmpty() && QFile::exists(r + QStringLiteral("/proc/net/dev")) ? r : QString();
    }();
    return root;
}
bool isValidNetDev(const QString &dev)
{
    if (dev.isEmpty() || dev.size() > 64 || dev == QLatin1String(".") || dev == QLatin1String(".."))
        return false;
    for (QChar c : dev) {
        if (c == QLatin1Char('/') || c == QLatin1Char('\\') || c.isSpace() || c.unicode() < 0x20 || c.unicode() == 0x7f)
            return false;
    }
    return true;
}
QString netSys(const QString &dev, const char *file)
{
    return netRoot() + QStringLiteral("/sys/class/net/") + dev + QLatin1Char('/') + QLatin1String(file);
}
bool netShown(const QString &dev)
{
    if (!isValidNetDev(dev) || dev == QLatin1String("lo"))
        return false;
    const QByteArray state = slurp(netSys(dev, "operstate"), 64).trimmed();
    if (state == "up")
        return true;
    if (state != "unknown")
        return false;
    bool ok = false;
    const uint flags = QString::fromLatin1(slurp(netSys(dev, "flags"), 64).trimmed()).toUInt(&ok, 16);
    constexpr uint kUp = 0x1, kLoopback = 0x8;     // IFF_UP, IFF_LOOPBACK (linux/if.h)
    return ok && (flags & kUp) && !(flags & kLoopback) && slurp(netSys(dev, "carrier"), 64).trimmed() == "1";
}

long long fieldValue(const char *text, const char *key)
{
    const size_t klen = strlen(key);
    const char *p = text;
    while (p && *p) {
        if (strncmp(p, key, klen) == 0 && p[klen] == ':')
            return strtoll(p + klen + 1, nullptr, 10);
        p = strchr(p, '\n');
        if (p)
            ++p;
    }
    return -1;
}

// Every number and every date the app shows goes through num() / dateText(). Their format is the
// shell-wide regional format: rules in the library's REGION.md (the Python apps follow the
// same page through nfua_common.fmt), the user's choice in the shell folder's region.json:
// "numbers" and "dates", each a locale name ("en_US", "uk_UA") or "system" (the session's
// LC_NUMERIC / LC_TIME; also when the file is missing or unreadable). The file is written by the
// Settings app only; here it is read again whenever it changes. The marks, names and patterns
// come from the C library's data for that locale (newlocale: a private locale object); the
// process-wide locale is never touched.
static QString fixed(double v, int decimals);
namespace Region {
namespace {
struct Format {
    QString name = QStringLiteral("C");
    QString decimal = QStringLiteral("."), group;
    int groupSize = 0;                          // 0 = no grouping
    QByteArray date, dateLong, time, timeLong;  // strftime patterns
    locale_t loc = locale_t(0);                 // for strftime_l (names of days and months); kept for good
};
struct State {
    Format numbers, dates;
    QString numbersName = QStringLiteral("system"), datesName = QStringLiteral("system");
    QFileSystemWatcher *watcher = nullptr;
    std::function<void()> changed;
    bool loaded = false;
};
State &st() { static State s; return s; }
QString folder() { return QFileInfo(file()).path(); }
// the session's locale for a category: LC_ALL, then the category, then LANG; without encoding
QString sessionName(const char *category)
{
    for (const char *var : {"LC_ALL", category, "LANG"}) {
        QString v = QString::fromLocal8Bit(qgetenv(var));
        if (v.isEmpty())
            continue;
        v = v.section(QLatin1Char('.'), 0, 0).section(QLatin1Char('@'), 0, 0);
        return v.isEmpty() || v == QLatin1String("POSIX") ? QStringLiteral("C") : v;
    }
    return QStringLiteral("C");
}
locale_t openLocale(const QString &name)
{
    if (name == QLatin1String("C"))
        return ::newlocale(LC_ALL_MASK, "C", locale_t(0));
    locale_t l = ::newlocale(LC_ALL_MASK, (name + QStringLiteral(".UTF-8")).toLocal8Bit().constData(), locale_t(0));
    return l ? l : ::newlocale(LC_ALL_MASK, name.toLocal8Bit().constData(), locale_t(0));
}
// The format of a named locale; a name that is not installed gives the session's, then C.
Format formatOf(const QString &wanted, const char *category)
{
    static QHash<QString, Format> cache;        // (locale objects are never freed: a handful at most)
    QStringList tries{wanted == QLatin1String("system") ? sessionName(category) : wanted, sessionName(category), QStringLiteral("C")};
    for (const QString &name : std::as_const(tries)) {
        if (name.isEmpty())
            continue;
        if (cache.contains(name))
            return cache[name];
        locale_t l = openLocale(name);
        if (!l)
            continue;
        Format f;
        f.name = name;
        f.loc = l;
        f.decimal = QString::fromUtf8(::nl_langinfo_l(RADIXCHAR, l));
        if (f.decimal.isEmpty())
            f.decimal = QStringLiteral(".");
        f.group = QString::fromUtf8(::nl_langinfo_l(THOUSEP, l));
        f.group.replace(QChar(0x202f), QChar(0x00a0));      // the narrow no-break space has no glyph in the hard-pixel fonts
        const char *grouping = ::nl_langinfo_l(GROUPING, l);
        f.groupSize = !f.group.isEmpty() && grouping && grouping[0] > 0 && grouping[0] < CHAR_MAX ? grouping[0] : 0;
        // dates: REGION.md, "Dates and times"
        QByteArray dfmt = ::nl_langinfo_l(D_FMT, l);
        const QByteArray tfmt = ::nl_langinfo_l(T_FMT, l);
        const bool hasAmPm = *::nl_langinfo_l(AM_STR, l) != 0;
        const bool twelve = hasAmPm && (tfmt == "%r" || tfmt.contains("%I") || tfmt.contains("%l") || tfmt.contains("%p") || tfmt.contains("%P"));
        if (dfmt.isEmpty() || name == QLatin1String("C"))
            dfmt = "%m/%d/%Y";
        dfmt.replace("%y", "%Y");
        f.date = dfmt;
        if (name.startsWith(QLatin1String("uk")))
            f.dateLong = "%-d %B %Y \321\200.";             // "р."
        else
            f.dateLong = dfmt.startsWith("%m") ? "%A, %B %-d, %Y" : "%-d %B %Y";
        f.time = twelve ? "%-I:%M %p" : "%H:%M";
        f.timeLong = twelve ? "%-I:%M:%S %p" : "%H:%M:%S";
        cache.insert(name, f);
        return f;
    }
    return Format();
}
void watch()
{
    State &s = st();
    if (!s.watcher || !qEnvironmentVariableIsEmpty("NFUA_SHELL_REGION"))
        return;
    // The file is replaced by rename: watch its folder (or the nearest folder that exists, until
    // it does), and the file itself, added again after every change.
    QString want = folder();
    while (!QFileInfo(want).isDir() && want.size() > 1)
        want = QFileInfo(want).path();
    if (!s.watcher->directories().contains(want)) {
        if (!s.watcher->directories().isEmpty())
            s.watcher->removePaths(s.watcher->directories());
        s.watcher->addPath(want);
    }
    if (QFile::exists(file()) && !s.watcher->files().contains(file()))
        s.watcher->addPath(file());
}
QString strf(const Format &f, const QByteArray &pattern, const QDateTime &t)
{
    const time_t secs = time_t(t.toSecsSinceEpoch());
    struct tm tm{};
    ::localtime_r(&secs, &tm);
    char buf[256];
    const size_t n = f.loc ? ::strftime_l(buf, sizeof buf, pattern.constData(), &tm, f.loc) : ::strftime(buf, sizeof buf, pattern.constData(), &tm);
    return QString::fromUtf8(buf, int(n));
}
// digits with the locale's marks: "1234567.89" -> "1,234,567.89"
QString marks(const Format &f, QString plain)
{
    bool negative = plain.startsWith(QLatin1Char('-'));
    if (negative)
        plain.remove(0, 1);
    QString whole = plain.section(QLatin1Char('.'), 0, 0);
    const QString frac = plain.section(QLatin1Char('.'), 1);
    if (f.groupSize > 0)
        for (int i = int(whole.size()) - f.groupSize; i > 0; i -= f.groupSize)
            whole.insert(i, f.group);
    if (negative && QString(plain).remove(QLatin1Char('0')).remove(QLatin1Char('.')).isEmpty())
        negative = false;                       // no "-0"
    return (negative ? QStringLiteral("-") : QString()) + whole + (frac.isEmpty() ? QString() : f.decimal + frac);
}
const Format &numbers()
{
    if (!st().loaded)
        reload();
    return st().numbers;
}
const Format &dates()
{
    if (!st().loaded)
        reload();
    return st().dates;
}
}
// $NFUA_SHELL_REGION_FILE (tests) or the shell folder's region.json
QString file()
{
    const QString other = QString::fromLocal8Bit(qgetenv("NFUA_SHELL_REGION_FILE"));
    if (!other.isEmpty())
        return other;
    return shellDir() + QStringLiteral("/region.json");
}
QString numbersName() { return st().numbersName; }
QString datesName() { return st().datesName; }
QString numbersLocale() { return numbers().name; }
QString datesLocale() { return dates().name; }
bool reload()
{
    State &s = st();
    QString n = QStringLiteral("system"), d = n;
    const QString pinned = QString::fromLocal8Bit(qgetenv("NFUA_SHELL_REGION"));    // tests: "en_US" or "en_US:uk_UA", no file read
    if (!pinned.isEmpty()) {
        n = pinned.section(QLatin1Char(':'), 0, 0);
        d = pinned.contains(QLatin1Char(':')) ? pinned.section(QLatin1Char(':'), 1, 1) : n;
    } else {
        QFile f(file());
        if (f.open(QIODevice::ReadOnly)) {
            const QJsonObject o = QJsonDocument::fromJson(f.readAll()).object();
            const QJsonValue nv = o.value(QLatin1String("numbers")), dv = o.value(QLatin1String("dates"));
            if (nv.isString() && !nv.toString().isEmpty())
                n = nv.toString();
            if (dv.isString() && !dv.toString().isEmpty())
                d = dv.toString();
        }
    }
    const Format nf = formatOf(n, "LC_NUMERIC"), df = formatOf(d, "LC_TIME");
    const bool differs = !s.loaded || nf.name != s.numbers.name || df.name != s.dates.name || n != s.numbersName || d != s.datesName;
    s.numbers = nf;
    s.dates = df;
    s.numbersName = n;
    s.datesName = d;
    s.loaded = true;
    watch();
    return differs;
}
void init(const std::function<void()> &changed)
{
    State &s = st();
    s.changed = changed;
    if (!s.watcher) {
        s.watcher = new QFileSystemWatcher(qApp);
        const auto again = [] {
            if (reload() && st().changed)
                st().changed();
        };
        QObject::connect(s.watcher, &QFileSystemWatcher::directoryChanged, qApp, again);
        QObject::connect(s.watcher, &QFileSystemWatcher::fileChanged, qApp, again);
    }
    reload();
}
// What the format of a named locale prints (compared with `python3 -m nfua_common --region NAME --fixed` in the tests).
QJsonObject sample(const QString &name, qint64 secs)
{
    const Format n = formatOf(name, "LC_NUMERIC"), d = formatOf(name, "LC_TIME");
    const QDateTime t = QDateTime::fromSecsSinceEpoch(secs);
    return QJsonObject{{"numbers", n.name}, {"dates", d.name}, {"decimal", n.decimal}, {"group", n.group},
                       {"num", marks(n, fixed(1234567.891, 2))}, {"percent", marks(n, fixed(45.25, 1)) + QLatin1Char('%')},
                       {"date", strf(d, d.date, t)}, {"date_long", strf(d, d.dateLong, t)}, {"time", strf(d, d.time, t)}, {"time_long", strf(d, d.timeLong, t)}};
}
} // namespace Region

// The shell-wide dark / light switch (contract: shell notes theme-mode.md). The Settings app
// writes {"apps": "dark" | "light", "shell": ...}; a Task Manager window follows "apps". A missing
// file, a missing key or any other value is dark. Read here, never written; watched, not polled.
namespace ShellTheme {
namespace {
struct State {
    bool light = false, loaded = false;
    QString accent = QStringLiteral("#0078d7");
    QFileSystemWatcher *watcher = nullptr;
    std::function<void()> changed;
};
State &st() { static State s; return s; }
QString validHex(const QString &v)
{
    const QString s = v.trimmed().toLower();
    if (s.size() != 7 || s[0] != QLatin1Char('#'))
        return {};
    for (int i = 1; i < 7; ++i) {
        const char ch = s[i].toLatin1();
        if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f')))
            return {};
    }
    return s;
}
void watch()
{
    State &s = st();
    if (!s.watcher || envPinned())
        return;
    // the file is replaced by rename: watch its folder (or the nearest one that exists) and the file itself
    QString want = QFileInfo(file()).path();
    while (!QFileInfo(want).isDir() && want.size() > 1)
        want = QFileInfo(want).path();
    if (!s.watcher->directories().contains(want)) {
        if (!s.watcher->directories().isEmpty())
            s.watcher->removePaths(s.watcher->directories());
        s.watcher->addPath(want);
    }
    if (QFile::exists(file()) && !s.watcher->files().contains(file()))
        s.watcher->addPath(file());
}
}
bool envPinned() { return !qEnvironmentVariableIsEmpty("NFUA_SHELL_THEME"); }
// $NFUA_SHELL_THEME_FILE (tests) or the shell folder's theme.json
QString file()
{
    const QString other = QString::fromLocal8Bit(qgetenv("NFUA_SHELL_THEME_FILE"));
    if (!other.isEmpty())
        return other;
    return shellDir() + QStringLiteral("/theme.json");
}
bool light() { return st().light; }
QString accent()
{
    if (!st().loaded)
        reload();
    return st().accent;
}
bool reload()
{
    State &s = st();
    QString apps, acc;
    const QString envAcc = validHex(QString::fromLocal8Bit(qgetenv("NFUA_SHELL_ACCENT")));
    if (envPinned()) {                                       // tests: "dark", "light" or "apps:shell"; no file read
        apps = QString::fromLocal8Bit(qgetenv("NFUA_SHELL_THEME")).section(QLatin1Char(':'), 0, 0).trimmed();
    } else {
        QFile f(file());
        if (f.open(QIODevice::ReadOnly)) {
            const QJsonObject obj = QJsonDocument::fromJson(f.read(65536)).object();
            apps = obj.value(QLatin1String("apps")).toString();
            acc = validHex(obj.value(QLatin1String("accent")).toString());
        }
    }
    const QString newAcc = !envAcc.isEmpty() ? envAcc : (!acc.isEmpty() ? acc : QStringLiteral("#0078d7"));
    const bool on = apps == QLatin1String("light");
    const bool differs = !s.loaded || on != s.light || newAcc != s.accent;
    s.light = on;
    s.accent = newAcc;
    s.loaded = true;
    watch();
    return differs;
}
void init(const std::function<void()> &changed)
{
    State &s = st();
    s.changed = changed;
    if (!s.watcher) {
        s.watcher = new QFileSystemWatcher(qApp);
        const auto again = [] {
            if (reload() && st().changed)
                st().changed();
        };
        QObject::connect(s.watcher, &QFileSystemWatcher::directoryChanged, qApp, again);
        QObject::connect(s.watcher, &QFileSystemWatcher::fileChanged, qApp, again);
    }
    reload();
}
} // namespace ShellTheme
// date, one space, time: short with short, long with long
QString dateText(const QDateTime &t, bool longFormat)
{
    const Region::Format &f = Region::dates();
    return Region::strf(f, longFormat ? f.dateLong : f.date, t) + QLatin1Char(' ') + Region::strf(f, longFormat ? f.timeLong : f.time, t);
}
// (rounded as printf does, which is also what the Python apps' formatting does: 45.25 -> "45.2")
static QString fixed(double v, int decimals)
{
    char buf[400];
    ::snprintf(buf, sizeof buf, "%.*f", decimals, v);       // digits only: printf's decimal mark is replaced below
    QString s = QString::fromLatin1(buf);
    for (QChar &c : s)
        if (!c.isDigit() && c != QLatin1Char('-'))
            c = QLatin1Char('.');
    return s;
}
QString num(double v, int decimals) { return Region::marks(Region::numbers(), fixed(v, decimals)); }
QString num(qulonglong v) { return Region::marks(Region::numbers(), QString::number(v)); }

QString fmtBytes(double b, int decimals)
{
    if (b < 1024)
        return num(b, 0) + QStringLiteral(" B");
    if (b < 1024.0 * 1024)
        return num(b / 1024, decimals) + QStringLiteral(" KB");
    if (b < 1024.0 * 1024 * 1024)
        return num(b / (1024.0 * 1024), decimals) + QStringLiteral(" MB");
    if (b < 1024.0 * 1024 * 1024 * 1024)
        return num(b / (1024.0 * 1024 * 1024), decimals) + QStringLiteral(" GB");
    return num(b / (1024.0 * 1024 * 1024 * 1024), decimals + 1) + QStringLiteral(" TB");
}
QString fmtMemMB(double kb) { return num(kb / 1024.0, 1) + QStringLiteral(" MB"); }
QString fmtRateBytes(double v)
{
    if (v < 1024.0 * 1024 * 0.1)
        return num(v / 1024, v < 10240 ? 1 : 0) + QStringLiteral(" KB/s");
    return num(v / (1024.0 * 1024), 1) + QStringLiteral(" MB/s");
}
static int g_netUnit = -1;
int netUnit()
{
    if (g_netUnit < 0)
        g_netUnit = qBound(0, cfg().num(QStringLiteral("netUnit"), 0), 5);
    return g_netUnit;
}
void setNetUnit(int unit)
{
    g_netUnit = qBound(0, unit, 5);
    cfg().set(QStringLiteral("netUnit"), g_netUnit);
}
QString fmtRateBits(double bytesPerSec)
{
    const double bits = bytesPerSec * 8;
    switch (netUnit()) {
    case 1: return fmtRateBytes(bytesPerSec);
    case 2: return num(bits / 1e3, 0) + QStringLiteral(" Kbps");
    case 3: return num(bits / 1e6, bits < 1e7 ? 2 : 1) + QStringLiteral(" Mbps");
    case 4: return num(bytesPerSec / 1024, 0) + QStringLiteral(" KB/s");
    case 5: return num(bytesPerSec / (1024.0 * 1024), bytesPerSec < 10 * 1024.0 * 1024 ? 2 : 1) + QStringLiteral(" MB/s");
    default: break;
    }
    if (bits < 1000)
        return QStringLiteral("0 Kbps");
    if (bits < 1e6)
        return num(bits / 1e3, bits < 1e5 ? 1 : 0) + QStringLiteral(" Kbps");
    if (bits < 1e9)
        return num(bits / 1e6, 1) + QStringLiteral(" Mbps");
    return num(bits / 1e9, 2) + QStringLiteral(" Gbps");
}
QString fmtNetColumn(double bytesPerSec)
{
    if (netUnit() == 0)
        return num(bytesPerSec * 8 / 1e6, 1) + QStringLiteral(" Mbps");
    return fmtRateBits(bytesPerSec);
}
QString fmtDuration(qint64 s)
{
    return QStringLiteral("%1:%2:%3:%4").arg(s / 86400).arg(s / 3600 % 24, 2, 10, QLatin1Char('0'))
        .arg(s / 60 % 60, 2, 10, QLatin1Char('0')).arg(s % 60, 2, 10, QLatin1Char('0'));
}
QString fmtCpuTime(double sec)
{
    const qint64 s = static_cast<qint64>(sec);
    return QStringLiteral("%1:%2:%3").arg(s / 3600).arg(s / 60 % 60, 2, 10, QLatin1Char('0')).arg(s % 60, 2, 10, QLatin1Char('0'));
}
QString fmtPct(double v, int decimals) { return num(v, decimals) + QLatin1Char('%'); }

QString userName(uint uid)
{
    static QHash<uint, QString> cache;
    auto it = cache.constFind(uid);
    if (it != cache.constEnd())
        return *it;
    char buf[4096];
    struct passwd pw{}, *res = nullptr;
    QString name = (getpwuid_r(uid, &pw, buf, sizeof buf, &res) == 0 && res) ? QString::fromLocal8Bit(res->pw_name) : QString::number(uid);
    cache.insert(uid, name);
    return name;
}
int cpuCount()
{
    static const int n = qMax(1, static_cast<int>(sysconf(_SC_NPROCESSORS_ONLN)));
    return n;
}
long clockTicks()
{
    static const long t = sysconf(_SC_CLK_TCK) > 0 ? sysconf(_SC_CLK_TCK) : 100;
    return t;
}
qint64 bootTimeMs()
{
    static qint64 boot = 0;
    if (!boot) {
        struct timespec realTs{}, bootTs{};
        if (clock_gettime(CLOCK_REALTIME, &realTs) == 0 && clock_gettime(CLOCK_BOOTTIME, &bootTs) == 0) {
            const qint64 realMs = qint64(realTs.tv_sec) * 1000 + realTs.tv_nsec / 1000000;
            const qint64 upMs = qint64(bootTs.tv_sec) * 1000 + bootTs.tv_nsec / 1000000;
            boot = realMs - upMs;
        }
        if (!boot)
            boot = QDateTime::currentMSecsSinceEpoch();
    }
    return boot;
}
qint64 monoMs()
{
    struct timespec ts{};
    if (clock_gettime(CLOCK_MONOTONIC, &ts) == 0)
        return qint64(ts.tv_sec) * 1000 + ts.tv_nsec / 1000000;
    return QDateTime::currentMSecsSinceEpoch();
}
quint64 currentBootTicks()
{
    struct timespec ts{};
    if (clock_gettime(CLOCK_BOOTTIME, &ts) == 0) {
        const double sec = double(ts.tv_sec) + double(ts.tv_nsec) / 1e9;
        return static_cast<quint64>(sec * double(clockTicks()));
    }
    const double sec = qMax(0.0, double(QDateTime::currentMSecsSinceEpoch() - bootTimeMs()) / 1000.0);
    return static_cast<quint64>(sec * double(clockTicks()));
}
namespace {
struct AutomationData {
    std::vector<std::string> prefixes;
    QString label = QStringLiteral("automation session");
    bool loaded = false;
};
const AutomationData &automationData()
{
    static const AutomationData d = [] {
        AutomationData r;
        QFile f(commonDir() + QStringLiteral("/nfua_common/data/automation.txt"));
        if (f.open(QIODevice::ReadOnly)) {
            for (const QByteArray &raw : f.readAll().split('\n')) {
                const QByteArray line = raw.left(raw.indexOf('#') < 0 ? raw.size() : raw.indexOf('#')).trimmed();
                if (line.isEmpty())
                    continue;
                const int sp = line.indexOf(' ');
                if (sp <= 0)
                    continue;
                const QByteArray word = line.left(sp).trimmed();
                const QByteArray rest = line.mid(sp + 1).trimmed();
                if (word == "prefix" && !rest.isEmpty())
                    r.prefixes.push_back(rest.toStdString());
                else if (word == "label" && !rest.isEmpty())
                    r.label = QString::fromUtf8(rest);
            }
        }
        r.loaded = !r.prefixes.empty();
        return r;
    }();
    return d;
}
} // namespace

bool isAgentEnvKey(const char *name)
{
    if (!name || !*name)
        return false;
    for (const std::string &p : automationData().prefixes)
        if (strncmp(name, p.c_str(), p.size()) == 0)
            return true;
    return false;
}
bool isAgentEnvEntry(const char *entry)
{
    return isAgentEnvKey(entry);
}
QString automationLabel() { return automationData().label; }
QString automationSessionVar()
{
    if (!automationData().loaded)
        return QStringLiteral("automation.txt unavailable");
    for (char **e = environ; e && *e; ++e)
        if (isAgentEnvEntry(*e)) {
            const char *eq = strchr(*e, '=');
            return QString::fromLocal8Bit(*e, eq ? int(eq - *e) : -1);
        }
    return {};
}

QString shellQuote(const QString &s)
{
    QString q = s;
    q.replace(QLatin1Char('\''), QLatin1String("'\\''"));
    return QLatin1Char('\'') + q + QLatin1Char('\'');
}
QStringList splitCommand(const QString &cmd) { return QProcess::splitCommand(cmd); }

// ------------------------------------------------------------------ settings
static QString xdgBase(const char *env, const char *fallback)
{
    const QString v = qEnvironmentVariable(env);
    return v.isEmpty() ? QDir::homePath() + QLatin1String(fallback) : v;
}
// The app's folders: <XDG base>/nfua/taskmgr (the shared library's layout, nfua_common.paths).
static QString xdg(const char *env, const char *fallback) { return xdgBase(env, fallback) + QStringLiteral("/nfua/taskmgr"); }
// Before the rename's clean-up (2026-11-21) they were <XDG base>/<legacy folder>.
static QString oldXdg(const char *env, const char *fallback)
{
    const QStringList olds = legacyNames(QStringLiteral("folder"), QStringLiteral("nfua-taskmgr"));
    return olds.isEmpty() ? QString() : xdgBase(env, fallback) + QLatin1Char('/') + olds.first();
}

static bool copyTree(const QString &from, const QString &to)
{
    if (!QDir().mkpath(to))
        return false;
    const QFileInfoList list = QDir(from).entryInfoList(QDir::AllEntries | QDir::Hidden | QDir::System | QDir::NoDotAndDotDot);
    for (const QFileInfo &fi : list) {
        const QString dst = to + QLatin1Char('/') + fi.fileName();
        if (fi.isSymLink()) {
            if (!QFile::link(fi.symLinkTarget(), dst))
                return false;
        } else if (fi.isDir()) {
            if (!copyTree(fi.filePath(), dst))
                return false;
        } else if (!QFile::copy(fi.filePath(), dst)) {
            return false;
        }
    }
    return true;
}

// Once: the old folders are COPIED (never moved or deleted) to the new place, as
// nfua_common.paths.migrate does it, and marked .migrated-from (JSON: old path, time). Done while the
// new folder has no mark yet: a missing new folder is made from a whole copy under a temporary name,
// renamed into place (a crash leaves nothing or a whole copy); a new folder that exists already
// (install.py keeps its install-state.json in the config folder) gets every entry it lacks, each
// copied under a temporary name and renamed. Nothing in the new folder is overwritten. The old copy
// stays for an older build, install.py --undo and backups.
// Inside a test (the test hook or the shared harness is on) the account's real home is never written:
// a test that forgot to give the program a sandbox HOME must not move the user's folders (2026-11-20:
// a --version probe of a test did, before the copy moved behind the first use of the folders).
static bool realHomeInTest()
{
    if (qEnvironmentVariableIsEmpty("NFUA_TASKMGR_TEST") && qEnvironmentVariableIsEmpty("NFUA_HARNESS")
        && qEnvironmentVariableIsEmpty("NFUA_HIDDEN_DISPLAY") && qEnvironmentVariableIsEmpty("NFUA_COMMON_HIDDEN"))
        return false;
    // The account's home from /etc/passwd itself: getpwuid() would load the system's name-service
    // modules into the process (about 1 MB more resident memory) just for this check.
    QString real;
    {
        QFile f(QStringLiteral("/etc/passwd"));
        const QByteArray uid = QByteArray::number(uint(::getuid()));
        if (f.open(QIODevice::ReadOnly)) {
            for (const QByteArray &line : f.readAll().split('\n')) {
                const QList<QByteArray> parts = line.split(':');
                if (parts.size() >= 7 && parts.at(2) == uid) {
                    real = QFileInfo(QString::fromLocal8Bit(parts.at(5))).canonicalFilePath();
                    break;
                }
            }
        }
    }
    if (real.isEmpty())
        return true;                                   // not found: in a test, write nothing
    for (const char *env : {"XDG_CONFIG_HOME", "XDG_DATA_HOME"}) {
        const QString base = QFileInfo(xdgBase(env, env[4] == 'C' ? "/.config" : "/.local/share")).canonicalFilePath();
        if (!real.isEmpty() && (base == real || base.startsWith(real + QLatin1Char('/'))))
            return true;
    }
    return false;
}

QStringList migrateFolders()
{
    QStringList done;
    if (realHomeInTest())
        return done;
    const struct { const char *env, *fallback; } kinds[] = {{"XDG_CONFIG_HOME", "/.config"}, {"XDG_DATA_HOME", "/.local/share"}};
    const QFileDevice::Permissions own = QFileDevice::ReadOwner | QFileDevice::WriteOwner | QFileDevice::ExeOwner;
    for (const auto &k : kinds) {
        const QString neu = xdg(k.env, k.fallback), old = oldXdg(k.env, k.fallback);
        if (old.isEmpty())
            continue;
        const QFileInfo oi(old);
        if (!oi.isDir() || oi.isSymLink() || QFileInfo::exists(neu + QStringLiteral("/.migrated-from")))
            continue;
        const QString parent = QFileInfo(neu).path();
        QDir().mkpath(parent);
        const QString pid = QString::number(QCoreApplication::applicationPid());
        bool ok = true;
        QString target = neu;                               // where the mark goes in the end
        QString tmp;
        if (!QFileInfo::exists(neu)) {
            tmp = parent + QStringLiteral("/.taskmgr.migrating-") + pid;
            QDir(tmp).removeRecursively();
            ok = copyTree(old, tmp);
            target = tmp;
        } else {
            const QFileInfoList list = QDir(old).entryInfoList(QDir::AllEntries | QDir::Hidden | QDir::System | QDir::NoDotAndDotDot);
            for (const QFileInfo &fi : list) {
                const QString dst = neu + QLatin1Char('/') + fi.fileName();
                if (QFileInfo::exists(dst) || QFileInfo(dst).isSymLink())
                    continue;                               // never overwrite what the new folder has
                const QString part = neu + QStringLiteral("/.migrating-") + pid + QLatin1Char('-') + fi.fileName();
                QDir(part).removeRecursively();
                QFile::remove(part);
                bool one = fi.isSymLink() ? QFile::link(fi.symLinkTarget(), part)
                         : fi.isDir() ? copyTree(fi.filePath(), part) : QFile::copy(fi.filePath(), part);
                one = one && ::rename(QFile::encodeName(part).constData(), QFile::encodeName(dst).constData()) == 0;
                if (!one) {
                    QDir(part).removeRecursively();
                    QFile::remove(part);
                    ok = false;
                }
            }
        }
        if (ok) {
            QJsonObject mark;
            mark["from"] = old;
            mark["time"] = QDateTime::currentSecsSinceEpoch();
            QFile m(target + QStringLiteral("/.migrated-from"));
            ok = m.open(QIODevice::WriteOnly) && m.write(QJsonDocument(mark).toJson(QJsonDocument::Compact)) > 0;
            m.close();
        }
        if (ok && !tmp.isEmpty())
            ok = ::rename(QFile::encodeName(tmp).constData(), QFile::encodeName(neu).constData()) == 0;
        if (!ok) {                                          // tried again at the next start
            if (!tmp.isEmpty())
                QDir(tmp).removeRecursively();
            continue;
        }
        QFile::setPermissions(neu, own);
        done << neu;
    }
    return done;
}
// The copy of the old folders runs before the first use of the folders, once per process: not for
// --version, --help, probes or a launch that only hands its command to the running copy.
void migrateOnce()
{
    static const bool done = (migrateFolders(), true);
    (void)done;
}

Config::Config()
{
    migrateOnce();
    QDir().mkpath(dir());
    s = new QSettings(dir() + QStringLiteral("/config.ini"), QSettings::IniFormat, this);
    timer.setSingleShot(true);
    timer.setInterval(2000);
    connect(&timer, &QTimer::timeout, this, [this] { s->sync(); });
}
Config &Config::get()
{
    static Config *c = new Config;
    return *c;
}
void Config::set(const QString &key, const QVariant &v)
{
    if (s->value(key) == v && s->contains(key))
        return;
    s->setValue(key, v);
    timer.start();
}
void Config::saveNow()
{
    timer.stop();
    s->sync();
}
QString Config::dir() const { return xdg("XDG_CONFIG_HOME", "/.config"); }
QString Config::dataDir() const { return xdg("XDG_DATA_HOME", "/.local/share"); }
QString Config::cacheDir() const { return xdg("XDG_CACHE_HOME", "/.cache"); }


namespace Settings {
namespace {
// b bool, i int, d double, s string; help = the README / --keys text
struct Key { const char *name, *ini; char type; QVariant def; const char *help; };
const QVector<Key> &table()
{
    static const QVector<Key> t{
        {"themeMode", "themeMode", 's', QStringLiteral("follow"),
         "Options > Theme: follow the shell's dark / light switch (theme.json, key apps, live) or pin a look (dark, light)"},
        {"whiteMode", "whiteMode", 'b', false, "older form of themeMode: true = light, false = dark (kept in step)"},
        {"alwaysOnTop", "alwaysOnTop", 'b', false, "Options > Always on top"},
        {"minimizeOnUse", "minimizeOnUse", 'b', false, "Options > Minimize on use (after Switch to)"},
        {"hideWhenMinimized", "hideWhenMinimized", 'b', false, "Options > Hide when minimized"},
        {"trayIcon", "trayIcon", 'b', true, "Options > Show tray icon with CPU graph"},
        {"keepRunning", "keepRunning", 'b', true, "Options > Keep running in the background (instant open)"},
        {"appHistory", "appHistory", 'b', true, "Options > Record app history"},
        {"confirmEndTask", "confirmEndTask", 'b', true, "Options > Always ask before ending a task"},
        // empty = the shell's UI font (nfua_common.fonts role "ui", asked through tools/bridge.py)
        {"font", "font/family", 's', QString(), "Options > Font: an installed font family (any case); empty = the shell's UI font"},
        {"textSize", "font/size", 'd', 9.0, "Options > Text size (pt)"},
        {"netUnit", "netUnit", 'i', 0, "Options > Network units: 0 auto bits, 1 auto bytes, 2 Kbps, 3 Mbps, 4 KB/s, 5 MB/s"},
        {"updateSpeed", "updateSpeed", 'i', 1, "View > Update speed: 0 high (0.5 s), 1 normal (1 s), 2 low (4 s), 3 paused"},
        {"graphSpan", "perf/span", 'i', 60, "View > Graph time span (samples: 30 seconds to 15 minutes at normal speed)"},
        {"defaultTab", "defaultTab", 's', QString(), "Options > Set default tab; empty (or last) = the tab used last"},
        // empty = the built-in default (actions.cpp: an engine that needs no account and keeps no profile)
        {"searchUrl", "searchUrl", 's', QString(),
         "Search online: the address it opens, {q} = the search words (http or https); empty = the built-in default, a search engine without tracking"},
    };
    return t;
}
const QStringList &tabNames()
{
    static const QStringList tabs{QStringLiteral("processes"), QStringLiteral("performance"), QStringLiteral("history"), QStringLiteral("startup"),
                                  QStringLiteral("users"), QStringLiteral("details"), QStringLiteral("services")};
    return tabs;
}
const Key *find(const QString &key)
{
    for (const Key &k : table())
        if (key == QLatin1String(k.name))
            return &k;
    return nullptr;
}
}
// The app's own choice. Settings written before the shell-wide switch existed have only
// whiteMode: true is carried over as "light" (pinned), false or nothing as "follow".
// Old "white" values are silently normalised to "light".
QString themeModeOf(const QVariant &mode, const QVariant &white)
{
    const QString m = mode.toString().toLower();
    if (m == QLatin1String("light") || m == QLatin1String("white"))
        return QStringLiteral("light");
    if (m == QLatin1String("follow") || m == QLatin1String("dark"))
        return m;
    return white.toBool() ? QStringLiteral("light") : QStringLiteral("follow");
}
QString themeMode() { return themeModeOf(cfg().value(QStringLiteral("themeMode")), cfg().value(QStringLiteral("whiteMode"))); }
QStringList keys()
{
    QStringList out;
    for (const Key &k : table())
        out << QString::fromLatin1(k.name);
    return out;
}
QString iniKey(const QString &key) { const Key *k = find(key); return k ? QString::fromLatin1(k->ini) : QString(); }
QVariant defaultValue(const QString &key) { const Key *k = find(key); return k ? k->def : QVariant(); }
QString check(const QString &key, const QString &value, QVariant *out)
{
    const Key *k = find(key);
    if (!k)
        return QStringLiteral("unknown key '%1' (keys: %2)").arg(key, keys().join(QStringLiteral(", ")));
    const QString v = value.trimmed();
    if (k->type == 'b') {
        static const QStringList yes{QStringLiteral("true"), QStringLiteral("1"), QStringLiteral("on"), QStringLiteral("yes")};
        static const QStringList no{QStringLiteral("false"), QStringLiteral("0"), QStringLiteral("off"), QStringLiteral("no")};
        if (!yes.contains(v.toLower()) && !no.contains(v.toLower()))
            return QStringLiteral("%1 takes true or false").arg(key);
        *out = yes.contains(v.toLower());
        return {};
    }
    if (key == QLatin1String("themeMode")) {
        const QString m = v.toLower() == QLatin1String("white") ? QStringLiteral("light") : v.toLower();
        if (m != QLatin1String("follow") && m != QLatin1String("dark") && m != QLatin1String("light"))
            return QStringLiteral("themeMode takes follow, dark or light");
        *out = m;
        return {};
    }
    if (key == QLatin1String("font")) {             // "" = the shell's UI font
        if (v.size() > 64 || v.contains(QLatin1Char('/')) || v.contains(QLatin1Char('\n')))
            return QStringLiteral("font takes the name of an installed font family, or nothing for the shell's UI font");
        *out = v;
        return {};
    }
    if (key == QLatin1String("searchUrl")) {         // "" = the built-in default
        const QUrl u(QString(v).replace(QLatin1String("{q}"), QLatin1String("q")));
        if (!v.isEmpty() && (v.size() > 512 || !v.contains(QLatin1String("{q}")) || !u.isValid() || u.host().isEmpty()
                             || (u.scheme() != QLatin1String("https") && u.scheme() != QLatin1String("http"))
                             || std::any_of(v.begin(), v.end(), [](QChar c) { return c.isSpace() || c.unicode() < 0x20; })))
            return QStringLiteral("searchUrl takes an http or https address with {q} where the search words go "
                                  "(at most 512 characters, no spaces), or nothing for the built-in default");
        *out = v;
        return {};
    }
    if (key == QLatin1String("defaultTab")) {
        const QStringList &tabs = tabNames();
        const QString t = v.toLower();
        if (!t.isEmpty() && t != QLatin1String("last") && !tabs.contains(t))
            return QStringLiteral("defaultTab takes last, %1").arg(tabs.join(QStringLiteral(", ")));
        *out = t == QLatin1String("last") ? QString() : t;
        return {};
    }
    bool ok = false;
    if (key == QLatin1String("textSize")) {
        const double d = QString(v).replace(QLatin1Char(','), QLatin1Char('.')).toDouble(&ok);
        if (!ok || (d != 9 && d != 10.5 && d != 12))
            return QStringLiteral("textSize takes 9, 10.5 or 12");
        *out = d;
        return {};
    }
    const int n = v.toInt(&ok);
    if (key == QLatin1String("netUnit") && (!ok || n < 0 || n > 5))
        return QStringLiteral("netUnit takes 0 to 5 (0 auto bits, 1 auto bytes, 2 Kbps, 3 Mbps, 4 KB/s, 5 MB/s)");
    if (key == QLatin1String("updateSpeed") && (!ok || n < 0 || n > 3))
        return QStringLiteral("updateSpeed takes 0 to 3 (0 high, 1 normal, 2 low, 3 paused)");
    if (key == QLatin1String("graphSpan") && (!ok || (n != 30 && n != 60 && n != 120 && n != 300 && n != 900)))
        return QStringLiteral("graphSpan takes 30, 60, 120, 300 or 900 (samples)");
    *out = n;
    return {};
}
// One key as plain data in the shell's common form (nfua_common.cli describe(): kind, default, help,
// takes, and min / max or choices).
QJsonObject describe(const QString &key)
{
    const Key *k = find(key);
    if (!k)
        return {};
    QJsonObject o{{"default", QJsonValue::fromVariant(k->def)}, {"help", QString::fromUtf8(k->help)}};
    auto word = [&o](const QJsonArray &choices, const QString &takes) {
        o["kind"] = QStringLiteral("word");
        o["choices"] = choices;
        o["takes"] = takes;
    };
    auto whole = [&o](int lo, int hi) {
        o["kind"] = QStringLiteral("int");
        o["min"] = lo;
        o["max"] = hi;
        o["takes"] = QStringLiteral("%1..%2").arg(lo).arg(hi);
    };
    if (k->type == 'b') {
        o["kind"] = QStringLiteral("bool");
        o["takes"] = QStringLiteral("on/off");
    } else if (key == QLatin1String("themeMode")) {
        word({QStringLiteral("follow"), QStringLiteral("dark"), QStringLiteral("light")}, QStringLiteral("follow, dark, light"));
    } else if (key == QLatin1String("font")) {
        o["kind"] = QStringLiteral("text");
        o["takes"] = QStringLiteral("text");
        o["max_length"] = 64;
        o["empty"] = true;
    } else if (key == QLatin1String("searchUrl")) {
        o["kind"] = QStringLiteral("text");
        o["takes"] = QStringLiteral("an http(s) address with {q}");
        o["max_length"] = 512;
        o["empty"] = true;
    } else if (key == QLatin1String("textSize")) {
        word({9, 10.5, 12}, QStringLiteral("9, 10.5, 12"));
    } else if (key == QLatin1String("netUnit")) {
        whole(0, 5);
    } else if (key == QLatin1String("updateSpeed")) {
        whole(0, 3);
    } else if (key == QLatin1String("graphSpan")) {
        word({30, 60, 120, 300, 900}, QStringLiteral("30, 60, 120, 300, 900"));
    } else if (key == QLatin1String("defaultTab")) {
        QJsonArray c{QString()};
        for (const QString &t : tabNames())
            c.append(t);
        word(c, QStringLiteral("last (empty), ") + tabNames().join(QStringLiteral(", ")));
    }
    return o;
}
static QByteArray jsonText(const QJsonValue &v)          // one value as JSON text
{
    const QByteArray a = QJsonDocument(QJsonArray{v}).toJson(QJsonDocument::Compact);
    return a.mid(1, a.size() - 2);
}
QByteArray keysJson()
{
    QByteArray out = "{\n";
    const QStringList ks = keys();
    for (int i = 0; i < ks.size(); ++i) {
        const QByteArray one = QJsonDocument(describe(ks[i])).toJson(QJsonDocument::Indented).trimmed();
        out += " " + jsonText(ks[i]) + ": " + QByteArray(one).replace("\n", "\n ") + (i + 1 < ks.size() ? ",\n" : "\n");
    }
    return out + "}";
}
QByteArray keysTable()
{
    QByteArray out = "| key | values | default | what it does |\n|---|---|---|---|";
    for (const QString &k : keys()) {
        const QJsonObject d = describe(k);
        out += "\n| `" + k.toUtf8() + "` | " + d["takes"].toString().toUtf8() + " | `" + jsonText(d["default"]) + "` | " +
               d["help"].toString().toUtf8() + " |";
    }
    return out;
}
QVariant typed(const QString &key, QVariant v)
{
    const QVariant def = defaultValue(key);
    if (!v.isValid() || !v.convert(def.metaType()))
        return def;
    return v;
}
QString text(const QVariant &v)
{
    if (v.typeId() == QMetaType::Bool)
        return v.toBool() ? QStringLiteral("true") : QStringLiteral("false");
    return v.toString();
}
QString configFile()
{
    migrateOnce();                                 // offline --get / --set / --status read and write the folder too
    return xdg("XDG_CONFIG_HOME", "/.config") + QStringLiteral("/config.ini");
}
}
} // namespace U
