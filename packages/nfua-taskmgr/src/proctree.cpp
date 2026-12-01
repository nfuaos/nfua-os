#include "proctree.h"
#include "theme.h"
#include "util.h"
#include <QMouseEvent>
#include <QPaintEvent>
#include <QPainter>

// ------------------------------------------------------------------ model
GroupModel::GroupModel(Core &c, Mode m, QObject *parent) : QAbstractItemModel(parent), core(c), mode(m)
{
    rootNode.type = NSection;
    if (mode == ByUser) {
        sortColumn = CName;
    }
}
GroupModel::~GroupModel() { qDeleteAll(nodes); }

QModelIndex GroupModel::index(int row, int col, const QModelIndex &parent) const
{
    const Node *p = parent.isValid() ? node(parent) : &rootNode;
    if (!p || row < 0 || row >= int(p->kids.size()) || col < 0 || col >= CColCount)
        return {};
    return createIndex(row, col, p->kids[row]);
}
QModelIndex GroupModel::parent(const QModelIndex &child) const
{
    const Node *n = node(child);
    if (!n || !n->parent || n->parent == &rootNode)
        return {};
    return createIndex(n->parent->row, 0, n->parent);
}
int GroupModel::rowCount(const QModelIndex &parent) const
{
    if (parent.column() > 0)
        return 0;
    const Node *p = parent.isValid() ? node(parent) : &rootNode;
    return p ? int(p->kids.size()) : 0;
}
QModelIndex GroupModel::indexOf(Node *n, int col) const
{
    return n && n != &rootNode ? createIndex(n->row, col, n) : QModelIndex();
}
Qt::ItemFlags GroupModel::flags(const QModelIndex &idx) const
{
    const Node *n = node(idx);
    if (!n || n->type == NSection || n->type == NSpacer)
        return Qt::ItemIsEnabled;
    return Qt::ItemIsEnabled | Qt::ItemIsSelectable;
}

// Low 4 bits: the engine; high 4 bits: which GPU ("GPU 1 - 3D").
QString GroupModel::engineName(int e)
{
    static const char *names[] = {nullptr, "3D", "Video Encode", "Video Decode", "Compute", "Copy", "Video Processing",
                                  "Video", "Video Enhance"};     // 7, 8: i915 / xe (one video class, no decode / encode split)
    const int engine = e & 15;
    if (engine < 1 || engine > 8)
        return QString();
    return QStringLiteral("GPU %1 - %2").arg((e >> 4) & 15).arg(QLatin1String(names[engine]));
}
QString GroupModel::powerName(float s)
{
    if (s < 0.5f) return QStringLiteral("Very low");
    if (s < 4) return QStringLiteral("Low");
    if (s < 12) return QStringLiteral("Moderate");
    if (s < 30) return QStringLiteral("High");
    return QStringLiteral("Very high");
}
static double powerHeat(float s) { return s < 0.5f ? 0 : s < 4 ? 0.03 : s < 12 ? 0.15 : s < 30 ? 0.45 : 0.9; }

double GroupModel::heat(const Node *n, int col) const
{
    const double memTotal = core.snap && core.snap->sys.memTotal > 0 ? core.snap->sys.memTotal : 1;
    switch (col) {
    case CCpu: return n->cpu / 50.0;
    case CMem: return n->memKb / memTotal * 4;
    case CDisk: return n->disk / (60.0 * 1024 * 1024);
    case CNet: return n->net / (6.0 * 1024 * 1024);
    case CGpu: return n->gpu / 70.0;
    case CGpuEngine: return 0;
    case CPower: return powerHeat(n->power);
    case CTrend: return powerHeat(n->trend);
    }
    return -1;
}

QVariant GroupModel::data(const QModelIndex &idx, int role) const
{
    const Node *n = node(idx);
    if (!n)
        return {};
    const int col = idx.column();
    if (role == Qt::TextAlignmentRole)
        return int((col >= CCpu && col <= CGpu) || col == CPid ? Qt::AlignRight | Qt::AlignVCenter : Qt::AlignLeft | Qt::AlignVCenter);
    if (role == Qt::ToolTipRole && col == CName && n->type != NSection && n->type != NSpacer)
        return n->cmd.isEmpty() ? n->name : n->cmd.left(600);
    if (role != Qt::DisplayRole)
        return {};
    if (n->type == NSpacer)
        return {};
    if (n->type == NSection)
        return col == CName ? n->name : QVariant();
    const bool metrics = n->type != NWin;
    switch (col) {
    case CName: return n->name;
    case CType:
        if (n->type == NGroup || n->type == NProc)
            return n->section == SecApps ? QStringLiteral("App") : n->section == SecBackground ? QStringLiteral("Background process") : QStringLiteral("System process");
        return {};
    case CStatus: return n->status;
    case CPid: return n->pid > 0 ? QVariant(QString::number(n->pid)) : QVariant();
    case CProcName: return n->procName;
    case CCmd: return n->cmd;
    case CCpu: return metrics ? U::fmtPct(n->cpu) : QVariant();
    case CMem: return metrics ? U::fmtMemMB(n->memKb) : QVariant();
    case CDisk: return metrics ? U::num(n->disk / (1024.0 * 1024), 1) + QStringLiteral(" MB/s") : QVariant();
    case CNet: return metrics ? U::fmtNetColumn(n->net) : QVariant();
    case CGpu: return metrics ? U::fmtPct(n->gpu, 0) : QVariant();
    case CGpuEngine: return metrics ? engineName(n->engine) : QVariant();
    case CPower: return metrics ? powerName(n->power) : QVariant();
    case CTrend: return metrics ? powerName(n->trend) : QVariant();
    }
    return {};
}

