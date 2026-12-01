#include "tabs.h"
#include <QScrollBar>
#include "theme.h"
#include "util.h"
#include <QJsonArray>
#include <csignal>

enum DetailCol { DName, DPid, DStatus, DUser, DCpu, DCpuTime, DMem, DRss, DThreads, DPriority, DNice, DPpid, DStart, DIoRead,
                 DIoWrite, DDisk, DNet, DGpu, DGpuEngine, DVram, DUnit, DDesc, DPath, DCmd,
                 DShared, DColCount };   // (new columns go last: the saved header state keeps its indexes)
static const char *kDetailNames[] = {"Name", "PID", "Status", "User name", "CPU", "CPU time", "Memory (private)", "Memory (resident)",
                                     "Threads", "Priority", "Nice", "Parent PID", "Start time", "I/O read bytes", "I/O write bytes",
                                     "Disk", "Network", "GPU", "GPU engine", "Dedicated GPU memory", "Service / unit", "Description",
                                     "Image path name", "Command line", "Shared GPU memory"};

class FlatModel : public QAbstractItemModel {
public:
    FlatModel(Core &c, QObject *parent) : QAbstractItemModel(parent), core(c) {}
    QModelIndex index(int row, int col, const QModelIndex &parent = {}) const override
    {
        return parent.isValid() || row < 0 || row >= int(rows.size()) ? QModelIndex() : createIndex(row, col);
    }
    QModelIndex parent(const QModelIndex &) const override { return {}; }
    int rowCount(const QModelIndex &parent = {}) const override { return parent.isValid() ? 0 : int(rows.size()); }
    int columnCount(const QModelIndex & = {}) const override { return DColCount; }
    QVariant headerData(int s, Qt::Orientation o, int role) const override
    {
        if (o != Qt::Horizontal)
            return {};
        if (role == Qt::DisplayRole)
            return QString::fromLatin1(kDetailNames[s]);
        if (role == Qt::TextAlignmentRole)
            return int(numeric(s) ? Qt::AlignRight | Qt::AlignVCenter : Qt::AlignLeft | Qt::AlignVCenter);
        return {};
    }
    static bool numeric(int c) { return c == DPid || (c >= DCpu && c <= DThreads) || c == DNice || c == DPpid || (c >= DIoRead && c <= DGpu) || c == DVram || c == DShared; }
    const ProcRec *rec(int row) const { return snap && row >= 0 && row < int(rows.size()) ? &snap->procs[rows[row]] : nullptr; }
    int rowOfPid(int pid) const
    {
        for (size_t i = 0; i < rows.size(); ++i)
            if (snap->procs[rows[i]].pid == pid)
                return int(i);
        return -1;
    }
    static QString statusText(char s)
    {
        switch (s) {
        case 'T': return QStringLiteral("Suspended");
        case 't': return QStringLiteral("Traced");
        case 'Z': return QStringLiteral("Ended (zombie)");
        case 'D': return QStringLiteral("Running (waiting for disk)");
        }
        return QStringLiteral("Running");
    }
    QVariant data(const QModelIndex &idx, int role) const override
    {
        const ProcRec *p = rec(idx.row());
        if (!p)
            return {};
        const int col = idx.column();
        if (role == Qt::TextAlignmentRole)
            return int(numeric(col) ? Qt::AlignRight | Qt::AlignVCenter : Qt::AlignLeft | Qt::AlignVCenter);
        if (role == Qt::DecorationRole && col == DName) {
            if (p->kernel)
                return core.apps.icon(QStringLiteral(":system"), Theme::P(16), 1);
            return core.apps.icon(core.apps.identify(*p).icon, Theme::P(16), 1);
        }
        if (role == Qt::ForegroundRole && p->state == 'T')
            return QBrush(Theme::Grey);
        if (role == Qt::ToolTipRole && (col == DCmd || col == DName))
            return p->cmd.left(800);
        if (role != Qt::DisplayRole)
            return {};
        switch (col) {
        case DName: return p->name;
        case DPid: return QString::number(p->pid);
        case DStatus: return statusText(p->state);
        case DUser: return U::userName(p->uid);
        case DCpu: return U::num(p->cpu, 1);
        case DCpuTime: return U::fmtCpuTime(double(p->cpuTicks) / U::clockTicks());
        case DMem: return p->kernel ? QVariant() : QVariant(U::num(qulonglong(p->memKb)) + QStringLiteral(" K"));
        case DRss: return p->kernel ? QVariant() : QVariant(U::num(qulonglong(p->rssKb)) + QStringLiteral(" K"));
        case DThreads: return QString::number(p->threads);
        case DPriority: return Ctl::priorityName(p->nice);
        case DNice: return QString::number(p->nice);
        case DPpid: return QString::number(p->ppid);
        case DStart: return U::dateText(QDateTime::fromMSecsSinceEpoch(U::bootTimeMs() + qint64(double(p->start) / U::clockTicks() * 1000)));
        case DIoRead: return p->mine ? QVariant(U::num(qulonglong(p->ioRead))) : QVariant();
        case DIoWrite: return p->mine ? QVariant(U::num(qulonglong(p->ioWrite))) : QVariant();
        case DDisk: return p->mine ? QVariant(U::fmtRateBytes(p->diskRate)) : QVariant();
        case DNet: return p->mine ? QVariant(U::fmtRateBits(p->netRate)) : QVariant();
        case DGpu: return QString::number(qRound(p->gpu));
        case DGpuEngine: return GroupModel::engineName(p->gpuEngine);
        case DVram: return p->vramKb ? QVariant(U::num(qulonglong(p->vramKb)) + QStringLiteral(" K")) : QVariant();
        case DShared: return p->sharedGpuKb ? QVariant(U::num(qulonglong(p->sharedGpuKb)) + QStringLiteral(" K")) : QVariant();
        case DUnit: return core.apps.unitOf(p->cgroup);
        case DDesc: return p->kernel ? QStringLiteral("Kernel thread") : core.apps.identify(*p).name;
        case DPath: return p->exe;
        case DCmd: return p->cmd;
        }
        return {};
    }
    void sort(int column, Qt::SortOrder order) override
    {
        sortColumn = column;
        sortOrder = order;
        update();
    }
    void update()
    {
        snapNew = core.snap;
        if (!snapNew || !snapNew->hasProcs)
            return;
        const std::vector<ProcRec> &ps = snapNew->procs;
        std::vector<int> next;
        next.reserve(ps.size());
        const bool f = !filter.isEmpty();
        for (int i = 0; i < int(ps.size()); ++i) {
            const ProcRec &p = ps[i];
            if (p.kernel && !showKernel)
                continue;
            if (f && !p.name.toLower().contains(filter) && !p.cmd.toLower().contains(filter) && QString::number(p.pid) != filter
                && !U::userName(p.uid).contains(filter))
                continue;
            next.push_back(i);
        }
        const int col = sortColumn;
        // Same processes as last time and a sort key that never changes for a living process:
        // the previous order still holds (the snapshot lists are both in PID order).
        const bool staticKey = col == DName || col == DPid || col == DUser || col == DStart || col == DPpid || col == DPath;
        if (staticKey && snap && sortedBy == col && sortedOrder == sortOrder && lastFilter == filter && lastKernel == showKernel
            && snap->procs.size() == ps.size() && next.size() == rows.size()) {
            bool samePids = true;
            const std::vector<ProcRec> &old = snap->procs;
            for (size_t i = 0; i < ps.size(); ++i)
                if (old[i].pid != ps[i].pid || old[i].start != ps[i].start || old[i].name.constData() != ps[i].name.constData()) {
                    samePids = false;
                    break;
                }
            if (samePids) {
                snap = snapNew;                  // rows (indices) stay as they are
                return;
            }
        }
        sortedBy = col;
        sortedOrder = sortOrder;
        lastFilter = filter;
        lastKernel = showKernel;
        auto key = [&](const ProcRec &p) -> double {
            switch (col) {
            case DPid: return p.pid;
            case DCpu: return p.cpu;
            case DCpuTime: return double(p.cpuTicks);
            case DMem: return double(p.memKb);
            case DRss: return double(p.rssKb);
            case DThreads: return p.threads;
            case DPriority: case DNice: return -p.nice;
            case DPpid: return p.ppid;
            case DStart: return double(p.start);
            case DIoRead: return double(p.ioRead);
            case DIoWrite: return double(p.ioWrite);
            case DDisk: return p.diskRate;
            case DNet: return p.netRate;
            case DGpu: return p.gpu;
            case DGpuEngine: return p.gpuEngine;
            case DVram: return double(p.vramKb);
            case DShared: return double(p.sharedGpuKb);
            case DStatus: return p.state;
            case DUser: return p.uid;
            }
            return 0;
        };
        const bool textual = col == DName || col == DUnit || col == DDesc || col == DPath || col == DCmd;
        const bool desc = sortOrder == Qt::DescendingOrder;
        std::sort(next.begin(), next.end(), [&](int a, int b) {
            const ProcRec &x = ps[a], &y = ps[b];
            int c = 0;
            if (textual) {
                switch (col) {
                case DName: c = x.name.compare(y.name, Qt::CaseInsensitive); break;
                case DUnit: c = x.cgroup.compare(y.cgroup); break;
                case DPath: c = x.exe.compare(y.exe); break;
                case DCmd: c = x.cmd.compare(y.cmd); break;
                case DDesc: c = core.apps.identify(x).name.compare(core.apps.identify(y).name, Qt::CaseInsensitive); break;
                }
            } else {
                const double kx = key(x), ky = key(y);
                c = kx < ky ? -1 : kx > ky ? 1 : 0;
            }
            if (desc)
                c = -c;
            return c != 0 ? c < 0 : x.pid < y.pid;      // equal values keep a steady order
        });
        // Same processes in the same order: nothing structural to tell the view.
        bool same = snap && next.size() == rows.size();
        if (same) {
            const std::vector<ProcRec> &old = snap->procs;
            for (size_t i = 0; i < next.size(); ++i)
                if (old[rows[i]].pid != ps[next[i]].pid || old[rows[i]].start != ps[next[i]].start) {
                    same = false;
                    break;
                }
        }
        if (same) {
            rows.swap(next);
            snap = snapNew;
            return;
        }
        emit layoutAboutToBeChanged({}, QAbstractItemModel::VerticalSortHint);   // rows only: the header keeps its sections
        const QModelIndexList from = persistentIndexList();
        QVector<int> pids;
        pids.reserve(from.size());
        for (const QModelIndex &i : from) {
            const ProcRec *p = rec(i.row());
            pids << (p ? p->pid : -1);
        }
        rows.swap(next);
        snap = snapNew;
        QModelIndexList to;
        if (!from.isEmpty()) {
            QHash<int, int> rowOf;
            rowOf.reserve(int(rows.size()));
            for (size_t i = 0; i < rows.size(); ++i)
                rowOf.insert(ps[rows[i]].pid, int(i));
            for (int i = 0; i < from.size(); ++i) {
                const int r = rowOf.value(pids[i], -1);
                to << (r < 0 ? QModelIndex() : createIndex(r, from[i].column()));
            }
        }
        changePersistentIndexList(from, to);
        emit layoutChanged({}, QAbstractItemModel::VerticalSortHint);
    }
    Core &core;
    SnapshotPtr snap, snapNew;
    std::vector<int> rows;
    QString filter;
    bool showKernel = false;
    int sortColumn = DName;
    Qt::SortOrder sortOrder = Qt::AscendingOrder;
    int sortedBy = -1;
    Qt::SortOrder sortedOrder = Qt::AscendingOrder;
    QString lastFilter;
    bool lastKernel = false;
};

