#include "xwins.h"
#include <QImage>
#include <cstdlib>
#include <cstring>
#include <unistd.h>
#include <xcb/xcb.h>

XWins::XWins()
{
    if (qEnvironmentVariableIsEmpty("DISPLAY"))
        return;
    int screen = 0;
    conn = xcb_connect(nullptr, &screen);
    if (!conn || xcb_connection_has_error(conn)) {
        if (conn)
            xcb_disconnect(conn);
        conn = nullptr;
        return;
    }
    xcb_screen_iterator_t it = xcb_setup_roots_iterator(xcb_get_setup(conn));
    for (int i = 0; i < screen && it.rem; ++i)
        xcb_screen_next(&it);
    if (!it.rem) {
        xcb_disconnect(conn);
        conn = nullptr;
        return;
    }
    root = it.data->root;
    aClientList = atom("_NET_CLIENT_LIST");
    aPid = atom("_NET_WM_PID");
    aName = atom("_NET_WM_NAME");
    aUtf8 = atom("UTF8_STRING");
    aType = atom("_NET_WM_WINDOW_TYPE");
    aState = atom("_NET_WM_STATE");
    aSkip = atom("_NET_WM_STATE_SKIP_TASKBAR");
    aHidden = atom("_NET_WM_STATE_HIDDEN");
    aIcon = atom("_NET_WM_ICON");
    aActive = atom("_NET_ACTIVE_WINDOW");
    aClose = atom("_NET_CLOSE_WINDOW");
    aChangeState = atom("WM_CHANGE_STATE");
    aMaxV = atom("_NET_WM_STATE_MAXIMIZED_VERT");
    aMaxH = atom("_NET_WM_STATE_MAXIMIZED_HORZ");
    aFullscreen = atom("_NET_WM_STATE_FULLSCREEN");
    aTypeNormal = atom("_NET_WM_WINDOW_TYPE_NORMAL");
    aTypeDialog = atom("_NET_WM_WINDOW_TYPE_DIALOG");
    aTypeDesktop = atom("_NET_WM_WINDOW_TYPE_DESKTOP");
    aTypeDock = atom("_NET_WM_WINDOW_TYPE_DOCK");
}
XWins::~XWins()
{
    if (conn)
        xcb_disconnect(conn);
}

void XWins::drainEvents()
{
    if (!conn)
        return;
    while (xcb_generic_event_t *ev = xcb_poll_for_event(conn))
        free(ev);
}

quint32 XWins::atom(const char *name)
{
    xcb_intern_atom_reply_t *r = xcb_intern_atom_reply(conn, xcb_intern_atom(conn, 0, static_cast<uint16_t>(strlen(name)), name), nullptr);
    const quint32 a = r ? r->atom : 0;
    free(r);
    return a;
}