QVariant GroupModel::headerData(int s, Qt::Orientation o, int role) const
{
    if (o != Qt::Horizontal)
        return {};
    static const char *names[] = {"Name", "Type", "Status", "PID", "Process name", "Command line", "CPU", "Memory", "Disk",
                                  "Network", "GPU", "GPU engine", "Power usage", "Power usage trend"};
    if (role == Qt::DisplayRole)
        return mode == ByUser && s == CName ? QStringLiteral("User") : QString::fromLatin1(names[s]);
    if (role == Qt::TextAlignmentRole)
        return int((s >= CCpu && s <= CGpu) || s == CPid ? Qt::AlignRight : Qt::AlignLeft);
    return {};
}

QString GroupModel::headerTotal(int col) const
{
    if (!core.snap)
        return {};
    const SysStats &y = core.snap->sys;
    switch (col) {
    case CCpu: return QString::number(qRound(y.cpu)) + QLatin1Char('%');
    case CMem: return y.memTotal > 0 ? QString::number(qRound(100.0 * (y.memTotal - y.memAvail) / y.memTotal)) + QLatin1Char('%') : QString();
    case CDisk: {
        float m = 0;
        for (const DiskStat &d : y.disks)
            m = qMax(m, d.activePct);
        return QString::number(qRound(m)) + QLatin1Char('%');
    }
    case CNet: {
        // utilisation of the busiest adapter, against its link speed
        double share = 0;
        for (const NetStat &nst : y.nets)
            share = qMax(share, qMax(nst.rxBps, nst.txBps) * 8 / ((nst.linkMbps > 0 ? nst.linkMbps : 1000) * 1e6));
        return QString::number(qRound(qMin(100.0, share * 100))) + QLatin1Char('%');
    }
    case CGpu: {                                  // the busiest GPU
        float m = -1;
        for (const GpuStats &g : y.gpus)
            if (g.present && (g.has & GpuStats::HEngines))
                m = qMax(m, qMax(qMax(g.util3d, g.enc), g.dec));
        return m >= 0 ? QString::number(qRound(m)) + QLatin1Char('%') : QString();
    }
    }
    return {};
}

Node *GroupModel::obtain(const QString &key, NodeType type)
{
    Node *&n = nodes[key];
    if (!n) {
        n = new Node;
        n->key = key;
    }
    n->type = type;
    n->seen = epoch;
    return n;
}

void GroupModel::fillProc(Node *n, const ProcRec &p)
{
    const Ident &id = core.apps.identify(p);
    n->pid = p.pid;
    n->start = p.start;
    n->uid = p.uid;
    n->name = p.kernel ? p.name : id.name;
    n->procName = p.name;
    n->icon = p.kernel ? QStringLiteral(":system") : id.icon;
    n->cmd = p.cmd;
    n->kernel = p.kernel;
    n->critical = id.critical;
    n->sessionPart = id.sessionPart;
    n->hasSelf = p.pid == ::getpid();
    n->clone = id.clone;
    n->cpu = p.cpu;
    n->gpu = p.gpu;
    n->memKb = p.memKb;
    n->disk = p.diskRate;
    n->net = p.netRate;
    n->engine = p.gpuEngine;
    n->threads = p.threads;
    n->nice = p.nice;
    n->suspended = p.state == 'T';
    n->status = p.state == 'T' ? QStringLiteral("Suspended") : p.state == 'Z' ? QStringLiteral("Ended (zombie)") : QString();
    n->power = p.cpu + p.gpu * 0.7f + float(p.diskRate / (4.0 * 1024 * 1024));
    n->trend = n->power;
    n->expandable = false;
    n->win = 0;
}

static float groupPower(const Group &g) { return g.cpu + g.gpu * 0.7f + float(g.disk / (4.0 * 1024 * 1024)); }

void GroupModel::fillGroup(Node *n, const Group &g)
{
    const std::vector<ProcRec> &ps = core.snap->procs;
    n->section = g.section;
    n->kind = g.kind;
    n->clone = g.clone;
    n->uid = g.uid;
    n->critical = g.critical;
    n->sessionPart = g.sessionPart;
    n->hasSelf = g.hasSelf;
    n->count = g.procs.size();
    n->name = g.procs.size() > 1 && g.kind != KindSystem ? QStringLiteral("%1 (%2)").arg(g.name).arg(g.procs.size()) : g.name;
    n->icon = g.kind == KindSystem ? QStringLiteral(":system") : g.icon;
    n->win = g.wins.isEmpty() ? 0 : g.wins.first().id;
    n->cpu = g.cpu;
    n->gpu = g.gpu;
    n->memKb = g.memKb;
    n->disk = g.disk;
    n->net = g.net;
    n->engine = g.gpuEngine;
    n->suspended = g.suspended;
    n->status = g.suspended ? QStringLiteral("Suspended") : QString();
    n->kernel = g.kind == KindSystem;
    const ProcRec &lead = ps[g.leader];
    n->pid = g.procs.size() == 1 ? lead.pid : 0;
    n->start = lead.start;
    n->procName = lead.name;
    n->cmd = g.kind == KindSystem ? QStringLiteral("Kernel threads") : lead.cmd;
    n->power = groupPower(g);
    const auto t = trends.constFind(g.key);
    n->trend = t != trends.constEnd() ? t->value : n->power;
}

