// App history: CPU time, network and GPU time per app since the counters were last reset.
// Kept in a small JSON file so it survives restarts.
#pragma once
#include "apps.h"
#include <QDateTime>
#include <QHash>

struct HistEntry {
    QString name, icon;
    double cpuSec = 0, gpuSec = 0;
    double netBytes = 0;
    qint64 lastSeen = 0;
};

class AppHistory {
public:
    static constexpr qint64 kMaxAgeSec = 30LL * 86400;   // drop entries untouched for 30 days
    static constexpr int kMaxEntries = 500;               // hard entry cap (keeps highest-usage/newest)
    static constexpr qint64 kMaxFileBytes = 512 << 10;    // 512 KB serialized JSON budget
    static constexpr qint64 kAutoSaveSec = 900;           // background flush at most every 15 minutes (and only on change)

    AppHistory();
    void account(const Snapshot &snap, const std::vector<Group> &groups);
    void save();
    void clear();
    const QHash<QString, HistEntry> &entries() const { return map; }
    QDateTime since;
    unsigned revision = 0;
private:
    struct Last { quint64 start = 0, ticks = 0, net = 0; };
    QString file() const;
    bool prune(qint64 nowSec);
    QByteArray buildPayload() const;
    QHash<QString, HistEntry> map;
    std::unordered_map<int, Last> last;
    QByteArray lastWritten;
    bool first = true, dirty = false, loadFailed = false;
    qint64 lastSave = 0;
};
