// App history, Startup, Users and Services tabs.
#include "history.h"
#include "tabs.h"
#include "theme.h"
#include "util.h"
#include <QDBusError>
#include <QDBusMessage>
#include <QDBusPendingCallWatcher>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPointer>

static QTreeWidget *makeTree(QWidget *parent, const QStringList &headers, const QString &name)
{
    auto *t = new QTreeWidget(parent);
    t->setObjectName(name);
    t->setHeaderLabels(headers);
    t->setRootIsDecorated(false);
    t->setUniformRowHeights(true);
    t->setAllColumnsShowFocus(true);
    t->setSelectionBehavior(QAbstractItemView::SelectRows);
    t->setSortingEnabled(true);
    t->setContextMenuPolicy(Qt::CustomContextMenu);
    t->setIconSize(QSize(Theme::P(16), Theme::P(16)));
    auto *header = new HeatHeader(t);
    t->setHeader(header);
    header->setSortIndicatorShown(true);
    header->setDefaultAlignment(Qt::AlignLeft | Qt::AlignVCenter);
    header->setStretchLastSection(true);
    return t;
}

// Sorts numerically on the value kept in Qt::UserRole where there is one.
class NumItem : public QTreeWidgetItem {
public:
    using QTreeWidgetItem::QTreeWidgetItem;
    bool operator<(const QTreeWidgetItem &o) const override
    {
        const int c = treeWidget() ? treeWidget()->sortColumn() : 0;
        const QVariant a = data(c, Qt::UserRole), b = o.data(c, Qt::UserRole);
        if (a.isValid() && b.isValid())
            return a.toDouble() < b.toDouble();
        return text(c).compare(o.text(c), Qt::CaseInsensitive) < 0;
    }
};

// ================================================================ App history
HistoryTab::HistoryTab(Core &c) : Tab(c)
{
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->setSpacing(0);
    auto *top = new QWidget;
    auto *tl = new QVBoxLayout(top);
    tl->setContentsMargins(Theme::P(12), Theme::P(8), Theme::P(12), Theme::P(8));
    since = new QLabel;
    auto *del = deleteLink = new QLabel;
    themeChanged();
    del->setObjectName(QStringLiteral("deleteHistory"));
    tl->addWidget(since);
    tl->addWidget(del);
    lay->addWidget(top);
    tree = makeTree(this, {QStringLiteral("Name"), QStringLiteral("CPU time"), QStringLiteral("Network"), QStringLiteral("GPU time"), QStringLiteral("Last used")}, QStringLiteral("historyView"));
    tree->header()->resizeSection(0, Theme::P(300));
    for (int c = 1; c < 5; ++c)
        tree->header()->resizeSection(c, Theme::P(130));
    tree->sortByColumn(1, Qt::DescendingOrder);
    lay->addWidget(tree, 1);
    connect(del, &QLabel::linkActivated, this, &HistoryTab::deleteHistory);
}

void HistoryTab::themeChanged()
{
    // rich text keeps the colour it was laid out with
    deleteLink->setText(QStringLiteral("<a href='#' style='color:%1;text-decoration:none;'>Delete usage history</a>").arg(Theme::Link.name()));
    shownRevision = ~0u;                            // rows are filled again with the new mode's icons
}

void HistoryTab::deleteHistory()
{
    {
        if (!Act::ask(window(), QStringLiteral("confirmHistory"), QStringLiteral("Task Manager"), QStringLiteral("Delete the usage history?"),
                      QStringLiteral("The CPU time, network and GPU totals of every app start again from zero."), QStringLiteral("Delete"), QStringLiteral("Cancel")))
            return;
        core.history->clear();
        shownRevision = ~0u;
        refresh();
    }
}

void HistoryTab::refresh()
{
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    if (shownRevision == core.history->revision || (now - lastFill < 4000 && shownRevision != ~0u))
        return;
    shownRevision = core.history->revision;
    lastFill = now;
    since->setText(QStringLiteral("Resource usage since %1 for the current user account and the system.").arg(U::dateText(core.history->since)));
    const QString keep = tree->currentItem() ? tree->currentItem()->data(0, Qt::UserRole + 1).toString() : QString();
    tree->setUpdatesEnabled(false);
    tree->setSortingEnabled(false);
    tree->clear();
    core.apps.beginIconFrame();
    const auto &map = core.history->entries();
    QList<QTreeWidgetItem *> items;
    for (auto it = map.constBegin(); it != map.constEnd(); ++it) {
        if (it->cpuSec < 0.5 && it->netBytes < 1024 && it->gpuSec < 0.5)
            continue;
        auto *item = new NumItem;
        item->setText(0, it->name);
        item->setIcon(0, QIcon(core.apps.icon(it->icon, Theme::P(16), 1)));
        item->setData(0, Qt::UserRole + 1, it.key());
        item->setText(1, U::fmtCpuTime(it->cpuSec));
        item->setData(1, Qt::UserRole, it->cpuSec);
        item->setText(2, it->netBytes >= 1024 ? U::fmtBytes(it->netBytes) : QStringLiteral("0 MB"));
        item->setData(2, Qt::UserRole, it->netBytes);
        item->setText(3, U::fmtCpuTime(it->gpuSec));
        item->setData(3, Qt::UserRole, it->gpuSec);
        item->setText(4, it->lastSeen ? U::dateText(QDateTime::fromSecsSinceEpoch(it->lastSeen)) : QString());
        item->setData(4, Qt::UserRole, double(it->lastSeen));
        for (int c = 1; c <= 3; ++c)
            item->setTextAlignment(c, Qt::AlignRight | Qt::AlignVCenter);
        items << item;
    }
    tree->addTopLevelItems(items);
    tree->setSortingEnabled(true);
    if (!keep.isEmpty())
        for (QTreeWidgetItem *i : std::as_const(items))
            if (i->data(0, Qt::UserRole + 1).toString() == keep)
                tree->setCurrentItem(i);
    tree->setUpdatesEnabled(true);
}