void GroupModel::updateTrends()
{
    // A group's processes need two samples for a CPU figure, so its first readings of 0 are not
    // counted (at most 3 snapshots). From then on: the mean of all its readings so far (a trend that
    // starts at 0 would take minutes to reach the real level), then, once that spans about a minute,
    // a moving average with the same one-minute weight.
    const double a = qBound(0.01, core.snap->dt / 60.0, 1.0);
    QHash<QString, Trend> next;
    next.reserve(int(core.groups.size()));
    for (const Group &g : core.groups) {
        const float power = groupPower(g);
        Trend t = trends.value(g.key);
        if (t.readings == 0 && power <= 0 && t.age < 3) {
            ++t.age;
        } else {
            ++t.readings;
            const double w = qMax(a, 1.0 / t.readings);
            t.value = float(t.value + (power - t.value) * w);
        }
        next.insert(g.key, t);
    }
    trends.swap(next);                             // groups that are gone are dropped
}

bool GroupModel::lessThan(const Node *a, const Node *b) const
{
    auto cmp = [&](const Node *x, const Node *y) -> int {
        auto num = [](double p, double q) { return p < q ? -1 : p > q ? 1 : 0; };
        switch (sortColumn) {
        case CCpu: return num(x->cpu, y->cpu);
        case CMem: return num(x->memKb, y->memKb);
        case CDisk: return num(x->disk, y->disk);
        case CNet: return num(x->net, y->net);
        case CGpu: return num(x->gpu, y->gpu);
        case CGpuEngine: return num(x->engine, y->engine);
        case CPower: return num(x->power, y->power);
        case CTrend: return num(x->trend, y->trend);
        case CPid: return num(x->pid, y->pid);
        case CStatus: return x->status.compare(y->status);
        case CProcName: return x->procName.compare(y->procName, Qt::CaseInsensitive);
        case CCmd: return x->cmd.compare(y->cmd);
        case CType: return num(x->section, y->section);
        }
        return 0;
    };
    if (a->type != b->type && (a->type == NWin || b->type == NWin))
        return a->type == NWin;                    // windows first inside an app
    int c = cmp(a, b);
    if (sortOrder == Qt::DescendingOrder)
        c = -c;
    if (c != 0)
        return c < 0;
    c = a->name.compare(b->name, Qt::CaseInsensitive);
    if (c != 0)
        return sortColumn == CName && sortOrder == Qt::DescendingOrder ? c > 0 : c < 0;
    return a->key < b->key;
}

void GroupModel::sort(int column, Qt::SortOrder order)
{
    sortColumn = column;
    sortOrder = order;
    refresh();
}
void GroupModel::setFilter(const QString &text)
{
    filterText = text.trimmed().toLower();
    refresh();
}
void GroupModel::setOpen(const QString &key, bool on)
{
    if (on)
        openKeys.insert(key);
    else
        openKeys.remove(key);
    refresh();
}
void GroupModel::setAllOpen(bool on)
{
    allOpen = on;
    if (!on)
        openKeys.clear();
    refresh();
}

QVector<Ctl::Target> GroupModel::targets(const Node *n) const
{
    QVector<Ctl::Target> out;
    if (!n)
        return out;
    auto add = [&](const Node *p) {
        Ctl::Target t;
        t.pid = p->pid;
        t.start = p->start;
        t.uid = p->uid;
        t.name = p->procName;
        if (core.snap) {
            if (const ProcRec *pr = core.snap->find(p->pid); pr && pr->start == p->start) {
                t.exe = pr->exe;
                t.cgroup = pr->cgroup;
            }
        }
        out.append(t);
    };
    if (n->type == NProc) {
        add(n);
    } else if (n->type == NGroup) {
        return n->tg;
    } else if (n->type == NWin && n->parent) {
        return targets(n->parent);
    }
    return out;
}

