#include "cpuread.h"
#include "perfwidgets.h"
#include "tabs.h"
#include "theme.h"
#include "util.h"
#include <QCryptographicHash>
#include <QInputDialog>
#include <QJsonArray>
#include <QScrollBar>
#include <arpa/inet.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netdb.h>

static QString gb(double kb, int decimals = 1) { return U::num(kb / (1024.0 * 1024.0), decimals) + QStringLiteral(" GB"); }
static QString num(double v, int decimals = 0) { return U::num(v, decimals); }
static QString sysText(const QString &path) { return QString::fromUtf8(U::slurp(path, 4096)).trimmed(); }

// ---------------------------------------------------------------- page base
class PerfPage : public QWidget {
public:
    PerfPage(Core &c, const QString &titleText, Theme::ColorRef col) : core(c), color(col)
    {
        setObjectName(QStringLiteral("page"));
        auto *outer = new QVBoxLayout(this);
        outer->setContentsMargins(0, 0, 0, 0);
        scroll = new QScrollArea;
        scroll->setWidgetResizable(true);
        scroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        scroll->setFrameShape(QFrame::NoFrame);
        outer->addWidget(scroll);
        auto *body = new QWidget;
        body->setObjectName(QStringLiteral("page"));
        scroll->setWidget(body);
        lay = new QVBoxLayout(body);
        lay->setContentsMargins(Theme::P(14), Theme::P(8), Theme::P(14), Theme::P(10));
        lay->setSpacing(Theme::P(6));
        header = new QWidget;
        auto *h = new QHBoxLayout(header);
        h->setContentsMargins(0, 0, 0, 0);
        title = new FitLabel(titleText);                         // a long disk name gives way in a narrow window
        title->setObjectName(QStringLiteral("pageTitle"));       // sizes come from the app style sheet (no per-widget sheets)
        model = new ElideLabel;
        model->setAlignment(Qt::AlignRight | Qt::AlignBottom);
        model->setObjectName(QStringLiteral("pageModel"));
        h->addWidget(title);
        h->addWidget(model, 1);
        lay->addWidget(header);
        graphs = new QVBoxLayout;
        graphs->setSpacing(Theme::P(6));
        lay->addLayout(graphs, 1);
        stats = new StatPanel;
        lay->addWidget(stats);
    }
    virtual void refresh() = 0;
    virtual void fillMenu(QMenu &) {}
    virtual QJsonObject dump() const
    {
        QJsonObject o;
        o["title"] = title->text();
        o["overflow"] = scroll->widget()->width() - scroll->viewport()->width();   // > 0: cut at the right border
        o["model"] = model->toolTip();
        QJsonObject values;
        const QList<QLabel *> labels = stats->findChildren<QLabel *>();
        QString lastKey;
        for (const QLabel *l : labels) {
            if (l->objectName() == QLatin1String("dim"))
                lastKey = l->text();
            else if (!lastKey.isEmpty() && l->objectName() != QLatin1String("pageTitle") && l->objectName() != QLatin1String("pageModel")) {
                values[lastKey] = l->text();
                lastKey.clear();
            }
        }
        o["stats"] = values;
        o["cut"] = stats->cutLabels();
        o["statsWidth"] = stats->width();
        o["vscroll"] = scroll->verticalScrollBar()->isVisible();   // the page needs a vertical scroll bar
        return o;
    }
    // (tests) where a widget sits on the page: [x, y, w, h], or null while it is hidden
    QJsonValue rectOf(const QWidget *w) const
    {
        if (!w || !w->isVisibleTo(this))
            return QJsonValue();
        const QPoint at = w->mapTo(this, QPoint(0, 0));
        return QJsonArray{at.x(), at.y(), w->width(), w->height()};
    }
    void setGraphOnly(bool on)
    {
        header->setVisible(!on);
        stats->setVisible(!on);
        lay->setContentsMargins(Theme::P(on ? 4 : 14), Theme::P(on ? 4 : 8), Theme::P(on ? 4 : 14), Theme::P(on ? 4 : 10));
        if (tail)
            lay->setStretch(lay->count() - 1, on ? 0 : tail);    // graph only: the graph has the whole page
    }
    std::function<void()> toggleSummary;
protected:
    Graph *addGraph(const QString &caption, double fixedMax, const QString &maxText, int stretch = 3)
    {
        auto *g = new Graph(color);
        g->caption = caption;
        g->fixedMax = fixedMax;
        g->maxText = maxText;
        graphs->addWidget(g, stretch);
        hook(g);
        return g;
    }
    void hook(Graph *g)
    {
        connect(g, &Graph::doubleClicked, this, [this] {
            if (toggleSummary)
                toggleSummary();
        });
    }
    // The graphs take only graphPart of the spare height; the rest stays free below the details.
    void shortenGraphs(int graphPart, int freePart)
    {
        lay->setStretchFactor(graphs, graphPart);
        lay->addStretch(tail = freePart);
    }
    int tail = 0;
    Core &core;
    Theme::ColorRef color;
    QScrollArea *scroll;
    QVBoxLayout *lay, *graphs;
    QWidget *header;
    QLabel *title;
    ElideLabel *model;
    StatPanel *stats;
};

// ---------------------------------------------------------------- CPU
namespace {
struct CpuInfo {
    QString model;
    int sockets = 1, cores = 0, logical = 0, pCores = 0, eCores = 0;
    double baseMHz = 0;
    bool virt = false;
    qint64 l1 = 0, l2 = 0, l3 = 0;     // KB
};
const CpuInfo &cpuInfo()
{
    static CpuInfo info;
    static bool done = false;
    if (done)
        return info;
    done = true;
    const QByteArray text = U::slurp(QString::fromStdString(CpuReader::path("/proc/cpuinfo")), 1 << 20);
    CpuReader cr;
    const std::vector<char> &kinds = cr.kinds();
    QSet<QByteArray> sockets, cores, pCores, eCores;
    QByteArray phys, coreId;
    int curCpu = -1;
    double bogo = 0;
    int listed = 0;
    auto flushBlock = [&] {
        if (curCpu < 0 || coreId.isEmpty())
            return;
        const QByteArray id = phys + ':' + coreId;
        cores.insert(id);
        const char k = size_t(curCpu) < kinds.size() ? kinds[size_t(curCpu)] : 0;
        if (k == 1)
            pCores.insert(id);
        else if (k == 2)
            eCores.insert(id);
    };
    for (const QByteArray &line : text.split('\n')) {
        if (line.trimmed().isEmpty()) {
            flushBlock();
            curCpu = -1;
            phys.clear();
            coreId.clear();
            continue;
        }
        const int colon = line.indexOf(':');
        if (colon < 0)
            continue;
        const QByteArray key = line.left(colon).trimmed(), val = line.mid(colon + 1).trimmed();
        if (key == "processor") {
            flushBlock();
            phys.clear();
            coreId.clear();
            curCpu = val.toInt();
            ++listed;
        } else if (key == "model name" && info.model.isEmpty())
            info.model = QString::fromUtf8(val);
        else if (key == "physical id") {
            phys = val;
            sockets.insert(val);
        } else if (key == "core id")
            coreId = val;
        else if (key == "flags" && !info.virt)
            info.virt = val.contains(" svm") || val.contains(" vmx");
        else if (key == "bogomips" && bogo == 0)
            bogo = val.toDouble();
    }
    flushBlock();
    info.sockets = qMax<qsizetype>(1, sockets.size());
    info.logical = CpuReader::fakeRoot() && listed ? listed : U::cpuCount();   // a stand-in tree: its own CPUs
    info.cores = cores.isEmpty() ? info.logical : int(cores.size());
    if (!pCores.isEmpty() && !eCores.isEmpty()) {
        info.pCores = int(pCores.size());
        info.eCores = int(eCores.size());
    }
    // The nominal clock: BogoMIPS is twice the TSC frequency on x86, and the TSC runs at the
    // CPU's rated speed whatever the BIOS pins the cores to.
    info.baseMHz = bogo / 2;
    QSet<QString> seen;
    const QString sysCpu = QString::fromStdString(CpuReader::path("/sys/devices/system/cpu"));
    const QStringList cpus = QDir(sysCpu).entryList({QStringLiteral("cpu[0-9]*")}, QDir::Dirs);
    for (const QString &cpu : cpus) {
        const QString base = QStringLiteral("%1/%2/cache").arg(sysCpu, cpu);
        const QStringList idx = QDir(base).entryList({QStringLiteral("index*")}, QDir::Dirs);
        for (const QString &i : idx) {
            const QString dir = base + QLatin1Char('/') + i;
            const QString level = sysText(dir + QStringLiteral("/level")), type = sysText(dir + QStringLiteral("/type"));
            const QString id = level + type + sysText(dir + QStringLiteral("/shared_cpu_list"));
            if (seen.contains(id))
                continue;
            seen.insert(id);
            QString size = sysText(dir + QStringLiteral("/size"));
            qint64 kb = size.endsWith(QLatin1Char('M')) ? size.chopped(1).toLongLong() * 1024 : size.chopped(1).toLongLong();
            if (level == QLatin1String("1"))
                info.l1 += kb;
            else if (level == QLatin1String("2"))
                info.l2 += kb;
            else if (level == QLatin1String("3"))
                info.l3 += kb;
        }
    }
    return info;
}
QString cacheText(qint64 kb) { return kb >= 1024 ? num(kb / 1024.0, kb % 1024 ? 1 : 0) + QStringLiteral(" MB") : num(double(kb)) + QStringLiteral(" KB"); }
}

