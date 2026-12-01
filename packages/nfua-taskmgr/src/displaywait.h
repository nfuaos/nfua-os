// Waiting for the X display before QApplication exists.
//
// Qt's xcb plugin ends the program with SIGABRT ("could not connect to display") and a core dump
// when the X server is not there yet (slow at sign-in) or is restarting. Before the instance builds
// its QApplication, DisplayWait::require() tries the display in a bounded loop (default 8 s, every
// 0.25 s, `$NFUA_DISPLAY_WAIT` seconds, 0 = off) and, when it never answers, prints one line and
// exits with EX_TEMPFAIL (75) so the unit's restart rule tries again. Same semantics and final line
// as the library's nfua_common.x11.require_display / wait_for_display (Python), in C++:
//   - only for the xcb platform (QT_QPA_PLATFORM unset or naming xcb, no `-platform` saying otherwise);
//   - the first try only connects to the server's socket (costs nothing, a starting server holds it
//     until it serves); later tries do the full X11 connection setup with the Xauthority cookie,
//     each step with a timeout (xcb_connect can block for ever on a server that accepts but does
//     not answer);
//   - inside a test harness ($NFUA_HARNESS) a display below :100 is never tried.
#pragma once
#include <string>

namespace DisplayWait {

constexpr int ExTempFail = 75;            // sysexits.h EX_TEMPFAIL: "try again later"
constexpr double DefaultWait = 8.0;

// False when Qt will not use xcb: QT_QPA_PLATFORM names only other plugins, or `-platform X` on the
// command line; also with neither DISPLAY nor QT_QPA_PLATFORM set but WAYLAND_DISPLAY set (Qt picks).
bool platformIsX11(int argc, char **argv);
// $NFUA_DISPLAY_WAIT in seconds (0 = off), else DefaultWait; a value that is no number = the default.
double waitSeconds();

struct Outcome {
    bool ok = false;
    int tries = 0;
    double seconds = 0;
    std::string why;                      // why it gave up ("" after a success)
};
// One try: true when the server took the connection (SETUP false: the socket alone).
bool probe(const std::string &name, double timeout, bool setup, std::string *why);
Outcome waitFor(const std::string &name, double timeout, double interval = 0.25);

// For the program about to build its QApplication. Returns the number of tries (0 = nothing to wait
// for, 1 = answered at once). Never returns when the display does not answer: one line on stderr
// ("APP: no X display NAME after S s (WHY); exit 75 so it can be started again"), exit 75, no core.
int require(const char *app, int argc, char **argv);

}
