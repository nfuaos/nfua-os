#include "history.h"
#include "util.h"
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QJsonParseError>
#include <QSaveFile>
#include <algorithm>
#include <vector>

QString AppHistory::file() const { return U::cfg().dataDir() + QStringLiteral("/apphistory.json"); }

AppHistory::AppHistory()
{
    const QString path = file();
    const QByteArray raw = U::slurp(path, 32 << 20);
    QJsonParseError parseErr{};
    QJsonDocument doc;
    if (!raw.isEmpty()) {
        doc = QJsonDocument::fromJson(raw, &parseErr);
        if (parseErr.error != QJsonParseError::NoError || !doc.isObject())
            loadFailed = true;
    }
    const QJsonObject root = doc.object();
    since = QDateTime::fromString(root.value("since").toString(), Qt::ISODate);
    if (!since.isValid())
        since = QDateTime::currentDateTime();
    const qint64 nowSec = QDateTime::currentSecsSinceEpoch();
    for (const QJsonValue &v : root.value("apps").toArray()) {
        const QJsonObject o = v.toObject();
        HistEntry e;
        e.name = o.value("name").toString();
        e.icon = o.value("icon").toString();
        e.cpuSec = o.value("cpu").toDouble();
        e.gpuSec = o.value("gpu").toDouble();
        e.netBytes = o.value("net").toDouble();
        e.lastSeen = qint64(o.value("seen").toDouble());
        if (e.lastSeen <= 0)
            e.lastSeen = nowSec;
        QString key = o.value("key").toString();
        for (const QString &old : U::legacyNames(QStringLiteral("folder"), QStringLiteral("nfua-taskmgr"))) {
            if (key == QStringLiteral("app:") + old) {   // Task Manager's own row before the rename
                key = QStringLiteral("app:nfua-taskmgr");
                dirty = true;                            // written under the new key at the next save
                break;
            }
        }
        if (key.isEmpty())
            continue;
        auto it = map.find(key);
        if (it == map.end()) {
            map.insert(key, e);
        } else {                                       // both names in one file: one row with the sum
            it->cpuSec += e.cpuSec;
            it->gpuSec += e.gpuSec;
            it->netBytes += e.netBytes;
            it->lastSeen = qMax(it->lastSeen, e.lastSeen);
        }
    }
    if (prune(nowSec))
        dirty = true;
    if (!loadFailed && !raw.isEmpty() && !dirty)
        lastWritten = raw;
    lastSave = nowSec;
}

bool AppHistory::prune(qint64 nowSec)
{
    bool removed = false;
    for (auto it = map.begin(); it != map.end();) {
        const HistEntry &e = it.value();
        const bool tooSmall = e.cpuSec < 0.05 && e.netBytes < 1 && e.gpuSec < 0.05;
        const bool tooOld = e.lastSeen > 0 && nowSec - e.lastSeen > kMaxAgeSec;
        if (tooSmall || tooOld) {
            it = map.erase(it);
            removed = true;
        } else {
            ++it;
        }
    }
    if (map.size() > kMaxEntries) {
        // Keep the highest-usage / most-recently-seen entries within kMaxEntries.
        struct Ranked { QString key; double score; qint64 seen; };
        std::vector<Ranked> ranked;
        ranked.reserve(map.size());
        for (auto it = map.constBegin(); it != map.constEnd(); ++it) {
            const double s = it->cpuSec + it->gpuSec + it->netBytes / (1024.0 * 1024.0);
            ranked.push_back({it.key(), s, it->lastSeen});
        }
        std::sort(ranked.begin(), ranked.end(), [](const Ranked &a, const Ranked &b) {
            if (a.score != b.score)
                return a.score > b.score;
            return a.seen > b.seen;
        });
        for (size_t i = kMaxEntries; i < ranked.size(); ++i) {
            map.remove(ranked[i].key);
            removed = true;
        }
    }
    return removed;
}

