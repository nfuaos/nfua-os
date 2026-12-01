// Taskbar windows of the X session (own xcb connection, independent of Qt's).
#pragma once
#include <QPixmap>
#include <QRect>
#include <QString>
#include <QVector>

struct WinInfo {
    quint32 id = 0;
    int pid = 0;
    QString title, wmClass;     // wmClass = class part of WM_CLASS, lower case
    bool minimized = false;
};

class XWins {
public:
    XWins();
    ~XWins();
    bool ok() const { return conn != nullptr; }
    QVector<WinInfo> list();                        // normal windows shown on a taskbar
    QPixmap icon(quint32 window, int px, qreal dpr);   // _NET_WM_ICON, cached per window
    void activate(quint32 window);
    void closeWindow(quint32 window);               // polite _NET_CLOSE_WINDOW
    void minimize(quint32 window);
    void toggleMaximize(quint32 window, bool on);
    quint32 activeWindow();
    // True when another process's active fullscreen (or monitor-covering) window covers ownWindow.
    bool otherFullscreenActive(quint32 ownWindow, const QRect &screenGeo = QRect());
    void forget(const QVector<WinInfo> &alive);     // drop cached icons of closed windows
private:
    quint32 atom(const char *name);
    void drainEvents();
    void clientMessage(quint32 window, quint32 type, quint32 d0, quint32 d1 = 0, quint32 d2 = 0, quint32 d3 = 0);
    struct xcb_connection_t *conn = nullptr;
    quint32 root = 0;
    quint32 aClientList = 0, aPid = 0, aName = 0, aUtf8 = 0, aType = 0, aState = 0, aSkip = 0, aHidden = 0, aIcon = 0,
            aActive = 0, aClose = 0, aChangeState = 0, aMaxV = 0, aMaxH = 0, aFullscreen = 0,
            aTypeNormal = 0, aTypeDialog = 0, aTypeDesktop = 0, aTypeDock = 0;
    QHash<quint64, QPixmap> icons;
};
