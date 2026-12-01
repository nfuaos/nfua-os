// Who is who: friendly names and icons for processes, the resident clones known to Autoruns
// Tuner's catalog, session parts, and the grouping used by the Processes / Users tabs.
#pragma once
#include <QJsonObject>
#include "sampler.h"
#include "xwins.h"
#include <QIcon>
#include <QObject>
#include <QPixmap>
#include <QSet>
#include <QStringList>

struct CloneItem {
    QString id, name, owner, script, comm, unit, kind, confirm;
    QStringList matchArgs, quit;
    bool closesWindows = false, essential = false;
};
struct DesktopEntry {
    QString id, name, icon, exe, wmClass;
};

struct Ident {
    QString key;            // stable identity of the program ("app:firefox", "script:/path/x.py", ...)
    QString name;           // friendly name
    QString icon;           // theme icon name or absolute path ('' = generic)
    int clone = -1;         // index into Apps::clones(), -1 = not a resident clone
    bool sessionPart = false, critical = false, launcher = false;
    const void *cmdTag = nullptr;
    quint64 start = 0;
};

enum Section { SecApps = 0, SecBackground = 1, SecWindows = 2 };
enum GroupKind { KindApp = 0, KindService = 1, KindSystem = 2 };

struct Group {
    QString key, name, icon;
    int section = SecBackground;
    int kind = KindApp;
    int clone = -1;
    bool sessionPart = false, critical = false, hasSelf = false;
    uint uid = 0;
    int leader = -1;                 // index of the main process in snapshot.procs
    QVector<int> procs;              // indices into snapshot.procs
    QVector<WinInfo> wins;
    float cpu = 0, gpu = 0;
    double memKb = 0, disk = 0, net = 0;
    quint64 vramKb = 0, cpuTicks = 0, netBytes = 0;
    quint8 gpuEngine = 0;
    bool suspended = false;
};

class Apps : public QObject {
    Q_OBJECT
public:
    explicit Apps(QObject *parent = nullptr);
    void loadAsync();                          // desktop entries + clone catalog, off the GUI thread
    const Ident &identify(const ProcRec &p);
    const QVector<CloneItem> &clones() const { return cloneList; }
    std::vector<Group> buildGroups(const Snapshot &snap, const QVector<WinInfo> &wins);
    // Icons are resolved lazily within a small time budget per frame (theme lookups can be
    // slow the first time); *pending is set when the caller should ask again later.
    void beginIconFrame();
    QPixmap icon(const QString &name, int px, qreal dpr, bool *pending = nullptr);
    static QString bridgePath();
    static bool isInterpreter(const QString &comm);
    static QJsonObject protectedStatus();   // where the protected names come from (--status)
    QString unitOf(const QString &cgroup) const;   // last *.service / *.scope in a cgroup path
signals:
    void changed();
private:
    void install(QVector<DesktopEntry> entries, QVector<CloneItem> items);
    QVector<DesktopEntry> entries;
    QHash<QString, int> byExe, byClass, byId;
    QVector<CloneItem> cloneList;
    std::unordered_map<int, Ident> idents;     // node-based: references stay valid while others are added
    QHash<QString, QPixmap> iconCache;
    qint64 iconBudgetStart = 0;
    bool themeSet = false;
    unsigned epoch = 0;
};
