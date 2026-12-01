#include "mainwindow.h"
#include <QClipboard>
#include <QScreen>
#include <QButtonGroup>
#include <QCheckBox>
#include <QGridLayout>
#include <QRadioButton>
#include "history.h"
#include "theme.h"
#include "perfwidgets.h"
#include "util.h"
#include <QJsonArray>
#include <QJsonDocument>
#include <QDBusConnection>
#include <QDBusConnectionInterface>
#include <QDBusServiceWatcher>
#include <QSocketNotifier>
#include <fcntl.h>
#include <malloc.h>
#include <sys/resource.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#include <xcb/xcb.h>

static const char *kTabNames[] = {"processes", "performance", "history", "startup", "users", "details", "services"};
static const struct { int n; const char *text; } kSpanPills[] = {
    {30, "30s"}, {60, "60s"}, {120, "2m"}, {300, "5m"}, {900, "15m"},
};

QString MainWindow::socketPath()
{
    const QString inst = qEnvironmentVariable("NFUA_TASKMGR_INSTANCE");
    const QString dir = qEnvironmentVariable("XDG_RUNTIME_DIR", QStringLiteral("/tmp"));
    return QStringLiteral("%1/nfua/taskmgr/instance%2%3.sock").arg(dir, inst.isEmpty() ? QString() : QStringLiteral("-"), inst);
}

MainWindow::MainWindow(Core &c) : core(c)
{
    testMode = qEnvironmentVariableIntValue("NFUA_TASKMGR_TEST") != 0;
    setWindowTitle(QStringLiteral("Task Manager"));
    setWindowIcon(Theme::appIcon());
    using Theme::P;
    setMinimumSize(P(380), P(260));

    auto *central = new QWidget;
    central->setObjectName(QStringLiteral("central"));
    auto *lay = new QVBoxLayout(central);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->setSpacing(0);
    modeStack = new QStackedWidget;
    lay->addWidget(modeStack, 1);

    tabs = new QTabWidget;
    tabs->setDocumentMode(true);
    tabs->setUsesScrollButtons(true);
    processes = new ProcessesTab(core);
    performance = new PerformanceTab(core);
    historyTab = new HistoryTab(core);
    startup = new StartupTab(core);
    usersTab = new UsersTab(core);
    details = new DetailsTab(core);
    services = new ServicesTab(core);
    tabs->addTab(processes, QStringLiteral("Processes"));
    tabs->addTab(performance, QStringLiteral("Performance"));
    tabs->addTab(historyTab, QStringLiteral("App history"));
    tabs->addTab(startup, QStringLiteral("Startup"));
    tabs->addTab(usersTab, QStringLiteral("Users"));
    tabs->addTab(details, QStringLiteral("Details"));
    tabs->addTab(services, QStringLiteral("Services"));
    U::Region::init([this] {
        for (Tab *t : {static_cast<Tab *>(processes), static_cast<Tab *>(performance), static_cast<Tab *>(historyTab), static_cast<Tab *>(startup),
                       static_cast<Tab *>(usersTab), static_cast<Tab *>(details), static_cast<Tab *>(services)})
            t->formatChanged();
        restyle();
    });        // numbers and dates follow the shell's regional format file
    U::ShellTheme::init([this] { applyThemeMode(); });      // dark / light follows the shell's theme file
    search = new QLineEdit;
    search->setObjectName(QStringLiteral("search"));
    search->setPlaceholderText(QStringLiteral("Search name or PID"));
    search->setClearButtonEnabled(true);
    search->setFixedWidth(P(170));
    // The tab strip places its corner widget by that widget's size hint, and a line edit's hint
    // is narrower than the fixed width here: the box used to hang over the window's right edge.
    // A holder with a layout reports the true width (plus a gap to the window edge).
    auto *searchHolder = new QWidget;
    auto *holderLay = new QHBoxLayout(searchHolder);
    holderLay->setContentsMargins(P(6), 0, P(6), P(2));
    holderLay->addWidget(search);
    tabs->setCornerWidget(searchHolder, Qt::TopRightCorner);
    modeStack->addWidget(tabs);

    fewerList = new QListWidget;
    fewerList->setObjectName(QStringLiteral("fewerList"));
    fewerList->setFrameShape(QFrame::NoFrame);
    fewerList->setIconSize(QSize(P(16), P(16)));
    fewerList->setContextMenuPolicy(Qt::CustomContextMenu);
    modeStack->addWidget(fewerList);

    footer = new QWidget;
    auto *fl = new QHBoxLayout(footer);
    fl->setContentsMargins(P(10), P(7), P(10), P(8));
    modeButton = new QPushButton;
    modeButton->setObjectName(QStringLiteral("modeButton"));
    modeButton->setFlat(true);
    modeButton->setCursor(Qt::PointingHandCursor);
    actionButton = new QPushButton(QStringLiteral("End task"));
    actionButton->setObjectName(QStringLiteral("actionButton"));
    fl->addWidget(modeButton);
    servicesLink = new QPushButton(QStringLiteral("Open Services"));   // Services tab only
    servicesLink->setObjectName(QStringLiteral("footerLink"));
    servicesLink->setFlat(true);
    servicesLink->setCursor(Qt::PointingHandCursor);
    QIcon servicesIcon = QIcon::fromTheme(QStringLiteral("nfua-services"));
    if (servicesIcon.isNull()) {
        for (const QString &old : U::legacyNames(QStringLiteral("command"), QStringLiteral("nfua-services"))) {
            servicesIcon = QIcon::fromTheme(old);
            if (!servicesIcon.isNull())
                break;
        }
    }
    servicesLink->setIcon(servicesIcon);   // the Services app's own icon, when installed
    servicesLink->setIconSize(QSize(P(16), P(16)));
    servicesLink->hide();
    connect(servicesLink, &QPushButton::clicked, this, [] { Act::openServices(); });
    fl->addWidget(servicesLink);
    // Performance tab only: Resource Monitor (nfua-resmon, its own program), opened on
    // the tab that matches the selected page; greyed while it is not installed.
    resmonLink = new QPushButton(QStringLiteral("Open Resource Monitor"));
    resmonLink->setObjectName(QStringLiteral("footerLink"));
    resmonLink->setFlat(true);
    resmonLink->setCursor(Qt::PointingHandCursor);
    resmonLink->hide();
    connect(resmonLink, &QPushButton::clicked, this, [this] { Act::openResourceMonitor(performance->currentPage()); });
    fl->addWidget(resmonLink);
    fl->addStretch(1);
    perfSpanPill = new QPushButton;
    perfSpanPill->setObjectName(QStringLiteral("perfPill"));
    perfSpanPill->setFlat(true);
    perfSpanPill->setCursor(Qt::PointingHandCursor);
    perfSpanPill->setToolTip(QStringLiteral("Graph time span"));
    perfSpanPill->hide();
    connect(perfSpanPill, &QPushButton::clicked, this, [this] {
        QMenu m(perfSpanPill);
        for (const auto &s : kSpanPills) {
            QAction *a = m.addAction(QString::fromLatin1(s.text));
            a->setCheckable(true);
            a->setChecked(GraphSpan::samples() == s.n);
            connect(a, &QAction::triggered, this, [this, n = s.n] { performance->setSpan(n); });
        }
        m.exec(perfSpanPill->mapToGlobal(QPoint(0, -m.sizeHint().height())));
    });
    fl->addWidget(perfSpanPill);

    perfSpeedPill = new QPushButton;
    perfSpeedPill->setObjectName(QStringLiteral("perfPill"));
    perfSpeedPill->setFlat(true);
    perfSpeedPill->setCursor(Qt::PointingHandCursor);
    perfSpeedPill->setToolTip(QStringLiteral("Update speed"));
    perfSpeedPill->hide();
    connect(perfSpeedPill, &QPushButton::clicked, this, [this] {
        QMenu m(perfSpeedPill);
        static const char *const kPills[] = {"2x", "1x", "Low", "Pause"};
        for (int i = 0; i < 4; ++i) {
            QAction *a = m.addAction(QString::fromLatin1(kPills[i]));
            a->setCheckable(true);
            a->setChecked(core.speed() == i);
            connect(a, &QAction::triggered, this, [this, i] { core.setSpeed(i); });
        }
        m.exec(perfSpeedPill->mapToGlobal(QPoint(0, -m.sizeHint().height())));
    });
    fl->addWidget(perfSpeedPill);
    fl->addWidget(actionButton);
    connect(&core, &Core::speedChanged, this, [this](int s) {
        if (s >= 0 && s < speedActions.size())
            speedActions[s]->setChecked(true);
        updatePerfPills();
    });
    connect(performance, &PerformanceTab::spanChanged, this, &MainWindow::updatePerfPills);
    auto *line = new QFrame;
    line->setFixedHeight(1);
    line->setObjectName(QStringLiteral("hline"));
    lay->addWidget(line);
    lay->addWidget(footer);
    setCentralWidget(central);

    buildMenus();

    for (Tab *t : {static_cast<Tab *>(processes), static_cast<Tab *>(performance), static_cast<Tab *>(historyTab), static_cast<Tab *>(startup),
                   static_cast<Tab *>(usersTab), static_cast<Tab *>(details), static_cast<Tab *>(services)}) {
        connect(t, &Tab::stateChanged, this, &MainWindow::updateFooter);
        connect(t, &Tab::goToDetails, this, [this](int pid) {
            tabs->setCurrentWidget(details);
            details->selectPid(pid);
        });
        connect(t, &Tab::switchTo, this, &MainWindow::switchToWindow);
        connect(t, &Tab::goToService, this, [this](const QString &unit) {
            tabs->setCurrentWidget(services);
            services->selectUnit(unit);
        });
    }
    connect(tabs, &QTabWidget::currentChanged, this, [this] {
        Tab *t = currentTab();
        search->parentWidget()->setVisible(t->hasFilter() && summary == 0);
        if (t->hasFilter())
            t->setFilter(search->text());
        updateDemand();
        t->shown();
        if (core.snap)
            t->refresh();
        updateFooter();
        U::cfg().set(QStringLiteral("window/tab"), QString::fromLatin1(kTabNames[tabs->currentIndex()]));
    });
    connect(search, &QLineEdit::textChanged, this, [this](const QString &text) {
        if (currentTab()->hasFilter())
            currentTab()->setFilter(text);
    });
    connect(actionButton, &QPushButton::clicked, this, [this] {
        if (fewer)
            endFewer();
        else
            currentTab()->action();
    });
    connect(modeButton, &QPushButton::clicked, this, [this] { setFewer(!fewer); });
    connect(performance, &PerformanceTab::summaryChanged, this, &MainWindow::setSummary);
    connect(&core, &Core::updated, this, &MainWindow::onUpdated);
    connect(fewerList, &QListWidget::currentRowChanged, this, &MainWindow::updateFooter);
    connect(fewerList, &QListWidget::itemDoubleClicked, this, [this](QListWidgetItem *it) {
        if (const quint32 w = it->data(Qt::UserRole + 1).toUInt())
            switchToWindow(w);
    });
    connect(fewerList, &QWidget::customContextMenuRequested, this, [this](const QPoint &pos) {
        QListWidgetItem *it = fewerList->itemAt(pos);
        QMenu menu(this);
        QAction *sw = nullptr, *end = nullptr;
        if (it) {
            fewerList->setCurrentItem(it);
            sw = menu.addAction(QStringLiteral("Switch to"));
            end = menu.addAction(QStringLiteral("End task"));
            menu.addSeparator();
        }
        QAction *run = menu.addAction(QStringLiteral("Run new task"));
        QAction *top = menu.addAction(QStringLiteral("Always on top"));
        top->setCheckable(true);
        top->setChecked(U::cfg().flag(QStringLiteral("alwaysOnTop")));
        const quint32 w = it ? it->data(Qt::UserRole + 1).toUInt() : 0;
        const QAction *a = menu.exec(fewerList->viewport()->mapToGlobal(pos));
        if (a && a == sw && w)
            switchToWindow(w);
        else if (a && a == end)
            endFewer();
        else if (a == run)
            Act::runNewTask(this);
        else if (a == top)
            setAlwaysOnTop(top->isChecked());
    });
    auto *find = new QShortcut(QKeySequence::Find, this);
    connect(find, &QShortcut::activated, this, [this] {
        if (search->isVisible()) {
            search->setFocus();
            search->selectAll();
        }
    });
    auto *f5 = new QShortcut(QKeySequence::Refresh, this);
    connect(f5, &QShortcut::activated, &core, &Core::refreshNow);

    // Geometry and mode
    const QByteArray geo = QByteArray::fromBase64(U::cfg().value(QStringLiteral("window/geometry")).toByteArray());
    if (geo.isEmpty() || !restoreGeometry(geo))
        resize(Theme::fitToScreen(this, QSize(P(1060), P(700))));
    else if (!(windowState() & (Qt::WindowMaximized | Qt::WindowFullScreen)) && Theme::fitToScreen(this, size()) != size())
        resize(Theme::fitToScreen(this, size()));                  // saved on a bigger screen
    QString tabName = U::cfg().value(QStringLiteral("defaultTab")).toString();
    if (tabName.isEmpty())
        tabName = U::cfg().value(QStringLiteral("window/tab"), QStringLiteral("processes")).toString();
    selectTab(tabName);
    search->parentWidget()->setVisible(currentTab()->hasFilter());
    if (U::cfg().flag(QStringLiteral("alwaysOnTop")))
        setWindowFlag(Qt::WindowStaysOnTopHint, true);
    fewer = false;
    modeButton->setText(QStringLiteral("∧  Fewer details"));
    if (U::cfg().flag(QStringLiteral("window/fewer")))
        setFewer(true);
    setTray(U::cfg().flag(QStringLiteral("trayIcon"), true));

    if (testMode || qEnvironmentVariableIntValue("NFUA_TASKMGR_STALL_LOG")) {
        // Watches the event loop: a timer that should fire every 4 ms tells how long it was held up.
        stallTimer = new QTimer(this);
        stallTimer->setTimerType(Qt::PreciseTimer);
        stallClock.start();
        connect(stallTimer, &QTimer::timeout, this, [this] {
            const qint64 gap = stallClock.restart();
            if (gap > maxGapMs)
                maxGapMs = gap;
            if (gap > 20 && qEnvironmentVariableIntValue("NFUA_TASKMGR_STALL_LOG"))
                fprintf(stderr, "nfua-taskmgr: GUI stall %lld ms\n", static_cast<long long>(gap));
        });
        stallTimer->start(4);
    }

    struct VisibilityFilter : QAbstractNativeEventFilter {
        MainWindow *mw;
        explicit VisibilityFilter(MainWindow *w) : mw(w) {}
        bool nativeEventFilter(const QByteArray &eventType, void *message, qintptr *) override
        {
            if (eventType == "xcb_generic_event_t" && message) {
                const auto *ev = static_cast<const xcb_generic_event_t *>(message);
                if ((ev->response_type & ~0x80) == XCB_VISIBILITY_NOTIFY) {
                    const auto *vn = reinterpret_cast<const xcb_visibility_notify_event_t *>(ev);
                    if (vn->window == mw->watchedWinId) {
                        const bool obs = (vn->state == XCB_VISIBILITY_FULLY_OBSCURED);
                        if (obs != mw->windowObscured) {
                            mw->windowObscured = obs;
                            mw->updateDemand();
                        }
                    }
                }
            }
            return false;
        }
    };
    x11Filter = std::make_unique<VisibilityFilter>(this);
    qApp->installNativeEventFilter(x11Filter.get());
    Act::setBusyChanged([this] {
        QMetaObject::invokeMethod(this, &MainWindow::updateBusyMarker, Qt::QueuedConnection);
    });
}

