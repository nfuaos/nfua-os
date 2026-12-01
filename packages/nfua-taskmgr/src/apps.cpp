#include "apps.h"
#include "procctl.h"
#include "theme.h"
#include "util.h"
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QImageReader>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QThread>

namespace {

struct ProtectedInfo {
    QString file;            // the library's nfua_common/data/protected.txt (or the test's stand-in)
    QString legacy;          // the library's nfua_common/data/legacy-names.txt: old names of protected new ones
    QStringList files;       // every file read
    bool fromFile = false;   // false = the built-in fallback list is used
    int names = 0;
};
ProtectedInfo &protectedInfo()
{
    static ProtectedInfo i = [] {
        ProtectedInfo r;
        // stand-in files only with the test hook on
        const bool test = qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST") != 0;
        const QString standIn = test ? qEnvironmentVariable("NFUA_TASKMGR_PROTECTED_FILE") : QString();
        if (!standIn.isEmpty()) {
            r.file = standIn;
            r.legacy = qEnvironmentVariable("NFUA_TASKMGR_LEGACY_FILE");    // none: no old names
            r.files = r.legacy.isEmpty() ? QStringList{r.file} : QStringList{r.file, r.legacy};
            return r;
        }
        // The library: U::commonDir() ($NFUA_COMMON, packaged TM_COMMON_DIR, or sibling nfua-common).
        const QString lib = U::commonDir();
        r.file = lib + QStringLiteral("/nfua_common/data/protected.txt");
        r.legacy = lib + QStringLiteral("/nfua_common/data/legacy-names.txt");
        r.files = {r.file, r.legacy};
        return r;
    }();
    return i;
}

const QSet<QString> &interpreters()
{
    static const QSet<QString> s = {"python3", "python", "bash", "sh", "dash", "zsh", "node", "nodejs", "perl", "ruby", "lua",
                                    "java", "env", "busybox", "python3.13", "python3.14", "python3.12"};
    return s;
}
// Pieces of the desktop session and its plumbing (the "System processes" section).
const QSet<QString> &sessionParts()
{
    static const QSet<QString> s = {
        "Xorg", "X", "Xwayland", "lightdm", "xfce4-session", "xfwm4", "xfsettingsd", "xfconfd", "xfce4-panel", "wrapper-2.0",
        "xfdesktop", "xfce4-notifyd", "xfce4-power-man", "xfce4-screensav", "xfce4-screensaver", "light-locker", "xiccd",
        "xfce-polkit", "polkit-gnome-au", "polkit-kde-auth", "dbus-daemon", "dbus-broker", "dbus-broker-lau", "systemd",
        "(sd-pam)", "pipewire", "pipewire-pulse", "wireplumber", "pulseaudio", "gvfsd", "gvfsd-fuse", "gvfsd-trash",
        "gvfsd-metadata", "gvfsd-network", "gvfsd-dnssd", "gvfsd-recent", "gvfs-udisks2-vo", "gvfs-mtp-volume",
        "gvfs-gphoto2-vo", "gvfs-afc-volume", "gvfs-goa-volume", "at-spi-bus-laun", "at-spi2-registr", "xdg-desktop-por",
        "xdg-document-po", "xdg-permission-", "gnome-keyring-d", "ssh-agent", "gpg-agent", "dconf-service", "tumblerd",
        "xcape", "imwheel", "ibus-daemon", "im-launch", "Thunar", "obexd", "rtkit-daemon", "xsettingsd", "xbindkeys",
        "evolution-sourc", "evolution-calen", "evolution-addre", "goa-daemon", "goa-identity-se", "gcr-ssh-agent",
        "xfce4-volumed", "nm-applet", "blueman-applet", "blueman-tray", "upowerd", "udisksd", "colord", "geoclue"};
    return s;
}
// Ending one of these ends the session (or the machine). The shell-wide list is the library's
// data/protected.txt plus any legacy names its legacy-names.txt gives them (read once at start, so a name
// added there counts without a rebuild); the list below is only the fallback for when that file cannot be read. Keep it the first brace list here:
// the library's drift test reads it.
const QSet<QString> &criticalNames()
{
    static const QSet<QString> builtin = {"Xorg", "X", "Xwayland", "lightdm", "lightdm-gtk-greeter", "nfua-greeter",
                                          "xfce4-session", "xfwm4", "dbus-daemon", "dbus-broker", "init", "systemd",
                                          "(sd-pam)", "systemd-logind", "systemd-journal", "systemd-udevd",
                                          "nfua-lockscreen", "xsecurelock", "saver_nfua", "auth_nfua", "nfua-power",
                                          "nfua-keys", "nfua-keys-watch", "nfua-cad", "nfua-scroll", "nfua-scroll-watch"};
    static const QSet<QString> s = [] {
        ProtectedInfo &info = protectedInfo();
        QSet<QString> names;
        QFile f(info.file);
        if (f.open(QIODevice::ReadOnly)) {
            // one name per line: the first word, up to '#' or white space (the file's own rules)
            for (const QByteArray &raw : f.readAll().split('\n')) {
                const QByteArray line = raw.left(raw.indexOf('#') < 0 ? raw.size() : raw.indexOf('#')).simplified();
                if (!line.isEmpty())
                    names.insert(QString::fromUtf8(line.left(line.indexOf(' ') < 0 ? line.size() : line.indexOf(' '))));
            }
        }
        info.fromFile = !names.isEmpty();
        if (!info.fromFile)
            names = builtin;
        // The old names of protected programs ("KIND NEW OLD..." rows of kind name or folder: a
        // program's process name, a Python resident's project folder): the ones started before the
        // rename still run under them.
        QFile lf(info.legacy);
        if (!info.legacy.isEmpty() && lf.open(QIODevice::ReadOnly)) {
            const QSet<QString> current = names;
            for (const QByteArray &raw : lf.readAll().split('\n')) {
                const QList<QByteArray> w = raw.left(raw.indexOf('#') < 0 ? raw.size() : raw.indexOf('#')).simplified().split(' ');
                if (w.size() < 3 || (w[0] != "name" && w[0] != "folder") || !current.contains(QString::fromUtf8(w[1])))
                    continue;
                for (int k = 2; k < w.size(); ++k)
                    names.insert(QString::fromUtf8(w[k]));
            }
        }
        info.names = names.size();
        // /proc/<pid>/comm keeps 15 bytes: a longer name matches by its first 15
        for (const QString &n : QSet<QString>(names))
            if (n.toUtf8().size() > 15)
                names.insert(QString::fromUtf8(n.toUtf8().left(15)));
        return names;
    }();
    return s;
}
// Python residents run as "python3 …/<project>/run.py": also matched on the script's folder or name
// (nfua_common.protected.matches does the same).
bool protectedScript(const QString &comm, const QString &cmd)
{
    if (!comm.startsWith(QLatin1String("python")))
        return false;
    const QStringList argv = cmd.split(QLatin1Char(' '), Qt::SkipEmptyParts);
    if (argv.size() < 2 || argv[1].startsWith(QLatin1Char('-')))
        return false;
    const QFileInfo script(argv[1]);
    const QSet<QString> &names = criticalNames();
    return names.contains(script.absoluteDir().dirName()) || names.contains(script.completeBaseName());
}

// Programs whose children are programs of their own, not part of them.
const QSet<QString> &launcherNames()
{
    static const QSet<QString> s = {"systemd", "xfce4-session", "xfsettingsd", "xfwm4", "xfce4-panel", "wrapper-2.0", "xfdesktop",
                                    "lightdm", "dbus-daemon", "dbus-broker", "sshd", "cron", "login", "kthreadd", "xbindkeys",
                                    "sudo", "su", "tmux: server", "screen", "Thunar", "xfce4-appfinder", "systemd-run"};
    return s;
}
const QHash<QString, QString> &exeAliases()
{
    static const QHash<QString, QString> m = {{"chrome", "google-chrome"}, {"soffice.bin", "libreoffice-startcenter"},
                                              {"firefox-bin", "firefox"}, {"gnome-terminal-server", "org.gnome.Terminal"}};
    return m;
}

// True when `word` appears in the command line as a whole argument (not as part of a longer path).
bool hasWord(const QString &cmd, const QString &word)
{
    int at = 0;
    while ((at = cmd.indexOf(word, at)) >= 0) {
        const int end = at + word.size();
        if ((at == 0 || cmd[at - 1] == QLatin1Char(' ')) && (end == cmd.size() || cmd[end] == QLatin1Char(' ')))
            return true;
        at = end;
    }
    return false;
}

QVector<DesktopEntry> scanDesktopEntries()
{
    QVector<DesktopEntry> out;
    QStringList dirs;
    dirs << qEnvironmentVariable("XDG_DATA_HOME", QDir::homePath() + QStringLiteral("/.local/share")) + QStringLiteral("/applications");
    const QStringList dataDirs = qEnvironmentVariable("XDG_DATA_DIRS", QStringLiteral("/usr/local/share:/usr/share")).split(QLatin1Char(':'), Qt::SkipEmptyParts);
    for (const QString &d : dataDirs)
        dirs << QDir::cleanPath(d) + QStringLiteral("/applications");
    dirs << QStringLiteral("/var/lib/flatpak/exports/share/applications") << QStringLiteral("/var/lib/snapd/desktop/applications");
    dirs.removeDuplicates();
    QSet<QString> seen;
    for (const QString &dir : std::as_const(dirs)) {
        const QStringList files = QDir(dir).entryList({QStringLiteral("*.desktop")}, QDir::Files);
        for (const QString &f : files) {
            if (seen.contains(f))
                continue;                      // earlier directories win, as the XDG spec says
            seen.insert(f);
            const QByteArray data = U::slurp(dir + QLatin1Char('/') + f, 1 << 16);
            DesktopEntry e;
            e.id = f.chopped(8);
            bool inMain = false;
            QString exec;
            for (const QByteArray &rawLine : data.split('\n')) {
                const QByteArray line = rawLine.trimmed();
                if (line.startsWith('[')) {
                    inMain = line == "[Desktop Entry]";
                    continue;
                }
                if (!inMain)
                    continue;
                if (line.startsWith("Name=") && e.name.isEmpty())
                    e.name = QString::fromUtf8(line.mid(5));
                else if (line.startsWith("Icon="))
                    e.icon = QString::fromUtf8(line.mid(5));
                else if (line.startsWith("Exec="))
                    exec = QString::fromUtf8(line.mid(5));
                else if (line.startsWith("StartupWMClass="))
                    e.wmClass = QString::fromUtf8(line.mid(15)).toLower();
            }
            if (e.name.isEmpty() || exec.isEmpty())
                continue;
            // Program of the Exec line: skip env / VAR=value; for interpreters keep the script.
            const QStringList tokens = QProcess::splitCommand(exec);
            QString prog;
            for (int i = 0; i < tokens.size(); ++i) {
                const QString &t = tokens[i];
                if (t == QLatin1String("env") || t.contains(QLatin1Char('=')) || t.startsWith(QLatin1Char('-')) || t.startsWith(QLatin1Char('%')))
                    continue;
                const QString base = t.section(QLatin1Char('/'), -1);
                if (interpreters().contains(base)) {
                    for (int j = i + 1; j < tokens.size(); ++j)
                        if (!tokens[j].startsWith(QLatin1Char('-')) && !tokens[j].startsWith(QLatin1Char('%')) && tokens[j].contains(QLatin1Char('/'))) {
                            prog = QStringLiteral("script:") + tokens[j];
                            break;
                        }
                    break;
                }
                prog = base;
                break;
            }
            e.exe = prog;
            out.append(e);
        }
    }
    return out;
}

QVector<CloneItem> readCatalog(const QString &file)
{
    QVector<CloneItem> out;
    const QJsonArray arr = QJsonDocument::fromJson(U::slurp(file)).object().value(QStringLiteral("items")).toArray();
    for (const QJsonValue &v : arr) {
        const QJsonObject o = v.toObject();
        CloneItem c;
        c.id = o.value("id").toString();
        c.name = o.value("name").toString();
        c.owner = o.value("owner").toString();
        c.script = o.value("script").toString();
        c.comm = o.value("comm").toString().left(15);
        c.unit = o.value("unit").toString();
        c.kind = o.value("kind").toString();
        c.confirm = o.value("confirm").toString();
        c.closesWindows = o.value("closes_windows").toBool();
        c.essential = o.value("essential").toBool();
        for (const QJsonValue &a : o.value("match_args").toArray())
            c.matchArgs << a.toString();
        for (const QJsonValue &a : o.value("quit").toArray())
            c.quit << a.toString();
        if (!c.id.isEmpty())
            out.append(c);
    }
    return out;
}

bool isGenericGroupName(const QString &name)
{
    if (Apps::isInterpreter(name))
        return true;
    static const QSet<QString> genericEntries = {
        QStringLiteral("run.py"),
        QStringLiteral("main.py"),
        QStringLiteral("app.py"),
        QStringLiteral("__main__.py"),
        QStringLiteral("gui.py"),
        QStringLiteral("cli.py"),
        QStringLiteral("start.py"),
        QStringLiteral("index.js"),
        QStringLiteral("main.js"),
        QStringLiteral("app.js"),
        QStringLiteral("server.js"),
    };
    return genericEntries.contains(name.toLower());
}

} // namespace