void GroupModel::refresh()
{
    if (!core.snap || !core.snap->hasProcs)
        return;
    ++epoch;
    if (shown != core.snap)                        // a new snapshot (not a sort / filter / open): one trend step
        updateTrends();
    shown = core.snap;
    const std::vector<ProcRec> &ps = core.snap->procs;
    std::unordered_map<Node *, std::vector<Node *>> next;   // references stay valid on insert
    std::vector<Node *> &top = next[&rootNode];
    const bool filtering = !filterText.isEmpty();

    auto buildGroup = [&](const Group &g, Node *parent, const QString &prefix) -> Node * {
        // Search: a group stays when its name matches (all members) or some members match.
        QVector<int> members;
        bool partial = false;
        if (filtering && !g.name.toLower().contains(filterText)) {
            for (int i : g.procs) {
                const ProcRec &p = ps[i];
                if (p.name.toLower().contains(filterText) || p.cmd.toLower().contains(filterText) || QString::number(p.pid) == filterText)
                    members.append(i);
            }
            if (members.isEmpty())
                return nullptr;
            partial = members.size() != g.procs.size();
        } else {
            members = g.procs;
        }
        Node *n = obtain(prefix + g.key, NGroup);
        fillGroup(n, g);
        n->partial = partial;
        n->parent = parent;
        std::vector<Node *> &kids = next[n];
        n->tg.resize(members.size());
        for (int k = 0; k < members.size(); ++k) {
            const ProcRec &p = ps[members[k]];
            n->tg[k] = Ctl::Target{p.pid, p.start, p.uid, p.name, p.exe, p.cgroup};
        }
        n->winIds.resize(g.wins.size());
        for (int k = 0; k < g.wins.size(); ++k)
            n->winIds[k] = g.wins[k].id;
        // Children: the app's windows, then its processes (only when there is something to open,
        // and only once the row has been opened).
        n->expandable = !g.wins.isEmpty() || members.size() > 1 || partial;
        n->open = n->expandable && (allOpen || partial || openKeys.contains(n->key));
        if (partial) {                             // the row shows (and acts on) the shown members only
            n->cpu = n->gpu = 0;
            n->memKb = n->disk = n->net = 0;
            for (int i : std::as_const(members)) {
                n->cpu += ps[i].cpu;
                n->memKb += ps[i].memKb;
                n->disk += ps[i].diskRate;
                n->net += ps[i].netRate;
                n->gpu = qMax(n->gpu, ps[i].gpu);
            }
            n->count = members.size();
        }
        if (!n->open)
            return n;
        if (!g.wins.isEmpty()) {
            for (const WinInfo &w : g.wins) {
                Node *wn = obtain(QStringLiteral("w:") + QString::number(w.id), NWin);
                wn->parent = n;
                wn->name = w.title.isEmpty() ? QStringLiteral("(untitled window)") : w.title;
                wn->win = w.id;
                wn->pid = w.pid;
                wn->minimized = w.minimized;
                wn->status.clear();
                wn->section = g.section;
                wn->expandable = false;
                kids.push_back(wn);
            }
        }
        if (members.size() > 1 || partial) {
            for (int i : std::as_const(members)) {
                const ProcRec &p = ps[i];
                Node *pn = obtain(prefix + QStringLiteral("p:") + QString::number(p.pid) + QLatin1Char(':') + QString::number(p.start), NProc);
                fillProc(pn, p);
                pn->parent = n;
                pn->section = g.section;
                kids.push_back(pn);
            }
        }
        std::sort(kids.begin(), kids.end(), [this](const Node *a, const Node *b) { return lessThan(a, b); });
        return n;
    };
    // (a partial group's own numbers are needed even while it is closed)

    if (mode == ByType) {
        static const char *titles[] = {"Apps", "Background processes", "System processes"};
        std::vector<Node *> bySection[3];
        for (const Group &g : core.groups) {
            Node *n = buildGroup(g, nullptr, QStringLiteral("g:"));
            if (n)
                bySection[groupByType ? g.section : 0].push_back(n);
        }
        if (groupByType) {
            for (int s = 0; s < 3; ++s) {
                if (s > 0) {
                    Node *sp = obtain(QStringLiteral("sp:") + QString::number(s), NSpacer);
                    sp->parent = &rootNode;
                    top.push_back(sp);
                }
                Node *sec = obtain(QStringLiteral("sec:") + QString::number(s), NSection);
                sec->parent = &rootNode;
                sec->section = s;
                sec->name = QStringLiteral("%1 (%2)").arg(QLatin1String(titles[s])).arg(bySection[s].size());
                sec->expandable = true;                      // the user can fold a section away
                top.push_back(sec);
                std::sort(bySection[s].begin(), bySection[s].end(), [this](const Node *a, const Node *b) { return lessThan(a, b); });
                for (Node *n : bySection[s])
                    n->parent = sec;
                next[sec] = bySection[s];
            }
        } else {
            std::sort(bySection[0].begin(), bySection[0].end(), [this](const Node *a, const Node *b) { return lessThan(a, b); });
            for (Node *n : bySection[0])
                n->parent = &rootNode;
            top = bySection[0];
        }
    } else {
        for (const UserInfo &u : std::as_const(users)) {
            Node *un = obtain(QStringLiteral("u:") + QString::number(u.uid), NUser);
            un->parent = &rootNode;
            un->uid = u.uid;
            un->cpu = un->gpu = 0;
            un->memKb = un->disk = un->net = 0;
            un->engine = 0;
            std::vector<Node *> &kids = next[un];
            int count = 0;
            for (const Group &g : core.groups) {
                if (g.uid != u.uid || g.kind == KindSystem)
                    continue;
                Node *n = buildGroup(g, un, QStringLiteral("u%1:").arg(u.uid));
                if (!n)
                    continue;
                kids.push_back(n);
                count += n->count;
                un->cpu += n->cpu;
                un->memKb += n->memKb;
                un->disk += n->disk;
                un->net += n->net;
                un->gpu = qMin(100.f, un->gpu + n->gpu);
            }
            std::sort(kids.begin(), kids.end(), [this](const Node *a, const Node *b) { return lessThan(a, b); });
            un->name = QStringLiteral("%1 (%2)").arg(u.name).arg(count);
            un->status = u.state;
            un->procName = u.session;
            un->cmd = u.type + (u.remote.isEmpty() ? QString() : QStringLiteral(" from ") + u.remote);
            un->icon = QStringLiteral(":user");
            un->expandable = !kids.empty();
            un->power = un->cpu + un->gpu * 0.7f;
            un->trend = un->power;
            top.push_back(un);
        }
    }

    // Apply: when the structure or order changed, one layout change with every persistent
    // index (selection, expanded rows) carried over to the node's new place.
    bool changed = false;
    auto differs = [&](Node *p) {
        auto it = next.find(p);
        static const std::vector<Node *> none;
        return (it == next.end() ? none : it->second) != p->kids;
    };
    if (differs(&rootNode))
        changed = true;
    for (auto it = nodes.constBegin(); it != nodes.constEnd() && !changed; ++it)
        if ((*it)->seen == epoch ? differs(*it) : true)
            changed = true;
    if (!changed)
        return;
    emit layoutAboutToBeChanged({}, QAbstractItemModel::VerticalSortHint);   // rows only: the header keeps its sections
    const QModelIndexList from = persistentIndexList();
    auto assign = [&](Node *p) {
        auto it = next.find(p);
        if (it == next.end())
            p->kids.clear();
        else
            p->kids = std::move(it->second);
        for (size_t i = 0; i < p->kids.size(); ++i)
            p->kids[i]->row = int(i);
    };
    assign(&rootNode);
    QVector<Node *> dead;
    for (auto it = nodes.begin(); it != nodes.end();) {
        if ((*it)->seen == epoch) {
            assign(*it);
            ++it;
        } else {
            dead.append(*it);
            it = nodes.erase(it);
        }
    }
    const QSet<Node *> deadSet(dead.cbegin(), dead.cend());
    QModelIndexList to;
    to.reserve(from.size());
    for (const QModelIndex &idx : from) {
        Node *n = static_cast<Node *>(idx.internalPointer());
        to.append(!n || deadSet.contains(n) ? QModelIndex() : createIndex(n->row, idx.column(), n));
    }
    changePersistentIndexList(from, to);
    emit layoutChanged({}, QAbstractItemModel::VerticalSortHint);
    qDeleteAll(dead);
}