MainWindow::~MainWindow()
{
    Act::setBusyChanged({});
    if (x11Filter && qApp)
        qApp->removeNativeEventFilter(x11Filter.get());
    if (!busyPath.isEmpty())
        ::unlink(busyPath.toUtf8().constData());
    if (listenFd >= 0) {
        ::close(listenFd);
        ::unlink(sockPath.toUtf8().constData());
    }
}

Tab *MainWindow::currentTab() const { return static_cast<Tab *>(tabs->currentWidget()); }

void MainWindow::selectTab(const QString &name)
{
    for (int i = 0; i < 7; ++i)
        if (name == QLatin1String(kTabNames[i])) {
            if (tabs->currentIndex() == i)
                emit tabs->currentChanged(i);
            else
                tabs->setCurrentIndex(i);
            return;
        }
}

void MainWindow::buildMenus()
{
    QMenu *file = menuBar()->addMenu(QStringLiteral("&File"));
    connect(file->addAction(QStringLiteral("Run new task")), &QAction::triggered, this, [this] { Act::runNewTask(this); });
    connect(file->addAction(QStringLiteral("Exit")), &QAction::triggered, this, &MainWindow::quitApp);

    QMenu *options = menuBar()->addMenu(QStringLiteral("&Options"));
    auto addFlag = [&](QMenu *m, const QString &text, const QString &key, bool def, const std::function<void(bool)> &apply = {}) {
        QAction *a = m->addAction(text);
        a->setCheckable(true);
        a->setChecked(U::cfg().flag(key, def));
        a->setObjectName(key);
        connect(a, &QAction::toggled, this, [key, apply](bool on) {
            U::cfg().set(key, on);
            if (apply)
                apply(on);
        });
        return a;
    };
    topAction = addFlag(options, QStringLiteral("Always on top"), QStringLiteral("alwaysOnTop"), false, [this](bool on) { setAlwaysOnTop(on); });
    addFlag(options, QStringLiteral("Minimize on use"), QStringLiteral("minimizeOnUse"), false);
    addFlag(options, QStringLiteral("Hide when minimized"), QStringLiteral("hideWhenMinimized"), false);
    options->addSeparator();
    addFlag(options, QStringLiteral("Show tray icon with CPU graph"), QStringLiteral("trayIcon"), true, [this](bool on) { setTray(on); });
    addFlag(options, QStringLiteral("Keep running in the background (instant open)"), QStringLiteral("keepRunning"), true);
    addFlag(options, QStringLiteral("Record app history"), QStringLiteral("appHistory"), true, [this](bool) { updateDemand(); });
    addFlag(options, QStringLiteral("Always ask before ending a task"), QStringLiteral("confirmEndTask"), true);
    options->addSeparator();
    {   // dark / light: the shell's own switch (Settings > Personalization > Colors), or pinned for this app
        QMenu *modeMenu = options->addMenu(QStringLiteral("Theme"));
        auto *oneOf = new QActionGroup(modeMenu);           // one of many: drawn as a dot, not a check mark
        const QString now = U::Settings::themeMode();
        const struct { const char *text, *mode; } modes[] = {{"Follow the shell (default)", "follow"}, {"Dark", "dark"}, {"Light", "light"}};
        for (const auto &m : modes) {
            QAction *a = modeMenu->addAction(QString::fromLatin1(m.text));
            a->setCheckable(true);
            a->setObjectName(QStringLiteral("themeMode:") + QLatin1String(m.mode));
            a->setChecked(now == QLatin1String(m.mode));
            oneOf->addAction(a);
            connect(a, &QAction::triggered, this, [this, mode = QString::fromLatin1(m.mode)] { setThemeMode(mode); });
        }
        U::cfg().set(QStringLiteral("themeMode"), now);     // an older whiteMode value is carried over once
    }
    // Font: the shell's UI font (the role nfua_common.fonts resolves; no family is named here), the
    // family chosen now, or any installed one
    QMenu *fontMenu = options->addMenu(QStringLiteral("Font"));
    connect(fontMenu, &QMenu::aboutToShow, this, [this, fontMenu] {
        fontMenu->clear();
        qDeleteAll(fontMenu->findChildren<QActionGroup *>(QString(), Qt::FindDirectChildrenOnly));
        auto *oneOf = new QActionGroup(fontMenu);          // one of many: drawn as a dot, not a check mark
        QAction *shell = fontMenu->addAction(QStringLiteral("Shell font (%1)").arg(U::plainTitle(Theme::shellUiFamily())));
        shell->setCheckable(true);
        oneOf->addAction(shell);
        shell->setChecked(Theme::fontChoice().isEmpty());
        connect(shell, &QAction::triggered, this, [this] { setAppFont(QString(), Theme::fontSize()); });
        if (!Theme::fontChoice().isEmpty()) {
            const QString name = Theme::fontChoice();
            QAction *a = fontMenu->addAction(U::plainTitle(name));
            a->setCheckable(true);
            oneOf->addAction(a);
            a->setChecked(true);
            connect(a, &QAction::triggered, this, [this, name] { setAppFont(name, Theme::fontSize()); });
        }
        fontMenu->addSeparator();
        connect(fontMenu->addAction(QStringLiteral("Other...")), &QAction::triggered, this, [this] {
            const QStringList all = QFontDatabase::families();
            bool ok = false;
            QInputDialog dlg(this);
            dlg.setObjectName(QStringLiteral("fontDialog"));
            dlg.setWindowTitle(QStringLiteral("Font"));
            dlg.setLabelText(QStringLiteral("Font for lists, labels and menus:"));
            dlg.setComboBoxItems(all);
            dlg.setTextValue(Theme::fontFamily());
            ok = dlg.exec() == QDialog::Accepted;
            if (ok && !dlg.textValue().isEmpty())
                setAppFont(dlg.textValue(), Theme::fontSize());
        });
    });
    QMenu *sizeMenu = options->addMenu(QStringLiteral("Text size"));
    connect(sizeMenu, &QMenu::aboutToShow, this, [this, sizeMenu] {
        sizeMenu->clear();
        qDeleteAll(sizeMenu->findChildren<QActionGroup *>(QString(), Qt::FindDirectChildrenOnly));
        auto *oneOf = new QActionGroup(sizeMenu);          // one of many: drawn as a dot, not a check mark
        static const struct { double pt; const char *text; } sizes[] = {{9, "Small (9 pt)"}, {10.5, "Medium (10.5 pt)"}, {12, "Large (12 pt)"}};
        for (const auto &s : sizes) {
            QAction *a = sizeMenu->addAction(QString::fromLatin1(s.text));
            a->setCheckable(true);
            oneOf->addAction(a);
            a->setChecked(Theme::fontSize() == s.pt);
            connect(a, &QAction::triggered, this, [this, pt = s.pt] { setAppFont(Theme::fontChoice(), pt); });
        }
    });
    QMenu *unitMenu = options->addMenu(QStringLiteral("Network units"));
    connect(unitMenu, &QMenu::aboutToShow, this, [this, unitMenu] {
        unitMenu->clear();
        qDeleteAll(unitMenu->findChildren<QActionGroup *>(QString(), Qt::FindDirectChildrenOnly));
        auto *oneOf = new QActionGroup(unitMenu);          // one of many: drawn as a dot, not a check mark
        static const char *units[] = {"Kbps / Mbps (automatic)", "KB/s / MB/s (automatic)", "Kbps", "Mbps", "KB/s", "MB/s"};
        for (int i = 0; i < 6; ++i) {
            QAction *a = unitMenu->addAction(QString::fromLatin1(units[i]));
            a->setCheckable(true);
            oneOf->addAction(a);
            a->setChecked(U::netUnit() == i);
            connect(a, &QAction::triggered, this, [this, i] {
                U::setNetUnit(i);
                restyle();
            });
        }
    });
    options->addSeparator();
    QMenu *def = options->addMenu(QStringLiteral("Set default tab"));
    auto *group = new QActionGroup(this);
    const QString cur = U::cfg().value(QStringLiteral("defaultTab")).toString();
    QAction *last = def->addAction(QStringLiteral("Last used"));
    last->setCheckable(true);
    last->setChecked(cur.isEmpty());
    last->setObjectName(QStringLiteral("defaultTab:"));
    group->addAction(last);
    connect(last, &QAction::triggered, this, [] { U::cfg().set(QStringLiteral("defaultTab"), QString()); });
    for (int i = 0; i < 7; ++i) {
        QAction *a = def->addAction(tabs->tabText(i));
        a->setCheckable(true);
        a->setChecked(cur == QLatin1String(kTabNames[i]));
        a->setObjectName(QStringLiteral("defaultTab:") + QLatin1String(kTabNames[i]));
        group->addAction(a);
        connect(a, &QAction::triggered, this, [i] { U::cfg().set(QStringLiteral("defaultTab"), QString::fromLatin1(kTabNames[i])); });
    }

    QMenu *view = menuBar()->addMenu(QStringLiteral("&View"));
    connect(view->addAction(QStringLiteral("Refresh now")), &QAction::triggered, &core, &Core::refreshNow);
    QMenu *speed = view->addMenu(QStringLiteral("Update speed"));
    auto *sg = new QActionGroup(this);
    static const char *names[] = {"High", "Normal", "Low", "Paused"};
    for (int i = 0; i < 4; ++i) {
        QAction *a = speed->addAction(QString::fromLatin1(names[i]));
        a->setCheckable(true);
        a->setChecked(core.speed() == i);
        sg->addAction(a);
        speedActions << a;
        connect(a, &QAction::triggered, this, [this, i] { core.setSpeed(i); });
    }
    QMenu *spanHolder = view->addMenu(QStringLiteral("Graph time span"));
    connect(spanHolder, &QMenu::aboutToShow, this, [this, spanHolder] {
        spanHolder->clear();
        performance->fillSpanMenu(spanHolder);
    });
    view->addSeparator();
    groupAction = view->addAction(QStringLiteral("Group by type"));
    groupAction->setCheckable(true);
    groupAction->setChecked(processes->model->groupByType);
    connect(groupAction, &QAction::toggled, this, [this](bool on) {
        processes->model->groupByType = on;
        processes->refresh();
    });
    connect(view->addAction(QStringLiteral("Expand all")), &QAction::triggered, this, [this] { processes->view->expandAllGroups(true); });
    connect(view->addAction(QStringLiteral("Collapse all")), &QAction::triggered, this, [this] { processes->view->expandAllGroups(false); });
}