class CpuPage : public PerfPage {
public:
    explicit CpuPage(Core &c) : PerfPage(c, QStringLiteral("CPU"), Theme::Cpu)
    {
        model->setFullText(cpuInfo().model);
        overall = addGraph(QStringLiteral("% Utilization"), 100, QStringLiteral("100%"));
        overall->addSeries(&core.hist.cpu);
        grid = new CoreGrid(core);
        gridBox = new QWidget;
        auto *gl = new QVBoxLayout(gridBox);
        gl->setContentsMargins(0, 0, 0, 0);
        gl->setSpacing(Theme::P(2));
        auto *cap = new QHBoxLayout;
        auto *l = overLabel = new QLabel;
        l->setObjectName(QStringLiteral("dim"));
        auto *r = new QLabel(QStringLiteral("100%"));
        r->setObjectName(QStringLiteral("dim"));
        cap->addWidget(l);
        cap->addStretch(1);
        cap->addWidget(r);
        gl->addLayout(cap);
        gl->addWidget(grid, 1);
        graphs->addWidget(gridBox, 3);
        for (QWidget *w : {static_cast<QWidget *>(overall), gridBox}) {   // clean minimum height (>= 160 px) with vertical stretch
            w->setMinimumHeight(Theme::P(180));
            w->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Expanding);
        }
        connect(grid, &CoreGrid::doubleClicked, this, [this] {
            if (toggleSummary)
                toggleSummary();
        });
        stats->setCompactSpacing(Theme::P(12), Theme::P(14), Theme::P(10));
        util = stats->big(QStringLiteral("Utilization"), 0, 0);
        speed = stats->big(QStringLiteral("Speed"), 0, 1, 2);
        procs = stats->big(QStringLiteral("Processes"), 1, 0);
        threads = stats->big(QStringLiteral("Threads"), 1, 1);
        handles = stats->big(QStringLiteral("Handles"), 1, 2);
        uptime = stats->big(QStringLiteral("Up time"), 2, 0, 3);
        const CpuInfo &ci = cpuInfo();
        stats->pair(QStringLiteral("Base speed:"))->setText(num(ci.baseMHz / 1000.0, 2) + QStringLiteral(" GHz"));
        stats->pair(QStringLiteral("Sockets:"))->setText(QString::number(ci.sockets));
        stats->pair(QStringLiteral("Cores:"))->setText(ci.pCores > 0 && ci.eCores > 0
                                                            ? QStringLiteral("%1 (%2P + %3E)").arg(ci.cores).arg(ci.pCores).arg(ci.eCores)
                                                            : QString::number(ci.cores));
        stats->pair(QStringLiteral("Logical processors:"))->setText(QString::number(ci.logical));
        if (ci.pCores > 0 && ci.eCores > 0)
            peClocks = stats->pair(QStringLiteral("P / E clocks:"));
        stats->pair(QStringLiteral("Virtualization:"))->setText(ci.virt ? QStringLiteral("Enabled") : QStringLiteral("Not capable"));
        stats->pair(QStringLiteral("L1 cache:"))->setText(cacheText(ci.l1));
        stats->pair(QStringLiteral("L2 cache:"))->setText(cacheText(ci.l2));
        stats->pair(QStringLiteral("L3 cache:"))->setText(cacheText(ci.l3));
        perCore = U::cfg().flag(QStringLiteral("perf/cpuPerCore"), false);
        kernelTimes = U::cfg().flag(QStringLiteral("perf/kernelTimes"), false);
        applyMode();
    }
    void applyMode()
    {
        overall->setVisible(!perCore);
        gridBox->setVisible(perCore);
        grid->kernelTimes = kernelTimes;
        QVector<Series> s{{&core.hist.cpu, Theme::Cpu, false, true}};
        if (kernelTimes)
            s.append({&core.hist.cpuKernel, Theme::CpuKernel, false, true});
        overall->setSeries(s);
    }
    static float headlineMhz(const SysStats &y)
    {
        if (y.mhzHeadline > 0.f)
            return y.mhzHeadline;
        return y.mhzP > 0.f && y.mhzE > 0.f ? qMax(y.mhzPMax, y.mhzEMax) : y.mhz;
    }
    void refresh() override
    {
        if (!core.snap)
            return;
        const SysStats &y = core.snap->sys;
        util->setText(QString::number(qRound(y.cpu)) + QLatin1Char('%'));
        const bool hybrid = y.mhzP > 0 && y.mhzE > 0;
        const float shownMhz = headlineMhz(y);
        speed->setText(num(shownMhz / 1000.0, 2) + QStringLiteral(" GHz"));
        if (hybrid) {
            if (!peClocks)
                peClocks = stats->pair(QStringLiteral("P / E clocks:"));
            peClocks->setText(num(y.mhzP / 1000.0, 2) + QStringLiteral(" / ") + num(y.mhzE / 1000.0, 2) + QStringLiteral(" GHz"));
        }
        procs->setText(QString::number(y.processes));
        threads->setText(QString::number(y.threads));
        handles->setText(QString::number(y.handles));
        uptime->setText(U::fmtDuration(y.uptimeSec));
        if (y.cpuThrottle >= 0) {                     // only where the kernel reports thermal throttling
            if (!throttle) {
                throttle = stats->pair(QStringLiteral("Throttling:"));
                throttle->setToolTip(QStringLiteral("The CPU slowed itself down to stay within its temperature limit (in the last 5 seconds)"));
            }
            throttle->setText(y.cpuThrottle ? QStringLiteral("Yes, temperature") : QStringLiteral("No"));
        }
        if (perCore) {
            const QString over = QStringLiteral("% Utilization over ") + GraphSpan::label();
            if (overLabel->text() != over)
                overLabel->setText(over);
            grid->update();
        } else {
            overall->update();
        }
    }
    static SideItem side(Core &core)
    {
        SideItem it;
        it.id = QStringLiteral("cpu");
        it.title = QStringLiteral("CPU");
        it.ring = &core.hist.cpu;
        it.color = Theme::Cpu;
        if (core.snap) {
            // Single clean line: "0% 0.69 GHz (40 °C)" (hybrid uses busy-weighted clock, fallback to P+E peak)
            const SysStats &y = core.snap->sys;
            const float shownMhz = headlineMhz(y);
            QString l = QStringLiteral("%1% %2 GHz").arg(qRound(y.cpu)).arg(num(shownMhz / 1000.0, 2));
            const QString bare = l;
            if (!std::isnan(y.cpuTempC))
                l += QStringLiteral(" (%1 °C)").arg(qRound(y.cpuTempC));
            it.line1 = l;
            if (l != bare)
                it.shorter << bare;                       // a narrow list drops the temperature first
        }
        return it;
    }
    void fillMenu(QMenu &menu) override
    {
        QMenu *change = menu.addMenu(QStringLiteral("Change graph to"));
        QAction *a = change->addAction(QStringLiteral("Overall utilization"));
        a->setCheckable(true);
        a->setChecked(!perCore);
        QAction *b = change->addAction(QStringLiteral("Logical processors"));
        b->setCheckable(true);
        b->setChecked(perCore);
        connect(a, &QAction::triggered, this, [this] { setPerCore(false); });
        connect(b, &QAction::triggered, this, [this] { setPerCore(true); });
        QAction *k = menu.addAction(QStringLiteral("Show kernel times"));
        k->setCheckable(true);
        k->setChecked(kernelTimes);
        connect(k, &QAction::triggered, this, [this](bool on) {
            kernelTimes = on;
            U::cfg().set(QStringLiteral("perf/kernelTimes"), on);
            applyMode();
        });
    }
    void setPerCore(bool on)
    {
        perCore = on;
        U::cfg().set(QStringLiteral("perf/cpuPerCore"), on);
        applyMode();
    }
    QJsonObject dump() const override
    {
        QJsonObject o = PerfPage::dump();
        o["perCore"] = perCore;
        o["cores"] = int(core.hist.core.size());
        o["coreLabels"] = QJsonArray::fromStringList(core.snap ? coreLabels(core.snap->sys.coreKind) : QStringList());
        o["tempC"] = core.snap && !std::isnan(core.snap->sys.cpuTempC) ? QJsonValue(core.snap->sys.cpuTempC) : QJsonValue();
        QJsonObject geom;
        geom["overall"] = rectOf(overall);
        geom["gridBox"] = rectOf(gridBox);
        geom["statsLeft"] = rectOf(stats->leftWidget());
        geom["statsRight"] = rectOf(stats->rightWidget());
        geom["sideBySide"] = !stats->isStacked();
        geom["scale"] = Theme::scale;
        geom["page"] = QJsonArray{0, 0, width(), height()};
        o["geom"] = geom;
        return o;
    }
    bool perCore = false, kernelTimes = false;
private:
    Graph *overall;
    CoreGrid *grid;
    QWidget *gridBox;
    QLabel *util, *speed, *procs, *threads, *handles, *uptime, *overLabel;
    QLabel *throttle = nullptr;                   // made when the CPU reports throttling at all
    QLabel *peClocks = nullptr;                   // made on hybrid P + E CPUs
};

// ---------------------------------------------------------------- Memory
class MemPage : public PerfPage {
public:
    explicit MemPage(Core &c) : PerfPage(c, QStringLiteral("Memory"), Theme::Mem)
    {
        usage = addGraph(QStringLiteral("Memory usage"), 100, QString());
        usage->addSeries(&core.hist.mem);
        auto *cap = new QLabel(QStringLiteral("Memory composition"));
        cap->setObjectName(QStringLiteral("dim"));
        graphs->addWidget(cap);
        bar = new MemoryBar;
        graphs->addWidget(bar);
        inUse = stats->big(QStringLiteral("In use (Compressed)"), 0, 0);
        avail = stats->big(QStringLiteral("Available"), 0, 1);
        committed = stats->big(QStringLiteral("Committed"), 1, 0);
        cached = stats->big(QStringLiteral("Cached"), 1, 1);
        paged = stats->big(QStringLiteral("Paged pool"), 2, 0);
        nonPaged = stats->big(QStringLiteral("Non-paged pool"), 2, 1);
        speed = stats->pair(QStringLiteral("Speed:"));
        slotsLbl = stats->pair(QStringLiteral("Slots used:"));
        form = stats->pair(QStringLiteral("Form factor:"));
        zram = stats->pair(QStringLiteral("Compressed (zram):"));
        swapLbl = stats->pair(QStringLiteral("Swap in use:"));
        for (QLabel *l : {speed, slotsLbl, form})
            stats->setPairVisible(l, false);
        loadDmi();
    }
    void loadDmi()
    {
        // Module speed / slotsLbl need the firmware tables (root). Asked once, then cached.
        const QString cache = U::cfg().cacheDir() + QStringLiteral("/dmi-memory.txt");
        if (QFile::exists(cache)) {
            applyDmi(U::slurp(cache));
            return;
        }
        if (qEnvironmentVariableIntValue("NFUA_TASKMGR_NO_SUDO"))
            return;
        auto *p = new QProcess(this);
        Ctl::configureChild(*p);
        connect(p, &QProcess::finished, this, [this, p, cache](int code, QProcess::ExitStatus) {
            const QByteArray out = p->readAllStandardOutput();
            p->deleteLater();
            if (code != 0 || out.isEmpty())
                return;
            QDir().mkpath(U::cfg().cacheDir());
            QFile f(cache);
            if (f.open(QIODevice::WriteOnly))
                f.write(out);
            applyDmi(out);
        });
        connect(p, &QProcess::errorOccurred, this, [p](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart)
                p->deleteLater();
        });
        p->start(QStringLiteral("sudo"), {QStringLiteral("-n"), QStringLiteral("dmidecode"), QStringLiteral("-t"), QStringLiteral("17")});
    }
    void applyDmi(const QByteArray &text)
    {
        int total = 0, used = 0;
        QString spd, ff;
        bool populated = false;
        for (const QByteArray &raw : text.split('\n')) {
            const QByteArray line = raw.trimmed();
            if (line.startsWith("Memory Device")) {
                ++total;
                populated = false;
            } else if (line.startsWith("Size:")) {
                populated = !line.contains("No Module");
                used += populated;
            } else if (populated && line.startsWith("Configured Memory Speed:") && spd.isEmpty()) {
                spd = QString::fromLatin1(line.mid(24).trimmed());
            } else if (populated && line.startsWith("Speed:") && spd.isEmpty() && !line.contains("Unknown")) {
                spd = QString::fromLatin1(line.mid(6).trimmed());
            } else if (populated && line.startsWith("Form Factor:") && ff.isEmpty()) {
                ff = QString::fromLatin1(line.mid(12).trimmed());
            }
        }
        if (!total)
            return;
        spd.replace(QStringLiteral("MT/s"), QStringLiteral("MHz"));
        speed->setText(spd);
        slotsLbl->setText(QStringLiteral("%1 of %2").arg(used).arg(total));
        form->setText(ff);
        stats->setPairVisible(speed, !spd.isEmpty());
        stats->setPairVisible(slotsLbl, true);
        stats->setPairVisible(form, !ff.isEmpty());
    }
    void refresh() override
    {
        if (!core.snap)
            return;
        const SysStats &y = core.snap->sys;
        if (y.memTotal <= 0)
            return;
        model->setFullText(gb(double(y.memTotal)));
        usage->maxText = gb(double(y.memTotal));
        const double modified = double(y.dirty + y.writeback);
        const double standby = qMax(0.0, double(y.cached + y.buffers + y.sreclaim - y.shmem) - modified);
        const double free = double(y.memFree);
        const double used = qMax(0.0, double(y.memTotal) - free - standby - modified);
        bar->setValues(used, modified, standby, free);
        inUse->setText(QStringLiteral("%1 (%2)").arg(gb(used), y.zramUsed >= 1024 * 1024 ? gb(double(y.zramUsed)) : num(y.zramUsed / 1024.0) + QStringLiteral(" MB")));
        avail->setText(gb(double(y.memAvail)));
        committed->setText(QStringLiteral("%1/%2").arg(num(y.committed / (1024.0 * 1024), 1), gb(double(y.commitLimit))));
        cached->setText(gb(double(y.cached + y.buffers + y.sreclaim)));
        paged->setText(y.sreclaim >= 1024 * 1024 ? gb(double(y.sreclaim)) : num(y.sreclaim / 1024.0) + QStringLiteral(" MB"));
        nonPaged->setText(y.sunreclaim >= 1024 * 1024 ? gb(double(y.sunreclaim)) : num(y.sunreclaim / 1024.0) + QStringLiteral(" MB"));
        zram->setText(y.zramOrig > 0 ? QStringLiteral("%1 stored in %2").arg(U::fmtBytes(y.zramOrig * 1024.0), U::fmtBytes(y.zramUsed * 1024.0)) : QStringLiteral("Nothing"));
        swapLbl->setText(y.swapTotal > 0 ? QStringLiteral("%1 of %2").arg(U::fmtBytes((y.swapTotal - y.swapFree) * 1024.0), U::fmtBytes(y.swapTotal * 1024.0)) : QStringLiteral("None"));
        usage->update();
    }
    static SideItem side(Core &core)
    {
        SideItem it;
        it.id = QStringLiteral("mem");
        it.title = QStringLiteral("Memory");
        it.ring = &core.hist.mem;
        it.color = Theme::Mem;
        if (core.snap && core.snap->sys.memTotal > 0) {
            const SysStats &y = core.snap->sys;
            it.line1 = QStringLiteral("%1/%2 (%3%)").arg(num((y.memTotal - y.memAvail) / (1024.0 * 1024), 1), gb(double(y.memTotal))).arg(qRound(100.0 * (y.memTotal - y.memAvail) / y.memTotal));
        }
        return it;
    }