QJsonObject HistoryTab::dump() const
{
    QJsonObject o;
    o["since"] = since->text();
    QJsonArray rows;
    for (int i = 0; i < tree->topLevelItemCount(); ++i) {
        const QTreeWidgetItem *it = tree->topLevelItem(i);
        QJsonObject r;
        r["name"] = it->text(0);
        r["key"] = it->data(0, Qt::UserRole + 1).toString();
        r["cpuSec"] = it->data(1, Qt::UserRole).toDouble();
        r["netBytes"] = it->data(2, Qt::UserRole).toDouble();
        r["gpuSec"] = it->data(3, Qt::UserRole).toDouble();
        rows.append(r);
    }
    o["rows"] = rows;
    return o;
}
bool HistoryTab::testCommand(const QString &cmd, const QStringList &)
{
    if (cmd == QLatin1String("reload")) {
        shownRevision = ~0u;
        lastFill = 0;
        refresh();
        return true;
    }
    if (cmd == QLatin1String("save")) {
        core.history->save();
        return true;
    }
    if (cmd == QLatin1String("delete")) {
        QTimer::singleShot(0, this, &HistoryTab::deleteHistory);
        return true;
    }
    return false;
}

// ================================================================ Startup
StartupTab::StartupTab(Core &c) : Tab(c)
{
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->setSpacing(0);
    bios = new QLabel;
    bios->setAlignment(Qt::AlignRight);
    bios->setContentsMargins(Theme::P(12), Theme::P(6), Theme::P(12), Theme::P(6));
    lay->addWidget(bios);
    tree = makeTree(this, {QStringLiteral("Name"), QStringLiteral("Publisher"), QStringLiteral("Status"), QStringLiteral("Startup impact"),
                           QStringLiteral("CPU at startup"), QStringLiteral("Running now"), QStringLiteral("Group")}, QStringLiteral("startupView"));
    tree->header()->resizeSection(0, Theme::P(300));
    tree->header()->resizeSection(1, Theme::P(190));
    for (int c = 2; c < 7; ++c)
        tree->header()->resizeSection(c, Theme::P(c == 3 ? 130 : 110));
    tree->sortByColumn(0, Qt::AscendingOrder);
    lay->addWidget(tree, 1);
    connect(tree, &QTreeWidget::currentItemChanged, this, [this] { emit stateChanged(); });
    connect(tree, &QWidget::customContextMenuRequested, this, &StartupTab::contextMenu);
}

void StartupTab::shown()
{
    if (!loaded)
        load();
}

void StartupTab::themeChanged()
{
    if (loaded && Theme::light() != shownLight)
        load();
}

void StartupTab::load()
{
    if (loader)
        return;
    ++loads;
    shownLight = Theme::light();
    loader = new QProcess(this);
    Ctl::configureChild(*loader);
    QPointer<StartupTab> self(this);
    connect(loader, &QProcess::finished, this, [self](int code, QProcess::ExitStatus) {
        if (!self || !self->loader)
            return;
        const QByteArray out = self->loader->readAllStandardOutput();
        const QByteArray err = self->loader->readAllStandardError();
        self->loader->deleteLater();
        self->loader = nullptr;
        if (code == 0)
            self->fill(out);
        else
            self->bios->setText(QStringLiteral("The list of startup items could not be read (NFUA Startup): %1").arg(QString::fromUtf8(err).trimmed().right(200)));
        self->loaded = true;
        emit self->stateChanged();
    });
    connect(loader, &QProcess::errorOccurred, this, [self](QProcess::ProcessError e) {
        if (e != QProcess::FailedToStart || !self || !self->loader)
            return;
        self->loader->deleteLater();
        self->loader = nullptr;
        self->bios->setText(QStringLiteral("python3 is needed to read the startup items."));
        emit self->stateChanged();
    });
    loader->start(QStringLiteral("python3"), {Apps::bridgePath(), QStringLiteral("startup")});
}

