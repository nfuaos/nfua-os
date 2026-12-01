// Test helper: a stand-in taskbar. A dock window HEIGHT px high along the bottom of the screen that
// reserves that strip (_NET_WM_STRUT_PARTIAL), so the window manager's work area leaves it out, as
// a real taskbar does. Stays until killed.   tm-strut 40
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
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
    const int h = argc > 1 ? atoi(argv[1]) : 40;
    xcb_connection_t *c = xcb_connect(NULL, NULL);
    if (xcb_connection_has_error(c) || h <= 0)
        return 2;
    xcb_screen_t *s = xcb_setup_roots_iterator(xcb_get_setup(c)).data;
    const int w = s->width_in_pixels, y = s->height_in_pixels - h;
    xcb_window_t win = xcb_generate_id(c);
    const uint32_t values[] = {s->black_pixel};
    xcb_create_window(c, XCB_COPY_FROM_PARENT, win, s->root, 0, y, w, h, 0, XCB_WINDOW_CLASS_INPUT_OUTPUT,
                      s->root_visual, XCB_CW_BACK_PIXEL, values);
    const xcb_atom_t type = atom(c, "_NET_WM_WINDOW_TYPE"), dock = atom(c, "_NET_WM_WINDOW_TYPE_DOCK"),
                     strut = atom(c, "_NET_WM_STRUT"), partial = atom(c, "_NET_WM_STRUT_PARTIAL");
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, win, type, XCB_ATOM_ATOM, 32, 1, &dock);
    const uint32_t st[4] = {0, 0, 0, (uint32_t)h};
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, win, strut, XCB_ATOM_CARDINAL, 32, 4, st);
    const uint32_t sp[12] = {0, 0, 0, (uint32_t)h, 0, 0, 0, 0, 0, 0, 0, (uint32_t)(w - 1)};
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, win, partial, XCB_ATOM_CARDINAL, 32, 12, sp);
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, win, XCB_ATOM_WM_NAME, XCB_ATOM_STRING, 8, 9, "tm-strut");
    xcb_map_window(c, win);
    xcb_flush(c);
    xcb_generic_event_t *e;
    while ((e = xcb_wait_for_event(c)))          // until killed or the display goes away
        free(e);
    return 0;
}