private:
    Graph *usage;
    MemoryBar *bar;
    QLabel *inUse, *avail, *committed, *cached, *paged, *nonPaged, *speed, *slotsLbl, *form, *zram, *swapLbl;
};

// ---------------------------------------------------------------- Disk
// Every path is taken under $NFUA_DISK_ROOT (unset = "/"), so tests run on stand-in trees.
static QString diskRoot()
{
    QString r = qEnvironmentVariable("NFUA_DISK_ROOT");
    while (r.endsWith(QLatin1Char('/')))
        r.chop(1);
    return r;
}
// The physical disks under a block device: a partition gives its disk, a device-mapper / md volume
// (LUKS, LVM, RAID) is followed down its slaves, through every layer, to the disks it sits on.
static void physicalDisks(const QString &root, const QString &name, QStringList &disks, int depth = 0)
{
    const QString sys = QFileInfo(root + QStringLiteral("/sys/class/block/") + name).canonicalFilePath();
    if (sys.isEmpty() || depth > 16)
        return;
    const QStringList slaves = QDir(sys + QStringLiteral("/slaves")).entryList(QDir::Dirs | QDir::NoDotAndDotDot | QDir::System, QDir::Name);
    if (!slaves.isEmpty()) {
        for (const QString &s : slaves)
            physicalDisks(root, s, disks, depth + 1);
        return;
    }
    const QString disk = QFile::exists(sys + QStringLiteral("/partition")) ? sys.section(QLatin1Char('/'), -2, -2) : name;
    if (!disks.contains(disk))
        disks << disk;
}
// disk -> its mount points (a volume spread over several disks counts for each of them)
QHash<QString, QStringList> diskMounts()
{
    const QString root = diskRoot();
    QHash<QString, QStringList> mounts;
    const QByteArray mtab = U::slurp(root + QStringLiteral("/proc/self/mounts"), 1 << 18);
    for (const QByteArray &line : mtab.split('\n')) {
        const QList<QByteArray> f = line.split(' ');
        if (f.size() < 2 || !f[0].startsWith("/dev/"))
            continue;
        const QString src = root + QString::fromUtf8(f[0]);
        QString part = QFileInfo(src).canonicalFilePath().section(QLatin1Char('/'), -1);
        if (part.isEmpty())
            part = src.section(QLatin1Char('/'), -1);
        const QString mp = QString::fromUtf8(f[1]).replace(QStringLiteral("\\040"), QStringLiteral(" "));
        QStringList disks;
        physicalDisks(root, part, disks);
        for (const QString &disk : std::as_const(disks))
            if (!mounts[disk].contains(mp))
                mounts[disk] << mp;
    }
    return mounts;
}
// --disk-list: read only, which disk holds which mount points and which one is the system disk, as JSON
QByteArray diskProbe()
{
    const QHash<QString, QStringList> mounts = diskMounts();
    QJsonObject o, m;
    QJsonArray system;
    QStringList keys = mounts.keys();
    keys.sort();
    for (const QString &k : std::as_const(keys)) {
        m[k] = QJsonArray::fromStringList(mounts.value(k));
        if (mounts.value(k).contains(QStringLiteral("/")))
            system << k;
    }
    o[QStringLiteral("mounts")] = m;
    o[QStringLiteral("system")] = system;
    return QJsonDocument(o).toJson(QJsonDocument::Compact);
}

namespace {
struct DiskInfo { QString dev, model, type, label, key; qint64 bytes = 0; bool system = false; QStringList mounts; };
QVector<DiskInfo> scanDisks(const QStringList &devs)
{
    QVector<DiskInfo> out;
    const QHash<QString, QStringList> mounts = diskMounts();
    for (const QString &dev : devs) {
        DiskInfo d;
        d.dev = dev;
        const QString base = QStringLiteral("/sys/block/") + dev;
        d.model = sysText(base + QStringLiteral("/device/model"));
        d.bytes = sysText(base + QStringLiteral("/size")).toLongLong() * 512;
        const bool rot = sysText(base + QStringLiteral("/queue/rotational")) == QLatin1String("1");
        d.type = dev.startsWith(QLatin1String("nvme")) ? QStringLiteral("SSD (NVMe)") : rot ? QStringLiteral("HDD") : QStringLiteral("SSD");
        if (sysText(base + QStringLiteral("/removable")) == QLatin1String("1"))
            d.type = QStringLiteral("Removable");
        d.mounts = mounts.value(dev);
        d.system = d.mounts.contains(QStringLiteral("/"));
        // The user's own name follows the drive itself (its world-wide id), not the sdX letter.
        QString ident = sysText(base + QStringLiteral("/device/wwid"));
        if (ident.isEmpty())
            ident = sysText(base + QStringLiteral("/wwid"));
        if (ident.isEmpty())
            ident = d.model + QLatin1Char('/') + QString::number(d.bytes);
        d.key = QStringLiteral("perf/diskName/") + QString::fromLatin1(QCryptographicHash::hash(ident.toUtf8(), QCryptographicHash::Md5).toHex());
        out << d;
    }
    // The system disk is Disk 0 (C:); the others follow in name order.
    std::stable_sort(out.begin(), out.end(), [](const DiskInfo &a, const DiskInfo &b) { return a.system > b.system; });
    for (int i = 0; i < out.size(); ++i) {
        DiskInfo &d = out[i];
        QStringList names;
        for (const QString &m : std::as_const(d.mounts)) {
            if (m == QLatin1String("/") || m.startsWith(QLatin1String("/boot")))
                continue;
            names << m.section(QLatin1Char('/'), -1);
        }
        d.label = QStringLiteral("Disk %1").arg(i) + (d.system ? QStringLiteral(" (C:)") : names.isEmpty() ? QString() : QStringLiteral(" (%1)").arg(names.join(QStringLiteral(", "))));
        const QString own = U::cfg().value(d.key).toString().trimmed();
        if (!own.isEmpty())
            d.label = own;
    }
    return out;
}
QString rateLabel(double v) { return U::fmtRateBytes(v); }
}

static QString compactMounts(const DiskInfo &d, QString *tooltip)
{
    if (d.mounts.isEmpty())
        return QStringLiteral("Not mounted");
    if (d.mounts.size() == 1)
        return d.mounts.first();
    if (tooltip)
        *tooltip = d.mounts.join(QLatin1Char('\n'));
    QStringList order;
    for (const char *pref : {"/", "/home"}) {
        const QString p = QString::fromLatin1(pref);
        if (d.mounts.contains(p))
            order << p;
    }
    for (const QString &m : d.mounts)
        if (!order.contains(m))
            order << m;
    if (d.system) {
        if (order.size() == 2)
            return QStringLiteral("C: (%1, %2)").arg(order[0], order[1]);
        const QString two = QStringLiteral("C: (%1, %2, +%3 more)").arg(order[0], order[1]).arg(order.size() - 2);
        if (two.size() <= 30)
            return two;
        return QStringLiteral("C: (%1, +%2 more)").arg(order[0]).arg(order.size() - 1);
    }
    if (order.size() == 2 && order[0].size() + order[1].size() <= 26)
        return QStringLiteral("%1, %2").arg(order[0], order[1]);
    return QStringLiteral("%1, +%2 more").arg(order[0]).arg(order.size() - 1);
}

class DiskPage : public PerfPage {
public:
    DiskPage(Core &c, const DiskInfo &d) : PerfPage(c, d.label, Theme::Disk), info(d)
    {
        model->setFullText(d.model);
        active = addGraph(QStringLiteral("Active time"), 100, QStringLiteral("100%"));
        active->addSeries(&core.hist.diskActive[d.dev]);
        rate = addGraph(QStringLiteral("Disk transfer rate"), 0, QString(), 2);
        rate->maxLabel = [](double m) { return rateLabel(m); };
        rate->setSeries({{&core.hist.diskRead[d.dev], Theme::Disk, false, true}, {&core.hist.diskWrite[d.dev], Theme::Disk, true, false}});
        stats->setCompactSpacing(Theme::P(12), Theme::P(14), Theme::P(10));
        act = stats->big(QStringLiteral("Active time"), 0, 0);
        resp = stats->big(QStringLiteral("Average response time"), 0, 1);
        rd = stats->big(QStringLiteral("Read speed"), 1, 0);
        wr = stats->big(QStringLiteral("Write speed"), 1, 1);
        stats->setColumnSeed(0, QStringLiteral("999.9 MB/s"));
        stats->setColumnSeed(1, QStringLiteral("999.9 MB/s"));
        stats->pair(QStringLiteral("Capacity:"))->setText(U::fmtBytes(double(d.bytes), 0));
        stats->pair(QStringLiteral("Device:"))->setText(QStringLiteral("/dev/") + d.dev);
        QString mountTip;
        mounted = stats->pair(QStringLiteral("Mounted at:"));
        mounted->setText(compactMounts(d, &mountTip));
        if (!mountTip.isEmpty())
            mounted->setToolTip(mountTip);
        stats->pair(QStringLiteral("System disk:"))->setText(d.system ? QStringLiteral("Yes") : QStringLiteral("No"));
        stats->pair(QStringLiteral("Type:"))->setText(d.type);
    }
    QJsonObject dump() const override
    {
        QJsonObject o = PerfPage::dump();
        if (mounted && !mounted->toolTip().isEmpty())
            o["mountsTooltip"] = mounted->toolTip();
        QJsonObject geom;
        geom["active"] = rectOf(active);
        geom["rate"] = rectOf(rate);
        geom["statsLeft"] = rectOf(stats->leftWidget());
        geom["statsRight"] = rectOf(stats->rightWidget());
        geom["sideBySide"] = !stats->isStacked();
        geom["scale"] = Theme::scale;
        geom["page"] = QJsonArray{0, 0, width(), height()};
        o["geom"] = geom;
        return o;
    }
    static const DiskStat *statOf(Core &core, const QString &dev)
    {
        if (core.snap)
            for (const DiskStat &s : core.snap->sys.disks)
                if (s.dev == dev)
                    return &s;
        return nullptr;
    }
    const DiskStat *stat() const { return statOf(core, info.dev); }
    void refresh() override
    {
        const DiskStat *s = stat();
        if (!s)
            return;
        act->setText(QString::number(qRound(s->activePct)) + QLatin1Char('%'));
        resp->setText(num(s->respMs, 1) + QStringLiteral(" ms"));
        rd->setText(rateLabel(s->readBps));
        wr->setText(rateLabel(s->writeBps));
        active->update();
        rate->update();
    }
    static SideItem side(Core &core, const DiskInfo &info)
    {
        SideItem it;
        it.id = QStringLiteral("disk:") + info.dev;
        it.title = info.label;
        it.ring = &core.hist.diskActive[info.dev];
        it.color = Theme::Disk;
        it.line1 = info.type;
        if (const DiskStat *s = statOf(core, info.dev))
            it.line2 = QString::number(qRound(s->activePct)) + QLatin1Char('%');
        return it;
    }
    DiskInfo info;
private:
    Graph *active, *rate;
    QLabel *act, *resp, *rd, *wr, *mounted = nullptr;
};