void StartupTab::fill(const QByteArray &json)
{
    const QJsonObject root = QJsonDocument::fromJson(json).object();
    const double fw = root.value("bios_sec").toDouble(-1);
    QString head = fw >= 0 ? QStringLiteral("Last BIOS time: %1 seconds").arg(U::num(fw, 1)) : QString();
    if (!root.value("measured").toString().isEmpty())
        head += QStringLiteral("    Startup impact measured at the login of %1").arg(root.value("measured").toString());
    bios->setText(head);
    const QString keep = tree->currentItem() ? tree->currentItem()->data(0, Qt::UserRole + 1).toString() : QString();
    tree->setSortingEnabled(false);
    tree->clear();
    core.apps.beginIconFrame();
    for (const QJsonValue &v : root.value("items").toArray()) {
        const QJsonObject o = v.toObject();
        auto *item = new NumItem(tree);
        item->setText(0, o.value("name").toString());
        item->setIcon(0, QIcon(Theme::genericIcon(o.value("kind").toString().contains(QLatin1String("unit")) ? 1 : 0, Theme::P(16), 1)));
        item->setData(0, Qt::UserRole + 1, o.value("id").toString());
        item->setData(0, Qt::UserRole + 2, o.value("confirm").toString());
        item->setData(0, Qt::UserRole + 3, o.value("enabled").toBool());
        item->setData(0, Qt::UserRole + 4, o.value("off_means").toString());
        item->setToolTip(0, o.value("desc").toString());
        item->setText(1, o.value("owner").toString());
        item->setText(2, o.value("enabled").toBool() ? QStringLiteral("Enabled") : QStringLiteral("Disabled"));
        const QString impact = o.value("impact").toString();
        item->setText(3, impact);
        static const QHash<QString, int> order = {{"None", 0}, {"Not measured", 1}, {"Low", 2}, {"Medium", 3}, {"High", 4}};
        item->setData(3, Qt::UserRole, order.value(impact, 0));
        const double ms = o.value("cpu_ms").toDouble(-1);
        item->setText(4, ms >= 0 ? QStringLiteral("%1 ms").arg(qRound(ms)) : QString());
        item->setData(4, Qt::UserRole, ms);
        item->setTextAlignment(4, Qt::AlignRight | Qt::AlignVCenter);
        item->setText(5, o.value("running").toBool() ? QStringLiteral("Yes") : QStringLiteral("No"));
        item->setText(6, o.value("group").toString());
        if (!o.value("enabled").toBool())
            for (int c = 0; c < 7; ++c)
                item->setForeground(c, Theme::Grey);
        if (o.value("id").toString() == keep)
            tree->setCurrentItem(item);
    }
    tree->setSortingEnabled(true);
}

QString StartupTab::actionLabel() const
{
    const QTreeWidgetItem *it = tree->currentItem();
    return it && !it->data(0, Qt::UserRole + 3).toBool() ? QStringLiteral("Enable") : QStringLiteral("Disable");
}
bool StartupTab::actionEnabled() const { return tree->currentItem() != nullptr && !loader && pendingToggles == 0 && !askingToggle; }

void StartupTab::action()
{
    const QTreeWidgetItem *it = tree->currentItem();
    if (!it || pendingToggles > 0 || askingToggle)
        return;
    const QString name = it->text(0);
    const QString id = it->data(0, Qt::UserRole + 1).toString();
    const bool enable = !it->data(0, Qt::UserRole + 3).toBool();
    const QString confirm = it->data(0, Qt::UserRole + 2).toString();
    QPointer<StartupTab> self(this);
    if (!enable && !confirm.isEmpty()) {
        askingToggle = true;
        emit stateChanged();
        const int ok = Act::ask(window(), QStringLiteral("confirmStartup"), QStringLiteral("Task Manager"), QStringLiteral("Disable \"%1\" at startup?").arg(name),
                                confirm, QStringLiteral("Disable"), QStringLiteral("Cancel"), true);
        if (!self)
            return;
        askingToggle = false;
        if (!ok) {
            emit stateChanged();
            return;
        }
    }
    auto *p = new QProcess(this);
    Ctl::configureChild(*p);
    ++pendingToggles;
    emit stateChanged();
    connect(p, &QProcess::finished, this, [self, p, name](int code, QProcess::ExitStatus) {
        const QString err = QString::fromUtf8(p->readAllStandardError()).trimmed();
        p->deleteLater();
        if (!self)
            return;
        if (self->pendingToggles > 0)
            --self->pendingToggles;
        self->loaded = false;
        self->load();
        emit self->stateChanged();
        if (code != 0)
            QMessageBox::warning(self->window(), QStringLiteral("Startup"), QStringLiteral("\"%1\" could not be changed.\n\n%2").arg(name, err.right(500)));
    });
    connect(p, &QProcess::errorOccurred, this, [self, p, name](QProcess::ProcessError e) {
        if (e != QProcess::FailedToStart)
            return;
        p->deleteLater();
        if (!self)
            return;
        if (self->pendingToggles > 0)
            --self->pendingToggles;
        self->loaded = false;
        self->load();
        emit self->stateChanged();
        QMessageBox::warning(self->window(), QStringLiteral("Startup"), QStringLiteral("\"%1\" could not be changed.\n\npython3 could not be started.").arg(name));
    });
    p->start(QStringLiteral("python3"), {Apps::bridgePath(), QStringLiteral("set"), id, enable ? QStringLiteral("on") : QStringLiteral("off")});
}

void StartupTab::contextMenu(const QPoint &pos)
{
    QTreeWidgetItem *it = tree->itemAt(pos);
    if (!it)
        return;
    tree->setCurrentItem(it);
    QMenu menu(this);
    QAction *toggle = menu.addAction(actionLabel());
    toggle->setEnabled(actionEnabled());
    QAction *tuner = menu.addAction(QStringLiteral("Open NFUA Startup"));
    QAction *online = menu.addAction(QStringLiteral("Search online"));
    QAction *what = menu.addAction(QStringLiteral("What does disabling it mean?"));
    what->setEnabled(!it->data(0, Qt::UserRole + 4).toString().isEmpty());
    const QString name = it->text(0), means = it->data(0, Qt::UserRole + 4).toString();
    const QAction *a = menu.exec(tree->viewport()->mapToGlobal(pos));
    if (a == toggle)
        action();
    else if (a == tuner)
        Ctl::startDetached(U::command({QStringLiteral("nfua-startup"), QStringLiteral("autorunstuner")}), {});
    else if (a == online)
        Act::searchOnline(name, QString());
    else if (a == what)
        Act::info(window(), name, means);
}