void AppHistory::account(const Snapshot &snap, const std::vector<Group> &groups)
{
    const double hz = double(U::clockTicks());
    const qint64 nowSec = QDateTime::currentSecsSinceEpoch();
    // Uptime in ticks when we started counting: processes born later count from their start.
    static const quint64 bornAfter = quint64((QDateTime::currentMSecsSinceEpoch() - U::bootTimeMs()) / 1000.0 * hz);
    std::unordered_map<int, Last> now;
    now.reserve(snap.procs.size());
    for (const Group &g : groups) {
        if (g.kind == KindSystem)
            continue;
        double cpu = 0, net = 0, gpu = 0;
        for (int i : g.procs) {
            const ProcRec &p = snap.procs[i];
            Last cur{p.start, p.cpuTicks, p.netBytes};
            auto it = last.find(p.pid);
            if (it != last.end() && it->second.start == p.start) {
                cpu += double(p.cpuTicks - qMin(p.cpuTicks, it->second.ticks)) / hz;
                net += double(p.netBytes - qMin(p.netBytes, it->second.net));
            } else if (!first && p.start >= bornAfter) {
                cpu += double(p.cpuTicks) / hz;         // started since the last look: all of it is new
                net += double(p.netBytes);
            }
            gpu += p.gpu / 100.0 * snap.gpuDt;
            now.emplace(p.pid, cur);
        }
        if (cpu <= 0 && net <= 0 && gpu <= 0)
            continue;
        HistEntry &e = map[g.key];
        if (e.name != g.name || e.icon != g.icon) {
            e.name = g.name;
            e.icon = g.icon;
        }
        e.cpuSec += cpu;
        e.netBytes += net;
        e.gpuSec += gpu;
        e.lastSeen = nowSec;
        dirty = true;
        ++revision;
    }
    last.swap(now);
    first = false;
    if (dirty && nowSec - lastSave >= kAutoSaveSec)
        save();
}

QByteArray AppHistory::buildPayload() const
{
    QJsonArray arr;
    QStringList keys = map.keys();
    keys.sort();
    for (const QString &k : keys) {
        const HistEntry &e = map.value(k);
        if (e.cpuSec < 0.05 && e.netBytes < 1 && e.gpuSec < 0.05)
            continue;
        QJsonObject o;
        o["key"] = k;
        o["name"] = e.name;
        o["icon"] = e.icon;
        o["cpu"] = e.cpuSec;
        o["gpu"] = e.gpuSec;
        o["net"] = e.netBytes;
        o["seen"] = double(e.lastSeen);
        arr.append(o);
    }
    QJsonObject root;
    root["since"] = since.toString(Qt::ISODate);
    root["apps"] = arr;
    return QJsonDocument(root).toJson(QJsonDocument::Compact);
}

void AppHistory::save()
{
    const qint64 nowSec = QDateTime::currentSecsSinceEpoch();
    if (prune(nowSec)) {
        dirty = true;
        ++revision;
    }
    const bool exists = QFile::exists(file());
    if (!dirty && exists)
        return;
    if (loadFailed && map.isEmpty())
        return;                                          // never clobber an unreadable file unless cleared
    QByteArray payload = buildPayload();
    while (payload.size() > kMaxFileBytes && !map.isEmpty()) {
        // Trim the lowest-usage entry until within the file size budget.
        auto victim = map.begin();
        double minScore = victim->cpuSec + victim->gpuSec + victim->netBytes / (1024.0 * 1024.0);
        for (auto it = std::next(map.begin()); it != map.end(); ++it) {
            const double s = it->cpuSec + it->gpuSec + it->netBytes / (1024.0 * 1024.0);
            if (s < minScore || (s == minScore && it->lastSeen < victim->lastSeen)) {
                victim = it;
                minScore = s;
            }
        }
        map.erase(victim);
        dirty = true;
        ++revision;
        payload = buildPayload();
    }
    if (exists && payload == lastWritten) {
        dirty = false;
        return;                                          // identical serialized contents: skip fsync/write
    }
    QDir().mkpath(U::cfg().dataDir());
    QSaveFile f(file());
    if (f.open(QIODevice::WriteOnly)) {
        f.write(payload);
        if (f.commit())
            lastWritten = payload;
    }
    dirty = false;
    lastSave = nowSec;
}

void AppHistory::clear()
{
    map.clear();
    since = QDateTime::currentDateTime();
    loadFailed = false;
    dirty = true;
    ++revision;
    save();
}