QVector<WinInfo> XWins::list()
{
    QVector<WinInfo> out;
    if (!conn)
        return out;
    if (xcb_connection_has_error(conn))
        return out;
    drainEvents();
    xcb_get_property_reply_t *lr = xcb_get_property_reply(conn, xcb_get_property(conn, 0, root, aClientList, XCB_ATOM_WINDOW, 0, 4096), nullptr);
    if (!lr)
        return out;
    const int n = xcb_get_property_value_length(lr) / 4;
    const auto *wins = static_cast<const quint32 *>(xcb_get_property_value(lr));
    struct Cookies { xcb_get_property_cookie_t pid, name, cls, type, state; };
    QVector<Cookies> ck(n);
    for (int i = 0; i < n; ++i) {               // all requests first: one round trip in total
        ck[i].pid = xcb_get_property(conn, 0, wins[i], aPid, XCB_ATOM_CARDINAL, 0, 1);
        ck[i].name = xcb_get_property(conn, 0, wins[i], aName, aUtf8, 0, 256);
        ck[i].cls = xcb_get_property(conn, 0, wins[i], XCB_ATOM_WM_CLASS, XCB_ATOM_STRING, 0, 64);
        ck[i].type = xcb_get_property(conn, 0, wins[i], aType, XCB_ATOM_ATOM, 0, 8);
        ck[i].state = xcb_get_property(conn, 0, wins[i], aState, XCB_ATOM_ATOM, 0, 16);
    }
    for (int i = 0; i < n; ++i) {
        WinInfo w;
        w.id = wins[i];
        bool show = true;
        if (auto *r = xcb_get_property_reply(conn, ck[i].pid, nullptr)) {
            if (xcb_get_property_value_length(r) >= 4)
                w.pid = static_cast<int>(*static_cast<const quint32 *>(xcb_get_property_value(r)));
            free(r);
        }
        if (auto *r = xcb_get_property_reply(conn, ck[i].name, nullptr)) {
            w.title = QString::fromUtf8(static_cast<const char *>(xcb_get_property_value(r)), xcb_get_property_value_length(r));
            free(r);
        }
        if (auto *r = xcb_get_property_reply(conn, ck[i].cls, nullptr)) {
            const QByteArray raw(static_cast<const char *>(xcb_get_property_value(r)), xcb_get_property_value_length(r));
            const QList<QByteArray> parts = raw.split('\0');
            w.wmClass = QString::fromLatin1(parts.size() > 1 && !parts[1].isEmpty() ? parts[1] : parts.value(0)).toLower();
            free(r);
        }
        if (auto *r = xcb_get_property_reply(conn, ck[i].type, nullptr)) {
            const int k = xcb_get_property_value_length(r) / 4;
            const auto *a = static_cast<const quint32 *>(xcb_get_property_value(r));
            if (k > 0 && a[0] != aTypeNormal && a[0] != aTypeDialog)
                show = false;
            free(r);
        }
        if (auto *r = xcb_get_property_reply(conn, ck[i].state, nullptr)) {
            const int k = xcb_get_property_value_length(r) / 4;
            const auto *a = static_cast<const quint32 *>(xcb_get_property_value(r));
            for (int j = 0; j < k; ++j) {
                if (a[j] == aSkip)
                    show = false;
                if (a[j] == aHidden)
                    w.minimized = true;
            }
            free(r);
        }
        if (show && w.pid > 0)
            out.append(w);
    }
    free(lr);
    return out;
}

QPixmap XWins::icon(quint32 window, int px, qreal dpr)
{
    const quint64 key = (quint64(window) << 16) | quint64(px * dpr);
    auto it = icons.constFind(key);
    if (it != icons.constEnd())
        return *it;
    QPixmap pm;
    if (conn) {
        // Up to 256x256 plus smaller sizes; pick the smallest one that is big enough.
        auto *r = xcb_get_property_reply(conn, xcb_get_property(conn, 0, window, aIcon, XCB_ATOM_CARDINAL, 0, 120000), nullptr);
        if (r) {
            const int len = xcb_get_property_value_length(r) / 4;
            const auto *d = static_cast<const quint32 *>(xcb_get_property_value(r));
            const int want = int(px * dpr);
            int best = -1, bestW = 0;
            for (int i = 0; i + 2 <= len;) {
                const int w = static_cast<int>(d[i]), h = static_cast<int>(d[i + 1]);
                if (w <= 0 || h <= 0 || w > 1024 || h > 1024 || i + 2 + w * h > len)
                    break;
                if (best < 0 || (bestW < want && w > bestW) || (w >= want && w < bestW)) {
                    best = i;
                    bestW = w;
                }
                i += 2 + w * h;
            }
            if (best >= 0) {
                const int w = static_cast<int>(d[best]), h = static_cast<int>(d[best + 1]);
                QImage img(reinterpret_cast<const uchar *>(d + best + 2), w, h, QImage::Format_ARGB32);
                QImage scaled = img.scaled(want, want, Qt::KeepAspectRatio, w > want ? Qt::SmoothTransformation : Qt::FastTransformation);
                pm = QPixmap::fromImage(scaled.copy());
                pm.setDevicePixelRatio(dpr);
            }
            free(r);
        }
    }
    icons.insert(key, pm);
    return pm;
}

void XWins::forget(const QVector<WinInfo> &alive)
{
    if (icons.size() < 64)
        return;
    QSet<quint32> ids;
    for (const WinInfo &w : alive)
        ids.insert(w.id);
    for (auto it = icons.begin(); it != icons.end();)
        it = ids.contains(static_cast<quint32>(it.key() >> 16)) ? std::next(it) : icons.erase(it);
}