Apps::Apps(QObject *parent) : QObject(parent) {}

QString Apps::bridgePath()
{
    const QString env = qEnvironmentVariable("NFUA_TASKMGR_BRIDGE");
    return env.isEmpty() ? QStringLiteral(TM_SOURCE_DIR "/tools/bridge.py") : env;
}
bool Apps::isInterpreter(const QString &comm) { return interpreters().contains(comm); }

QJsonObject Apps::protectedStatus()
{
    criticalNames();                              // read the file if nothing has yet
    const ProtectedInfo &i = protectedInfo();
    QJsonObject o;
    o["file"] = i.file;
    o["files"] = QJsonArray::fromStringList(i.files);
    o["fromFile"] = i.fromFile;
    o["names"] = i.names;
    return o;
}

void Apps::loadAsync()
{
    QThread *t = QThread::create([this] {
        QVector<DesktopEntry> es = scanDesktopEntries();
        // The clone catalog is NFUA Startup's; the bridge exports it as JSON, cached until
        // its catalog.py changes.
        const QString cache = U::cfg().cacheDir() + QStringLiteral("/catalog.json");
        const QString bridge = bridgePath();
        QString startupDir = qEnvironmentVariable("NFUA_TASKMGR_AUTORUNS");
        if (startupDir.isEmpty()) {                     // NFUA Startup's folder next to this one (new name first)
            for (const char *name : {"/../nfua-startup", "/../autorunstuner"}) {
                startupDir = QDir::cleanPath(QStringLiteral(TM_SOURCE_DIR) + QLatin1String(name));
                if (QFileInfo::exists(startupDir))
                    break;
            }
        }
        const QString catalogPy = startupDir + QStringLiteral("/catalog.py");
        const QFileInfo ci(cache), pi(catalogPy), bi(bridge);
        if (pi.exists() && bi.exists() && (!ci.exists() || ci.lastModified() < pi.lastModified() || ci.lastModified() < bi.lastModified())) {
            QDir().mkpath(U::cfg().cacheDir());
            QProcess p;
            Ctl::configureChild(p);
            p.start(QStringLiteral("python3"), {bridge, QStringLiteral("catalog"), QStringLiteral("--out"), cache});
            p.waitForFinished(15000);
        }
        QVector<CloneItem> items = readCatalog(cache);
        QMetaObject::invokeMethod(this, [this, es, items] { install(es, items); }, Qt::QueuedConnection);
    });
    connect(t, &QThread::finished, t, &QObject::deleteLater);
    t->start(QThread::LowPriority);
}