// ------------------------------------------------------------------ partial repaint
void RowRepainter::update(const std::function<quint64(const QModelIndex &)> &signature)
{
    QWidget *vp = view->viewport();
    const int h = vp->height(), w = vp->width();
    std::vector<Row> now;
    now.reserve(64);
    QModelIndex idx = view->indexAt(QPoint(1, 0));
    int rowHeight = 0;
    while (idx.isValid()) {
        const QRect r = view->visualRect(idx);
        if (r.top() >= h)
            break;
        rowHeight = r.height();
        now.push_back(Row{r.top(), signature(idx)});
        idx = view->indexBelow(idx);
    }
    if (full) {
        vp->update();
    } else {
        // Row by row: a row whose signature changed (other values, or another process now in
        // that place) is repainted; when the list got shorter or longer, everything below the
        // last row the two lists share as well. Any shift of the rows: all of it.
        const size_t common = qMin(now.size(), rows.size());
        bool all = false;
        for (size_t i = 0; i < common && !all; ++i) {
            if (now[i].y != rows[i].y)
                all = true;
            else if (now[i].sig != rows[i].sig)
                vp->update(QRect(0, now[i].y, w, rowHeight));
        }
        if (all)
            vp->update();
        else if (now.size() != rows.size()) {
            const int from = common == 0 ? 0 : (now.size() > common ? now[common].y : rows[common].y);
            vp->update(QRect(0, from, w, h - from));
        }
    }
    full = false;
    rows.swap(now);
}

static inline quint64 mix(quint64 h, quint64 v)
{
    h ^= v + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2);
    return h;
}
// Everything a row shows, at the precision it is shown with.
static quint64 nodeSignature(const Node *n, bool expanded)
{
    quint64 h = quint64(n->type) | (quint64(expanded) << 8) | (quint64(n->suspended) << 9) | (quint64(n->engine) << 16) | (quint64(n->win) << 24);
    h = mix(h, qHash(n->name));
    h = mix(h, quint64(n->cpu * 10 + 0.5));
    h = mix(h, quint64(n->memKb / 102.4 + 0.5));
    h = mix(h, quint64(n->disk / 104857.6 + 0.5));
    h = mix(h, quint64(n->net * 8 / 1e5 + 0.5));
    h = mix(h, quint64(n->gpu + 0.5));
    h = mix(h, qHash(GroupModel::powerName(n->power)) ^ (qHash(GroupModel::powerName(n->trend)) << 1));
    h = mix(h, qHash(n->status) ^ quint64(n->pid));
    return h;
}

