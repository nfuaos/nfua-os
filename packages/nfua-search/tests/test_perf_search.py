#!/usr/bin/env python3
"""Unit tests for Search Perf P1-7 (pause/backoff/WAL batching) and P1-8 (exclusion merging)."""
import json
import os
import sqlite3
import sys
import tempfile
import time

PROJECT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, PROJECT)

import config as C  # noqa: E402
import db  # noqa: E402
import indexer  # noqa: E402
import sysmon  # noqa: E402

passed = 0
failed = 0


def check(cond, msg, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("  ok: %s" % msg)
    else:
        failed += 1
        print("  FAIL: %s%s" % (msg, (" — " + detail) if detail else ""))


def test_p1_8_exclusion_merging():
    print("# P1-8: exclusion list merging and legacy folder migration")
    with tempfile.TemporaryDirectory() as d:
        cfg_path = os.path.join(d, "config.json")
        old_clip = C._legacy_names("nfua-clipboard", "folder")
        old_tb = C._legacy_names("nfua-taskbar", "folder")
        user_data = {
            "exclude_names": ["CustomBuildArtifacts"],
            "exclude_files": ["*.custombak"],
            "exclude_paths": ["~/Documents/PrivateCustom"] + (
                [f"~/.config/{old_tb[0]}/extra.json"] if old_tb else []
            ),
        }
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(user_data, f)
        cfg = C.Config(cfg_path)
        names = cfg["exclude_names"]
        files = cfg["exclude_files"]
        paths = cfg["exclude_paths"]
        check("CustomBuildArtifacts" in names, "user exclude_names kept")
        check(".nfua-overlay-incoming" in names and ".nfua-overlay-rec-*" in names,
              "overlay temp/recording patterns included in default exclude_names")
        check(".git" in names, "built-in exclude_names preserved when user defines exclude_names")
        check("*.custombak" in files and "*.tmp" in files,
              "user exclude_files merged with defaults")
        check("~/Documents/PrivateCustom" in paths, "user exclude_paths kept")
        check("~/.local/share/nfua/clipboard" in paths and "~/.local/share/nfua/actioncenter" in paths,
              "clipboard and actioncenter paths preserved when user config overrides exclude_paths")
        check("~/.local/share/nfua/overlay" in paths and "~/.cache/nfua/overlay" in paths,
              "overlay data/cache paths preserved")
        if old_clip:
            check(f"~/.local/share/{old_clip[0]}" in paths, "legacy clipboard folder auto-excluded")
        if old_tb:
            check("~/.config/nfua/taskbar/extra.json" in paths,
                  "legacy user exclude_paths subpath migrated to new nfua/* folder")
        ex = C.Excluder(cfg, [])
        check(ex.name_excluded(".nfua-overlay-incoming", True) and ex.name_excluded(".nfua-overlay-rec-9", True),
              "Excluder matches overlay temp and recording dirs")
        check(ex.name_excluded("CustomBuildArtifacts", True), "Excluder matches user exclude_names")


def _make_indexer(root_dir):
    idx = indexer.Indexer()
    idx.cfg = C.Config(os.path.join(root_dir, "config.json"))
    idx.ex = C.Excluder(idx.cfg, [])
    db_path = os.path.join(root_dir, "index.db")
    idx.conn = db.open_index(db_path)
    idx.store = indexer.Store(idx.conn)
    idx.scanner = indexer.Scanner(idx.store, idx)
    return idx


def test_p1_7_churn_backoff():
    print("# P1-7: per-path churn backoff & atomic overwrite throttling")
    with tempfile.TemporaryDirectory() as d:
        idx = _make_indexer(d)
        try:
            idx.CHURN_WINDOW_S = 60.0
            idx.CHURN_THRESHOLD = 4
            idx.CHURN_BACKOFF_MIN_S = 10.0
            idx.CHURN_BACKOFF_MAX_S = 40.0
            key = (42, "stream.log")
            t0 = 1000.0
            for i in range(4):
                idx._queue_event(key, t0 + i)
            check(key in idx.pending and key not in idx.deferred_pending,
                  "first 4 touches inside window stay in pending immediately")
            idx._queue_event(key, t0 + 5.0)
            check(key not in idx.pending and key in idx.deferred_pending,
                  "5th touch removes from pending and places into deferred_pending")
            check(idx.deferred_pending[key] == t0 + 15.0, "5th touch gets min backoff cooldown (10s)")
            idx._queue_event(key, t0 + 6.0)
            check(idx.deferred_pending[key] == t0 + 26.0, "6th touch doubles cooldown (20s)")
            idx._queue_event(key, t0 + 8.0)
            check(idx.deferred_pending[key] == t0 + 48.0, "7th touch caps at max cooldown (40s)")
            idx._drain_deferred(t0 + 20.0)
            check(key in idx.deferred_pending, "deferred item stays deferred before cooldown expiry")
            idx._drain_deferred(t0 + 48.0)
            check(key in idx.pending and key in idx.throttled_due and key not in idx.deferred_pending,
                  "deferred item moves to pending + throttled_due after cooldown expires")
            idx._queue_event(key, t0 + 49.0, structural=True)
            check(key in idx.pending and key not in idx.deferred_pending and key not in idx.path_churn,
                  "structural delete/dir event clears churn throttling")
            # Stale deferred_pending entry cleared after > CHURN_WINDOW_S quiet gap
            idx._queue_event(key, t0 + 50.0)
            idx.deferred_pending[key] = t0 + 999.0
            idx.throttled_due.add(key)
            idx._queue_event(key, t0 + 50.0 + idx.CHURN_WINDOW_S + 5.0)
            check(key not in idx.deferred_pending and key not in idx.throttled_due,
                  "quiet window reset clears stale deferred_pending and throttled_due")
        finally:
            idx.conn.close()
            os.close(idx.poke_r)
            os.close(idx.poke_w)


def test_p1_7_pause_jobs_and_gameactive():
    print("# P1-7: pause state gates crawls, F_SKIPPED events, and gameactive.is_game_in_front()")
    with tempfile.TemporaryDirectory() as d:
        gm_dir = os.path.join(d, "nfua", "gamemode")
        os.makedirs(gm_dir, exist_ok=True)
        gm_state = os.path.join(gm_dir, "state.json")
        with open(gm_state, "w", encoding="utf-8") as f:
            json.dump({"active": True, "pid": os.getpid()}, f)
        old_env = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = d
        if sysmon._gameactive is not None:
            sysmon._gameactive.clear_cache()
        try:
            fs = sysmon.Fullscreen()
            check(fs.active() is True, "Fullscreen.active() sees Game Mode via nfua_common.gameactive")
            idx = _make_indexer(d)
            try:
                idx.check_pause()
                check(idx.paused and "full-screen" in idx.pause_reason,
                      "check_pause() enters paused state when gameactive reports active")
                r = indexer.Root(d)
                r.online = True
                j_start = indexer.Job(r, "quick", "start")
                j_online = indexer.Job(r, "quick", "came online")
                j_event = indexer.Job(r, "quick", "event")
                j_over = indexer.Job(r, "quick", "event overflow")
                j_deep = indexer.Job(r, "deep", "nightly re-check")
                idx.jobs = [j_event, j_over, j_deep, j_start]
                check(idx.next_job() is j_start,
                      "while paused, next_job() skips event/overflow/deep crawls and allows quick start")
                idx.jobs = [j_event, j_over, j_deep, j_online]
                check(idx.next_job() is j_online,
                      "while paused, next_job() allows quick came-online watch setup")
                idx.jobs = [j_event, j_over, j_deep]
                check(idx.next_job() is None,
                      "while paused without start job, next_job() returns None")

                # Deferred directory rescan & F_SKIPPED parent filtering
                idx.store.begin()
                root_eid = idx.store.insert(0, d, db.F_DIR, db.K_FOLDER, 0, 0, 0)
                skip_eid = idx.store.insert(root_eid, "skipped_dir", db.F_DIR | db.F_SKIPPED, db.K_FOLDER, 0, 0, 0)
                idx.store.commit()
                r.eid = root_eid
                r.dev = os.stat(d).st_dev
                idx.roots[d] = r
                new_sub = os.path.join(d, "sub_while_paused")
                os.makedirs(new_sub, exist_ok=True)
                skip_sub = os.path.join(d, "skipped_dir")
                os.makedirs(skip_sub, exist_ok=True)
                with open(os.path.join(skip_sub, "ignored.txt"), "w", encoding="utf-8") as f:
                    f.write("x")
                idx.pending = {(root_eid, "sub_while_paused"): 1.0, (skip_eid, "ignored.txt"): 1.0}
                idx.apply_pending()
                check(len(idx.deferred_rescans) == 1 and idx.jobs == [j_event, j_over, j_deep],
                      "paused apply_pending defers subdir rescan instead of queuing event crawl")
                check(idx.store.lookup(skip_eid, "ignored.txt") is None,
                      "apply_pending skips children of F_SKIPPED folder")
            finally:
                idx.conn.close()
                os.close(idx.poke_r)
                os.close(idx.poke_w)
        finally:
            if old_env is None:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            else:
                os.environ["XDG_RUNTIME_DIR"] = old_env
            if sysmon._gameactive is not None:
                sysmon._gameactive.clear_cache()


def test_p1_7_wal_batching_and_deltas():
    print("# P1-7: SQLite WAL 30s batching, empty refresh_roots skip, incremental deltas")
    with tempfile.TemporaryDirectory() as d:
        idx = _make_indexer(d)
        try:
            st = idx.store
            st.begin()
            eid1 = st.insert(0, d, db.F_DIR, db.K_FOLDER, 0, 0, 0)
            st.insert(eid1, "a.txt", 0, db.K_DOC, 5, 10, db.C_PENDING)
            check(st.entries_delta == 0 and st.pending_delta == 0,
                  "deltas remain buffered until commit")
            st.commit_if_due(interval=30.0)
            check(st.in_tx is True, "commit_if_due(30s) keeps transaction open before 30s elapsed")
            st.tx_started -= 31.0
            st.commit_if_due(interval=30.0)
            check(st.in_tx is False and st.entries_delta == 2 and st.pending_delta == 1,
                  "commit_if_due(30s) commits when due and flushes entry/pending deltas")

            # Verify scan_slice keeps tx open until 30s or job completion
            sub = os.path.join(d, "scan_dir")
            os.makedirs(sub, exist_ok=True)
            with open(os.path.join(sub, "f1.txt"), "w", encoding="utf-8") as f:
                f.write("hello")
            r = indexer.Root(d)
            r.online = True
            r.eid = eid1
            r.id = 1
            r.dev = os.stat(d).st_dev
            r.state = db.R_COMPLETE
            idx.roots[d] = r
            job = indexer.Job(r, "quick", "unwatched folders")
            sub_eid = eid1
            job.queue.extend([(sub_eid, d, True), (sub_eid, d, True)])
            idx.jobs = [job]
            idx.COMMIT_INTERVAL_S = 30.0
            # Simulate an unfinished slice (0s budget leaves queue non-empty)
            idx.scan_slice(0.0)
            check(st.in_tx is True, "scan_slice leaves transaction open across slices before 30s interval")
            job.queue.clear()
            job.queue.append((sub_eid, d, True))
            idx.scan_slice(0.05)  # done=True commits
            check(not st.in_tx, "scan_slice commits when job finishes")

            # Rollback discards uncommitted deltas
            st.begin()
            st.insert(eid1, "uncommitted.txt", 0, db.K_DOC, 5, 10, db.C_PENDING)
            st.rollback()
            check(st._tx_entries == 0 and st._tx_pending == 0,
                  "rollback discards uncommitted entry/pending deltas")

            # P2: write_status recount during open transaction does not double-count on commit
            st.begin()
            st.insert(eid1, "in_tx_counted.txt", 0, db.K_DOC, 5, 10, db.C_PENDING)
            idx.full_count_due = True
            idx.status_at = 0.0
            idx.write_status(force=True)
            entries_during_tx = idx.entries
            st.commit()
            idx.status_at = 0.0
            idx.write_status(force=True)
            check(idx.entries == entries_during_tx,
                  "write_status during open tx does not double-count after commit",
                  (entries_during_tx, idx.entries))

            # P1: db_yield causes scan_slice to commit immediately
            job.queue.append((sub_eid, d, True))
            job.queue.append((sub_eid, d, True))
            idx.jobs = [job]
            idx.db_yield.set()
            idx.scan_slice(0.0)
            check(not st.in_tx and not idx.db_yield.is_set(),
                  "scan_slice yields and commits immediately when db_yield is set")

            # P1: NetworkThread.slice crawls outside tx and commits before returning
            net = indexer.NetworkThread(idx)
            tx_during_collect = []
            net_root = indexer.Root(d)
            net_root.online = True
            net_root.network = True
            net_root.eid = eid1
            net_root.id = 1
            net_root.dev = os.stat(d).st_dev
            net_root.state = db.R_COMPLETE
            orig_collect = idx.scanner.collect

            def spy_collect(*a, **kw):
                tx_during_collect.append(st.in_tx)
                return orig_collect(*a, **kw)

            idx.scanner.collect = spy_collect
            try:
                net_job = indexer.Job(net_root, "quick", "periodic share re-check")
                net_job.queue.append((eid1, d, False))
                idx.net_jobs = [net_job]
                net.slice(net_job, st, idx.scanner, idx.conn)
                check(tx_during_collect and all(not x for x in tx_during_collect) and not st.in_tx,
                      "NetworkThread.slice crawls outside SQLite tx and commits before returning",
                      (tx_during_collect, st.in_tx))
            finally:
                idx.scanner.collect = orig_collect

            # P1: apply_pending preserves pending queue if SQLite raises before commit
            orig_begin = st.begin

            def fail_begin():
                raise sqlite3.OperationalError("database is locked")

            st.begin = fail_begin
            idx.pending[(eid1, "retryme.txt")] = 123.0
            caught_err = False
            try:
                try:
                    idx.apply_pending()
                except sqlite3.OperationalError:
                    caught_err = True
            finally:
                st.begin = orig_begin
            check(caught_err and (eid1, "retryme.txt") in idx.pending,
                  "apply_pending restores self.pending on database error before commit")

            # P2: _flush_deferred_rescans looks up fresh path_of(did) after rename
            st.begin()
            ren_eid = st.insert(eid1, "before_rename", db.F_DIR, db.K_FOLDER, 0, 0, 0)
            st.rename(ren_eid, eid1, "after_rename", db.F_DIR, db.K_FOLDER, 0)
            st.commit()
            idx.jobs.clear()
            idx.deferred_rescans.add(ren_eid)
            idx._flush_deferred_rescans()
            check(any(j.queue and j.queue[0][0] == ren_eid and j.queue[0][1].endswith("/after_rename")
                      for j in idx.jobs),
                  "_flush_deferred_rescans uses fresh store.path_of(did) after rename")
        finally:
            idx.conn.close()
            os.close(idx.poke_r)
            os.close(idx.poke_w)


if __name__ == "__main__":
    test_p1_8_exclusion_merging()
    test_p1_7_churn_backoff()
    test_p1_7_pause_jobs_and_gameactive()
    test_p1_7_wal_batching_and_deltas()
    print("%d checks passed, %d failed" % (passed, failed))
    sys.exit(0 if failed == 0 else 1)
