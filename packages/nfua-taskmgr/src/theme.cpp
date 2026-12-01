#include "theme.h"
#include "util.h"
#include "apps.h"
#include "procctl.h"
#include <QApplication>
#include <QFontDatabase>
#include <QPointer>
#include <QProcess>
#include <QDir>
#include <QSaveFile>
#include <QKeyEvent>
#include <QMenu>
#include <QMenuBar>
#include <QTimer>
#include <QPainter>
#include <QPainterPath>
#include <QProxyStyle>
#include <QScreen>
#include <QStaticText>
#include <QStyleFactory>
#include <QStyleOption>
#include <cmath>

namespace Theme {

// "@name" stands for a colour of the table below (dark value, white-mode value).
static const char *kStyle = R"(
* { font-family:'@font'; font-size:@ptpt; }
QMainWindow, QDialog, QWidget#central, QStackedWidget, QWidget#page { background:@bg; color:@text; }
QLabel { color:@text; background:transparent; }
QLabel#dim { color:@dim; }
QLabel#link { color:@link; }
QLabel#big { font-size:@ptBigpt; }
QLabel#pageTitle { font-size:@ptTitlept; }
QLabel#pageModel { font-size:@ptModelpt; }
QToolTip { background:@tipBg; color:@text; border:1px solid #767676; padding:2px 4px; }
QMenuBar { background:@bg; color:@text; border:none; padding:0 2px; font-size:@ptMenupt; }
QMenuBar::item { background:transparent; padding:3px 8px; }
QMenuBar::item:selected { background:@barSel; }
QMenu { background:@menuBg; color:@text; border:1px solid @menuBorder; padding:2px 0; font-size:@ptMenupt; }
QMenu::item { padding:4px 34px 4px 30px; background:transparent; }
QMenu::item:selected { background:@menuSel; }
QMenu::item:disabled { color:@disabled; }
QMenu::separator { height:1px; background:@sep; margin:3px 0 3px 0; }
QMenu::indicator { width:0px; height:14px; left:0px; }
QScrollBar:vertical { background:@scrollBg; width:17px; margin:0; }
QScrollBar:horizontal { background:@scrollBg; height:17px; margin:0; }
QScrollBar::handle:vertical { background:@scrollHandle; min-height:24px; margin:0 1px; }
QScrollBar::handle:horizontal { background:@scrollHandle; min-width:24px; margin:1px 0; }
QScrollBar::handle:hover { background:@scrollHover; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:@scrollBg; }
QAbstractScrollArea { background:@bg; border:none; }
QAbstractScrollArea::corner { background:@scrollBg; }
QTreeView { background:@bg; color:@text; border:none; outline:0; selection-background-color:@selBg; selection-color:@text; }
QHeaderView { background:@bg; border:none; }
QHeaderView::section { background:@bg; color:@headText; border:none; border-right:1px solid @line; border-bottom:1px solid @line; padding:3px 6px; }
QHeaderView::section:hover { background:@hoverSoft; }
QTabBar { background:@bg; }
QTabBar::tab { background:@bg; color:@text; padding:5px 10px; border:1px solid transparent; border-bottom:none; margin-top:2px; }
QTabBar::tab:hover { background:@hoverSoft; }
QTabBar::tab:selected { background:@tabSel; border:1px solid @border; border-bottom:none; }
QTabWidget::pane { border-top:1px solid @border; background:@bg; }
QPushButton { background:@btnBg; color:@text; border:1px solid @btnBorder; padding:4px 14px; min-width:60px; }
QPushButton:hover { background:@btnHover; border-color:@btnHoverBorder; }
QPushButton:pressed { background:@btnPressed; }
QPushButton:default { border-color:@accent; }
QPushButton:disabled { color:@disabled; border-color:@btnOffBorder; }
QPushButton#modeButton { border:none; background:transparent; color:@text; padding:4px 6px; text-align:left; }
QPushButton#modeButton:hover { color:@link; }
QPushButton#footerLink { border:none; background:transparent; color:@link; padding:4px 6px; text-align:left; }
QPushButton#footerLink:hover { text-decoration:underline; }
QPushButton#footerLink:disabled { color:@disabled; text-decoration:none; }
QPushButton#perfPill { border:none; background:transparent; color:@dim; padding:2px 6px; min-width:0; border-radius:3px; }
QPushButton#perfPill:hover { background:@hoverSoft; color:@text; }
QPushButton#perfPill:pressed { background:@btnPressed; }
QDialogButtonBox { background:transparent; dialogbuttonbox-buttons-have-icons: 0; }
QMessageBox { background:@dialog; color:@text; }
QMessageBox QLabel { color:@text; background:transparent; padding:4px 8px 6px 4px; }
QMessageBox QLabel#qt_msgbox_label { padding:6px 12px 4px 6px; }
QMessageBox QLabel#qt_msgbox_informativelabel { color:@dialogDim; padding:4px 12px 8px 6px; }
QMessageBox QLabel#qt_msgboxex_icon_label { padding:6px 10px 6px 6px; }
QMessageBox QDialogButtonBox { background:transparent; padding-top:8px; }
QMessageBox QPushButton { background:@btnBg; color:@text; border:1px solid @dialogBtnBorder; border-radius:3px; padding:5px 18px; min-width:72px; min-height:22px; }
QMessageBox QPushButton:hover { background:@dialogBtnHover; border-color:@dialogBtnBorderHover; }
QMessageBox QPushButton:pressed { background:@dialogBtnPressed; }
QMessageBox QPushButton:default { background:@accentTextBg; color:#ffffff; border:1px solid @shellAccent; }
QMessageBox QPushButton:default:hover { background:@accentHover; border-color:@accentHover; }
QMessageBox QPushButton:default:pressed { background:@accentPressed; }
QMessageBox QPushButton:focus { border:2px solid @dialogFocusBorder; }
QMessageBox QPushButton:default:focus { border:2px solid @defaultFocus; }
QMessageBox QPushButton:disabled { color:@disabled; border-color:@dialogBtnOffBorder; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit { background:@field; color:@text; border:1px solid @btnBorder; padding:3px 4px; selection-background-color:@fieldSel; selection-color:#ffffff; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus { border-color:@accent; }
QComboBox QAbstractItemView { background:@menuBg; color:@text; selection-background-color:@menuSel; border:1px solid @menuBorder; }
QCheckBox, QRadioButton { color:@text; spacing:6px; }
QStatusBar { background:@bg; color:@headText; }
QSplitter::handle { background:@line; }
QGroupBox { color:@text; border:1px solid @border; margin-top:8px; padding-top:6px; }
QGroupBox::title { subcontrol-origin:margin; left:8px; padding:0 3px; }
QDialogButtonBox { background:transparent; }
QFrame#hline, QFrame#divider { background:@line; }
QListWidget#fewerList { background:@bg; color:@text; outline:0; }
QListWidget#fewerList::item { padding:3px 6px; color:@text; }
QListWidget#fewerList::item:hover { background:@hover; }
QListWidget#fewerList::item:selected { background:@selBg; }
)";

static const struct { const char *name, *dark, *white; } kStyleColors[] = {
    {"bg", "#202020", "#ffffff"},          {"text", "#ffffff", "#000000"},        {"dim", "#9a9a9a", "#6d6d6d"},
    {"link", "#4cc2ff", "#0066cc"},        {"accent", "#4cc2ff", "#0078d7"},      {"tipBg", "#2b2b2b", "#ffffff"},
    {"barSel", "#414141", "#cce8ff"},      {"menuBg", "#2b2b2b", "#f2f2f2"},      {"menuBorder", "#a0a0a0", "#cccccc"},
    {"menuSel", "#414141", "#91c9f7"},     {"disabled", "#6d6d6d", "#a0a0a0"},    {"sep", "#5a5a5a", "#d7d7d7"},
    {"scrollBg", "#171717", "#f0f0f0"},    {"scrollHandle", "#4d4d4d", "#cdcdcd"}, {"scrollHover", "#7a7a7a", "#a6a6a6"},
    {"selBg", "#5c5c5c", "#cce8ff"},       {"headText", "#dedede", "#444444"},    {"line", "#3a3a3a", "#e5e5e5"},
    {"hoverSoft", "#2f2f2f", "#e5f3ff"},   {"hover", "#3d3d3d", "#e5f3ff"},       {"tabSel", "#2b2b2b", "#ffffff"},
    {"border", "#535353", "#d9d9d9"},      {"btnBg", "#333333", "#e1e1e1"},       {"btnBorder", "#535353", "#adadad"},
    {"btnHover", "#3d3d3d", "#e5f1fb"},    {"btnHoverBorder", "#7a7a7a", "#0078d7"}, {"btnPressed", "#4d4d4d", "#cce4f7"},
    {"btnOffBorder", "#3a3a3a", "#cfcfcf"}, {"field", "#1b1b1b", "#ffffff"},      {"fieldSel", "#0a64ad", "#0078d7"},
    {"dialog", "#202020", "#f0f0f0"},       {"dialogDim", "#a6a6a6", "#575757"},  {"dialogBtnBorder", "#9b9b9b", "#adadad"},
    {"dialogBtnHover", "#454545", "#e5f1fb"}, {"dialogBtnPressed", "#666666", "#cce4f7"},
    {"dialogBtnOffBorder", "#555555", "#bfbfbf"}, {"defaultFocus", "#ffffff", "#000000"},
};

static bool g_light = false;
static QString g_family, g_choice;            // in use / saved ("" = the shell's UI font)
static double g_pt = 9;
static QHash<QString, QStaticText> g_textCache;

QString fontFamily() { return g_family.isEmpty() ? shellUiFamily() : g_family; }
QString fontChoice() { return g_choice; }
double fontSize() { return g_pt; }
// The shell's UI font. Known at once (no program started on the start path): the family the library
// gave last time (cache file), else Qt's general font (the desktop's own setting), else "sans-serif".
// askShellUiFamily() then asks the library and, when its answer differs, switches.
static QString g_shell;
static QString shellFontCache() { return U::cfg().cacheDir() + QStringLiteral("/shell-font"); }
static QString clean(QString f)
{
    f = f.trimmed().section(QLatin1Char('\n'), 0, 0);
    f.remove(QLatin1Char('\'')).remove(QLatin1Char(';')).remove(QLatin1Char('}'));    // it goes into the style sheet
    return f.size() > 64 ? QString() : f;
}
QString shellUiFamily()
{
    if (!g_shell.isEmpty())
        return g_shell;
    QString f = clean(QString::fromUtf8(U::slurp(shellFontCache(), 256)));
    if (f.isEmpty() || !QFontDatabase::hasFamily(f))
        f = clean(QFontDatabase::systemFont(QFontDatabase::GeneralFont).family());
    g_shell = f.isEmpty() ? QStringLiteral("sans-serif") : f;
    return g_shell;
}
void askShellUiFamily(QObject *ctx, const std::function<void()> &changed)
{
    auto *p = new QProcess(ctx);
    Ctl::configureChild(*p);
    p->setProcessChannelMode(QProcess::SeparateChannels);
    p->setStandardInputFile(QProcess::nullDevice());
    QPointer<QProcess> guard(p);
    QTimer::singleShot(5000, p, [guard] {                  // a library that hangs: give up, keep what we have
        if (guard && guard->state() != QProcess::NotRunning)
            guard->kill();
    });
    QObject::connect(p, &QProcess::finished, ctx, [p, changed](int code, QProcess::ExitStatus st) {
        const QString f = clean(QString::fromUtf8(p->readAllStandardOutput()));
        p->deleteLater();
        if (st != QProcess::NormalExit || code != 0 || f.isEmpty() || !QFontDatabase::hasFamily(f))
            return;
        if (clean(QString::fromUtf8(U::slurp(shellFontCache(), 256))) != f) {
            QDir().mkpath(U::cfg().cacheDir());
            QSaveFile out(shellFontCache());
            if (out.open(QIODevice::WriteOnly)) {
                out.write(f.toUtf8() + "\n");
                out.commit();
            }
        }
        if (f == shellUiFamily())
            return;
        g_shell = f;
        if (g_choice.isEmpty())
            g_family = f;
        changed();
    });
    QObject::connect(p, &QProcess::errorOccurred, ctx, [p](QProcess::ProcessError e) {
        if (e == QProcess::FailedToStart)
            p->deleteLater();
    });
    p->start(QStringLiteral("python3"), {Apps::bridgePath(), QStringLiteral("font"), QStringLiteral("ui")});
}
void setFont(const QString &family, double pointSize)
{
    g_choice = family.trimmed();
    g_choice.remove(QLatin1Char('\'')).remove(QLatin1Char(';')).remove(QLatin1Char('}'));    // it goes into the style sheet
    g_family = g_choice.isEmpty() ? shellUiFamily() : g_choice;
    g_pt = pointSize == 10.5 || pointSize == 12 ? pointSize : 9;
    g_textCache.clear();
}
static QHash<quint64, QPixmap> g_genericIcons;

bool light() { return g_light; }

void setLight(bool on)
{
    g_light = on;
    struct Row { QColor *c; QRgb dark, white; };
    // white column: light Task Manager
    const Row rows[] = {
        {&Bg, 0x202020, 0xffffff},        {&Nav, 0x191919, 0xf0f0f0},       {&Panel, 0x2b2b2b, 0xf2f2f2},
        {&Sel, 0x333333, 0xe1e1e1},       {&SelActive, 0x5c5c5c, 0xcce8ff}, {&SelInactive, 0x454545, 0xd9d9d9},
        {&Hover, 0x3d3d3d, 0xe5f3ff},     {&HoverSoft, 0x2f2f2f, 0xe5f3ff}, {&Border, 0x535353, 0xd9d9d9},
        {&Text, 0xffffff, 0x000000},      {&Dim, 0xdedede, 0x444444},       {&Grey, 0x9a9a9a, 0x767676},
        {&Blue, 0x4cc2ff, 0x1e3287},      {&Link, 0x4cc2ff, 0x0066cc},
             {&Line, 0x3a3a3a, 0xe5e5e5},      {&Disabled, 0x6d6d6d, 0xa0a0a0},
        {&GraphBg, 0x191919, 0xffffff},   {&SideSel, 0x2f4f66, 0xcce8ff},   {&SideHover, 0x2a333a, 0xe5f3ff},
        {&Fail, 0xff6b5b, 0xc42b1c},      {&Good, 0x6cc22e, 0x2f8f00},
        {&Cpu, 0x3aa0dd, 0x117dbb},       {&CpuKernel, 0x24648a, 0x0b4e75}, {&Mem, 0xb14fd6, 0x8b12ae},
        {&MemFill, 0x8b3fb0, 0x8b12ae},   {&Disk, 0x6cc22e, 0x4da60c},      {&Net, 0xe08a3c, 0xa74f01},
        {&Gpu, 0x76b900, 0x5b8f00},
    };
    for (const Row &r : rows)
        *r.c = QColor(on ? r.white : r.dark);
    g_genericIcons.clear();                         // the gear is drawn with mode colours
}

static QColor mixColor(const QColor &a, const QColor &b, double t)
{
    return QColor(qRound(a.red() * (1.0 - t) + b.red() * t),
                  qRound(a.green() * (1.0 - t) + b.green() * t),
                  qRound(a.blue() * (1.0 - t) + b.blue() * t));
}

static double luminance(const QColor &c)
{
    auto lin = [](double x) {
        x /= 255.0;
        return x <= 0.03928 ? x / 12.92 : std::pow((x + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * lin(c.red()) + 0.7152 * lin(c.green()) + 0.0722 * lin(c.blue());
}

static double contrastRatio(const QColor &a, const QColor &b)
{
    const double la = luminance(a), lb = luminance(b);
    return (std::max(la, lb) + 0.05) / (std::min(la, lb) + 0.05);
}

static QString styleSheet()
{
    QString qss = QString::fromLatin1(kStyle);
    // menus are one step larger than the lists
    qss.replace(QLatin1String("@ptTitle"), QString::number(g_pt + 9));
    qss.replace(QLatin1String("@ptModel"), QString::number(g_pt + 1.5));
    qss.replace(QLatin1String("@ptMenu"), QString::number(g_pt + 1.5));
    qss.replace(QLatin1String("@ptBig"), QString::number(g_pt + 6));
    qss.replace(QLatin1String("@pt"), QString::number(g_pt));
    qss.replace(QLatin1String("@font"), g_family);
    const QColor acc(U::ShellTheme::accent());
    QColor accTextBg = g_light && acc.name().compare(QLatin1String("#0078d7"), Qt::CaseInsensitive) == 0 ? QColor(0x00, 0x67, 0xc0) : acc;
    for (double t = 0.05; contrastRatio(accTextBg, QColor(Qt::white)) < 4.5 && t <= 1.0; t += 0.05)
        accTextBg = mixColor(acc, QColor(Qt::black), t);
    const QColor accHover = mixColor(accTextBg, QColor(Qt::black), 0.12);
    const QColor accPressed = mixColor(accTextBg, QColor(Qt::black), 0.25);
    const struct { const char *name; QString val; } dyn[] = {
        {"dialogBtnBorderHover", g_light ? acc.name() : QStringLiteral("#d6d6d6")},
        {"dialogFocusBorder", g_light ? acc.name() : QStringLiteral("#ffffff")},
        {"accentTextBg", accTextBg.name()},
        {"accentPressed", accPressed.name()},
        {"accentHover", accHover.name()},
        {"shellAccent", acc.name()},
    };
    for (const auto &d : dyn)
        qss.replace(QLatin1Char('@') + QLatin1String(d.name), d.val);
    // longest names first: "@hover" must not eat the start of "@hoverSoft"
    std::vector<int> order(std::size(kStyleColors));
    for (size_t i = 0; i < order.size(); ++i)
        order[i] = int(i);
    std::sort(order.begin(), order.end(), [](int a, int b) { return strlen(kStyleColors[a].name) > strlen(kStyleColors[b].name); });
    for (int i : order)
        qss.replace(QLatin1Char('@') + QLatin1String(kStyleColors[i].name), QLatin1String(g_light ? kStyleColors[i].white : kStyleColors[i].dark));
    return scaledQss(qss);
}

double scale = 1.0;
static QHash<QByteArray, QByteArray> g_savedEnv;
static QSet<QByteArray> g_unsetEnv;

static void setEnv(const char *name, const QByteArray &value)
{
    if (qEnvironmentVariableIsSet(name))
        g_savedEnv.insert(name, qgetenv(name));
    else
        g_unsetEnv.insert(name);
    if (value.isNull())
        qunsetenv(name);
    else
        qputenv(name, value);
}

void initScale()
{
    double s = 0;
    const QByteArray own = qgetenv("NFUA_TASKMGR_SCALE");
    if (!own.isEmpty())
        s = own.toDouble();
    if (s <= 0) {
        // "2" or "HDMI-0=2;DP-1=1": the first factor
        QByteArray f = qgetenv("QT_SCREEN_SCALE_FACTORS").split(';').value(0);
        if (f.contains('='))
            f = f.mid(f.indexOf('=') + 1);
        s = f.toDouble();
    }
    if (s <= 0)
        s = qgetenv("QT_SCALE_FACTOR").toDouble();
    if (s <= 0) {
        const int dpi = qEnvironmentVariableIntValue("QT_FONT_DPI");
        s = dpi > 0 ? dpi / 96.0 : 1.0;
    }
    scale = qBound(1.0, s, 4.0);
    setEnv("QT_ENABLE_HIGHDPI_SCALING", "0");
    setEnv("QT_SCREEN_SCALE_FACTORS", QByteArray());
    setEnv("QT_SCALE_FACTOR", QByteArray());
    setEnv("QT_AUTO_SCREEN_SCALE_FACTOR", QByteArray());
    setEnv("QT_FONT_DPI", QByteArray::number(qRound(96 * scale)));
    setEnv("QT_XCB_GL_INTEGRATION", "none");       // no GL stack: faster start, tens of MB less
    setEnv("QT_QPA_PLATFORMTHEME", "generic");     // own palette / style sheet, not the desktop's theme plugin
    setEnv("SESSION_MANAGER", QByteArray());       // never restored by the session at login
    setEnv("QT_ACCESSIBILITY", QByteArray());
    // Qt hands large fills to a thread pool; waking its threads for every repaint costs more
    // than the fills themselves.
    setEnv("QT_NO_GUI_THREADPOOL", "1");
}

QProcessEnvironment childEnvironment()
{
    QProcessEnvironment env = QProcessEnvironment::systemEnvironment();
    for (const QByteArray &name : std::as_const(g_unsetEnv))
        env.remove(QString::fromLatin1(name));
    for (auto it = g_savedEnv.constBegin(); it != g_savedEnv.constEnd(); ++it)
        env.insert(QString::fromLatin1(it.key()), QString::fromLocal8Bit(it.value()));
    return env;
}

QString scaledQss(const QString &qss)
{
    if (scale == 1.0)
        return qss;
    QString out;
    out.reserve(qss.size() + 64);
    static const QRegularExpression re(QStringLiteral("(\\d+)px"));
    qsizetype last = 0;
    auto it = re.globalMatch(qss);
    while (it.hasNext()) {
        const QRegularExpressionMatch m = it.next();
        out += QStringView(qss).mid(last, m.capturedStart() - last);
        out += QString::number(P(m.captured(1).toInt())) + QStringLiteral("px");
        last = m.capturedEnd();
    }
    out += QStringView(qss).mid(last);
    return out;
}

void drawText(QPainter *p, const QRect &r, int align, const QString &text)
{
    if (text.isEmpty() || r.width() <= 0)
        return;
    QHash<QString, QStaticText> &cache = g_textCache;
    const QFont font = p->font();
    // key: text + font size + available width class (only matters when the text is cut)
    const QChar sizeTag(0xE000 + int(font.pointSizeF() * 4));
    QString key = text + sizeTag;
    auto it = cache.find(key);
    if (it == cache.end()) {
        if (cache.size() > 6000)
            cache.clear();
        QStaticText st(text);
        st.setTextFormat(Qt::PlainText);
        st.setPerformanceHint(QStaticText::AggressiveCaching);
        st.prepare(QTransform(), font);
        it = cache.insert(key, st);
    }
    if (it->size().width() > r.width()) {           // does not fit: the cut version, cached per width
        key += QChar(0xE800 + qMin(r.width(), 0x7ff));
        auto cut = cache.find(key);
        if (cut == cache.end()) {
            QStaticText st(QFontMetrics(font).elidedText(text, Qt::ElideRight, r.width()));
            st.setTextFormat(Qt::PlainText);
            st.setPerformanceHint(QStaticText::AggressiveCaching);
            st.prepare(QTransform(), font);
            cut = cache.insert(key, st);
        }
        it = cut;
    }
    const QSizeF sz = it->size();
    qreal x = r.left();
    if (align & Qt::AlignRight)
        x = r.right() + 1 - sz.width();
    else if (align & Qt::AlignHCenter)
        x = r.left() + (r.width() - sz.width()) / 2;
    qreal y = r.top() + (r.height() - sz.height()) / 2;
    if (align & Qt::AlignTop)
        y = r.top();
    else if (align & Qt::AlignBottom)
        y = r.bottom() + 1 - sz.height();
    p->drawStaticText(QPointF(qRound(x), qRound(y)), *it);
}

static QPainterPath roundedTriangle(qreal cx, qreal cy, qreal radius)
{
    const QPointF pts[3] = {
        {cx, cy - radius * 0.96},
        {cx + radius * 0.94, cy + radius * 0.78},
        {cx - radius * 0.94, cy + radius * 0.78},
    };
    const qreal corner = radius * 0.22;
    QPainterPath path;
    for (int i = 0; i < 3; ++i) {
        const QPointF pPrev = pts[(i + 2) % 3], pCurr = pts[i], pNext = pts[(i + 1) % 3];
        const QPointF v1 = pPrev - pCurr, v2 = pNext - pCurr;
        const qreal l1 = std::hypot(v1.x(), v1.y()) ?: 1.0;
        const qreal l2 = std::hypot(v2.x(), v2.y()) ?: 1.0;
        const QPointF a = pCurr + v1 / l1 * corner;
        const QPointF b = pCurr + v2 / l2 * corner;
        if (i == 0)
            path.moveTo(a);
        else
            path.lineTo(a);
        path.quadTo(pCurr, b);
    }
    path.closeSubpath();
    return path;
}

static void paintMessageIcon(QPainter &p, const QRectF &rect, int kind, const QColor &accent)
{
    const qreal s = std::min(rect.width(), rect.height());
    if (s <= 1.0)
        return;
    const qreal cx = rect.x() + rect.width() / 2.0;
    const qreal cy = rect.y() + rect.height() / 2.0;
    const qreal r = s * 0.44;
    p.save();
    p.setRenderHint(QPainter::Antialiasing, true);
    if (kind == 1) {                                 // warning: smooth amber triangle
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(0xf5, 0xb4, 0x00));
        p.drawPath(roundedTriangle(cx, cy + s * 0.03, r));
        const QColor ink(0x1a, 0x1a, 0x1a);
        const qreal sw = std::max(1.6, s * 0.095);
        p.setPen(QPen(ink, sw, Qt::SolidLine, Qt::RoundCap));
        p.drawLine(QPointF(cx, cy - s * 0.14), QPointF(cx, cy + s * 0.09));
        p.setPen(Qt::NoPen);
        p.setBrush(ink);
        const qreal dotR = std::max(1.0, s * 0.056);
        p.drawEllipse(QPointF(cx, cy + s * 0.23), dotR, dotR);
    } else if (kind == 3) {                          // critical: red circle + white X
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(0xe8, 0x11, 0x23));
        p.drawEllipse(QPointF(cx, cy), r, r);
        const qreal sw = std::max(1.6, s * 0.095);
        const qreal d = s * 0.175;
        p.setPen(QPen(Qt::white, sw, Qt::SolidLine, Qt::RoundCap));
        p.drawLine(QPointF(cx - d, cy - d), QPointF(cx + d, cy + d));
        p.drawLine(QPointF(cx + d, cy - d), QPointF(cx - d, cy + d));
    } else if (kind == 2) {                          // info: accent circle + white i
        p.setPen(Qt::NoPen);
        p.setBrush(accent);
        p.drawEllipse(QPointF(cx, cy), r, r);
        p.setBrush(Qt::white);
        const qreal dotR = std::max(1.0, s * 0.058);
        p.drawEllipse(QPointF(cx, cy - s * 0.19), dotR, dotR);
        const qreal sw = std::max(1.6, s * 0.095);
        p.setPen(QPen(Qt::white, sw, Qt::SolidLine, Qt::RoundCap));
        p.drawLine(QPointF(cx, cy - s * 0.04), QPointF(cx, cy + s * 0.22));
    } else {                                         // question: accent circle + vector ?
        p.setPen(Qt::NoPen);
        p.setBrush(accent);
        p.drawEllipse(QPointF(cx, cy), r, r);
        const qreal sw = std::max(1.6, s * 0.092);
        p.setPen(QPen(Qt::white, sw, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.setBrush(Qt::NoBrush);
        QPainterPath q;
        const qreal arcR = s * 0.125;
        q.moveTo(cx - arcR, cy - s * 0.13);
        q.arcTo(QRectF(cx - arcR, cy - s * 0.255, 2.0 * arcR, 2.0 * arcR), 180.0, -225.0);
        q.cubicTo(QPointF(cx + arcR * 0.45, cy + s * 0.02),
                  QPointF(cx, cy + s * 0.03),
                  QPointF(cx, cy + s * 0.095));
        p.drawPath(q);
        p.setPen(Qt::NoPen);
        p.setBrush(Qt::white);
        const qreal dotR = std::max(1.0, s * 0.056);
        p.drawEllipse(QPointF(cx, cy + s * 0.235), dotR, dotR);
    }
    p.restore();
}

class VectorMsgIconEngine : public QIconEngine {
public:
    VectorMsgIconEngine(int kind, const QString &accent) : kind(kind), accent(accent) {}
    QIconEngine *clone() const override { return new VectorMsgIconEngine(kind, accent); }
    void paint(QPainter *p, const QRect &rect, QIcon::Mode, QIcon::State) override
    {
        paintMessageIcon(*p, QRectF(rect), kind, QColor(accent));
    }
    QPixmap pixmap(const QSize &size, QIcon::Mode mode, QIcon::State state) override
    {
        return scaledPixmap(size, mode, state, 1.0);
    }
    QPixmap scaledPixmap(const QSize &size, QIcon::Mode mode, QIcon::State state, qreal scale) override
    {
        const qreal dpr = std::max(1.0, scale);
        const int lw = std::max(1, size.width()), lh = std::max(1, size.height());
        const int pw = std::max(1, qRound(lw * dpr)), ph = std::max(1, qRound(lh * dpr));
        QImage img(pw, ph, QImage::Format_ARGB32_Premultiplied);
        img.fill(Qt::transparent);
        img.setDevicePixelRatio(dpr);
        QPainter p(&img);
        paint(&p, QRect(0, 0, lw, lh), mode, state);
        p.end();
        QPixmap pm = QPixmap::fromImage(img);
        pm.setDevicePixelRatio(dpr);
        return pm;
    }
private:
    int kind;
    QString accent;
};

QPixmap messageIcon(int kind, int px)
{
    QPixmap pm(px, px);
    pm.fill(Qt::transparent);
    QPainter p(&pm);
    paintMessageIcon(p, QRectF(0, 0, px, px), kind, QColor(U::ShellTheme::accent()));
    return pm;
}

// The submenu arrow of a menu row: a small solid triangle, centred on the row's text line and
// set in from the right edge (Fusion puts it lower and against the border).
class MenuArrowStyle : public QProxyStyle {
public:
    using QProxyStyle::QProxyStyle;
    void drawPrimitive(PrimitiveElement pe, const QStyleOption *opt, QPainter *p, const QWidget *w) const override
    {
        if (pe == PE_IndicatorCheckBox || pe == PE_IndicatorRadioButton || pe == PE_IndicatorItemViewItemCheck) {
            drawIndicator(pe == PE_IndicatorItemViewItemCheck ? PE_IndicatorCheckBox : pe, opt, p);
            return;
        }
        if (pe == PE_IndicatorMenuCheckMark && w && w->inherits("QMenu")) {
            // One mark column for every menu: a check mark, or a dot for one-of-many groups,
            // centred at the same x whatever the menu holds (hard pixels, as the text).
            const auto *mi = qstyleoption_cast<const QStyleOptionMenuItem *>(opt);
            if (mi ? !mi->checked : !(opt->state & State_On))
                return;
            const int cx = P(15), cy = opt->rect.center().y();
            const QColor c = opt->state & State_Enabled ? QColor(Text) : QColor(Disabled);
            p->save();
            p->setRenderHint(QPainter::Antialiasing, false);
            if (mi && mi->checkType == QStyleOptionMenuItem::Exclusive) {
                const int r = P(3);
                p->setPen(Qt::NoPen);
                p->setBrush(c);
                for (int dy = -r; dy < r; ++dy) {               // a filled circle, row by row
                    const int half = int(std::sqrt(double(r * r) - (dy + 0.5) * (dy + 0.5)) + 0.5);
                    p->fillRect(cx - half, cy + dy, 2 * half, 1, c);
                }
            } else {
                const int t = qMax(1, P(1)), u = P(1);
                for (int i = 0; i <= 3 * u; ++i)                // short stroke down to the right...
                    p->fillRect(cx - 5 * u + i, cy - u + i, t, t + u / 2, c);
                for (int i = 0; i <= 7 * u; ++i)                // ...long stroke up to the right
                    p->fillRect(cx - 2 * u + i, cy + 2 * u - i, t, t + u / 2, c);
            }
            p->restore();
            return;
        }
        if (pe != PE_IndicatorArrowRight || !w || !w->inherits("QMenu")) {
            QProxyStyle::drawPrimitive(pe, opt, p, w);
            return;
        }
        const int h = P(7) | 1, wd = (h + 1) / 2;                 // odd height: a sharp tip
        const int x = w->width() - P(12) - wd;
        const int y = opt->rect.center().y() - h / 2 + arrowDy;
        p->save();
        p->setRenderHint(QPainter::Antialiasing, false);
        const QColor c = opt->state & State_Enabled ? QColor(Text) : opt->palette.color(QPalette::Disabled, QPalette::Text);
        for (int i = 0; i < wd; ++i)                              // column by column: hard pixels
            p->fillRect(x + i, y + i, 1, h - 2 * i, c);
        p->restore();
    }
    // Check boxes and radio buttons: the NFUA OS accent form, the same as the shell's Python
    // apps (the shared library 0.1.21): 13 logical px x scale; ticked = accent fill with a white tick,
    // on = accent ring with an accent dot; grey when disabled. Menu ticks are not these.
    int pixelMetric(PixelMetric m, const QStyleOption *opt, const QWidget *w) const override
    {
        if (m == PM_IndicatorWidth || m == PM_IndicatorHeight || m == PM_ExclusiveIndicatorWidth || m == PM_ExclusiveIndicatorHeight)
            return P(13);
        if (m == PM_MessageBoxIconSize)
            return P(36);
        return QProxyStyle::pixelMetric(m, opt, w);
    }
    static void drawIndicator(PrimitiveElement pe, const QStyleOption *opt, QPainter *p)
    {
        const bool on = opt->state & (State_On | State_NoChange), enabled = opt->state & State_Enabled;
        const bool lt = light();
        const QColor accent(0x00, 0x78, 0xd7), grey(lt ? 0xbfbfbf : 0x555555);
        const QColor ring = !enabled ? grey : lt ? QColor(0x333333) : QColor(0xc8c8c8);
        const QColor field(lt ? 0xffffff : 0x1a1a1a);
        const int s = P(13), lw = qMax(1, P(1));
        const QRect r(opt->rect.x() + (opt->rect.width() - s) / 2, opt->rect.y() + (opt->rect.height() - s) / 2, s, s);
        const qreal u = s / 13.0;                     // one logical pixel of the 13 px design
        p->save();
        if (pe == PE_IndicatorRadioButton) {
            p->setRenderHint(QPainter::Antialiasing, true);
            const QRectF c = QRectF(r).adjusted(lw / 2.0, lw / 2.0, -lw / 2.0, -lw / 2.0);
            p->setPen(QPen(on && enabled ? accent : ring, lw));
            p->setBrush(enabled ? QBrush(field) : QBrush(Qt::NoBrush));
            p->drawEllipse(c);
            if (on) {
                const qreal d = 6 * u;
                p->setPen(Qt::NoPen);
                p->setBrush(enabled ? accent : grey);
                p->drawEllipse(QRectF(r.x() + (s - d) / 2.0, r.y() + (s - d) / 2.0, d, d));
            }
        } else if (on) {                              // ticked (or partly): filled, white tick
            p->fillRect(r, enabled ? accent : grey);
            p->setRenderHint(QPainter::Antialiasing, true);
            p->setPen(QPen(Qt::white, 1.5 * u, Qt::SolidLine, Qt::FlatCap, Qt::MiterJoin));
            p->setBrush(Qt::NoBrush);
            if (opt->state & State_NoChange) {
                p->drawLine(QPointF(r.x() + 3 * u, r.y() + 6.5 * u), QPointF(r.x() + 10 * u, r.y() + 6.5 * u));
            } else {
                QPainterPath tick;
                tick.moveTo(r.x() + 2.9 * u, r.y() + 7.3 * u);
                tick.lineTo(r.x() + 5.9 * u, r.y() + 10.2 * u);
                tick.lineTo(r.x() + 11.4 * u, r.y() + 4.0 * u);
                p->drawPath(tick);
            }
        } else {                                      // unticked: outline, field inside (none when disabled)
            if (enabled)
                p->fillRect(r, field);
            p->fillRect(r.x(), r.y(), s, lw, ring);
            p->fillRect(r.x(), r.bottom() - lw + 1, s, lw, ring);
            p->fillRect(r.x(), r.y(), lw, s, ring);
            p->fillRect(r.right() - lw + 1, r.y(), lw, s, ring);
        }
        p->restore();
    }
    int styleHint(StyleHint hint, const QStyleOption *opt, const QWidget *w, QStyleHintReturn *ret) const override
    {
        if (hint == SH_DialogButtonBox_ButtonsHaveIcons)
            return 0;
        if (hint == SH_UnderlineShortcut)
            return underlines() ? 1 : 0;
        return QProxyStyle::styleHint(hint, opt, w, ret);
    }
    QIcon standardIcon(StandardPixmap sp, const QStyleOption *opt, const QWidget *w) const override
    {
        int kind = -1;
        if (sp == SP_MessageBoxQuestion) kind = 0;
        else if (sp == SP_MessageBoxWarning) kind = 1;
        else if (sp == SP_MessageBoxInformation) kind = 2;
        else if (sp == SP_MessageBoxCritical) kind = 3;
        if (kind >= 0) {
            const QString acc = U::ShellTheme::accent();
            if (acc != msgAccent) {
                msgIcons.clear();
                msgAccent = acc;
            }
            auto it = msgIcons.constFind(kind);
            if (it != msgIcons.constEnd())
                return *it;
            QIcon ic(new VectorMsgIconEngine(kind, acc));
            msgIcons.insert(kind, ic);
            return ic;
        }
        return QProxyStyle::standardIcon(sp, opt, w);
    }
    void polish(QWidget *w) override
    {
        QProxyStyle::polish(w);
        if (auto *mb = qobject_cast<QMessageBox *>(w)) {
            if (!mb->property("_nfua_layout_polished").toBool()) {
                mb->setProperty("_nfua_layout_polished", true);
                if (QLayout *lay = mb->layout()) {
                    lay->setContentsMargins(P(22), P(20), P(22), P(18));
                    if (auto *grid = qobject_cast<QGridLayout *>(lay)) {
                        grid->setHorizontalSpacing(P(16));
                        grid->setVerticalSpacing(P(14));
                    } else {
                        lay->setSpacing(P(14));
                    }
                }
                if (auto *box = mb->findChild<QDialogButtonBox *>())
                    box->setCenterButtons(false);
            }
        }
    }
    mutable QHash<int, QIcon> msgIcons;
    mutable QString msgAccent;
    int arrowDy = 0;
};

// Access-key underlines: hidden until Alt is pressed, shown while the menus are
// used from the keyboard, hidden again when that ends (menu closed, a click, another window).
static bool gUnderlines = false;
bool underlines() { return gUnderlines; }
void setUnderlines(bool on)
{
    if (gUnderlines == on)
        return;
    gUnderlines = on;
    for (QWidget *w : QApplication::allWidgets())
        if (w->isVisible() && (w->inherits("QMenuBar") || w->inherits("QMenu") || w->inherits("QAbstractButton") || w->inherits("QLabel")))
            w->update();
}
namespace {
class AltWatcher : public QObject {
public:
    using QObject::QObject;
    bool eventFilter(QObject *o, QEvent *e) override
    {
        switch (e->type()) {
        case QEvent::KeyPress:
            if (static_cast<QKeyEvent *>(e)->key() == Qt::Key_Alt)
                setUnderlines(true);
            else
                recheck();
            break;
        case QEvent::KeyRelease:
            recheck();
            break;
        case QEvent::MouseButtonPress:
        case QEvent::ApplicationDeactivate:
            setUnderlines(false);
            break;
        case QEvent::Hide:
            if (o->inherits("QMenu"))
                recheck();
            break;
        default:
            break;
        }
        return false;
    }
    // After the event has been handled: underlines stay only while Alt is held, a menu is open
    // or the menu bar is being walked with the keyboard.
    void recheck()
    {
        if (!gUnderlines || pending)
            return;
        pending = true;
        QTimer::singleShot(0, this, [this] {
            pending = false;
            if (!QApplication::activePopupWidget() && !(QGuiApplication::queryKeyboardModifiers() & Qt::AltModifier) && !menuBarBusy())
                setUnderlines(false);
        });
    }
    bool pending = false;
    static bool menuBarBusy()
    {
        for (QWidget *w : QApplication::topLevelWidgets())
            if (const auto *bar = w->findChild<QMenuBar *>())
                if (bar->activeAction())
                    return true;
        return false;
    }
};
}

void apply(QApplication &app)
{
    static bool styled = false;
    if (!styled) {
        styled = true;
        app.setStyle(new MenuArrowStyle(QStyleFactory::create(QStringLiteral("Fusion"))));
        app.installEventFilter(new AltWatcher(&app));
    }
    QPalette p;
    p.setColor(QPalette::Window, Bg);
    p.setColor(QPalette::WindowText, Text);
    p.setColor(QPalette::Base, Bg);
    p.setColor(QPalette::AlternateBase, Panel);
    p.setColor(QPalette::Text, Text);
    p.setColor(QPalette::Button, Sel);
    p.setColor(QPalette::ButtonText, Text);
    p.setColor(QPalette::Highlight, SelActive);
    p.setColor(QPalette::HighlightedText, Text);
    p.setColor(QPalette::ToolTipBase, Panel);
    p.setColor(QPalette::ToolTipText, Text);
    p.setColor(QPalette::PlaceholderText, Grey);
    p.setColor(QPalette::Disabled, QPalette::Text, Disabled);
    p.setColor(QPalette::Disabled, QPalette::ButtonText, Disabled);
    p.setColor(QPalette::Disabled, QPalette::WindowText, Disabled);
    p.setColor(QPalette::Link, Link);
    p.setColor(QPalette::LinkVisited, Link);
    app.setPalette(p);
    app.setStyleSheet(styleSheet());
}

QColor heat(double f)
{
    // Yellow-to-orange heat map on a dark background.
    static const QColor darkSteps[] = {{0x2c, 0x2a, 0x21}, {0x3d, 0x38, 0x22}, {0x57, 0x4c, 0x1f}, {0x7a, 0x62, 0x18},
                                       {0xa3, 0x74, 0x10}, {0xc4, 0x6a, 0x0e}, {0xd8, 0x4a, 0x16}};
    // white mode: pale yellow to orange
    static const QColor whiteSteps[] = {{0xff, 0xf4, 0xc4}, {0xf9, 0xec, 0xa8}, {0xff, 0xe4, 0x8a}, {0xff, 0xd2, 0x64},
                                        {0xff, 0xb8, 0x3c}, {0xff, 0xa0, 0x23}, {0xfc, 0x6b, 0x21}};
    const QColor *steps = g_light ? whiteSteps : darkSteps;
    if (f <= 0.0005)
        return steps[0];
    const double t = std::clamp(std::sqrt(f), 0.0, 1.0) * 6;   // sqrt: small loads stay visible
    const int i = std::min(5, static_cast<int>(t));
    const double k = t - i;
    const QColor &a = steps[i], &b = steps[i + 1];
    return QColor(int(a.red() + (b.red() - a.red()) * k), int(a.green() + (b.green() - a.green()) * k), int(a.blue() + (b.blue() - a.blue()) * k));
}

static QPixmap canvas(int px, qreal dpr)
{
    QPixmap pm(int(px * dpr), int(px * dpr));
    pm.setDevicePixelRatio(dpr);
    pm.fill(Qt::transparent);
    return pm;
}

QIcon appIcon()
{
    // The user's set picture "app-taskmgr" (slot taskmgr.app), the exact PNG per size, embedded
    // from icons/app by CMakeLists.txt (qt_add_resources): nothing drawn, nothing resampled.
    static QIcon icon;
    if (icon.isNull()) {
        for (int px : {16, 20, 22, 24, 32, 40, 48, 64, 96, 128, 192, 256})
            icon.addFile(QStringLiteral(":/icons/app/app-taskmgr_%1.png").arg(px), QSize(px, px));
    }
    return icon;
}

QSize fitToScreen(const QWidget *w, QSize want)
{
    const QScreen *sc = w && w->screen() ? w->screen() : QGuiApplication::primaryScreen();
    if (!sc)
        return want;
    // frame + title bar (the app's sizes are device pixels): the window manager's real one once the
    // window is mapped, at least a usual frame before
    QSize frame(P(12), P(40));
    if (w && w->isWindow() && w->isVisible())
        frame = frame.expandedTo(w->frameGeometry().size() - w->size());
    const QSize room = sc->availableGeometry().size() - frame;
    return want.boundedTo(room.expandedTo(QSize(P(160), P(110))));
}

QPixmap genericIcon(int kind, int px, qreal dpr)
{
    QHash<quint64, QPixmap> &cache = g_genericIcons;
    const quint64 key = (quint64(kind) << 32) | (quint64(px) << 8) | quint64(dpr * 8);
    auto it = cache.constFind(key);
    if (it != cache.constEnd())
        return *it;
    QPixmap pm = canvas(px, dpr);
    QPainter p(&pm);
    const qreal s = px;
    const qreal u = 1.0 / dpr;                       // one physical pixel
    auto snap = [&](qreal v) { return std::round(v * dpr) / dpr; };
    if (kind == 1) {                                 // gear
        p.setRenderHint(QPainter::Antialiasing, true);
        p.translate(s / 2, s / 2);
        p.setPen(Qt::NoPen);
        p.setBrush(g_light ? QColor(0x5f, 0x6b, 0x75) : QColor(0xb8, 0xc4, 0xcc));
        for (int i = 0; i < 8; ++i) {
            p.save();
            p.rotate(i * 45);
            p.drawRect(QRectF(-s * 0.09, -s * 0.44, s * 0.18, s * 0.2));
            p.restore();
        }
        p.drawEllipse(QPointF(0, 0), s * 0.32, s * 0.32);
        p.setBrush(Bg);
        p.drawEllipse(QPointF(0, 0), s * 0.13, s * 0.13);
    } else if (kind == 2) {                          // system: a small tower / chip
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(0x5a, 0x9b, 0xd5));
        p.drawRect(QRectF(snap(s * 0.19), snap(s * 0.19), snap(s * 0.62), snap(s * 0.62)));
        p.setBrush(QColor(0x1f, 0x3d, 0x5c));
        p.drawRect(QRectF(snap(s * 0.31), snap(s * 0.31), snap(s * 0.38), snap(s * 0.38)));
        p.setBrush(QColor(0x5a, 0x9b, 0xd5));
        for (int i = 0; i < 3; ++i) {
            const qreal o = snap(s * (0.28 + 0.19 * i));
            p.drawRect(QRectF(o, snap(s * 0.06), 2 * u, snap(s * 0.13)));
            p.drawRect(QRectF(o, snap(s * 0.81), 2 * u, snap(s * 0.13)));
            p.drawRect(QRectF(snap(s * 0.06), o, snap(s * 0.13), 2 * u));
            p.drawRect(QRectF(snap(s * 0.81), o, snap(s * 0.13), 2 * u));
        }
    } else {                                         // program / window: white pane, blue title bar
        const QRectF r(snap(s * 0.06), snap(s * 0.16), snap(s * 0.88), snap(s * 0.68));
        p.setPen(Qt::NoPen);
        p.setBrush(QColor(0xf2, 0xf2, 0xf2));
        p.drawRect(r);
        p.setBrush(kind == 3 ? QColor(0x9a, 0x9a, 0x9a) : QColor(0x1e, 0x90, 0xe0));
        p.drawRect(QRectF(r.left(), r.top(), r.width(), snap(s * 0.19)));
        p.setBrush(Qt::NoBrush);
        p.setPen(QPen(QColor(0x60, 0x70, 0x80), u));
        p.drawRect(r.adjusted(u / 2, u / 2, -u / 2, -u / 2));
    }
    p.end();
    cache.insert(key, pm);
    return pm;
}

void drawChevron(QPainter &p, const QRectF &r, bool open, const QColor &c)
{
    p.save();
    p.setRenderHint(QPainter::Antialiasing, true);
    p.setPen(QPen(c, 1.2 * scale, Qt::SolidLine, Qt::FlatCap, Qt::MiterJoin));
    const QPointF m = r.center();
    const qreal a = 3.5 * scale;
    QPainterPath path;
    if (open) {
        path.moveTo(m.x() - a, m.y() - a / 2);
        path.lineTo(m.x(), m.y() + a / 2);
        path.lineTo(m.x() + a, m.y() - a / 2);
    } else {
        path.moveTo(m.x() - a / 2, m.y() - a);
        path.lineTo(m.x() + a / 2, m.y());
        path.lineTo(m.x() - a / 2, m.y() + a);
    }
    p.drawPath(path);
    p.restore();
}

QString iconThemeName()
{
    const QString base = qEnvironmentVariable("XDG_CONFIG_HOME", QDir::homePath() + QStringLiteral("/.config"));
    const QByteArray xml = U::slurp(base + QStringLiteral("/xfce4/xfconf/xfce-perchannel-xml/xsettings.xml"), 1 << 16);
    const int at = xml.indexOf("\"IconThemeName\"");
    if (at >= 0) {
        const int v = xml.indexOf("value=\"", at);
        const int e = v >= 0 ? xml.indexOf('"', v + 7) : -1;
        if (e > v && e - v < 200)
            return QString::fromUtf8(xml.mid(v + 7, e - v - 7));
    }
    return QStringLiteral("hicolor");
}

} // namespace Theme
