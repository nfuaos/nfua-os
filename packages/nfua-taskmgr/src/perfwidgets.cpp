#include "perfwidgets.h"
#include "theme.h"
#include "util.h"
#include <QContextMenuEvent>
#include <QGridLayout>
#include <QHelpEvent>
#include <QJsonArray>
#include <QJsonObject>
#include <QPainter>
#include <QPainterPath>
#include <QToolTip>
#include <cmath>

static const QColor &kGraphBg = Theme::GraphBg;   // follows the mode
using Theme::P;

namespace GraphSpan {
static int g_samples = 0;
static int clampSpan(int n)
{
    return (n == 30 || n == 60 || n == 120 || n == 300 || n == 900) ? n : 60;
}
int samples()
{
    if (!g_samples)
        g_samples = clampSpan(U::cfg().num(QStringLiteral("perf/span"), 60));
    return g_samples;
}
void set(int n)
{
    g_samples = clampSpan(n);
    U::cfg().set(QStringLiteral("perf/span"), g_samples);
}
QString label()
{
    const int n = samples();
    return n < 120 ? QStringLiteral("%1 seconds").arg(n) : QStringLiteral("%1 minutes").arg(n / 60);
}
QString shortLabel()
{
    const int n = samples();
    return n < 120 ? QStringLiteral("%1s").arg(n) : QStringLiteral("%1m").arg(n / 60);
}
}

// Inside of a graph's frame: the curve must not paint over (or past) the one-pixel border.
static QRectF inside(const QRectF &g) { return QRectF(g.left() + 0.5, g.top() + 0.5, g.width() - 1, g.height() - 1); }

QSize Graph::minimumSizeHint() const { return QSize(P(60), P(compact ? 40 : 90)); }
QSize Graph::sizeHint() const { return QSize(P(400), P(compact ? 70 : 200)); }
QSize CoreGrid::minimumSizeHint() const { return QSize(P(160), P(90)); }
QSize MemoryBar::minimumSizeHint() const { return QSize(P(60), P(34)); }
QSize SideList::minimumSizeHint() const { return QSize(P(graphs() ? 150 : 110), P(100)); }
int SideList::itemHeight() const { return Theme::R(graphs() ? 62 : 44); }

void paintGrid(QPainter &p, const QRectF &r, const QColor &color, int cols, int rows, int phase)
{
    // One physical pixel wide, snapped to the pixel grid (cosmetic pen, no antialiasing).
    // One-pixel rectangles: plain fills are far cheaper than stroked lines.
    QColor c = color;
    c.setAlpha(46);
    p.setRenderHint(QPainter::Antialiasing, false);
    const int left = int(r.left()), top = int(r.top()), wpx = int(r.width()), hpx = int(r.height());
    for (int i = 1; i < rows; ++i) {
        const int y = int(std::round(r.top() + r.height() * i / rows));
        p.fillRect(QRect(left, y, wpx, 1), c);
    }
    // Vertical lines travel with the data.
    const qreal step = r.width() / cols * 0.9;      // a little closer together than an even split
    const qreal shift = cols > 0 ? std::fmod(phase * (r.width() / (GraphSpan::samples() - 1.0)), step) : 0;
    for (int i = 0; cols > 0 && r.right() - shift - i * step > r.left(); ++i) {
        const qreal x = std::round(r.right() - shift - i * step);
        if (x > r.left() && x < r.right())
            p.fillRect(QRect(int(x), top, 1, hpx), c);
    }
}

