#include "tabs.h"
#include "theme.h"
#include "util.h"
#include <QClipboard>
#include <QGuiApplication>
#include <QJsonArray>
#include <csignal>

ProcessesTab::ProcessesTab(Core &c) : Tab(c)
{
    model = new GroupModel(c, GroupModel::ByType, this);
    model->groupByType = U::cfg().flag(QStringLiteral("processes/groupByType"), true);
    view = new ProcView(model, c, this);
    view->setObjectName(QStringLiteral("processesView"));
    view->restoreColumns(QStringLiteral("processes"), {CType, CPid, CProcName, CCmd});
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->addWidget(view);
    connect(view, &QWidget::customContextMenuRequested, this, &ProcessesTab::contextMenu);
    view->heatHeader->setContextMenuPolicy(Qt::CustomContextMenu);
    connect(view->heatHeader, &QWidget::customContextMenuRequested, this, &ProcessesTab::headerMenu);
    connect(view->selectionModel(), &QItemSelectionModel::currentChanged, this, [this] { emit stateChanged(); });
    auto *del = new QShortcut(QKeySequence::Delete, view, nullptr, nullptr, Qt::WidgetShortcut);
    connect(del, &QShortcut::activated, this, [this] { action(); });
}

void ProcessesTab::refresh()
{
    model->refresh();
    view->afterRefresh();
    emit stateChanged();
}
void ProcessesTab::setFilter(const QString &t)
{
    model->setFilter(t);
    view->afterRefresh();
    if (!t.trimmed().isEmpty())
        view->expandToDepth(0);
}
void ProcessesTab::saveState()
{
    view->saveColumns(QStringLiteral("processes"));
    U::cfg().set(QStringLiteral("processes/groupByType"), model->groupByType);
}

QString ProcessesTab::actionLabel() const
{
    const Node *n = view->currentNode();
    return n && n->type != NWin && n->clone >= 0 && n->section == SecWindows ? QStringLiteral("Restart") : QStringLiteral("End task");
}
bool ProcessesTab::actionEnabled() const
{
    const Node *n = view->currentNode();
    return n && (n->type == NGroup || n->type == NProc || n->type == NWin) && !n->kernel;
}
void ProcessesTab::action()
{
    const Node *n = view->currentNode();
    if (!n || !actionEnabled())
        return;
    if (actionLabel() == QLatin1String("Restart"))
        Act::restartClone(window(), core, n->clone);
    else
        endNode(n);
}

void ProcessesTab::endNode(const Node *n)
{
    if (!n || n->kernel)
        return;
    if (n->type == NWin) {                       // a window row: close that window, like its X button
        core.x.closeWindow(n->win);
        QTimer::singleShot(400, &core, &Core::refreshNow);
        return;
    }
    Act::EndRequest req;
    req.targets = model->targets(n);
    req.title = n->name;
    req.critical = n->critical || n->sessionPart;
    req.hasSelf = n->hasSelf;
    req.partial = n->partial;
    if (n->type == NGroup) {
        req.group = req.targets.size() > 1;
        if (n->section == SecApps && !n->partial)
            req.windows = n->winIds;
        // New same-named processes are swept ONLY for bomb-shaped groups (>= 20 members,
        // or > 50 for interpreters) and even then strictly matched by exe + cgroup + start time.
        const bool bombShaped = req.targets.size() >= 20;
        if (req.group && bombShaped) {
            for (const Ctl::Target &t : std::as_const(req.targets))
                if (!Apps::isInterpreter(t.name) || req.targets.size() > 50)
                    req.sweepNames.insert(t.name);
        }
    }
    Act::endTask(window(), core, req);
}