// Paints a Details cell directly: the stock delegate goes through the style sheet engine
// for every cell, which made this tab the most expensive one to refresh.
class DetailsDelegate : public QStyledItemDelegate {
public:
    DetailsDelegate(FlatModel *m, QTreeView *v) : QStyledItemDelegate(v), model(m), view(v) {}
    QSize sizeHint(const QStyleOptionViewItem &, const QModelIndex &) const override { return QSize(Theme::P(40), Theme::R(22)); }
    void paint(QPainter *p, const QStyleOptionViewItem &o, const QModelIndex &idx) const override
    {
        const ProcRec *rec = model->rec(idx.row());
        if (!rec)
            return;
        const QRect r = o.rect;
        const bool selected = o.state & QStyle::State_Selected;
        if (selected)
            p->fillRect(r, view->hasFocus() ? Theme::SelActive : Theme::SelInactive);
        else if (o.state & QStyle::State_MouseOver)
            p->fillRect(r, Theme::Hover);
        p->setPen(rec->state == 'T' && !selected ? Theme::Grey : Theme::Text);
        int left = r.left() + Theme::P(6);
        if (idx.column() == DName) {
            const int isz = Theme::P(16);
            const QPixmap pm = idx.data(Qt::DecorationRole).value<QPixmap>();
            p->drawPixmap(QRect(left, r.top() + (r.height() - isz) / 2, isz, isz), pm);
            left += isz + Theme::P(6);
        }
        const QRect tr(left, r.top(), r.right() - left - Theme::P(6), r.height());
        const QString text = idx.data(Qt::DisplayRole).toString();
        Theme::drawText(p, tr, idx.data(Qt::TextAlignmentRole).toInt(), text);
    }
private:
    FlatModel *model;
    QTreeView *view;
};

