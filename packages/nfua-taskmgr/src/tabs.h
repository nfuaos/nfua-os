// The seven tabs. Each one refreshes itself from Core when it is the visible tab.
#pragma once
#include "actions.h"
#include "proctree.h"
#include <QDBusConnection>
#include <QDBusObjectPath>
#include <QJsonObject>
#include <QWidget>

class QTreeWidget;
class QTreeWidgetItem;
class QLabel;
class QStackedWidget;
class QProcess;

class Tab : public QWidget {
    Q_OBJECT
public:
    explicit Tab(Core &c, QWidget *parent = nullptr) : QWidget(parent), core(c) { setObjectName(QStringLiteral("page")); }
    virtual void refresh() = 0;                    // new snapshot while this tab is shown
    virtual bool needsProcs() const { return true; }
    virtual void formatChanged() {}                // the regional format changed: redo texts that are written only once
    virtual void themeChanged() {}                 // dark <-> white mode: redo what holds its own colours
    virtual void shown() {}                        // the tab became the visible one
    virtual void setFilter(const QString &) {}
    virtual bool hasFilter() const { return false; }
    virtual QString actionLabel() const { return QString(); }   // footer button ("End task")
    virtual bool actionEnabled() const { return false; }
    virtual void action() {}
    virtual void saveState() {}
    virtual QJsonObject dump() const { return {}; }             // for the tests
    virtual bool testCommand(const QString &, const QStringList &) { return false; }
signals:
    void stateChanged();
    void goToDetails(int pid);
    void goToService(const QString &unit);
    void switchTo(quint32 window);                 // "Switch to" a window: MainWindow activates it (Options > Minimize on use)
protected:
    Core &core;
};

// ---------------------------------------------------------------- Processes
class ProcessesTab : public Tab {
    Q_OBJECT
public:
    explicit ProcessesTab(Core &c);
    void refresh() override;
    void setFilter(const QString &t) override;
    bool hasFilter() const override { return true; }
    QString actionLabel() const override;
    bool actionEnabled() const override;
    void action() override;
    void saveState() override;
    QJsonObject dump() const override;
    bool testCommand(const QString &cmd, const QStringList &args) override;
    void endNode(const Node *n);
    GroupModel *model;
    ProcView *view;
private:
    void contextMenu(const QPoint &pos);
    void headerMenu(const QPoint &pos);
};

// ---------------------------------------------------------------- Details
class FlatModel;
class DetailsTab : public Tab {
    Q_OBJECT
public:
    explicit DetailsTab(Core &c);
    void refresh() override;
    void setFilter(const QString &t) override;
    bool hasFilter() const override { return true; }
    QString actionLabel() const override { return QStringLiteral("End task"); }
    bool actionEnabled() const override;
    void action() override;
    void saveState() override;
    QJsonObject dump() const override;
    bool testCommand(const QString &cmd, const QStringList &args) override;
    void selectPid(int pid);
private:
    void contextMenu(const QPoint &pos);
    void headerMenu(const QPoint &pos);
    const ProcRec *current() const;
    void endCurrent(bool tree);
    FlatModel *model;
    QTreeView *view;
    RowRepainter *repainter = nullptr;
};

// ---------------------------------------------------------------- Performance
class PerfPage;
class SideList;
class PerformanceTab : public Tab {
    Q_OBJECT
public:
    explicit PerformanceTab(Core &c);
    ~PerformanceTab() override;
    void refresh() override;
    bool needsProcs() const override { return false; }
    void shown() override;
    void saveState() override;
    QJsonObject dump() const override;
    bool testCommand(const QString &cmd, const QStringList &args) override;
    void setSummary(int mode);                     // 0 normal, 1 side list only, 2 graph only
    int summaryMode() const { return summary; }
    QSize summaryListSize() const;                 // window size that shows the whole device list
    void addSpanMenu(class QMenu *menu);           // "Graph time span" (60 seconds ... 15 minutes)
    void fillSpanMenu(class QMenu *menu);
    void fontChanged() { fitSide(); }
    void setSpan(int samples);
    void formatChanged() override;
    void renameDisk(const QString &id);            // asks for the name
    void setDiskName(const QString &id, const QString &name);
    void moveDevice(const QString &id, int toIndex);   // the device list is in the user's order
    QString currentPage() const { return currentId; } // cpu, mem, gpu, disk:<dev>, net:<if>
protected:
    void resizeEvent(QResizeEvent *e) override;
public:
signals:
    void summaryChanged(int mode);
    void spanChanged();
private:
    void rebuildDevices();
    void select(const QString &id);
    void fitSide();
    SideList *side;
    class QScrollArea *sideScroll = nullptr;
    QStackedWidget *stack;
    QHash<QString, PerfPage *> pages;                          // built on first use
    QHash<QString, std::function<PerfPage *()>> makers;
    QHash<QString, std::function<struct SideItem()>> sides;
    QString lastSignature;
    QStringList deviceIds, order;
    QStringList orderedIds() const;
    QString currentId;
    int summary = 0;
    friend class SideList;
};