QJsonObject StartupTab::dump() const
{
    QJsonObject o;
    o["loaded"] = loaded;
    o["loads"] = loads;
    o["head"] = bios->text();
    QJsonArray rows;
    for (int i = 0; i < tree->topLevelItemCount(); ++i) {
        const QTreeWidgetItem *it = tree->topLevelItem(i);
        QJsonObject r;
        r["id"] = it->data(0, Qt::UserRole + 1).toString();
        r["name"] = it->text(0);
        r["publisher"] = it->text(1);
        r["status"] = it->text(2);
        r["impact"] = it->text(3);
        rows.append(r);
    }
    o["rows"] = rows;
    const QTreeWidgetItem *cur = tree->currentItem();
    o["current"] = cur ? cur->data(0, Qt::UserRole + 1).toString() : QString();
    return o;
}
bool StartupTab::testCommand(const QString &cmd, const QStringList &args)
{
    if (cmd == QLatin1String("select")) {
        for (int i = 0; i < tree->topLevelItemCount(); ++i)
            if (tree->topLevelItem(i)->data(0, Qt::UserRole + 1).toString() == args.value(0)) {
                tree->setCurrentItem(tree->topLevelItem(i));
                return true;
            }
        return false;
    }
    if (cmd == QLatin1String("reload")) {
        loaded = false;
        load();
        return true;
    }
    return false;
}

// ================================================================ Users
UsersTab::UsersTab(Core &c) : Tab(c)
{
    model = new GroupModel(c, GroupModel::ByUser, this);
    view = new ProcView(model, c, this);
    view->setObjectName(QStringLiteral("usersView"));
    view->restoreColumns(QStringLiteral("users"), {CType, CPid, CProcName, CCmd, CPower, CTrend});
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->addWidget(view);
    connect(view, &QWidget::customContextMenuRequested, this, &UsersTab::contextMenu);
    connect(view->selectionModel(), &QItemSelectionModel::currentChanged, this, [this] { emit stateChanged(); });
    // Until logind answers: at least the user running Task Manager.
    model->users = {{::getuid(), U::userName(::getuid()), QString(), QStringLiteral("Active"), QString(), QString()}};
}

void UsersTab::loadSessions()
{
    sessionsAt = QDateTime::currentMSecsSinceEpoch();
    auto *p = new QProcess(this);
    Ctl::configureChild(*p);
    connect(p, &QProcess::finished, this, [this, p](int code, QProcess::ExitStatus) {
        const QByteArray out = p->readAllStandardOutput();
        p->deleteLater();
        if (code != 0)
            return;
        QVector<GroupModel::UserInfo> users;
        for (const QJsonValue &v : QJsonDocument::fromJson(out).array()) {
            const QJsonObject o = v.toObject();
            const QString cls = o.value("class").toString();
            if (!cls.isEmpty() && cls != QLatin1String("user"))
                continue;                          // greeter, manager, background sessions
            GroupModel::UserInfo u;
            u.uid = uint(o.value("uid").toInt());
            u.name = o.value("user").toString();
            u.session = o.value("session").toString();
            const QString tty = o.value("tty").toString(), seat = o.value("seat").toString();
            u.type = !seat.isEmpty() && tty.isEmpty() ? QStringLiteral("Console") : !seat.isEmpty() ? QStringLiteral("Console (%1)").arg(tty) : QStringLiteral("Remote (%1)").arg(tty);
            u.state = o.value("state").toString() == QLatin1String("closing") ? QStringLiteral("Signing out") : o.contains("idle") && o.value("idle").toBool() ? QStringLiteral("Idle") : QStringLiteral("Active");
            bool have = false;
            for (GroupModel::UserInfo &e : users)
                if (e.uid == u.uid) {
                    have = true;
                    if (!e.type.contains(u.type))
                        e.type += QStringLiteral(", ") + u.type;
                }
            if (!have)
                users << u;
        }
        if (users.isEmpty())
            return;
        model->users = users;
        refresh();
    });
    connect(p, &QProcess::errorOccurred, this, [p](QProcess::ProcessError e) {
        if (e == QProcess::FailedToStart)
            p->deleteLater();
    });
    p->start(QStringLiteral("loginctl"), {QStringLiteral("list-sessions"), QStringLiteral("--output=json"), QStringLiteral("--no-pager")});
}

void UsersTab::shown()
{
    loadSessions();
    refresh();
    view->expandToDepth(0);
}
void UsersTab::refresh()
{
    if (QDateTime::currentMSecsSinceEpoch() - sessionsAt > 30000)
        loadSessions();
    const bool firstFill = model->rowCount() == 0;
    model->refresh();
    view->afterRefresh();
    if (firstFill)
        view->expandToDepth(0);
    emit stateChanged();
}
void UsersTab::saveState() { view->saveColumns(QStringLiteral("users")); }