// The Details list, with one difference: during a refresh, a new order of the rows (processes
// came or went) does not repaint the whole list. Qt's layout pass would; the RowRepainter then
// repaints only the rows that show something else, compared row by row (each row's signature
// holds its process). Everything else (sorting, scrolling, resizing, themes) repaints as usual.
class DetailsView : public OpaqueTree {
public:
    using OpaqueTree::OpaqueTree;
    bool quietLayout = false;
    void layoutNow() { executeDelayedItemsLayout(); }
    void doItemsLayout() override
    {
        if (!quietLayout) {
            OpaqueTree::doItemsLayout();
            return;
        }
        QWidget *vp = viewport();
        const bool was = vp->testAttribute(Qt::WA_UpdatesDisabled);
        vp->setAttribute(Qt::WA_UpdatesDisabled, true);       // the attribute alone: no update() on the way back
        OpaqueTree::doItemsLayout();
        vp->setAttribute(Qt::WA_UpdatesDisabled, was);
    }
};

static inline quint64 mixd(quint64 h, quint64 v) { return h ^ (v + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2)); }

DetailsTab::DetailsTab(Core &c) : Tab(c)
{
    model = new FlatModel(c, this);
    model->showKernel = U::cfg().flag(QStringLiteral("details/showKernel"), false);
    model->sortColumn = U::cfg().num(QStringLiteral("details/sortColumn"), DName);
    model->sortOrder = Qt::SortOrder(U::cfg().num(QStringLiteral("details/sortOrder"), 0));
    view = new DetailsView(this);
    view->setObjectName(QStringLiteral("detailsView"));
    view->setModel(model);
    view->setRootIsDecorated(false);
    view->setItemsExpandable(false);
    view->setUniformRowHeights(true);
    view->setAllColumnsShowFocus(true);
    view->setSelectionBehavior(QAbstractItemView::SelectRows);
    view->setSelectionMode(QAbstractItemView::SingleSelection);
    view->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    view->setContextMenuPolicy(Qt::CustomContextMenu);
    view->setIconSize(QSize(Theme::P(16), Theme::P(16)));
    view->setItemDelegate(new DetailsDelegate(model, view));
    view->setMouseTracking(true);
    repainter = new RowRepainter(view);
    // (a new order is compared row by row in refresh(): each row's signature holds its process)
    auto *h = new HeatHeader(view);
    view->setHeader(h);
    h->setSectionsMovable(true);
    h->setSectionsClickable(true);
    h->setStretchLastSection(true);
    h->setDefaultAlignment(Qt::AlignLeft | Qt::AlignVCenter);
    static const int widths[] = {170, 62, 84, 90, 48, 76, 118, 122, 62, 96, 44, 76, 130, 110, 110, 80, 84, 44, 150, 140, 190, 200, 300, 400, 130};
    for (int i = 0; i < DColCount; ++i)
        h->resizeSection(i, Theme::P(widths[i]));
    const QByteArray state = QByteArray::fromBase64(U::cfg().value(QStringLiteral("details/header")).toByteArray());
    const bool restored = !state.isEmpty() && h->restoreState(state);
    if (!restored)
        for (int col : {DCpuTime, DRss, DNice, DPpid, DStart, DIoRead, DIoWrite, DDisk, DNet, DGpu, DGpuEngine, DVram, DUnit, DDesc, DPath,
                        DShared})
            h->hideSection(col);
    // Shared GPU memory (2026-11-26): hidden at first, right after Dedicated GPU memory, also for a
    // header saved before the column existed. Qt restores such a state with the new column shown at
    // the end, and a state saved from that header does not restore at all (Qt 6): so the user's
    // order, widths and hidden columns are copied into a clean header and taken from there.
    if (restored && !U::cfg().flag(QStringLiteral("details/sharedGpuColumn"))) {
        struct Col { int visual, size; bool hidden; };
        std::vector<Col> was(DColCount);
        for (int c = 0; c < DColCount; ++c)
            was[size_t(c)] = {c == DShared ? h->visualIndex(DVram) : h->visualIndex(c), h->sectionSize(c), h->isSectionHidden(c) || c == DShared};
        std::vector<int> order(DColCount);
        for (int c = 0; c < DColCount; ++c)
            order[size_t(c)] = c;
        std::stable_sort(order.begin(), order.end(), [&](int a, int b) {     // Shared GPU memory right after Dedicated
            return was[size_t(a)].visual != was[size_t(b)].visual ? was[size_t(a)].visual < was[size_t(b)].visual : a == DVram;
        });
        QHeaderView fresh(Qt::Horizontal);          // a clean header (the merged one saves a state Qt cannot read back)
        fresh.setModel(model);
        fresh.setSectionsMovable(true);
        fresh.setStretchLastSection(true);
        for (int v = 0; v < DColCount; ++v)
            fresh.moveSection(fresh.visualIndex(order[size_t(v)]), v);
        for (int c = 0; c < DColCount; ++c) {
            fresh.resizeSection(c, was[size_t(c)].hidden || was[size_t(c)].size <= 0 ? Theme::P(widths[c]) : was[size_t(c)].size);
            fresh.setSectionHidden(c, was[size_t(c)].hidden);
        }
        h->restoreState(fresh.saveState());
    }
    h->setSortIndicatorShown(true);
    h->setSortIndicator(model->sortColumn, model->sortOrder);
    h->setSectionsClickable(true);
    connect(h, &QHeaderView::sortIndicatorChanged, this, [this](int col, Qt::SortOrder order) {
        model->sort(col, order);
        repainter->invalidate();
        view->viewport()->update();
    });
    connect(h, &QHeaderView::sectionResized, this, [this] { repainter->invalidate(); });
    h->setContextMenuPolicy(Qt::CustomContextMenu);
    connect(h, &QWidget::customContextMenuRequested, this, &DetailsTab::headerMenu);
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->addWidget(view);
    connect(view, &QWidget::customContextMenuRequested, this, &DetailsTab::contextMenu);
    connect(view->selectionModel(), &QItemSelectionModel::currentChanged, this, [this] { emit stateChanged(); });
    auto *del = new QShortcut(QKeySequence::Delete, view, nullptr, nullptr, Qt::WidgetShortcut);
    connect(del, &QShortcut::activated, this, [this] { endCurrent(false); });
}

