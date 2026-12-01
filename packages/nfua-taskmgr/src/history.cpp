#include "history.h"
#include "util.h"
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSaveFile>

QString AppHistory::file() const { return U::cfg().dataDir() + QStringLiteral("/apphistory.json"); }

AppHistory::AppHistory()
{
    const QJsonObject root = QJsonDocument::fromJson(U::slurp(file(), 8 << 20)).object();
    since = QDateTime::fromString(root.value("since").toString(), Qt::ISODate);
    if (!since.isValid())
        since = QDateTime::currentDateTime();
    for (const QJsonValue &v : root.value("apps").toArray()) {
        const QJsonObject o = v.toObject();
        HistEntry e;
        e.name = o.value("name").toString();
        e.icon = o.value("icon").toString();
        e.cpuSec = o.value("cpu").toDouble();
        e.gpuSec = o.value("gpu").toDouble();
        e.netBytes = o.value("net").toDouble();
        e.lastSeen = qint64(o.value("seen").toDouble());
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
        if (cpu <= 0 && net <= 0 && gpu <= 0 && !map.contains(g.key))
            continue;
        HistEntry &e = map[g.key];
        if (e.name != g.name || e.icon != g.icon) {
            e.name = g.name;
            e.icon = g.icon;
        }
        if (cpu > 0 || net > 0 || gpu > 0) {
            e.cpuSec += cpu;
            e.netBytes += net;
            e.gpuSec += gpu;
            dirty = true;
            ++revision;
        }
        e.lastSeen = nowSec;
    }
    last.swap(now);
    first = false;
    if (dirty && nowSec - lastSave > 120)
        save();
}

void AppHistory::save()
{
    if (!dirty && QFile::exists(file()))
        return;
    QJsonArray arr;
    for (auto it = map.constBegin(); it != map.constEnd(); ++it) {
        if (it->cpuSec < 0.05 && it->netBytes < 1 && it->gpuSec < 0.05)
            continue;
        QJsonObject o;
        o["key"] = it.key();
        o["name"] = it->name;
        o["icon"] = it->icon;
        o["cpu"] = it->cpuSec;
        o["gpu"] = it->gpuSec;
        o["net"] = it->netBytes;
        o["seen"] = double(it->lastSeen);
        arr.append(o);
    }
    QJsonObject root;
    root["since"] = since.toString(Qt::ISODate);
    root["apps"] = arr;
    QDir().mkpath(U::cfg().dataDir());
    QSaveFile f(file());
    if (f.open(QIODevice::WriteOnly)) {
        f.write(QJsonDocument(root).toJson(QJsonDocument::Compact));
        f.commit();
    }
    dirty = false;
    lastSave = QDateTime::currentSecsSinceEpoch();
}

void AppHistory::clear()
{
    map.clear();
    since = QDateTime::currentDateTime();
    dirty = true;
    ++revision;
    save();
}