// ------------------------------------------------------------------ state
bool MainWindow::effectivelyVisible() const
{
    return isVisible() && !isMinimized() && !windowObscured && !fullscreenCovered;
}

void MainWindow::ensureVisibilityWatch()
{
    if (!isVisible())
        return;
    if (auto *x11 = qGuiApp->nativeInterface<QNativeInterface::QX11Application>()) {
        if (xcb_connection_t *c = x11->connection()) {
            const quint32 wid = static_cast<quint32>(winId());
            if (wid && wid != watchedWinId) {
                watchedWinId = wid;
                windowObscured = false;
                uint32_t mask = XCB_EVENT_MASK_VISIBILITY_CHANGE;
                if (auto *ar = xcb_get_window_attributes_reply(c, xcb_get_window_attributes(c, wid), nullptr)) {
                    mask |= ar->your_event_mask;
                    free(ar);
                }
                xcb_change_window_attributes(c, wid, XCB_CW_EVENT_MASK, &mask);
                xcb_flush(c);
            }
        }
    }
}

void MainWindow::updateDemand()
{
    const bool mapped = isVisible() && !isMinimized();
    if (!mapped) {
        windowObscured = false;
        fullscreenCovered = false;
    } else {
        ensureVisibilityWatch();
        fullscreenCovered = core.x.otherFullscreenActive(quint32(winId()), screen() ? screen()->geometry() : QRect());
    }
    const bool vis = mapped && !windowObscured && !fullscreenCovered;
    const bool procs = fewer || currentTab()->needsProcs();
    core.setDemand(vis, procs, tray != nullptr);
    Ctl::setVisiblePriority(vis);
    if (mapped && (windowObscured || fullscreenCovered)) {
        if (!obscuredPollTimer) {
            obscuredPollTimer = new QTimer(this);
            obscuredPollTimer->setInterval(2000);
            connect(obscuredPollTimer, &QTimer::timeout, this, &MainWindow::updateDemand);
        }
        if (!obscuredPollTimer->isActive())
            obscuredPollTimer->start();
    } else if (obscuredPollTimer) {
        obscuredPollTimer->stop();
    }
}

void MainWindow::onUpdated()
{
    if (isVisible() && !isMinimized()) {
        const bool fs = core.x.otherFullscreenActive(quint32(winId()), screen() ? screen()->geometry() : QRect());
        if (fs != fullscreenCovered)
            updateDemand();
    }
    updateTray();
    if (!effectivelyVisible())
        return;
    if (fewer)
        refreshFewer();
    else
        currentTab()->refresh();
    updateFooter();
}

void MainWindow::updatePerfPills()
{
    if (!perfSpanPill || !perfSpeedPill)
        return;
    static const char *const kSpeedText[] = {"2x", "1x", "Low", "Pause"};
    perfSpanPill->setText(QStringLiteral("Span: %1 \u25be").arg(GraphSpan::shortLabel()));
    perfSpeedPill->setText(QStringLiteral("Speed: %1 \u25be").arg(QString::fromLatin1(kSpeedText[qBound(0, core.speed(), 3)])));
}

void MainWindow::updateFooter()
{
    if (fewer) {
        servicesLink->hide();
        resmonLink->hide();
        perfSpanPill->hide();
        perfSpeedPill->hide();
        actionButton->setText(QStringLiteral("End task"));
        actionButton->setEnabled(fewerList->currentItem() != nullptr);
        actionButton->show();
        return;
    }
    Tab *t = currentTab();
    servicesLink->setVisible(t == services);
    const bool perfVisible = t == performance;
    resmonLink->setVisible(perfVisible);
    perfSpanPill->setVisible(perfVisible);
    perfSpeedPill->setVisible(perfVisible);
    if (perfVisible) {
        const bool have = Act::resourceMonitorInstalled();
        resmonLink->setEnabled(have);
        resmonLink->setToolTip(have ? QString() : QStringLiteral("Resource Monitor is not installed (nfua-resmon was not found)."));
        updatePerfPills();
    }
    const QString label = t->actionLabel();
    actionButton->setVisible(!label.isEmpty());
    if (!label.isEmpty()) {
        actionButton->setText(label);
        actionButton->setEnabled(t->actionEnabled());
    }
}

void MainWindow::setFewer(bool on)
{
    if (on == fewer)
        return;
    // Each mode has its own window size.
    U::cfg().set(fewer ? QStringLiteral("window/fewerSize") : QStringLiteral("window/moreSize"), size());
    fewer = on;
    U::cfg().set(QStringLiteral("window/fewer"), on);
    menuBar()->setVisible(!on && summary == 0);
    modeStack->setCurrentIndex(on ? 1 : 0);
    modeButton->setText(on ? QStringLiteral("∨  More details") : QStringLiteral("∧  Fewer details"));
    const QSize want = U::cfg().value(on ? QStringLiteral("window/fewerSize") : QStringLiteral("window/moreSize"), on ? QSize(Theme::P(420), Theme::P(380)) : QSize(Theme::P(1060), Theme::P(700))).toSize();
    if (!isMaximized())
        resize(Theme::fitToScreen(this, want));
    updateDemand();
    if (on)
        refreshFewer();
    else if (core.snap)
        currentTab()->refresh();
    updateFooter();
}