void DetailsTab::refresh()
{
    core.apps.beginIconFrame();
    auto *dv = static_cast<DetailsView *>(view);
    const int scrollY = view->verticalScrollBar()->value();
    dv->quietLayout = true;
    model->update();
    dv->layoutNow();                                // the new order laid out now, without a full repaint
    dv->quietLayout = false;
    if (view->verticalScrollBar()->value() != scrollY)
        repainter->invalidate();                    // the list was clamped / moved: paint it all
    repainter->update([this](const QModelIndex &idx) -> quint64 {
        const ProcRec *p = model->rec(idx.row());
        if (!p)
            return 0;
        quint64 h = quint64(p->pid) | (quint64(quint8(p->state)) << 32) | (quint64(quint8(p->nice)) << 40) | (quint64(p->gpuEngine) << 48)
                    | (quint64(view->selectionModel()->isSelected(idx)) << 56) | (quint64(view->currentIndex().row() == idx.row()) << 57);
        h = mixd(h, p->start ^ (quint64(p->ppid) << 40) ^ (quint64(p->uid) << 20));
        h = mixd(h, quint64(p->cpu * 10 + 0.5));
        h = mixd(h, p->memKb ^ (p->rssKb << 1));
        h = mixd(h, quint64(p->threads) ^ (p->cpuTicks / quint64(U::clockTicks())));
        h = mixd(h, p->ioRead ^ (p->ioWrite << 1) ^ p->vramKb ^ (p->sharedGpuKb << 24));
        h = mixd(h, quint64(p->diskRate / 1024) ^ (quint64(p->netRate / 128) << 20) ^ (quint64(p->gpu + 0.5) << 40));
        h = mixd(h, quint64(reinterpret_cast<quintptr>(p->cmd.constData())));
        return h;
    });
    emit stateChanged();
}
void DetailsTab::setFilter(const QString &t)
{
    model->filter = t.trimmed().toLower();
    repainter->invalidate();
    refresh();
}
void DetailsTab::saveState()
{
    U::cfg().set(QStringLiteral("details/header"), view->header()->saveState().toBase64());
    U::cfg().set(QStringLiteral("details/sharedGpuColumn"), true);     // the saved state knows the column
    U::cfg().set(QStringLiteral("details/sortColumn"), model->sortColumn);
    U::cfg().set(QStringLiteral("details/sortOrder"), int(model->sortOrder));
    U::cfg().set(QStringLiteral("details/showKernel"), model->showKernel);
}
const ProcRec *DetailsTab::current() const { return model->rec(view->currentIndex().row()); }
bool DetailsTab::actionEnabled() const
{
    const ProcRec *p = current();
    return p && !p->kernel;
}
void DetailsTab::action() { endCurrent(false); }