// ------------------------------------------------------------------ header
HeatHeader::HeatHeader(QWidget *parent) : QHeaderView(Qt::Horizontal, parent)
{
    setSectionsClickable(true);
    setSectionsMovable(true);
    setHighlightSections(false);
    setMinimumSectionSize(Theme::P(44));
    setDefaultAlignment(Qt::AlignLeft | Qt::AlignBottom);
}
QSize HeatHeader::sizeHint() const
{
    QSize s = QHeaderView::sizeHint();
    s.setHeight(Theme::R(total ? 46 : 26));
    return s;
}
void HeatHeader::paintSection(QPainter *p, const QRect &r, int logical) const
{
    p->save();
    const auto *gm = qobject_cast<GroupModel *>(model());
    const bool hover = r.contains(mapFromGlobal(QCursor::pos())) && underMouse();
    p->fillRect(r, hover ? Theme::HoverSoft : Theme::Bg);
    p->setPen(Theme::Line);
    p->drawLine(r.right(), r.top(), r.right(), r.bottom());
    p->drawLine(r.left(), r.bottom(), r.right(), r.bottom());
    const int align = model()->headerData(logical, Qt::Horizontal, Qt::TextAlignmentRole).toInt();
    using Theme::P;
    const QRect inner = r.adjusted(P(6), P(2), -P(6), -P(4));
    const QString caption = model()->headerData(logical, Qt::Horizontal, Qt::DisplayRole).toString();
    p->setPen(Theme::Dim);
    p->setFont(font());
    Theme::drawText(p, inner, (align & Qt::AlignRight ? Qt::AlignRight : Qt::AlignLeft) | Qt::AlignBottom, caption);
    if (total) {
        const QString big = total(logical);
        if (!big.isEmpty()) {
            QFont f = font();
            f.setPointSizeF(f.pointSizeF() + 3);
            p->setFont(f);
            p->setPen(Theme::Text);
            Theme::drawText(p, inner.adjusted(0, P(3), 0, 0), Qt::AlignRight | Qt::AlignTop, big);
        }
    }
    const int sortCol = gm ? gm->sortColumn : sortIndicatorSection();
    const Qt::SortOrder order = gm ? gm->sortOrder : sortIndicatorOrder();
    if (logical == sortCol && (gm || isSortIndicatorShown())) {
        // Sort arrow centred at the top edge of the column.
        const QPointF m(r.center().x(), r.top() + P(5));
        if (order == Qt::DescendingOrder) {
            Theme::drawChevron(*p, QRectF(m.x() - P(5), r.top() + P(1), P(10), P(8)), true, Theme::Grey);
        } else {
            const qreal a = 3.5 * Theme::scale;
            p->setRenderHint(QPainter::Antialiasing, true);
            p->setPen(QPen(Theme::Grey, 1.2 * Theme::scale));
            p->drawLine(QPointF(m.x() - a, m.y() + a / 2), QPointF(m.x(), m.y() - a / 2));
            p->drawLine(QPointF(m.x(), m.y() - a / 2), QPointF(m.x() + a, m.y() + a / 2));
        }
    }
    p->restore();
}

// ------------------------------------------------------------------ delegate
ProcDelegate::ProcDelegate(GroupModel *m, Core &c, QTreeView *v) : QStyledItemDelegate(v), model(m), core(c), view(v) {}

QSize ProcDelegate::sizeHint(const QStyleOptionViewItem &, const QModelIndex &) const { return QSize(Theme::P(40), Theme::R(22)); }

int ProcDelegate::depthOf(const Node *n)
{
    int d = 0;
    for (const Node *p = n->parent; p && p->parent; p = p->parent)
        if (p->type != NSection)
            ++d;
    return d;
}
QRect ProcDelegate::chevronRect(const QRect &cell, int depth)
{
    return QRect(cell.left() + Theme::P(4) + depth * Theme::P(18), cell.top(), Theme::P(16), cell.height());
}

void ProcDelegate::paint(QPainter *p, const QStyleOptionViewItem &o, const QModelIndex &idx) const
{
    const Node *n = model->node(idx);
    if (!n)
        return;
    const QRect r = o.rect;
    const int col = idx.column();
    p->save();
    if (n->type == NSpacer) {
        p->restore();
        return;
    }
    if (n->type == NSection) {
        if (col == CName || view->header()->visualIndex(col) == 0) {
            QFont f = o.font;
            f.setPointSizeF(f.pointSizeF() + 1.5);       // 10.5 pt: whole pixels at 100 % and 200 %
            p->setFont(f);
            p->setPen(Theme::Blue);
            // the caption may run over the neighbouring (empty) cells
            p->setClipping(false);
            Theme::drawChevron(*p, chevronRect(r, 0), view->isExpanded(idx.siblingAtColumn(0)), Theme::Blue);
            p->drawText(QRect(r.left() + Theme::P(24), r.top(), view->viewport()->width() - r.left() - Theme::P(24), r.height()), Qt::AlignLeft | Qt::AlignVCenter, n->name);
        }
        p->restore();
        return;
    }
    const bool selected = o.state & QStyle::State_Selected;
    const bool hover = o.state & QStyle::State_MouseOver;
    const bool active = view->hasFocus();
    const double h = n->type == NWin ? -1 : model->heat(n, col);
    QColor bg = Theme::Bg;
    if (h >= 0)
        bg = Theme::heat(h);
    if (selected)
        bg = h >= 0 ? (Theme::light() ? bg.darker(112) : bg.lighter(135)) : (active ? Theme::SelActive : Theme::SelInactive);
    else if (hover)
        bg = h >= 0 ? (Theme::light() ? bg.darker(106) : bg.lighter(118)) : Theme::Hover;
    if (h >= 0) {
        p->fillRect(r.adjusted(0, 0, -1, -1), bg);          // thin gaps between the heat cells
    } else if (selected || hover) {
        p->fillRect(r, bg);
    }
    p->setPen(n->suspended && !selected ? Theme::Grey : Theme::Text);
    if (col == CName) {
        const int depth = depthOf(n);
        const QRect chev = chevronRect(r, depth);
        if (n->expandable)
            Theme::drawChevron(*p, chev, n->type == NGroup ? n->open : view->isExpanded(idx.siblingAtColumn(0)), Theme::Dim);
        const int isz = Theme::P(16);
        QPixmap pm;
        bool pending = false;
        if (n->win)
            pm = core.x.icon(n->win, isz, 1);
        if (pm.isNull()) {
            if (n->icon == QLatin1String(":user"))
                pm = Theme::genericIcon(3, isz, 1);
            else if (n->type == NWin)
                pm = Theme::genericIcon(3, isz, 1);
            else
                pm = core.apps.icon(n->icon, isz, 1, &pending);
        }
        if (pending)
            iconsPending = true;
        const int ix = chev.right() + Theme::P(3);
        p->drawPixmap(QRect(ix, r.top() + (r.height() - isz) / 2, isz, isz), pm);
        const QRect tr(ix + Theme::P(22), r.top(), r.right() - ix - Theme::P(26), r.height());
        Theme::drawText(p, tr, Qt::AlignLeft | Qt::AlignVCenter, n->name);
    } else {
        const QString text = idx.data(Qt::DisplayRole).toString();
        if (!text.isEmpty()) {
            const int align = idx.data(Qt::TextAlignmentRole).toInt();
            const QRect tr = r.adjusted(Theme::P(6), 0, -Theme::P(7), 0);
            if (col == CStatus && n->suspended)
                p->setPen(Theme::Good);
            Theme::drawText(p, tr, align, text);
        }
    }
    p->restore();
}