void MainWindow::refreshFewer()
{
    const QString keep = fewerList->currentItem() ? fewerList->currentItem()->data(Qt::UserRole).toString() : QString();
    QVector<const Group *> apps;
    for (const Group &g : core.groups)
        if (g.section == SecApps)
            apps << &g;
    std::sort(apps.begin(), apps.end(), [](const Group *a, const Group *b) { return a->name.compare(b->name, Qt::CaseInsensitive) < 0; });
    // Same apps as before: leave the list alone (keeps the selection and scroll position steady).
    bool same = apps.size() == fewerList->count();
    for (int i = 0; same && i < apps.size(); ++i)
        same = fewerList->item(i)->data(Qt::UserRole).toString() == apps[i]->key && fewerList->item(i)->text() == apps[i]->name + (apps[i]->suspended ? QStringLiteral("  (Suspended)") : QString());
    if (same)
        return;
    fewerList->clear();
    const int isz = Theme::P(16);
    for (const Group *g : std::as_const(apps)) {
        auto *it = new QListWidgetItem(g->name + (g->suspended ? QStringLiteral("  (Suspended)") : QString()));
        QPixmap pm = core.x.icon(g->wins.first().id, isz, 1);
        if (pm.isNull())
            pm = core.apps.icon(g->icon, isz, 1);
        it->setIcon(QIcon(pm));
        it->setData(Qt::UserRole, g->key);
        it->setData(Qt::UserRole + 1, g->wins.first().id);
        fewerList->addItem(it);
        if (g->key == keep)
            fewerList->setCurrentItem(it);
    }
    if (fewerList->count() == 0) {
        auto *it = new QListWidgetItem(QStringLiteral("There are no running apps"));
        it->setFlags(Qt::NoItemFlags);
        it->setData(Qt::UserRole, QString());
        fewerList->addItem(it);
    }
}

void MainWindow::endFewer()
{
    const QListWidgetItem *it = fewerList->currentItem();
    if (!it || !core.snap)
        return;
    const QString key = it->data(Qt::UserRole).toString();
    for (const Group &g : core.groups) {
        if (g.key != key || g.section != SecApps)
            continue;
        Act::EndRequest req;
        for (int i : g.procs) {
            const ProcRec &p = core.snap->procs[i];
            req.targets << Ctl::Target{p.pid, p.start, p.uid, p.name, p.exe, p.cgroup};
        }
        req.title = g.name;
        req.group = g.procs.size() > 1;
        req.critical = g.critical || g.sessionPart;
        req.hasSelf = g.hasSelf;
        for (const WinInfo &w : g.wins)
            req.windows << w.id;
        if (req.group && req.targets.size() >= 20) {
            for (const Ctl::Target &t : std::as_const(req.targets))
                if (!Apps::isInterpreter(t.name) || req.targets.size() > 50)
                    req.sweepNames.insert(t.name);
        }
        Act::endTask(this, core, req);
        return;
    }
}

void MainWindow::setSummary(int mode)
{
    summary = mode;
    const bool chrome = mode == 0;
    menuBar()->setVisible(chrome && !fewer);
    tabs->tabBar()->setVisible(chrome);
    footer->setVisible(chrome);
    search->parentWidget()->setVisible(chrome && currentTab()->hasFilter());
    setMinimumSize(chrome ? QSize(Theme::P(380), Theme::P(260)) : QSize(Theme::P(160), Theme::P(110)));
    if (mode == 1 && !isMaximized()) {
        U::cfg().set(QStringLiteral("window/moreSize"), size());
        const QSize list = performance->summaryListSize();      // just the device list, all of it if the screen allows
        const int room = screen() ? screen()->availableGeometry().height() - Theme::P(80) : Theme::P(900);
        resize(list.width(), qMin(list.height(), room));
    } else if (mode == 0 && !isMaximized()) {
        resize(Theme::fitToScreen(this, U::cfg().value(QStringLiteral("window/moreSize"), QSize(Theme::P(1060), Theme::P(700))).toSize()));
    }
}

void MainWindow::setWhiteMode(bool on)
{
    if (on == Theme::light())
        return;
    Theme::setLight(on);
    restyle();
}

void MainWindow::setThemeMode(const QString &raw)
{
    const QString mode = raw == QLatin1String("white") ? QStringLiteral("light") : raw;
    U::cfg().set(QStringLiteral("themeMode"), mode);
    U::cfg().set(QStringLiteral("whiteMode"), mode == QLatin1String("light"));       // the older key, kept in step
    if (QAction *a = findChild<QAction *>(QStringLiteral("themeMode:") + mode))
        a->setChecked(true);
    applyThemeMode();
}

void MainWindow::applyThemeMode()
{
    const QString mode = U::Settings::themeMode();
    setWhiteMode(mode == QLatin1String("light") || (mode == QLatin1String("follow") && U::ShellTheme::light()));
}

void MainWindow::shellFontChanged()
{
    if (Theme::fontChoice().isEmpty())
        setAppFont(QString(), Theme::fontSize());
}

void MainWindow::setAppFont(const QString &family, double pointSize)
{
    Theme::setFont(family, pointSize);
    U::cfg().set(QStringLiteral("font/family"), Theme::fontChoice());     // "" = the shell's UI font
    U::cfg().set(QStringLiteral("font/size"), Theme::fontSize());
    restyle();
    // row heights follow the text size
    const QList<QTreeView *> trees = findChildren<QTreeView *>();
    for (QTreeView *t : trees) {
        t->header()->updateGeometry();
        t->doItemsLayout();
    }
    performance->fontChanged();                     // the device list measures its rows again
}

void MainWindow::restyle()
{
    Theme::apply(*qApp);                            // new palette + style sheet for every widget
    // rows that carry their own colours / drawn icons are rebuilt by a refresh
    for (Tab *t : {static_cast<Tab *>(processes), static_cast<Tab *>(performance), static_cast<Tab *>(historyTab), static_cast<Tab *>(startup),
                   static_cast<Tab *>(usersTab), static_cast<Tab *>(details), static_cast<Tab *>(services)}) {
        t->themeChanged();
        t->refresh();
    }
    for (QWidget *w : QApplication::allWidgets())
        w->update();
}

void MainWindow::setAlwaysOnTop(bool on)
{
    U::cfg().set(QStringLiteral("alwaysOnTop"), on);
    if (topAction && topAction->isChecked() != on)
        topAction->setChecked(on);
    const bool vis = isVisible();
    setWindowFlag(Qt::WindowStaysOnTopHint, on);
    if (vis)
        show();
}

// ------------------------------------------------------------------ tray icon
void MainWindow::setTray(bool on)
{
    if (on && !tray) {
        const QDBusConnection bus = QDBusConnection::sessionBus();
        traySni = bus.isConnected() && bus.interface()
                  && bus.interface()->isServiceRegistered(QStringLiteral("org.kde.StatusNotifierWatcher"));
        if (!trayWatcher && bus.isConnected()) {
            trayWatcher = new QDBusServiceWatcher(QStringLiteral("org.kde.StatusNotifierWatcher"), bus,
                                                  QDBusServiceWatcher::WatchForRegistration, this);
            connect(trayWatcher, &QDBusServiceWatcher::serviceRegistered, this, [this] {
                // Qt falls back to XEmbed when StatusNotifierWatcher is absent at QSystemTrayIcon
                // creation; rebuild once the tray host appears on D-Bus (login race / test watcher).
                if (tray && !traySni) {
                    setTray(false);
                    setTray(true);
                    updateTray();
                }
            });
        }
        tray = new QSystemTrayIcon(this);
        tray->setIcon(Theme::appIcon());
        tray->setToolTip(QStringLiteral("Task Manager"));
        auto *menu = new QMenu(this);
        connect(menu->addAction(QStringLiteral("Open Task Manager")), &QAction::triggered, this, &MainWindow::showWindow);
        connect(menu->addAction(QStringLiteral("Exit")), &QAction::triggered, this, &MainWindow::quitApp);
        tray->setContextMenu(menu);
        connect(tray, &QSystemTrayIcon::activated, this, [this](QSystemTrayIcon::ActivationReason r) {
            if (r == QSystemTrayIcon::Trigger || r == QSystemTrayIcon::DoubleClick) {
                if (isVisible() && !isMinimized())
                    hideWindow();
                else
                    showWindow();
            }
        });
        tray->show();
        trayDrawn = -100;
        trayAt = 0;
        lastTrayPixels.clear();
        lastTrayTip.clear();
    } else if (!on && tray) {
        tray->hide();
        if (QMenu *m = tray->contextMenu()) {
            tray->setContextMenu(nullptr);
            m->deleteLater();
        }
        tray->deleteLater();
        tray = nullptr;
        traySni = false;
        lastTrayPixels.clear();
        lastTrayTip.clear();
    }
    updateDemand();
}

QPixmap trayMeter(int s, const Ring &cpu)
{
    QPixmap pm(s, s);
    pm.fill(Qt::transparent);
    QPainter p(&pm);
    // Frame on the outer pixel ring (0 and s - 1), dark background inside it, then a 1 px
    // margin: the bars cover exactly x, y = 2 .. s - 3 (even on all four sides).
    p.fillRect(QRect(0, 0, s, s), QColor(0x9a, 0xa8, 0x9a));
    p.fillRect(QRect(1, 1, s - 2, s - 2), QColor(0x10, 0x18, 0x10));
    // Tray meter: the recent CPU history as bars, newest touching the right edge.
    // Bars about 2 px wide (s / 16 from 48 up); their edges are 2 + i * inner / bars, so any
    // remainder is spread over the bars and the last one always ends at the inner right edge.
    const int inner = s - 4;
    const int bw = qMax(2, s / 16);
    const int bars = qMax(1, inner / bw);
    const int n = cpu.size();
    for (int i = 0; i < bars; ++i) {
        const int idx = n - bars + i;
        const float v = qBound(0.f, idx >= 0 ? cpu.at(idx) : 0.f, 100.f);
        const int h = qMax(1, int(v / 100.f * inner + 0.5f));
        const int x0 = 2 + i * inner / bars, x1 = 2 + (i + 1) * inner / bars;
        p.fillRect(QRect(x0, s - 2 - h, x1 - x0, h), v > 85 ? QColor(0xe0, 0x50, 0x30) : QColor(0x5f, 0xd6, 0x4a));
    }
    p.end();
    return pm;
}