// ---------------------------------------------------------------- Network
namespace {
struct NetInfo {
    QString dev, title, category, connType, model, mac;
};

QString ueventVal(const QString &path, const QByteArray &key)
{
    const QByteArray raw = U::slurp(path, 8192);
    const QByteArray prefix = key + '=';
    for (const QByteArray &line : raw.split('\n'))
        if (line.startsWith(prefix))
            return QString::fromUtf8(line.mid(prefix.size())).trimmed();
    return {};
}

QString linkTail(const QString &path)
{
    const QFileInfo fi(path);
    QString p = fi.canonicalFilePath();
    if (p.isEmpty())
        p = fi.symLinkTarget();
    return p.section(QLatin1Char('/'), -1);
}

QString cleanVendorName(QString v)
{
    static const char *const kNoise[] = {
        " Semiconductor Co., Ltd.", " Semiconductor", " Co., Ltd.", " Co., Ltd",
        " Corporation", " Corp.", " Technologies", " Technology",
        " Electronics", " Systems", " Inc.", " Ltd.", " GmbH",
    };
    for (const char *s : kNoise) {
        const int at = v.indexOf(QLatin1String(s), 0, Qt::CaseInsensitive);
        if (at > 0)
            v.truncate(at);
    }
    return v.trimmed().remove(QLatin1Char(','));
}

QString normalizeHex4(QString s)
{
    s = s.trimmed().toLower();
    if (s.startsWith(QLatin1String("0x")))
        s = s.mid(2);
    if (s.size() > 4)
        s = s.right(4);
    while (s.size() < 4 && !s.isEmpty())
        s.prepend(QLatin1Char('0'));
    return s;
}

QString lookupHwIds(const char *const *relFiles, const QString &venHex, const QString &devHex)
{
    const QString ven = normalizeHex4(venHex), dev = normalizeHex4(devHex);
    if (ven.size() != 4 || dev.size() != 4)
        return {};
    const QString root = U::netRoot();
    QStringList candidates;
    for (int i = 0; relFiles[i]; ++i) {
        if (!root.isEmpty())
            candidates << root + QLatin1Char('/') + QLatin1String(relFiles[i]);
        candidates << QLatin1Char('/') + QLatin1String(relFiles[i]);
    }
    const QByteArray wantVen = ven.toLatin1(), wantDev = dev.toLatin1();
    for (const QString &path : candidates) {
        const QFileInfo fi(path);
        if (!fi.exists() || !fi.isFile() || fi.size() > (8 << 20))
            continue;
        QFile f(path);
        if (!f.open(QIODevice::ReadOnly))
            continue;
        bool inVendor = false;
        QString vendorShort;
        for (int lineCount = 0; !f.atEnd() && lineCount < 250000; ++lineCount) {
            const QByteArray line = f.readLine(4096);
            if (line.isEmpty() || line[0] == '#')
                continue;
            if (line[0] != '\t') {
                if (inVendor)
                    break;
                if (line.size() > 6 && line.left(4).toLower() == wantVen) {
                    inVendor = true;
                    vendorShort = cleanVendorName(QString::fromUtf8(line.mid(6)).trimmed());
                }
                continue;
            }
            if (line.size() > 7 && line[1] != '\t' && line.mid(1, 4).toLower() == wantDev) {
                QString devName = QString::fromUtf8(line.mid(6)).trimmed();
                if (!vendorShort.isEmpty() && !devName.startsWith(vendorShort, Qt::CaseInsensitive))
                    return vendorShort + QLatin1Char(' ') + devName;
                return devName;
            }
        }
    }
    return {};
}

QString resolveNetModel(const QString &dev, const QString &subsys, const QString &driver, const QString &category, const QString &connType)
{
    if (!U::isValidNetDev(dev))
        return {};
    if (subsys == QLatin1String("usb") || QFile::exists(U::netSys(dev, "device/../idVendor"))
        || QFile::exists(U::netSys(dev, "device/idVendor"))) {
        const QString usbBase = QFile::exists(U::netSys(dev, "device/../idVendor"))
                                    ? QStringLiteral("device/..")
                                    : QStringLiteral("device");
        const QString prod = sysText(U::netSys(dev, qPrintable(usbBase + QStringLiteral("/product"))));
        const QString mfg = cleanVendorName(sysText(U::netSys(dev, qPrintable(usbBase + QStringLiteral("/manufacturer")))));
        if (!prod.isEmpty())
            return !mfg.isEmpty() && !prod.startsWith(mfg, Qt::CaseInsensitive) ? mfg + QLatin1Char(' ') + prod : prod;
        const QString vid = sysText(U::netSys(dev, qPrintable(usbBase + QStringLiteral("/idVendor"))));
        const QString pid = sysText(U::netSys(dev, qPrintable(usbBase + QStringLiteral("/idProduct"))));
        static const char *const kUsbFiles[] = {"usr/share/hwdata/usb.ids", "usr/share/misc/usb.ids", nullptr};
        const QString idName = lookupHwIds(kUsbFiles, vid, pid);
        if (!idName.isEmpty())
            return idName;
    }
    QString pVen = sysText(U::netSys(dev, "device/vendor"));
    QString pDev = sysText(U::netSys(dev, "device/device"));
    if (pVen.isEmpty() || pDev.isEmpty()) {
        const QString pciId = ueventVal(U::netSys(dev, "device/uevent"), "PCI_ID");
        if (pciId.contains(QLatin1Char(':'))) {
            pVen = pciId.section(QLatin1Char(':'), 0, 0);
            pDev = pciId.section(QLatin1Char(':'), 1, 1);
        }
    }
    if (!pVen.isEmpty() && !pDev.isEmpty()) {
        static const char *const kPciFiles[] = {"usr/share/hwdata/pci.ids", "usr/share/misc/pci.ids", nullptr};
        const QString idName = lookupHwIds(kPciFiles, pVen, pDev);
        if (!idName.isEmpty())
            return idName;
    }
    if (!driver.isEmpty())
        return QStringLiteral("%1 (%2)").arg(dev, driver);
    if (!connType.isEmpty() && connType != category)
        return QStringLiteral("%1 (%2)").arg(dev, connType);
    return dev;
}

NetInfo classifyNet(const QString &dev)
{
    NetInfo info;
    info.dev = dev;
    if (!U::isValidNetDev(dev)) {
        info.category = info.connType = info.title = QStringLiteral("Ethernet");
        info.model = dev;
        return info;
    }
    info.mac = sysText(U::netSys(dev, "address")).toUpper();
    const QString devtype = ueventVal(U::netSys(dev, "uevent"), "DEVTYPE").toLower();
    const int arpType = sysText(U::netSys(dev, "type")).toInt();
    const bool hasWireless = QFile::exists(U::netSys(dev, "wireless")) || QFile::exists(U::netSys(dev, "phy80211"));
    const bool hasTunFlags = QFile::exists(U::netSys(dev, "tun_flags"));
    const bool hasBridge = QFile::exists(U::netSys(dev, "bridge"));

    QString driver = linkTail(U::netSys(dev, "device/driver"));
    if (driver.isEmpty())
        driver = ueventVal(U::netSys(dev, "device/uevent"), "DRIVER");
    if (driver.isEmpty())
        driver = ueventVal(U::netSys(dev, "uevent"), "DRIVER");
    const QString dlow = driver.toLower();

    QString subsys = linkTail(U::netSys(dev, "device/subsystem")).toLower();
    if (subsys.isEmpty())
        subsys = ueventVal(U::netSys(dev, "device/uevent"), "SUBSYSTEM").toLower();
    if (subsys.isEmpty()) {
        const QString ma = ueventVal(U::netSys(dev, "device/uevent"), "MODALIAS").toLower();
        if (ma.startsWith(QLatin1String("usb:")))
            subsys = QStringLiteral("usb");
        else if (ma.startsWith(QLatin1String("pci:")))
            subsys = QStringLiteral("pci");
    }

    static const QStringList kBtDrivers = {QStringLiteral("bnep"), QStringLiteral("btusb")};
    static const QStringList kCellDrivers = {
        QStringLiteral("qmi_wwan"), QStringLiteral("cdc_mbim"), QStringLiteral("huawei_cdc_ncm"), QStringLiteral("rndis_wlan"),
    };
    static const QStringList kUsbEthDrivers = {
        QStringLiteral("r8152"), QStringLiteral("cdc_ether"), QStringLiteral("cdc_ncm"),
        QStringLiteral("asix"), QStringLiteral("ax88179_178a"), QStringLiteral("rndis_host"), QStringLiteral("usbnet"),
    };
    static const QStringList kVirtualDrivers = {
        QStringLiteral("bridge"), QStringLiteral("veth"), QStringLiteral("macvlan"), QStringLiteral("dummy"), QStringLiteral("bonding"),
    };

    if (hasWireless || devtype == QLatin1String("wlan") || arpType == 801 || arpType == 802) {
        info.category = QStringLiteral("Wi-Fi");
        info.connType = QStringLiteral("802.11");
    } else if (devtype == QLatin1String("bluetooth") || kBtDrivers.contains(dlow) || dev.startsWith(QLatin1String("bnep"))) {
        info.category = QStringLiteral("Bluetooth");
        info.connType = QStringLiteral("Bluetooth");
    } else if (devtype == QLatin1String("wwan") || kCellDrivers.contains(dlow)
               || dev.startsWith(QLatin1String("wwan")) || dev.startsWith(QLatin1String("wwp"))) {
        info.category = QStringLiteral("Cellular");
        info.connType = QStringLiteral("Cellular");
    } else if (hasTunFlags || arpType == 65534 || devtype == QLatin1String("wireguard")
               || dlow == QLatin1String("wireguard") || dlow == QLatin1String("tun")
               || dev.startsWith(QLatin1String("wg")) || dev.startsWith(QLatin1String("tun"))
               || dev.startsWith(QLatin1String("tap")) || dev.startsWith(QLatin1String("tailscale"))
               || dev.startsWith(QLatin1String("zt")) || dev.startsWith(QLatin1String("proton"))) {
        info.category = QStringLiteral("VPN");
        if (devtype == QLatin1String("wireguard") || dlow == QLatin1String("wireguard")
            || dev.startsWith(QLatin1String("wg")) || dev.startsWith(QLatin1String("tailscale")))
            info.connType = QStringLiteral("WireGuard");
        else if (hasTunFlags || dlow == QLatin1String("tun") || dev.startsWith(QLatin1String("tun")) || dev.startsWith(QLatin1String("tap")))
            info.connType = QStringLiteral("TUN/TAP");
        else
            info.connType = QStringLiteral("VPN");
    } else if (hasBridge || devtype == QLatin1String("bridge") || devtype == QLatin1String("vlan")
               || devtype == QLatin1String("bond") || devtype == QLatin1String("veth")
               || kVirtualDrivers.contains(dlow)
               || dev.startsWith(QLatin1String("virbr")) || dev.startsWith(QLatin1String("docker"))
               || dev.startsWith(QLatin1String("br-")) || dev.startsWith(QLatin1String("veth"))
               || dev.startsWith(QLatin1String("vboxnet")) || dev.startsWith(QLatin1String("vmnet"))) {
        info.category = QStringLiteral("Virtual / Bridge");
        if (hasBridge || devtype == QLatin1String("bridge") || dev.startsWith(QLatin1String("br-"))
            || dev.startsWith(QLatin1String("virbr")) || dev.startsWith(QLatin1String("docker")))
            info.connType = QStringLiteral("Bridge");
        else if (devtype == QLatin1String("vlan"))
            info.connType = QStringLiteral("VLAN");
        else if (devtype == QLatin1String("bond"))
            info.connType = QStringLiteral("Bond");
        else
            info.connType = QStringLiteral("Virtual");
    } else if (subsys == QLatin1String("usb") || kUsbEthDrivers.contains(dlow)
               || QFile::exists(U::netSys(dev, "device/../idVendor"))
               || dev.startsWith(QLatin1String("enx"))) {
        info.category = QStringLiteral("USB Ethernet");
        info.connType = QStringLiteral("USB Ethernet");
    } else {
        info.category = QStringLiteral("Ethernet");
        info.connType = QStringLiteral("Ethernet");
    }
    info.title = info.category;
    info.model = resolveNetModel(dev, subsys, driver, info.category, info.connType);
    return info;
}

QVector<NetInfo> scanNets(const QStringList &devs)
{
    QVector<NetInfo> out;
    out.reserve(devs.size());
    QHash<QString, int> totals, seen;
    for (const QString &dev : devs) {
        if (!U::isValidNetDev(dev))
            continue;
        NetInfo info = classifyNet(dev);
        totals[info.category] += 1;
        out << info;
    }
    for (NetInfo &info : out) {
        const int idx = ++seen[info.category];
        if (totals.value(info.category) > 1 && idx > 1)
            info.title = QStringLiteral("%1 %2").arg(info.category).arg(idx);
    }
    return out;
}
}

