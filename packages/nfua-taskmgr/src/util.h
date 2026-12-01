// Small shared helpers: allocation-free /proc reads, number formatting, settings.
#pragma once
#include <functional>
#include <QDateTime>
#include <QJsonObject>
#include <QStringList>
#include <QSettings>
#include <QString>
#include <QTimer>
#include <fcntl.h>
#include <unistd.h>

namespace U {

// Reads a (proc/sysfs) file into buf, NUL-terminated. Returns bytes read or -1.
inline ssize_t readAt(int dirfd, const char *path, char *buf, size_t size)
{
    const int fd = ::openat(dirfd, path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    ssize_t total = 0;
    while (static_cast<size_t>(total) < size - 1) {
        const ssize_t n = ::read(fd, buf + total, size - 1 - total);
        if (n <= 0)
            break;
        total += n;
    }
    ::close(fd);
    buf[total] = '\0';
    return total;
}
inline ssize_t readFile(const char *path, char *buf, size_t size) { return readAt(AT_FDCWD, path, buf, size); }
QByteArray slurp(const QString &path, qint64 limit = 1 << 20);

// Network adapters: /proc/net/dev and /sys/class/net/<dev> are read under $NFUA_SYSROOT when that tree
// has a proc/net/dev of its own (a stand-in for the tests), else the real ones.
const QString &netRoot();                      // "" (real) or the stand-in root, no trailing slash
bool isValidNetDev(const QString &dev);        // single clean sysfs interface segment (never ., .., /, \, spaces, control chars)
QString netSys(const QString &dev, const char *file);   // <root>/sys/class/net/<dev>/<file>
// Shown in Performance: operstate "up"; or "unknown" (tunnels and VPN adapters whose driver keeps
// no link state) while the adapter is switched on (IFF_UP) and has a carrier. lo never.
bool netShown(const QString &dev);

// "key:   value kB" style lookup in a text block. Returns -1 when missing.
long long fieldValue(const char *text, const char *key);

QString num(double v, int decimals = 0);       // the one number format of the app: 1,053.8
QString num(qulonglong v);
QString dateText(const QDateTime &t, bool longFormat = false);   // the one date / time format of the app
namespace Region {                             // the shell-wide regional format file (see util.cpp)
void init(const std::function<void()> &changed);   // read it and watch it; changed() runs after a real change
bool reload();
QString file();
QString numbersName();                         // "en_US", "uk_UA", ... or "system"
QString datesName();
QString numbersLocale();                       // the locale really in use ("uk_UA" when the setting is "system")
QString datesLocale();
QJsonObject sample(const QString &name, qint64 secs);   // what a named locale prints (for the tests)
}
namespace ShellTheme {                         // the shell-wide dark / light / accent file (see util.cpp)
void init(const std::function<void()> &changed);   // read it and watch it; changed() runs after a real change
bool reload();
QString file();
bool light();                                  // what the shell asks of app windows
QString accent();                              // shell accent colour ("#rrggbb"), fallback "#0078d7"
bool envPinned();                              // $NFUA_SHELL_THEME decides (tests), the file is not read
}
QString fmtBytes(double bytes, int decimals = 1);          // "1,5 GB" style with IEC/SI units
QString fmtMemMB(double kb);                               // "123,4 MB"
QString fmtRateBytes(double bytesPerSec);                  // "1,2 MB/s"
QString fmtRateBits(double bytesPerSec);                   // network speed in the chosen unit: "1,2 Mbps"
QString fmtNetColumn(double bytesPerSec);                  // the Processes column: Mbps by default, or the chosen unit
// Options > Network units: 0 Kbps/Mbps as fits, 1 KB/s / MB/s as fits, 2 Kbps, 3 Mbps, 4 KB/s, 5 MB/s
int netUnit();
void setNetUnit(int unit);
QString fmtDuration(qint64 seconds);                       // "1:02:03:04" (d:hh:mm:ss)
QString fmtCpuTime(double seconds);                        // "0:01:23"
QString fmtPct(double v, int decimals = 1);                // "12,3%"
QString userName(uint uid);
int cpuCount();
long clockTicks();
qint64 bootTimeMs();                                       // wall clock of boot (ms since epoch)
qint64 monoMs();                                           // monotonic milliseconds
quint64 currentBootTicks();                                // clock ticks since boot (matches /proc/<pid>/stat starttime)
QString shellQuote(const QString &s);
// True when an environment variable name or "NAME=VALUE" entry marks an automation session
// (loaded from nfua_common/data/automation.txt).
bool isAgentEnvKey(const char *name);
bool isAgentEnvEntry(const char *entry);
// The first automation-session marker variable of this process's environment ("" = none): such a session
// never changes the system through polkit (no pkexec, no interactive system-manager call: the password
// dialog would come up on the user's own screen).
QString automationSessionVar();
QString automationLabel();
// Dynamic text for a menu / action / button title: '&' doubled, so it shows as itself, never as an access key.
inline QString plainTitle(QString s) { return s.replace(QLatin1Char('&'), QStringLiteral("&&")); }
QStringList splitCommand(const QString &cmd);              // shell-like split, quotes honoured

// Settings: one INI file, written 2 s after the last change and on exit / signals.
class Config : public QObject {
public:
    static Config &get();
    QVariant value(const QString &key, const QVariant &def = {}) const { return s->value(key, def); }
    bool flag(const QString &key, bool def = false) const { return s->value(key, def).toBool(); }
    int num(const QString &key, int def = 0) const { return s->value(key, def).toInt(); }
    void set(const QString &key, const QVariant &v);
    void saveNow();
    QString dir() const;       // config directory
    QString dataDir() const;   // $XDG_DATA_HOME/nfua/taskmgr
    QString cacheDir() const;
private:
    Config();
    QSettings *s;
    QTimer timer;
};
inline Config &cfg() { return Config::get(); }

// The options other programs may read and change (`nfua-taskmgr --get / --set / --status`).
namespace Settings {
QString themeModeOf(const QVariant &mode, const QVariant &white);
QString themeMode();                           // "follow" | "dark" | "light": the app's own choice ("white" / whiteMode=true accepted as alias)

QStringList keys();
QString iniKey(const QString &key);                        // "" = no such key
QVariant defaultValue(const QString &key);
// Checks and normalises a value typed by a caller. Returns the reason it is refused, or "" (then *out is set).
// A font family is only checked for shape here; the caller checks that it is installed.
QString check(const QString &key, const QString &value, QVariant *out);
QVariant typed(const QString &key, QVariant v);            // a value read from the file, in the key's own type
QString text(const QVariant &v);                           // as printed by --get
QString configFile();                                      // without creating anything
// `--keys [--json]`: the keys in the shell's common form (nfua_common.cli: the README table, or
// {key: {kind, default, help, takes, min / max | choices | max_length}} in table order). Pure: no
// settings file, no folder, no display.
QJsonObject describe(const QString &key);
QByteArray keysJson();
QByteArray keysTable();
}
// Once per account: any pre-rename folders copied to ~/.config/nfua/taskmgr, ~/.local/share/nfua/taskmgr.
// Returns the folders made now.
QStringList migrateFolders();
void migrateOnce();                                        // migrateFolders() once per process, before the folders' first use
QString command(const QStringList &names);                 // another app's command: new name first
QStringList legacyNames(const QString &kind, const QString &newName);
QString commonDir();
QString shellDir();                                        // nfua/shell, or legacy folder while only that exists

} // namespace U