void XWins::clientMessage(quint32 window, quint32 type, quint32 d0, quint32 d1, quint32 d2, quint32 d3)
{
    if (!conn)
        return;
    xcb_client_message_event_t ev{};
    ev.response_type = XCB_CLIENT_MESSAGE;
    ev.format = 32;
    ev.window = window;
    ev.type = type;
    ev.data.data32[0] = d0;
    ev.data.data32[1] = d1;
    ev.data.data32[2] = d2;
    ev.data.data32[3] = d3;
    xcb_send_event(conn, 0, root, XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY | XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT, reinterpret_cast<const char *>(&ev));
    xcb_flush(conn);
}
void XWins::activate(quint32 w) { clientMessage(w, aActive, 2, XCB_CURRENT_TIME); }
void XWins::closeWindow(quint32 w) { clientMessage(w, aClose, XCB_CURRENT_TIME, 2); }
void XWins::minimize(quint32 w) { clientMessage(w, aChangeState, 3 /* IconicState */); }
void XWins::toggleMaximize(quint32 w, bool on) { clientMessage(w, aState, on ? 1 : 0, aMaxV, aMaxH, 2); }

quint32 XWins::activeWindow()
{
    if (!conn || xcb_connection_has_error(conn))
        return 0;
    quint32 id = 0;
    if (auto *r = xcb_get_property_reply(conn, xcb_get_property(conn, 0, root, aActive, XCB_ATOM_WINDOW, 0, 1), nullptr)) {
        if (xcb_get_property_value_length(r) >= 4)
            id = *static_cast<const quint32 *>(xcb_get_property_value(r));
        free(r);
    }
    return id;
}

bool XWins::otherFullscreenActive(quint32 ownWindow, const QRect &screenGeo)
{
    if (!conn || xcb_connection_has_error(conn))
        return false;
    drainEvents();
    const quint32 active = activeWindow();
    if (!active || active == ownWindow)
        return false;

    auto rootRect = [&](quint32 win, QRect &out) -> bool {
        auto *gr = xcb_get_geometry_reply(conn, xcb_get_geometry(conn, win), nullptr);
        if (!gr)
            return false;
        const int w = gr->width, h = gr->height;
        free(gr);
        if (w <= 0 || h <= 0)
            return false;
        auto *tr = xcb_translate_coordinates_reply(conn, xcb_translate_coordinates(conn, win, root, 0, 0), nullptr);
        if (!tr)
            return false;
        out = QRect(tr->dst_x, tr->dst_y, w, h);
        free(tr);
        return true;
    };

    const pid_t selfPid = ::getpid();
    if (auto *pr = xcb_get_property_reply(conn, xcb_get_property(conn, 0, active, aPid, XCB_ATOM_CARDINAL, 0, 1), nullptr)) {
        const bool ours = xcb_get_property_value_length(pr) >= 4 &&
                          static_cast<pid_t>(*static_cast<const quint32 *>(xcb_get_property_value(pr))) == selfPid;
        free(pr);
        if (ours)
            return false;
    }
    if (auto *tr = xcb_get_property_reply(conn, xcb_get_property(conn, 0, active, aType, XCB_ATOM_ATOM, 0, 8), nullptr)) {
        const int k = xcb_get_property_value_length(tr) / 4;
        const auto *a = static_cast<const quint32 *>(xcb_get_property_value(tr));
        bool skip = false;
        for (int i = 0; i < k; ++i)
            if (a[i] == aTypeDesktop || a[i] == aTypeDock)
                skip = true;
        free(tr);
        if (skip)
            return false;
    }
    if (auto *ar = xcb_get_window_attributes_reply(conn, xcb_get_window_attributes(conn, active), nullptr)) {
        const bool viewable = ar->map_state == XCB_MAP_STATE_VIEWABLE;
        free(ar);
        if (!viewable)
            return false;
    } else {
        return false;
    }

    bool hasFs = false;
    if (auto *sr = xcb_get_property_reply(conn, xcb_get_property(conn, 0, active, aState, XCB_ATOM_ATOM, 0, 16), nullptr)) {
        const int k = xcb_get_property_value_length(sr) / 4;
        const auto *a = static_cast<const quint32 *>(xcb_get_property_value(sr));
        for (int i = 0; i < k; ++i)
            if (a[i] == aFullscreen)
                hasFs = true;
        free(sr);
    }

    QRect aRect;
    if (!rootRect(active, aRect))
        return false;
    bool coversMonitor = false;
    if (screenGeo.isValid()) {
        const QRect inter = aRect.intersected(screenGeo);
        coversMonitor = inter.width() * 100 >= screenGeo.width() * 99 &&
                        inter.height() * 100 >= screenGeo.height() * 99;
    }
    if (!hasFs && !coversMonitor)
        return false;

    QRect ownRect;
    if (ownWindow && rootRect(ownWindow, ownRect))
        return aRect.contains(ownRect);
    return hasFs;
}