class NetPage : public PerfPage {
public:
    NetPage(Core &c, const NetInfo &ni) : PerfPage(c, ni.title, Theme::Net), dev(ni.dev), info(ni)
    {
        model->setFullText(ni.model);
        graph = addGraph(QStringLiteral("Throughput"), 0, QString());
        graph->maxLabel = [](double m) { return U::fmtRateBits(m); };
        graph->setSeries({{&core.hist.netRx[dev], Theme::Net, false, true}, {&core.hist.netTx[dev], Theme::Net, true, false}});
        send = stats->big(QStringLiteral("Send"), 0, 0);
        recv = stats->big(QStringLiteral("Receive"), 1, 0);
        stats->setColumnSeed(0, QStringLiteral("999.9 Mbps"));
        stats->pair(QStringLiteral("Adapter name:"))->setText(dev);
        stats->pair(QStringLiteral("Connection type:"))->setText(ni.connType);
        link = stats->pair(QStringLiteral("Link speed:"));
        ip4 = stats->pair(QStringLiteral("IPv4 address:"));
        ip6 = stats->pair(QStringLiteral("IPv6 address:"));
        stats->pair(QStringLiteral("Physical address:"))->setText(ni.mac.isEmpty() ? QStringLiteral("-") : ni.mac);
        addresses();
    }
    void addresses()
    {
        QString v4, v6;
        struct ifaddrs *list = nullptr;
        if (::getifaddrs(&list) == 0) {
            for (struct ifaddrs *a = list; a; a = a->ifa_next) {
                if (!a->ifa_addr || dev != QLatin1String(a->ifa_name))
                    continue;
                char host[NI_MAXHOST];
                const int fam = a->ifa_addr->sa_family;
                if (fam != AF_INET && fam != AF_INET6)
                    continue;
                if (::getnameinfo(a->ifa_addr, fam == AF_INET ? sizeof(struct sockaddr_in) : sizeof(struct sockaddr_in6), host, sizeof host, nullptr, 0, NI_NUMERICHOST) != 0)
                    continue;
                QString text = QString::fromLatin1(host).section(QLatin1Char('%'), 0, 0);
                if (fam == AF_INET && v4.isEmpty())
                    v4 = text;
                else if (fam == AF_INET6 && (v6.isEmpty() || v6.startsWith(QLatin1String("fe80"))))
                    v6 = text;
            }
            ::freeifaddrs(list);
        }
        ip4->setText(v4.isEmpty() ? QStringLiteral("-") : v4);
        ip6->setText(v6.isEmpty() ? QStringLiteral("-") : v6);
        const int mbps = sysText(U::netSys(dev, "speed")).toInt();
        graph->softCap = mbps > 0 ? mbps * 1e6 / 8 : 0;          // bytes per second: full link speed = top of the graph
        linkCap()[dev] = graph->softCap;
        link->setText(mbps > 0 ? (mbps >= 1000 ? num(mbps / 1000.0, mbps % 1000 ? 1 : 0) + QStringLiteral(" Gbps") : QString::number(mbps) + QStringLiteral(" Mbps")) : QStringLiteral("-"));
    }
    static QHash<QString, double> &linkCap() { static QHash<QString, double> caps; return caps; }
    static const NetStat *statOf(Core &core, const QString &dev)
    {
        if (core.snap)
            for (const NetStat &s : core.snap->sys.nets)
                if (s.dev == dev)
                    return &s;
        return nullptr;
    }
    const NetStat *stat() const { return statOf(core, dev); }
    void refresh() override
    {
        const NetStat *s = stat();
        if (!s)
            return;
        send->setText(U::fmtRateBits(s->txBps));
        recv->setText(U::fmtRateBits(s->rxBps));
        if (++ticks % 10 == 0)
            addresses();
        graph->update();
    }
    void setTestRates(const QString &tx, const QString &rx)
    {
        send->setText(tx);
        recv->setText(rx);
    }
    QJsonObject dump() const override
    {
        QJsonObject o = PerfPage::dump();
        QJsonObject geom;
        geom["statsLeft"] = rectOf(stats->leftWidget());
        geom["statsRight"] = rectOf(stats->rightWidget());
        geom["sideBySide"] = !stats->isStacked();
        geom["scale"] = Theme::scale;
        geom["page"] = QJsonArray{0, 0, width(), height()};
        o["geom"] = geom;
        return o;
    }
    // Three rows: the adapter kind, send, receive (no interface name: it is on the page, top
    // right and "Adapter name"). With the graphs hidden a row has two lines only, so both rates
    // share the second one, shortened in steps when the list is too narrow for them.
    static void rateLines(SideItem &it, double txBps, double rxBps)
    {
        const QString tx = U::fmtRateBits(txBps), rx = U::fmtRateBits(rxBps);
        it.line1 = QStringLiteral("S: ") + tx;
        it.line2 = QStringLiteral("R: ") + rx;
        it.compact = QStringLiteral("S: %1 R: %2").arg(tx, rx);
        const QString unit = rx.section(QLatin1Char(' '), 1);
        const bool same = !unit.isEmpty() && tx.section(QLatin1Char(' '), 1) == unit;
        const QString txn = same ? tx.section(QLatin1Char(' '), 0, 0) : tx;
        it.shorter.clear();
        if (same)
            it.shorter << QStringLiteral("S: %1 R: %2").arg(txn, rx);
        it.shorter << QStringLiteral("S %1 R %2").arg(txn, rx)
                   << QStringLiteral("S %1 R %2").arg(QString(txn).remove(QLatin1Char(' ')), QString(rx).remove(QLatin1Char(' ')));
        const QString t2 = QString(txn).remove(QLatin1Char(',')), r2 = QString(rx).remove(QLatin1Char(','));   // last resorts: no digit grouping, no unit
        it.shorter << QStringLiteral("S %1 R %2").arg(t2, r2)
                   << QStringLiteral("S %1 R %2").arg(t2.section(QLatin1Char(' '), 0, 0), r2.section(QLatin1Char(' '), 0, 0));
    }
    static SideItem side(Core &core, const NetInfo &ni)
    {
        SideItem it;
        it.id = QStringLiteral("net:") + ni.dev;
        it.title = ni.title;
        it.ring = &core.hist.netRx[ni.dev];
        it.ring2 = &core.hist.netTx[ni.dev];
        it.color = Theme::Net;
        it.max = 0;
        if (!linkCap().contains(ni.dev)) {              // (the page refreshes it every 10 s once it exists)
            const int mbps = sysText(U::netSys(ni.dev, "speed")).toInt();
            linkCap()[ni.dev] = mbps > 0 ? mbps * 1e6 / 8 : 0;
        }
        it.softCap = linkCap().value(ni.dev);
        if (const NetStat *s = statOf(core, ni.dev))
            rateLines(it, s->txBps, s->rxBps);
        return it;
    }
    QString dev;
    NetInfo info;
private:
    int ticks = 0;
    Graph *graph;
    QLabel *send, *recv, *link, *ip4, *ip6;
};

// ---------------------------------------------------------------- GPU
// One page per GPU (GPU 0, GPU 1 ... as the sampler numbers them). Six graph places (2 x 2 small
// ones, two wide ones below). What each place shows is the user's choice (the caption is a
// drop-down; one choice for every GPU page); the first place the card reports is also
// what the device list on the left draws for it. NVIDIA cards (NVML) have every number; other drivers
// only what their sysfs / fdinfo gives: a place whose number the card does not report is left out and
// the others close up (no blank box), a tile or row it does not report is left out too, and a
// Dedicated GPU memory place shows Shared GPU memory on a card that has only that (an iGPU).
namespace {
enum GpuKind { GkPercent, GkVram, GkPower, GkTemp, GkShared };
struct GpuMetric {
    const char *id, *name, *tip;
    Ring GpuRings::*ring;
    GpuKind kind;
    unsigned need;                 // GpuStats::has bit
};
const GpuMetric kGpuMetrics[] = {
    {"3d", "3D", "Share of time the graphics / compute engine was busy", &GpuRings::util3d, GkPercent, GpuStats::HEngines},
    {"copy", "Copy", "Share of time the GPU's memory was being read or written (NVIDIA's memory utilisation)", &GpuRings::copy, GkPercent, GpuStats::HEngines},
    {"enc", "Video Encode", "Hardware video encoder (NVENC)", &GpuRings::enc, GkPercent, GpuStats::HEngines},
    {"dec", "Video Decode", "Hardware video decoder (NVDEC)", &GpuRings::dec, GkPercent, GpuStats::HEngines},
    {"vram", "Dedicated GPU memory usage", "Video memory in use", &GpuRings::vram, GkVram, GpuStats::HVram},
    {"power", "Power draw", "Electrical power the card is drawing; the graph's top is the power limit", &GpuRings::power, GkPower, GpuStats::HPower},
    {"temp", "GPU Temperature", "Temperature of the GPU core", &GpuRings::temp, GkTemp, GpuStats::HTemp},
    {"fan", "Fan speed", "Fan speed as a share of its maximum", &GpuRings::fan, GkPercent, GpuStats::HFan},
    // last: the default six places (the first six) stay as they were
    {"shared", "Shared GPU memory usage", "System memory the GPU uses; the graph's top is what the driver may use (half the RAM when it gives no total)",
     &GpuRings::shared, GkShared, GpuStats::HShared},
};
const int kGpuSlots = 6;
const QString kNone = QStringLiteral("—");    // a number the driver does not give
// What a place is called on a card: i915 / xe have one video engine class (decode and encode alike)
// and a video enhance engine, so their "Video Decode" / "Video Encode" places are "Video" / "Video Enhance".
QString metricName(const GpuMetric &m, bool videoUnsplit)
{
    if (videoUnsplit && !strcmp(m.id, "dec"))
        return QStringLiteral("Video");
    if (videoUnsplit && !strcmp(m.id, "enc"))
        return QStringLiteral("Video Enhance");
    return QString::fromLatin1(m.name);
}
QString metricTip(const GpuMetric &m, bool videoUnsplit)
{
    if (videoUnsplit && !strcmp(m.id, "dec"))
        return QStringLiteral("Video engine: decoding and encoding alike (the driver does not tell them apart)");
    if (videoUnsplit && !strcmp(m.id, "enc"))
        return QStringLiteral("Video enhancement engine (scaling, colour conversion)");
    return QString::fromLatin1(m.tip);
}
const GpuMetric &gpuMetric(const QString &id)
{
    for (const GpuMetric &m : kGpuMetrics)
        if (id == QLatin1String(m.id))
            return m;
    return kGpuMetrics[0];
}
float gpuValue(const GpuStats &g, const GpuMetric &m)
{
    const QLatin1String id(m.id);
    if (id == QLatin1String("3d")) return g.util3d;
    if (id == QLatin1String("copy")) return g.copy;
    if (id == QLatin1String("enc")) return g.enc;
    if (id == QLatin1String("dec")) return g.dec;
    if (id == QLatin1String("vram")) return g.vramTotalKb ? float(100.0 * g.vramUsedKb / g.vramTotalKb) : 0;
    if (id == QLatin1String("power")) return g.powerW;
    if (id == QLatin1String("temp")) return g.tempC;
    if (id == QLatin1String("shared")) return float(g.sharedUsedKb);
    return qMax(0.f, float(g.fanPct));
}
const GpuStats *gpuById(const Core &core, const QString &id)
{
    if (!core.snap)
        return nullptr;
    for (const GpuStats &g : core.snap->sys.gpus)
        if (g.id == id)
            return &g;
    return nullptr;
}
QString gpuTitle(const QString &id) { return QStringLiteral("GPU ") + (id.startsWith(QLatin1String("gpu:")) ? id.mid(4) : QStringLiteral("0")); }
// The saved choice, repaired: six different metrics.
QStringList gpuSlots()
{
    static QStringList cached;
    static QString cachedFrom = QStringLiteral("?");
    const QString saved = U::cfg().value(QStringLiteral("perf/gpuSlots")).toString();
    if (saved == cachedFrom)
        return cached;
    cachedFrom = saved;
    QStringList out;
    for (const QString &id : saved.split(QLatin1Char(','), Qt::SkipEmptyParts))
        if (out.size() < kGpuSlots && !out.contains(id) && QLatin1String(gpuMetric(id).id) == id)
            out << id;
    for (const GpuMetric &m : kGpuMetrics)
        if (out.size() < kGpuSlots && !out.contains(QLatin1String(m.id)))
            out << QString::fromLatin1(m.id);
    cached = out;
    return out;
}
// Does the card report this number? No card data at all: every place stays (each says why). NVML has
// every number but shared memory (none in NVIDIA's Linux driver). A sleeping card: what it reported
// while it was awake (KNOWN), or, asleep since it was first seen, the usual places.
bool reports(const GpuStats *g, unsigned known, const GpuMetric &m)
{
    const bool shared = !strcmp(m.id, "shared");
    if (!g || !g->present)
        return !shared;
    if (g->nvml)
        return !shared;
    if (g->sleep)
        return known ? (known & m.need) != 0 : !shared;
    return (g->has & m.need) != 0;
}
// What each place shows on this card: the chosen metric, Shared GPU memory for a Dedicated GPU memory
// place on a card that has only shared memory, or '' = left out. Nothing reported at all: the first
// place stays and says so.
QStringList shownSlots(const QStringList &ids, const GpuStats *g, unsigned known)
{
    QStringList out;
    for (const QString &chosen : ids) {
        QString id = chosen;
        if (id == QLatin1String("vram") && !reports(g, known, gpuMetric(id)) && !ids.contains(QStringLiteral("shared"))
            && reports(g, known, gpuMetric(QStringLiteral("shared"))))
            id = QStringLiteral("shared");
        out << (reports(g, known, gpuMetric(id)) ? id : QString());
    }
    bool any = false;
    for (const QString &id : std::as_const(out))
        any = any || !id.isEmpty();
    if (!any && !out.isEmpty())
        out[0] = ids[0];
    return out;
}
}