void MainWindow::updateTray()
{
    if (!tray || !core.snap)
        return;
    if (fullscreenCovered)
        return;
    const SysStats &y = core.snap->sys;
    const QString tip = QStringLiteral("CPU %1%   Memory %2%%3")
                            .arg(qRound(y.cpu))
                            .arg(y.memTotal > 0 ? qRound(100.0 * (y.memTotal - y.memAvail) / y.memTotal) : 0)
                            .arg(core.snap->gpuLive && y.firstGpu() && y.firstGpu()->present
                                     ? QStringLiteral("   GPU %1%").arg(qRound(y.firstGpu()->util3d))
                                     : QString());
    if (tip != lastTrayTip) {
        lastTrayTip = tip;
        tray->setToolTip(tip);
        ++trayTipSets;
    }
    const float cpu = y.cpu;
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    // Skip rendering unless CPU changed enough or enough time elapsed.
    if (!lastTrayPixels.isEmpty() && qAbs(cpu - trayDrawn) < 2.5f && now - trayAt < 5000)
        return;
    trayDrawn = cpu;
    trayAt = now;
    // Every size a tray may ask for, each drawn for its own pixel grid (the taskbar's slot is
    // 16 px at 200 % = 32 device px), so none of them is a blurry scaled copy.
    QIcon icon;
    QByteArray pixels;
    pixels.reserve(16 * 16 * 4 + 24 * 24 * 4 + 32 * 32 * 4 + 48 * 48 * 4);
    for (const int s : {16, 24, 32, 48}) {
        const QPixmap pm = trayMeter(s, core.hist.cpu);
        icon.addPixmap(pm);
        const QImage img = pm.toImage().convertToFormat(QImage::Format_ARGB32_Premultiplied);
        pixels.append(reinterpret_cast<const char *>(img.constBits()), img.sizeInBytes());
    }
    // Send the tray icon over D-Bus ONLY when the rendered pixels actually change.
    if (pixels != lastTrayPixels) {
        lastTrayPixels = std::move(pixels);
        tray->setIcon(icon);
        ++trayIconSets;
    }
}

// ------------------------------------------------------------------ show / hide / quit
void MainWindow::showWindow()
{
    if (isMinimized())
        showNormal();
    show();
    raise();
    activateWindow();
    // As a pager would: the window manager's focus-stealing guard must not keep a window the
    // user just asked for (hotkey) in the background.
    if (core.x.ok())
        QTimer::singleShot(0, this, [this] { core.x.activate(quint32(winId())); });
    updateDemand();
}

void MainWindow::switchToWindow(quint32 w)
{
    if (!w)
        return;
    core.x.activate(w);
    // Options > Minimize on use: out of the way of the window switched to (Hide when minimized
    // then hides it to the tray as for any other minimize, changeEvent)
    if (U::cfg().flag(QStringLiteral("minimizeOnUse")) && isVisible() && !isMinimized())
        showMinimized();
}

void MainWindow::hideWindow()
{
    saveAll();
    hide();
    updateDemand();
    // Hidden for good (not just between two hotkey presses): give back the window's pixel
    // buffer (12 MB at 4K) and whatever the heap can spare. show() makes a new native window.
    QTimer::singleShot(3000, this, [this] {
        if (isVisible() || quitting)
            return;
        destroy();
        malloc_trim(0);
    });
}

void MainWindow::saveAll()
{
    if (!fewer && summary == 0)
        U::cfg().set(QStringLiteral("window/geometry"), saveGeometry().toBase64());
    U::cfg().set(fewer ? QStringLiteral("window/fewerSize") : QStringLiteral("window/moreSize"), size());
    for (Tab *t : {static_cast<Tab *>(processes), static_cast<Tab *>(performance), static_cast<Tab *>(usersTab), static_cast<Tab *>(details)})
        t->saveState();
    U::cfg().saveNow();
    core.history->save();
}

void MainWindow::quitApp()
{
    if (quitting)
        return;
    quitting = true;
    saveAll();
    if (!busyPath.isEmpty())
        ::unlink(busyPath.toUtf8().constData());
    for (int fd : std::as_const(deferredFds))
        ::close(fd);
    deferredFds.clear();
    if (tray)
        tray->hide();
    hide();
    core.shutdown();
    QCoreApplication::quit();
}

void MainWindow::updateBusyMarker()
{
    if (busyPath.isEmpty())
        return;
    const bool busy = Act::activeBackgroundJobs() > 0 || modalBlocked || QApplication::activeModalWidget() != nullptr;
    const QByteArray bp = busyPath.toUtf8();
    if (!busy) {
        ::unlink(bp.constData());
        return;
    }
    const QByteArray payload = QByteArray::number(qint64(::getpid())) + '\n';
    const int fd = ::open(bp.constData(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (fd >= 0) {
        const ssize_t ignored = ::write(fd, payload.constData(), size_t(payload.size()));
        (void) ignored;
        ::close(fd);
    }
}

void MainWindow::closeEvent(QCloseEvent *e)
{
    if (!quitting && U::cfg().flag(QStringLiteral("keepRunning"), true)) {
        e->ignore();
        hideWindow();           // stays loaded: the next open is instant, App history keeps counting
        return;
    }
    e->accept();
    quitApp();
}

void MainWindow::changeEvent(QEvent *e)
{
    QMainWindow::changeEvent(e);
    if (e->type() == QEvent::WindowStateChange) {
        if (isMinimized() && U::cfg().flag(QStringLiteral("hideWhenMinimized")) && tray)
            QTimer::singleShot(0, this, &MainWindow::hideWindow);
        else
            updateDemand();
    } else if (e->type() == QEvent::ActivationChange) {
        if (isVisible() && !isMinimized())
            QTimer::singleShot(50, this, &MainWindow::updateDemand);
    } else if (e->type() == QEvent::WindowBlocked || e->type() == QEvent::WindowUnblocked) {
        modalBlocked = (e->type() == QEvent::WindowBlocked);
        updateBusyMarker();
    }
}
void MainWindow::showEvent(QShowEvent *e)
{
    QMainWindow::showEvent(e);
    updateDemand();
}
void MainWindow::hideEvent(QHideEvent *e)
{
    QMainWindow::hideEvent(e);
    if (!quitting)
        updateDemand();
}
void MainWindow::paintEvent(QPaintEvent *e)
{
    QMainWindow::paintEvent(e);
    if (!deferredFds.isEmpty())
        QTimer::singleShot(0, this, &MainWindow::finishDeferred);
    if (startedNs > 0) {
        if (qEnvironmentVariableIntValue("NFUA_TASKMGR_TIMING")) {
            struct timespec ts;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            const qint64 now = qint64(ts.tv_sec) * 1000000000LL + ts.tv_nsec;
            fprintf(stderr, "nfua-taskmgr: window painted %.1f ms after start\n", (now - startedNs) / 1e6);
        }
        startedNs = 0;
    }
}
bool MainWindow::eventFilter(QObject *o, QEvent *e) { return QMainWindow::eventFilter(o, e); }

// ------------------------------------------------------------------ instance socket
bool MainWindow::listen(const QString &path)
{
    sockPath = path;
    busyPath = path + QStringLiteral(".busy");
    ::unlink(busyPath.toUtf8().constData());
    listenFd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (listenFd < 0)
        return false;
    struct sockaddr_un addr{};
    addr.sun_family = AF_UNIX;
    const QByteArray p = path.toUtf8();
    if (size_t(p.size()) >= sizeof addr.sun_path) {
        ::close(listenFd);
        listenFd = -1;
        return false;
    }
    memcpy(addr.sun_path, p.constData(), p.size());
    ::unlink(p.constData());
    const mode_t old_umask = ::umask(0177);
    const int bound = ::bind(listenFd, reinterpret_cast<struct sockaddr *>(&addr), sizeof addr);
    ::umask(old_umask);
    if (bound != 0 || ::chmod(p.constData(), 0600) != 0 || ::listen(listenFd, 8) != 0) {
        ::unlink(p.constData());
        ::close(listenFd);
        listenFd = -1;
        return false;
    }
    listenNotifier = new QSocketNotifier(listenFd, QSocketNotifier::Read, this);
    connect(listenNotifier, &QSocketNotifier::activated, this, &MainWindow::acceptClient);
    return true;
}

static void writeAll(int fd, const QByteArray &data)
{
    qsizetype done = 0;
    while (done < data.size()) {
        const ssize_t n = ::send(fd, data.constData() + done, data.size() - done, MSG_NOSIGNAL);
        if (n <= 0)
            break;
        done += n;
    }
}

void MainWindow::acceptClient()
{
    for (;;) {
        const int fd = ::accept4(listenFd, nullptr, nullptr, SOCK_CLOEXEC);
        if (fd < 0)
            return;
        struct ucred cred{};
        socklen_t len = sizeof(cred);
        if (::getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &cred, &len) != 0 || len != sizeof(cred) || cred.uid != ::getuid()) {
            ::close(fd);
            continue;
        }
        struct timeval stv{2, 0};
        ::setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &stv, sizeof stv);
        QByteArray line;
        char buf[4096];
        QElapsedTimer readClock;
        readClock.start();
        while (!line.contains('\n') && line.size() < 65536) {
            const int left = int(300 - readClock.elapsed());
            if (left <= 0)
                break;
            struct pollfd pfd{fd, POLLIN, 0};
            if (::poll(&pfd, 1, left) <= 0)
                break;
            const ssize_t n = ::recv(fd, buf, sizeof buf, 0);
            if (n <= 0)
                break;
            line.append(buf, n);
        }
        const QByteArray reply = command(line.trimmed(), fd);
        if (reply.isEmpty())
            continue;                           // answered later (after the window painted)
        writeAll(fd, reply + '\n');
        ::close(fd);
    }
}

void MainWindow::finishDeferred()
{
    const QByteArray reply = "ok shown " + QByteArray::number(qint64(::getpid())) + '\n';
    for (int fd : std::as_const(deferredFds)) {
        writeAll(fd, reply);
        ::close(fd);
    }
    deferredFds.clear();
}

