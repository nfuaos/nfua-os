// Dark look shared by every part of the window (same palette as the other shell apps).
#pragma once
#include <functional>
#include <QColor>
#include <QIcon>
#include <QPixmap>
#include <QProcessEnvironment>
#include <QString>

class QApplication;
class QPainter;
class QRectF;

namespace Theme {

// The colours are variables: setLight() swaps the whole set (dark mode <-> light mode), so
// painting code must read them when it paints and never keep a copy (keep a ColorRef instead).
// The values here are the dark set; the light set is in theme.cpp.
inline QColor Bg{0x20, 0x20, 0x20}, Nav{0x19, 0x19, 0x19}, Panel{0x2b, 0x2b, 0x2b}, Sel{0x33, 0x33, 0x33},
    SelActive{0x5c, 0x5c, 0x5c}, SelInactive{0x45, 0x45, 0x45}, Hover{0x3d, 0x3d, 0x3d}, HoverSoft{0x2f, 0x2f, 0x2f},
    Border{0x53, 0x53, 0x53}, Text{0xff, 0xff, 0xff}, Dim{0xde, 0xde, 0xde}, Grey{0x9a, 0x9a, 0x9a},
    Blue{0x4c, 0xc2, 0xff}, Link{0x4c, 0xc2, 0xff}, Line{0x3a, 0x3a, 0x3a}, Disabled{0x6d, 0x6d, 0x6d}, GraphBg{0x19, 0x19, 0x19},
    SideSel{0x2f, 0x4f, 0x66}, SideHover{0x2a, 0x33, 0x3a}, Fail{0xff, 0x6b, 0x5b}, Good{0x6c, 0xc2, 0x2e};
// Performance colours (GPU green as in the previous Task Manager)
inline QColor Cpu{0x3a, 0xa0, 0xdd}, CpuKernel{0x24, 0x64, 0x8a}, Mem{0xb1, 0x4f, 0xd6}, MemFill{0x8b, 0x3f, 0xb0},
    Disk{0x6c, 0xc2, 0x2e}, Net{0xe0, 0x8a, 0x3c}, Gpu{0x76, 0xb9, 0x00};

// A colour of the set above, kept by reference so it follows a mode switch.
struct ColorRef {
    ColorRef() : c(&Text) {}
    ColorRef(const QColor &color) : c(&color) {}
    ColorRef(QColor &&) = delete;                 // a temporary would dangle: use a named Theme colour
    operator const QColor &() const { return *c; }
    const QColor &get() const { return *c; }
private:
    const QColor *c;
};

// Hard-pixel text at 200 %: Qt's own scaling is switched off (it forces smoothed text) and the
// app scales every pixel size itself. scale = 2 on the 200 % desktop, 1 on a plain one.
extern double scale;
inline int P(double v) { return int(v * scale + 0.5); }
void initScale();                             // before QApplication: reads / rewrites the Qt scaling env
QProcessEnvironment childEnvironment();       // the environment as it was before initScale (for started programs)
QString scaledQss(const QString &qss);        // "12px" -> "24px" at scale 2
QPixmap messageIcon(int kind, int px);        // 0 question, 1 warning, 2 information, 3 critical
// Text for cells that are redrawn every second: laid out once, then only blitted.
void drawText(QPainter *p, const QRect &r, int align, const QString &text);
// Options > Font / Text size. Sizes are 9, 10.5 or 12 pt (whole pixels at 100 % and 200 %).
// An empty family = the shell's UI font (nfua_common.fonts role "ui", see shellUiFamily).
void setFont(const QString &family, double pointSize);     // then apply()
QString fontFamily();                         // the family in use
QString fontChoice();                         // what is saved: the family, or "" for the shell's UI font
// The shell's UI font (nfua_common.fonts role "ui": the user's choice, a free stand-in of it, or the
// free default). shellUiFamily() answers at once: the library's last answer (cache file), else Qt's
// general font, else "sans-serif". askShellUiFamily() asks the library in the background
// (tools/bridge.py font ui, 5 s at most) and calls `changed` when its answer differs.
QString shellUiFamily();
void askShellUiFamily(QObject *ctx, const std::function<void()> &changed);
double fontSize();
inline int R(double v) { return int(v * scale * fontSize() / 9.0 + 0.5); }   // a row height that grows with the text size
void apply(QApplication &app);                // palette + style sheet of the current mode (call again after setLight)
bool light();                                 // light mode instead of the dark one
void setLight(bool on);                       // swaps the colour set; then apply() and repaint
QColor heat(double fraction);                 // 0..1 -> heat-map cell colour (transparent-ish at 0)
QIcon appIcon();                              // Task Manager's own icon
// WANT no larger than the work area of W's screen (taskbars left out), less room for the window frame and
// its title bar: every window and dialog fits a small screen (1366 x 768 at 100 %) whatever size was saved.
QSize fitToScreen(const QWidget *w, QSize want);
QPixmap genericIcon(int kind, int px, qreal dpr);   // 0 program, 1 service (gear), 2 system, 3 window
void drawChevron(QPainter &p, const QRectF &r, bool open, const QColor &c);
bool underlines();                            // access-key underlines are shown (only while Alt navigation is on)
void setUnderlines(bool on);
QString iconThemeName();                      // Xfce's icon theme (read from its settings file)

} // namespace Theme