class GpuPage : public PerfPage {
public:
    GpuPage(Core &c, const QString &gpuId) : PerfPage(c, gpuTitle(gpuId), Theme::Gpu), id(gpuId), rings(&c.hist.gpu[gpuId])
    {
        grid = new QGridLayout;
        grid->setSpacing(Theme::P(8));
        for (int i = 0; i < kGpuSlots; ++i) {
            auto *g = new Graph(color);
            g->captionMenu = true;
            g->footer = i == kGpuSlots - 1;
            if (i < 4)
                grid->addWidget(g, i / 2, i % 2);
            else {
                if (i == 4)
                    graphs->addLayout(grid, 4);
                graphs->addWidget(g, 2);
            }
            hook(g);
            connect(g, &Graph::captionClicked, this, [this, i](const QPoint &at) { slotMenu(i, at); });
            slot[i] = g;
        }
        util = stats->big(QStringLiteral("Utilization"), 0, 0);
        mem = stats->big(QStringLiteral("Dedicated GPU memory"), 0, 1);
        temp = stats->big(QStringLiteral("GPU Temperature"), 1, 0);
        watts = stats->big(QStringLiteral("Power draw"), 1, 1);
        fan = stats->big(QStringLiteral("Fan speed"), 2, 0);
        clocks = stats->big(QStringLiteral("Clock speeds"), 2, 1);
        driver = stats->pair(QStringLiteral("Driver version:"));
        shared = stats->pair(QStringLiteral("Shared GPU memory:"));
        pcie = stats->pair(QStringLiteral("PCIe link:"));
        bus = stats->pair(QStringLiteral("PCIe traffic:"));
        limit = stats->pair(QStringLiteral("Power limit:"));
        shared->setText(QStringLiteral("Not used by the Linux driver"));
        shown = gpuSlots();
        configure();
        refresh();
    }
    // The choice changed (here or on another GPU page): the places are worked out again.
    void applySlots()
    {
        shown.clear();
        refresh();
        if (shown.isEmpty()) {                         // no reading yet
            shown = gpuSlots();
            configure();
        }
    }
    // Choosing a metric that another place shows swaps the two, so nothing is shown twice.
    void setSlot(int i, const QString &mid)
    {
        QStringList ids = gpuSlots();
        if (i < 0 || i >= kGpuSlots || QLatin1String(gpuMetric(mid).id) != mid || ids[i] == mid)
            return;
        const int other = ids.indexOf(mid);
        if (other >= 0)
            ids[other] = ids[i];
        ids[i] = mid;
        U::cfg().set(QStringLiteral("perf/gpuSlots"), ids.join(QLatin1Char(',')));
        applySlots();
        if (slotsChanged)
            slotsChanged();
    }
    void slotMenu(int i, const QPoint &at)
    {
        QMenu menu(this);
        const QString cur = gpuSlots()[i];
        const GpuStats *g = gpuById(core, id);
        for (const GpuMetric &m : kGpuMetrics) {
            if (cur != QLatin1String(m.id) && !reports(g, knownHas, m))
                continue;                              // a number this card does not report
            QAction *a = menu.addAction(metricName(m, videoUnsplit));
            a->setCheckable(true);
            a->setChecked(cur == QLatin1String(m.id));
            a->setData(QString::fromLatin1(m.id));
        }
        if (const QAction *a = menu.exec(at))
            setSlot(i, a->data().toString());
    }
    void fillMenu(QMenu &menu) override
    {
        connect(menu.addAction(QStringLiteral("Reset GPU graphs")), &QAction::triggered, this, [this] {
            U::cfg().set(QStringLiteral("perf/gpuSlots"), QString());
            applySlots();
            if (slotsChanged)
                slotsChanged();
        });
    }
    void refresh() override
    {
        if (!core.snap)
            return;
        static const GpuStats gone = [] { GpuStats g; g.error = QStringLiteral("No GPU data"); return g; }();
        const GpuStats *found = gpuById(core, id);
        const GpuStats &g = found ? *found : gone;
        if (g.present && !g.sleep)                    // what the card reports while awake (kept while it sleeps)
            knownHas = g.nvml ? (GpuStats::HAll & ~unsigned(GpuStats::HShared)) : g.has;
        const QStringList want = shownSlots(gpuSlots(), &g, knownHas);
        if ((g.present && g.videoUnsplit != videoUnsplit) || want != shown) {   // names follow the card
            if (g.present)
                videoUnsplit = g.videoUnsplit;
            shown = want;
            configure();
        }
        const QString overlay = !g.present ? (g.error.isEmpty() ? QStringLiteral("No GPU data") : g.error) : !g.alive ? QStringLiteral("GPU driver is not answering")
                              : g.sleep == 1 ? QStringLiteral("Powered down (the GPU sleeps to save power)")
                              : g.sleep == 2 ? QStringLiteral("Unavailable (the GPU's power management failed)") : QString();
        const QStringList ids = gpuSlots();
        for (int i = 0; i < kGpuSlots; ++i) {
            const GpuMetric &m = gpuMetric(shown[i].isEmpty() ? ids[i] : shown[i]);
            Graph *e = slot[i];
            const bool has = g.nvml ? strcmp(m.id, "shared") != 0 : (g.has & m.need) != 0;
            e->overlay = !overlay.isEmpty() || !g.present || has ? overlay : QStringLiteral("Not reported by the %1 driver").arg(g.driver);
            if (g.present && !has) {
                e->maxText = kNone;
            } else if (g.present) {
                const float v = gpuValue(g, m);
                if (m.kind == GkVram) {
                    e->maxText = gb(double(g.vramTotalKb));
                } else if (m.kind == GkShared) {
                    e->maxText = gb(g.sharedTotalKb ? double(g.sharedTotalKb) : core.snap->sys.memTotal / 2.0);
                } else if (m.kind == GkPower) {
                    e->fixedMax = g.powerLimitW > 0 ? g.powerLimitW : 0;
                    e->maxText = g.nvml || (g.has & GpuStats::HPowerLimit) ? num(g.powerLimitW) + QStringLiteral(" W") : kNone;
                } else if (m.kind == GkTemp) {
                    e->maxText = QStringLiteral("%1 °C").arg(qRound(v));
                } else {
                    e->maxText = QString::number(qRound(v)) + QLatin1Char('%');
                }
            }
            e->update();
        }
        if (!g.present)
            return;
        model->setFullText(g.name);
        if (g.nvml) {                               // NVIDIA: every number, as always
            showTiles(GpuStats::HAll, true);
            util->setText(QString::number(qRound(qMax(g.util3d, qMax(g.enc, g.dec)))) + QLatin1Char('%'));
            mem->setText(QStringLiteral("%1/%2").arg(num(g.vramUsedKb / (1024.0 * 1024), 1), gb(double(g.vramTotalKb))));
            temp->setText(QStringLiteral("%1 °C").arg(qRound(g.tempC)));
            watts->setText(QStringLiteral("%1 W").arg(qRound(g.powerW)));
            fan->setText(g.fanPct >= 0 ? QStringLiteral("%1%").arg(qRound(g.fanPct)) : QStringLiteral("-"));
            clocks->setText(QStringLiteral("%1 / %2 MHz").arg(g.clockGfxMHz).arg(g.clockMemMHz));
            driver->setText(g.driver);
            shared->setText(QStringLiteral("Not used by the Linux driver"));
            pcie->setText(g.pcieGen ? QStringLiteral("Gen %1 x%2").arg(g.pcieGen).arg(g.pcieWidth) : QStringLiteral("-"));
            bus->setText(QStringLiteral("%1 in, %2 out").arg(U::fmtRateBytes(g.pcieRxKBps * 1024.0), U::fmtRateBytes(g.pcieTxKBps * 1024.0)));
            limit->setText(g.powerLimitW > 0 ? QStringLiteral("%1 W").arg(qRound(g.powerLimitW)) : QStringLiteral("-"));
            return;
        }
        const unsigned h = g.has;
        // the tiles and rows the card reports (a sleeping card: what it reported awake; asleep since
        // first seen: all of them, as dashes)
        showTiles(g.sleep ? (knownHas ? knownHas : unsigned(GpuStats::HAll)) : h, false);
        util->setText(h & GpuStats::HEngines ? QString::number(qRound(qMax(g.util3d, qMax(g.enc, g.dec)))) + QLatin1Char('%') : kNone);
        mem->setText(h & GpuStats::HVram ? QStringLiteral("%1/%2").arg(num(g.vramUsedKb / (1024.0 * 1024), 1), gb(double(g.vramTotalKb))) : kNone);
        temp->setText(h & GpuStats::HTemp ? QStringLiteral("%1 °C").arg(qRound(g.tempC)) : kNone);
        watts->setText(h & GpuStats::HPower ? QStringLiteral("%1 W").arg(qRound(g.powerW)) : kNone);
        fan->setText(h & GpuStats::HFan ? QStringLiteral("%1%").arg(qRound(g.fanPct)) : kNone);
        const bool hasGfx = h & GpuStats::HClockGfx, hasMem = h & GpuStats::HClockMem;
        const QString gfx = hasGfx ? (g.clockIdle ? QStringLiteral("idle") : QString::number(g.clockGfxMHz)) : kNone;
        if (hasGfx && !hasMem)                         // one clock: "1300 MHz"; RC6: the iGPU sleeps between frames
            clocks->setText(g.clockIdle ? QStringLiteral("Idle") : QStringLiteral("%1 MHz").arg(g.clockGfxMHz));
        else
            clocks->setText(hasGfx || hasMem ? QStringLiteral("%1 / %2 MHz").arg(gfx, hasMem ? QString::number(g.clockMemMHz) : kNone) : kNone);
        driver->setText(g.driver);
        shared->setText(!(h & GpuStats::HShared) ? kNone
                        : g.sharedTotalKb ? QStringLiteral("%1/%2").arg(num(g.sharedUsedKb / (1024.0 * 1024), 1), gb(double(g.sharedTotalKb)))
                                          : gb(double(g.sharedUsedKb)));    // the clients' share, no total (Intel)
        pcie->setText(h & GpuStats::HPcie ? QStringLiteral("Gen %1 x%2").arg(g.pcieGen).arg(g.pcieWidth) : kNone);
        bus->setText(kNone);
        limit->setText(h & GpuStats::HPowerLimit ? QStringLiteral("%1 W").arg(qRound(g.powerLimitW)) : kNone);
        if (g.hasThrottle) {                          // Intel iGPUs: the driver's throttle reasons
            if (!throttle) {
                throttle = stats->pair(QStringLiteral("Throttling:"));
                throttle->setToolTip(QStringLiteral("Limits the GPU has reached now. A limit costs speed only while the clock stays below its maximum."));
            }
            throttle->setText(g.throttle);
        }
    }
    static SideItem side(Core &core, const QString &gpuId)
    {
        SideItem it;
        it.id = gpuId;
        it.title = gpuTitle(gpuId);
        const GpuStats *gp = gpuById(core, gpuId);
        // the first place this card reports (a desktop's saved "power first" must not leave an iGPU's
        // little graph empty); nothing at all: overall engine use (3D)
        QString first = gpuSlots().first();
        if (gp && gp->present) {
            first = QStringLiteral("3d");
            for (const QString &s : shownSlots(gpuSlots(), gp, gp->nvml ? 0u : gp->has))
                if (!s.isEmpty() && reports(gp, gp->nvml ? 0u : gp->has, gpuMetric(s))) {
                    first = s;
                    break;
                }
        }
        const GpuMetric &m = gpuMetric(first);
        it.metric = first;
        it.ring = &(core.hist.gpu[gpuId].*m.ring);
        it.color = Theme::Gpu;
        if (gp && gp->present) {
            const GpuStats &g = *gp;
            it.max = m.kind == GkPower ? (g.powerLimitW > 0 ? g.powerLimitW : 0) : 100;
            it.line1 = g.name;
            if (g.nvml) {
                it.line2 = g.alive ? QStringLiteral("%1% (%2 °C)  %3 W").arg(qRound(qMax(g.util3d, qMax(g.enc, g.dec)))).arg(qRound(g.tempC)).arg(qRound(g.powerW))
                                   : QStringLiteral("Not answering");
            } else if (g.sleep) {
                it.line2 = g.sleep == 1 ? QStringLiteral("Powered down") : QStringLiteral("Unavailable");
            } else {
                QString l = g.has & GpuStats::HEngines ? QString::number(qRound(qMax(g.util3d, qMax(g.enc, g.dec)))) + QLatin1Char('%') : kNone;
                if (g.has & GpuStats::HTemp)
                    l += QStringLiteral(" (%1 °C)").arg(qRound(g.tempC));
                if (g.has & GpuStats::HPower)
                    l += QStringLiteral("  %1 W").arg(qRound(g.powerW));
                it.line2 = l;
            }
        }
        return it;
    }
    QJsonObject dump() const override
    {
        QJsonObject o = PerfPage::dump();
        QJsonObject values = o["stats"].toObject();    // only what is shown (a left-out tile / row is not)
        for (const QLabel *l : {mem, temp, watts, fan, clocks, shared, pcie, bus, limit})
            if (!l->isVisibleTo(stats))
                values.remove(keyOf(l));
        o["stats"] = values;
        o["slots"] = QJsonArray::fromStringList(gpuSlots());
        o["shownSlots"] = QJsonArray::fromStringList(shown);
        QJsonArray caps, overlays, tops, shownArr, footers;
        for (const Graph *g : slot) {
            shownArr.append(!g->isHidden());
            footers.append(g->footer);
            caps.append(g->caption);
            overlays.append(g->overlay);
            tops.append(g->maxText);
        }
        o["captions"] = caps;
        o["shown"] = shownArr;
        o["footers"] = footers;
        o["overlays"] = overlays;
        o["graphTops"] = tops;
        o["gpu"] = id;
        // (tests) the page's geometry: every graph place and every stat (caption -> value label)
        QJsonArray gg;
        for (const Graph *g : slot)
            gg.append(rectOf(g));
        QJsonObject sg;
        const QList<QLabel *> labels = stats->findChildren<QLabel *>();
        QString key;
        for (const QLabel *l : labels) {
            if (l->objectName() == QLatin1String("dim"))
                key = l->text();
            else if (!key.isEmpty()) {
                sg[key] = rectOf(l);
                key.clear();
            }
        }
        QJsonObject geom;
        geom["graphs"] = gg;
        geom["stats"] = sg;
        geom["title"] = rectOf(title);
        geom["model"] = rectOf(model);
        geom["page"] = QJsonArray{0, 0, width(), height()};
        o["geom"] = geom;
        return o;
    }
    std::function<void()> slotsChanged;
    const QString id;
private:
    // Captions, series and scales of the places as SHOWN says; places left out are hidden and the
    // others close up: the first four shown fill the 2 x 2 grid (an odd last one spans its row), the
    // rest are the wide ones below. Nothing moves while all six are shown.
    void configure()
    {
        const QStringList ids = gpuSlots();
        QVector<int> on;
        for (int i = 0; i < kGpuSlots; ++i) {
            const QString mid = shown.value(i).isEmpty() ? ids[i] : shown[i];
            const GpuMetric &m = gpuMetric(mid);
            Graph *g = slot[i];
            g->caption = metricName(m, videoUnsplit);
            g->setToolTip(metricTip(m, videoUnsplit));
            g->setSeries({{&(rings->*m.ring), color, false, true}});
            g->fixedMax = 100;
            g->maxLabel = nullptr;
            if (m.kind == GkPower)
                g->maxLabel = [](double top) { return num(top) + QStringLiteral(" W"); };
            if (!shown.value(i).isEmpty())
                on << i;
        }
        place(on);
    }
    void place(const QVector<int> &on)
    {
        QString sig;
        for (int i : on)
            sig += QChar(u'0' + i);
        if (sig != placed) {
            placed = sig;
            for (Graph *g : slot) {
                grid->removeWidget(g);
                graphs->removeWidget(g);
            }
            graphs->removeItem(grid);
            delete grid;
            grid = new QGridLayout;
            grid->setSpacing(Theme::P(8));
            const int top = int(qMin(qsizetype(4), on.size()));
            for (int k = 0; k < top; ++k) {
                if (k == top - 1 && top % 2)
                    grid->addWidget(slot[on[k]], k / 2, 0, 1, 2);   // an odd last one: the whole row
                else
                    grid->addWidget(slot[on[k]], k / 2, k % 2);
            }
            graphs->insertLayout(0, grid, 2 * ((top + 1) / 2));
            for (int k = top; k < on.size(); ++k)
                graphs->addWidget(slot[on[k]], 2);
            for (int i = 0; i < kGpuSlots; ++i)
                slot[i]->setVisible(on.contains(i));
        }
        // the time span / zero line under the bottom row (both graphs of a full bottom row in the grid)
        const int n = int(on.size());
        for (int i = 0; i < kGpuSlots; ++i) {
            const int k = int(on.indexOf(i));
            const bool foot = k >= 0 && (k == n - 1 || (n <= 4 && n % 2 == 0 && k == n - 2));
            if (slot[i]->footer != foot) {
                slot[i]->footer = foot;
                slot[i]->updateGeometry();
                slot[i]->update();
            }
        }
    }
    // Tiles and rows the card reports (HAS); NVIDIA: every one, as always.
    void showTiles(unsigned has, bool nvml)
    {
        stats->setBigVisible(mem, has & GpuStats::HVram);
        stats->setBigVisible(temp, has & GpuStats::HTemp);
        stats->setBigVisible(watts, has & GpuStats::HPower);
        stats->setBigVisible(fan, has & GpuStats::HFan);
        stats->setBigVisible(clocks, has & (GpuStats::HClockGfx | GpuStats::HClockMem));
        setRow(shared, nvml || (has & GpuStats::HShared));
        setRow(pcie, has & GpuStats::HPcie);
        setRow(bus, nvml || (has & GpuStats::HPcieTraffic));
        setRow(limit, has & GpuStats::HPowerLimit);
    }
    void setRow(QLabel *value, bool on)
    {
        if (value->isHidden() == !on)
            return;
        stats->setPairVisible(value, on);
    }
    QString keyOf(const QLabel *value) const
    {
        const QList<QLabel *> labels = stats->findChildren<QLabel *>();
        QString key;
        for (const QLabel *l : labels) {
            if (l->objectName() == QLatin1String("dim"))
                key = l->text();
            else if (!key.isEmpty()) {
                if (l == value)
                    return key;
                key.clear();
            }
        }
        return {};
    }
    GpuRings *rings;
    Graph *slot[kGpuSlots];
    QGridLayout *grid;
    QString placed = QStringLiteral("012345");       // the places in the layout now (the constructor's six)
    QStringList shown;                               // what each place shows ('' = left out)
    unsigned knownHas = 0;                           // what the card reported while awake
    QLabel *util, *mem, *temp, *watts, *fan, *clocks, *driver, *shared, *pcie, *bus, *limit;
    bool videoUnsplit = false;             // the card has one video engine class (i915 / xe): place names follow it
    QLabel *throttle = nullptr;            // made when the card reports throttle reasons
};