QByteArray MainWindow::command(const QByteArray &line, int replyFd)
{
    const QList<QByteArray> words = line.split(' ');
    const QByteArray cmd = words.value(0);
    const QByteArray pid = QByteArray::number(qint64(::getpid()));
    auto deferShow = [&]() -> QByteArray {
        const bool wasVisible = isVisible() && !isMinimized();
        showWindow();
        if (wasVisible || replyFd == -1)
            return "ok shown " + pid;
        // Answer when the window has really been painted, so the launcher (and the tests)
        // can time "key press to window on screen".
        deferredFds << replyFd;
        QTimer::singleShot(600, this, &MainWindow::finishDeferred);
        return {};
    };
    if (cmd.isEmpty())
        return "error empty command";
    if (cmd == "toggle") {
        if (isVisible() && !isMinimized() && (isActiveWindow() || testMode)) {
            if (U::cfg().flag(QStringLiteral("keepRunning"), true))
                hideWindow();
            else
                QTimer::singleShot(0, this, &MainWindow::quitApp);
            return "ok hidden " + pid;
        }
        return deferShow();
    }
    if (cmd == "show") {
        if (words.size() > 1)
            selectTab(QString::fromLatin1(words[1]));
        return deferShow();
    }
    if (cmd == "hide") {
        hideWindow();
        return "ok hidden " + pid;
    }
    if (cmd == "quit") {
        QTimer::singleShot(0, this, &MainWindow::quitApp);
        return "ok quit " + pid;
    }
    if (cmd == "ping")
        return "ok " + pid;
    if (cmd == "get" || cmd == "set") {
        const QString key = QString::fromUtf8(QByteArray::fromPercentEncoding(words.value(1)));
        if (U::Settings::iniKey(key).isEmpty()) {
            QVariant none;
            return "error " + U::Settings::check(key, QString(), &none).toUtf8();
        }
        if (cmd == "set") {
            const QString err = applySetting(key, QString::fromUtf8(QByteArray::fromPercentEncoding(words.value(2))));
            if (!err.isEmpty())
                return "error " + err.toUtf8();
        }
        return "ok " + U::Settings::text(U::Settings::typed(key, U::cfg().value(U::Settings::iniKey(key)))).toUtf8();
    }
    if (cmd == "status") {
        QJsonObject o;
        o["running"] = true;
        for (const QString &k : U::Settings::keys())
            o[k] = QJsonValue::fromVariant(U::Settings::typed(k, U::cfg().value(U::Settings::iniKey(k))));
        o["fontInUse"] = Theme::fontFamily();               // font "" = the shell's UI font: this is the family it gave
        o["pid"] = qint64(::getpid());
        o["visible"] = isVisible() && !isMinimized();
        o["tab"] = QString::fromLatin1(kTabNames[tabs->currentIndex()]);
        o["speed"] = core.speed();
        o["tray"] = tray != nullptr;
        o["tickMs"] = core.tickMs();
        o["whiteMode"] = Theme::light();
        o["themeMode"] = U::Settings::themeMode();
        o["theme"] = Theme::light() ? QStringLiteral("light") : QStringLiteral("dark");    // what the window shows
        o["theme_which"] = QStringLiteral("apps");
        o["has_light"] = true;
        o["theme_pinned"] = U::Settings::themeMode() != QLatin1String("follow");           // false = follows the shell
        o["rssKb"] = U::fieldValue(U::slurp(QStringLiteral("/proc/self/status")).constData(), "VmRSS");
        o["nice"] = getpriority(PRIO_PROCESS, 0);
        o["protected"] = Apps::protectedStatus();   // the shell-wide list (the library's data/protected.txt) or the fallback
        return QJsonDocument(o).toJson(QJsonDocument::Compact);
    }
    if (cmd == "T" && testMode) {
        QStringList args;
        for (int i = 1; i < words.size(); ++i)
            args << QString::fromUtf8(QByteArray::fromPercentEncoding(words[i]));
        return testCommand(args);
    }
    return "error unknown command";
}

// An option set from outside (`nfua-taskmgr --set KEY VALUE`): the same code as the menus, check marks follow.
// Returns the reason the value is refused, or "".
QString MainWindow::applySetting(const QString &key, const QString &value)
{
    QVariant v;
    const QString err = U::Settings::check(key, value, &v);
    if (!err.isEmpty())
        return err;
    if (key == QLatin1String("font") && v.toString().isEmpty()) {
        setAppFont(QString(), Theme::fontSize());       // the shell's UI font
    } else if (key == QLatin1String("font")) {
        QString family;
        const QStringList all = QFontDatabase::families();
        for (const QString &f : all)
            if (f.compare(v.toString(), Qt::CaseInsensitive) == 0)
                family = f;
        if (family.isEmpty())
            return QStringLiteral("font '%1' is not installed").arg(v.toString());
        setAppFont(family, Theme::fontSize());
    } else if (key == QLatin1String("textSize")) {
        setAppFont(Theme::fontChoice(), v.toDouble());
    } else if (key == QLatin1String("netUnit")) {
        U::setNetUnit(v.toInt());
        restyle();
    } else if (key == QLatin1String("updateSpeed")) {
        core.setSpeed(v.toInt());
        speedActions[v.toInt()]->setChecked(true);
    } else if (key == QLatin1String("graphSpan")) {
        performance->setSpan(v.toInt());
    } else if (key == QLatin1String("themeMode")) {
        setThemeMode(v.toString());
    } else if (key == QLatin1String("whiteMode")) {
        setThemeMode(v.toBool() ? QStringLiteral("light") : QStringLiteral("dark"));
    } else if (key == QLatin1String("searchUrl")) {
        U::cfg().set(key, v.toString());             // read at every Search online
    } else if (key == QLatin1String("defaultTab")) {
        U::cfg().set(key, v.toString());
        if (QAction *a = findChild<QAction *>(QStringLiteral("defaultTab:") + v.toString()))
            a->setChecked(true);
    } else if (QAction *a = findChild<QAction *>(key)) {
        a->setChecked(v.toBool());                 // the menu's own toggle: saves and applies
    } else {
        return QStringLiteral("no menu entry for %1").arg(key);
    }
    U::cfg().saveNow();
    return {};
}

// ------------------------------------------------------------------ test hook
static QJsonObject dialogJson(QWidget *w)
{
    QJsonObject o;
    o["name"] = w->objectName();
    o["title"] = w->windowTitle();
    const QRect fr = w->frameGeometry();
    o["frame"] = QJsonArray{fr.x(), fr.y(), fr.width(), fr.height()};      // with the window manager's frame
    o["modal"] = w->isModal();
    if (auto *mb = qobject_cast<QMessageBox *>(w)) {
        o["text"] = mb->text();
        o["info"] = mb->informativeText();
        o["iconSize"] = mb->style()->pixelMetric(QStyle::PM_MessageBoxIconSize, nullptr, mb);
        o["buttonsHaveIcons"] = mb->style()->styleHint(QStyle::SH_DialogButtonBox_ButtonsHaveIcons, nullptr, mb);
        if (QLayout *lay = mb->layout()) {
            const QMargins m = lay->contentsMargins();
            o["margins"] = QJsonArray{m.left(), m.top(), m.right(), m.bottom()};
        }
        if (auto *box = mb->findChild<QDialogButtonBox *>())
            o["centerButtons"] = box->centerButtons();
    } else {
        QStringList texts;
        const QList<QLabel *> labels = w->findChildren<QLabel *>();
        for (const QLabel *l : labels)
            if (!l->text().isEmpty())
                texts << l->text();
        o["text"] = texts.join(QLatin1Char('\n'));
        if (auto *tree = w->findChild<QTreeWidget *>()) {
            QJsonArray rows;
            std::function<void(QTreeWidgetItem *, int)> walk = [&](QTreeWidgetItem *it, int depth) {
                QJsonObject r;
                r["depth"] = depth;
                r["pid"] = it->data(0, Qt::UserRole).toInt();
                r["c0"] = it->text(0);
                r["c1"] = it->text(1);
                rows.append(r);
                for (int i = 0; i < it->childCount(); ++i)
                    walk(it->child(i), depth + 1);
            };
            for (int i = 0; i < tree->topLevelItemCount(); ++i)
                walk(tree->topLevelItem(i), 0);
            o["tree"] = rows;
        }
        QJsonArray checks;
        const QList<QCheckBox *> boxes = w->findChildren<QCheckBox *>();
        for (const QCheckBox *b : boxes) {
            QJsonObject c;
            c["name"] = b->objectName();
            c["text"] = b->text();
            c["checked"] = b->isChecked();
            checks.append(c);
        }
        o["checks"] = checks;
    }
    QJsonArray buttons;
    const QList<QPushButton *> bs = w->findChildren<QPushButton *>();
    for (const QPushButton *b : bs) {
        QJsonObject bo;
        bo["name"] = b->objectName();
        bo["text"] = b->text();
        bo["enabled"] = b->isEnabled();
        buttons.append(bo);
    }
    o["buttons"] = buttons;
    return o;
}

// ---- test helpers for the menus: what a menu's rows measure, and a picture of it
static QJsonObject menuRows(QMenu *m)
{
    QJsonObject o;
    o["width"] = m->width();
    o["height"] = m->height();
    QJsonArray rows;
    for (QAction *a : m->actions()) {
        const QRect r = m->actionGeometry(a);
        QJsonObject j;
        j["text"] = a->text();
        j["sep"] = a->isSeparator();
        j["check"] = a->isCheckable();
        j["sub"] = a->menu() != nullptr;
        j["key"] = a->shortcut().toString();
        j["rect"] = QJsonArray{r.x(), r.y(), r.width(), r.height()};
        rows.append(j);
    }
    o["rows"] = rows;
    return o;
}
namespace {
// Photographs the next menu that pops up (a context menu run with exec) and closes it again.
class MenuCamera : public QObject {
public:
    using QObject::QObject;
    QString file, pick;                             // pick: choose this entry instead of closing the menu
    QJsonObject result;
    bool eventFilter(QObject *o, QEvent *e) override
    {
        if (e->type() == QEvent::Show && !file.isEmpty())
            if (auto *m = qobject_cast<QMenu *>(o)) {
                const QString to = file, choose = pick;
                file.clear();
                pick.clear();
                QTimer::singleShot(60, m, [this, m, to, choose] {
                    result = menuRows(m);
                    result["saved"] = m->grab().save(to);
                    result["name"] = m->objectName();
                    QAction *chosen = nullptr;
                    QMenu *subTarget = nullptr;
                    QAction *subChosen = nullptr;
                    for (QAction *a : m->actions())
                        if (!choose.isEmpty() && a->text() == choose && a->isEnabled()) {
                            chosen = a;
                            break;
                        }
                    if (!chosen && choose.contains(QLatin1Char('/'))) {
                        const QString subName = choose.section(QLatin1Char('/'), 0, 0);
                        const QString itemName = choose.section(QLatin1Char('/'), 1);
                        for (QAction *a : m->actions())
                            if (a->text() == subName && a->isEnabled() && a->menu()) {
                                chosen = a;
                                subTarget = a->menu();
                                for (QAction *sa : subTarget->actions())
                                    if (sa->text() == itemName && sa->isEnabled()) {
                                        subChosen = sa;
                                        break;
                                    }
                                break;
                            }
                        result["picked"] = subChosen != nullptr;
                    } else {
                        result["picked"] = chosen != nullptr;
                    }
                    if (subTarget && subChosen) {
                        m->setActiveAction(chosen);
                        QKeyEvent right(QEvent::KeyPress, Qt::Key_Right, Qt::NoModifier);
                        QApplication::sendEvent(m, &right);
                        QTimer::singleShot(40, subTarget, [subTarget, subChosen] {
                            subTarget->setActiveAction(subChosen);
                            QKeyEvent press(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier);
                            QApplication::sendEvent(subTarget, &press);
                        });
                    } else if (chosen) {                   // as the user does it: highlight, then Return
                        m->setActiveAction(chosen);
                        QKeyEvent press(QEvent::KeyPress, Qt::Key_Return, Qt::NoModifier);
                        QApplication::sendEvent(m, &press);
                    } else {
                        m->close();
                    }
                });
            }
        return false;
    }
};
MenuCamera *menuCamera()
{
    static MenuCamera *c = nullptr;
    if (!c) {
        c = new MenuCamera(qApp);
        qApp->installEventFilter(c);
    }
    return c;
}
}