void ProcessesTab::contextMenu(const QPoint &pos)
{
    const QModelIndex idx = view->indexAt(pos).siblingAtColumn(0);
    const Node *n = model->node(idx);
    if (!n || n->type == NSection || n->type == NSpacer)
        return;
    view->setCurrentIndex(idx);
    // The menu runs its own event loop while snapshots keep arriving, and the node may be
    // gone when it returns: keep what the actions need by value.
    const QString key = n->key;
    QMenu menu(this);
    menu.setObjectName(QStringLiteral("contextMenu"));
    QAction *expand = nullptr, *switchAct = nullptr, *front = nullptr, *minimize = nullptr, *maximize = nullptr, *end = nullptr,
            *restart = nullptr, *details = nullptr, *location = nullptr, *copyPath = nullptr, *online = nullptr, *props = nullptr, *suspend = nullptr;
    QMenu *prio = nullptr;
    if (n->expandable)
        expand = menu.addAction(view->nodeExpanded(idx) ? QStringLiteral("Collapse") : QStringLiteral("Expand"));
    if (n->type == NWin || (n->type == NGroup && n->win))
        switchAct = menu.addAction(QStringLiteral("Switch to"));
    if (n->type == NWin) {
        front = menu.addAction(QStringLiteral("Bring to front"));
        minimize = menu.addAction(QStringLiteral("Minimize"));
        maximize = menu.addAction(QStringLiteral("Maximize"));
    }
    end = menu.addAction(QStringLiteral("End task"));
    end->setEnabled(!n->kernel);
    if (n->type != NWin) {
        if (n->clone >= 0)
            restart = menu.addAction(QStringLiteral("Restart"));
        if (!n->kernel)
            suspend = menu.addAction(n->suspended ? QStringLiteral("Resume") : QStringLiteral("Suspend"));
        const int initPid = n->pid > 0 ? n->pid : (model->targets(n).isEmpty() ? 0 : model->targets(n).first().pid);
        const ProcRec *initLead = core.snap ? core.snap->find(initPid) : nullptr;
        menu.addSeparator();
        prio = menu.addMenu(QStringLiteral("Set priority"));
        const QList<QPair<QString, int>> levels = {
            {QStringLiteral("Realtime"), -20}, {QStringLiteral("High"), -10},
            {QStringLiteral("Above normal"), -5}, {QStringLiteral("Normal"), 0},
            {QStringLiteral("Below normal"), 5}, {QStringLiteral("Low"), 19},
        };
        const QString curPrio = initLead ? Ctl::priorityName(initLead->nice) : QString();
        for (const auto &l : levels) {
            QAction *a = prio->addAction(l.first);
            a->setCheckable(true);
            a->setChecked(curPrio == l.first);
            a->setData(l.second + 1000);
        }
        prio->setEnabled(!n->kernel);
        menu.addSeparator();
        details = menu.addAction(QStringLiteral("Go to details"));
        location = menu.addAction(QStringLiteral("Open file location"));
        copyPath = menu.addAction(QStringLiteral("Copy path/command"));
        online = menu.addAction(QStringLiteral("Search online"));
        props = menu.addAction(QStringLiteral("Properties"));
        for (QAction *a : {details, location, copyPath, props})
            a->setEnabled(!n->kernel);
    }
    const QAction *chosen = menu.exec(view->viewport()->mapToGlobal(pos));
    n = model->find(key);
    if (!chosen || !n)
        return;
    const int leadPid = n->pid > 0 ? n->pid : (model->targets(n).isEmpty() ? 0 : model->targets(n).first().pid);
    const ProcRec *lead = core.snap ? core.snap->find(leadPid) : nullptr;
    if (chosen == expand)
        view->setNodeExpanded(model->indexOf(const_cast<Node *>(n)), !view->nodeExpanded(model->indexOf(const_cast<Node *>(n))));
    else if (chosen == switchAct)
        emit switchTo(n->win);                // (Options > Minimize on use applies to Switch to only)
    else if (chosen == front)
        core.x.activate(n->win);
    else if (chosen == minimize)
        core.x.minimize(n->win);
    else if (chosen == maximize)
        core.x.toggleMaximize(n->win, true);
    else if (chosen == end)
        endNode(n);
    else if (chosen == restart)
        Act::restartClone(window(), core, n->clone);
    else if (chosen == suspend)
        Act::sendSignal(window(), core, model->targets(n), n->suspended ? SIGCONT : SIGSTOP, n->name);
    else if (prio && chosen->parent() == prio) {
        Act::setPriority(window(), model->targets(n), n->name, chosen->data().toInt() - 1000);
        core.refreshNow();
    } else if (chosen == details && leadPid)
        emit goToDetails(leadPid);
    else if (chosen == location)
        Act::openFileLocation(window(), lead ? lead->exe : QString());
    else if (chosen == copyPath && lead) {
        const QString text = !lead->cmd.isEmpty() ? lead->cmd : lead->exe;
        if (!text.isEmpty())
            QGuiApplication::clipboard()->setText(text);
    } else if (chosen == online)
        Act::searchOnline(n->name.section(QStringLiteral(" ("), 0, 0), n->procName);
    else if (chosen == props && leadPid)
        Act::showProperties(window(), core, leadPid);
}