bool UsersTab::actionEnabled() const
{
    const Node *n = view->currentNode();
    return n && n->type == NUser && n->uid == ::getuid();
}
void UsersTab::action()
{
    if (!actionEnabled())
        return;
    if (!Act::ask(window(), QStringLiteral("confirmSignOut"), QStringLiteral("Task Manager"), QStringLiteral("Sign out of this session?"),
                  QStringLiteral("All programs of %1 will be closed. Unsaved work will be lost.").arg(U::userName(::getuid())),
                  QStringLiteral("Sign out"), QStringLiteral("Cancel"), true))
        return;
    Ctl::startDetached(QStringLiteral("xfce4-session-logout"), {QStringLiteral("--logout")});
}

void UsersTab::contextMenu(const QPoint &pos)
{
    const QModelIndex idx = view->indexAt(pos).siblingAtColumn(0);
    const Node *n = model->node(idx);
    if (!n)
        return;
    view->setCurrentIndex(idx);
    const QString key = n->key;
    QMenu menu(this);
    QAction *expand = n->expandable ? menu.addAction(view->nodeExpanded(idx) ? QStringLiteral("Collapse") : QStringLiteral("Expand")) : nullptr;
    QAction *signOut = nullptr, *end = nullptr, *details = nullptr, *props = nullptr;
    if (n->type == NUser) {
        signOut = menu.addAction(QStringLiteral("Sign out"));
        signOut->setEnabled(n->uid == ::getuid());
    } else if (n->type == NGroup || n->type == NProc) {
        end = menu.addAction(QStringLiteral("End task"));
        details = menu.addAction(QStringLiteral("Go to details"));
        props = menu.addAction(QStringLiteral("Properties"));
    }
    const QAction *a = menu.exec(view->viewport()->mapToGlobal(pos));
    n = model->find(key);
    if (!a || !n)
        return;
    const QVector<Ctl::Target> targets = model->targets(n);
    const int pid = n->pid > 0 ? n->pid : (targets.isEmpty() ? 0 : targets.first().pid);
    if (a == expand)
        view->setNodeExpanded(model->indexOf(const_cast<Node *>(n)), !view->nodeExpanded(model->indexOf(const_cast<Node *>(n))));
    else if (a == signOut)
        action();
    else if (a == end) {
        Act::EndRequest req;
        req.targets = targets;
        req.title = n->name;
        req.critical = n->critical || n->sessionPart;
        req.hasSelf = n->hasSelf;
        req.group = targets.size() > 1;
        Act::endTask(window(), core, req);
    } else if (a == details && pid)
        emit goToDetails(pid);
    else if (a == props && pid)
        Act::showProperties(window(), core, pid);
}

QJsonObject treeDump(const GroupModel *m, const ProcView *v);
QJsonObject UsersTab::dump() const { return treeDump(model, view); }

// ================================================================ Services
static QString systemctlProgram() { return qEnvironmentVariable("NFUA_TASKMGR_SYSTEMCTL", QStringLiteral("systemctl")); }

ServicesTab::ServicesTab(Core &c) : Tab(c)
{
    auto *lay = new QVBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    tree = makeTree(this, {QStringLiteral("Name"), QStringLiteral("PID"), QStringLiteral("Description"), QStringLiteral("Status"),
                           QStringLiteral("Group"), QStringLiteral("Startup type")}, QStringLiteral("servicesView"));
    tree->header()->resizeSection(0, Theme::P(250));
    tree->header()->resizeSection(1, Theme::P(64));
    tree->header()->resizeSection(2, Theme::P(360));
    tree->header()->resizeSection(3, Theme::P(90));
    tree->header()->resizeSection(4, Theme::P(74));
    tree->sortByColumn(0, Qt::AscendingOrder);
    lay->addWidget(tree);
    connect(tree, &QWidget::customContextMenuRequested, this, &ServicesTab::contextMenu);
}

void ServicesTab::shown()
{
    if (QDateTime::currentMSecsSinceEpoch() - loadedAt > 2000)
        load();
}
void ServicesTab::refresh()
{
    if (QDateTime::currentMSecsSinceEpoch() - loadedAt > 10000)
        load();
}
void ServicesTab::setFilter(const QString &t)
{
    filter = t.trimmed().toLower();
    rebuild();
}

void ServicesTab::load()
{
    loadedAt = QDateTime::currentMSecsSinceEpoch();
    for (int user = 0; user < 2; ++user) {
        if (procs[user])
            continue;
        auto *p = new QProcess(this);
        Ctl::configureChild(*p);
        procs[user] = p;
        connect(p, &QProcess::finished, this, [this, p, user](int, QProcess::ExitStatus) {
            parse(user, p->readAllStandardOutput());
            p->deleteLater();
            procs[user] = nullptr;
            if (!procs[0] && !procs[1])
                rebuild();
        });
        connect(p, &QProcess::errorOccurred, this, [this, p, user](QProcess::ProcessError e) {
            if (e != QProcess::FailedToStart)
                return;
            p->deleteLater();
            procs[user] = nullptr;
        });
        QStringList args;
        if (user)
            args << QStringLiteral("--user");
        args << QStringLiteral("show") << QStringLiteral("--no-pager") << QStringLiteral("--all")
             << QStringLiteral("--property=Id,Description,LoadState,ActiveState,SubState,MainPID,UnitFileState") << QStringLiteral("*.service");
        p->start(systemctlProgram(), args);
    }
}

