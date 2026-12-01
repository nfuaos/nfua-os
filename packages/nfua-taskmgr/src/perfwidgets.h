// Custom-painted pieces of the Performance tab: graphs, the device list, stat blocks.
#pragma once
#include "core.h"
#include "theme.h"
#include <QHash>
#include <QLabel>
#include <QVector>
#include <QWidget>
#include <functional>

// How many samples every graph shows (30, 60, 120, 300 or 900: "30 seconds" ... "15 minutes").
namespace GraphSpan {
int samples();
void set(int samples);                            // saved in the settings
QString label();                                  // "30 seconds", "60 seconds", "2 minutes", ...
QString shortLabel();                             // "30s", "60s", "2m", "5m", "15m"
}

struct Series {
    const Ring *ring = nullptr;
    Theme::ColorRef color;
    bool dashed = false, fill = true;
};

class Graph : public QWidget {
    Q_OBJECT
public:
    explicit Graph(Theme::ColorRef color, QWidget *parent = nullptr);
    void setSeries(const QVector<Series> &s) { series = s; update(); }
    void addSeries(const Ring *r, bool dashed = false, bool fill = true) { series.append({r, color, dashed, fill}); }
    QString caption, maxText, overlay;
    bool captionMenu = false;                     // the caption is a drop-down ("3D v"): click -> captionClicked
    double fixedMax = 100;                        // 0 = scale to the data
    double softCap = 0;                           // auto scale: stop here when the data is at or under it (link speed)
    std::function<QString(double)> maxLabel;      // text for the auto-scaled maximum
    bool footer = true, compact = false;
    double currentMax() const;
    QSize minimumSizeHint() const override;
    QSize sizeHint() const override;
signals:
    void doubleClicked();
    void captionClicked(const QPoint &global);
protected:
    void paintEvent(QPaintEvent *) override;
    void mousePressEvent(QMouseEvent *e) override;
    void mouseDoubleClickEvent(QMouseEvent *) override { emit doubleClicked(); }
private:
    int captionWidth() const;
    Theme::ColorRef color;
    QVector<Series> series;
};

// Hybrid CPUs: "P0", "P1" ... "E0", "E1" ... per logical CPU (by kind, in CPU order); empty when the
// CPU is not hybrid (SysStats::coreKind empty).
QStringList coreLabels(const std::vector<char> &kinds);

// All logical processors in one widget (one paint for the lot). On a hybrid CPU each graph carries
// its P / E label in the top left corner.
class CoreGrid : public QWidget {
    Q_OBJECT
public:
    explicit CoreGrid(Core &core, QWidget *parent = nullptr);
    bool kernelTimes = false;
    QSize minimumSizeHint() const override;
signals:
    void doubleClicked();
protected:
    void paintEvent(QPaintEvent *) override;
    void mouseDoubleClickEvent(QMouseEvent *) override { emit doubleClicked(); }
private:
    Core &core;
};

// Memory composition bar: in use | modified | standby | free.
class MemoryBar : public QWidget {
public:
    explicit MemoryBar(QWidget *parent = nullptr);
    void setValues(double inUse, double modified, double standby, double free);
    QSize minimumSizeHint() const override;
protected:
    void paintEvent(QPaintEvent *) override;
    bool event(QEvent *e) override;
private:
    double v[4] = {0, 0, 0, 0};
};

class ElideLabel : public QLabel {
public:
    explicit ElideLabel(QWidget *parent = nullptr) : QLabel(parent) { setMinimumWidth(20); }
    void setFullText(const QString &t);
    QSize minimumSizeHint() const override { return QSize(20, QLabel::minimumSizeHint().height()); }
protected:
    void resizeEvent(QResizeEvent *e) override;
private:
    QString full;
};

// A label that gives way: it may be made narrower than its text, which is then drawn shortened ("...").
class FitLabel : public QLabel {
public:
    using QLabel::QLabel;
    QSize minimumSizeHint() const override { return QSize(Theme::P(16), QLabel::minimumSizeHint().height()); }
protected:
    void paintEvent(QPaintEvent *e) override;
};