void ProcessesTab::headerMenu(const QPoint &pos)
{
    QMenu menu(this);
    for (int c = CType; c < CColCount; ++c) {
        QAction *a = menu.addAction(model->headerData(c, Qt::Horizontal, Qt::DisplayRole).toString());
        a->setCheckable(true);
        a->setChecked(!view->heatHeader->isSectionHidden(c));
        connect(a, &QAction::toggled, this, [this, c](bool on) {
            view->heatHeader->setSectionHidden(c, !on);
            view->fitName();
        });
    }
    menu.exec(view->heatHeader->mapToGlobal(pos));
}

static QJsonObject nodeJson(const GroupModel *m, const QTreeView *v, const Node *n, bool deep)
{
    QJsonObject o;
    static const char *types[] = {"section", "spacer", "user", "group", "process", "window"};
    o["type"] = types[n->type];
    o["key"] = n->key;
    o["name"] = n->name;
    o["pid"] = n->pid;
    o["cpu"] = n->cpu;
    o["memKb"] = n->memKb;
    o["section"] = n->section;
    o["status"] = n->status;
    o["clone"] = n->clone;
    o["count"] = n->count;
    o["procName"] = n->procName;
    o["gpu"] = n->gpu;
    o["gpuEngine"] = GroupModel::engineName(n->engine);
    o["power"] = n->power;
    o["trend"] = n->trend;
    o["expanded"] = n->type == NGroup ? n->open : v->isExpanded(m->indexOf(const_cast<Node *>(n)));
    if (deep || n->type == NSection || n->type == NUser) {
        QJsonArray kids;
        for (const Node *k : n->kids)
            kids.append(nodeJson(m, v, k, n->type != NSection && n->type != NUser ? deep : v->isExpanded(m->indexOf(const_cast<Node *>(k))) || deep));
        o["children"] = kids;
    }
    return o;
}

QJsonObject treeDump(const GroupModel *m, const ProcView *v)
{
    QJsonObject o;
    QJsonArray rows;
    for (int i = 0; i < m->rowCount(); ++i)
        rows.append(nodeJson(m, v, m->node(m->index(i, 0)), false));
    o["rows"] = rows;
    const Node *cur = v->currentNode();
    o["current"] = cur ? cur->key : QString();
    QJsonArray cols;
    for (int c = 0; c < CColCount; ++c)
        if (!v->heatHeader->isSectionHidden(c))
            cols.append(m->headerData(c, Qt::Horizontal, Qt::DisplayRole).toString());
    o["columns"] = cols;
    QJsonObject totals;
    for (int c : {CCpu, CMem, CDisk, CNet, CGpu})
        totals[m->headerData(c, Qt::Horizontal, Qt::DisplayRole).toString()] = m->headerTotal(c);
    o["totals"] = totals;
    o["trendKeys"] = QJsonArray::fromStringList(m->trendKeys());
    return o;
}

QJsonObject ProcessesTab::dump() const
{
    QJsonObject o = treeDump(model, view);
    o["filter"] = model->filter();
    return o;
}

bool ProcessesTab::testCommand(const QString &cmd, const QStringList &args)
{
    Node *n = model->find(args.value(0));
    if (cmd == QLatin1String("select") && n) {
        view->setCurrentIndex(model->indexOf(n));
        return true;
    }
    if (cmd == QLatin1String("expand") && n) {
        view->setNodeExpanded(model->indexOf(n), args.value(1) != QLatin1String("0"));
        return true;
    }
    if (cmd == QLatin1String("end") && n) {
        view->setCurrentIndex(model->indexOf(n));
        QTimer::singleShot(0, this, [this, key = n->key] { endNode(model->find(key)); });
        return true;
    }
    if (cmd == QLatin1String("restart") && n && n->clone >= 0) {
        QTimer::singleShot(0, this, [this, clone = n->clone] { Act::restartClone(window(), core, clone); });
        return true;
    }
    if (cmd == QLatin1String("sort")) {
        model->sort(args.value(0).toInt(), args.value(1) == QLatin1String("desc") ? Qt::DescendingOrder : Qt::AscendingOrder);
        view->afterRefresh();
        return true;
    }
    if (cmd == QLatin1String("groupbytype")) {
        model->groupByType = args.value(0) != QLatin1String("0");
        refresh();
        return true;
    }
    return false;
}