void paintSeries(QPainter &p, const QRectF &r, const Ring &ring, double max, const QColor &color, bool dashed, bool fill)
{
    const int span = GraphSpan::samples();
    const int n = qMin(ring.size(), span);          // the newest n samples
    if (n < 2 || max <= 0)
        return;
    const int first = ring.size() - n;
    const qreal dx = r.width() / (span - 1);
    QPolygonF line;
    line.reserve(n);
    for (int i = 0; i < n; ++i) {
        const qreal x = r.right() - (n - 1 - i) * dx;
        const qreal y = r.bottom() - qBound(0.0, double(ring.at(first + i)) / max, 1.0) * (r.height() - 1);
        line << QPointF(x, y);
    }
    if (fill) {
        // The area under the line: not smoothed (the smooth line on top covers its edge).
        QPolygonF area = line;
        area << QPointF(line.last().x(), r.bottom()) << QPointF(line.first().x(), r.bottom());
        QColor f = color;
        f.setAlpha(40);
        p.setRenderHint(QPainter::Antialiasing, false);
        p.setPen(Qt::NoPen);
        p.setBrush(f);
        p.drawPolygon(area);
    }
    p.setRenderHint(QPainter::Antialiasing, true);
    QPen pen(color, 1.2 * Theme::scale);
    if (dashed)
        pen.setStyle(Qt::DashLine);
    p.setPen(pen);
    p.setBrush(Qt::NoBrush);
    p.drawPolyline(line);
    p.setRenderHint(QPainter::Antialiasing, false);
}

static double niceMax(double v)
{
    if (v <= 0)
        return 1;
    const double e = std::pow(10.0, std::floor(std::log10(v)));
    const double m = v / e;
    // fine steps, so the highest value of the span fills most of the graph (it was 1 / 2 / 5: a
    // 2.4 Gbit/s transfer sat in the lower half of a "5" scale)
    for (double s : {1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0})
        if (m <= s)
            return s * e;
    return 10 * e;
}

// The top of an auto-scaled graph. softCap (a network link's speed) is the top whenever the
// highest value is at or just under it and the next nice step would be above it, so a transfer
// at full link speed fills the graph.
static double scaleMax(double peak, double softCap)
{
    const double nice = niceMax(peak * 1.05);
    if (softCap > 0 && nice > softCap && peak <= softCap * 1.03)
        return qMax(softCap, peak);
    return nice;
}

// ------------------------------------------------------------------ Graph
Graph::Graph(Theme::ColorRef c, QWidget *parent) : QWidget(parent), color(c)
{
    setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
    setAttribute(Qt::WA_OpaquePaintEvent);
}

double Graph::currentMax() const
{
    if (fixedMax > 0)
        return fixedMax;
    double m = 0;
    for (const Series &s : series)
        if (s.ring)
            m = qMax(m, double(s.ring->maxValue(GraphSpan::samples())));
    return scaleMax(m, softCap);
}

void Graph::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    p.fillRect(rect(), Theme::Bg);
    const QFontMetrics fm(font());
    const int th = compact ? 0 : fm.height() + P(2);
    const int bh = compact || !footer ? 0 : fm.height() + P(2);
    const QRectF g(0.5, th + 0.5, width() - 1, height() - th - bh - 1);
    const double max = currentMax();
    if (!compact) {
        p.setPen(Theme::Grey);
        const QString right = maxLabel && fixedMax <= 0 ? maxLabel(max) : maxText;
        const int rw = fm.horizontalAdvance(right);
        const QString cap = fm.elidedText(caption, Qt::ElideRight, width() - rw - P(captionMenu ? 22 : 8));
        p.drawText(QRect(0, 0, width() - rw - P(8), th), Qt::AlignLeft | Qt::AlignVCenter, cap);
        if (captionMenu)
            Theme::drawChevron(p, QRectF(fm.horizontalAdvance(cap) + P(3), 0, P(10), th), true, Theme::Grey);
        p.setPen(Theme::Grey);
        p.drawText(QRect(0, 0, width(), th), Qt::AlignRight | Qt::AlignVCenter, right);
        if (footer) {
            p.drawText(QRect(0, height() - bh, width(), bh), Qt::AlignLeft | Qt::AlignVCenter, GraphSpan::label());
            p.drawText(QRect(0, height() - bh, width(), bh), Qt::AlignRight | Qt::AlignVCenter, QStringLiteral("0"));
        }
    }
    p.fillRect(g, kGraphBg);
    const int phase = series.isEmpty() || !series.first().ring ? 0 : int(series.first().ring->pushes % 100000);
    paintGrid(p, g, color, compact ? 2 : 4, compact ? 4 : 10, phase);
    p.setClipRect(inside(g));
    for (const Series &s : series)
        if (s.ring)
            paintSeries(p, g, *s.ring, max, s.color, s.dashed, s.fill);
    p.setClipping(false);
    p.setPen(QPen(color.get(), 0));
    p.setBrush(Qt::NoBrush);
    p.drawRect(g);
    if (!overlay.isEmpty()) {
        p.setPen(Theme::Dim);
        p.drawText(g, Qt::AlignCenter, overlay);
    }
}