// ------------------------------------------------------------------ view
OpaqueTree::OpaqueTree(QWidget *parent) : QTreeView(parent)
{
    viewport()->setAttribute(Qt::WA_OpaquePaintEvent, true);
    viewport()->setAutoFillBackground(false);
}
void OpaqueTree::paintEvent(QPaintEvent *e)
{
    {
        QPainter p(viewport());
        qint64 area = 0;
        for (const QRect &r : e->region()) {
            p.fillRect(r, Theme::Bg);
            area += qint64(r.width()) * r.height();
        }
        paintedArea += area;
    }
    QTreeView::paintEvent(e);
}

ProcView::ProcView(GroupModel *m, Core &c, QWidget *parent) : OpaqueTree(parent), gm(m), core(c)
{
    for (const QString &s : U::cfg().value(QStringLiteral("processes/closedSections")).toString().split(QLatin1Char(','), Qt::SkipEmptyParts))
        closedSections.insert(s.toInt());
    heatHeader = new HeatHeader(this);
    heatHeader->total = [m](int col) { return m->headerTotal(col); };
    setHeader(heatHeader);
    setModel(m);
    delegate = new ProcDelegate(m, c, this);
    setItemDelegate(delegate);
    setRootIsDecorated(false);
    setIndentation(0);
    setItemsExpandable(true);
    setExpandsOnDoubleClick(false);
    setUniformRowHeights(true);
    setAllColumnsShowFocus(true);
    setSelectionBehavior(QAbstractItemView::SelectRows);
    setSelectionMode(QAbstractItemView::SingleSelection);
    setMouseTracking(true);
    setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
    setContextMenuPolicy(Qt::CustomContextMenu);
    setAnimated(false);
    heatHeader->setStretchLastSection(false);
    heatHeader->setSectionResizeMode(QHeaderView::Interactive);
    static const int widths[] = {300, 130, 80, 60, 120, 300, 66, 92, 78, 84, 56, 132, 92, 116};
    for (int i = 0; i < CColCount; ++i)
        heatHeader->resizeSection(i, Theme::P(widths[i]));
    connect(heatHeader, &QHeaderView::sectionResized, this, [this](int col) {
        if (col != CName)
            fitName();
    });
    connect(m, &QAbstractItemModel::layoutChanged, this, [this] { repainter.invalidate(); });
    connect(m, &QAbstractItemModel::modelReset, this, [this] { repainter.invalidate(); });
    connect(this, &QTreeView::expanded, this, [this] { repainter.invalidate(); });
    connect(this, &QTreeView::collapsed, this, [this] { repainter.invalidate(); });
    connect(heatHeader, &QHeaderView::sectionClicked, this, [this](int col) {
        Qt::SortOrder order;
        if (gm->sortColumn == col)
            order = gm->sortOrder == Qt::AscendingOrder ? Qt::DescendingOrder : Qt::AscendingOrder;
        else
            order = col <= CCmd ? Qt::AscendingOrder : Qt::DescendingOrder;
        gm->sort(col, order);
        repainter.invalidate();
        afterRefresh();
        heatHeader->viewport()->update();
    });
}

// The Name column takes whatever width the other columns leave (never less than 230 px:
// in a narrow window the list scrolls sideways instead of squeezing the names away).
void ProcView::fitName()
{
    if (fitting)
        return;
    fitting = true;
    int others = 0;
    for (int c = 0; c < CColCount; ++c)
        if (c != CName && !heatHeader->isSectionHidden(c))
            others += heatHeader->sectionSize(c);
    const int want = qMax(Theme::P(230), viewport()->width() - others);
    if (heatHeader->sectionSize(CName) != want)
        heatHeader->resizeSection(CName, want);
    fitting = false;
}
void ProcView::resizeEvent(QResizeEvent *e)
{
    OpaqueTree::resizeEvent(e);
    fitName();
    repainter.invalidate();
}