void DetailsTab::selectPid(int pid)
{
    if (!model->snap || model->snap != core.snap)
        model->update();
    int row = model->rowOfPid(pid);
    if (row < 0 && !model->filter.isEmpty()) {
        model->filter.clear();
        model->update();
        row = model->rowOfPid(pid);
    }
    if (row >= 0) {
        const QModelIndex idx = model->index(row, 0);
        view->setCurrentIndex(idx);
        view->scrollTo(idx, QAbstractItemView::PositionAtCenter);
        view->setFocus();
    }
}

void DetailsTab::endCurrent(bool tree)
{
    const ProcRec *p = current();
    if (!p || p->kernel)
        return;
    const Ident &id = core.apps.identify(*p);
    Act::EndRequest req;
    req.targets << Ctl::Target{p->pid, p->start, p->uid, p->name, p->exe, p->cgroup};
    req.title = tree ? QStringLiteral("%1 and the processes it started").arg(p->name) : p->name;
    req.critical = id.critical || id.sessionPart;
    req.hasSelf = p->pid == ::getpid();
    req.tree = tree;
    Act::endTask(window(), core, req);
}

void DetailsTab::contextMenu(const QPoint &pos)
{
    const QModelIndex idx = view->indexAt(pos);
    const ProcRec *pp = model->rec(idx.row());
    if (!pp)
        return;
    view->setCurrentIndex(idx);
    const ProcRec p = *pp;                      // by value: the snapshot moves on while the menu is open
    const Ctl::Target target{p.pid, p.start, p.uid, p.name, p.exe, p.cgroup};
    const Ident id = core.apps.identify(p);
    QMenu menu(this);
    menu.setObjectName(QStringLiteral("contextMenu"));
    QAction *end = menu.addAction(QStringLiteral("End task"));
    QAction *endTree = menu.addAction(QStringLiteral("End process tree"));
    QAction *suspend = menu.addAction(p.state == 'T' ? QStringLiteral("Resume") : QStringLiteral("Suspend"));
    QMenu *sig = menu.addMenu(QStringLiteral("Send signal"));
    const QList<QPair<QString, int>> sigs = {{"Terminate (SIGTERM)", SIGTERM}, {"Interrupt (SIGINT)", SIGINT}, {"Hang up (SIGHUP)", SIGHUP},
                                             {"Quit (SIGQUIT)", SIGQUIT}, {"User 1 (SIGUSR1)", SIGUSR1}, {"User 2 (SIGUSR2)", SIGUSR2}};
    for (const auto &s : sigs)
        sig->addAction(s.first)->setData(s.second);
    menu.addSeparator();
    QMenu *prio = menu.addMenu(QStringLiteral("Set priority"));
    const QList<QPair<QString, int>> levels = {{"Realtime", -20}, {"High", -10}, {"Above normal", -5}, {"Normal", 0}, {"Below normal", 5}, {"Low", 19}};
    for (const auto &l : levels) {
        QAction *a = prio->addAction(l.first);
        a->setCheckable(true);
        a->setChecked(Ctl::priorityName(p.nice) == l.first);
        a->setData(l.second + 1000);
    }
    QAction *aff = menu.addAction(QStringLiteral("Set affinity"));
    QAction *wait = menu.addAction(QStringLiteral("Analyze wait chain"));
    menu.addSeparator();
    QAction *location = menu.addAction(QStringLiteral("Open file location"));
    QAction *online = menu.addAction(QStringLiteral("Search online"));
    QAction *props = menu.addAction(QStringLiteral("Properties"));
    QAction *service = menu.addAction(QStringLiteral("Go to service(s)"));
    QAction *copy = menu.addAction(QStringLiteral("Copy command line"));
    const QString unit = core.apps.unitOf(p.cgroup);
    service->setEnabled(unit.endsWith(QLatin1String(".service")));
    for (QAction *a : {end, endTree, suspend, aff, location, props})
        a->setEnabled(!p.kernel);
    sig->setEnabled(!p.kernel);
    prio->setEnabled(!p.kernel);
    const QAction *chosen = menu.exec(view->viewport()->mapToGlobal(pos));
    if (!chosen)
        return;
    if (chosen == end || chosen == endTree) {
        Act::EndRequest req;
        req.targets << target;
        req.title = chosen == endTree ? QStringLiteral("%1 and the processes it started").arg(p.name) : p.name;
        req.critical = id.critical || id.sessionPart;
        req.hasSelf = p.pid == ::getpid();
        req.tree = chosen == endTree;
        Act::endTask(window(), core, req);
    } else if (chosen == suspend) {
        Act::sendSignal(window(), core, {target}, p.state == 'T' ? SIGCONT : SIGSTOP, p.name);
    } else if (chosen->parent() == sig) {
        if (id.critical || id.sessionPart || p.pid == ::getpid()) {
            if (!Act::ask(window(), QStringLiteral("confirmSignal"), QStringLiteral("Task Manager"),
                          QStringLiteral("Send \"%1\" to \"%2\"?").arg(chosen->text(), p.name),
                          QStringLiteral("Warning: this is a part of the desktop session, the system or Task Manager itself."),
                          QStringLiteral("Send"), QStringLiteral("Cancel"), true))
                return;
        }
        Act::sendSignal(window(), core, {target}, chosen->data().toInt(), p.name);
    } else if (chosen->parent() == prio) {
        Act::setPriority(window(), target, chosen->data().toInt() - 1000);
        core.refreshNow();
    } else if (chosen == aff) {
        Act::chooseAffinity(window(), target);
    } else if (chosen == wait) {
        Act::analyzeWaitChain(window(), core, p.pid);
    } else if (chosen == location) {
        Act::openFileLocation(window(), p.exe);
    } else if (chosen == online) {
        Act::searchOnline(id.name, p.name);
    } else if (chosen == props) {
        Act::showProperties(window(), core, p.pid);
    } else if (chosen == service) {
        emit goToService(unit);
    } else if (chosen == copy) {
        QGuiApplication::clipboard()->setText(p.cmd);
    }
}