int Graph::captionWidth() const
{
    const QFontMetrics fm(font());
    return qMin(width(), fm.horizontalAdvance(caption) + P(16));
}
void Graph::mousePressEvent(QMouseEvent *e)
{
    const QFontMetrics fm(font());
    if (captionMenu && !compact && e->button() == Qt::LeftButton && e->pos().y() <= fm.height() + P(2) && e->pos().x() <= captionWidth()) {
        emit captionClicked(mapToGlobal(QPoint(0, fm.height() + P(2))));
        return;
    }
    QWidget::mousePressEvent(e);
}

// ------------------------------------------------------------------ CoreGrid
CoreGrid::CoreGrid(Core &c, QWidget *parent) : QWidget(parent), core(c)
{
    setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
    setAttribute(Qt::WA_OpaquePaintEvent);
}
QStringList coreLabels(const std::vector<char> &kinds)
{
    QStringList out;
    int pIdx = 0, eIdx = 0;
    for (char k : kinds)
        out << (k == 1 ? QStringLiteral("P%1").arg(pIdx++) : k == 2 ? QStringLiteral("E%1").arg(eIdx++) : QString());
    return out;
}

void CoreGrid::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    p.fillRect(rect(), Theme::Bg);
    const int n = int(core.hist.core.size());
    if (n <= 0)
        return;
    const QStringList labels = core.snap ? coreLabels(core.snap->sys.coreKind) : QStringList();
    // Columns chosen so the cells are wider than tall (16 cores -> 4 x 4, 32 -> 8 x 4).
    int cols = int(std::ceil(std::sqrt(double(n) * width() / qMax(1, height()) / 1.6)));
    cols = qBound(1, cols, n);
    const int rows = (n + cols - 1) / cols;
    const qreal gap = P(4);
    const qreal cw = (width() - gap * (cols - 1)) / cols, ch = (height() - gap * (rows - 1)) / rows;
    for (int i = 0; i < n; ++i) {
        const QRectF g(std::round((i % cols) * (cw + gap)) + 0.5, std::round((i / cols) * (ch + gap)) + 0.5, std::floor(cw) - 1, std::floor(ch) - 1);
        p.fillRect(g, kGraphBg);
        paintGrid(p, g, Theme::Cpu, 2, 4, int(core.hist.core[i].pushes % 100000));
        p.setClipRect(inside(g));
        paintSeries(p, g, core.hist.core[i], 100, Theme::Cpu, false, true);
        if (kernelTimes)
            paintSeries(p, g, core.hist.coreKernel[i], 100, Theme::CpuKernel, false, true);
        if (i < labels.size() && !labels[i].isEmpty()) {
            p.setPen(Theme::Grey);
            Theme::drawText(&p, inside(g).adjusted(P(3), P(1), 0, 0).toRect(), Qt::AlignLeft | Qt::AlignTop, labels[i]);
        }
        p.setClipping(false);
        p.setPen(QPen(Theme::Cpu, 0));
        p.setBrush(Qt::NoBrush);
        p.drawRect(g);
    }
}

