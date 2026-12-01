// Test helper: asks the window manager to close the window with the given title, the way a
// click on its X button does (_NET_CLOSE_WINDOW).   tm-xclose "Task Manager"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>

static xcb_atom_t atom(xcb_connection_t *c, const char *name)
{
    xcb_intern_atom_reply_t *r = xcb_intern_atom_reply(c, xcb_intern_atom(c, 0, strlen(name), name), NULL);
    xcb_atom_t a = r ? r->atom : 0;
    free(r);
    return a;
}

int main(int argc, char **argv)
{
    if (argc < 2)
        return 2;
    xcb_connection_t *c = xcb_connect(NULL, NULL);
    if (xcb_connection_has_error(c))
        return 2;
    xcb_window_t root = xcb_setup_roots_iterator(xcb_get_setup(c)).data->root;
    xcb_atom_t list = atom(c, "_NET_CLIENT_LIST"), name = atom(c, "_NET_WM_NAME"), utf8 = atom(c, "UTF8_STRING"),
               closeAtom = atom(c, "_NET_CLOSE_WINDOW");
    xcb_get_property_reply_t *lr = xcb_get_property_reply(c, xcb_get_property(c, 0, root, list, XCB_ATOM_WINDOW, 0, 4096), NULL);
    if (!lr)
        return 1;
    int n = xcb_get_property_value_length(lr) / 4, done = 0;
    xcb_window_t *wins = xcb_get_property_value(lr);
    for (int i = 0; i < n; ++i) {
        xcb_get_property_reply_t *r = xcb_get_property_reply(c, xcb_get_property(c, 0, wins[i], name, utf8, 0, 256), NULL);
        if (!r)
            continue;
        int len = xcb_get_property_value_length(r);
        if (len == (int) strlen(argv[1]) && memcmp(xcb_get_property_value(r), argv[1], len) == 0) {
            xcb_client_message_event_t ev;
            memset(&ev, 0, sizeof ev);
            ev.response_type = XCB_CLIENT_MESSAGE;
            ev.format = 32;
            ev.window = wins[i];
            if (argc > 2 && strcmp(argv[2], "iconify") == 0) {
                ev.type = atom(c, "WM_CHANGE_STATE");
                ev.data.data32[0] = 3;
            } else {
                ev.type = closeAtom;
                ev.data.data32[0] = XCB_CURRENT_TIME;
                ev.data.data32[1] = 2;
            }
            xcb_send_event(c, 0, root, XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY | XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT, (const char *) &ev);
            ++done;
        }
        free(r);
    }
    // A round trip before leaving: a request still in flight when the connection closes may be dropped.
    free(xcb_get_input_focus_reply(c, xcb_get_input_focus(c), NULL));
    xcb_disconnect(c);
    return done ? 0 : 1;
}