void ServicesTab::parse(bool user, const QByteArray &out)
{
    QVector<Unit> list;
    Unit u;
    u.user = user;
    auto flush = [&] {
        if (!u.name.isEmpty() && u.load != QLatin1String("not-found"))
            list << u;
        u = Unit();
        u.user = user;
    };
    for (const QByteArray &line : out.split('\n')) {
        if (line.isEmpty()) {
            flush();
            continue;
        }
        const int eq = line.indexOf('=');
        if (eq < 0)
            continue;
        const QByteArray k = line.left(eq);
        const QString v = QString::fromUtf8(line.mid(eq + 1));
        if (k == "Id") u.name = v;
        else if (k == "Description") u.desc = v;
        else if (k == "LoadState") u.load = v;
        else if (k == "ActiveState") u.active = v;
        else if (k == "SubState") u.sub = v;
        else if (k == "MainPID") u.pid = v.toInt();
        else if (k == "UnitFileState") u.fileState = v;
    }
    flush();
    units[user] = list;
}

static QString serviceStatus(const QString &active, const QString &sub)
{
    if (active == QLatin1String("active"))
        return sub == QLatin1String("exited") ? QStringLiteral("Finished") : QStringLiteral("Running");
    if (active == QLatin1String("failed"))
        return QStringLiteral("Failed");
    if (active == QLatin1String("activating"))
        return QStringLiteral("Starting");
    if (active == QLatin1String("deactivating"))
        return QStringLiteral("Stopping");
    return QStringLiteral("Stopped");
}
static QString startupType(const QString &s)
{
    if (s == QLatin1String("enabled") || s == QLatin1String("enabled-runtime"))
        return QStringLiteral("Automatic");
    if (s == QLatin1String("disabled"))
        return QStringLiteral("Disabled");
    if (s == QLatin1String("masked"))
        return QStringLiteral("Masked");
    if (s == QLatin1String("static") || s == QLatin1String("indirect") || s == QLatin1String("alias"))
        return QStringLiteral("Manual (on demand)");
    if (s == QLatin1String("generated") || s == QLatin1String("transient"))
        return QStringLiteral("Generated");
    return s;
}

void ServicesTab::rebuild()
{
    QString keep = pendingSelect;
    if (keep.isEmpty() && tree->currentItem())
        keep = tree->currentItem()->data(0, Qt::UserRole + 1).toString();
    const int scroll = tree->verticalScrollBar()->value();
    tree->setUpdatesEnabled(false);
    tree->setSortingEnabled(false);
    tree->clear();
    const QIcon gear(Theme::genericIcon(1, Theme::P(16), 1));
    QList<QTreeWidgetItem *> items;
    QTreeWidgetItem *select = nullptr;
    for (int user = 0; user < 2; ++user) {
        for (const Unit &u : std::as_const(units[user])) {
            if (!filter.isEmpty() && !u.name.toLower().contains(filter) && !u.desc.toLower().contains(filter) && QString::number(u.pid) != filter)
                continue;
            auto *item = new NumItem;
            QString name = u.name;
            name.chop(8);
            item->setText(0, name);
            item->setIcon(0, gear);
            const QString key = (user ? QStringLiteral("user:") : QStringLiteral("system:")) + u.name;
            item->setData(0, Qt::UserRole + 1, key);
            item->setText(1, u.pid > 0 ? QString::number(u.pid) : QString());
            item->setData(1, Qt::UserRole, u.pid);
            item->setText(2, u.desc);
            item->setText(3, serviceStatus(u.active, u.sub));
            item->setText(4, user ? QStringLiteral("User") : QStringLiteral("System"));
            item->setText(5, startupType(u.fileState));
            if (u.active == QLatin1String("failed"))
                item->setForeground(3, Theme::Fail);
            else if (u.active != QLatin1String("active"))
                for (int c = 0; c < 6; ++c)
                    item->setForeground(c, Theme::Grey);
            if (key == keep || (keep.indexOf(QLatin1Char(':')) < 0 && u.name == keep))
                select = item;
            items << item;
        }
    }
    tree->addTopLevelItems(items);
    tree->setSortingEnabled(true);
    if (select) {
        tree->setCurrentItem(select);
        if (!pendingSelect.isEmpty())
            tree->scrollToItem(select, QAbstractItemView::PositionAtCenter);
    }
    if (pendingSelect.isEmpty())
        tree->verticalScrollBar()->setValue(scroll);
    pendingSelect.clear();
    tree->setUpdatesEnabled(true);
}

void ServicesTab::selectUnit(const QString &unit)
{
    pendingSelect = unit;
    if (units[0].isEmpty() && units[1].isEmpty())
        load();
    else
        rebuild();
}