// ---------------------------------------------------------------- the tab
PerformanceTab::PerformanceTab(Core &c) : Tab(c)
{
    auto *lay = new QHBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->setSpacing(0);
    sideScroll = new QScrollArea;
    sideScroll->setObjectName(QStringLiteral("sideScroll"));
    sideScroll->setWidgetResizable(true);
    sideScroll->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    sideScroll->setFrameShape(QFrame::NoFrame);
    side = new SideList;
    side->showGraphs = U::cfg().flag(QStringLiteral("perf/sideGraphs"), true);
    sideScroll->setWidget(side);
    sideScroll->setFixedWidth(side->sizeHint().width() + Theme::P(18));
    auto *divider = new QFrame;
    divider->setObjectName(QStringLiteral("divider"));
    divider->setFixedWidth(1);
    stack = new QStackedWidget;
    lay->addWidget(sideScroll);
    lay->addWidget(divider);
    lay->addWidget(stack, 1);
    connect(side, &SideList::selected, this, &PerformanceTab::select);
    connect(side, &SideList::doubleClicked, this, [this] { setSummary(summary == 1 ? 0 : 1); });
    connect(side, &SideList::moved, this, &PerformanceTab::moveDevice);
    order = U::cfg().value(QStringLiteral("perf/order")).toString().split(QLatin1Char(','), Qt::SkipEmptyParts);
    connect(side, &SideList::menuRequested, this, [this](const QPoint &g) {
        QMenu menu(this);
        QAction *sum = menu.addAction(QStringLiteral("Summary view"));
        sum->setCheckable(true);
        sum->setChecked(summary == 1);
        QAction *hide = menu.addAction(side->showGraphs ? QStringLiteral("Hide graphs") : QStringLiteral("Show graphs"));
        addSpanMenu(&menu);
        const QString overId = side->idAt(g);
        if (overId.startsWith(QLatin1String("disk:")))
            connect(menu.addAction(QStringLiteral("Rename...")), &QAction::triggered, this, [this, overId] { renameDisk(overId); });
        QAction *reset = menu.addAction(QStringLiteral("Reset order"));
        reset->setEnabled(!order.isEmpty());
        connect(reset, &QAction::triggered, this, [this] {
            order.clear();
            U::cfg().set(QStringLiteral("perf/order"), QString());
            refresh();
        });
        const QAction *a = menu.exec(g);
        if (a == sum)
            setSummary(summary == 1 ? 0 : 1);
        else if (a == hide) {
            side->showGraphs = !side->showGraphs;
            U::cfg().set(QStringLiteral("perf/sideGraphs"), side->showGraphs);
            fitSide();
        }
    });
    setContextMenuPolicy(Qt::CustomContextMenu);
    connect(this, &QWidget::customContextMenuRequested, this, [this](const QPoint &pos) {
        PerfPage *page = pages.value(currentId);
        if (!page || sideScroll->geometry().contains(pos))
            return;
        QMenu menu(this);
        page->fillMenu(menu);
        QAction *sum = menu.addAction(QStringLiteral("Graph summary view"));
        sum->setCheckable(true);
        sum->setChecked(summary == 2);
        connect(sum, &QAction::triggered, this, [this] { setSummary(summary == 2 ? 0 : 2); });
        addSpanMenu(&menu);
        QMenu *viewMenu = menu.addMenu(QStringLiteral("View"));
        for (const SideItem &it : std::as_const(side->items)) {
            QAction *a = viewMenu->addAction(it.title);
            a->setCheckable(true);
            a->setChecked(it.id == currentId);
            connect(a, &QAction::triggered, this, [this, id = it.id] { select(id); });
        }
        menu.exec(mapToGlobal(pos));
    });
    currentId = U::cfg().value(QStringLiteral("perf/page"), QStringLiteral("cpu")).toString();
}