// Performance statistics: big values with small captions on the left, a key/value table on the right.
class StatPanel : public QWidget {
public:
    explicit StatPanel(QWidget *parent = nullptr);
    QSize minimumSizeHint() const override;
protected:
    void resizeEvent(QResizeEvent *e) override;
    void showEvent(QShowEvent *e) override;
    void changeEvent(QEvent *e) override;
    bool event(QEvent *e) override;
public:
    QLabel *big(const QString &caption, int row, int col, int colSpan = 1);
    QLabel *pair(const QString &key);
    void setPairVisible(QLabel *value, bool on);
    void setCompactSpacing(int panelGapPx, int bigGapPx, int pairGapPx);
    void setColumnSeed(int col, const QString &sample);
    bool isStacked() const;
    QWidget *leftWidget() const { return left; }
    QWidget *rightWidget() const { return right; }
    // A big value left out (the device does not report it): the others close up, two to a row in their
    // order, so no empty cell is left. Nothing moves while every big value stays shown.
    void setBigVisible(QLabel *value, bool on);
    // (tests) the shown values and captions drawn shortened: text, the width it needs, the width it
    // has, and the width the panel could give it (room); "cut although it fits" = need <= room.
    class QJsonArray cutLabels() const;
private:
    class QGridLayout *bigGrid;
    class QGridLayout *pairGrid;
    class QBoxLayout *box;
    QWidget *left, *right;
    int pairRow = 0;
    QHash<QLabel *, QLabel *> keyOf;
    struct BigBox { QWidget *w; QLabel *val; int row, col, span; bool hidden = false; };
    QVector<BigBox> boxes;
    QVector<int> colMinW;
    QHash<int, QString> colSeeds;
    QFont latchedFont;
    double latchedScale = 0.0;
    qreal latchedDpr = 0.0;
    bool hasLatchedMetrics = false;
    bool oneColumn = false;
    bool packed = false;                          // some big value was left out: the rest are placed in order
    void placeBoxes();
    void resetColWidths();
    void syncColumns();
    int gridWidth = 0;
    int panelGap = 0;
    int bigHGap = 0;
    void arrange();
};

struct SideItem {
    QString id, title, line1, line2;
    QString compact;             // what the second row says when the list has no third row (graphs hidden)
    QStringList shorter;         // shorter wordings of it, tried in order when it does not fit the list's width
    QString metric;              // GPU: the metric its little graph draws (tests)
    const Ring *ring = nullptr, *ring2 = nullptr;
    Theme::ColorRef color;
    double max = 100;                             // 0 = auto
    double softCap = 0;                           // as Graph::softCap
};

class SideList : public QWidget {
    Q_OBJECT
public:
    explicit SideList(QWidget *parent = nullptr);
    QVector<SideItem> items;
    QString current;
    bool showGraphs = true;     // the user's choice (Hide graphs / Show graphs)
    bool narrow = false;        // narrow window: graphs are left out whatever the choice
    bool graphs() const { return showGraphs && !narrow; }
    void relayout();
    QSize sizeHint() const override;
    QSize minimumSizeHint() const override;
    int itemHeight() const;
    QString idAt(const QPoint &global) const;
    QString shownLine1(const SideItem &it) const;      // line1, or the first of its shorter wordings that fits
    bool line1Fits(const SideItem &it) const;
    bool fits(const QString &text) const { return QFontMetrics(font()).horizontalAdvance(text) <= width() - textLeft() - Theme::P(6); }
    int textLeft() const;      // the device under a screen position
signals:
    void selected(const QString &id);
    void doubleClicked();
    void menuRequested(const QPoint &global);
    void moved(const QString &id, int toIndex);   // dragged to another place in the list
protected:
    void paintEvent(QPaintEvent *) override;
    void mousePressEvent(QMouseEvent *e) override;
    void mouseDoubleClickEvent(QMouseEvent *) override { emit doubleClicked(); }
    void mouseMoveEvent(QMouseEvent *e) override;
    void mouseReleaseEvent(QMouseEvent *e) override;
    void leaveEvent(QEvent *) override { hover = -1; update(); }
    void keyPressEvent(QKeyEvent *e) override;
    void contextMenuEvent(QContextMenuEvent *e) override;
private:
    int hover = -1;
    QString dragId;                               // the item being dragged (after the pointer moved far enough)
    QString pressId;
    int pressY = 0, dropAt = -1;
};

void paintSeries(QPainter &p, const QRectF &r, const Ring &ring, double max, const QColor &color, bool dashed, bool fill);
void paintGrid(QPainter &p, const QRectF &r, const QColor &color, int cols, int rows, int phase);
