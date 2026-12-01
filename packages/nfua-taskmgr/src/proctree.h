// The grouped process tree (Processes and Users tabs): model, heat-map delegate, header.
#pragma once
#include "core.h"
#include "procctl.h"
#include <QAbstractItemModel>
#include <QHeaderView>
#include <QStyledItemDelegate>
#include <QTreeView>
#include <functional>

enum NodeType { NSection, NSpacer, NUser, NGroup, NProc, NWin };
enum ProcCol { CName, CType, CStatus, CPid, CProcName, CCmd, CCpu, CMem, CDisk, CNet, CGpu, CGpuEngine, CPower, CTrend, CColCount };

struct Node {
    NodeType type = NGroup;
    QString key;
    Node *parent = nullptr;
    std::vector<Node *> kids;
    int row = 0;
    unsigned seen = 0;
    QString name, icon, status, cmd, procName, user;
    int section = 0, kind = 0, pid = 0, clone = -1, count = 0, threads = 0, nice = 0;
    quint64 start = 0;
    uint uid = 0;
    quint32 win = 0;
    bool critical = false, sessionPart = false, hasSelf = false, partial = false, suspended = false, kernel = false,
         minimized = false, expandable = false;
    float cpu = 0, gpu = 0, power = 0, trend = 0;
    double memKb = 0, disk = 0, net = 0;
    quint8 engine = 0;
    bool open = false;                 // group: its children are built (the user expanded it)
    QVector<Ctl::Target> tg;           // group: the processes the row stands for
    QVector<quint32> winIds;           // group: its windows
};

class GroupModel : public QAbstractItemModel {
    Q_OBJECT
public:
    enum Mode { ByType, ByUser };
    GroupModel(Core &core, Mode mode, QObject *parent = nullptr);
    ~GroupModel() override;
    QModelIndex index(int row, int col, const QModelIndex &parent = {}) const override;
    QModelIndex parent(const QModelIndex &child) const override;
    int rowCount(const QModelIndex &parent = {}) const override;
    int columnCount(const QModelIndex & = {}) const override { return CColCount; }
    QVariant data(const QModelIndex &idx, int role) const override;
    QVariant headerData(int section, Qt::Orientation o, int role) const override;
    Qt::ItemFlags flags(const QModelIndex &idx) const override;
    void sort(int column, Qt::SortOrder order) override;

    void refresh();                                // rebuild from core.groups
    void setFilter(const QString &text);
    QString filter() const { return filterText; }
    // Child rows exist only for groups the user opened: what happens inside closed groups
    // (processes coming and going) then never disturbs the view.
    void setOpen(const QString &key, bool on);
    void setAllOpen(bool on);
    bool isOpen(const Node *n) const { return n && n->open; }
    Node *node(const QModelIndex &idx) const { return idx.isValid() ? static_cast<Node *>(idx.internalPointer()) : nullptr; }
    QModelIndex indexOf(Node *n, int col = 0) const;
    Node *find(const QString &key) const { return nodes.value(key, nullptr); }
    QVector<Ctl::Target> targets(const Node *n) const;       // processes a row stands for
    QString headerTotal(int col) const;
    double heat(const Node *n, int col) const;
    static QString engineName(int e);
    static QString powerName(float score);
    QStringList trendKeys() const { return trends.keys(); }   // (for the tests)
    struct UserInfo { uint uid; QString name, session, state, type, remote; };
    QVector<UserInfo> users;                       // ByUser: sessions from logind (set by the tab)
    int sortColumn = CName;
    Qt::SortOrder sortOrder = Qt::AscendingOrder;
    bool groupByType = true;
private:
    Node *obtain(const QString &key, NodeType type);
    void fillGroup(Node *n, const Group &g);
    void fillProc(Node *n, const ProcRec &p);
    bool lessThan(const Node *a, const Node *b) const;
    Core &core;
    Mode mode;
    Node rootNode;
    QHash<QString, Node *> nodes;
    // Power usage trend per group key: the mean of the group's readings while it is younger than about
    // a minute, then a moving average over about a minute; one step per snapshot; keys of groups that are
    // gone are dropped.
    struct Trend { float value = 0; quint32 readings = 0; quint8 age = 0; };
    QHash<QString, Trend> trends;
    void updateTrends();
    QString filterText;
    QSet<QString> openKeys;
    bool allOpen = false;
    unsigned epoch = 0;
    SnapshotPtr shown;
};

// Repaints only the rows of a tree view whose shown values changed since the last update
// (a full repaint of a 4K window every second costs more than everything else together).
class RowRepainter {
public:
    explicit RowRepainter(QTreeView *v) : view(v) {}
    void invalidate() { full = true; }             // structure / order changed: repaint everything once
    void update(const std::function<quint64(const QModelIndex &)> &signature);
private:
    struct Row { int y; quint64 sig; };
    QTreeView *view;
    std::vector<Row> rows;
    bool full = true;
};

class HeatHeader : public QHeaderView {
    Q_OBJECT
public:
    explicit HeatHeader(QWidget *parent = nullptr);
    std::function<QString(int)> total;             // big line above the caption (per logical column)
    QSize sizeHint() const override;
protected:
    void paintSection(QPainter *p, const QRect &rect, int logical) const override;
};

class ProcDelegate : public QStyledItemDelegate {
public:
    ProcDelegate(GroupModel *m, Core &core, QTreeView *view);
    void paint(QPainter *p, const QStyleOptionViewItem &o, const QModelIndex &idx) const override;
    QSize sizeHint(const QStyleOptionViewItem &, const QModelIndex &) const override;
    static QRect chevronRect(const QRect &cell, int depth);
    static int depthOf(const Node *n);
    mutable bool iconsPending = false;
private:
    GroupModel *model;
    Core &core;
    QTreeView *view;
};

// A tree view whose viewport paints every pixel itself. Otherwise Qt first paints the
// background of every widget underneath (window, tab pane, page, view) for the same area:
// five full-size fills at 4K for each refresh.
class OpaqueTree : public QTreeView {
public:
    explicit OpaqueTree(QWidget *parent = nullptr);
    qint64 paintedArea = 0;                        // pixels repainted so far (tests: how much each refresh costs)
protected:
    void paintEvent(QPaintEvent *e) override;
};

// Tree view with our own expanders and classic row behaviour.
class ProcView : public OpaqueTree {
    Q_OBJECT
public:
    ProcView(GroupModel *m, Core &core, QWidget *parent = nullptr);
    GroupModel *gm;
    HeatHeader *heatHeader;
    Node *currentNode() const { return gm->node(currentIndex()); }
    void setNodeExpanded(const QModelIndex &idx, bool on);
    bool nodeExpanded(const QModelIndex &idx) const;
    void expandAllGroups(bool on);
    void afterRefresh();                           // keep sections open, repaint
    void fitName();
    void saveColumns(const QString &cfgKey) const;
    void restoreColumns(const QString &cfgKey, const QVector<int> &hiddenByDefault);
protected:
    void mousePressEvent(QMouseEvent *e) override;
    void mouseDoubleClickEvent(QMouseEvent *e) override;
    void keyPressEvent(QKeyEvent *e) override;
    void resizeEvent(QResizeEvent *e) override;
    void drawBranches(QPainter *, const QRect &, const QModelIndex &) const override {}
private:
    ProcDelegate *delegate;
    Core &core;
    bool fitting = false;
    QSet<int> closedSections;                      // sections the user folded (saved)
    RowRepainter repainter{this};
    QStringList shownTotals;
};