// ------------------------------------------------------------------ MemoryBar
MemoryBar::MemoryBar(QWidget *parent) : QWidget(parent)
{
    setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
    setFixedHeight(P(34));
}
void MemoryBar::setValues(double a, double b, double c, double d)
{
    v[0] = a; v[1] = b; v[2] = c; v[3] = d;
    update();
}
void MemoryBar::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    const QRectF r(0.5, 0.5, width() - 1, height() - 1);
    p.fillRect(r, kGraphBg);
    const double total = v[0] + v[1] + v[2] + v[3];
    if (total > 0) {
        qreal x = r.left();
        QColor fills[4] = {Theme::MemFill, Theme::MemFill, Theme::MemFill, QColor(0, 0, 0, 0)};
        fills[0].setAlpha(150);
        fills[1].setAlpha(90);
        fills[2].setAlpha(40);
        for (int i = 0; i < 4; ++i) {
            const qreal w = r.width() * v[i] / total;
            p.fillRect(QRectF(x, r.top(), w, r.height()), fills[i]);
            x += w;
            if (i < 3 && w > 0.5) {
                p.setPen(QPen(Theme::Mem, 0));
                p.drawLine(QPointF(std::round(x), r.top()), QPointF(std::round(x), r.bottom()));
            }
        }
    }
    p.setPen(QPen(Theme::Mem, 0));
    p.setBrush(Qt::NoBrush);
    p.drawRect(r);
}
bool MemoryBar::event(QEvent *e)
{
    if (e->type() == QEvent::ToolTip) {
        const auto *he = static_cast<QHelpEvent *>(e);
        const double total = v[0] + v[1] + v[2] + v[3];
        static const char *names[] = {"In use", "Modified", "Standby", "Free"};
        static const char *help[] = {"Memory used by processes, drivers and the operating system",
                                     "Memory whose contents must be written to disk before it can be used for another purpose",
                                     "Memory that contains cached data and code that is not actively in use",
                                     "Memory that is not currently in use, and that will be repurposed first"};
        double x = 0;
        for (int i = 0; i < 4 && total > 0; ++i) {
            x += width() * v[i] / total;
            if (he->pos().x() <= x || i == 3) {
                QToolTip::showText(he->globalPos(), QStringLiteral("%1 (%2)\n%3").arg(QLatin1String(names[i]), U::fmtBytes(v[i] * 1024), QLatin1String(help[i])), this);
                return true;
            }
        }
    }
    return QWidget::event(e);
}

// ------------------------------------------------------------------ ElideLabel
void ElideLabel::setFullText(const QString &t)
{
    if (t == full)
        return;
    full = t;
    setToolTip(t);
    setText(fontMetrics().elidedText(full, Qt::ElideRight, qMax(20, width())));
}
void ElideLabel::resizeEvent(QResizeEvent *e)
{
    QLabel::resizeEvent(e);
    setText(fontMetrics().elidedText(full, Qt::ElideRight, qMax(20, width())));
}

// ------------------------------------------------------------------ StatPanel
StatPanel::StatPanel(QWidget *parent) : QWidget(parent), panelGap(P(18)), bigHGap(P(22))
{
    auto *lay = box = new QBoxLayout(QBoxLayout::LeftToRight, this);
    lay->setContentsMargins(0, P(6), 0, 0);
    lay->setSpacing(panelGap);
    left = new QWidget;
    bigGrid = new QGridLayout(left);
    bigGrid->setContentsMargins(0, 0, 0, 0);
    bigGrid->setHorizontalSpacing(bigHGap);
    bigGrid->setVerticalSpacing(P(8));
    right = new QWidget;
    pairGrid = new QGridLayout(right);
    pairGrid->setContentsMargins(0, P(2), 0, 0);
    pairGrid->setHorizontalSpacing(P(14));
    pairGrid->setVerticalSpacing(P(3));
    lay->addWidget(left, 0, Qt::AlignTop);
    lay->addWidget(right, 0, Qt::AlignTop);
    lay->addStretch(1);
}
void StatPanel::setCompactSpacing(int panelGapPx, int bigGapPx, int pairGapPx)
{
    panelGap = panelGapPx;
    bigHGap = bigGapPx;
    bigGrid->setHorizontalSpacing(bigHGap);
    pairGrid->setHorizontalSpacing(pairGapPx);
    if (box->direction() == QBoxLayout::LeftToRight)
        box->setSpacing(panelGap);
    resetColWidths();
    arrange();
}
void StatPanel::setColumnSeed(int col, const QString &sample)
{
    if (col < 0)
        return;
    colSeeds[col] = sample;
    arrange();
}
bool StatPanel::isStacked() const { return box->direction() != QBoxLayout::LeftToRight; }
void FitLabel::paintEvent(QPaintEvent *e)
{
    const QString t = text();
    const QFontMetrics fm(font());
    if (t.contains(QLatin1Char('\n')) || fm.horizontalAdvance(t) <= contentsRect().width()) {
        QLabel::paintEvent(e);                      // fits: the normal label (selectable text and all)
        return;
    }
    QPainter p(this);
    p.setPen(palette().color(foregroundRole()));
    p.drawText(contentsRect(), int(alignment() & Qt::AlignVertical_Mask) | Qt::AlignLeft, fm.elidedText(t, Qt::ElideRight, contentsRect().width()));
}