void ServicesTab::control(const QString &verb)
{
    const QTreeWidgetItem *it = tree->currentItem();
    if (!it)
        return;
    const QString key = it->data(0, Qt::UserRole + 1).toString();
    const bool user = key.startsWith(QLatin1String("user:"));
    const QString unit = key.section(QLatin1Char(':'), 1);
    if (verb != QLatin1String("start")) {
        static const QStringList critical = {"dbus", "lightdm", "systemd-", "user@", "NetworkManager", "polkit", "accounts-daemon", "getty@"};
        bool risky = false;
        for (const QString &c : critical)
            if (unit.startsWith(c))
                risky = true;
        QString detail = it->text(2);
        if (risky)
            detail += QStringLiteral("\n\nWarning: the desktop session or the network depends on this service. Stopping it can log you out or cut the connection.");
        const QString question = verb == QLatin1String("stop") ? QStringLiteral("Stop the service \"%1\"?").arg(unit) : QStringLiteral("Restart the service \"%1\"?").arg(unit);
        if (!Act::ask(window(), QStringLiteral("confirmService"), QStringLiteral("Task Manager"), question, detail,
                      verb == QLatin1String("stop") ? QStringLiteral("Stop") : QStringLiteral("Restart"), QStringLiteral("Cancel"), risky))
            return;
    }
    if (!user) {
        controlSystem(unit, verb);
        return;
    }
    // The user's own services: their own manager, no rights needed.
    auto *p = new QProcess(this);
    Ctl::configureChild(*p);
    connect(p, &QProcess::finished, this, [this, p, unit, verb](int code, QProcess::ExitStatus) {
        const QString err = QString::fromUtf8(p->readAllStandardError()).trimmed();
        p->deleteLater();
        if (code != 0)
            serviceFailed(unit, verb, err.right(500));
        load();
    });
    connect(p, &QProcess::errorOccurred, this, [this, p, unit, verb](QProcess::ProcessError e) {
        if (e != QProcess::FailedToStart)
            return;
        p->deleteLater();
        serviceFailed(unit, verb, QStringLiteral("systemctl could not be started."));
        load();
    });
    p->start(systemctlProgram(), {QStringLiteral("--user"), verb, unit});
}

static QString pastTense(const QString &verb)
{
    return verb == QLatin1String("stop") ? QStringLiteral("stopped") : verb == QLatin1String("start") ? QStringLiteral("started") : QStringLiteral("restarted");
}

void ServicesTab::serviceFailed(const QString &unit, const QString &verb, const QString &why)
{
    auto *box = new QMessageBox(QMessageBox::Warning, QStringLiteral("Services"),
                                QStringLiteral("The service \"%1\" could not be %2.\n\n%3").arg(unit, pastTense(verb), why),
                                QMessageBox::Close, window());
    box->setObjectName(QStringLiteral("serviceFailed"));
    box->setAttribute(Qt::WA_DeleteOnClose);
    box->show();
}

// The system manager: systemd's own D-Bus API on the system bus. The calls allow interactive
// authorization, so systemd asks polkit and polkit's agent asks the user for the password in its own
// dialog (a fresh install has a password sudo, where `sudo -n systemctl` only failed). Tests:
// $NFUA_TASKMGR_SYSTEM_BUS = the bus address of a stand-in manager; a test session without one and an
// automation session (its password dialog would come up on the user's own screen) never call the real one.
QDBusConnection ServicesTab::systemBus(QString *why)
{
    const QString marker = U::automationSessionVar();
    if (!marker.isEmpty()) {
        *why = QStringLiteral("System services are not changed from an %1 (%2 is set). Change them from your own session.").arg(U::automationLabel(), marker);
        return QDBusConnection(QString());
    }
    const QString address = qEnvironmentVariable("NFUA_TASKMGR_SYSTEM_BUS");
    if (address.isEmpty() && (qEnvironmentVariableIsSet("NFUA_TASKMGR_TEST") || qEnvironmentVariableIsSet("NFUA_TASKMGR_SYSTEMCTL"))) {
        *why = QStringLiteral("A test session does not reach the real system manager (no stand-in bus given).");
        return QDBusConnection(QString());
    }
    QDBusConnection bus = address.isEmpty() ? QDBusConnection::systemBus()
                                            : QDBusConnection::connectToBus(address, QStringLiteral("nfua-taskmgr-system-manager"));
    if (!bus.isConnected())
        *why = QStringLiteral("The system bus is not reachable (%1).").arg(bus.lastError().message());
    return bus;
}

void ServicesTab::controlSystem(const QString &unit, const QString &verb)
{
    static const QString dest = QStringLiteral("org.freedesktop.systemd1"), path = QStringLiteral("/org/freedesktop/systemd1"),
                         iface = QStringLiteral("org.freedesktop.systemd1.Manager");
    QString why;
    QDBusConnection bus = systemBus(&why);
    if (!why.isEmpty() || !bus.isConnected()) {
        serviceFailed(unit, verb, why);
        return;
    }
    if (!subscribed) {
        // JobRemoved carries the job's result (done / failed / canceled ...); systemd sends its signals
        // only while a client is subscribed
        bus.connect(dest, path, iface, QStringLiteral("JobRemoved"), this, SLOT(jobRemoved(uint,QDBusObjectPath,QString,QString)));
        bus.asyncCall(QDBusMessage::createMethodCall(dest, path, iface, QStringLiteral("Subscribe")));
        subscribed = true;
    }
    const QString method = verb == QLatin1String("start") ? QStringLiteral("StartUnit") : verb == QLatin1String("stop") ? QStringLiteral("StopUnit") : QStringLiteral("RestartUnit");
    QDBusMessage msg = QDBusMessage::createMethodCall(dest, path, iface, method);
    msg << unit << QStringLiteral("replace");
    msg.setInteractiveAuthorizationAllowed(true);
    auto *w = new QDBusPendingCallWatcher(bus.asyncCall(msg, 10 * 60 * 1000), this);     // the password dialog waits for the user
    connect(w, &QDBusPendingCallWatcher::finished, this, [this, w, unit, verb] {
        w->deleteLater();
        const QDBusMessage reply = w->reply();
        if (reply.type() == QDBusMessage::ErrorMessage) {
            const QString name = reply.errorName(), text = reply.errorMessage();
            QString why;
            if (name.endsWith(QLatin1String(".AccessDenied")) || name.endsWith(QLatin1String(".InteractiveAuthorizationRequired"))
                || name.startsWith(QLatin1String("org.freedesktop.PolicyKit1.")) || text.contains(QLatin1String("not authorized"), Qt::CaseInsensitive))
                why = QStringLiteral("Not allowed: the password dialog was closed, the password was not accepted, or the system's policy (polkit) refused it.");
            else if (name.endsWith(QLatin1String(".NoSuchUnit")))
                why = QStringLiteral("There is no such service.");
            else if (name.endsWith(QLatin1String(".NoReply")) || name.endsWith(QLatin1String(".Timeout")))
                why = QStringLiteral("The system manager did not answer.");
            serviceFailed(unit, verb, (why.isEmpty() ? QString() : why + QStringLiteral("\n\n")) + text.right(400));
            load();
            return;
        }
        const QString job = reply.arguments().value(0).value<QDBusObjectPath>().path();
        if (job.isEmpty()) {
            load();
            return;
        }
        jobs.insert(job, Job{unit, verb});
        // a job that never reports (a lost signal): the list is read again after two minutes at the latest
        QTimer::singleShot(120000, this, [this, job] {
            if (jobs.remove(job))
                load();
        });
    });
}