// ---------------------------------------------------------------- App history
class HistoryTab : public Tab {
    Q_OBJECT
public:
    explicit HistoryTab(Core &c);
    void refresh() override;
    void deleteHistory();
    QJsonObject dump() const override;
    bool testCommand(const QString &cmd, const QStringList &args) override;
private:
    QTreeWidget *tree;
    QLabel *since;
    QLabel *deleteLink;
    void themeChanged() override;
    unsigned shownRevision = ~0u;
    qint64 lastFill = 0;
};

// ---------------------------------------------------------------- Startup
class StartupTab : public Tab {
    Q_OBJECT
public:
    explicit StartupTab(Core &c);
    void refresh() override {}
    // Rows carry drawn icons and greys of the colour set: reloaded when the set changes, not on a
    // font change (restyle() calls this for both; a reload runs the bridge and the footer button
    // waits for it: the shell font's late answer made Enable a no-op for ~0.3 s, 2026-11-26).
    void themeChanged() override;
    bool needsProcs() const override { return false; }
    void shown() override;
    QString actionLabel() const override;
    bool actionEnabled() const override;
    void action() override;
    QJsonObject dump() const override;
    bool testCommand(const QString &cmd, const QStringList &args) override;
private:
    void load();
    void fill(const QByteArray &json);
    void contextMenu(const QPoint &pos);
    QTreeWidget *tree;
    QLabel *bios;
    QProcess *loader = nullptr;
    bool loaded = false;
    bool shownLight = false;                      // the colour set the rows were made with
    int loads = 0;                                // tests: bridge reads of the list
    int pendingToggles = 0;
    bool askingToggle = false;
};

// ---------------------------------------------------------------- Users
class UsersTab : public Tab {
    Q_OBJECT
public:
    explicit UsersTab(Core &c);
    void refresh() override;
    void shown() override;
    void saveState() override;
    QString actionLabel() const override { return QStringLiteral("Sign out"); }
    bool actionEnabled() const override;
    void action() override;
    QJsonObject dump() const override;
private:
    void loadSessions();
    void contextMenu(const QPoint &pos);
    GroupModel *model;
    ProcView *view;
    qint64 sessionsAt = 0;
};

// ---------------------------------------------------------------- Services
class ServicesTab : public Tab {
    Q_OBJECT
public:
    explicit ServicesTab(Core &c);
    void refresh() override;
    void themeChanged() override { rebuild(); }                // rows carry drawn icons and greys
    bool needsProcs() const override { return false; }
    void shown() override;
    void setFilter(const QString &t) override;
    bool hasFilter() const override { return true; }
    QJsonObject dump() const override;
    bool testCommand(const QString &cmd, const QStringList &args) override;
    void selectUnit(const QString &unit);
private:
    void load();
    void parse(bool user, const QByteArray &out);
    void rebuild();
    void contextMenu(const QPoint &pos);
    void control(const QString &verb);
    void controlSystem(const QString &unit, const QString &verb);
    void serviceFailed(const QString &unit, const QString &verb, const QString &why);
    QDBusConnection systemBus(QString *why);
    struct Job { QString unit, verb; };
    QHash<QString, Job> jobs;                                   // system manager jobs still running, by object path
    bool subscribed = false;
private slots:
    void jobRemoved(uint id, const QDBusObjectPath &job, const QString &unit, const QString &result);
private:
    struct Unit { QString name, desc, load, active, sub, fileState; int pid = 0; bool user = false; };
    QVector<Unit> units[2];
    QTreeWidget *tree;
    QProcess *procs[2] = {nullptr, nullptr};
    QString filter;
    qint64 loadedAt = 0;
    QString pendingSelect;
};