void DetailsTab::headerMenu(const QPoint &pos)
{
    QMenu menu(this);
    QMenu *cols = menu.addMenu(QStringLiteral("Select columns"));
    for (int c = 1; c < DColCount; ++c) {
        QAction *a = cols->addAction(QString::fromLatin1(kDetailNames[c]));
        a->setCheckable(true);
        a->setChecked(!view->header()->isSectionHidden(c));
        connect(a, &QAction::toggled, this, [this, c](bool on) { view->header()->setSectionHidden(c, !on); });
    }
    QAction *kernel = menu.addAction(QStringLiteral("Show kernel threads"));
    kernel->setCheckable(true);
    kernel->setChecked(model->showKernel);
    connect(kernel, &QAction::toggled, this, [this](bool on) {
        model->showKernel = on;
        refresh();
    });
    menu.exec(view->header()->mapToGlobal(pos));
}

QJsonObject DetailsTab::dump() const
{
    QJsonObject o;
    // how much of the list has been repainted so far, in whole views (tests: the cost of refreshes)
    const QWidget *vp = view->viewport();
    o["paintedViews"] = double(static_cast<const OpaqueTree *>(view)->paintedArea) / qMax(1, vp->width() * vp->height());
    o["rows"] = model->rowCount();
    QJsonArray cols;
    for (int c = 0; c < DColCount; ++c)
        if (!view->header()->isSectionHidden(c))
            cols.append(QString::fromLatin1(kDetailNames[c]));
    o["columns"] = cols;
    QJsonArray order;                                      // the shown columns from left to right
    for (int v = 0; v < DColCount; ++v) {
        const int c = view->header()->logicalIndex(v);
        if (c >= 0 && !view->header()->isSectionHidden(c))
            order.append(QString::fromLatin1(kDetailNames[c]));
    }
    o["columnOrder"] = order;
    const ProcRec *cur = current();
    o["current"] = cur ? cur->pid : 0;
    auto rowOf = [](const ProcRec *p) {
        QJsonObject row;
        row["pid"] = p->pid;
        row["name"] = p->name;
        row["cpu"] = p->cpu;
        row["status"] = FlatModel::statusText(p->state);
        row["nice"] = p->nice;
        row["priority"] = Ctl::priorityName(p->nice);
        row["gpu"] = p->gpu;
        row["gpuEngine"] = GroupModel::engineName(p->gpuEngine);
        row["vramKb"] = double(p->vramKb);
        row["sharedGpuKb"] = double(p->sharedGpuKb);
        return row;
    };
    QJsonArray first;
    for (int r = 0; r < qMin(model->rowCount(), 400); ++r)
        first.append(rowOf(model->rec(r)));
    o["first"] = first;
    // the selected row in full, wherever it is in the list (the first 400 need not hold it)
    if (cur)
        o["currentRow"] = rowOf(cur);
    return o;
}