// A narrow page: the key/value table goes below the big values instead of beside them, and
// the panel never asks for more width than the page has (what does not fit is cut inside it).
QSize StatPanel::minimumSizeHint() const { return QSize(P(60), box->minimumSize().height()); }
// The arrangement follows both the width AND the contents: the values arrive after the page got
// its width (a fresh start straight on a page lays it out with empty values), and they grow later
// ("0 MB" -> "1.5 GB (12 MB)"). Deciding only on a resize left a fresh page side by side with cut
// values until the window was resized.
void StatPanel::resizeEvent(QResizeEvent *e)
{
    QWidget::resizeEvent(e);
    arrange();
}
void StatPanel::showEvent(QShowEvent *e)
{
    QWidget::showEvent(e);
    arrange();
}
void StatPanel::changeEvent(QEvent *e)
{
    QWidget::changeEvent(e);
    switch (e->type()) {
    case QEvent::FontChange:
    case QEvent::StyleChange:
    case QEvent::ApplicationFontChange:
        resetColWidths();
        arrange();
        break;
    default:
        break;
    }
}
bool StatPanel::event(QEvent *e)
{
    if (e->type() == QEvent::LayoutRequest)      // update latched column minimums before the layout runs
        syncColumns();
    const bool r = QWidget::event(e);
    if (e->type() == QEvent::LayoutRequest)      // a value's size changed (the layout is already updated)
        arrange();
#if QT_VERSION >= QT_VERSION_CHECK(6, 6, 0)
    else if (e->type() == QEvent::DevicePixelRatioChange || e->type() == QEvent::ScreenChangeInternal) {
        resetColWidths();
        arrange();
    }
#else
    else if (e->type() == QEvent::ScreenChangeInternal) {
        resetColWidths();
        arrange();
    }
#endif
    return r;
}
void StatPanel::resetColWidths()
{
    colMinW.clear();
    hasLatchedMetrics = false;
    if (bigGrid) {
        for (int c = 0; c < bigGrid->columnCount(); ++c)
            bigGrid->setColumnMinimumWidth(c, 0);
    }
}
void StatPanel::syncColumns()
{
    if (!bigGrid)
        return;
    if (oneColumn) {
        for (int c = 0; c < bigGrid->columnCount(); ++c)
            if (bigGrid->columnMinimumWidth(c) != 0)
                bigGrid->setColumnMinimumWidth(c, 0);
        return;
    }
    QLabel *sampleVal = nullptr;
    for (const BigBox &b : std::as_const(boxes)) {
        if ((!packed || !b.hidden) && b.val) {
            sampleVal = b.val;
            break;
        }
    }
    if (sampleVal) {
        sampleVal->ensurePolished();
        const QFont f = sampleVal->font();
        const qreal dpr = devicePixelRatioF();
        if (!hasLatchedMetrics || f != latchedFont || Theme::scale != latchedScale || !qFuzzyCompare(dpr, latchedDpr)) {
            colMinW.clear();
            latchedFont = f;
            latchedScale = Theme::scale;
            latchedDpr = dpr;
            hasLatchedMetrics = true;
        }
    }
    int k = 0;
    for (const BigBox &b : std::as_const(boxes)) {
        if (packed && b.hidden)
            continue;
        const int col = packed ? (k % 2) : b.col;
        const int span = packed ? 1 : b.span;
        ++k;
        if (span != 1)
            continue;
        if (colMinW.size() <= col)
            colMinW.resize(col + 1, 0);
        int w = qMax(colMinW[col], b.w->sizeHint().width());
        const auto seedIt = colSeeds.constFind(col);
        if (seedIt != colSeeds.constEnd() && !seedIt.value().isEmpty() && b.val) {
            b.val->ensurePolished();
            const int seedW = QFontMetrics(b.val->font()).horizontalAdvance(seedIt.value());
            w = qMax(w, seedW);
        }
        colMinW[col] = w;
    }
    const int cols = qMax(bigGrid->columnCount(), int(colMinW.size()));
    for (int c = 0; c < cols; ++c) {
        const int want = c < colMinW.size() ? colMinW[c] : 0;
        if (bigGrid->columnMinimumWidth(c) != want)
            bigGrid->setColumnMinimumWidth(c, want);
    }
}
void StatPanel::arrange()
{
    syncColumns();
    if (width() <= 0)
        return;
    // the width the big values need side by side (measured in the wide arrangement; kept while they
    // stand one below the other, and only ever raised there, so the two states do not flip back and forth)
    if (!oneColumn) {
        gridWidth = left->sizeHint().width();
    } else {
        for (const BigBox &b : std::as_const(boxes))
            if (!packed || !b.hidden)
                gridWidth = qMax(gridWidth, b.w->sizeHint().width());
    }
    const int hyst = P(16);
    const int need = gridWidth + right->sizeHint().width() + panelGap;
    const bool stacked = width() < (isStacked() ? need + hyst : need);
    const QBoxLayout::Direction want = stacked ? QBoxLayout::TopToBottom : QBoxLayout::LeftToRight;
    if (box->direction() != want) {
        box->setDirection(want);
        box->setSpacing(stacked ? P(8) : panelGap);
        updateGeometry();
    }
    // narrower still: the big values one below the other
    const bool single = stacked && width() < (oneColumn ? gridWidth + hyst : gridWidth);
    if (single != oneColumn) {
        oneColumn = single;
        placeBoxes();
        syncColumns();
        if (!single)
            gridWidth = left->sizeHint().width();
        updateGeometry();
    }
}
void StatPanel::placeBoxes()
{
    for (const BigBox &b : std::as_const(boxes))
        bigGrid->removeWidget(b.w);
    if (packed) {                                 // a fresh grid: no row or column of the old arrangement stays behind
        delete bigGrid;
        bigGrid = new QGridLayout(left);
        bigGrid->setContentsMargins(0, 0, 0, 0);
        bigGrid->setHorizontalSpacing(bigHGap);
        bigGrid->setVerticalSpacing(P(8));
    }
    int row = 0, k = 0;
    for (const BigBox &b : std::as_const(boxes)) {
        if (packed && b.hidden)
            continue;
        if (oneColumn)
            bigGrid->addWidget(b.w, row++, 0, Qt::AlignLeft | Qt::AlignTop);
        else if (packed) {
            bigGrid->addWidget(b.w, k / 2, k % 2, Qt::AlignLeft | Qt::AlignTop);
            ++k;
        } else
            bigGrid->addWidget(b.w, b.row, b.col, 1, b.span, Qt::AlignLeft | Qt::AlignTop);
    }
}
void StatPanel::setBigVisible(QLabel *value, bool on)
{
    for (BigBox &b : boxes) {
        if (!b.w->isAncestorOf(value) || b.hidden == !on)
            continue;
        b.hidden = !on;
        b.w->setVisible(on);
        packed = true;
        resetColWidths();
        placeBoxes();
        updateGeometry();
        arrange();
        return;
    }
}
QLabel *StatPanel::big(const QString &caption, int row, int col, int colSpan)
{
    auto *box = new QWidget;
    auto *v = new QVBoxLayout(box);
    v->setContentsMargins(0, 0, 0, 0);
    v->setSpacing(0);
    auto *cap = new FitLabel(caption);
    cap->setObjectName(QStringLiteral("dim"));
    auto *val = new FitLabel(QStringLiteral(" "));
    val->setObjectName(QStringLiteral("big"));
    v->addWidget(cap);
    v->addWidget(val);
    bigGrid->addWidget(box, row, col, 1, colSpan, Qt::AlignLeft | Qt::AlignTop);
    boxes.append({box, val, row, col, colSpan});
    return val;
}
QLabel *StatPanel::pair(const QString &key)
{
    auto *k = new FitLabel(key);
    k->setObjectName(QStringLiteral("dim"));
    auto *v = new FitLabel;
    v->setTextInteractionFlags(Qt::TextSelectableByMouse);
    pairGrid->addWidget(k, pairRow, 0, Qt::AlignLeft | Qt::AlignTop);
    pairGrid->addWidget(v, pairRow, 1, Qt::AlignLeft | Qt::AlignTop);
    ++pairRow;
    keyOf.insert(v, k);
    return v;
}
QJsonArray StatPanel::cutLabels() const
{
    QJsonArray out;
    if (!isVisible())
        return out;
    const QList<QLabel *> labels = findChildren<QLabel *>();
    for (QLabel *l : labels) {
        if (!dynamic_cast<FitLabel *>(l) || !l->isVisibleTo(this) || l->text().contains(QLatin1Char('\n')))
            continue;
        const int need = QFontMetrics(l->font()).horizontalAdvance(l->text());
        const int have = l->contentsRect().width();
        if (need <= have)
            continue;
        int room = width();
        if (const QLabel *k = keyOf.value(l))      // a value beside its key
            room -= QFontMetrics(k->font()).horizontalAdvance(k->text()) + pairGrid->horizontalSpacing();
        QJsonObject o;
        o[QStringLiteral("text")] = l->text();
        o[QStringLiteral("need")] = need;
        o[QStringLiteral("have")] = have;
        o[QStringLiteral("room")] = room;
        out.append(o);
    }
    return out;
}
void StatPanel::setPairVisible(QLabel *value, bool on)
{
    value->setVisible(on);
    if (QLabel *k = keyOf.value(value))
        k->setVisible(on);
}