void ServicesTab::jobRemoved(uint, const QDBusObjectPath &job, const QString &, const QString &result)
{
    const auto it = jobs.constFind(job.path());
    if (it == jobs.constEnd())
        return;
    const Job j = it.value();
    jobs.erase(it);
    if (result != QLatin1String("done") && result != QLatin1String("skipped"))
        serviceFailed(j.unit, j.verb, QStringLiteral("The system manager's job ended with \"%1\". The service's log in Event Viewer may say why.").arg(result));
    load();
}

void ServicesTab::contextMenu(const QPoint &pos)
{
    QTreeWidgetItem *it = tree->itemAt(pos);
    if (!it)
        return;
    tree->setCurrentItem(it);
    const QString key = it->data(0, Qt::UserRole + 1).toString();
    const bool running = it->text(3) == QLatin1String("Running") || it->text(3) == QLatin1String("Starting");
    const int pid = it->data(1, Qt::UserRole).toInt();
    const QString name = it->text(0);
    QMenu menu(this);
    QAction *start = menu.addAction(QStringLiteral("Start"));
    QAction *stop = menu.addAction(QStringLiteral("Stop"));
    QAction *restart = menu.addAction(QStringLiteral("Restart"));
    menu.addSeparator();
    QAction *openSvc = menu.addAction(QStringLiteral("Open Services"));
    QAction *log = menu.addAction(QStringLiteral("Open log in Event Viewer"));
    QAction *online = menu.addAction(QStringLiteral("Search online"));
    QAction *details = menu.addAction(QStringLiteral("Go to details"));
    start->setEnabled(!running);
    stop->setEnabled(running || it->text(3) == QLatin1String("Finished"));
    details->setEnabled(pid > 0);
    const QAction *a = menu.exec(tree->viewport()->mapToGlobal(pos));
    if (a == start)
        control(QStringLiteral("start"));
    else if (a == stop)
        control(QStringLiteral("stop"));
    else if (a == restart)
        control(QStringLiteral("restart"));
    else if (a == openSvc)
        Act::openServices(key.section(QLatin1Char(':'), 1));
    else if (a == log)
        Act::openEventViewer(key.section(QLatin1Char(':'), 1), key.startsWith(QLatin1String("user:")));
    else if (a == online)
        Act::searchOnline(name + QStringLiteral(" service"), QString());
    else if (a == details)
        emit goToDetails(pid);
}

QJsonObject ServicesTab::dump() const
{
    QJsonObject o;
    o["loading"] = procs[0] != nullptr || procs[1] != nullptr;
    QJsonArray rows;
    for (int i = 0; i < tree->topLevelItemCount(); ++i) {
        const QTreeWidgetItem *it = tree->topLevelItem(i);
        QJsonObject r;
        r["key"] = it->data(0, Qt::UserRole + 1).toString();
        r["name"] = it->text(0);
        r["pid"] = it->data(1, Qt::UserRole).toInt();
        r["status"] = it->text(3);
        r["group"] = it->text(4);
        r["startup"] = it->text(5);
        rows.append(r);
    }
    o["rows"] = rows;
    const QTreeWidgetItem *cur = tree->currentItem();
    o["current"] = cur ? cur->data(0, Qt::UserRole + 1).toString() : QString();
    return o;
}

bool ServicesTab::testCommand(const QString &cmd, const QStringList &args)
{
    if (cmd == QLatin1String("reload")) {
        load();
        return true;
    }
    if (cmd == QLatin1String("select")) {
        selectUnit(args.value(0));
        return true;
    }
    if (cmd == QLatin1String("start") || cmd == QLatin1String("stop") || cmd == QLatin1String("restart")) {
        for (int i = 0; i < tree->topLevelItemCount(); ++i)
            if (tree->topLevelItem(i)->data(0, Qt::UserRole + 1).toString() == args.value(0)) {
                tree->setCurrentItem(tree->topLevelItem(i));
                QTimer::singleShot(0, this, [this, cmd] { control(cmd); });
                return true;
            }
        return false;
    }
    return false;
}