void Apps::install(QVector<DesktopEntry> es, QVector<CloneItem> items)
{
    entries = std::move(es);
    byExe.clear();
    byClass.clear();
    byId.clear();
    for (int i = 0; i < entries.size(); ++i) {
        const DesktopEntry &e = entries[i];
        if (!e.exe.isEmpty() && !byExe.contains(e.exe))
            byExe.insert(e.exe, i);
        if (!e.wmClass.isEmpty() && !byClass.contains(e.wmClass))
            byClass.insert(e.wmClass, i);
        byId.insert(e.id.toLower(), i);
    }
    cloneList = std::move(items);
    idents.clear();
    ++epoch;
    emit changed();
}

QString Apps::unitOf(const QString &cgroup) const
{
    int end = cgroup.size();
    while (end > 0) {
        const int slash = cgroup.lastIndexOf(QLatin1Char('/'), end - 1);
        const QStringView part = QStringView(cgroup).mid(slash + 1, end - slash - 1);
        if (part.endsWith(QLatin1String(".service")) || part.endsWith(QLatin1String(".scope")))
            return part.toString();
        if (slash <= 0)
            break;
        end = slash;
    }
    return QString();
}

const Ident &Apps::identify(const ProcRec &p)
{
    Ident &id = idents[p.pid];
    const void *tag = p.cmd.constData();
    if (id.start == p.start && id.cmdTag == tag && !id.key.isEmpty())
        return id;
    id = Ident();
    id.start = p.start;
    id.cmdTag = tag;
    const QString &comm = p.name;
    if (p.kernel) {
        id.key = QStringLiteral("kernel");
        id.name = comm;
        id.critical = true;
        return id;
    }
    if (p.pid == ::getpid()) {
        id.key = QStringLiteral("app:nfua-taskmgr");
        id.name = QStringLiteral("Task Manager");
        id.icon = QStringLiteral(":self");
        return id;
    }
    id.sessionPart = sessionParts().contains(comm);
    id.critical = p.pid == 1 || criticalNames().contains(comm) || protectedScript(comm, p.cmd);
    // Test hook: lets a test's own dummy stand in for a session part (only with the test hook on).
    static const QString testCritical = qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST") ? qEnvironmentVariable("NFUA_TASKMGR_TEST_CRITICAL") : QString();
    if (!testCritical.isEmpty() && comm == testCritical)
        id.critical = true;
    id.launcher = p.pid == 1 || launcherNames().contains(comm);

    // 1. A resident clone from NFUA Startup's catalog?
    const QString unit = unitOf(p.cgroup);
    for (int i = 0; i < cloneList.size(); ++i) {
        const CloneItem &c = cloneList[i];
        bool hit = false;
        if (!c.script.isEmpty() && hasWord(p.cmd, c.script)) {
            hit = true;
            for (const QString &a : c.matchArgs)
                if (!p.cmd.contains(a))
                    hit = false;
            // "python3 x.py --quit" style helpers are not the resident process itself
        } else if (!c.unit.isEmpty() && c.unit == unit && c.unit.endsWith(QLatin1String(".service"))) {
            hit = true;
        } else if (!c.comm.isEmpty() && c.comm == comm) {
            hit = true;
        }
        if (hit) {
            id.clone = i;
            id.key = QStringLiteral("clone:") + c.id;
            id.name = c.name;
            const int paren = id.name.indexOf(QLatin1String(" ("));
            if (paren > 0)
                id.name.truncate(paren);
            id.sessionPart = true;
            id.launcher = true;
            break;
        }
    }
    // 2. Script run by an interpreter: the script is the program.
    QString script;
    if (interpreters().contains(comm) || interpreters().contains(p.exe.section(QLatin1Char('/'), -1))) {
        const QList<QStringView> tok = QStringView(p.cmd).split(QLatin1Char(' '), Qt::SkipEmptyParts);
        for (int i = 1; i < tok.size() && i < 8; ++i) {
            if (tok[i] == QLatin1String("-m") && i + 1 < tok.size()) {
                script = tok[i + 1].toString();
                break;
            }
            if (tok[i] == QLatin1String("-c"))
                break;
            if (tok[i].startsWith(QLatin1Char('-')) || tok[i].contains(QLatin1Char('=')))
                continue;
            script = tok[i].toString();
            break;
        }
    }
    const QString exeBase = p.exe.section(QLatin1Char('/'), -1);
    int entry = -1;
    if (!script.isEmpty())
        entry = byExe.value(QStringLiteral("script:") + script, -1);
    if (entry < 0 && script.isEmpty() && !exeBase.isEmpty()) {
        // the entry named after the program first ("thunar.desktop", not "thunar-bulk-rename.desktop")
        entry = byId.value(exeAliases().value(exeBase, exeBase).toLower(), -1);
        if (entry < 0)
            entry = byExe.value(exeBase, -1);
    }
    if (entry >= 0)
        id.icon = entries[entry].icon;
    if (id.clone >= 0)
        return id;
    if (entry >= 0) {
        id.key = QStringLiteral("app:") + entries[entry].id;
        id.name = entries[entry].name;
    } else if (!script.isEmpty()) {
        id.key = QStringLiteral("script:") + script;
        id.name = script.section(QLatin1Char('/'), -1);
    } else {
        // comm is cut at 15 characters; the executable's file name is the full one
        id.name = !exeBase.isEmpty() && exeBase.startsWith(comm) && !exeBase.endsWith(QLatin1String(" (deleted)")) ? exeBase : comm;
        id.key = p.exe.isEmpty() ? QStringLiteral("comm:") + comm : QStringLiteral("exe:") + p.exe;
        if (p.pid == 1)
            id.name = QStringLiteral("System and Service Manager (systemd)");
        else if (comm == QLatin1String("systemd"))
            id.name = QStringLiteral("User Service Manager (systemd)");
        else if (comm == QLatin1String("Xorg"))
            id.name = QStringLiteral("Display Server (Xorg)");
        else if (comm == QLatin1String("xfwm4"))
            id.name = QStringLiteral("Desktop Window Manager (xfwm4)");
        else if (comm == QLatin1String("xfce4-session"))
            id.name = QStringLiteral("Xfce Session Manager");
        else if (comm == QLatin1String("xfsettingsd"))
            id.name = QStringLiteral("Xfce Settings Daemon");
        else if (comm == QLatin1String("lightdm"))
            id.name = QStringLiteral("Logon Application (lightdm)");
    }
    return id;
}

