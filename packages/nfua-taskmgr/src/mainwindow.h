#pragma once
#include "tabs.h"
#include <QAbstractNativeEventFilter>
#include <QMainWindow>
#include <QSystemTrayIcon>
#include <memory>

class QListWidget;
class QTabWidget;
class QLineEdit;
class QPushButton;
class QSocketNotifier;
class QDBusServiceWatcher;

struct Ring;
// The tray meter at s x s device pixels: 1 px frame, 1 px inner margin, the CPU history as bars
// that fill the whole inner width, newest on the right (also used by --tray-render for the tests).
QPixmap trayMeter(int s, const Ring &cpu);

class MainWindow : public QMainWindow {
    Q_OBJECT
public:
    void shellFontChanged();                       // the library named another shell UI font: restyle if it is in use
    explicit MainWindow(Core &core);
    ~MainWindow() override;
    // Commands from a second launch (or the tests) over the instance socket. Returns the reply;
    // an empty reply means "answer later" (deferred until the window has painted).
    QByteArray command(const QByteArray &line, int replyFd);
    void showWindow();
    void hideWindow();
    void updateDemand();
    void switchToWindow(quint32 w);              // "Switch to": activate W; Options > Minimize on use minimizes this window
    void quitApp();
    void saveAll();
    bool listen(const QString &socketPath);
    static QString socketPath();
    qint64 startedNs = 0;                       // for the start-up timing line
protected:
    void closeEvent(QCloseEvent *e) override;
    void changeEvent(QEvent *e) override;
    void showEvent(QShowEvent *e) override;
    void hideEvent(QHideEvent *e) override;
    void paintEvent(QPaintEvent *e) override;
    bool eventFilter(QObject *o, QEvent *e) override;
private:
    void buildMenus();
    void onUpdated();
    void updateFooter();
    void updatePerfPills();
    void setFewer(bool on);
    void setSummary(int mode);
    void setAlwaysOnTop(bool on);
    void setWhiteMode(bool on);
    void setThemeMode(const QString &mode);        // follow | dark | light: saved, menu ticked, look applied
    void applyThemeMode();
    void restyle();                                // after a colour / font / unit change: everything redrawn
    void setAppFont(const QString &family, double pointSize);
    void setTray(bool on);
    void updateTray();
    void refreshFewer();
    void endFewer();
    Tab *currentTab() const;
    void selectTab(const QString &name);
    QByteArray testCommand(const QStringList &args);
    void acceptClient();
    void finishDeferred();
    void ensureVisibilityWatch();
    void updateBusyMarker();
    bool effectivelyVisible() const;

    Core &core;
    QTabWidget *tabs = nullptr;
    QStackedWidget *modeStack = nullptr;
    QListWidget *fewerList = nullptr;
    QWidget *footer = nullptr;
    QPushButton *modeButton = nullptr, *actionButton = nullptr, *servicesLink = nullptr, *resmonLink = nullptr,
                *perfSpanPill = nullptr, *perfSpeedPill = nullptr;
    QLineEdit *search = nullptr;
    ProcessesTab *processes = nullptr;
    PerformanceTab *performance = nullptr;
    HistoryTab *historyTab = nullptr;
    StartupTab *startup = nullptr;
    UsersTab *usersTab = nullptr;
    DetailsTab *details = nullptr;
    ServicesTab *services = nullptr;
    QSystemTrayIcon *tray = nullptr;
    QDBusServiceWatcher *trayWatcher = nullptr;
    bool traySni = false;
    QString applySetting(const QString &key, const QString &value);
    QAction *topAction = nullptr, *groupAction = nullptr;
    QVector<QAction *> speedActions;
    bool fewer = false, quitting = false, testMode = false;
    bool windowObscured = false, fullscreenCovered = false, modalBlocked = false;
    quint32 watchedWinId = 0;
    QTimer *obscuredPollTimer = nullptr;
    std::unique_ptr<QAbstractNativeEventFilter> x11Filter;
    int summary = 0;
    int listenFd = -1;
    QSocketNotifier *listenNotifier = nullptr;
    QVector<int> deferredFds;
    QString sockPath, busyPath;
    float trayDrawn = -100;
    qint64 trayAt = 0;
    QByteArray lastTrayPixels;
    QString lastTrayTip;
    int trayIconSets = 0, trayTipSets = 0;
    // stall detector (tests / NFUA_TASKMGR_STALL_LOG)
    QTimer *stallTimer = nullptr;
    QElapsedTimer stallClock;
    qint64 maxGapMs = 0;
};