bool DetailsTab::testCommand(const QString &cmd, const QStringList &args)
{
    const int pid = args.value(0).toInt();
    const ProcRec *pp = core.snap ? core.snap->find(pid) : nullptr;
    if (cmd == QLatin1String("sort")) {
        view->header()->setSortIndicator(args.value(0).toInt(), args.value(1) == QLatin1String("desc") ? Qt::DescendingOrder : Qt::AscendingOrder);
        return true;
    }
    if (cmd == QLatin1String("column")) {              // column NAME 0|1: hide / show a column (as Select columns)
        for (int c = 1; c < DColCount; ++c)
            if (args.value(0) == QLatin1String(kDetailNames[c]))
                view->header()->setSectionHidden(c, args.value(1) == QLatin1String("0"));
        return true;
    }
    if (cmd == QLatin1String("kernel")) {
        model->showKernel = args.value(0) != QLatin1String("0");
        refresh();
        return true;
    }
    if (!pp)
        return false;
    const Ctl::Target target{pp->pid, pp->start, pp->uid, pp->name, pp->exe, pp->cgroup};
    if (cmd == QLatin1String("select")) {
        selectPid(pid);
        return true;
    }
    if (cmd == QLatin1String("end") || cmd == QLatin1String("endtree")) {
        selectPid(pid);
        QTimer::singleShot(0, this, [this, tree = cmd == QLatin1String("endtree")] { endCurrent(tree); });
        return true;
    }
    if (cmd == QLatin1String("endwrongstart")) {
        // As if the PID had been reused since the list was read: the start time no longer matches.
        Act::EndRequest req;
        req.targets << Ctl::Target{pp->pid, pp->start + 1, pp->uid, pp->name, pp->exe, pp->cgroup};
        req.title = pp->name;
        QTimer::singleShot(0, this, [this, req] { Act::endTask(window(), core, req); });
        return true;
    }
    if (cmd == QLatin1String("priority")) {
        QTimer::singleShot(0, this, [this, target, nice = args.value(1).toInt()] {
            Act::setPriority(window(), target, nice);
            core.refreshNow();
        });
        return true;
    }
    if (cmd == QLatin1String("affinity")) {
        QTimer::singleShot(0, this, [this, target] { Act::chooseAffinity(window(), target); });
        return true;
    }
    if (cmd == QLatin1String("waitchain")) {
        QTimer::singleShot(0, this, [this, pid] { Act::analyzeWaitChain(window(), core, pid); });
        return true;
    }
    if (cmd == QLatin1String("properties")) {
        QTimer::singleShot(0, this, [this, pid] { Act::showProperties(window(), core, pid); });
        return true;
    }
    if (cmd == QLatin1String("suspend") || cmd == QLatin1String("resume")) {
        Act::sendSignal(window(), core, {target}, cmd == QLatin1String("suspend") ? SIGSTOP : SIGCONT, pp->name);
        return true;
    }
    return false;
}
