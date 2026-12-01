/* cadmenu - the bare Ctrl+Alt+Del fallback menu inside nfua-keys-watch (Xlib + Xft only).
 * Opened when the Ctrl+Alt+Del screen (nfua-cad) does not answer. No grab of any kind: it is
 * driven by the raw events nfua-keys already reads. No new process, so it works when fork
 * fails or memory is short. */
#ifndef CADMENU_H
#define CADMENU_H
#include <X11/Xlib.h>

enum {
    CADROW_NONE = 0, CADROW_TASKMGR = 1, CADROW_KILL = 2, CADROW_WM = 3, CADROW_CAD = 4,
    CADROW_SIGNOUT = 5, CADROW_CLOSE = 6
};

struct cadmenu_info {
    char title[256];       /* the focused app's title ("" = no focused window) */
    int pid;               /* its process id, 0 = unknown */
    int kill_ok;           /* row 2 usable (pid known, not protected, ours) */
    char why[128];         /* why row 2 is greyed */
    char font[128];        /* the chosen family of the shell's ui font role ("" = none: the free default) */
    char font_source[16];  /* where it was chosen: "file" (font-roles.json), "desktop" (xsettings), "" */
};

/* Open on the primary monitor: 1 = mapped and painted. */
int cadmenu_open(Display *d, const struct cadmenu_info *info);
void cadmenu_close(Display *d);
int cadmenu_up(void);
Window cadmenu_window(void);
void cadmenu_paint(Display *d);
void cadmenu_raise(Display *d);
/* A raw key press / a raw button press or release: the row to run, CADROW_CLOSE, or CADROW_NONE. */
int cadmenu_key(Display *d, int keycode);
int cadmenu_button(Display *d, int button, int press);
int cadmenu_selected(void);
/* For the status file: where it is and how it is drawn. */
void cadmenu_describe(int *x, int *y, int *w, int *h, double *scale, int *xft);
/* The family fontconfig gave the menu's text ("" = the core font fallback). */
const char *cadmenu_font(void);
/* For tests and the status: the screen rectangle of row n (1-6); 0 = no such row. */
int cadmenu_row_rect(int row, int *x, int *y, int *w, int *h);
#endif