static QList<QWidget *> openDialogs(QWidget *main)
{
    QList<QWidget *> out;
    const QWidgetList tops = QApplication::topLevelWidgets();
    for (QWidget *w : tops)
        if (w != main && w->isVisible() && (qobject_cast<QDialog *>(w) != nullptr))
            out << w;
    return out;
}

QByteArray MainWindow::testCommand(const QStringList &args)
{
    const QString cmd = args.value(0);
    QJsonObject out;
    out["ok"] = true;
    if (cmd == QLatin1String("dump")) {
        out["visible"] = isVisible() && !isMinimized();
        out["obscured"] = windowObscured || fullscreenCovered;
        out["effectiveVisible"] = effectivelyVisible();
        out["activeJobs"] = Act::activeBackgroundJobs();
        out["trayIconSets"] = trayIconSets;
        out["trayTipSets"] = trayTipSets;
        out["tab"] = QString::fromLatin1(kTabNames[tabs->currentIndex()]);
        out["fewer"] = fewer;
        out["summary"] = summary;
        out["menuBar"] = menuBar()->isVisible();
        out["size"] = QJsonArray{width(), height()};
        out["frame"] = QJsonArray{frameGeometry().x(), frameGeometry().y(), frameGeometry().width(), frameGeometry().height()};
        if (const QScreen *sc = screen())
            out["workArea"] = QJsonArray{sc->availableGeometry().x(), sc->availableGeometry().y(), sc->availableGeometry().width(), sc->availableGeometry().height()};
        out["speed"] = core.speed();
        out["whiteMode"] = Theme::light();
        out["themeMode"] = U::Settings::themeMode();
        out["shellTheme"] = QJsonObject{{"light", U::ShellTheme::light()}, {"accent", U::ShellTheme::accent()},
                                        {"file", U::ShellTheme::file()}, {"envPinned", U::ShellTheme::envPinned()}};
        out["font"] = Theme::fontFamily();
        out["fontChoice"] = Theme::fontChoice();             // "" = the shell's UI font
        out["shellFont"] = Theme::shellUiFamily();
        out["fontSize"] = Theme::fontSize();
        out["netUnit"] = U::netUnit();
        out["onTop"] = bool(windowFlags() & Qt::WindowStaysOnTopHint);
        out["tray"] = tray != nullptr;
        out["trayTip"] = tray ? tray->toolTip() : QString();
        out["tickMs"] = core.tickMs();                              // the sampler's interval now (0 = stopped)
        out["gpuLive"] = core.snap ? core.snap->gpuLive : true;     // GPU 0 read at every tick (tooltip figure)
        out["search"] = search->text();
        out["underlines"] = Theme::underlines();
        out["region"] = QJsonObject{{"numbers", U::Region::numbersName()}, {"dates", U::Region::datesName()}, {"file", U::Region::file()},
                                    {"numbersLocale", U::Region::numbersLocale()}, {"datesLocale", U::Region::datesLocale()}};
        QJsonObject f;
        f["label"] = actionButton->text();
        f["enabled"] = actionButton->isEnabled();
        f["visible"] = actionButton->isVisible();
        f["mode"] = modeButton->text();
        f["bar"] = footer->isVisible();
        f["servicesLink"] = servicesLink->isVisible();
        f["resmonLink"] = QJsonObject{{"visible", resmonLink->isVisible()}, {"enabled", resmonLink->isEnabled()},
                                      {"text", resmonLink->text()}, {"tip", resmonLink->toolTip()},
                                      {"args", QJsonArray::fromStringList(Act::resourceMonitorArgs(performance->currentPage()))}};
        QJsonArray spanChoices;
        for (const auto &s : kSpanPills)
            spanChoices.append(QString::fromLatin1(s.text));
        f["spanPill"] = QJsonObject{{"visible", perfSpanPill->isVisible()}, {"text", perfSpanPill->text()}, {"choices", spanChoices}};
        f["speedPill"] = QJsonObject{{"visible", perfSpeedPill->isVisible()}, {"text", perfSpeedPill->text()}};
        out["footer"] = f;
        if (fewer) {
            QJsonArray rows;
            for (int i = 0; i < fewerList->count(); ++i) {
                QJsonObject r;
                r["name"] = fewerList->item(i)->text();
                r["key"] = fewerList->item(i)->data(Qt::UserRole).toString();
                rows.append(r);
            }
            out["apps"] = rows;
        } else {
            out["data"] = currentTab()->dump();
        }
        QJsonArray dialogs;
        for (QWidget *w : openDialogs(this))
            dialogs.append(dialogJson(w));
        out["dialogs"] = dialogs;
        QJsonObject st;
        st["maxGapMs"] = double(maxGapMs);
        st["worstUpdateUs"] = double(core.worstUpdateUs);
        st["scanMs"] = core.snap ? core.snap->scanMs : 0;
        st["procs"] = core.snap ? int(core.snap->procs.size()) : 0;
        st["snapshotMs"] = core.snap ? double(core.snap->timeMs) : 0;
        st["rssKb"] = double(U::fieldValue(U::slurp(QStringLiteral("/proc/self/status")).constData(), "VmRSS"));
        // GPU 0 (the tests' hang / loss checks), then every GPU
        const GpuStats *g0 = core.snap ? core.snap->sys.firstGpu() : nullptr;
        st["gpuPresent"] = g0 ? g0->present : false;
        st["gpuAlive"] = g0 ? g0->alive : false;
        st["gpuError"] = g0 ? g0->error : QString();
        QJsonArray gpus;
        if (core.snap)
            for (const GpuStats &g : core.snap->sys.gpus) {
                QJsonObject j;
                j["id"] = g.id;
                j["index"] = g.index;
                j["name"] = g.name;
                j["driver"] = g.driver;
                j["slot"] = g.slot;
                j["nvml"] = g.nvml;
                j["present"] = g.present;
                j["alive"] = g.alive;
                j["sleep"] = g.sleep;
                j["fresh"] = g.fresh;
                j["has"] = int(g.has);
                j["util3d"] = g.util3d;
                j["procs"] = int(g.procs.size());
                gpus.append(j);
            }
        st["gpus"] = gpus;
        st["nice"] = getpriority(PRIO_PROCESS, 0);
        const struct mallinfo2 mi = mallinfo2();
        st["heapUsedKb"] = double(mi.uordblks / 1024);
        st["heapFreeKb"] = double(mi.fordblks / 1024);
        st["heapMmapKb"] = double(mi.hblkhd / 1024);
        out["stats"] = st;
    } else if (cmd == QLatin1String("tab")) {
        selectTab(args.value(1));
    } else if (cmd == QLatin1String("fewer")) {
        setFewer(args.value(1) != QLatin1String("0"));
    } else if (cmd == QLatin1String("speed")) {
        core.setSpeed(args.value(1).toInt());
    } else if (cmd == QLatin1String("refresh")) {
        core.refreshNow();
    } else if (cmd == QLatin1String("filter")) {
        search->setText(args.mid(1).join(QLatin1Char(' ')));
    } else if (cmd == QLatin1String("resize")) {
        resize(args.value(1).toInt(), args.value(2).toInt());
    } else if (cmd == QLatin1String("resetstats")) {
        maxGapMs = 0;
        core.worstUpdateUs = 0;
        stallClock.restart();
    } else if (cmd == QLatin1String("probe")) {
        // The stall probe itself costs CPU (250 wake-ups a second): off for CPU measurements.
        if (stallTimer) {
            if (args.value(1) == QLatin1String("0"))
                stallTimer->stop();
            else
                stallTimer->start(4);
            stallClock.restart();
        }
    } else if (cmd == QLatin1String("option")) {
        QAction *a = findChild<QAction *>(args.value(1));
        if (args.value(1) == QLatin1String("whiteMode"))
            setThemeMode(args.value(2) != QLatin1String("0") ? QStringLiteral("light") : QStringLiteral("dark"));
        else if (a)
            a->setChecked(args.value(2) != QLatin1String("0"));
        out["ok"] = a != nullptr || args.value(1) == QLatin1String("whiteMode");
    } else if (cmd == QLatin1String("font")) {       // font <family> <pt>
        setAppFont(args.value(1), args.value(2).toDouble());
    } else if (cmd == QLatin1String("netunit")) {
        U::setNetUnit(args.value(1).toInt());
        restyle();
    } else if (cmd == QLatin1String("clipboard")) {
        out["text"] = QGuiApplication::clipboard()->text();
    } else if (cmd == QLatin1String("serviceslink")) {
        out["ok"] = servicesLink->isVisible();
        if (servicesLink->isVisible())
            QTimer::singleShot(0, servicesLink, &QPushButton::click);
    } else if (cmd == QLatin1String("resmonlink")) {
        out["ok"] = resmonLink->isVisible() && resmonLink->isEnabled();
        if (out["ok"].toBool())
            QTimer::singleShot(0, resmonLink, &QPushButton::click);
    } else if (cmd == QLatin1String("footer")) {
        QTimer::singleShot(0, actionButton, &QPushButton::click);
    } else if (cmd == QLatin1String("fewerselect")) {
        bool found = false;
        for (int i = 0; i < fewerList->count(); ++i)
            if (fewerList->item(i)->data(Qt::UserRole).toString() == args.value(1)) {
                fewerList->setCurrentRow(i);
                found = true;
            }
        out["ok"] = found;
    } else if (cmd == QLatin1String("tabcmd")) {
        out["ok"] = currentTab()->testCommand(args.value(1), args.mid(2));
    } else if (cmd == QLatin1String("run")) {
        QTimer::singleShot(0, this, [this] { Act::runNewTask(this); });
    } else if (cmd == QLatin1String("settext")) {
        // settext <dialog> <widget> <text>: type into a dialog's input
        bool ok = false;
        for (QWidget *w : openDialogs(this))
            if (w->objectName() == args.value(1))
                if (auto *box = w->findChild<QComboBox *>(args.value(2))) {
                    box->setCurrentText(args.mid(3).join(QLatin1Char(' ')));
                    ok = true;
                }
        out["ok"] = ok;
    } else if (cmd == QLatin1String("menushot")) {   // menushot <File|Options/Font|tray|...> <file>: picture + row sizes of a menu
        QMenu *m = nullptr;
        const QStringList path = args.value(1).split(QLatin1Char('/'));
        if (path.value(0) == QLatin1String("tray")) {
            m = tray ? tray->contextMenu() : nullptr;
        } else {
            QList<QAction *> level = menuBar()->actions();
            for (const QString &name : path) {
                QMenu *next = nullptr;
                for (QAction *a : std::as_const(level))
                    if (a->menu() && QString(a->text()).remove(QLatin1Char('&')) == name)
                        next = a->menu();
                m = next;
                if (!m)
                    break;
                emit m->aboutToShow();
                level = m->actions();
            }
        }
        out["ok"] = m != nullptr;
        if (m) {
            m->ensurePolished();
            m->adjustSize();
            out["menu"] = menuRows(m);
            out["saved"] = m->grab().save(args.value(2));
        }
    } else if (cmd == QLatin1String("context")) {    // context <file> [entry] [row key]: right-click the current tab's first row
                                                     // (Processes: or the row with that key), photograph the menu (and choose entry)
        QWidget *target = nullptr;
        QPoint pos(Theme::P(60), Theme::P(10));
        if (tabs->currentWidget() == performance) {
            target = performance->findChild<SideList *>();
        } else if (auto *v = tabs->currentWidget()->findChild<QAbstractItemView *>()) {
            target = v->viewport();
            QModelIndex first = v->model() ? v->model()->index(0, 0, v->rootIndex()) : QModelIndex();
            if (tabs->currentWidget() == processes && first.isValid() && v->model()->rowCount(first) > 0)
                first = v->model()->index(0, 0, first);          // below the "Apps" heading: a real row
            if (tabs->currentWidget() == processes && !args.value(3).isEmpty()) {
                auto *gm = qobject_cast<GroupModel *>(v->model());
                Node *keyed = gm ? gm->find(args.value(3)) : nullptr;
                first = keyed ? gm->indexOf(keyed) : QModelIndex();
                if (!keyed)
                    target = nullptr;
                else
                    v->scrollTo(first);
            }
            if (first.isValid()) {
                v->setCurrentIndex(first);
                pos = QPoint(Theme::P(60), v->visualRect(first).center().y());
            }
        }
        out["ok"] = target != nullptr;
        if (target) {
            menuCamera()->result = QJsonObject();
            menuCamera()->file = args.value(1);
            menuCamera()->pick = args.value(2);
            QApplication::postEvent(target, new QContextMenuEvent(QContextMenuEvent::Mouse, pos, target->mapToGlobal(pos)));
        }
    } else if (cmd == QLatin1String("contextresult")) {
        out["menu"] = menuCamera()->result;
        out["ok"] = !menuCamera()->result.isEmpty();
    } else if (cmd == QLatin1String("texts")) {      // every text the current tab shows (labels, cells, tool tips, the device list)
        QJsonArray all;
        for (const QLabel *l : findChildren<QLabel *>())
            if (l->isVisible() && !l->text().isEmpty())
                all.append(l->text());
        for (const QAbstractItemView *v : tabs->currentWidget()->findChildren<QAbstractItemView *>()) {
            const QAbstractItemModel *m = v->model();
            if (!m)
                continue;
            for (int c = 0; c < m->columnCount(); ++c)
                all.append(m->headerData(c, Qt::Horizontal, Qt::DisplayRole).toString());
            QList<QModelIndex> parents{v->rootIndex()};
            int budget = 400;
            while (!parents.isEmpty() && budget > 0) {
                const QModelIndex parent = parents.takeFirst();
                for (int r = 0; r < m->rowCount(parent) && budget > 0; ++r, --budget) {
                    for (int c = 0; c < m->columnCount(parent); ++c) {
                        const QModelIndex i = m->index(r, c, parent);
                        const QString t = i.data(Qt::DisplayRole).toString(), tip = i.data(Qt::ToolTipRole).toString();
                        if (!t.isEmpty())
                            all.append(t);
                        if (!tip.isEmpty() && c > 0)             // (first-column tips are command lines: not ours)
                            all.append(tip);
                    }
                    parents.append(m->index(r, 0, parent));
                }
            }
        }
        if (const auto *sl = performance->findChild<SideList *>(); sl && tabs->currentWidget() == performance)
            for (const SideItem &it : sl->items) {
                all.append(sl->shownLine1(it));
                all.append(it.line2);
            }
        out["texts"] = all;
    } else if (cmd == QLatin1String("popup")) {      // the menu that is open right now
        const auto *m = qobject_cast<QMenu *>(QApplication::activePopupWidget());
        out["ok"] = m != nullptr;
        out["title"] = m ? m->title() : QString();
    } else if (cmd == QLatin1String("underline")) {  // underline 0|1: as if Alt navigation ended / began
        Theme::setUnderlines(args.value(1) == QLatin1String("1"));
    } else if (cmd == QLatin1String("searchgeo")) {  // where the search box is inside the window
        const QPoint tl = search->mapTo(this, QPoint(0, 0));
        out["visible"] = search->isVisible();
        out["rect"] = QJsonArray{tl.x(), tl.y(), search->width(), search->height()};
        out["window"] = QJsonArray{width(), height()};
        out["min"] = QJsonArray{minimumSizeHint().width(), minimumWidth()};
        if (const QWidget *bar = tabs->findChild<QTabBar *>())
            out["tabBarRight"] = bar->mapTo(this, QPoint(bar->width(), 0)).x();
        QJsonArray kids;
        for (const QWidget *k : search->findChildren<QWidget *>())
            if (k->isVisible()) {
                const QPoint p = k->mapTo(this, QPoint(0, 0));
                kids.append(QJsonArray{p.x(), p.y(), k->width(), k->height()});
            }
        out["parts"] = kids;
    } else if (cmd == QLatin1String("checked")) {    // checked <action name>: a menu check mark
        // (the old switch "whiteMode" / "themeMode:white" maps to Options > Theme > Light)
        QString actName = args.value(1);
        if (actName == QLatin1String("whiteMode") || actName == QLatin1String("themeMode:white"))
            actName = QStringLiteral("themeMode:light");
        const QAction *a = findChild<QAction *>(actName);
        out["ok"] = a != nullptr;
        out["checked"] = a && a->isChecked();
    } else if (cmd == QLatin1String("check")) {
        bool ok = false;
        for (QWidget *w : openDialogs(this))
            if (w->objectName() == args.value(1))
                if (auto *box = w->findChild<QCheckBox *>(args.value(2))) {
                    box->setChecked(args.value(3) != QLatin1String("0"));
                    ok = true;
                }
        out["ok"] = ok;
    } else if (cmd == QLatin1String("answer")) {
        // answer <dialog name> <yes|no|button name>: only ever a named dialog, never "whatever is open"
        bool ok = false;
        for (QWidget *w : openDialogs(this)) {
            if (w->objectName() != args.value(1))
                continue;
            if (auto *b = w->findChild<QPushButton *>(args.value(2))) {
                QTimer::singleShot(0, b, &QPushButton::click);
                ok = true;
            } else if (args.value(2) == QLatin1String("close")) {
                QTimer::singleShot(0, w, &QWidget::close);
                ok = true;
            }
            break;
        }
        out["ok"] = ok;
    } else if (cmd == QLatin1String("indicators")) {  // indicators <file>: every check box / radio state, in the app's own style
        QWidget panel;
        panel.setObjectName(QStringLiteral("central"));
        panel.setAttribute(Qt::WA_StyledBackground, true);
        auto *grid = new QGridLayout(&panel);
        grid->setContentsMargins(Theme::P(10), Theme::P(10), Theme::P(10), Theme::P(10));
        grid->setHorizontalSpacing(Theme::P(30));
        const struct { const char *text; bool on, enabled; } boxes[] = {{"Unticked", false, true}, {"Ticked", true, true}, {"Disabled", false, false}, {"Disabled ticked", true, false}};
        int row = 0;
        for (const auto &b : boxes) {
            auto *c = new QCheckBox(QString::fromLatin1(b.text));
            c->setChecked(b.on);
            c->setEnabled(b.enabled);
            grid->addWidget(c, row++, 0);
        }
        for (int col = 1; col <= 2; ++col) {
            auto *group = new QButtonGroup(&panel);
            for (int i = 0; i < 2; ++i) {
                auto *r = new QRadioButton(QStringLiteral("Radio %1%2").arg(i ? QStringLiteral("two") : QStringLiteral("one"), col == 2 ? QStringLiteral(" (off)") : QString()));
                group->addButton(r);
                r->setChecked(i == 0);
                r->setEnabled(col == 1);
                grid->addWidget(r, i, col);
            }
        }
        panel.adjustSize();
        out["ok"] = panel.grab().save(args.value(1));
    } else if (cmd == QLatin1String("screenshot")) { // screenshot <file>: the window as the X server shows it (what was really painted)
        QScreen *scr = screen();
        out["ok"] = scr && scr->grabWindow(winId()).save(args.value(1));
    } else if (cmd == QLatin1String("stall")) {       // stall <ms>: test hook for non-killable busy instances
        const int ms = qBound(0, args.value(1).toInt(), 10000);
        if (ms > 0)
            QTimer::singleShot(10, this, [ms] { QThread::msleep(static_cast<unsigned long>(ms)); });
    } else if (cmd == QLatin1String("shot")) {
        QWidget *target = this;
        for (QWidget *w : openDialogs(this))
            if (w->objectName() == args.value(2))
                target = w;
        out["ok"] = target->grab().save(args.value(1));
    } else {
        out["ok"] = false;
        out["error"] = QStringLiteral("unknown test command");
    }
    return QJsonDocument(out).toJson(QJsonDocument::Compact);
}