std::vector<Group> Apps::buildGroups(const Snapshot &snap, const QVector<WinInfo> &wins)
{
    const std::vector<ProcRec> &ps = snap.procs;
    const int n = static_cast<int>(ps.size());
    std::vector<Group> groups;
    if (!n)
        return groups;
    const uint myUid = ::getuid();
    const int self = ::getpid();
    auto indexOf = [&](int pid) {
        auto it = std::lower_bound(ps.begin(), ps.end(), pid, [](const ProcRec &p, int v) { return p.pid < v; });
        return it != ps.end() && it->pid == pid ? static_cast<int>(it - ps.begin()) : -1;
    };
    std::vector<int> parent(n), root(n, -2);
    std::vector<const Ident *> ident(n);
    std::vector<char> forced(n, 0);
    for (int i = 0; i < n; ++i) {
        parent[i] = ps[i].kernel ? -1 : indexOf(ps[i].ppid);
        ident[i] = &identify(ps[i]);
    }
    // A shell script whose job is to run a resident clone ("/bin/sh ~/.local/bin/nfua-taskbar"
    // -> python3 taskbar.py) is that clone's wrapper: it takes the clone's identity.
    for (int i = 0; i < n; ++i) {
        const int pi = parent[i];
        if (pi >= 0 && ident[i]->clone >= 0 && ident[pi]->clone < 0 && !ident[pi]->launcher && !ps[pi].kernel
            && ident[pi]->key.startsWith(QLatin1String("script:")))
            ident[pi] = ident[i];
    }
    // A process starts a group of its own when its parent is a launcher (init, the session,
    // a resident clone...) or lives in another systemd service; otherwise it belongs to its parent.
    auto isRoot = [&](int i) {
        const int pi = parent[i];
        if (pi < 0 || forced[i] || ps[i].kernel)
            return true;
        if (ps[pi].kernel || ident[pi]->launcher)
            return true;
        if (ident[i]->clone >= 0 && ident[i]->clone != ident[pi]->clone)
            return true;
        return false;
    };
    auto resolve = [&] {
        std::fill(root.begin(), root.end(), -2);
        std::vector<int> chain;
        for (int i = 0; i < n; ++i) {
            if (root[i] != -2)
                continue;
            chain.clear();
            int cur = i;
            while (root[cur] == -2 && !isRoot(cur) && chain.size() < 256) {
                chain.push_back(cur);
                cur = parent[cur];
            }
            const int r = root[cur] != -2 ? root[cur] : cur;
            root[cur] = r;
            for (int c : chain)
                root[c] = r;
        }
    };
    resolve();
    // A window owner that is a different program than the group it would fall into (an app
    // started from a terminal or a wrapper script, a game under its launcher) is its own app.
    bool again = false;
    std::vector<int> winOwner(wins.size(), -1);
    for (int w = 0; w < wins.size(); ++w) {
        const int i = indexOf(wins[w].pid);
        winOwner[w] = i;
        if (i >= 0 && root[i] != i && ident[i]->key != ident[root[i]]->key && !forced[i]) {
            forced[i] = 1;
            again = true;
        }
    }
    if (again)
        resolve();

    QHash<QString, int> byKey;
    byKey.reserve(256);
    std::vector<int> groupOf(n, -1);
    for (int i = 0; i < n; ++i) {
        const int r = root[i];
        const ProcRec &rp = ps[r];
        QString key;
        int kind = KindApp;
        QString svc;
        if (rp.kernel) {
            key = QStringLiteral("kernel");
            kind = KindSystem;
        } else if (rp.cgroup.startsWith(QLatin1String("/system.slice/")) && ident[r]->clone < 0) {
            svc = unitOf(rp.cgroup);
            if (!svc.isEmpty()) {
                key = QStringLiteral("svc:") + svc;
                kind = KindService;
            }
        }
        if (key.isEmpty())
            key = ident[r]->key + (rp.uid != myUid ? QStringLiteral("@") + QString::number(rp.uid) : QString());
        int g = groupOf[r];
        if (g < 0) {
            auto it = byKey.constFind(key);
            if (it != byKey.constEnd()) {
                g = *it;
            } else {
                g = static_cast<int>(groups.size());
                byKey.insert(key, g);
                Group ng;
                ng.key = key;
                ng.kind = kind;
                ng.uid = rp.uid;
                ng.leader = r;
                if (kind == KindSystem) {
                    ng.name = QStringLiteral("System");
                    ng.critical = true;
                } else if (kind == KindService) {
                    // the unit's name without its suffix: ".service" or ".scope" (unitOf gives either)
                    QString nice = svc;
                    nice.chop(nice.endsWith(QLatin1String(".service")) ? 8 : nice.endsWith(QLatin1String(".scope")) ? 6 : 0);
                    ng.name = QStringLiteral("Service Host: ") + nice;
                    ng.icon = QStringLiteral(":service");
                } else {
                    ng.name = ident[r]->name;
                    ng.icon = ident[r]->icon;
                    ng.clone = ident[r]->clone;
                }
                groups.push_back(std::move(ng));
            }
            groupOf[r] = g;
        }
        groupOf[i] = g;
        Group &grp = groups[g];
        grp.procs.append(i);
        const ProcRec &p = ps[i];
        grp.cpu += p.cpu;
        grp.memKb += p.memKb;
        grp.disk += p.diskRate;
        grp.net += p.netRate;
        grp.vramKb += p.vramKb;
        grp.cpuTicks += p.cpuTicks;
        grp.netBytes += p.netBytes;
        if (p.gpu > grp.gpu || (!grp.gpuEngine && p.gpuEngine)) {
            grp.gpu = qMax(grp.gpu, p.gpu);
            grp.gpuEngine = p.gpuEngine;
        }
        grp.sessionPart |= ident[i]->sessionPart && i == r;
        grp.critical |= ident[i]->critical;
        grp.hasSelf |= p.pid == self;
        if (i == r && r < grp.leader)
            grp.leader = r;
    }
    for (int w = 0; w < wins.size(); ++w)
        if (winOwner[w] >= 0)
            groups[groupOf[winOwner[w]]].wins.append(wins[w]);
    for (Group &g : groups) {
        g.cpu = qMin(g.cpu, 100.f);
        g.gpu = qMin(g.gpu, 100.f);
        bool allStopped = !g.procs.isEmpty();
        for (int i : std::as_const(g.procs))
            if (ps[i].state != 'T')
                allStopped = false;
        g.suspended = allStopped && g.kind != KindSystem;
        // Resolve generic interpreter/entrypoint group names via window WM_CLASS or window title.
        if (g.kind == KindApp && !g.wins.isEmpty() && isGenericGroupName(g.name)) {
            bool resolved = false;
            for (const WinInfo &w : std::as_const(g.wins)) {
                if (w.wmClass.isEmpty())
                    continue;
                int entry = byClass.value(w.wmClass, -1);
                if (entry < 0)
                    entry = byId.value(w.wmClass, -1);
                if (entry >= 0) {
                    g.name = entries[entry].name;
                    if (g.icon.isEmpty())
                        g.icon = entries[entry].icon;
                    resolved = true;
                    break;
                }
            }
            if (!resolved) {
                for (const WinInfo &w : std::as_const(g.wins)) {
                    const QString title = w.title.trimmed();
                    if (!title.isEmpty()) {
                        g.name = title;
                        break;
                    }
                }
            }
        }
        if (!g.wins.isEmpty() && g.kind == KindApp)
            g.section = SecApps;
        else if (g.kind != KindApp || g.sessionPart || g.clone >= 0 || g.uid != myUid)
            g.section = SecWindows;
        else
            g.section = SecBackground;
    }
    if (int(idents.size()) > 3 * n + 64) {           // forget processes that are gone
        QSet<int> alive;
        for (const ProcRec &p : ps)
            alive.insert(p.pid);
        for (auto it = idents.begin(); it != idents.end();)
            it = alive.contains(it->first) ? std::next(it) : idents.erase(it);
    }
    return groups;
}