// ------------------------------------------------------------------ SideList
SideList::SideList(QWidget *parent) : QWidget(parent)
{
    setAttribute(Qt::WA_OpaquePaintEvent);
    setMouseTracking(true);
    setFocusPolicy(Qt::StrongFocus);
    setSizePolicy(QSizePolicy::Fixed, QSizePolicy::Expanding);
}
QSize SideList::sizeHint() const { return QSize(P(graphs() ? 232 : 170), int(items.size()) * itemHeight() + P(8)); }
void SideList::relayout()
{
    setMinimumHeight(int(items.size()) * itemHeight() + P(8));
    updateGeometry();
    update();
}
void SideList::paintEvent(QPaintEvent *)
{
    QPainter p(this);
    p.fillRect(rect(), Theme::Bg);
    const int h = itemHeight();
    const QFontMetrics fm(font());
    QFont titleFont = font();
    titleFont.setPointSizeF(font().pointSizeF() + 3);
    const bool slim = width() < P(150);
    for (int i = 0; i < items.size(); ++i) {
        const SideItem &it = items[i];
        const QRect r(0, P(4) + i * h, width(), h);
        if (it.id == current)
            p.fillRect(r, Theme::SideSel);
        else if (i == hover)
            p.fillRect(r, Theme::SideHover);
        int x = P(10);
        if (graphs() && !slim) {
            const QRectF g(P(16) + 0.5, r.top() + P(8) + 0.5, P(70), h - P(17));
            p.fillRect(g, kGraphBg);
            const int span = GraphSpan::samples();
            const double max = it.max > 0 ? it.max : scaleMax(qMax(it.ring ? it.ring->maxValue(span) : 0.f, it.ring2 ? it.ring2->maxValue(span) : 0.f), it.softCap);
            p.setClipRect(inside(g));
            if (it.ring)
                paintSeries(p, g, *it.ring, max, it.color, false, true);
            if (it.ring2)
                paintSeries(p, g, *it.ring2, max, it.color, true, false);
            p.setClipping(false);
            p.setPen(QPen(it.color.get(), 0));
            p.setBrush(Qt::NoBrush);
            p.drawRect(g);
            x = P(98);
        } else {
            p.fillRect(QRect(P(6), r.top() + P(10), P(4), h - P(20)), it.color.get());
            x = P(18);
        }
        const int tw = width() - x - P(6);
        p.setPen(Theme::Text);
        p.setFont(titleFont);
        const QFontMetrics tfm(titleFont);
        int y = r.top() + P(graphs() ? 5 : 3);
        Theme::drawText(&p, QRect(x, y, tw, tfm.height()), Qt::AlignLeft | Qt::AlignVCenter, it.title);
        y += tfm.height();
        p.setFont(font());
        p.setPen(Theme::Dim);
        Theme::drawText(&p, QRect(x, y, tw, fm.height()), Qt::AlignLeft | Qt::AlignVCenter, shownLine1(it));
        if (graphs() && !it.line2.isEmpty())
            Theme::drawText(&p, QRect(x, y + fm.height(), tw, fm.height()), Qt::AlignLeft | Qt::AlignVCenter, it.line2);
    }
    if (!dragId.isEmpty() && dropAt >= 0)            // where the dragged item will land
        p.fillRect(QRect(P(4), P(4) + dropAt * h - P(1), width() - P(8), P(2)), Theme::Link);
}
int SideList::textLeft() const
{
    return graphs() && width() >= P(150) ? P(98) : P(18);
}
QString SideList::shownLine1(const SideItem &it) const
{
    const QFontMetrics fm(font());
    const int tw = width() - textLeft() - P(6);
    const QString &first = !graphs() && !it.compact.isEmpty() ? it.compact : it.line1;
    if (graphs() || fm.horizontalAdvance(first) <= tw || it.shorter.isEmpty())
        return first;
    for (const QString &t : it.shorter)
        if (fm.horizontalAdvance(t) <= tw)
            return t;
    return it.shorter.last();
}
bool SideList::line1Fits(const SideItem &it) const
{
    return QFontMetrics(font()).horizontalAdvance(shownLine1(it)) <= width() - textLeft() - P(6);
}
QString SideList::idAt(const QPoint &global) const
{
    const QPoint pos = mapFromGlobal(global);
    const int i = pos.y() < P(4) ? -1 : (pos.y() - P(4)) / itemHeight();
    return i >= 0 && i < items.size() && rect().contains(pos) ? items[i].id : QString();
}
void SideList::mousePressEvent(QMouseEvent *e)
{
    const int i = (e->pos().y() - P(4)) / itemHeight();
    if (i >= 0 && i < items.size() && e->button() == Qt::LeftButton && items[i].id != current)
        emit selected(items[i].id);
    if (i >= 0 && i < items.size() && e->button() == Qt::LeftButton) {
        pressId = items[i].id;
        pressY = e->pos().y();
    }
    setFocus();
}
void SideList::mouseReleaseEvent(QMouseEvent *e)
{
    if (e->button() != Qt::LeftButton)
        return;
    const QString id = dragId;
    const int to = dropAt;
    dragId.clear();
    pressId.clear();
    dropAt = -1;
    unsetCursor();
    update();
    if (!id.isEmpty() && to >= 0)
        emit moved(id, to);
}
void SideList::mouseMoveEvent(QMouseEvent *e)
{
    if ((e->buttons() & Qt::LeftButton) && !pressId.isEmpty()) {
        if (dragId.isEmpty() && qAbs(e->pos().y() - pressY) > P(6)) {
            dragId = pressId;
            setCursor(Qt::ClosedHandCursor);
        }
        if (!dragId.isEmpty()) {
            const int at = qBound(0, (e->pos().y() - P(4) + itemHeight() / 2) / itemHeight(), int(items.size()));
            if (at != dropAt) {
                dropAt = at;
                update();
            }
            return;
        }
    }
    const int i = (e->pos().y() - P(4)) / itemHeight();
    const int h = i >= 0 && i < items.size() ? i : -1;
    if (h != hover) {
        hover = h;
        update();
    }
}
void SideList::keyPressEvent(QKeyEvent *e)
{
    int cur = -1;
    for (int i = 0; i < items.size(); ++i)
        if (items[i].id == current)
            cur = i;
    if (e->key() == Qt::Key_Down && cur + 1 < items.size())
        emit selected(items[cur + 1].id);
    else if (e->key() == Qt::Key_Up && cur > 0)
        emit selected(items[cur - 1].id);
    else
        QWidget::keyPressEvent(e);
}
void SideList::contextMenuEvent(QContextMenuEvent *e) { emit menuRequested(e->globalPos()); }