// The user's own name for a drive ("Torrent" instead of "Disk 1 (Torrent)"); an empty name brings the usual one back.
void PerformanceTab::renameDisk(const QString &id)
{
    QString current;
    for (const SideItem &it : std::as_const(side->items))
        if (it.id == id)
            current = it.title;
    QInputDialog dlg(window());
    dlg.setObjectName(QStringLiteral("renameDialog"));
    dlg.setWindowTitle(QStringLiteral("Rename"));
    dlg.setLabelText(QStringLiteral("Name for this drive (leave empty for the usual name):"));
    dlg.setTextValue(current);
    if (dlg.exec() == QDialog::Accepted)
        setDiskName(id, dlg.textValue());
}
void PerformanceTab::setDiskName(const QString &id, const QString &name)
{
    const QVector<DiskInfo> disks = scanDisks({id.mid(5)});
    if (disks.isEmpty() || !makers.contains(id))
        return;
    U::cfg().set(disks[0].key, name.trimmed());
    if (PerfPage *p = pages.take(id)) {            // its page is rebuilt with the new title
        stack->removeWidget(p);
        p->deleteLater();
    }
    lastSignature.clear();
    refresh();
}

// The pages write some figures only once (base speed, capacity, link speed): build them anew.
void PerformanceTab::formatChanged()
{
    for (PerfPage *p : std::as_const(pages)) {
        stack->removeWidget(p);
        p->deleteLater();
    }
    pages.clear();
    lastSignature.clear();
    refresh();
}

// "Graph time span": how much history every graph shows.
void PerformanceTab::addSpanMenu(QMenu *menu)
{
    fillSpanMenu(menu->addMenu(QStringLiteral("Graph time span")));
}
void PerformanceTab::fillSpanMenu(QMenu *m)
{
    static const struct { int n; const char *text; } spans[] = {
        {30, "30 seconds"}, {60, "60 seconds"}, {120, "2 minutes"}, {300, "5 minutes"}, {900, "15 minutes"},
    };
    for (const auto &s : spans) {
        QAction *a = m->addAction(QString::fromLatin1(s.text));
        a->setCheckable(true);
        a->setChecked(GraphSpan::samples() == s.n);
        connect(a, &QAction::triggered, this, [this, n = s.n] { setSpan(n); });
    }
}
void PerformanceTab::setSpan(int samples)
{
    GraphSpan::set(samples);
    refresh();
    const QList<QWidget *> all = findChildren<QWidget *>();
    for (QWidget *w : all)
        w->update();
    emit spanChanged();
}

// The device list in the user's order (dragged items); devices not placed yet keep their usual place at the end.
// The GPUs always stay together, as one block where the first of them stands (a saved order from
// before a second GPU appeared, or a drag, could split them: "cpu,mem,gpu,disk:sda,net:eno1,gpu:1").
QStringList PerformanceTab::orderedIds() const
{
    QStringList out;
    for (const QString &id : order)
        if (deviceIds.contains(id) && !out.contains(id))
            out << id;
    for (const QString &id : deviceIds)
        if (!out.contains(id))
            out << id;
    QStringList gpus;
    for (const QString &id : std::as_const(out))
        if (id.startsWith(QLatin1String("gpu")))
            gpus << id;
    if (gpus.size() < 2)
        return out;
    const int at = int(out.indexOf(gpus.first()));
    QStringList grouped;
    for (int i = 0; i < out.size(); ++i) {
        if (i == at)
            grouped << gpus;
        else if (!out[i].startsWith(QLatin1String("gpu")))
            grouped << out[i];
    }
    return grouped;
}
void PerformanceTab::moveDevice(const QString &id, int to)
{
    QStringList ids = orderedIds();
    const int from = ids.indexOf(id);
    if (from < 0)
        return;
    if (to > from)
        --to;
    to = qBound(0, to, int(ids.size()) - 1);
    if (to == from)
        return;
    ids.move(from, to);
    // devices that are not connected right now keep the place they were given
    for (const QString &old : std::as_const(order))
        if (!ids.contains(old))
            ids << old;
    order = ids;
    U::cfg().set(QStringLiteral("perf/order"), order.join(QLatin1Char(',')));
    refresh();
}

// Narrow window: the device list drops its little graphs so the page keeps most of the width.
void PerformanceTab::fitSide()
{
    side->narrow = summary == 0 && width() < Theme::P(560);
    sideScroll->setFixedWidth(side->sizeHint().width() + Theme::P(18));
    side->relayout();
}
void PerformanceTab::resizeEvent(QResizeEvent *e)
{
    Tab::resizeEvent(e);
    const bool want = summary == 0 && width() < Theme::P(560);
    if (want != side->narrow)
        fitSide();
}
QSize PerformanceTab::summaryListSize() const
{
    return QSize(side->sizeHint().width() + Theme::P(18), side->sizeHint().height() + Theme::P(4));
}

void PerformanceTab::rebuildDevices()
{
    if (!core.snap)
        return;
    QStringList ids{QStringLiteral("cpu"), QStringLiteral("mem")};
    QStringList diskDevs;
    for (const DiskStat &d : core.snap->sys.disks)
        diskDevs << d.dev;
    QStringList netDevs;
    for (const NetStat &n : core.snap->sys.nets)
        if (U::netShown(n.dev) || pages.contains(QStringLiteral("net:") + n.dev))   // (a VPN tunnel too: operstate "unknown")
            netDevs << n.dev;
    // a GPU is listed once it answered; it stays (with "not answering") while its driver is away
    QStringList gpuIds;
    for (const GpuStats &g : core.snap->sys.gpus)
        if (g.present || makers.contains(g.id))
            gpuIds << g.id;
    for (const QString &id : makers.keys())
        if (id.startsWith(QLatin1String("gpu")) && !gpuIds.contains(id))
            gpuIds << id;
    const QString signature = diskDevs.join(',') + '|' + netDevs.join(',') + '|' + gpuIds.join(',');
    if (signature == lastSignature && !makers.isEmpty())
        return;
    lastSignature = signature;
    // Devices are only registered here; a page is built the first time it is looked at.
    auto ensure = [&](const QString &id, const std::function<PerfPage *()> &make, const std::function<SideItem()> &sideFn) {
        ids.removeAll(id);
        ids << id;
        makers.insert(id, make);
        sides.insert(id, sideFn);
    };
    ensure(QStringLiteral("cpu"), [this] { return new CpuPage(core); }, [this] { return CpuPage::side(core); });
    ensure(QStringLiteral("mem"), [this] { return new MemPage(core); }, [this] { return MemPage::side(core); });
    const QVector<DiskInfo> disks = scanDisks(diskDevs);
    for (const DiskInfo &d : disks)
        ensure(QStringLiteral("disk:") + d.dev, [this, d] { return new DiskPage(core, d); }, [this, d] { return DiskPage::side(core, d); });
    const QVector<NetInfo> nets = scanNets(netDevs);
    for (const NetInfo &ni : nets)
        ensure(QStringLiteral("net:") + ni.dev, [this, ni] { return new NetPage(core, ni); }, [this, ni] { return NetPage::side(core, ni); });
    for (const QString &g : std::as_const(gpuIds))
        ensure(g, [this, g] { return new GpuPage(core, g); }, [this, g] { return GpuPage::side(core, g); });
    // Devices that went away (unplugged disk): drop them and their page.
    const QStringList known = makers.keys();
    for (const QString &id : known) {
        if (ids.contains(id))
            continue;
        makers.remove(id);
        sides.remove(id);
        if (PerfPage *p = pages.take(id)) {
            stack->removeWidget(p);
            p->deleteLater();
        }
    }
    deviceIds = ids;
    if (!makers.contains(currentId))
        currentId = QStringLiteral("cpu");
    select(currentId);
}

PerformanceTab::~PerformanceTab() = default;

void PerformanceTab::select(const QString &id)
{
    PerfPage *p = pages.value(id);
    if (!p && makers.contains(id)) {
        p = makers[id]();
        if (auto *gpu = dynamic_cast<GpuPage *>(p))
            gpu->slotsChanged = [this, gpu] {      // one choice for every GPU page
                for (PerfPage *o : std::as_const(pages))
                    if (auto *other = dynamic_cast<GpuPage *>(o); other && other != gpu)
                        other->applySlots();
                refresh();
            };
        p->toggleSummary = [this] { setSummary(summary == 2 ? 0 : 2); };
        pages.insert(id, p);
        stack->addWidget(p);
    }
    if (!p)
        return;
    currentId = id;
    side->current = id;
    stack->setCurrentWidget(p);
    p->setGraphOnly(summary == 2);
    p->refresh();
    side->update();
    U::cfg().set(QStringLiteral("perf/page"), id);
}

void PerformanceTab::refresh()
{
    rebuildDevices();
    QVector<SideItem> items;
    const QStringList ids = orderedIds();
    for (const QString &id : ids)
        if (sides.contains(id))
            items << sides[id]();
    const bool resized = items.size() != side->items.size();
    side->items = items;
    if (resized)
        side->relayout();
    else
        side->update();
    if (PerfPage *p = pages.value(currentId))
        p->refresh();
}
void PerformanceTab::shown() { refresh(); }
void PerformanceTab::saveState() { U::cfg().set(QStringLiteral("perf/page"), currentId); }

void PerformanceTab::setSummary(int mode)
{
    if (mode == summary)
        return;
    summary = mode;
    side->parentWidget()->parentWidget()->setVisible(mode != 2);       // the scroll area
    findChild<QFrame *>(QStringLiteral("divider"))->setVisible(mode == 0);
    stack->setVisible(mode != 1);
    if (PerfPage *p = pages.value(currentId))
        p->setGraphOnly(mode == 2);
    fitSide();
    emit summaryChanged(mode);
}

QJsonObject PerformanceTab::dump() const
{
    QJsonObject o;
    o["current"] = currentId;
    o["summary"] = summary;
    o["span"] = GraphSpan::samples();
    o["pageWidth"] = stack->width();
    QJsonArray items;
    for (const SideItem &it : std::as_const(side->items)) {
        QJsonObject i;
        i["id"] = it.id;
        i["title"] = it.title;
        i["line1"] = it.line1;
        i["line2"] = it.line2;
        i["shown1"] = side->shownLine1(it);
        i["fits1"] = side->line1Fits(it);
        i["fits2"] = side->fits(it.line2);
        i["graphs"] = side->graphs();
        if (it.id.startsWith(QLatin1String("gpu"))) {          // which metric its little graph draws, and its last sample
            i["metric"] = it.metric;
            i["max"] = it.max;
            i["last"] = it.ring ? double(it.ring->last()) : QJsonValue().toDouble();
        }
        if (it.id.startsWith(QLatin1String("net:"))) {          // the same row at a busy gigabit link (for the tests)
            SideItem busy = it;
            NetPage::rateLines(busy, 117.3e6, 98.7e6);
            i["busyShown1"] = side->shownLine1(busy);
            i["busyFits1"] = side->line1Fits(busy);
            i["busyLine2"] = busy.line2;
            i["busyFits2"] = side->fits(busy.line2);
        }
        items.append(i);
    }
    o["devices"] = items;
    if (const PerfPage *p = pages.value(currentId))
        o["page"] = p->dump();
    return o;
}

bool PerformanceTab::testCommand(const QString &cmd, const QStringList &args)
{
    if (cmd == QLatin1String("select") && makers.contains(args.value(0))) {
        select(args.value(0));
        return true;
    }
    if (cmd == QLatin1String("summary")) {
        setSummary(args.value(0).toInt());
        return true;
    }
    if (cmd == QLatin1String("span")) {
        setSpan(args.value(0).toInt());
        return true;
    }
    if (cmd == QLatin1String("move")) {
        moveDevice(args.value(0), args.value(1).toInt());
        return true;
    }
    if (cmd == QLatin1String("rename")) {
        setDiskName(args.value(0), args.value(1));
        return true;
    }
    if (cmd == QLatin1String("gpuslot")) {         // gpuslot PLACE METRIC [gpu id]
        const QString gid = args.value(2, QStringLiteral("gpu"));
        select(gid);
        if (auto *gpu = dynamic_cast<GpuPage *>(pages.value(gid)))
            gpu->setSlot(args.value(0).toInt(), args.value(1));
        return true;
    }
    if (cmd == QLatin1String("percore")) {
        if (auto *cpu = dynamic_cast<CpuPage *>(pages.value(QStringLiteral("cpu"))))
            cpu->setPerCore(args.value(0) != QLatin1String("0"));
        return true;
    }
    if (cmd == QLatin1String("nettext")) {
        if (auto *net = dynamic_cast<NetPage *>(pages.value(currentId))) {
            net->setTestRates(args.value(0), args.value(1));
            return true;
        }
    }
    return false;
}