// ------------------------------------------------------------------ icons
void Apps::beginIconFrame() { iconBudgetStart = QDateTime::currentMSecsSinceEpoch(); }

QPixmap Apps::icon(const QString &name, int px, qreal dpr, bool *pending)
{
    if (name.isEmpty())
        return Theme::genericIcon(0, px, dpr);
    if (name == QLatin1String(":service"))
        return Theme::genericIcon(1, px, dpr);
    if (name == QLatin1String(":system"))
        return Theme::genericIcon(2, px, dpr);
    if (name == QLatin1String(":self"))
        return Theme::appIcon().pixmap(QSize(px, px));
    const QString key = name + QLatin1Char('@') + QString::number(int(px * dpr));
    auto it = iconCache.constFind(key);
    if (it != iconCache.constEnd())
        return it->isNull() ? Theme::genericIcon(0, px, dpr) : *it;
    if (QDateTime::currentMSecsSinceEpoch() - iconBudgetStart > 4) {
        if (pending)
            *pending = true;                   // out of time for this frame: generic for now
        return Theme::genericIcon(0, px, dpr);
    }
    if (!themeSet) {
        themeSet = true;
        QIcon::setThemeName(Theme::iconThemeName());
        QIcon::setFallbackThemeName(QStringLiteral("hicolor"));
    }
    QPixmap pm;
    const int want = int(px * dpr);
    if (name.startsWith(QLatin1Char('/'))) {
        QImageReader reader(name);
        if (reader.canRead()) {
            reader.setScaledSize(QSize(want, want));
            pm = QPixmap::fromImage(reader.read());
        }
    } else {
        const QIcon ic = QIcon::fromTheme(name);
        if (!ic.isNull())
            pm = ic.pixmap(QSize(px, px), dpr);
        if (pm.isNull()) {                     // not in the theme: the classic pixmaps folder
            for (const char *ext : {".png", ".svg", ".xpm"}) {
                const QString f = QStringLiteral("/usr/share/pixmaps/") + name + QLatin1String(ext);
                if (QFile::exists(f)) {
                    QImageReader reader(f);
                    reader.setScaledSize(QSize(want, want));
                    pm = QPixmap::fromImage(reader.read());
                    break;
                }
            }
        }
    }
    if (!pm.isNull()) {
        if (pm.width() != want)
            pm = pm.scaled(want, want, Qt::KeepAspectRatio, Qt::SmoothTransformation);
        pm.setDevicePixelRatio(dpr);
    }
    iconCache.insert(key, pm);
    return pm.isNull() ? Theme::genericIcon(0, px, dpr) : pm;
}