void ProcView::setNodeExpanded(const QModelIndex &index, bool on)
{
    const Node *n = gm->node(index);
    if (!n)
        return;
    if (n->type == NSection) {                     // remembered: a folded section stays folded
        if (on)
            closedSections.remove(n->section);
        else
            closedSections.insert(n->section);
        QStringList ids;
        for (int s : std::as_const(closedSections))
            ids << QString::number(s);
        ids.sort();
        U::cfg().set(QStringLiteral("processes/closedSections"), ids.join(QLatin1Char(',')));
        setExpanded(index.siblingAtColumn(0), on);
        repainter.invalidate();
        return;
    }
    if (n->type != NGroup) {
        setExpanded(index.siblingAtColumn(0), on);
        return;
    }
    const QString key = n->key;
    gm->setOpen(key, on);                          // builds / drops the child rows
    const QModelIndex idx = gm->indexOf(gm->find(key));
    if (idx.isValid())
        setExpanded(idx, on);
    repainter.invalidate();
    afterRefresh();
}
bool ProcView::nodeExpanded(const QModelIndex &idx) const
{
    const Node *n = gm->node(idx);
    return n && (n->type == NGroup ? n->open : isExpanded(idx.siblingAtColumn(0)));
}
void ProcView::expandAllGroups(bool on)
{
    gm->setAllOpen(on);
    if (!on)
        collapseAll();
    repainter.invalidate();
    afterRefresh();
}

void ProcView::keyPressEvent(QKeyEvent *e)
{
    const QModelIndex idx = currentIndex().siblingAtColumn(0);
    const Node *n = gm->node(idx);
    if (n && n->type == NGroup && n->expandable) {
        if ((e->key() == Qt::Key_Right || e->key() == Qt::Key_Plus) && !n->open) {
            setNodeExpanded(idx, true);
            return;
        }
        if ((e->key() == Qt::Key_Left || e->key() == Qt::Key_Minus) && n->open) {
            setNodeExpanded(idx, false);
            return;
        }
    }
    OpaqueTree::keyPressEvent(e);
}

void ProcView::afterRefresh()
{
    // Sections are open unless the user folded them (a search shows everything). Opened groups show their rows.
    const bool searching = !gm->filter().isEmpty();
    const int rows = gm->rowCount();
    for (int i = 0; i < rows; ++i) {
        const QModelIndex idx = gm->index(i, 0);
        const Node *n = gm->node(idx);
        if (!n)
            continue;
        if (n->type == NSection) {
            const bool want = searching || !closedSections.contains(n->section);
            if (isExpanded(idx) != want)
                setExpanded(idx, want);
            if (!want)
                continue;
        }
        if (n->type == NGroup && n->open && !isExpanded(idx))
            expand(idx);
        if (n->type == NSection || (n->type == NUser && isExpanded(idx)))
            for (const Node *k : n->kids)
                if (k->open && !isExpanded(gm->indexOf(const_cast<Node *>(k))))
                    expand(gm->indexOf(const_cast<Node *>(k)));
    }
    core.apps.beginIconFrame();
    if (delegate->iconsPending)
        repainter.invalidate();                    // icons that were not ready last time
    delegate->iconsPending = false;
    repainter.update([this](const QModelIndex &idx) {
        const Node *n = gm->node(idx);
        return n ? nodeSignature(n, isExpanded(idx)) : 0;
    });
    QStringList totals;
    for (int c : {CCpu, CMem, CDisk, CNet, CGpu})
        totals << gm->headerTotal(c);
    if (totals != shownTotals) {                   // the header only when its numbers changed
        shownTotals = totals;
        heatHeader->viewport()->update();
    }
}

void ProcView::mousePressEvent(QMouseEvent *e)
{
    const QModelIndex idx = indexAt(e->pos());
    const Node *n = gm->node(idx);
    if (n && n->expandable && e->button() == Qt::LeftButton) {
        const QModelIndex first = idx.siblingAtColumn(0);
        QRect cell = visualRect(first);
        if (ProcDelegate::chevronRect(cell, ProcDelegate::depthOf(n)).contains(e->pos())) {
            setCurrentIndex(first);
            setNodeExpanded(first, !nodeExpanded(first));
            return;
        }
    }
    OpaqueTree::mousePressEvent(e);
}
void ProcView::mouseDoubleClickEvent(QMouseEvent *e)
{
    const QModelIndex idx = indexAt(e->pos()).siblingAtColumn(0);
    const Node *n = gm->node(idx);
    if (n && n->expandable && e->button() == Qt::LeftButton) {
        setNodeExpanded(idx, !nodeExpanded(idx));
        return;
    }
    OpaqueTree::mouseDoubleClickEvent(e);
}

void ProcView::saveColumns(const QString &key) const
{
    U::cfg().set(key + QStringLiteral("/header"), heatHeader->saveState().toBase64());
    U::cfg().set(key + QStringLiteral("/sortColumn"), gm->sortColumn);
    U::cfg().set(key + QStringLiteral("/sortOrder"), int(gm->sortOrder));
}
void ProcView::restoreColumns(const QString &key, const QVector<int> &hiddenByDefault)
{
    const QByteArray state = QByteArray::fromBase64(U::cfg().value(key + QStringLiteral("/header")).toByteArray());
    if (state.isEmpty() || !heatHeader->restoreState(state)) {
        for (int c : hiddenByDefault)
            heatHeader->hideSection(c);
    }
    heatHeader->setSectionsClickable(true);
    fitName();
    gm->sortColumn = U::cfg().num(key + QStringLiteral("/sortColumn"), CName);
    gm->sortOrder = Qt::SortOrder(U::cfg().num(key + QStringLiteral("/sortOrder"), 0));
}
